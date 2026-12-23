#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
任务集生成器：按目标仓库的真实技术栈，生成可直接执行的 ablation 任务

为什么需要它：
  ablation/tasks/ 里手写的 `npm run lint` 之类是猜的，仓库里未必有这个脚本名；
  猜错的表现是「任务永远失败」，消融结果全是噪声。本脚本只根据仓库里真实存在的
  文件与脚本名生成任务，生成不出任何任务时会明确报错，而不是产出占位。

产出两类任务：
  kind: env       环境校验。在当前仓库状态上跑现有检查，用来验证「CI → 工作区 → Agent」
                  这条链路是通的。它不参与消融统计，所以写到 ablation/tasks/env/。
  kind: ablation  真实消融。需要 fixture（带已知缺陷的代码快照），脚本只生成骨架并标注 TODO。

用法：
  python scripts/gen_tasks.py --repo . --out ablation/tasks
  python scripts/gen_tasks.py --repo . --out ablation/tasks --dry-run
"""

import argparse   # 命令行参数
import json       # 读 package.json
import sys        # 退出码
from pathlib import Path

import yaml       # 写任务文件

# 会修改文件的脚本关键字：verify 必须只读，出现这些就跳过该脚本
MUTATING_FLAGS = ("--fix", "--write", "-w ", "--updateSnapshot", "-u ")


def _yaml_dump(tasks: list, path: Path) -> None:
    """把任务列表写成 yaml，固定 allow_unicode 保证中文提示词可读。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(tasks, f, allow_unicode=True, sort_keys=False, width=1000)


def _task(tid: str, scope: str, prompt: str, verify: str, setup: str = "", kind: str = "env") -> dict:
    """构造单条任务，字段与 ablation/runner.sh 的契约保持一致。"""
    return {
        "id": tid,
        "scope": scope,          # 与文档 frontmatter 的 scope 对应，scoped 组靠它筛文档
        "kind": kind,            # env 不参与消融统计；ablation 才参与
        "fixture": None,         # None = 直接用仓库当前状态
        "setup": setup,          # 准备依赖的命令，失败即判该次运行失败
        "prompt": prompt,
        "verify": verify,        # 必须是只读命令，退出码 0 为通过
    }


