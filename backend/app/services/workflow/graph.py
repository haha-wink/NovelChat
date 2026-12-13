"""工作流的 LangGraph 图：环节编排成图，人工审核用 ``interrupt()`` 停住。

**为什么换掉手写状态机**：旧实现把「跑到哪一步」写在 ``work_flows.stages`` 里，
每个环节结束就 ``status = awaiting_review``，靠前端轮询 + 独立 API 接着推。
问题在于**驳回只能整条重来**：目标环节重跑时，它后面的环节全部被重置成 pending，
连已经确认过的分镜、时间轴也一起作废——用户看到的「多次人工审核作废」就是这个。

LangGraph 的做法不一样：

* 每个环节是图上一个节点，边是「通过才往下走」；
* 审核点用 ``interrupt()`` 停住，**状态存在 checkpoint 里**（SqliteSaver 落盘）；
* 驳回 = 用 ``Command(resume={"decision": "reject", ...})`` 恢复，**只重跑该节点**，
  下游节点保留自己的 checkpoint，不会被动清空；
* 跳回任意环节 = 从那个节点重新 ``invoke``，前面已通过的环节不重算。

对外接口（``start`` / ``review`` / ``complete`` / ``cancel``）保持和旧 manager 一样，
面板与前端不用改。图与 ``work_flows`` 表并存：表是**给人看的面板快照**，
checkpoint 是**真正可恢复的执行状态**。
"""

from __future__ import annotations

import logging
import threading
import time
from pathlib import Path
import operator
from typing import Annotated, Any, Optional, TypedDict

from core import database as db

logger = logging.getLogger(__name__)

#: 图线程 id 前缀（每条工作流一个 thread，checkpoint 按 thread 隔离）
_THREAD_PREFIX = "wf:"

#: 正在跑的图（同一 flow 不并发跑两次）
_RUNNING: set[str] = set()
_LOCK = threading.Lock()

#: 跳回后这条工作流实际在用的 thread 和子图（正常流程用默认的）
_ACTIVE_THREAD: dict[str, str] = {}
_ACTIVE_GRAPH: dict[str, Any] = {}

#: 编译后的图缓存（checkpointer 变了才重建）
_GRAPH: dict[str, Any] = {}
_GRAPH_LOCK = threading.Lock()


class FlowState(TypedDict, total=False):
    """图的状态：跨节点传递，会被 checkpoint 完整保存。"""

    flow_id: str
    conversation_id: str
    shelf_id: str
    user_id: str
    task: str
    assets: list[dict]
    #: 环节表（key/title/goal/status），图上按顺序走
    stages: list[dict]
    #: 当前走到第几个环节
    index: int
    #: 审核决定：approve / reject；reject 时带 note
    decision: str
    note: str
    #: 用户在首环节对「拆几个环节」的反馈
    plan: list[dict]
    #: 汇总环节产出的渲染任务号
    job_id: str
    #: 整条流程的状态：running / awaiting_review / awaiting_final / done / failed / cancelled
    status: str
    #: 已经跑过环节的 key（interrupt 恢复时防止重跑）
    #: 用 reducer 累加：恢复时 LangGraph 会把新值并进旧值，不会丢
    done: Annotated[list[str], operator.add]
    #: 最近一次失败的环节（给面板显示）
    error: str


def thread_id(flow_id: str) -> str:
    """每条工作流一个 LangGraph thread（checkpoint 按它隔离）。"""
    return f"{_THREAD_PREFIX}{flow_id}"


def _thread_for(flow_id: str) -> str:
    """这条工作流当前在用的 thread（跳回后会换成新的）。"""
    return _ACTIVE_THREAD.get(flow_id) or thread_id(flow_id)


# ---------------------------------------------------------------------------
# checkpointer
# ---------------------------------------------------------------------------
def _checkpointer():
    """SqliteSaver：checkpoint 和业务库放同一个 data 目录，重启不丢。"""
    from core.config import get_settings

    try:
        from langgraph.checkpoint.sqlite import SqliteSaver
    except ImportError:  # pragma: no cover - 没装 checkpoint 包时退回内存
        from langgraph.checkpoint.memory import MemorySaver

        logger.warning("没装 langgraph-checkpoint-sqlite，checkpoint 只存在内存里")
        return MemorySaver()

    settings = get_settings()
    settings.ensure_dirs()
    path = Path(str(settings.memory_db_path)).parent / "workflow_checkpoints.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    # SqliteSaver 用 check_same_thread=False 才能在后台线程里跑图
    import sqlite3

    conn = sqlite3.connect(str(path), check_same_thread=False)
    saver = SqliteSaver(conn)
    saver.setup()
    return saver


