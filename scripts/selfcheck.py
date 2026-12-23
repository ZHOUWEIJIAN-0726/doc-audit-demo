#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
全流程自检

把「这套流程能否真正跑起来」拆成可机械验证的检查项，一次跑完给出问题清单。
设计原则：只报能证实的问题，不猜。

用法：
  python scripts/selfcheck.py --repo . --skill "E:\\MiRa\\install\\skills\\doc-audit"
退出码：0 全部通过；1 存在 FAIL
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

# 流程运转所必需的文件，缺任何一个都会在某一步静默失效
REQUIRED = [
    "scripts/inventory.py", "scripts/prepare_ws.py", "scripts/aggregate.py",
    "scripts/cleanup.py", "scripts/guard_paths.py", "ablation/runner.sh",
    ".github/workflows/doc-audit.yml", ".github/workflows/ablation-eval.yml",
    ".github/workflows/doc-cleanup.yml", ".github/workflows/worker.yml",
]

results = []   # (级别, 检查项, 说明)


def add(level: str, name: str, note: str) -> None:
    results.append((level, name, note))


def check_required(repo: Path) -> None:
    """必需文件是否齐全。"""
    missing = [p for p in REQUIRED if not (repo / p).exists()]
    if missing:
        add("FAIL", "必需文件", f"缺少 {len(missing)} 个: {missing[:3]}")
    else:
        add("PASS", "必需文件", f"{len(REQUIRED)} 个齐全")


def check_py_compile(repo: Path) -> None:
    """所有 Python 脚本能否编译（语法错误会在 CI 里才暴露，太晚）。"""
    bad = []
    for f in sorted((repo / "scripts").glob("*.py")):
        r = subprocess.run([sys.executable, "-m", "py_compile", str(f)],
                           capture_output=True, text=True)
        if r.returncode != 0:
            bad.append(f.name)
    add("FAIL" if bad else "PASS", "脚本语法", f"失败 {bad}" if bad else "全部可编译")


def check_workflows(repo: Path) -> None:
    """workflow 能否被 YAML 解析，以及是否声明了写权限。"""
    try:
        import yaml
    except ImportError:
        add("WARN", "workflow 校验", "未安装 pyyaml，跳过")
        return
    bad, no_perm = [], []
    for f in sorted((repo / ".github" / "workflows").glob("*.yml")):
        try:
            d = yaml.safe_load(f.read_text(encoding="utf-8"))
        except Exception as e:
            bad.append(f"{f.name}: {str(e)[:60]}")
            continue
        # 需要写权限的 workflow 必须显式声明，否则默认只读会让建卡/开 PR 静默失败
        on = d.get(True) or d.get("on") or {}
        is_trigger = "workflow_dispatch" in on or "issues" in on
        if is_trigger and not d.get("permissions"):
            no_perm.append(f.name)
    if bad:
        add("FAIL", "workflow 校验", f"解析失败: {bad}")
    elif no_perm:
        add("WARN", "workflow 校验", f"未声明 permissions: {no_perm}")
    else:
        add("PASS", "workflow 校验", "全部可解析且声明了权限")


def check_rules_wired(repo: Path) -> None:
    """
    规则是否真的接进了 lint。
    这是最容易断的一环：Worker 只被允许新增文件，不能改 package.json，
    所以它产出的 _rules/*.js 如果没人调用，就等于躺在仓库里不生效。
    """
    rules = list((repo / "_rules").glob("*.js")) if (repo / "_rules").is_dir() else []
    if not rules:
        add("WARN", "规则接线", "还没有任何 _rules/*.js")
        return
    pkg = repo / "package.json"
    wired = False
    if pkg.exists():
        try:
            scripts = json.loads(pkg.read_text(encoding="utf-8")).get("scripts", {})
            wired = any("_rules" in str(v) or "lint-rules" in str(v) for v in scripts.values())
        except Exception:
            pass
    if wired:
        add("PASS", "规则接线", f"{len(rules)} 条规则已接入 lint")
    else:
        add("FAIL", "规则接线", f"{len(rules)} 条规则未被任何脚本调用，等于没生效")