def detect_node(root: Path) -> list:
    """Node/前端项目：优先用仓库里真实存在的 scripts，其次用依赖推断。"""
    pkg_path = root / "package.json"
    if not pkg_path.is_file():
        return []
    try:
        pkg = json.loads(pkg_path.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return []

    scripts = pkg.get("scripts") or {}
    deps = {**(pkg.get("dependencies") or {}), **(pkg.get("devDependencies") or {})}
    # 有 lock 文件就用 npm ci，可复现；没有就退回 npm install
    setup = "npm ci" if (root / "package-lock.json").is_file() else "npm install --no-audit --no-fund"

    tasks = []

    # lint：优先挑不带 --fix 的只读脚本，避免「自动修复后永远通过」
    for name in ("lint", "lint:check", "lint:ci", "eslint"):
        cmd = scripts.get(name, "")
        if cmd and not any(flag in cmd for flag in MUTATING_FLAGS):
            tasks.append(_task(
                "lint-clean", "lint",
                "运行 lint，修复所有告警，不要改动业务逻辑。",
                f"npm run {name}", setup,
            ))
            break

    # 类型检查：脚本名优先，其次看有没有装 typescript
    if "typecheck" in scripts:
        tasks.append(_task(
            "typecheck-clean", "types",
            "运行类型检查，修复所有类型错误，不要用 any 或 ts-ignore 绕过。",
            "npm run typecheck", setup,
        ))
    elif "typescript" in deps:
        tasks.append(_task(
            "typecheck-clean", "types",
            "运行类型检查，修复所有类型错误，不要用 any 或 ts-ignore 绕过。",
            "npx tsc --noEmit", setup,
        ))

    # 单测：vitest 默认 watch 模式，必须补 --run，否则 CI 会挂住直到超时
    test_cmd = scripts.get("test", "")
    if test_cmd:
        if "vitest" in test_cmd and "--run" not in test_cmd:
            verify = "npm test -- --run"
        else:
            verify = "npm test"
        tasks.append(_task(
            "test-green", "tests",
            "有一个单元测试失败，定位并修复实现，不要修改测试文件。",
            verify, setup,
        ))

    return tasks


def detect_python(root: Path) -> list:
    """Python 项目：根据配置文件与依赖判断可用的检查命令。"""
    has_py = (root / "pyproject.toml").is_file() or (root / "setup.py").is_file()
    has_req = (root / "requirements.txt").is_file()
    if not (has_py or has_req):
        return []

    # 配置文本用于判断装了哪些工具，避免生成不存在的命令
    conf = ""
    for name in ("pyproject.toml", "requirements.txt", "setup.cfg"):
        p = root / name
        if p.is_file():
            conf += p.read_text(encoding="utf-8", errors="ignore")

    setup = ""
    if (root / "requirements.txt").is_file():
        setup = "pip install -q -r requirements.txt"     # 还原依赖，CI 必需
    elif has_py:
        setup = "pip install -q -e ."

    tasks = []
    if "ruff" in conf or (root / ".ruff.toml").is_file():
        tasks.append(_task(
            "ruff-clean", "lint",
            "运行 ruff 检查并修复所有问题，不要用 noqa 抑制。",
            "ruff check .", setup,
        ))
    if "mypy" in conf:
        tasks.append(_task(
            "mypy-clean", "types",
            "运行 mypy，修复类型错误，不要用 type: ignore 绕过。",
            "mypy .", setup,
        ))
    # 有 tests 目录或有 pytest 配置才算有测试
    if (root / "tests").is_dir() or "pytest" in conf:
        tasks.append(_task(
            "pytest-green", "tests",
            "有测试失败，定位并修复实现，不要修改测试文件。",
            "python -m pytest -q", setup,
        ))
    return tasks


def detect_go(root: Path) -> list:
    """Go 项目：go vet 与 go test 都是只读、确定性退出码。"""
    if not (root / "go.mod").is_file():
        return []
    setup = "go mod download"
    return [
        _task("go-vet", "lint", "运行 go vet，修复所有报告的问题。", "go vet ./...", setup),
        _task("go-test", "tests", "有测试失败，修复实现，不要修改测试文件。", "go test ./...", setup),
    ]


def detect_rust(root: Path) -> list:
    """Rust 项目：clippy 用 -D warnings 把告警升级为失败，避免宽松通过。"""
    if not (root / "Cargo.toml").is_file():
        return []
    return [
        _task("clippy-clean", "lint",
              "运行 clippy，修复所有警告，不要用 #[allow] 抑制。",
              "cargo clippy --all-targets -- -D warnings", ""),
        _task("cargo-test", "tests", "有测试失败，修复实现。", "cargo test", ""),
    ]


def detect_dotnet(root: Path) -> list:
    """ .NET 项目：按是否存在测试工程决定是否生成测试任务。"""
    slns = list(root.glob("*.sln"))
    if not slns:
        return []
    tasks = [_task("dotnet-build", "build",
                   "运行 dotnet build，修复所有编译错误与警告。",
                   "dotnet build --nologo -warnaserror", "dotnet restore")]
    if list(root.glob("**/*Tests.csproj")) or list(root.glob("**/*.Test.csproj")):
        tasks.append(_task("dotnet-test", "tests",
                           "有测试失败，修复实现，不要修改测试。",
                           "dotnet test --nologo", "dotnet restore"))
    return tasks


def main() -> int:
    ap = argparse.ArgumentParser(description="按仓库技术栈生成 ablation 任务集")
    ap.add_argument("--repo", default=".", help="目标仓库根目录")
    ap.add_argument("--out", default="ablation/tasks", help="任务输出根目录")
    ap.add_argument("--dry-run", action="store_true", help="只打印不写文件")
    args = ap.parse_args()

    root = Path(args.repo).resolve()
    if not root.is_dir():
        print(f"repo not found: {root}", file=sys.stderr)
        return 2

    # 依次探测，多种技术栈并存时会合并（monorepo 常见）
    detectors = [
        ("node", detect_node), ("python", detect_python), ("go", detect_go),
        ("rust", detect_rust), ("dotnet", detect_dotnet),
    ]
    found = {}
    for name, fn in detectors:
        tasks = fn(root)
        if tasks:
            found[name] = tasks

    if not found:
        # 明确失败而不是产出占位：猜的命令只会让消融结果全是噪声
        print("未识别到任何可生成的技术栈（node/python/go/rust/dotnet）。"
              "请手写 ablation/tasks/env/*.yaml，verify 必须是只读命令。", file=sys.stderr)
        return 1

    out_root = root / args.out
    total = 0
    for name, tasks in found.items():
        target = out_root / "env" / f"{name}.yaml"
        total += len(tasks)
        print(f"[{name}] {len(tasks)} 个任务 -> {target.relative_to(root)}")
        for t in tasks:
            print(f"    - {t['id']}: {t['verify']}")
        if not args.dry_run:
            _yaml_dump(tasks, target)

    print(f"共生成 {total} 个 env 类任务。它们只验证链路，不参与消融统计。")
    print("真实消融请在 ablation/tasks/ablation/ 下补 fixture（带已知缺陷的代码快照），"
          "并把 kind 改为 ablation。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