# ---------------------------------------------------------------------------
# 节点
# ---------------------------------------------------------------------------
def _stage_node(flow_id: str, key: str):
    """一个环节节点：跑环节 → interrupt 等审核 → 按决定走。

    关键约束（LangGraph 语义）：``interrupt()`` 恢复时**整个节点会从开头重放**。
    所以：

    * 节点里只放**一个** interrupt，绝不在一轮里调两次（否则恢复会来回重跑）；
    * 「环节跑没跑过」以**数据库里的环节状态**为准（graph state 在 interrupt 时
      不会落地，靠不住）；
    * 驳回不在这里重跑，而是返回 decision=reject 让条件边**自环**回本节点——
      下一轮是全新的节点执行，状态从库里读，干净。

    环节状态约定：
        pending / running / failed → 需要跑（跑完变 awaiting_review）
        awaiting_review            → 已经跑过、在等审核，不要再跑
        approved                   → 已通过，直接放行
        rejected                   → 用户驳回，下一轮重跑
    """

    def node(state: FlowState) -> dict:
        from langgraph.types import interrupt

        from services.workflow import stages as stage_defs
        from services.workflow import manager as manager_mod

        flow = manager_mod.get(flow_id)
        if not flow:
            return {"status": "failed", "error": "工作流不存在"}

        index = stage_defs.index_of(flow.get("stages") or [], key)
        if index < 0:
            return {"status": "failed", "error": f"没有这个环节：{key}"}
        stage = (flow.get("stages") or [])[index]
        status = str(stage.get("status") or "")

        # 只有「还没跑过」或「被驳回要重跑」才真的执行环节
        if status not in ("awaiting_review", "approved"):
            note = str(state.get("note") or "")
            manager_mod._run_stage_sync(flow_id, key, note=note)
            flow = manager_mod.get(flow_id) or flow
            stage = (flow.get("stages") or [])[index]
            if str(stage.get("status") or "") == "failed":
                return {"status": "failed", "index": index,
                        "error": str(stage.get("summary") or "环节失败")}

        # ---- 自动推进：中间环节不拦人 ----
        # 用户要的是「按 LangGraph 跑完，最后看结果」，不是每一步都点「通过」。
        # 所以除了最后一个环节（汇总拼接 = 出片），其余环节跑完直接标 approved 放行；
        # 想中途改，可以在面板上对某个环节点「重做」，那会走 _run_from 重跑该环节。
        stages_now = flow.get("stages") or []
        is_last = index >= len(stages_now) - 1
        if not is_last and str(stage.get("status") or "") not in ("approved",):
            manager_mod._mark_approved(flow_id, key, "", auto=True)
            return {"index": index, "decision": "approve", "note": "",
                    "status": "running"}

        # ---- 唯一审核点：最后一步在这里停住，等用户确认/驳回 ----
        answer = interrupt({
            "flow_id": flow_id,
            "stage": key,
            "title": str(stage.get("title") or key),
            "index": index,
            "summary": str(stage.get("summary") or "")[:600],
        })
        decision = "approve"
        resume_note = ""
        if isinstance(answer, dict):
            decision = str(answer.get("decision") or "approve").strip().lower()
            resume_note = str(answer.get("note") or "")
        if decision in ("approve", "通过", "yes"):
            manager_mod._mark_approved(flow_id, key, resume_note)
            return {"index": index, "decision": "approve", "note": resume_note,
                    "status": "running"}
        # 驳回：标记该环节待重跑，由条件边自环回本节点（下一轮是全新执行）
        manager_mod._mark_rejected(flow_id, key, resume_note)
        return {"index": index, "decision": "reject", "note": resume_note,
                "status": "running"}

    return node


