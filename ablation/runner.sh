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
# 任务文件允许写成列表（一个文件放多条任务），统一取第一条
if isinstance(t, list):
    t = t[0] if t else {}
v = t.get(sys.argv[2])
print("" if v is None else v)
PY
}

TASK_ID="$(read_task id)"
TASK_PROMPT="$(read_task prompt)"
SETUP_CMD="$(read_task setup)"
VERIFY_CMD="$(read_task verify)"

# 隐藏断言的路径：由 prepare_ws.py 在工作区外准备好，任务 YAML 用 $VERIFY_DIR 引用
export VERIFY_DIR="${VERIFY_DIR:-/tmp/ablation-verify}"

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

# ---------- 第 1 步：调用 Agent ----------
# 有 claude CLI 和凭证时走真实 Agent；否则退化为占位模式（只跑校验）。
# 占位模式的结果会被 aggregate.py 拦成 needs_more_data，绝不允许据此删文档。
AGENT_MODE="placeholder"
if [ -n "${ANTHROPIC_AUTH_TOKEN:-}${ANTHROPIC_API_KEY:-}" ] && command -v claude >/dev/null 2>&1; then
  AGENT_MODE="claude"
  echo "[runner] agent=claude"
  set +e
  ( cd "$WS" && claude -p "$TASK_PROMPT" --permission-mode acceptEdits --max-turns 40 ) \
    >> "$WS/agent.log" 2>&1
  AGENT_CODE=$?
  set -e
  echo "[runner] agent exit=$AGENT_CODE"
  # Agent 立刻失败（1-2 秒）通常是认证或模型名问题，把尾部日志打出来便于定位
  if [ "$AGENT_CODE" -ne 0 ]; then
    echo "[runner] agent 失败，最后 30 行："
    tail -n 30 "$WS/agent.log" 2>/dev/null || true
  fi
else
  echo "[runner] agent=placeholder（未检测到 claude CLI 或 ANTHROPIC_AUTH_TOKEN）"
fi

# ---------- 第 2 步：执行只读校验 ----------
# 无论 Agent 是否真的改了代码，成败都只由 verify 的退出码决定。
set +e
( cd "$WS" && bash -c "$VERIFY_CMD" ) > "$WS/agent.log.verify" 2>&1
EXIT_CODE=$?
set -e

# ---------- 第 3 步：输出契约 JSON ----------
python - "$OUT_JSON" "$TASK_ID" "$EXIT_CODE" "$AGENT_MODE" "$WS" <<'PY'
import json, os, sys
out_path, task, code, mode, ws = sys.argv[1:6]
# 把 Agent 输出尾部带进结果，report/artifact 里就能直接看到失败原因
tail = ""
p = os.path.join(ws, "agent.log")
if os.path.exists(p):
    with open(p, encoding="utf-8", errors="ignore") as f:
        tail = f.read()[-1500:]
json.dump({
    "task": task,
    "passed": int(code) == 0,
    "agent_exit_code": int(code),
    "agent_mode": mode,
    "artifact_text": tail,
}, open(out_path, "w", encoding="utf-8"), ensure_ascii=False)
PY

echo "[runner] done passed=$([ "$EXIT_CODE" -eq 0 ] && echo true || echo false)"
exit 0   # 任务失败是「观测结果」，不是流水线错误，必须返回 0
