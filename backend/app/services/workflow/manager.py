"""工作流管理器：创建 / 推进 / 审核 / 跳回。

跨请求状态机：群聊图没有 checkpointer，所以「等人工审核」不可能停在同一轮 SSE 里。
这里把状态落 ``work_flows`` 表，审核走独立 API；后台线程执行下一环节，前端轮询面板。

状态机（每个环节）：
    pending → running → awaiting_review
                         ├─ approve → approved（最后环节 approved = 整条流程 done）
                         └─ reject  → running（带修改意见重跑）
    任意环节可 jump 回去：目标环节 running，其后全部重置为 pending。

流程整体 status：
    running | awaiting_review | assembling | done | failed | cancelled
"""

from __future__ import annotations

import logging
import re
import threading
import time
from typing import Any, Optional

from core import database as db
from services.workflow import executor, stages as stage_defs

logger = logging.getLogger(__name__)

#: 正在后台跑环节的工作流（防止同一环节并发跑两次）
_RUNNING: set[str] = set()
_LOCK = threading.Lock()

#: 认作「要做 MV/成片」的需求关键词
_MV_HINTS = ("MV", "mv", "音乐视频", "歌词", "分镜", "成片", "mv ", "动画", "短片", "视频", "电影",
             "歌曲", "配乐", "音频", "lrc", "LRC", "BPM", "bpm")

#: 审核指令
_APPROVE = ("通过", "可以", "继续", "下一步", "没问题", "ok", "OK", "确认", "准了", "行")
_REJECT = ("驳回", "重做", "重新", "修改", "改一下", "不行", "不好", "不满意", "调整", "换掉")
_JUMP_WORDS = {
    "整体编排": "outline", "编排": "outline", "大纲": "outline",
    "设计": "design", "角色": "design", "场景": "design", "风格": "design",
    "分镜": "storyboard", "镜头": "storyboard",
    "串联": "sync", "节拍": "sync", "时间轴": "sync", "歌词": "sync",
    "拼接": "assembly", "汇总": "assembly", "成片": "assembly",
}


def looks_like_mv(text: str) -> bool:
    body = str(text or "")
    return any(hint in body for hint in _MV_HINTS)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _stage_index(flow: dict, key: str) -> int:
    return stage_defs.index_of(flow.get("stages") or [], key)


def get(flow_id: str) -> Optional[dict]:
    return db.get_work_flow(flow_id)


def active(conversation_id: str) -> Optional[dict]:
    """当前对话里还没结束的工作流。"""
    return db.latest_work_flow(conversation_id, active_only=True)


def public(flow: Optional[dict], *, full: bool = False) -> Optional[dict]:
    """给前端/管理员的视图（data 体积大，默认只留摘要）。"""
    if not flow:
        return None
    stages = []
    for index, stage in enumerate(flow.get("stages") or []):
        item = {
            "key": stage.get("key"),
            "title": stage.get("title"),
            "status": stage.get("status"),
            "status_label": stage_defs.status_label(stage.get("status")),
            "summary": stage.get("summary") or "",
            "attempts": int(stage.get("attempts") or 0),
            "review": stage.get("review") or {},
        }
        if full:
            item["data"] = stage.get("data") or {}
        else:
            data = stage.get("data") or {}
            item["data_preview"] = _preview(data)
        stages.append(item)
    return {
        "id": flow.get("id"),
        "kind": flow.get("kind"),
        "title": flow.get("title"),
        "task": flow.get("task"),
        "status": flow.get("status"),
        "current": int(flow.get("current") or 0),
        "stages": stages,
        "created_at": flow.get("created_at"),
        "updated_at": flow.get("updated_at"),
    }


def _preview(data: dict) -> str:
    try:
        from core.database import _dumps  # noqa: SLF001 - 同一个文件里的 JSON 工具

        text = _dumps(data or {})
    except Exception:  # noqa: BLE001
        text = str(data or "")
    return text[:600]


