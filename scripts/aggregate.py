#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
消融结果汇总器（阶段 3 的判定大脑）

输入：raw/ 目录下每个 job 产出的 JSON，形如
  {"task": "fix-import", "group": "full", "run": 1,
   "passed": true, "provided_docs": ["a.md","b.md"], "opened_docs": ["a.md"]}

输出：
  report.json  机器可读结论（供 Mira 渲染、供阶段 4 建卡）
  report.md    人读报告（贴到 Issue / PR 评论）

判定口径（全部写死在代码里，评审时可逐条核对）：
  1. open_rate      = 该文档在 k 次运行中被打开的比例（取组内均值）
  2. pass_rate      = 该组该任务的通过率
  3. delta_pp       = full 组与 minimal 组的配对通过率差（百分点）
  4. delta 的 95% CI 用配对 bootstrap 估计（固定随机种子，结果可复现）
  5. 结论：
     - 样本不足（配对样本 < MIN_PAIRS）          -> needs_more_data
     - open_rate <= 阈值 且 CI 上界 <= 阈值      -> delete_candidate
     - 否则                                      -> keep
"""

import argparse   # 命令行参数
import json       # 读写 json
import math       # 开方，算置信区间
import random     # bootstrap 抽样（固定种子）
import sys        # 退出码
from collections import defaultdict  # 分组聚合
from pathlib import Path             # 路径

# 统计所需的最小配对样本数：少于 5 组时结论不可信，统一要求补跑。
MIN_PAIRS = 5

# bootstrap 重复次数：2000 次足够稳定，且耗时可控。
BOOTSTRAP_N = 2000

# 固定随机种子，保证同一输入得到同一置信区间（可复现性）
SEED = 20260101


def wilson_interval(p: float, n: int, z: float = 1.96) -> tuple:
    """
    Wilson 得分区间：小样本下比正态近似更可靠。
    返回 (下界, 上界)，n=0 时返回 (0,1) 表示完全不确定。
    """
    if n <= 0:
        return 0.0, 1.0
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, center - half), min(1.0, center + half)


def load_raw(raw_dir: Path) -> list:
    """读取 raw/ 下所有结果文件，跳过解析失败的文件（坏一个不该毁全部）。"""
    rows = []
    for p in sorted(raw_dir.rglob("*.json")):
        try:
            # utf-8-sig 兼容 Windows 记事本/PowerShell 写出的带 BOM 文件
            data = json.loads(p.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            print(f"skip bad file: {p}", file=sys.stderr)
            continue
        # 只接受契约字段齐全的记录
        if all(k in data for k in ("task", "group", "passed")):
            rows.append(data)
    return rows


def paired_delta_ci(pairs: list) -> tuple:
    """
    配对差 (full - minimal) 的 bootstrap 95% 置信区间。
    pairs: [(full_passed, minimal_passed), ...]，长度 = 配对样本数
    """
    rng = random.Random(SEED)
    diffs = []
    n = len(pairs)
    for _ in range(BOOTSTRAP_N):
        # 有放回重采样 n 个配对样本
        sample = [pairs[rng.randrange(n)] for _ in range(n)]
        # 每组通过率之差（1/0 均值即通过率）
        f = sum(1 for a, _ in sample if a) / n
        m = sum(1 for _, b in sample if b) / n
        diffs.append(f - m)
    diffs.sort()
    lo = diffs[int(0.025 * (BOOTSTRAP_N - 1))]
    hi = diffs[int(0.975 * (BOOTSTRAP_N - 1))]
    return lo * 100.0, hi * 100.0  # 转成百分点


def analyse(rows: list, open_max: float, delta_max_pp: float, min_pairs: int) -> dict:
    """按任务 + 文档维度做汇总，产出每个文档的结论。"""
    # by_task[task][group][run] -> 记录，便于配对
    by_task = defaultdict(lambda: defaultdict(dict))
    for r in rows:
        by_task[r["task"]][r["group"]][r.get("run", 0)] = r

    # docs_stat[path] = {"open_hits":n, "open_total":n}
    docs_stat = defaultdict(lambda: {"open_hits": 0, "open_total": 0})
    pairs_all = []          # 全局配对样本（用于整体 Δ）
    per_task = []           # 每个任务的明细，报告里展示

    for task, groups in sorted(by_task.items()):
        # 该任务在每组下的通过率
        rates = {}
        for g, runs in groups.items():
            if runs:
                rates[g] = sum(1 for x in runs.values() if x["passed"]) / len(runs)

        # 统计每个文档被打开的次数（分母 = 出现该文档的运行次数）
        for g, runs in groups.items():
            for x in runs.values():
                provided = set(x.get("provided_docs") or [])
                opened = set(x.get("opened_docs") or [])
                for d in provided:
                    docs_stat[d]["open_total"] += 1
                    if d in opened:
                        docs_stat[d]["open_hits"] += 1

        # full vs minimal 配对：同 run 编号配对，样本利用率最高
        f_runs, m_runs = groups.get("full", {}), groups.get("minimal", {})
        for run_id in sorted(set(f_runs) & set(m_runs)):
            pair = (bool(f_runs[run_id]["passed"]), bool(m_runs[run_id]["passed"]))
            pairs_all.append(pair)

        per_task.append({
            "task": task,
            "rates": {g: round(v * 100, 1) for g, v in rates.items()},
            "pairs": len(set(f_runs) & set(m_runs)),
        })

    # ---------- leave-one-out 单篇归因 ----------
    # 整体 Δ 只能回答「这批文档整体有没有用」，无法归因到单篇。
    # 对每个 drop:<doc> 组，用同 run 编号配对比较 full 与 drop 的通过率差：
    #   显著为正 → 抽掉它变差，这篇有独特贡献（essential）
    #   跨 0     → 抽掉没影响，对当前任务集是冗余的（redundant）
    #   显著为负 → 抽掉反而更好，这篇在误导（harmful，最该优先处理）
    loo = []
    all_groups = {x["group"] for x in rows if x.get("group")}
    for g in sorted(g for g in all_groups if str(g).startswith("drop:")):
        doc = str(g).split(":", 1)[1]
        pairs = []
        for task, groups in sorted(by_task.items()):
            f_runs, d_runs = groups.get("full", {}), groups.get(g, {})
            for run_id in sorted(set(f_runs) & set(d_runs)):
                pairs.append((bool(f_runs[run_id]["passed"]), bool(d_runs[run_id]["passed"])))
        if len(pairs) < 3:
            loo.append({"doc": doc, "group": g, "delta_pp": None, "ci_pp": None,
                        "pairs": len(pairs), "verdict": "needs_more_data"})
            continue
        lo, hi = paired_delta_ci(pairs)
        point = (sum(1 for a, _ in pairs if a) - sum(1 for _, b in pairs if b)) / len(pairs) * 100
        if hi < 0:
            verdict = "harmful"       # 抽掉反而更好：这篇在误导读者
        elif lo > 0:
            verdict = "essential"     # 抽掉明显变差：有独特贡献
        else:
            verdict = "redundant"     # 抽掉没影响：对当前任务集冗余
        loo.append({
            "doc": doc, "group": g,
            "delta_pp": round(point, 2),
            "ci_pp": [round(lo, 2), round(hi, 2)],
            "pairs": len(pairs),
            "verdict": verdict,
        })

    # 整体 Δ 与区间（样本不足时给 None，避免给出假精确的结论）
    if len(pairs_all) >= min_pairs:
        d_lo, d_hi = paired_delta_ci(pairs_all)
        d_point = (sum(1 for a, _ in pairs_all if a) - sum(1 for _, b in pairs_all if b)) / len(pairs_all) * 100
    else:
        d_lo = d_hi = d_point = None

    # 探针健康度：提供了文档却采集不到访问日志的运行，其 open_rate 不可信。
    # 超过 20% 的运行探针异常时，整轮判定降级为 needs_more_data，绝不允许据此删除。
    probe_runs = [r for r in rows if r.get("provided_docs")]
    probe_bad = sum(1 for r in probe_runs if not r.get("probe_ok", True))
    probe_ratio = (probe_bad / len(probe_runs)) if probe_runs else 0.0
    probe_healthy = probe_ratio <= 0.2

    # 任务类型检查：env 类任务只验证链路，通过率恒为真，用它算 Δ 会得出
    # 「所有文档都没贡献」的错误结论。只要混入非 ablation 任务，整轮禁用删除结论。
    kinds = {r.get("kind", "ablation") for r in rows}
    ablation_only = kinds <= {"ablation"}

    # Agent 真实性检查：占位模式下没有 Agent 介入，通过率只反映「初始状态是否已通过」，
    # 拿它算 Δ 会得出「所有文档都没贡献」的错误结论，必须整轮禁用删除建议。
    agent_real = any(r.get("agent_mode") in ("claude", "real") for r in rows)

    # 逐个文档给结论
    decisions = []
    for path, st in sorted(docs_stat.items()):
        total = st["open_total"]
        rate = (st["open_hits"] / total) if total else 0.0
        r_lo, r_hi = wilson_interval(rate, total)
        if not ablation_only:
            verdict = "needs_more_data"
            why = f"任务集含 {sorted(kinds - {'ablation'})} 类型，仅用于链路验证"
        elif not agent_real:
            verdict = "needs_more_data"
            why = "本次为占位模式，未调用真实 Agent，通过率无区分度"
        elif not probe_healthy:
            verdict = "needs_more_data"
            why = f"探针异常率 {probe_ratio:.0%}，打开率不可信"
        elif len(pairs_all) < min_pairs:
            verdict, why = "needs_more_data", f"配对样本 {len(pairs_all)} < {min_pairs}"
        elif rate <= open_max and d_hi is not None and d_hi <= delta_max_pp:
            verdict = "delete_candidate"
            why = f"打开率 {rate:.0%} ≤ {open_max:.0%}，且 Δ 上界 {d_hi:.1f}pp ≤ {delta_max_pp}pp"
        else:
            verdict = "keep"
            why = f"打开率 {rate:.0%}，Δ 区间 [{d_lo:.1f}, {d_hi:.1f}]pp" if d_hi is not None else "样本不足"
        decisions.append({
            "path": path,
            "open_rate": round(rate, 3),
            "open_rate_ci": [round(r_lo, 3), round(r_hi, 3)],
            "samples": total,
            "verdict": verdict,
            "reason": why,
        })

    # 任务有效性自检：minimal 组不投喂任何文档，若仍能高比例通过，
    # 说明这个任务考的是模型的常识而不是文档，它对 Δ 没有贡献，只会稀释功效。
    by_task_group = defaultdict(lambda: defaultdict(list))
    for r in rows:
        by_task_group[r.get("task", "?")][r.get("group", "?")].append(1.0 if r.get("passed") else 0.0)
    ineffective = []
    for t, gs in by_task_group.items():
        mn = gs.get("minimal") or []
        if len(mn) >= 3:
            rate = sum(mn) / len(mn)
            if rate >= 0.8:
                ineffective.append({
                    "task": t,
                    "minimal_pass_rate": round(rate, 3),
                    "samples": len(mn),
                })
    ineffective.sort(key=lambda x: -x["minimal_pass_rate"])

    return {
        "schema_version": 1,
        "total_runs": len(rows),
        "task_kinds": sorted(kinds),
        "ablation_only": ablation_only,
        "agent_real": agent_real,
        "probe_healthy": probe_healthy,
        "probe_bad_ratio": round(probe_ratio, 3),
        "ineffective_tasks": ineffective,
        "leave_one_out": loo,
        "overall_delta_pp": None if d_point is None else round(d_point, 2),
        "overall_delta_ci_pp": None if d_lo is None else [round(d_lo, 2), round(d_hi, 2)],
        "thresholds": {"open_max": open_max, "delta_max_pp": delta_max_pp, "min_pairs": min_pairs},
        "decisions": decisions,
        "per_task": per_task,
    }


def render_md(rep: dict, judged: dict = None) -> str:
    """渲染人读报告；judged 为盲评结果，有则追加辅助结论段。"""
    lines = [
        "# 消融评估报告",
        "",
        f"- 运行总数：{rep['total_runs']}",
        f"- 整体 Δ（full − minimal）：{rep['overall_delta_pp']} pp，"
        f"95% CI {rep['overall_delta_ci_pp']}",
        f"- 阈值：打开率 ≤ {rep['thresholds']['open_max']}，Δ 上界 ≤ {rep['thresholds']['delta_max_pp']} pp",
    ]
    # 探针异常时置于最显眼位置：这种情况下任何删除建议都是错的
    if not rep.get("ablation_only", True):
        lines += [
            "",
            f"> 警告：任务集包含 {rep.get('task_kinds')} 类型，本次仅验证链路，"
            "通过率不具备区分度，禁止据此删除任何文档。",
        ]
    if not rep.get("agent_real", True):
        lines += [
            "",
            "> 警告：本次运行未调用真实 Agent（占位模式），通过率不具备区分度，"
            "禁止据此删除任何文档。",
        ]
    if not rep.get("probe_healthy", True):
        lines += [
            "",
            f"> 警告：探针异常率 {rep.get('probe_bad_ratio', 0):.0%}，打开率不可信。"
            "本轮全部判为 needs_more_data，禁止据此删除任何文档。",
        ]
    lines += [
        "",
        "## 文档结论",
        "",
        "| 结论 | 文档 | 打开率 | 95% CI | 样本 | 依据 |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for d in rep["decisions"]:
        ci = d["open_rate_ci"]
        lines.append(
            f"| {d['verdict']} | `{d['path']}` | {d['open_rate']:.0%} | "
            f"[{ci[0]:.0%}, {ci[1]:.0%}] | {d['samples']} | {d['reason']} |"
        )
    lines += ["", "## 任务通过率", "", "| 任务 | full | scoped | minimal | 配对数 |", "| --- | --- | --- | --- | --- |"]
    for t in rep["per_task"]:
        r = t["rates"]
        lines.append(
            f"| {t['task']} | {r.get('full', '-')}% | {r.get('scoped', '-')}% | "
            f"{r.get('minimal', '-')}% | {t['pairs']} |"
        )

    # 无效任务单列一节：这类任务留在任务集里会稀释 Δ，是下一轮必须先处理的技术债
    if rep.get("ineffective_tasks"):
        lines += [
            "",
            "## 无效任务（建议下轮移除）",
            "",
            "| 任务 | minimal 通过率 | 样本 |",
            "| --- | --- | --- |",
        ]
        for x in rep["ineffective_tasks"]:
            lines.append(f"| `{x['task']}` | {x['minimal_pass_rate']:.0%} | {x['samples']} |")
        lines += [
            "",
            "> 这些任务不投喂任何文档也能通过，说明考的是模型常识而不是文档。"
            "它们对 Δ 没有贡献，只会稀释统计功效，还会让「文档无用」的结论被高估。",
        ]

    # 单篇归因：只有当某一篇被单独抽掉时才存在，是最接近「这篇该不该删」的证据
    if rep.get("leave_one_out"):
        lines += [
            "",
            "## 单篇归因（leave-one-out）",
            "",
            "| 文档 | Δ（full − drop） | 95% CI | 配对数 | 判定 |",
            "| --- | --- | --- | --- | --- |",
        ]
        for x in rep["leave_one_out"]:
            if x["delta_pp"] is None:
                lines.append(f"| `{x['doc']}` | - | - | {x['pairs']} | {x['verdict']} |")
                continue
            ci = x["ci_pp"]
            lines.append(
                f"| `{x['doc']}` | {x['delta_pp']:+.1f} pp | "
                f"[{ci[0]:+.1f}, {ci[1]:+.1f}] | {x['pairs']} | {x['verdict']} |"
            )
        lines += [
            "",
            "> `harmful` = 抽掉后反而更好，这篇在误导；`essential` = 抽掉明显变差，有独特贡献；",
            "> `redundant` = 抽掉没影响，对当前任务集冗余，可进入归档候选（仍需结合打开率与人工判断）。",
        ]

    # 盲评只是辅助信号：一致率不足时明确写出「仅供参考」
    if judged:
        lines += ["", "## 盲评（辅助信号）", ""]
        if judged.get("status") == "skipped":
            lines.append("- 未配置评测密钥，本次未运行盲评")
        else:
            lines.append(f"- 双模型一致率：{judged.get('agreement')}")
            lines.append("- 一致率 < 0.7 时整份报告仅作参考，不得据此推进删除")
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", default="raw", help="原始结果目录")
    ap.add_argument("--out", default="report", help="报告输出目录")
    ap.add_argument("--open-max", type=float, default=0.2, help="打开率阈值")
    ap.add_argument("--delta-max-pp", type=float, default=2.0, help="Δ 上界阈值（百分点）")
    ap.add_argument("--min-pairs", type=int, default=MIN_PAIRS)
    ap.add_argument("--judged", default="", help="可选：盲评结果 judged.json，用于追加辅助结论")
    args = ap.parse_args()

    rows = load_raw(Path(args.raw))
    if not rows:
        print("no raw results found", file=sys.stderr)
        return 1

    rep = analyse(rows, args.open_max, args.delta_max_pp, args.min_pairs)

    # 盲评文件可选，缺失或损坏都不影响定量报告产出
    judged = None
    if args.judged and Path(args.judged).exists():
        try:
            judged = json.loads(Path(args.judged).read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError):
            judged = None

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "report.md").write_text(render_md(rep, judged), encoding="utf-8")

    # 统计各结论数量，便于在 CI 日志里一眼看到结果
    tally = defaultdict(int)
    for d in rep["decisions"]:
        tally[d["verdict"]] += 1
    print(f"verdicts: {dict(tally)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