def _finish_node(state: FlowState) -> dict:
    """走到这里说明图上的环节都过了。

    但**不能直接标 awaiting_final**：跳回时只重建了尾部子图，库里可能还有
    前面的环节不是 approved（或者用户跳回后还没审完）。所以再核对一遍全表，
    没全过就停在当前进度上，让用户继续审。
    """
    from services.workflow import manager as manager_mod

    flow_id = str(state.get("flow_id") or "")
    flow = manager_mod.get(flow_id) or {}
    stages = flow.get("stages") or []
    waiting = [s for s in stages if str(s.get("status")) != "approved"]
    if waiting:
        # 还有没审的环节：把它标成等审核，让面板显示「通过」按钮
        # （跳回时子图只覆盖尾部，前面已通过；这里处理尾部之后没跑到的情况）
        first_waiting = waiting[0]
        if str(first_waiting.get("status")) in ("pending", "running", "rejected"):
            first_waiting["status"] = "awaiting_review"
            db.update_work_flow(flow_id, stages=stages, status="awaiting_review",
                                current=stages.index(first_waiting))
        logger.info("工作流 %s 还有 %d 个环节没通过，停在「%s」",
                    flow_id, len(waiting), first_waiting.get("title"))
        return {"status": "awaiting_review"}
    manager_mod._mark_awaiting_final(flow_id)
    return {"status": "awaiting_final"}


def _route_after_stage(state: FlowState) -> str:
    """环节审核完之后去哪。

    * 驳回 -> **自环**回本节点（下一轮全新执行，按新意见重跑该环节）
    * 通过 -> 下一个环节；没有下一个就收尾
    """
    if str(state.get("status") or "") == "failed":
        return "end"
    index = int(state.get("index") or 0)
    if str(state.get("decision") or "") == "reject":
        return f"stage_{index}"
    stages = state.get("stages") or []
    if index + 1 < len(stages):
        return f"stage_{index + 1}"
    return "finish"


# ---------------------------------------------------------------------------
# 建图
# ---------------------------------------------------------------------------
def build_graph(flow: dict):
    """按这条工作流的环节表建图（环节数量/名称用户可调，所以每条各建一张）。"""
    from langgraph.graph import END, START, StateGraph

    stages = list(flow.get("stages") or [])
    if not stages:
        return None
    graph = StateGraph(FlowState)
    for index, stage in enumerate(stages):
        key = str(stage.get("key") or f"step{index}")
        graph.add_node(f"stage_{index}", _stage_node(str(flow.get("id") or ""), key))
    graph.add_node("finish", _finish_node)

    first = "stage_0"
    graph.add_edge(START, first)
    for index in range(len(stages)):
        # 每个节点只连「下一个」和「收尾」：链路清楚，也避免自环
        routes = {"finish": "finish", "end": END,
                  f"stage_{index}": f"stage_{index}"}   # 驳回自环
        if index + 1 < len(stages):
            routes[f"stage_{index + 1}"] = f"stage_{index + 1}"
        graph.add_conditional_edges(f"stage_{index}", _route_after_stage, routes)
    graph.add_edge("finish", END)
    return graph.compile(checkpointer=_checkpointer())


def get_graph(flow: dict):
    """取（或构建）这条工作流的图。"""
    flow_id = str(flow.get("id") or "")
    key = f"{flow_id}:{len(flow.get('stages') or [])}"
    with _GRAPH_LOCK:
        cached = _GRAPH.get(key)
        if cached is not None:
            return cached
    compiled = build_graph(flow)
    with _GRAPH_LOCK:
        _GRAPH[key] = compiled
    return compiled


def drop_graph(flow_id: str) -> None:
    """环节表变了（用户改拆分）时丢掉缓存的图，下次重建。"""
    with _GRAPH_LOCK:
        for key in [k for k in _GRAPH if k.startswith(f"{flow_id}:")]:
            _GRAPH.pop(key, None)


# ---------------------------------------------------------------------------
# 驱动
# ---------------------------------------------------------------------------
def forget(flow_id: str) -> None:
    """清掉这个流程的图实例和检查点（删除任务时用）。

    只删数据库记录的话，checkpoint 库里还留着它的状态，
    下次同一个 id 被复用会接着旧状态跑。
    """
    thread = str(flow_id or "")
    _ACTIVE_GRAPH.pop(thread, None)
    # 直接按 thread_id 删表里的行：不碰 saver 的实例生命周期，
    # 也不受「图正在别处用着」的影响。
    try:
        from core.config import get_settings

        settings = get_settings()
        path = Path(str(settings.memory_db_path)).parent / "workflow_checkpoints.db"
        if not path.exists():
            return
        import sqlite3

        conn = sqlite3.connect(str(path))
        try:
            conn.execute("DELETE FROM writes WHERE thread_id = ?", (thread,))
            conn.execute("DELETE FROM checkpoints WHERE thread_id = ?", (thread,))
            conn.commit()
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 - 检查点删不掉不影响流程删除
        logger.exception("工作流：删除检查点失败 %s", flow_id)


