#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Worker 的路径守卫

Agent 在受限模式下写文件后，用它检查改动是否越界。
设计原则：只允许「新增」白名单目录里的文件，任何对已有文件的修改/删除一律拒绝。

为什么不是「允许改某几个目录」而是「只允许新增」：
  改已有文件等于改现有行为，风险不可控（比如把 tools/lint.js 改成永远返回 0）。
  规则落地应该是「加一条检查」，不是「改一套检查」。

用法：
  python scripts/guard_paths.py --root .
退出码 0 通过，1 越界（调用方应回滚工作区）。
"""

import argparse
import subprocess
import sys

# 只允许在这些目录下新增文件
ALLOW_PREFIXES = ("_rules/", "tests/")

# 明确拒绝的路径（即使前缀匹配也不放行，例如测试目录里的配置）
DENY_PREFIXES = (".github/", "src/", "docs/", "ablation/", "scripts/")


def list_changes(root: str) -> list:
    """返回 [(状态, 路径)]，使用 -z 避免中文/空格路径被转义。"""
    r = subprocess.run(
        ["git", "status", "--porcelain=v1", "-z", "--untracked-files=all"],
        cwd=root, capture_output=True, text=True,
    )
    if r.returncode != 0:
        print(f"git status 失败: {r.stderr}", file=sys.stderr)
        return []
    items, raw = [], r.stdout.split("\0")
    i = 0
    while i < len(raw):
        entry = raw[i]
        if not entry:
            i += 1
            continue
        status, path = entry[:2], entry[3:]
        # 重命名条目后面紧跟原路径，跳过
        if status.startswith("R") or status.startswith("C"):
            i += 1
        items.append((status, path))
        i += 1
    return items


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".")
    args = ap.parse_args()

    changes = list_changes(args.root)
    if not changes:
        print("没有改动，Worker 未产出任何文件")
        return 1

    violations = []
    added = []
    for status, path in changes:
        norm = path.replace("\\", "/")
        is_new = status in ("??", "A ") or status.strip() == "??"
        if not is_new:
            violations.append(f"{status.strip()} {norm}：不允许修改或删除已有文件")
            continue
        if norm.startswith(DENY_PREFIXES):
            violations.append(f"{norm}：命中禁止目录")
            continue
        if not norm.startswith(ALLOW_PREFIXES):
            violations.append(f"{norm}：不在白名单 {ALLOW_PREFIXES} 内")
            continue
        added.append(norm)

    if violations:
        print("路径守卫拦截：")
        for v in violations:
            print("  ✗ " + v)
        print("\n决策：拒绝本次产出，不建 PR。")
        return 1

    print(f"路径守卫通过，新增 {len(added)} 个文件：")
    for a in added:
        print("  ✓ " + a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
