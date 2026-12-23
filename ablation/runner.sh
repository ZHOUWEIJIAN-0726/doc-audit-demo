#!/usr/bin/env bash
# ---------------------------------------------------------------
# ablation/runner.sh —— 消融工作流与你 Agent 之间的唯一契约
#
# 工作流负责「准备工作区、按组裁剪文档、记录文档访问」；
# 本脚本负责「装依赖 → 交给 Agent → 执行只读校验 → 如实返回结果」。
#
# 参数：
#   $1 task_file   ablation/tasks/env/xxx.yaml
#   $2 workspace   该 job 独占的干净工作区（文档已按组布好）
#   $3 out_json    结果输出路径，必须包含 {"passed": bool}
#
# 只需要替换「调用 Agent」那一段，其余不要动。
# ---------------------------------------------------------------
set -euo pipefail

TASK_FILE="$1"
WS="$2"
OUT_JSON="$3"

# 读取 yaml 字段。yaml 里的 null 必须转成空串，
# 否则 bash 会拿到字符串 "None" 并当成命令去执行。
read_task() {
  python - "$TASK_FILE" "$1" <<'PY'
import sys, yaml
with open(sys.argv[1], encoding="utf-8") as f:
    t = yaml.safe_load(f) or {}
v = t.get(sys.argv[2])
print("" if v is None else v)
PY
}

TASK_ID="$(read_task id)"
TASK_PROMPT="$(read_task prompt)"
SETUP_CMD="$(read_task setup)"
VERIFY_CMD="$(read_task verify)"

echo "[runner] task=$TASK_ID"

# ---------- 第 0 步：还原依赖 ----------
# 不复现依赖就直跑校验，失败原因会混进「缺少 node_modules」这类环境噪声，
# 把消融指标污染成脏数据，所以这一步失败直接判本次运行失败。
if [ -n "$SETUP_CMD" ]; then
  echo "[runner] setup: $SETUP_CMD"
  set +e
  ( cd "$WS" && bash -c "$SETUP_CMD" ) > "$WS/setup.log" 2>&1
  SETUP_CODE=$?
  set -e
  if [ "$SETUP_CODE" -ne 0 ]; then
    echo "[runner] setup failed, tail:"
    tail -n 20 "$WS/setup.log" || true
    python - "$OUT_JSON" "$TASK_ID" <<'PY'
import json, sys
json.dump({"task": sys.argv[2], "passed": False, "agent_exit_code": -2,
           "artifact_text": "setup failed"},
          open(sys.argv[1], "w", encoding="utf-8"), ensure_ascii=False)
PY
    exit 0   # 环境问题也是「观测结果」，不能把 workflow 标成错误
  fi
fi

# ---------- 第 1 步：调用 Agent（唯一需要按你们链路改写的部分） ----------
# 真实接入示例：
#   ( cd "$WS" && opencode run --print "$TASK_PROMPT" ) >> "$WS/agent.log" 2>&1
# 当前为占位：跳过 Agent，直接执行校验，用于先把流水线本身跑通。
echo "[runner] 占位模式：跳过 Agent，直接执行校验命令"
set +e
( cd "$WS" && bash -c "$VERIFY_CMD" ) > "$WS/agent.log" 2>&1
EXIT_CODE=$?
set -e

# ---------- 第 2 步：输出契约 JSON ----------
python - "$OUT_JSON" "$TASK_ID" "$EXIT_CODE" <<'PY'
import json, sys
out_path, task, code = sys.argv[1:4]
json.dump({
    "task": task,
    "passed": int(code) == 0,
    "agent_exit_code": int(code),
}, open(out_path, "w", encoding="utf-8"), ensure_ascii=False)
PY

echo "[runner] done passed=$([ "$EXIT_CODE" -eq 0 ] && echo true || echo false)"
exit 0   # 任务失败是「观测结果」，不是流水线错误，必须返回 0