def sweep_checkpoints(*, keep_orphans: bool = False) -> dict:
    """清掉没人用的 checkpoint（流程已删除的孤儿 thread）。

    为什么需要：``forget()`` 只在删流程时被调用，但历史上删过的流程
    （尤其是早期版本、手动清库、测试流程）留下的 thread 不会自动消失。
    实测：1037 个 thread 里 975 个是孤儿，占 94%，库 21.5MB。

    还分两类：
    * ``wf:<id>``              —— 流程的正式 thread
    * ``wf:<id>:j<时间戳>``    —— 跳回某环节时开的新 thread（用完就该清）

    ``keep_orphans=True`` 时只清 ``:j`` 临时 thread，保留正式 thread
    （保守模式，用在「不确定流程会不会回来」的场景）。
    """
    import sqlite3

    from core.config import get_settings
    from core import database as db

    settings = get_settings()
    path = Path(str(settings.memory_db_path)).parent / "workflow_checkpoints.db"
    if not path.exists():
        return {"ok": True, "removed_threads": 0, "freed_mb": 0.0, "scanned": 0}

    before_size = path.stat().st_size

    # 还活着的流程 id
    live_flows = {str(f.get("id") or "") for f in (db.list_work_flows(limit=2000) or [])}

    conn = sqlite3.connect(str(path))
    try:
        threads = [row[0] for row in conn.execute(
            "SELECT DISTINCT thread_id FROM checkpoints")]
        doomed: list[str] = []
        for thread in threads:
            raw = str(thread or "")
            if not raw.startswith(_THREAD_PREFIX):
                continue
            # 去掉前缀，再切掉 ":j<时间戳>" 这类临时后缀
            core_id = raw[len(_THREAD_PREFIX):].split(":", 1)[0]
            is_jump = ":" in raw[len(_THREAD_PREFIX):]
            if core_id in live_flows:
                # 流程还活着：正式 thread 保留；跳回 thread 也保留
                # （它可能就是当前在用的那个，删了会丢状态）
                continue
            if keep_orphans and not is_jump:
                continue
            doomed.append(raw)

        for thread in doomed:
            conn.execute("DELETE FROM writes WHERE thread_id = ?", (thread,))
            conn.execute("DELETE FROM checkpoints WHERE thread_id = ?", (thread,))
        conn.commit()
        # 回收空间（DELETE 只是标记，VACUUM 才真的缩小文件）
        if doomed:
            conn.execute("VACUUM")
    finally:
        conn.close()

    after_size = path.stat().st_size if path.exists() else 0
    logger.info("清理 checkpoint：%d 个孤儿 thread，%.1f MB → %.1f MB",
                len(doomed), before_size / 1024 / 1024, after_size / 1024 / 1024)
    return {
        "ok": True,
        "scanned": len(threads),
        "removed_threads": len(doomed),
        "freed_mb": round((before_size - after_size) / 1024 / 1024, 2),
        "size_mb": round(after_size / 1024 / 1024, 2),
    }


def start(flow: dict, *, note: str = "") -> dict:
    """从头跑图：跑到第一个审核点停住。"""
    return _invoke(flow, input_state=_state_from(flow, note=note))


def advance(flow_id: str) -> dict:
    """首环节跑完之后，把中间环节继续跑下去（跑到最后一环停下等确认）。

    图在第一个 ``interrupt`` 就返回了，不会自己往下走；而中间环节是「自动放行」
    的设计——用户只在最后一个环节（汇总拼接）确认一次。所以起完流程要主动推一把，
    否则面板上永远显示「1/7 进行中」。

    内部就是复用 ``_advance_next``：它会一路跑到出现待审核环节为止。
    """
    from services.workflow import manager as manager_mod

    flow = manager_mod.get(flow_id)
    if not flow:
        return {"ok": False, "error": "工作流不存在"}
    try:
        _advance_next(flow)
        return {"ok": True}
    except Exception as exc:  # noqa: BLE001 - 推进失败要让调用方知道，但不致命
        logger.exception("工作流推进失败：%s", flow_id)
        return {"ok": False, "error": str(exc)}


