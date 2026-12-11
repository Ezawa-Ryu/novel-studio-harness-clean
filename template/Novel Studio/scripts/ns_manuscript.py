"""Parse ordered manuscript files and render DOCX or PDF."""
from dataclasses import dataclass
from html import escape
from pathlib import Path
import os
import re

from ns_common import file_at, output_path, publish, require_new, sha, stable_bytes, staging


CHAPTER = re.compile(r"^第(\d+)章(?:[_ 　-]([上中下]))?(?=[_ 　-]|$)")
PARTS = {"": 0, "上": 1, "中": 2, "下": 3}
HAN = r"\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff\U00020000-\U000323af"
WORDS = re.compile(rf"[{HAN}]|[A-Za-z\d]+(?:['’][A-Za-z\d]+)*")
HEADING = re.compile(r"^(#{1,6})[ \t]+(.+?)\s*#*\s*$")
SEPARATOR = re.compile(r"^(?:-{3,}|\*{3,}|_{3,})$")
INLINE = re.compile(r"(!?\[([^\]]+)\]\([^)]+\)|\*\*(.+?)\*\*|__(.+?)__|\*(.+?)\*|_([^_]+)_|\x60([^\x60]+)\x60)")


@dataclass(frozen=True)
class Chapter:
    path: Path
    title: str
    blocks: list[tuple[str, str]]
    count: int
    digest: str


def chapter_id(name):
    match = CHAPTER.match(name)
    return (int(match[1]), match[2] or "") if match else None


def inline(text):
    return INLINE.sub(lambda m: next(g for g in m.groups()[1:] if g is not None), text)


def load_chapter(path, index, renumber):
    content = stable_bytes(path)
    lines = content.decode("utf-8-sig").splitlines()
    if lines and lines[0].strip() == "---":
        closing = next((i for i, line in enumerate(lines[1:], 1) if line.strip() == "---"), None)
        if closing is not None and any(re.match(r"^\w[\w-]*\s*:", line) for line in lines[1:closing]):
            lines = lines[closing + 1:]
    while lines and not lines[0].strip():
        lines.pop(0)
    heading = HEADING.match(lines[0].strip()) if lines else None
    title = inline(heading[2]) if heading and heading[1] == "#" else path.stem
    if heading and heading[1] == "#":
        lines = lines[1:]
    if renumber:
        title = re.sub(r"^第(?:\d+|[零一二三四五六七八九十百千万]+)章[ _　-]*", "", title)
        title = f"第{index:03d}章" + (f" {title}" if title else "")
    elif not re.match(r"^第.+?章(?:\s|[：:_　-]|$)", title):
        identifier = chapter_id(path.stem)
        if identifier:
            num, part = identifier
            title = f"第{num:03d}章{(' ' + part) if part else ''} {title}"
    part_id = chapter_id(path.stem)
    if part_id and part_id[1] and not renumber:
        part = part_id[1]
        if not re.search(rf"\b{part}\b|[（(]{part}[）)]|[ _　-]{part}$", title):
            title += f"（{part}）"

    blocks = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        heading = HEADING.match(stripped)
        if SEPARATOR.fullmatch(stripped):
            blocks.append(("separator", ""))
        elif heading:
            blocks.append(("heading", inline(heading[2])))
        else:
            blocks.append(("body", inline(re.sub(r"^>\s?", "", stripped))))
    count = sum(len(WORDS.findall(text)) for kind, text in blocks if kind == "body")
    return Chapter(path, title, blocks, count, sha(content))


def select(root, args, config):
    if args.chapter:
        names = args.chapter
    elif args.manifest:
        listing = stable_bytes(file_at(root, args.manifest)).decode("utf-8-sig")
        names = [line.strip() for line in listing.splitlines()
                 if line.strip() and not line.lstrip().startswith("#")]
    else:
        volume = Path(config["manuscript_dir"]) / args.volume
        if volume.is_absolute() or ".." in volume.parts:
            raise ValueError("需要项目相对目录")
        folder = (root / volume).resolve(strict=True)
        if folder != root / volume or not folder.is_dir():
            raise ValueError("需要项目内普通卷目录")
        items = [(chapter_id(p.stem), p) for p in folder.glob("*.md") if chapter_id(p.stem)]
        items.sort(key=lambda row: (row[0][0], PARTS[row[0][1]], row[1].name))
        if len({key for key, _ in items}) != len(items):
            raise ValueError("卷中存在重复章号或分段，请用清单明确选择")
        names = [p.relative_to(root) for _, p in items]
    paths = [file_at(root, name) for name in names]
    if not paths or len(set(paths)) != len(paths) or any(p.suffix.lower() != ".md" for p in paths):
        raise ValueError("需要至少一个、不重复的 .md 文件")
    return [load_chapter(p, i, args.renumber) for i, p in enumerate(paths, 1)]


def stats(chapters, root):
    for index, chapter in enumerate(chapters, 1):
        print(f"{index:03d}  {chapter.count:6d}  {chapter.title}  {chapter.path.relative_to(root)}")
    print(f"合计 {len(chapters)} 个条目 / {sum(c.count for c in chapters)} 字词单位")


