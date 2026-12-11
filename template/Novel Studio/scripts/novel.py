#!/usr/bin/env python3
"""Novel Studio CLI."""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True

from ns_common import file_at, stable_bytes
from ns_init import initialize
from ns_manuscript import export
from ns_project import changes, snapshot
from ns_review import check
from ns_snapshot_diff import compare


DEFAULTS = {
    "title": "小说稿",
    "font": "SimSun",
    "manuscript_dir": "02_正文",
    "registry": "00_设定集/03_人物档案/registry.json",
}


def project_config(root, filename):
    config = DEFAULTS.copy()
    if filename or (root / "config.yaml").exists():
        raw = stable_bytes(file_at(root, filename or "config.yaml")).decode("utf-8-sig")
        try:
            settings = json.loads(raw)
        except json.JSONDecodeError:
            try:
                import yaml
            except ImportError as error:
                raise ValueError("config.yaml 支持 JSON 形式；常规 YAML 需要安装 PyYAML") from error
            try:
                settings = yaml.safe_load(raw)
            except yaml.YAMLError as error:
                raise ValueError(f"无效配置: {error}") from error
        if not isinstance(settings, dict):
            raise ValueError("配置顶层需要映射")
        for key in DEFAULTS:
            if key in settings:
                if not isinstance(settings[key], str) or not settings[key].strip():
                    raise ValueError(f"{key} 需要非空字符串")
                config[key] = settings[key]
    for key in ("manuscript_dir", "registry"):
        path = Path(config[key])
        if path.drive or path.is_absolute() or ".." in path.parts:
            raise ValueError(f"{key} 需要项目内相对路径")
    return config


def selection(parser):
    sources = parser.add_mutually_exclusive_group(required=True)
    sources.add_argument("--chapter", action="append", help="项目相对章节路径，可重复")
    sources.add_argument("--manifest", help="项目相对清单路径，每行一个 Markdown 文件")
    sources.add_argument("--volume", help="正文目录下的分卷目录")
    parser.add_argument("--renumber", action="store_true", help="按输出顺序编号每个文件")


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--root", help="项目根目录（init 和 snapshot-diff 无需指定）")
    cli.add_argument("--config", help="项目相对配置路径")
    sub = cli.add_subparsers(dest="command", required=True)

    p = sub.add_parser("init", help="建立预置角色与 Skill 的新小说项目")
    p.add_argument("--out", required=True, help="新的项目目录")
    p.add_argument("--dry-run", action="store_true")

    p = sub.add_parser("export", help="输出 Word 或 PDF")
    selection(p)
    p.add_argument("--format", choices=("docx", "pdf"), required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--title")
    p.add_argument("--font")
    p.add_argument("--pdf-font", help="PDF 中文 TrueType 字体文件 (.ttf 或 .ttc)")
    p.add_argument("--pdf-font-index", type=int, default=0, help="TTC 的字体序号，自 0 起")
    p.add_argument("--dry-run", action="store_true")

    p = sub.add_parser("stats", help="查看目录顺序与正文统计")
    selection(p)

    p = sub.add_parser("check", help="名称候选与章节引用检查")
    p.add_argument("--registry", help="项目相对人物登记文件")
    p.add_argument("--file", action="append", required=True, help="项目相对待检文件，可重复")
    p.add_argument("--show-hits", action="store_true")

    p = sub.add_parser("changes", help="Git 变更、补丁与可选变更日志")
    p.add_argument("--base", default="HEAD")
    p.add_argument("--patch", action="store_true")
    p.add_argument("--changelog", help="明确指定 CHANGELOG.md 输出路径")
    p.add_argument("--reason", help="写日志的作者决定或任务依据")
    p.add_argument("--append", action="store_true", help="为现有日志先备份再追加")
    p.add_argument("--dry-run", action="store_true")

    p = sub.add_parser("snapshot", help="对显式选择的文件和目录做 ZIP 快照")
    p.add_argument("--include", action="append", required=True, help="项目相对路径，可重复")
    p.add_argument("--out", required=True)
    p.add_argument("--dry-run", action="store_true")
    p = sub.add_parser("snapshot-diff", help="不用 Git 对比前后 ZIP 快照")
    p.add_argument("--before", required=True, help="旧快照路径")
    p.add_argument("--after", required=True, help="新快照路径")
    p.add_argument("--summary-only", action="store_true", help="只显示文件清单和数量")
    p.add_argument("--path", action="append", help="只显示此项目相对文件或目录，可重复")
    p.add_argument("--context", type=int, default=3, help="差异上下文行数，默认 3")
    return cli


def main():
    cli = parser()
    args = cli.parse_args()
    if args.command not in ("init", "snapshot-diff") and not args.root:
        cli.error("此命令需要 --root")
    try:
        if args.command == "init":
            initialize(args)
            return 0
        if args.command == "snapshot-diff":
            if args.context < 0:
                raise ValueError("--context 不能小于零")
            compare(args)
            return 0
        root = Path(args.root).resolve(strict=True)
        if not root.is_dir():
            raise ValueError("--root 必须为项目目录")
        if args.command in ("export", "stats", "check"):
            config = project_config(root, args.config)
            if args.command == "check":
                return check(args, root, config)
            export(args, root, config)
        elif args.command == "changes":
            changes(args, root)
        else:
            snapshot(args, root)
    except (OSError, ValueError, KeyError, TypeError, ImportError) as error:
        print(f"失败: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
