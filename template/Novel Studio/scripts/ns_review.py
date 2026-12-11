"""Find registered names, explicit character checks and chapter references."""
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
from urllib.parse import unquote

from ns_common import file_at, stable_bytes
from ns_manuscript import chapter_id


TOKEN = re.compile(r"\[\[(person|chapter):([^\]\n]+)\]\]")
LINK = re.compile(r"(?<!!)\[[^\]\n]*\]\(([^)\n]+\.md(?:#[^)\n]*)?)\)", re.I)
REF = re.compile(r"(\d+)(?:-([上中下]))?")


def registry(root, filename):
    source = file_at(root, filename)
    records = json.loads(stable_bytes(source).decode("utf-8-sig"))
    canonical, aliases, forbidden = {}, defaultdict(set), defaultdict(set)
    for record in records["characters"]:
        key, name = record["id"], record["name"]
        values = [name, *record.get("aliases", []), *record.get("forbidden", [])]
        if not isinstance(key, str) or not key or key in canonical or any(
            not isinstance(v, str) or not v or "\n" in v for v in values
        ):
            raise ValueError("人物 ID 重复或姓名字段无效")
        if "profile" in record:
            file_at(root, record["profile"])
        canonical[key] = name
        for label in [name, *record.get("aliases", [])]:
            aliases[label].add(key)
        for label in record.get("forbidden", []):
            forbidden[label].add(key)
    return canonical, aliases, forbidden


def index_chapters(root, config):
    items = defaultdict(list)
    body = root / config["manuscript_dir"]
    if not body.is_dir() or body.resolve() != body:
        raise ValueError(f"无法读取普通正文目录: {body}")
    for path in sorted(body.rglob("*.md")):
        if key := chapter_id(path.stem):
            items[key].append(file_at(root, path.relative_to(root)))
    return items


def check(args, root, config):
    canonical, aliases, forbidden = registry(root, args.registry or config["registry"])
    index = index_chapters(root, config)
    labels = aliases.keys() | forbidden.keys()
    matcher = re.compile("|".join(re.escape(s) for s in sorted(labels, key=lambda s: (-len(s), s)))) if labels else None
    counts = Counter()
    issues = 0
    for name in args.file:
        path = file_at(root, name)
        for n, line in enumerate(stable_bytes(path).decode("utf-8-sig").splitlines(), 1):
            loc = f"{path.relative_to(root)}:{n}"
            visible = TOKEN.sub(lambda match: " " * len(match[0]), line)
            for match in matcher.finditer(visible) if matcher else ():
                value = match[0]
                counts[value] += 1
                if value in forbidden:
                    print(f"{loc}: 禁用变体候选 {value} [{', '.join(sorted(forbidden[value]))}]")
                    issues += 1
                if len(aliases.get(value, ())) > 1:
                    print(f"{loc}: 共享别名 {value} [{', '.join(sorted(aliases[value]))}]")
                    issues += 1
                if args.show_hits:
                    print(f"{loc}: 名称命中 {value} (字符列 {match.start() + 1})")

            for match in TOKEN.finditer(line):
                kind, payload = match.groups()
                if kind == "person":
                    key, sep, label = payload.partition("|")
                    valid = bool(sep and key in canonical and key in aliases.get(label, ())
                                 and key not in forbidden.get(label, ()))
                else:
                    ref = REF.fullmatch(payload)
                    if ref and ref[2]:
                        valid = len(index.get((int(ref[1]), ref[2]), ())) == 1
                    elif ref:
                        number = int(ref[1])
                        whole = index.get((number, ""), ())
                        splits = [index[(number, part)] for part in ("上", "中", "下")
                                  if (number, part) in index]
                        parents = {p.parent for group in splits for p in group}
                        valid = (len(whole) == 1 and not splits) or (
                            not whole and len(parents) == 1 and all(len(group) == 1 for group in splits)
                        )
                    else:
                        valid = False
                if not valid:
                    print(f"{loc}: 无效或歧义引用 {match[0]}")
                    issues += 1

            for match in LINK.finditer(line):
                value = unquote(match[1].split("#", 1)[0])
                if "://" in value or not chapter_id(Path(value).stem):
                    continue
                dest = (path.parent / value).resolve()
                if not dest.is_relative_to(root) or not dest.is_file():
                    print(f"{loc}: 章节链接无法解析 {value}")
                    issues += 1
    print(f"名称命中 {sum(counts.values())} 次，待核对 {issues} 项")
    return 1 if issues else 0