def docx(stage, title, chapters, font):
    from docx import Document
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt

    document = Document()
    section = document.sections[0]
    section.page_width, section.page_height = Cm(21), Cm(29.7)
    section.left_margin = section.right_margin = Cm(2.7)
    section.top_margin = section.bottom_margin = Cm(2.5)
    for name, size in (("Normal", 12), ("Title", 24), ("Heading 1", 17), ("Heading 2", 14)):
        style = document.styles[name]
        style.font.name = font
        style.font.size = Pt(size)
        style._element.get_or_add_rPr().rFonts.set(qn("w:eastAsia"), font)
    document.add_heading(title, 0)
    document.add_paragraph(f"共 {len(chapters)} 个条目 · {sum(c.count for c in chapters)} 字词单位")
    document.add_heading("目录", 1)
    for chapter in chapters:
        document.add_paragraph(chapter.title)
    for chapter in chapters:
        heading = document.add_heading(chapter.title, 1)
        heading.paragraph_format.page_break_before = True
        for kind, text in chapter.blocks:
            if kind == "heading":
                document.add_heading(text, 2)
            elif kind == "separator":
                document.add_paragraph("＊　＊　＊").alignment = 1
            else:
                paragraph = document.add_paragraph(text)
                paragraph.paragraph_format.first_line_indent = Pt(24)
                paragraph.paragraph_format.space_after = Pt(5)
                paragraph.paragraph_format.line_spacing = 1.5
    document.save(stage)


def pdf_font(explicit):
    if explicit:
        return Path(explicit)
    candidates = [
        Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/simsun.ttc",
        Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
        Path("/usr/share/fonts/truetype/noto/NotoSansSC-Regular.ttf"),
        Path("/System/Library/Fonts/Supplemental/Songti.ttc"),
    ]
    for path in candidates:
        if path.is_file():
            return path
    raise ValueError("未找到可嵌入的中文字体，请用 --pdf-font 指定 TTF 或 TTC 文件")


def pdf(stage, title, chapters, font_path, font_index):
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont, TTFError
    from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate

    font_path = pdf_font(font_path)
    try:
        font = TTFont("NovelStudio", str(font_path), subfontIndex=font_index)
    except (TTFError, IndexError) as error:
        raise ValueError(f"无法嵌入 PDF 字体 {font_path}: {error}") from error
    visible = title + "目录共个条目字词单位＊" + "".join(
        c.title + "".join(text for _, text in c.blocks) for c in chapters
    )
    missing = sorted({c for c in visible if re.fullmatch(f"[{HAN}]", c)
                      and not font.face.charToGlyph.get(ord(c))})
    if missing:
        raise ValueError(f"PDF 字体缺少汉字 {''.join(missing[:20])}，请更换字体")
    pdfmetrics.registerFont(font)
    base = ParagraphStyle("Base", fontName=font.fontName, fontSize=12, leading=19,
                          wordWrap="CJK", spaceAfter=5)
    body = ParagraphStyle("Body", parent=base, firstLineIndent=24)
    heading = ParagraphStyle("Heading", parent=base, fontSize=17, leading=24,
                             spaceBefore=8, spaceAfter=10, keepWithNext=True)
    subhead = ParagraphStyle("Subhead", parent=heading, fontSize=14, leading=20)
    scene = ParagraphStyle("Scene", parent=base, alignment=TA_CENTER, spaceBefore=7, spaceAfter=7)
    book = ParagraphStyle("Book", parent=heading, fontSize=24, leading=31)
    counts = f"共 {len(chapters)} 个条目 · {sum(c.count for c in chapters)} 字词单位"
    flow = [Paragraph(escape(title), book), Paragraph(counts, base), Paragraph("目录", heading)]
    for i, chapter in enumerate(chapters, 1):
        flow.append(Paragraph(f'<link href="#chapter-{i}">{escape(chapter.title)}</link>', base))
    for i, chapter in enumerate(chapters, 1):
        flow.extend((PageBreak(), Paragraph(f'<a name="chapter-{i}"/>{escape(chapter.title)}', heading)))
        for kind, text in chapter.blocks:
            if kind == "separator":
                flow.append(Paragraph("＊　＊　＊", scene))
            else:
                flow.append(Paragraph(escape(text), subhead if kind == "heading" else body))
    document = SimpleDocTemplate(str(stage), title=title, pagesize=A4, leftMargin=26 * mm,
                                 rightMargin=26 * mm, topMargin=24 * mm, bottomMargin=24 * mm)
    document.build(flow)


def export(args, root, config):
    chapters = select(root, args, config)
    if args.command == "stats":
        stats(chapters, root)
        return
    target = output_path(args.out, "." + args.format)
    require_new(target)
    stats(chapters, root)
    if args.dry_run:
        print(f"预演输出: {target}")
        return
    title = args.title or config["title"]
    font = args.font or config["font"]
    with staging(target) as stage:
        if args.format == "pdf":
            pdf(stage, title, chapters, args.pdf_font, args.pdf_font_index)
        else:
            docx(stage, title, chapters, font)
        if any(sha(stable_bytes(c.path)) != c.digest for c in chapters):
            raise ValueError("导出期间源稿发生变化，请重试")
        publish(stage, target)
    print(f"已导出: {target}")