def resume(flow: dict, *, decision: str, note: str = "", jump_to: str = "") -> dict:
    """从审核点恢复：通过 / 驳回 / 跳回某环节。"""
    from langgraph.types import Command

    from services.workflow import manager as manager_mod

    flow_id_now = str(flow.get("id") or "")
    compiled = _ACTIVE_GRAPH.get(flow_id_now) or get_graph(flow)
    if compiled is None:
        return {"ok": False, "error": "这条工作流没有环节"}
    config = {"configurable": {"thread_id": _thread_for(str(flow.get("id") or ""))}}
    if jump_to:
        # 跳回：把目标环节标成待重跑，然后从该环节重新跑图（前面已通过的不重算）
        from services.workflow import stages as stage_defs
        from services.workflow import manager as manager_mod

        index = stage_defs.index_of(flow.get("stages") or [], jump_to)
        if index < 0:
            return {"ok": False, "error": f"没有这个环节：{jump_to}"}
        manager_mod._mark_jumped(str(flow.get("id") or ""), jump_to, note)
        outcome = _run_from(flow, index, note=note)
        # 跑完把该环节标回「等审核」，和正常流程一致（面板据此显示按钮）
        fresh = manager_mod.get(str(flow.get("id") or ""))
        if fresh:
            stages_now = fresh.get("stages") or []
            if index < len(stages_now) and str(
                    stages_now[index].get("status")) in ("running", "rejected"):
                stages_now[index]["status"] = "awaiting_review"
                db.update_work_flow(str(flow.get("id") or ""), stages=stages_now,
                                    current=index, status="awaiting_review")
        return outcome

    # 图已经没有 interrupt 可恢复（跑完 / 进程重启后缓存丢了）：直接把决定应用到
    # 当前等审核的那个环节上。
    #
    # 以前这里用 ``if _ACTIVE_GRAPH.get(flow_id_now) is not None`` 兜着，导致
    # 进程重启后（缓存为空）走不到这个分支，直接 invoke(Command(resume=...))——
    # 而图已经 next=()，没有 interrupt 可恢复，invoke 什么都不做、静默返回。
    # 用户看到的是「点了通过，界面说已通过，但库里那一环还是待审核」。
    snapshot = None
    try:
        snapshot = compiled.get_state(config)
    except Exception:  # noqa: BLE001
        snapshot = None
    has_interrupt = any(
        getattr(t, "interrupts", ()) for t in (getattr(snapshot, "tasks", ()) or ())
    ) if snapshot else False
    if not has_interrupt:
        stages_now = flow.get("stages") or []
        # 子图已跑完：用户这次要审的是「当前等审核的那个环节」。
        # 直接把决定应用到它身上（重建子图会再停一次审核，反而吞掉这次决定）。
        waiting = next((i for i, s in enumerate(stages_now)
                        if str(s.get("status")) == "awaiting_review"), None)
        if waiting is None:
            waiting = next((i for i, s in enumerate(stages_now)
                            if str(s.get("status")) not in ("approved",)), None)
        if waiting is None:
            return {"ok": True, "state": {}}
        key = str(stages_now[waiting].get("key") or "")
        if decision == "approve":
            manager_mod._mark_approved(flow_id_now, key, note)
            after = manager_mod.get(flow_id_now) or {}
            stages_after = after.get("stages") or []
            if all(str(s.get("status")) == "approved" for s in stages_after):
                manager_mod._mark_awaiting_final(flow_id_now)
            return {"ok": True, "state": {}}
        manager_mod._mark_rejected(flow_id_now, key, note)
        return _run_from(manager_mod.get(flow_id_now) or flow, waiting, note=note)

    with _LOCK:
        if str(flow.get("id")) in _RUNNING:
            return {"ok": False, "error": "这条工作流正在跑，稍等"}
        _RUNNING.add(str(flow.get("id")))
    try:
        result = compiled.invoke(
            Command(resume={"decision": decision, "note": note}), config=config)
        # 子图跑完就结束：后面的环节可能还停在 pending，主动拉起下一个
        if decision == "approve":
            _advance_next(flow, note=note)
        return {"ok": True, "state": result}
    except Exception as exc:  # noqa: BLE001 - 恢复失败要能重试
        logger.exception("工作流恢复失败：%s", flow.get("id"))
        return {"ok": False, "error": f"恢复失败：{exc}"}
    finally:
        with _LOCK:
            _RUNNING.discard(str(flow.get("id")))


