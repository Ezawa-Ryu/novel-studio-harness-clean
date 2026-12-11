"""Create a starter workspace from the packaged template."""
from pathlib import Path
import shutil

from ns_common import require_new


def initialize(args):
    bundle = Path(__file__).resolve().parent.parent
    raw = Path(args.out)
    if not raw.name or raw.name == "..":
        raise ValueError("--out 需要新的项目目录")
    parent = raw.parent.resolve(strict=True)
    target = parent / raw.name
    if not parent.is_dir() or target.is_relative_to(bundle):
        raise ValueError("新项目需要工具包之外且已存在的父目录")
    require_new(target)
    if args.dry_run:
        print(f"将创建 {target}，包含目录、模板、角色、Skill 和协作协议")
        return
    shutil.copytree(bundle / "templates" / "project", target)
    for name in ("agents", "skills", "protocols"):
        shutil.copytree(bundle / name, target / ".agents" / name)
    shutil.copytree(bundle / "templates" / "forms", target / ".agents" / "templates" / "forms")
    print(f"已创建: {target}")
    print("打开该目录作为工作区，发送：你是 L2，看看这个文件夹。")
