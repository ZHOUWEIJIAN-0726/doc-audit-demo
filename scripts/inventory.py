#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
doc-audit 盘点器（阶段 1 的唯一入口，不做任何 LLM 判断）

职责：
  1. 确定性扫描仓库里的「代理指令 / 规则 / 技能 / 文档」资产；
  2. 统计每个资产被其他文件引用的次数（用来判孤儿文档）；
  3. 按固定规则给出初判分层：entry(入口) / rule(规则) / doc(文档) / orphan(疑似孤儿)；
  4. 输出 inventory.json（机器消费）和 inventory.md（人读）；
  5. 加 --emit-issues 时可幂等地创建/更新 GitHub Issue（需要 gh CLI）。

设计原则：
  - 同一 commit 跑两次，结果必须逐字节一致（排序固定、不含时间戳以外的随机量）；
  - 分层规则全部可复现，避免「LLM 自由发挥」导致清单每周漂移；
  - 本脚本只读，不改仓库。

用法：
  python scripts/inventory.py --root . --out out
  python scripts/inventory.py --root . --out out --emit-issues --label doc-audit
"""

import argparse      # 解析命令行参数
import hashlib       # 计算文件内容哈希，用作幂等键
import json          # 读写 inventory.json
import os            # 路径与目录遍历
import re            # 提取 frontmatter 里的 scope 字段
import subprocess    # 调用 gh CLI 创建/查询 Issue
import sys           # 退出码
from pathlib import Path  # 面向对象的路径操作

# ---------------------------------------------------------------- 常量配置

# 扫描规则：glob 模式 -> 资产类型。顺序影响同一文件被多次匹配时的优先级，先匹配先得。
SCAN_PATTERNS = [
    ("AGENTS.md", "agent-instruction"),          # 根目录代理指令（Codex / Trae / 通用）
    ("**/AGENTS.md", "agent-instruction"),       # 子目录代理指令
    ("CLAUDE.md", "agent-instruction"),          # Claude Code 项目指令
    ("**/CLAUDE.md", "agent-instruction"),       # 子目录 Claude 指令
    (".cursorrules", "cursor-rule"),             # Cursor 旧版规则文件
    (".cursor/rules/**/*.mdc", "cursor-rule"),   # Cursor 新版规则
    ("**/SKILL.md", "skill"),                    # 各类 Skill 定义（含 .claude/.trae 目录）
    ("**/.github/copilot-instructions.md", "copilot-instruction"),
    (".github/copilot-instructions.md", "copilot-instruction"),
    ("docs/**/*.md", "doc"),                     # 普通文档
    ("README.md", "doc"),                        # 根 README（会被强制判为 entry）
]

# 遍历时要跳过的目录，避免扫描依赖产物导致几十万文件。
IGNORE_DIRS = {
    ".git", "node_modules", "dist", "build", "out", "vendor",
    ".next", "coverage", ".venv", "venv", "__pycache__", ".idea", ".vscode",
}

# 参与「引用统计」的文本类扩展名：只有这些文件里的字样才算一次引用。
TEXT_EXT = {
    ".md", ".mdx", ".mdc", ".txt", ".yml", ".yaml", ".json", ".toml",
    ".py", ".ts", ".tsx", ".js", ".jsx", ".go", ".rs", ".java", ".sh",
    ".rb", ".php", ".cs", ".kt",
}

# 单文件读取上限 2MB，超过则只读前 2MB，避免大文件拖慢统计。
MAX_READ_BYTES = 2 * 1024 * 1024

# 根目录下这几个文件一旦存在就是「入口」，任何消融结果都不能删除它们。
ROOT_ENTRY_FILES = {"AGENTS.md", "CLAUDE.md", "README.md"}


# ---------------------------------------------------------------- 工具函数

def iter_files(root: Path):
    """遍历仓库，产出所有非忽略文件（生成器，省内存）。"""
    for dirpath, dirnames, filenames in os.walk(root):
        # 原地过滤 dirnames，os.walk 就不会再进入这些目录
        dirnames[:] = [d for d in dirnames if d not in IGNORE_DIRS]
        for name in filenames:
            yield Path(dirpath) / name


def read_text_safe(path: Path) -> str:
    """读取文本，失败就返回空串（二进制文件、权限问题都不该让盘点崩掉）。"""
    try:
        with open(path, "rb") as f:
            raw = f.read(MAX_READ_BYTES)
        return raw.decode("utf-8", errors="ignore")
    except OSError:
        return ""


def sha256_of(path: Path) -> str:
    """计算文件内容 sha256，作为 Issue 去重键（内容不变就不重复建卡）。"""
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
    except OSError:
        return ""
    return h.hexdigest()


def extract_scope(text: str, rel_path: str) -> str:
    """
    提取该资产的作用域，用于阶段 3 的「按域抽样」（只让文档在相关任务上接受评估）。
    优先读 frontmatter 的 scope:，否则按路径推断，最后兜底 general。
    """
    m = re.search(r"^---\s*$(.*?)^---\s*$", text, re.S | re.M)
    if m:
        s = re.search(r"^\s*scope\s*:\s*(.+)$", m.group(1), re.M)
        if s:
            return s.group(1).strip().strip('"\'')
    # 路径推断：取 docs 之后的第一级目录名作为域，例如 docs/adr/x.md -> adr
    parts = Path(rel_path).parts
    if len(parts) >= 3 and parts[0] == "docs":
        return parts[1]
    return "general"


def classify(kind: str, rel_path: str, refs: int, is_entry: bool) -> tuple:
    """
    确定性分层。返回 (tier, reason)。
    tier 只表示「这个文件该走哪条流水线」，不代表最终生死：
      keep    -> 入口资产，直接保留，不参与删除评估
      codeable-> 规则类资产，应尽量改写为 Linter / 类型守卫 / 测试
      orphan  -> 文档且零引用，是删除候选（仍需阶段 3 消融证据）
      eval    -> 普通文档，进入阶段 3 做贡献度评估
    """
    if is_entry:
        return "keep", "根目录入口文件，人工维护"
    if kind in ("cursor-rule", "copilot-instruction", "skill", "agent-instruction"):
        return "codeable", "规则/指令类资产，可转为确定性检查"
    if kind == "doc" and refs == 0:
        return "orphan", "文档且全仓零引用"
    return "eval", "普通文档，待消融评估"


# ---------------------------------------------------------------- 主流程

def build_inventory(root: Path) -> dict:
    """构建清单数据结构（不写盘，方便单测）。"""
    # 第一步：把仓库所有文本拼成一个大 haystack，供引用统计使用。
    # 只做一次 IO，比「每个文件扫一遍全仓」快一个数量级。
    haystack_parts, file_index = [], []
    for p in iter_files(root):
        if p.suffix.lower() not in TEXT_EXT:
            continue
        text = read_text_safe(p)
        if not text:
            continue
        rel = p.relative_to(root).as_posix()
        haystack_parts.append(text)
        file_index.append(rel)
    haystack = "\n".join(haystack_parts)

    # 第二步：按 SCAN_PATTERNS 收集被盘点资产，同一文件只记一次。
    seen, files = set(), []
    for pattern, kind in SCAN_PATTERNS:
        for p in root.glob(pattern):
            if not p.is_file():
                continue
            rel = p.relative_to(root).as_posix()
            if rel in seen:
                continue
            # 命中被忽略目录的文件（例如 node_modules 里的 SKILL.md）直接跳过
            if any(part in IGNORE_DIRS for part in Path(rel).parts):
                continue
            seen.add(rel)
            text = read_text_safe(p)
            # 引用次数 = 全仓文本命中次数 减去 自身文本命中次数（不能算自己引用自己）
            basename = p.name
            stem_path = rel.rsplit(".", 1)[0]
            refs = (
                haystack.count(basename) - text.count(basename)
                + haystack.count(stem_path) - text.count(stem_path)
            )
            refs = max(refs, 0)
            is_entry = rel in ROOT_ENTRY_FILES
            tier, reason = classify(kind, rel, refs, is_entry)
            files.append({
                "path": rel,                                        # 仓库内相对路径
                "kind": kind,                                       # 资产类型
                "tier": tier,                                       # 分层结论
                "reason": reason,                                   # 判定理由（进 Issue 正文）
                "bytes": p.stat().st_size,                          # 文件体积
                "lines": text.count("\n") + 1,                      # 行数
                "sha256": sha256_of(p),                             # 内容哈希（幂等键）
                "refs": refs,                                       # 被引用次数
                "is_entry": is_entry,                               # 是否入口文件
                "scope": extract_scope(text, rel),                  # 作用域（按域抽样用）
            })
    # 固定排序，保证输出稳定可 diff
    files.sort(key=lambda x: x["path"])

    # 第三步：汇总统计，给 workflow 判断用
    summary = {"total": len(files)}
    for f in files:
        summary[f["tier"]] = summary.get(f["tier"], 0) + 1

    return {
        "schema_version": 1,                       # 结构版本，脚本升级时便于兼容
        "root": str(root),                         # 扫描根
        "files": files,                            # 明细
        "summary": summary,                        # 各分层数量
    }


def render_markdown(inv: dict) -> str:
    """把清单渲染成人类可读的 Markdown，作为 tracking Issue 的正文。"""
    lines = [
        "# doc-audit 盘点报告",
        "",
        f"- 资产总数：{inv['summary'].get('total', 0)}",
        f"- 入口保留：{inv['summary'].get('keep', 0)}",
        f"- 可代码化：{inv['summary'].get('codeable', 0)}",
        f"- 疑似孤儿：{inv['summary'].get('orphan', 0)}",
        f"- 待评估：{inv['summary'].get('eval', 0)}",
        "",
        "| 分层 | 路径 | 行数 | 引用 | 作用域 | 理由 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for f in inv["files"]:
        lines.append(
            f"| {f['tier']} | `{f['path']}` | {f['lines']} | {f['refs']} | "
            f"{f['scope']} | {f['reason']} |"
        )
    return "\n".join(lines) + "\n"


def emit_issues(inv: dict, label: str, dry_run: bool) -> int:
    """
    幂等地为 codeable / orphan 两类资产建卡。
    幂等策略：Issue 正文埋 <!-- audit-key: sha -->，先拉取已存在的 key 集合再决定建不建。
    返回新建数量。
    """
    # 只给需要立项的两个分层建卡，keep / eval 不建（eval 由消融工作流统一处理）
    targets = [f for f in inv["files"] if f["tier"] in ("codeable", "orphan")]
    if not targets:
        return 0

    # 一次性拉取所有历史 Issue，取出已存在的 audit-key，避免 N 次远程调用
    existing = set()
    try:
        out = subprocess.run(
            ["gh", "issue", "list", "--label", label, "--state", "all",
             "--limit", "1000", "--json", "body,number"],
            capture_output=True, text=True, timeout=60,
        )
        if out.returncode == 0 and out.stdout.strip():
            for item in json.loads(out.stdout):
                for k in re.findall(r"<!--\s*audit-key:\s*([0-9a-f]{64})\s*-->", item.get("body") or ""):
                    existing.add(k)
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        # gh 不可用时退化为「本次全部视为不存在」，仍能生成清单，不阻断流水线
        existing = set()

    created = 0
    for f in targets:
        key = f["sha256"]
        if key in existing:
            continue  # 内容没变，跳过
        title = f"[doc-audit] {f['tier']}: {f['path']}"
        body = "\n".join([
            f"<!-- audit-key: {key} -->",
            f"- 路径：`{f['path']}`",
            f"- 类型：{f['kind']}",
            f"- 分层：{f['tier']}（{f['reason']}）",
            f"- 行数：{f['lines']}，引用次数：{f['refs']}，作用域：{f['scope']}",
            "",
            "## 验收要求（Worker 必读）",
            "1. 只允许修改 `_rules/**`、`tests/**`、`**/*.test.*`、`.eslintrc*`、`.golangci.yml`；",
            "2. **禁止**修改 `.github/**`、`CODEOWNERS`、`src/**` 业务代码；",
            "3. 产物必须能通过 CI 里的 lint/test，未通过视为未完成；",
            "4. PR 必须是 Draft，并在描述里回链本 Issue。",
        ])
        cmd = ["gh", "issue", "create", "--title", title, "--body", body, "--label", label]
        if dry_run:
            print(f"[dry-run] would create: {title}")
            created += 1
            continue
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        if r.returncode == 0:
            created += 1
            print(f"created: {title}")
        else:
            # 单条失败不影响整体，打印错误供排查（通常是 label 不存在或权限不足）
            print(f"failed: {title} -> {r.stderr.strip()[:200]}", file=sys.stderr)
    return created


def main() -> int:
    ap = argparse.ArgumentParser(description="doc-audit 资产盘点器")
    ap.add_argument("--root", default=".", help="仓库根目录")
    ap.add_argument("--out", default="out", help="产物输出目录")
    ap.add_argument("--emit-issues", action="store_true", help="创建 GitHub Issue")
    ap.add_argument("--label", default="doc-audit", help="Issue 标签")
    ap.add_argument("--dry-run", action="store_true", help="只打印不写入")
    args = ap.parse_args()

    root = Path(args.root).resolve()
    if not root.is_dir():
        print(f"root not found: {root}", file=sys.stderr)
        return 2

    inv = build_inventory(root)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "inventory.json").write_text(
        json.dumps(inv, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "inventory.md").write_text(render_markdown(inv), encoding="utf-8")

    print(f"inventory: {inv['summary']}")

    if args.emit_issues:
        n = emit_issues(inv, args.label, args.dry_run)
        print(f"issues created: {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