def _state_from(flow: dict, *, note: str = "") -> FlowState:
    return {
        "flow_id": str(flow.get("id") or ""),
        "conversation_id": str(flow.get("conversation_id") or ""),
        "shelf_id": str(flow.get("shelf_id") or ""),
        "user_id": str(flow.get("user_id") or ""),
        "task": str(flow.get("task") or ""),
        "assets": list(flow.get("assets") or []),
        "stages": list(flow.get("stages") or []),
        "index": 0,
        "decision": "",
        "note": note,
        "status": "running",
        "done": [],
    }


def _invoke(flow: dict, *, input_state: Optional[dict], config: Optional[dict] = None,
            jump_to: str = "") -> dict:
    compiled = get_graph(flow)
    if compiled is None:
        return {"ok": False, "error": "这条工作流没有环节"}
    flow_id = str(flow.get("id") or "")
    config = config or {"configurable": {"thread_id": thread_id(flow_id)}}
    with _LOCK:
        if flow_id in _RUNNING:
            return {"ok": False, "error": "这条工作流正在跑，稍等"}
        _RUNNING.add(flow_id)
    try:
        if jump_to:
            from services.workflow import stages as stage_defs

            index = stage_defs.index_of(flow.get("stages") or [], jump_to)
            if index < 0:
                return {"ok": False, "error": f"没有这个环节：{jump_to}"}
            # 跳到指定环节：用 update_state 把游标挪过去，再空输入推进
            compiled.update_state(config, {"index": index - 1, "status": "running"})
        result = compiled.invoke(input_state, config=config)
        return {"ok": True, "state": result}
    except Exception as exc:  # noqa: BLE001
        logger.exception("工作流图执行失败：%s", flow_id)
        return {"ok": False, "error": f"执行失败：{exc}"}
    finally:
        with _LOCK:
            _RUNNING.discard(flow_id)


def _run_from(flow: dict, index: int, *, note: str = "") -> dict:
    """从第 index 个环节重新跑图（跳回用）。

    做法：给这条工作流**单独编译一张只从该环节开始的图**。这样不用和旧
    checkpoint 的游标纠缠（旧断点停在别处，混用会让审核落到错的环节），
    前面已通过的环节在库里是 approved，跳回时其后环节已被重置为 pending，
    所以从目标环节开始跑正好。
    """
    from langgraph.graph import END, START, StateGraph

    flow_id = str(flow.get("id") or "")
    stages = list(flow.get("stages") or [])
    if not stages or index >= len(stages):
        return {"ok": False, "error": "环节不存在"}
    with _LOCK:
        if flow_id in _RUNNING:
            return {"ok": False, "error": "这条工作流正在跑，稍等"}
        _RUNNING.add(flow_id)
    try:
        # 只跑**目标环节这一个**：一次审核只处理一个环节，多个环节同时停在
        # awaiting_review 会让面板出现多个「通过」按钮，用户会分不清该审哪个。
        tail = stages[index:index + 1]
        builder = StateGraph(FlowState)
        key = str(tail[0].get("key") or f"step{index}")
        builder.add_node("stage_0", _stage_node(flow_id, key))
        builder.add_edge(START, "stage_0")
        builder.add_edge("stage_0", END)
        compiled = builder.compile(checkpointer=_checkpointer())

        # 新 thread：旧断点停在别的环节，不能复用
        tid = f"{thread_id(flow_id)}:j{int(time.time() * 1000)}"
        _ACTIVE_THREAD[flow_id] = tid
        _ACTIVE_GRAPH[flow_id] = compiled
        fresh = _state_from(flow, note=note)
        fresh["stages"] = tail
        fresh["index"] = 0
        result = compiled.invoke(fresh, config={"configurable": {"thread_id": tid}})
        return {"ok": True, "state": result}
    except Exception as exc:  # noqa: BLE001
        logger.exception("工作流从环节 %s 重跑失败：%s", index, flow_id)
        return {"ok": False, "error": f"重跑失败：{exc}"}
    finally:
        with _LOCK:
            _RUNNING.discard(flow_id)


