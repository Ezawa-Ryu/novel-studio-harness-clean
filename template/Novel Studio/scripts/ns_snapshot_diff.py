"""Read and compare Novel Studio ZIP snapshots without Git or extraction."""
from collections import Counter
from difflib import unified_diff
from hashlib import sha256
import json
from pathlib import PurePosixPath, PureWindowsPath
import re
from zipfile import BadZipFile, ZipFile


MANIFEST = "NOVEL-STUDIO-SNAPSHOT.json"


def read_manifest(archive):
    names = [item.filename for item in archive.infolist()]
    if len(names) != len(set(names)) or MANIFEST not in names:
        raise ValueError(f"快照缺少清单或有重复条目: {archive.filename}")
    manifest = json.loads(archive.read(MANIFEST))
    hashes = manifest["sha256"]
    if not isinstance(hashes, dict) or set(names) != set(hashes) | {MANIFEST} or MANIFEST in hashes:
        raise ValueError(f"快照清单与 ZIP 条目不一致: {archive.filename}")
    for name, digest in hashes.items():
        parts = PurePosixPath(name)
        if (not parts.parts or parts.as_posix() != name or parts.is_absolute()
                or ".." in parts.parts or "\\" in name or PureWindowsPath(name).drive
                or not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest)):
            raise ValueError(f"无效的快照条目: {name!r}")
        checksum = sha256()
        with archive.open(name) as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                checksum.update(chunk)
        if checksum.hexdigest() != digest:
            raise ValueError(f"快照内容与 SHA-256 不匹配: {archive.filename} / {name}")
    scope = manifest.get("included")
    if scope is not None and (not isinstance(scope, list) or not all(isinstance(p, str) for p in scope)):
        raise ValueError(f"快照的范围字段无效: {archive.filename}")
    return hashes, scope


def text_diff(before, after, name, context):
    try:
        old = before.decode("utf-8-sig")
        new = after.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None
    if "\0" in old or "\0" in new:
        return None
    label = json.dumps(name, ensure_ascii=False)
    patch = list(unified_diff(old.splitlines(), new.splitlines(),
                              fromfile=f"旧版 {label}",
                              tofile=f"新版 {label}",
                              n=context, lineterm=""))
    notes = []
    if before.startswith(b"\xef\xbb\xbf") != after.startswith(b"\xef\xbb\xbf"):
        notes.append("UTF-8 BOM 发生变化")
    if old.endswith(("\n", "\r")) != new.endswith(("\n", "\r")):
        notes.append("文件末尾换行发生变化")
    if not patch and not notes:
        notes.append("文本行内容相同（空文件或仅换行样式等发生变化）")
    return patch, notes


def compare(args):
    paths = []
    for raw in args.path or ():
        path = PurePosixPath(raw.replace("\\", "/"))
        if path.is_absolute() or ".." in path.parts or PureWindowsPath(raw).drive:
            raise ValueError("--path 需要项目相对路径")
        paths.append(path.as_posix())
    args.path = paths
    try:
        with ZipFile(args.before) as before, ZipFile(args.after) as after:
            old_hashes, old_scope = read_manifest(before)
            new_hashes, new_scope = read_manifest(after)
            if old_scope is not None and new_scope is not None and old_scope != new_scope:
                raise ValueError("两份快照的 --include 范围不同，请用相同的范围重新生成")
            report = build_report(args, before, after, old_hashes, new_hashes)
    except (BadZipFile, RuntimeError) as error:
        raise ValueError(f"无法读取快照 ZIP: {error}") from error
    print(report, end="")


def build_report(args, before, after, old_hashes, new_hashes):
    selected = []
    for name in sorted(old_hashes.keys() | new_hashes.keys()):
        if args.path and not any(name == p or name.startswith(p.rstrip("/") + "/") or p == "."
                                 for p in args.path):
            continue
        if name not in old_hashes:
            selected.append(("A", name))
        elif name not in new_hashes:
            selected.append(("D", name))
        elif old_hashes[name] != new_hashes[name]:
            selected.append(("M", name))
    counts = Counter(code for code, _ in selected)
    lines = ["# 快照差异", "",
             f"新增 {counts['A']} · 删除 {counts['D']} · 修改 {counts['M']}", ""]
    if not selected:
        lines.append("所选范围内无文件变化。")
    for code, name in selected:
        lines.append(f"- {code} {json.dumps(name, ensure_ascii=False)}")
    if not args.summary_only:
        for code, name in selected:
            old = before.read(name) if code != "A" else b""
            new = after.read(name) if code != "D" else b""
            lines.extend(("", f"## {code} {json.dumps(name, ensure_ascii=False)}", ""))
            if ((code != "A" and sha256(old).hexdigest() != old_hashes[name])
                    or (code != "D" and sha256(new).hexdigest() != new_hashes[name])):
                raise ValueError(f"快照在比较期间发生变化: {name}")
            result = text_diff(old, new, name, args.context)
            if result is None:
                lines.append(f"二进制或非 UTF-8 文件 · {len(old)} → {len(new)} 字节")
                lines.append(f"SHA-256 · {old_hashes.get(name, '—')} → {new_hashes.get(name, '—')}")
                continue
            patch, notes = result
            if code == "A" and patch:
                patch[0] = "--- /dev/null"
            if code == "D" and patch:
                patch[1] = "+++ /dev/null"
            lines.extend(notes)
            if patch:
                lines.append("")
                lines.extend("    " + line for line in patch)
    return "\n".join(lines) + "\n"
