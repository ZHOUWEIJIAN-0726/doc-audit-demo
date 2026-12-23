#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
盲评辅助器：匿名化 + 独立模型打分

核心约束：删除决策不依赖本脚本（见 scripts/aggregate.py）。
本脚本只回答「通过的运行是靠规则还是靠运气」，用于给出 keep 的降级信号。

两个子命令：
  anonymize --raw raw --out blind   把原始结果抹成 blind.jsonl（去组名/任务名/分支名）
  judge    --blind blind.jsonl --out judged.json
           用两个不同厂商的模型独立打分；未配置密钥时输出 skipped，不阻断流水线
"""

import argparse    # 命令行
import hashlib     # 生成盲 ID
import json        # 读写
import os          # 读环境变量
import sys         # 退出码
import urllib.request  # 免第三方依赖调用 OpenAI 兼容接口
from pathlib import Path

# 盲 ID 的生成前缀，改动它会让历史 mapping 失效，不要随意改
ID_NAMESPACE = "ablation-v1"


def blind_id(group: str, task: str, run: int) -> str:
    """确定性盲 ID：同一 (组, 任务, 轮次) 永远得到同一 ID，两端可各自重算，无需传 mapping。"""
    raw = f"{ID_NAMESPACE}|{group}|{task}|{run}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:8]


def cmd_anonymize(args) -> int:
    """把 raw/ 下的结果转成盲评输入，只保留判定与产物文本，不含任何标识性字段。"""
    rows = []
    for p in sorted(Path(args.raw).rglob("*.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not all(k in d for k in ("task", "group", "passed")):
            continue
        rows.append({
            "blind_id": blind_id(d["group"], d["task"], int(d.get("run", 0))),
            "passed": bool(d["passed"]),
            # 产物文本（如 agent 最终说明、diff）若有则带上，无则为空串
            "artifact": (d.get("artifact_text") or "")[:8000],
        })
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"anonymized {len(rows)} cases -> {out}")
    return 0


def call_model(base: str, key: str, model: str, prompt: str) -> dict:
    """调一次 OpenAI 兼容接口，返回解析后的 JSON；失败抛异常由上层兜住。"""
    body = json.dumps({
        "model": model,
        "temperature": 0,                     # 温度固定 0，减少评分抖动
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": "你是严格的代码评审者，只输出 JSON。"},
            {"role": "user", "content": prompt},
        ],
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{base.rstrip('/')}/chat/completions",
        data=body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"},
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return json.loads(data["choices"][0]["message"]["content"])


def cmd_judge(args) -> int:
    """双模型独立打分，并计算一致率。未配置密钥时安全跳过。"""
    base = os.environ.get("JUDGE_BASE_URL", "")
    key = os.environ.get("JUDGE_API_KEY", "")
    models = [m for m in (os.environ.get("JUDGE_MODEL_A"), os.environ.get("JUDGE_MODEL_B")) if m]

    cases = [json.loads(l) for l in Path(args.blind).read_text(encoding="utf-8").splitlines() if l.strip()]
    if not (base and key and len(models) >= 2):
        # 没配好密钥时不失败：产出 skipped，report 阶段会标注「盲评未运行」
        Path(args.out).write_text(json.dumps({"status": "skipped", "cases": []}, ensure_ascii=False), encoding="utf-8")
        print("judge skipped: JUDGE_BASE_URL / JUDGE_API_KEY / JUDGE_MODEL_A|B 未完整配置")
        return 0

    rubric = Path(args.rubric).read_text(encoding="utf-8") if Path(args.rubric).exists() else ""
    results, agree, total = [], 0, 0
    for c in cases:
        prompt = (
            f"{rubric}\n\n待评产物：\n```\n{c['artifact']}\n```\n"
            '按量表打分，输出 {"scores":{"constraint":0-3,"minimality":0-3,"explainability":0-3},"note":"..."}'
        )
        per = []
        for m in models[:2]:
            try:
                per.append(call_model(base, key, m, prompt))
            except Exception as e:  # 单模型失败不应毁掉整份报告
                per.append({"error": str(e)[:200]})
        # 一致率只看「约束遵从」维度，分差 <=1 视为一致
        if len(per) == 2 and "error" not in per[0] and "error" not in per[1]:
            total += 1
            a = per[0].get("scores", {}).get("constraint", -9)
            b = per[1].get("scores", {}).get("constraint", -9)
            if abs(a - b) <= 1:
                agree += 1
        results.append({"blind_id": c["blind_id"], "judges": per})

    payload = {
        "status": "ok",
        "agreement": round(agree / total, 3) if total else 0.0,
        "cases": results,
    }
    Path(args.out).write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"judged {len(cases)} cases, agreement={payload['agreement']}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("anonymize")
    a.add_argument("--raw", required=True)
    a.add_argument("--out", required=True)
    a.set_defaults(func=cmd_anonymize)

    j = sub.add_parser("judge")
    j.add_argument("--blind", required=True)
    j.add_argument("--out", required=True)
    j.add_argument("--rubric", default="ablation/rubric.md")
    j.set_defaults(func=cmd_judge)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
