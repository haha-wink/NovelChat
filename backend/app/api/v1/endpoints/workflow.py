"""工作流 API：查当前流程 / 审核 / 取消 / 手动开始。

审核是跨请求的：群聊图没有 checkpointer，前端靠轮询这个接口渲染审核面板，
点「通过 / 驳回 / 跳回」直接调 ``/review``；后台线程推进下一环节。
"""

from __future__ import annotations

import anyio
import functools

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from api.v1.deps import *  # noqa: F401,F403

router = APIRouter()


@router.get("/workflow/current")
async def workflow_current(conversation_id: str = "", full: int = 0) -> dict:
    """当前对话里展示中的工作流（前端审核面板轮询）。

    用 ``manager.current`` 而不是 ``active``：最后一步失败（failed）的流程也要
    显示出来，面板的任务/进度才不会在执行最后一步时消失。
    """
    from services.workflow import manager

    flow = await anyio.to_thread.run_sync(
        functools.partial(manager.current, conversation_id)
    )
    return {"flow": manager.public(flow, full=bool(full))}


@router.get("/workflow/{flow_id}/artifact/{name}")
async def workflow_artifact(flow_id: str, name: str):
    """环节预览图：真实渲染的 PNG（Clawd 实拍 / 逐句画面）或 SVG 示意图。"""
    from services.workflow import artifacts as artifact_mod

    path = await anyio.to_thread.run_sync(
        functools.partial(artifact_mod.artifact_file, flow_id, name)
    )
    if not path:
        raise HTTPException(status_code=404, detail="预览图不存在")
    media = "image/png" if str(path).lower().endswith(".png") else "image/svg+xml"
    return FileResponse(str(path), media_type=media)


@router.get("/workflow/image")
async def workflow_image(path: str = ""):
    """出图技能的产物：``<data>/images`` 下的 PNG。

    路径参数只接受**文件名**（不接受子目录/绝对路径），避免被拿来读任意文件。
    """
    from core.config import get_settings

    name = str(path or "").replace("\\", "/").split("/")[-1].strip()
    if not name or name in (".", "..") or not name.lower().endswith((".png", ".jpg", ".jpeg")):
        raise HTTPException(status_code=400, detail="文件名不合法")
    target = get_settings().data_path / "images" / name
    if not target.is_file():
        raise HTTPException(status_code=404, detail="图片不存在")
    media = "image/png" if name.lower().endswith(".png") else "image/jpeg"
    return FileResponse(str(target), media_type=media)


@router.delete("/workflow/{flow_id}")
async def workflow_delete(flow_id: str):
    """删掉一个工作流，**连同它生成的文件**（出图 / 渲染目录 / 检查点）。"""
    from services.workflow import manager as manager_mod

    result = await anyio.to_thread.run_sync(
        functools.partial(manager_mod.remove, flow_id))
    if not result.get("ok"):
        raise HTTPException(status_code=404, detail=result.get("error") or "删除失败")
    return result


@router.post("/workflow/sweep")
async def workflow_sweep(keep_orphans: bool = False):
    """清理工作流垃圾数据：孤儿 checkpoint、工作区残留、孤儿素材。

    ``keep_orphans=true`` 时只清临时 thread，保留正式 thread（保守模式）。
    """
    from services.workflow import manager as manager_mod

    result = await anyio.to_thread.run_sync(
        functools.partial(manager_mod.sweep_all, keep_orphans=keep_orphans))
    return result


@router.get("/workflow/sweep/preview")
async def workflow_sweep_preview():
    """预览能清多少（不实际删除）。"""
    from services.workflow import graph as graph_mod

    def _scan() -> dict:
        import sqlite3

        from core import database as db
        from core.config import get_settings
        from pathlib import Path as _P

        settings = get_settings()
        path = _P(str(settings.memory_db_path)).parent / "workflow_checkpoints.db"
        if not path.exists():
            return {"orphan_threads": 0, "total_threads": 0, "size_mb": 0.0}
        live = {str(f.get("id") or "") for f in (db.list_work_flows(limit=2000) or [])}
        conn = sqlite3.connect(str(path))
        try:
            threads = [r[0] for r in conn.execute(
                "SELECT DISTINCT thread_id FROM checkpoints")]
        finally:
            conn.close()
        orphans = 0
        for thread in threads:
            raw = str(thread or "")
            if not raw.startswith("wf:"):
                continue
            core_id = raw[3:].split(":", 1)[0]
            if core_id not in live:
                orphans += 1
        return {
            "orphan_threads": orphans,
            "total_threads": len(threads),
            "size_mb": round(path.stat().st_size / 1024 / 1024, 2),
        }

    return await anyio.to_thread.run_sync(_scan)


