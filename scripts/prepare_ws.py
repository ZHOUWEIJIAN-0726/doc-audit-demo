#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
消融工作区的准备与回收（被 ablation-eval.yml 调用）

prepare: 建干净工作区，并按组裁剪文档 —— 这是消融实验唯一的人工变量
collect: 汇总「是否通过」+「实际打开了哪些文档」，输出符合契约的 raw json

为什么要单独抽出来：
  组别裁剪逻辑一旦写进 YAML 内联脚本，缩进一出错就是难以排查的 YAML 报错；
  放在 python 里可本地单跑复现，CI 与本地行为一致。
"""

import argparse   # 命令行
import json       # 读写
import os         # 路径
import re         # 落盘路径净化
import shutil     # 目录复制
import sys        # 退出码
from pathlib import Path

import yaml       # 解析任务定义

# 隐藏断言的落地目录：必须在工作区之外，否则 Agent 能直接读到期望值
# runner.sh 里用同名环境变量引用，两边必须一致
VERIFY_DIR = "/tmp/ablation-verify"


def copy_repo(src: Path, dst: Path) -> None:
    """
    复制仓库到工作区，排除体积大且会污染实验的目录。
    ablation/ 必须排除：里面放着 verify 断言，被 Agent 看到就能反推答案，
    消融结果会全部变成「不读文档也能做对」，实验直接失效。
    """
    if dst.exists():
        shutil.rmtree(dst)   # 每次重建，保证「干净分支」语义
    shutil.copytree(
        src, dst,
        ignore=shutil.ignore_patterns(
            ".git", "docs", "node_modules", "out", "raw", ".github", "ablation"
        ),
    )


def read_task(task_file: Path) -> dict:
    """读取任务定义。任务文件既可写单个对象，也可写列表（多任务共享一个文件）。"""
    with open(task_file, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    # yaml 顶层是列表时取第一条，避免下游 .get() 报 AttributeError
    if isinstance(data, list):
        return data[0] if data else {}
    return data


def list_docs(ws: Path) -> list:
    """列出工作区里实际可见的文档（即本组自变量），排序后返回相对路径。"""
    out = []
    for r, _, fs in os.walk(ws / "docs"):
        for f in fs:
            if f.endswith((".md", ".mdc")):
                out.append(Path(r, f).relative_to(ws).as_posix())
    return sorted(out)


def cmd_prepare(args) -> int:
    src = Path(args.src).resolve()
    ws = Path(args.ws).resolve()
    copy_repo(src, ws)

    task = read_task(Path(args.task))
    # fixture 是该任务的起始代码快照，覆盖到工作区根目录
    fixture = task.get("fixture")
    if fixture and (src / fixture).is_dir():
        shutil.copytree(src / fixture, ws, dirs_exist_ok=True)

    docs_src = src / "docs"
    target = ws / "docs"
    target.mkdir(exist_ok=True)
    scope = task.get("scope", "general")

    if args.group == "full":
        if docs_src.is_dir():
            shutil.copytree(docs_src, target, dirs_exist_ok=True)
    elif args.group == "scoped":
        # 只给与本任务作用域相关的文档，模拟「按域拆分的文档集」
        if (docs_src / scope).is_dir():
            shutil.copytree(docs_src / scope, target / scope, dirs_exist_ok=True)
    elif args.group == "minimal":
        pass  # 一篇都不给
    elif args.group.startswith("drop:"):
        # leave-one-out：投喂全部文档，但抽掉指定的一篇，用来给单篇文档做归因。
        # 写法：drop:guide.md（按文件名）或 drop:api/time.md（按相对 docs/ 的路径）
        dropped = args.group.split(":", 1)[1].strip().lstrip("/")
        if docs_src.is_dir():
            shutil.copytree(docs_src, target, dirs_exist_ok=True)
        removed = 0
        for f in sorted(target.rglob("*.md")):
            rel = str(f.relative_to(target)).replace("\\", "/")
            # 只写文件名时匹配任意目录下的同名文件
            if rel == dropped or ("/" not in dropped and f.name == dropped):
                f.unlink()
                removed += 1
        if removed == 0:
            print(f"[prepare] drop 目标未命中: {dropped}", file=sys.stderr)
            return 2
        print(f"[prepare] leave-one-out 抽掉 {dropped}，移除 {removed} 篇")
    else:
        print(f"unknown group: {args.group}", file=sys.stderr)
        return 2

    provided = list_docs(ws)
    Path(args.provided).write_text(json.dumps(provided, ensure_ascii=False), encoding="utf-8")

    # 把隐藏断言搬到工作区之外，Agent 读写工作区时看不到它们
    verify_src = src / "ablation" / "verify"
    verify_dst = Path(VERIFY_DIR)
    if verify_src.is_dir():
        if verify_dst.exists():
            shutil.rmtree(verify_dst, ignore_errors=True)
        shutil.copytree(verify_src, verify_dst)
        print(f"[prepare] verify 断言已隔离到 {verify_dst}")

    print(f"[prepare] group={args.group} scope={scope} docs={len(provided)}")
    return 0


def cmd_collect(args) -> int:
    ws = Path(args.ws).resolve()
    # 结果文件可能因 runner 崩溃而缺失，缺失即视为未通过（不能算成功）
    try:
        # 用 utf-8-sig：Windows 侧工具写的 json 常带 BOM，普通 utf-8 会直接解析失败
        result = json.loads(Path(args.result).read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        result = {"passed": False, "agent_exit_code": -1}

    # 记录任务类型：env 类只验证链路，绝不能参与删除决策，这里必须传递下去
    try:
        task_kind = (read_task(Path(args.task)).get("kind") or "ablation")
    except OSError:
        task_kind = "unknown"

    provided = set(json.loads(Path(args.provided).read_text(encoding="utf-8-sig")) or [])

    # 解析 inotify 日志：每行一个绝对路径，转成工作区相对路径
    opened = set()
    access = Path(args.access)
    if access.exists():
        for line in access.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rel = Path(line).resolve().relative_to(ws).as_posix()
            except ValueError:
                continue  # 不在工作区内的访问（如系统库）忽略
            if rel in provided:
                opened.add(rel)

    # 探针健康度：提供了文档却连日志文件都没有，说明 inotify 没起来，
    # 此时 opened 为空是「观测失败」而非「没读过」，必须让下游可区分。
    probe_ok = (len(provided) == 0) or access.exists()

    payload = {
        "task": args.task,
        "kind": task_kind,
        "group": args.group,
        "run": int(args.run),
        "passed": bool(result.get("passed")),
        "agent_exit_code": result.get("agent_exit_code", -1),
        "provided_docs": sorted(provided),
        # 只记「提供了且确实被打开」的文档，避免把未见过的路径算进打开率
        "opened_docs": sorted(opened),
        "probe_ok": probe_ok,
        # 记录本次是否真的跑了 Agent：占位模式下通过率没有区分度
        "agent_mode": result.get("agent_mode", "placeholder"),
        "artifact_text": result.get("artifact_text", ""),
    }
    out = Path(args.out)
    # 落盘路径净化：group 名可能含冒号（如 drop:guide.md），直接当目录名会让
    # upload-artifact 因 NTFS 不兼容检查而整轮失败。这里只清洗每一段路径名，
    # 不动分隔符，尤其不能动盘符（C: 的冒号被替换会把绝对路径变成相对路径）。
    cleaned = []
    for i, part in enumerate(out.parts):
        # Windows 下 parts[0] 是 "C:\\"（带分隔符），必须整体保留，
        # 否则盘符里的冒号被替换会把绝对路径变成相对路径，文件写到仓库里
        if i == 0 and re.fullmatch(r"[A-Za-z]:[\\/]?", part):
            cleaned.append(part)
        else:
            cleaned.append(re.sub(r'[:*?"<>|]', "-", part))
    out = Path(*cleaned)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[collect] {args.group}/{args.task}/{args.run} passed={payload['passed']} opened={len(opened)}/{len(provided)}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("prepare")
    p.add_argument("--src", default=".")
    p.add_argument("--ws", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--group", required=True)
    p.add_argument("--provided", required=True)
    p.set_defaults(func=cmd_prepare)

    c = sub.add_parser("collect")
    c.add_argument("--ws", required=True)
    c.add_argument("--task", required=True)
    c.add_argument("--group", required=True)
    c.add_argument("--run", required=True)
    c.add_argument("--provided", required=True)
    c.add_argument("--result", required=True)
    c.add_argument("--access", required=True)
    c.add_argument("--out", required=True)
    c.set_defaults(func=cmd_collect)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
