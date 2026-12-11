"""Shared read and publication helpers."""
from contextlib import contextmanager
from pathlib import Path
import hashlib
import os
import tempfile


def file_at(root, name):
    rel = Path(name)
    if rel.is_absolute() or rel.drive or ".." in rel.parts:
        raise ValueError(f"需要项目相对路径: {name}")
    candidate = root / rel
    resolved = candidate.resolve(strict=True)
    if not resolved.is_relative_to(root) or not resolved.is_file() or resolved != candidate:
        raise ValueError(f"需要项目内的普通文件且不能经符号链接访问: {name}")
    return resolved


def stable_bytes(path):
    data = path.read_bytes()
    if data != path.read_bytes():
        raise ValueError(f"读取期间发生变化，请确认版本后重试: {path}")
    return data


def sha(data):
    return hashlib.sha256(data).hexdigest()


def output_path(value, suffix):
    raw = Path(value)
    target = raw.parent.resolve(strict=True) / raw.name
    if target.suffix.lower() != suffix or not target.parent.is_dir():
        raise ValueError(f"输出需要存在的父目录和扩展名 {suffix}: {target}")
    return target


def require_new(target):
    if target.exists() or target.is_symlink():
        raise FileExistsError(f"输出已存在: {target}")


@contextmanager
def staging(target):
    """Stage on the destination filesystem so exclusive publication can use a hard link."""
    with tempfile.TemporaryDirectory(prefix=".novel-studio-", dir=target.parent) as temp:
        yield Path(temp) / target.name


def publish(stage, target):
    with stage.open("rb+") as stream:
        os.fsync(stream.fileno())
    if os.name == "nt":
        os.rename(stage, target)  # Windows rename fails when the target exists.
    else:
        os.link(stage, target)


def write_new(target, contents):
    require_new(target)
    with staging(target) as stage:
        stage.write_bytes(contents)
        publish(stage, target)