# ---------------------------------------------------------------------------
# 创建 + 跑第一个环节
# ---------------------------------------------------------------------------
def start(
    *,
    conversation_id: str,
    shelf_id: str,
    user_id: str,
    text: str,
    members: Optional[list[dict]] = None,
    assets: Optional[list[dict]] = None,
) -> dict:
    """新建工作流并当场跑第一个环节（整体编排）。返回 flow dict。"""
    stages = stage_defs.default_stages("mv")
    flow = db.create_work_flow(
        conversation_id=conversation_id,
        shelf_id=shelf_id,
        user_id=user_id,
        kind="mv",
        title=_title(text),
        task=text,
        stages=stages,
        assets=list(assets or []),
    )
    _run_and_save(flow["id"], "outline")
    return get(flow["id"]) or flow


def _title(text: str) -> str:
    body = " ".join(str(text or "").split())
    return body[:40] or "未命名任务"


# ---------------------------------------------------------------------------
# 环节执行
# ---------------------------------------------------------------------------
def _run_and_save(flow_id: str, stage_key: str, *, note: str = "") -> None:
    """同步执行一个环节并落库（调用方决定在不在线程里跑）。"""
    flow = get(flow_id)
    if not flow:
        return
    stages = flow.get("stages") or []
    index = _stage_index(flow, stage_key)
    if index < 0:
        return
    stage = stages[index]
    stage["status"] = "running"
    stage["note"] = str(note or "")[:800]
    stage["attempts"] = int(stage.get("attempts") or 0) + 1
    if note:
        stage["review"] = {"decision": "rejected", "note": str(note)[:800], "at": _now()}
    flow["current"] = index
    db.update_work_flow(flow_id, stages=stages, current=index, status="running")

    try:
        outcome = executor.run_stage(flow, stage_key, note=note)
    except Exception as exc:  # noqa: BLE001 - 环节失败要能重试，别把流程打死
        logger.exception("工作流环节失败：%s/%s", flow_id, stage_key)
        stage["status"] = "failed"
        stage["summary"] = f"环节执行失败：{exc}"
        db.update_work_flow(flow_id, stages=stages, status="failed")
        return

    stage["status"] = "awaiting_review"
    stage["summary"] = str(outcome.get("summary") or "")[:2000]
    stage["data"] = outcome.get("data") or {}
    # 保留这一轮的修改意见，审核面板能看到"按什么意见改的"
    stage["review"] = {"decision": "", "note": str(note or "")[:800], "at": ""}
    # 汇总环节产出的是渲染任务：流程仍是"等人工确认成片"，任务进度由任务栏负责
    db.update_work_flow(flow_id, stages=stages, current=index,
                        status="awaiting_review")
    logger.info("工作流 %s 环节 %s 完成，等审核", flow_id, stage_key)


def _advance_async(flow_id: str, stage_key: str, *, note: str = "") -> None:
    with _LOCK:
        if flow_id in _RUNNING:
            return
        _RUNNING.add(flow_id)

    def work() -> None:
        try:
            _run_and_save(flow_id, stage_key, note=note)
        finally:
            with _LOCK:
                _RUNNING.discard(flow_id)

    threading.Thread(target=work, daemon=True).start()


