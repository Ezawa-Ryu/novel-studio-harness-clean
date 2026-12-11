"""Read Git changes, publish change records, and snapshot selected files."""
from datetime import datetime, timezone
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile
import json
import os
import subprocess
import uuid

from ns_common import file_at, output_path, publish, require_new, sha, stable_bytes, staging, write_new
from ns_snapshot_diff import MANIFEST


def git(root, *args, ok=(0,)):
    result = subprocess.run(
        ["git", "--no-optional-locks", "-C", str(root), *args],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
    )
    if result.returncode not in ok:
        raise ValueError(result.stderr.decode("utf-8", "replace").strip() or "Git 命令失败")
    return result.stdout


def git_state(root, baseline, include_patch, exclusions):
    options = ("--no-renames", "--no-ext-diff", "--no-textconv")
    changed = git(root, "diff", *options, "--name-status", "-z", baseline, "--", *exclusions).split(b"\0")
    fields = iter(changed[:-1])
    entries = [(os.fsdecode(next(fields)), flag.decode("ascii")) for flag in fields]
    new = git(root, "ls-files", "--others", "--exclude-standard", "-z", "--", *exclusions)
    untracked = [os.fsdecode(p) for p in new.split(b"\0") if p]
    entries.extend((p, "A?") for p in untracked)
    conflicts = bool(git(root, "ls-files", "--unmerged", "-z"))
    patch = b""
    if include_patch:
        pieces = [git(root, "diff", *options, "--binary", baseline, "--", *exclusions)]
        for name in untracked:
            file_at(root, name)
            pieces.append(git(root, "diff", "--no-index", *options, "--binary",
                              "--", "/dev/null", name, ok=(0, 1)))
        patch = b"".join(pieces)
    return entries, conflicts, patch


def append_log(target, entry):
    lock = target.with_name(target.name + ".novel-studio.lock")
    with lock.open("xb"):
        pass
    try:
        if target.is_symlink() or not target.is_file():
            raise ValueError("--append 需要现有普通 CHANGELOG.md")
        previous = stable_bytes(target)
        previous.decode("utf-8-sig")
        backup = target.with_name(f"{target.name}.{uuid.uuid4().hex}.bak")
        with staging(target) as stage:
            stage.write_bytes(previous.rstrip(b"\r\n") + b"\n\n" + entry)
            write_new(backup, previous)
            if target.is_symlink() or stable_bytes(target) != previous:
                raise ValueError("日志在处理期间被改动，保留现稿和备份")
            with stage.open("rb+") as stream:
                os.fsync(stream.fileno())
            os.replace(stage, target)
        print(f"备份: {backup}")
    finally:
        lock.unlink()


def log_exclusions(root, target):
    if not target or not target.is_relative_to(root):
        return ()
    artifacts = [target, target.with_name(target.name + ".novel-studio.lock")]
    artifacts.extend(target.parent.glob(target.name + ".*.bak"))
    return tuple(":(top,literal,exclude)" + p.relative_to(root).as_posix() for p in artifacts)


def changes(args, root):
    repo = Path(os.fsdecode(git(root, "rev-parse", "--show-toplevel").rstrip(b"\n\r"))).resolve()
    if repo != root:
        raise ValueError("--root 需为 Git 仓库根目录")
    revision = git(root, "rev-parse", "--verify", "--end-of-options",
                   args.base + "^{commit}").decode("ascii").strip()
    include_patch = args.patch or args.changelog is not None
    if args.append and not args.changelog:
        raise ValueError("--append 必须与 --changelog 一起使用")
    target = output_path(args.changelog, ".md") if args.changelog else None
    if target:
        if target.name != "CHANGELOG.md":
            raise ValueError("日志文件名须为 CHANGELOG.md")
        if args.append:
            if target.is_symlink() or not target.is_file():
                raise ValueError("--append 需要现有普通 CHANGELOG.md")
        else:
            require_new(target)
        if not args.reason or not args.reason.strip():
            raise ValueError("写日志须提供 --reason，填写决定或任务依据")
    exclusions = log_exclusions(root, target)
    state = git_state(root, revision, include_patch, exclusions)
    if git_state(root, revision, include_patch, exclusions) != state:
        raise ValueError("Git 视图在读取期间变化，请重试")
    entries, conflicts, patch = state
    if target and conflicts:
        raise ValueError("Git 存在未合并路径，请先核对再发布日志")
    summary = "\n".join(f"- {flag} {json.dumps(name, ensure_ascii=False)}" for name, flag in entries)
    print(f"基线 {revision}\n{summary or '无文件变化'}")
    if conflicts:
        print("检测到未合并路径")
    if args.patch:
        print(patch.decode("utf-8", "replace"), end="")
    if target and args.dry_run:
        print(f"预演输出: {target}")
    if target and entries and not args.dry_run:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        # Indented code keeps patch content literal even if it contains Markdown fences.
        display_patch = "\n".join("    " + line for line in patch.decode("utf-8", "replace").splitlines())
        reason = " ".join(args.reason.splitlines()).strip()
        record = f"## {now}\n\n基线 {revision}\n\n依据 {reason}\n\n{summary}\n\n{display_patch}\n"
        entry = record.encode("utf-8")
        if args.append:
            append_log(target, entry)
        else:
            write_new(target, b"# CHANGELOG\n\n" + entry)
        print(f"已写入: {target}")


def snapshot_files(root, names, target):
    found = set()
    for name in names:
        rel = Path(name)
        if rel.is_absolute() or rel.drive or ".." in rel.parts:
            raise ValueError(f"需要项目相对路径: {name}")
        candidate = root / rel
        if candidate.resolve(strict=True) != candidate:
            raise ValueError(f"不能备份链接: {name}")
        items = candidate.rglob("*") if candidate.is_dir() else (candidate,)
        for item in items:
            parts = item.relative_to(root).parts
            if any(p.lower() == ".git" for p in parts):
                continue
            if item.is_symlink() or item.resolve() != item:
                raise ValueError(f"不能备份链接: {item}")
            if item.is_file():
                found.add(file_at(root, item.relative_to(root)))
    reserved = root / MANIFEST
    if reserved in found or target.is_relative_to(root):
        raise ValueError("备份必须位于项目之外，项目内 manifest 名称保留")
    return sorted(found, key=lambda p: p.relative_to(root).as_posix())


def snapshot(args, root):
    target = output_path(args.out, ".zip")
    require_new(target)
    files = snapshot_files(root, args.include, target)
    included = sorted({Path(name).as_posix() for name in args.include})
    for item in files:
        print(item.relative_to(root).as_posix())
    if args.dry_run:
        print(f"预演输出: {target}")
        return
    checksums = {}
    with staging(target) as stage:
        with ZipFile(stage, "w", ZIP_DEFLATED) as archive:
            for item in files:
                contents = stable_bytes(item)
                name = item.relative_to(root).as_posix()
                checksums[name] = sha(contents)
                archive.writestr(name, contents)
            manifest = dict(created_utc=datetime.now(timezone.utc).isoformat(),
                            included=included, sha256=checksums)
            archive.writestr(MANIFEST,
                             json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        if snapshot_files(root, args.include, target) != files:
            raise ValueError("备份文件集合发生变化，请重试")
        for item in files:
            if sha(stable_bytes(item)) != checksums[item.relative_to(root).as_posix()]:
                raise ValueError(f"备份期间变化: {item}")
        with ZipFile(stage) as archive:
            if archive.testzip():
                raise ValueError("备份 ZIP 校验失败")
        publish(stage, target)
    print(f"已保存 {len(files)} 个文件: {target}")