def _advance_next(flow: dict, *, note: str = "") -> None:
    """把**第一个**还没过的环节跑起来，停到它的审核点（一次只推进一个）。

    图的正常流程会自己走到下一个节点，这条路只处理「子图跑完就结束」的
    情况：跳回重跑、或者跳回后逐个审核时，后面的环节会停在 pending。
    """
    from services.workflow import manager as manager_mod

    flow_id = str(flow.get("id") or "")
    fresh = manager_mod.get(flow_id) or {}
    stages = fresh.get("stages") or []
    if not stages:
        return
    # 已经有环节停在等审核：不要再拉起别的（一次只审一个）
    if any(str(s.get("status")) == "awaiting_review" for s in stages):
        return
    if all(str(s.get("status")) == "approved" for s in stages):
        manager_mod._mark_awaiting_final(flow_id)
        return
    # 自动往下跑：中间环节跑完直接过，直到最后一个环节（出片）才停下来等确认。
    # 用户要的是「按 LangGraph 跑完看结果」，不是每一步点一次通过。
    for _ in range(len(stages) + 1):
        fresh = manager_mod.get(flow_id) or {}
        stages = fresh.get("stages") or []
        if not stages:
            return
        if any(str(s.get("status")) == "awaiting_review" for s in stages):
            return
        if all(str(s.get("status")) == "approved" for s in stages):
            manager_mod._mark_awaiting_final(flow_id)
            return
        nxt = next((i for i, s in enumerate(stages)
                    if str(s.get("status")) in ("pending", "running", "rejected")), None)
        if nxt is None:
            return
        try:
            _run_from(fresh, nxt, note=note)
        except Exception:  # noqa: BLE001
            logger.exception("拉起下一环节失败：%s", flow_id)
            return
        after = manager_mod.get(flow_id) or {}
        stages_after = after.get("stages") or []
        if nxt >= len(stages_after):
            return
        state = str(stages_after[nxt].get("status") or "")
        if state in ("running", "pending", "rejected"):
            # 这一环没跑出结果：停下来等审核，别继续往下推
            stages_after[nxt]["status"] = "awaiting_review"
            db.update_work_flow(flow_id, stages=stages_after, current=nxt,
                                status="awaiting_review")
            return
        # 是最后一个环节、且跑完了 -> 停在这里等用户确认成片
        if nxt >= len(stages_after) - 1:
            return


def _reset_thread(flow_id: str) -> None:
    """清掉这条工作流的 checkpoint（跳回重跑时用）。

    不清理的话，旧断点还停在原来的审核点，新的 resume 会命中它，
    导致「明明审核了目标环节，状态却没变」。
    """
    try:
        from core.config import get_settings

        settings = get_settings()
        path = Path(str(settings.memory_db_path)).parent / "workflow_checkpoints.db"
        if not path.is_file():
            return
        import sqlite3

        conn = sqlite3.connect(str(path))
        try:
            tid = thread_id(flow_id)
            for table in ("checkpoints", "writes"):
                try:
                    conn.execute(f"DELETE FROM {table} WHERE thread_id = ?", (tid,))
                except sqlite3.Error:
                    pass
            conn.commit()
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 - 清不掉就继续（最多是旧断点干扰）
        logger.exception("清理 checkpoint 失败：%s", flow_id)


def pending(flow_id: str) -> Optional[dict]:
    """这条工作流当前停在哪个审核点（面板用；没有就返回 None）。"""
    from core import database as db

    flow = db.get_work_flow(flow_id)
    if not flow:
        return None
    compiled = _ACTIVE_GRAPH.get(flow_id) or get_graph(flow)
    if compiled is None:
        return None
    config = {"configurable": {"thread_id": _thread_for(flow_id)}}
    try:
        snapshot = compiled.get_state(config)
    except Exception:  # noqa: BLE001
        return None
    for task in (getattr(snapshot, "tasks", ()) or ()):
        interrupts = getattr(task, "interrupts", ()) or ()
        for item in interrupts:
            value = getattr(item, "value", None)
            if isinstance(value, dict):
                return value
    return None


def has_checkpoint(flow_id: str) -> bool:
    """这条工作流有没有落盘的 checkpoint（判断能否用图恢复）。"""
    from core import database as db

    flow = db.get_work_flow(flow_id)
    if not flow:
        return False
    compiled = _ACTIVE_GRAPH.get(flow_id) or get_graph(flow)
    if compiled is None:
        return False
    try:
        snapshot = compiled.get_state(
            {"configurable": {"thread_id": _thread_for(flow_id)}})
        return bool(getattr(snapshot, "values", None))
    except Exception:  # noqa: BLE001
        return False


__all__ = [
    "FlowState", "build_graph", "drop_graph", "get_graph", "has_checkpoint",
    "pending", "resume", "start", "thread_id",
]