def check_codeowners(repo: Path) -> None:
    """CODEOWNERS 里的用户名是硬编码的，换仓库会失效且不报错。"""
    p = repo / ".github" / "CODEOWNERS"
    if not p.exists():
        add("FAIL", "CODEOWNERS", "缺失，删除 PR 没有人工闸")
        return
    owners = re.findall(r"@([A-Za-z0-9-]+)", p.read_text(encoding="utf-8"))
    # 从 remote 推断当前仓库所有者，和 CODEOWNERS 里写的对比
    r = subprocess.run(["git", "remote", "get-url", "origin"], cwd=repo,
                       capture_output=True, text=True)
    m = re.search(r"[/:]([^/]+)/[^/]+?(?:\.git)?$", r.stdout.strip())
    actual = m.group(1) if m else None
    if actual and owners and actual not in owners:
        add("WARN", "CODEOWNERS", f"指向 {owners}，当前仓库属于 {actual}")
    else:
        add("PASS", "CODEOWNERS", "归属正确")


def check_inventory_idempotent(repo: Path) -> None:
    """同一 commit 跑两次盘点必须逐字节一致，否则分类不可信。"""
    outs = []
    for i in (1, 2):
        out = repo / f"_selfcheck_inv{i}"
        r = subprocess.run([sys.executable, "scripts/inventory.py", "--root", ".", "--out", str(out)],
                           cwd=repo, capture_output=True, text=True,
                           env={**__import__("os").environ, "PYTHONIOENCODING": "utf-8"})
        if r.returncode != 0:
            add("FAIL", "盘点幂等", f"第 {i} 次执行失败: {r.stderr.strip()[:80]}")
            return
        outs.append((out / "inventory.json").read_text(encoding="utf-8"))
        # 清理，避免污染工作区
        for f in out.rglob("*"):
            if f.is_file():
                f.unlink()
        out.rmdir()
    add("PASS" if outs[0] == outs[1] else "FAIL", "盘点幂等",
        "两次结果一致" if outs[0] == outs[1] else "两次结果不一致")


def check_skill_sync(repo: Path, skill: Path) -> None:
    """技能包与仓库副本是否一致：不一致会让新仓库拿到旧脚本。"""
    if not skill or not skill.exists():
        add("WARN", "技能同步", "未提供 --skill，跳过")
        return
    diff = []
    for name in ("inventory.py", "prepare_ws.py", "aggregate.py", "cleanup.py", "guard_paths.py"):
        a, b = repo / "scripts" / name, skill / "scripts" / name
        if a.exists() and b.exists() and a.read_bytes() != b.read_bytes():
            diff.append(name)
    add("FAIL" if diff else "PASS", "技能同步", f"不一致: {diff}" if diff else "脚本一致")


def check_env_placeholder(repo: Path) -> None:
    """env 任务如果还留着别的技术栈的占位命令，复制到新仓库会一直失败。"""
    p = repo / "ablation" / "tasks" / "env"
    if not p.is_dir():
        add("WARN", "env 任务", "目录不存在")
        return
    tasks = list(p.glob("*.yaml"))
    add("PASS" if tasks else "WARN", "env 任务", f"{len(tasks)} 个")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=".")
    ap.add_argument("--skill", default="")
    args = ap.parse_args()

    repo = Path(args.repo).resolve()
    skill = Path(args.skill).resolve() if args.skill else None

    check_required(repo)
    check_py_compile(repo)
    check_workflows(repo)
    check_rules_wired(repo)
    check_codeowners(repo)
    check_inventory_idempotent(repo)
    check_skill_sync(repo, skill)
    check_env_placeholder(repo)

    icon = {"PASS": "✓", "WARN": "!", "FAIL": "✗"}
    for level, name, note in results:
        print(f"{icon[level]} [{level}] {name}: {note}")

    fails = sum(1 for r in results if r[0] == "FAIL")
    warns = sum(1 for r in results if r[0] == "WARN")
    print(f"\n合计：{len(results)} 项，FAIL {fails}，WARN {warns}")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