# ---------------------------------------------------------------------------
# 审核
# ---------------------------------------------------------------------------
def review(
    flow_id: str,
    *,
    decision: str,
    note: str = "",
    jump_to: str = "",
    stage_key: str = "",
) -> dict:
    """审核一个环节：approve 进下一环节；reject/jump 带意见重跑。"""
    flow = get(flow_id)
    if not flow:
        return {"ok": False, "error": "工作流不存在"}
    if str(flow.get("status") or "") in ("done", "cancelled"):
        return {"ok": False, "error": "这条工作流已经结束了"}
    stages = list(flow.get("stages") or [])
    target_key = jump_to or stage_key or (stages[int(flow.get("current") or 0)].get("key"))
    index = _stage_index(flow, target_key)
    if index < 0:
        return {"ok": False, "error": f"没有这个环节：{target_key}"}

    decision = "approve" if str(decision or "").strip() in ("approve", "通过", "yes") else "reject"
    note = str(note or "")[:800]

    if decision == "approve" and not jump_to:
        stage = stages[index]
        if str(stage.get("status")) != "awaiting_review":
            return {"ok": False, "error": "这个环节还没到审核阶段"}
        stage["status"] = "approved"
        stage["review"] = {"decision": "approved", "note": note, "at": _now()}
        # 最后环节通过 = 整条流程完成（成片已交给任务栏，最终人工确认）
        if index >= len(stages) - 1:
            db.update_work_flow(flow_id, stages=stages, current=index, status="done")
            return {"ok": True, "flow": public(get(flow_id)), "done": True,
                    "message": "全部环节都通过了，成片任务在任务栏里，确认成片后这条流程就完成了。"}
        next_key = str(stages[index + 1].get("key"))
        db.update_work_flow(flow_id, stages=stages, current=index + 1, status="running")
        _advance_async(flow_id, next_key)
        return {"ok": True, "flow": public(get(flow_id)), "next": next_key,
                "message": f"「{stage.get('title')}」已通过，接着做「{stage_defs.stage_title(next_key)}」。"}

    # 驳回 / 跳回：目标环节重跑，后面的环节全部重置
    for later in stages[index:]:
        later["status"] = "pending"
        later["review"] = {"decision": "", "note": "", "at": ""}
    stages[index]["status"] = "running"
    stages[index]["note"] = note
    if note:
        stages[index]["review"] = {"decision": "rejected", "note": note, "at": _now()}
    db.update_work_flow(flow_id, stages=stages, current=index, status="running")
    _advance_async(flow_id, str(stages[index].get("key")), note=note)
    return {"ok": True, "flow": public(get(flow_id)),
            "message": f"已按意见重做「{stages[index].get('title')}」。" if decision == "reject"
                       else f"已跳回「{stages[index].get('title')}」重做。"}


def cancel(flow_id: str) -> dict:
    flow = get(flow_id)
    if not flow:
        return {"ok": False, "error": "工作流不存在"}
    db.update_work_flow(flow_id, status="cancelled")
    return {"ok": True, "flow": public(get(flow_id))}


# ---------------------------------------------------------------------------
# 聊天里的自然语言审核（用户懒得点按钮时）
# ---------------------------------------------------------------------------
def parse_review_command(text: str) -> Optional[dict]:
    body = " ".join(str(text or "").split())
    if not body or len(body) > 200:
        return None

    jump_to = ""
    for word, key in _JUMP_WORDS.items():
        if re.search(r"(?:跳到|跳回|退回|回到|返回|重做)\s*[「\"]?" + re.escape(word), body):
            jump_to = key
            break
    if jump_to:
        return {"decision": "reject", "jump_to": jump_to, "note": body}

    for word in _REJECT:
        if body.startswith(word) or f"重新{word}" in body or body.endswith(word):
            return {"decision": "reject", "note": body}
    if any(word in body for word in _APPROVE) and len(body) <= 12:
        return {"decision": "approve", "note": body}
    if body in ("通过", "可以", "继续", "下一步", "OK", "ok"):
        return {"decision": "approve", "note": ""}
    return None


def handle_chat_command(conversation_id: str, text: str, *, shelf_id: str = "",
                        user_id: str = "") -> Optional[dict]:
    """工作模式里收到一句话：是审核指令就执行并返回回复；否则返回 None。"""
    flow = active(conversation_id)
    if not flow:
        return None
    flow_status = str(flow.get("status") or "")
    if flow_status != "awaiting_review":
        return None
    command = parse_review_command(text)
    if command is None:
        # 正在等审核时，用户说的话默认当作「对当前环节的修改意见」
        current = (flow.get("stages") or [{}])[int(flow.get("current") or 0)]
        if current.get("key") == "assembly":
            return None
        command = {"decision": "reject", "note": str(text)[:800]}
    result = review(
        str(flow.get("id")),
        decision=str(command.get("decision") or "reject"),
        note=str(command.get("note") or ""),
        jump_to=str(command.get("jump_to") or ""),
    )
    if not result.get("ok"):
        return {"reply": f"审核没成功：{result.get('error')}", "flow": public(flow)}
    return {"reply": str(result.get("message") or "已记录。"), "flow": result.get("flow")}


__all__ = [
    "active", "cancel", "get", "handle_chat_command", "looks_like_mv",
    "parse_review_command", "public", "review", "start",
]