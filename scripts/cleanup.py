#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
阶段 4：把消融结论落成可回滚的归档改动

只做两件事：
  1. 把 delete_candidate 的文档从 docs/ 移到 docs/_archive/（用 git mv 保留历史）；
  2. 在 docs/ARCHIVE.md 追加一行记录，写清依据，便于日后恢复。

不做的三件事（刻意留给 CI 与人工）：
  - 不 commit / 不 push：交给 workflow，脚本可本地反复 dry-run；
  - 不合并：PR 永远是 Draft，合并必须人工；
  - 不真删：只归档，一个周期后确认无恢复请求再删。

用法：
  python scripts/cleanup.py --report report/report.json --repo . --dry-run
  python scripts/cleanup.py --report report/report.json --repo .
"""

import argparse    # 命令行参数
import json        # 读报告
import subprocess  # 调 git mv
import sys         # 退出码
from datetime import date
from pathlib import Path

# 单次最多归档几个文件：一次删太多会让审阅者失去判断力，宁可分多轮
DEFAULT_MAX = 5

# 归档记录文件，只追加不改写
ARCHIVE_INDEX = "docs/ARCHIVE.md"


def load_decisions(report_path: Path) -> list:
    """读取报告，只取 delete_candidate，并按打开率升序（最没用的排前面）。"""
    data = json.loads(report_path.read_text(encoding="utf-8-sig"))
    items = [d for d in data.get("decisions", []) if d.get("verdict") == "delete_candidate"]
    items.sort(key=lambda d: d.get("open_rate", 1.0))
    return items


def guard(item: dict, repo: Path) -> str:
    """
    归档前的安全复核，返回空串表示通过，否则返回拒绝原因。
    这些检查宁可严格：误删一篇有用文档的代价远高于多留一轮。
    """
    rel = item.get("path", "")
    if not rel:
        return "路径为空"
    # 只允许动 docs/ 下的内容，防止把配置或源码移走
    if not rel.startswith("docs/"):
        return "不在 docs/ 目录下"
    if rel.startswith("docs/_archive/"):
        return "已在归档目录"
    # 入口文档永远不参与（报告里本不该出现，这里再兜一层）
    if rel in ("docs/README.md", "docs/INDEX.md"):
        return "文档入口，不允许归档"
    if not (repo / rel).is_file():
        return "文件不存在"
    return ""


def archive_path(rel: str, archive_dir: str, today: str, repo: Path) -> str:
    """计算归档后的路径：保留原目录层级，避免不同目录的同名文件冲突。"""
    sub = rel[len("docs/"):]                 # 去掉 docs/ 前缀
    target = f"{archive_dir}/{sub}"
    if not (repo / target).exists():
        return target
    # 目标已存在时加日期后缀，绝不覆盖已有归档
    stem, dot, ext = target.rpartition(".")
    return f"{stem}-{today}.{ext}" if dot else f"{target}-{today}"


def move_with_git(repo: Path, src: str, dst: str, dry_run: bool) -> bool:
    """用 git mv 移动，保留文件历史（普通 mv 会让 git 认为是删除+新增）。"""
    if dry_run:
        print(f"[dry-run] git mv {src} -> {dst}")
        return True
    Path(repo / dst).parent.mkdir(parents=True, exist_ok=True)
    r = subprocess.run(["git", "mv", src, dst], cwd=repo, capture_output=True, text=True)
    if r.returncode != 0:
        # git mv 失败时兜底用普通移动，至少保证流程不中断（历史会丢，需在 PR 里说明）
        print(f"git mv 失败，改用普通移动: {r.stderr.strip()[:160]}", file=sys.stderr)
        try:
            (repo / dst).write_bytes((repo / src).read_bytes())
            (repo / src).unlink()
        except OSError as e:
            print(f"移动失败: {e}", file=sys.stderr)
            return False
    return True


def append_index(repo: Path, rows: list, dry_run: bool) -> None:
    """在 ARCHIVE.md 追加记录；文件不存在则先建表头。"""
    p = repo / ARCHIVE_INDEX
    header = (
        "# 归档记录\n\n"
        "文档被移到这里是因为消融评估显示：打开率低，且对任务通过率没有可测量的贡献。\n"
        "恢复方式：`git mv` 回原路径，并把该文档的 scope 加入 `ablation/tasks/` 的任务集。\n\n"
        "| 日期 | 原路径 | 现路径 | 打开率 | 判定依据 |\n"
        "| --- | --- | --- | --- | --- |\n"
    )
    body = "".join(
        f"| {r['date']} | `{r['src']}` | `{r['dst']}` | {r['open_rate']:.0%} | {r['reason']} |\n"
        for r in rows
    )
    if dry_run:
        print(f"[dry-run] 将追加 {len(rows)} 行到 {ARCHIVE_INDEX}")
        return
    p.parent.mkdir(parents=True, exist_ok=True)
    # 已有文件只追加数据行，不重复写表头
    existing = p.read_text(encoding="utf-8") if p.exists() else header
    p.write_text(existing + body, encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description="按消融结论生成归档改动")
    ap.add_argument("--report", required=True, help="report.json 路径")
    ap.add_argument("--repo", default=".", help="仓库根目录")
    ap.add_argument("--archive-dir", default="docs/_archive", help="归档目录")
    ap.add_argument("--max", type=int, default=DEFAULT_MAX, help="单次最多归档数量")
    ap.add_argument("--dry-run", action="store_true", help="只打印不执行")
    ap.add_argument("--out", default="cleanup-plan.json", help="改动清单输出")
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    report = Path(args.report)
    if not report.is_file():
        print(f"找不到报告: {report}", file=sys.stderr)
        return 2

    today = date.today().isoformat()
    decisions = load_decisions(report)
    if not decisions:
        print("没有 delete_candidate，无需归档")
        Path(args.out).write_text("[]", encoding="utf-8")
        return 0

    done, skipped = [], []
    for item in decisions:
        if len(done) >= args.max:
            skipped.append({**item, "why": f"超过单次上限 {args.max}"})
            continue
        why = guard(item, repo)
        if why:
            skipped.append({**item, "why": why})
            continue
        dst = archive_path(item["path"], args.archive_dir, today, repo)
        if not move_with_git(repo, item["path"], dst, args.dry_run):
            skipped.append({**item, "why": "移动失败"})
            continue
        done.append({
            "src": item["path"],
            "dst": dst,
            "date": today,
            "open_rate": item.get("open_rate", 0.0),
            "reason": item.get("reason", ""),
        })

    if done:
        append_index(repo, done, args.dry_run)

    Path(args.out).write_text(json.dumps({"moved": done, "skipped": skipped}, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"归档 {len(done)} 个，跳过 {len(skipped)} 个")
    for d in done:
        print(f"  ✓ {d['src']} -> {d['dst']}")
    for s in skipped:
        print(f"  - 跳过 {s.get('path')}：{s['why']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