@router.post("/workflow/bulk-delete")
async def workflow_bulk_delete(payload: dict):
    """批量删除：``{"ids": ["wf_...", ...]}``。"""
    from services.workflow import manager as manager_mod

    ids = payload.get("ids") if isinstance(payload, dict) else None
    if not isinstance(ids, list) or not ids:
        raise HTTPException(status_code=400, detail="ids 必须是非空数组")
    result = await anyio.to_thread.run_sync(
        functools.partial(manager_mod.remove_many, [str(item) for item in ids]))
    return result


@router.get("/workflow/list")
async def workflow_list(conversation_id: str = "", full: int = 0,
                        limit: int = 12) -> dict:
    """这个对话里的全部工作流（每个任务一个面板）。

    前端按这个列表逐张渲染面板卡，而不是只显示最新一条——否则两个任务会
    抢同一个面板，审核意见容易串到别的任务上。
    """
    from services.workflow import manager

    rows = await anyio.to_thread.run_sync(
        functools.partial(manager.flows, conversation_id, limit=limit)
    )
    return {"flows": [manager.public(row, full=bool(full)) for row in rows]}


@router.get("/workflow/latest")
async def workflow_latest(conversation_id: str = "", full: int = 0) -> dict:
    """最近一条工作流（含已完成）：工作流面板据此显示最后一条成片任务与进度。"""
    from services.workflow import manager

    flow = await anyio.to_thread.run_sync(
        functools.partial(manager.latest, conversation_id)
    )
    return {"flow": manager.public(flow, full=bool(full))}


@router.get("/workflow/{flow_id}")
async def workflow_detail(flow_id: str, full: int = 0) -> dict:
    from services.workflow import manager

    flow = await anyio.to_thread.run_sync(functools.partial(manager.get, flow_id))
    if not flow:
        raise HTTPException(status_code=404, detail="工作流不存在")
    return {"flow": manager.public(flow, full=bool(full))}


@router.post("/workflow/{flow_id}/review")
async def workflow_review(flow_id: str, payload: dict) -> dict:
    """审核一个环节：通过 / 驳回（带修改意见）/ 跳回之前任意环节。"""
    from services.workflow import manager

    result = await anyio.to_thread.run_sync(
        functools.partial(
            manager.review,
            flow_id,
            decision=str(payload.get("decision") or "approve"),
            note=str(payload.get("note") or ""),
            jump_to=str(payload.get("jump_to") or ""),
            stage_key=str(payload.get("stage_key") or ""),
            stages=payload.get("stages") if isinstance(payload.get("stages"), list) else None,
        )
    )
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error") or "审核失败")
    return result


@router.post("/workflow/{flow_id}/complete")
async def workflow_complete(flow_id: str) -> dict:
    """用户点「完成」：所有环节通过后收尾；完成前都能回退任意环节。"""
    from services.workflow import manager

    result = await anyio.to_thread.run_sync(
        functools.partial(manager.complete, flow_id)
    )
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error") or "完成失败")
    return result


@router.post("/workflow/{flow_id}/reopen")
async def workflow_reopen(flow_id: str) -> dict:
    """已完成的工作流重新打开（回到待完成），方便回退改环节。"""
    from services.workflow import manager

    result = await anyio.to_thread.run_sync(
        functools.partial(manager.reopen, flow_id)
    )
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error") or "重新打开失败")
    return result


@router.post("/workflow/{flow_id}/cancel")
async def workflow_cancel(flow_id: str) -> dict:
    from services.workflow import manager

    result = await anyio.to_thread.run_sync(
        functools.partial(manager.cancel, flow_id)
    )
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error") or "取消失败")
    return result


@router.post("/workflow/start")
async def workflow_start(payload: dict) -> dict:
    """手动开始一条工作流（调试 / 非群聊入口用）。"""
    from services.workflow import manager

    conversation_id = str(payload.get("conversation_id") or "")
    text = str(payload.get("text") or "")
    if not conversation_id or not text:
        raise HTTPException(status_code=400, detail="需要 conversation_id 和 text")
    flow = await anyio.to_thread.run_sync(
        functools.partial(
            manager.start,
            conversation_id=conversation_id,
            shelf_id=str(payload.get("shelf_id") or ""),
            user_id=str(payload.get("user_id") or ""),
            text=text,
            assets=list(payload.get("assets") or []),
        )
    )
    return {"ok": True, "flow": manager.public(flow)}