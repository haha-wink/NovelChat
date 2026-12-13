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
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Optional

from core import database as db
from core.config import get_settings
from services.workflow import executor, stages as stage_defs

logger = logging.getLogger(__name__)

#: 正在后台跑环节的工作流（防止同一环节并发跑两次）
_RUNNING: set[str] = set()
_LOCK = threading.Lock()

#: 认作「要做 MV/成片」的需求关键词
#: 用户「要一个产出物」的意图词。
#:
#: 以前只认 MV/视频，所以「帮我画一个 clawd」这种画图需求根本不进工作流，
#: 管理员只好硬派给角色，角色又没有工具权限，最后什么也没产出。
#: 判断标准应该是**要不要交付一个看得见的东西**，不是只有视频才算。
_PRODUCE_HINTS = (
    # 视频 / MV
    "MV", "mv", "音乐视频", "歌词", "分镜", "成片", "动画", "短片", "视频", "电影",
    "歌曲", "配乐", "音频", "lrc", "LRC", "BPM", "bpm",
    # 图片 / 画面
    "画一", "画个", "画张", "画幅", "画一个", "画一张", "帮我画", "给画", "画一下",
    "绘制", "生成图", "出图", "做图", "一张图", "图片", "插画", "立绘", "海报",
    "封面", "头像", "壁纸", "表情包", "配图", "抠图", "改图",
    # 通用产出动词
    "渲染", "生成", "做一段", "做一个", "做一版", "出一版", "出片",
)

#: 兼容旧名字（别处还在 import _MV_HINTS）
_MV_HINTS = _PRODUCE_HINTS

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
    """这句话是不是在要一个**产出物**（视频/动画/图片/成片…）。

    名字保留 ``looks_like_mv`` 是为了不改所有调用方，但语义已经是「要不要
    交付看得见的东西」——画一张图也算，不能只认 MV。
    """
    body = str(text or "")
    if not body.strip():
        return False
    return any(hint in body for hint in _PRODUCE_HINTS)


#: 只要文字、不要画面的需求：这类交给写作技能，别开工作流面板。
#: 「帮我写一段歌词」和「帮我做一支 MV」是两件事，前者不需要逐环节审核画面。
_TEXT_ONLY_HINTS = (
    "写一段", "写一首", "写个", "写一个", "写份", "写篇", "帮我写", "起草",
    "改一下这段", "润色", "扩写", "缩写", "总结", "大纲", "文案", "台词",
    "剧本", "对白", "旁白", "周报", "邮件", "说明",
)

#: 明确要「画面/成片」的词：和 _TEXT_ONLY_HINTS 同时出现时，画面优先
_VISUAL_HINTS = (
    "MV", "mv", "视频", "动画", "成片", "短片", "画面", "分镜", "图", "插画",
    "海报", "封面", "立绘", "渲染", "画",
)


def needs_visual(text: str) -> bool:
    """这句需求要不要交付「看得见的画面」。

    用来决定「开工作流面板逐环节审核」还是「直接交给写作技能出文字」：
    纯文字需求开面板反而累赘，用户要的是一段能读的东西。
    """
    body = str(text or "")
    if not body.strip():
        return False
    if any(hint in body for hint in _VISUAL_HINTS):
        return True
    # 只有文字线索、没有画面线索 -> 不用面板
    if any(hint in body for hint in _TEXT_ONLY_HINTS):
        return False
    return False


#: 只要一张图（不要成片）的需求词
_IMAGE_HINTS = (
    "画一", "画个", "画张", "画一个", "画一张", "帮我画", "给画", "画一下",
    "绘制", "生成图", "出图", "做图", "一张图", "图片", "插画", "立绘",
    "海报", "封面", "头像", "壁纸", "表情包", "配图", "改图", "抠图",
)

#: 出现这些说明要的是会动的东西，不是单张图
_MOTION_HINTS = ("MV", "mv", "视频", "动画", "成片", "短片", "渲染成片", "一段",
                 "镜头", "分镜", "歌词", "配乐", "BPM", "bpm")


def _is_image_request(text: str) -> bool:
    """只要一张静态图（不要成片）：走精简环节，不要求分镜/时间轴。"""
    body = str(text or "")
    if not any(hint in body for hint in _IMAGE_HINTS):
        return False
    return not any(hint in body for hint in _MOTION_HINTS)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def _stage_index(flow: dict, key: str) -> int:
    return stage_defs.index_of(flow.get("stages") or [], key)


def get(flow_id: str) -> Optional[dict]:
    return db.get_work_flow(flow_id)


def active(conversation_id: str) -> Optional[dict]:
    """当前对话里还没结束的工作流。

    语义是「还能继续推进的流程」：``done/cancelled/failed`` 都不算——群聊图用
    它判断要不要新开一条，failed 的流程别卡住对话（用户可以直接再说一句重来）。
    """
    return db.latest_work_flow(conversation_id, active_only=True)


def current(conversation_id: str) -> Optional[dict]:
    """当前对话里正在展示的工作流（审核面板用）。

    和 ``active`` 的区别：failed 的流程也算——最后一步失败时面板/任务栏要
    留在原地让用户看到失败原因，而不是整个消失。
    """
    return db.latest_work_flow(conversation_id, active_only=False)


def flows(conversation_id: str, *, limit: int = 12) -> list[dict]:
    """这个对话里所有还在跑/待审核的工作流（每个任务一个面板）。

    以前只暴露 ``current()`` 一条，所以同一对话第二个任务会把第一个顶掉，
    两个任务共用一个面板，审核意见容易串。现在按任务各给一张卡。
    """
    rows = db.list_work_flows(conversation_id, limit=limit) or []
    keep = [row for row in rows
            if str(row.get("status") or "") not in ("cancelled",)]
    # 还在推进的排前面，其余按更新时间
    order = {"awaiting_review": 0, "running": 0, "awaiting_final": 1,
             "failed": 2, "done": 3}
    keep.sort(key=lambda row: (order.get(str(row.get("status") or ""), 4),
                               str(row.get("updated_at") or "")))
    return keep


def latest(conversation_id: str) -> Optional[dict]:
    """当前对话最近一条工作流（含已完成）：面板靠它显示成片任务/进度。"""
    return db.latest_work_flow(conversation_id)


#: 文字类环节正文可能落在这些字段里（按优先级找第一个有内容的）
_TEXT_FIELDS = ("text", "script", "content", "markdown", "body", "copy",
                "script_text", "lyrics_text", "draft", "prose")

#: 结构化产物 → 可读条目。顺序就是面板里的显示顺序。
_FIELD_LABELS: tuple[tuple[str, str], ...] = (
    ("subject", "主体"),
    ("scene", "场景"),
    ("composition", "构图"),
    ("style", "风格"),
    ("palette", "配色"),
    ("world", "世界"),
    ("motif", "母题"),
    ("emotional_arc", "情绪线"),
    ("opening", "开场"),
    ("ending", "结尾"),
    ("constraints", "硬约束"),
    ("cannot_do", "做不到"),
)


def stage_text(data: dict) -> str:
    """从环节产物里取出「给人看的正文」。

    文字类环节（剧本/文案/台词/大纲）的产物就是一大段文字，面板要整段展示，
    而不是截断成 600 字符的 JSON。取不到就返回空串，面板按原来的结构化方式显示。
    """
    if not isinstance(data, dict):
        return ""
    for key in _TEXT_FIELDS:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    # 少数环节会把正文放在 data.data 里（通用执行器的旧格式）
    inner = data.get("data")
    if isinstance(inner, dict):
        for key in _TEXT_FIELDS:
            value = inner.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
    # 结构化产物（单图的 subject/scene/composition、设计的 style/sets…）：
    # 没有一大段正文，但用户要能一眼读懂这一步交付了什么，所以拼成条目式正文。
    lines: list[str] = []
    for key, label in _FIELD_LABELS:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            lines.append(f"{label}：{value.strip()}")
        elif isinstance(value, list):
            items = [str(item).strip() for item in value
                     if isinstance(item, (str, int, float)) and str(item).strip()]
            if items:
                lines.append(f"{label}：{'、'.join(items)}")
    return "\n".join(lines)


def _admin_note(flow: dict) -> str:
    """管理员的结论：用当前环节的状态拼一句人话。

    面板上要能看到「管理员怎么说」，用户不用在聊天记录和面板之间对照。
    """
    stages = flow.get("stages") or []
    if not stages:
        return ""
    index = int(flow.get("current") or 0)
    current = stages[index] if 0 <= index < len(stages) else stages[-1]
    done = sum(1 for item in stages if str(item.get("status")) == "approved")
    total = len(stages)
    status = str(flow.get("status") or "")

    head = f"我把这个任务拆成了 {total} 个环节：" + " → ".join(
        str(item.get("title") or "") for item in stages) + "。"
    if status == "done":
        return head + "所有环节都通过了，成片可以交付。"
    if status == "cancelled":
        return head + "这个任务已经取消。"
    if status == "failed":
        return head + "执行时出错了，可以点「重做」再试一次。"
    body = f"已完成 {done}/{total} 个环节。"
    if str(current.get("status")) == "awaiting_review":
        summary = str(current.get("summary") or "").strip()
        tail = f"当前「{current.get('title')}」：{summary}" if summary else ""
        return f"{head}{body}{tail}"
    return head + body


def _job_artifacts(job_id: str, data: dict) -> list[dict]:
    """渲染任务 → 面板产物（试片 / 成片 / 分镜表）。

    面板要能直接看到画面，所以这里把任务目录里的东西翻译成可访问的 URL。
    """
    out: list[dict] = []
    try:
        from skills.work.animation import engine as animation_engine

        job = animation_engine.job_status(job_id) or {}
    except Exception:  # noqa: BLE001 - 任务查不到不影响面板
        logger.exception("工作流：读取渲染任务失败 %s", job_id)
        job = {}

    # 成片（渲完了）
    video = str(job.get("video") or "").strip()
    if video:
        out.append({"label": "成片", "url": f"/api/animation/{job_id}/video",
                    "kind": "video"})
    # 试片（剧情 MV 渲全片前先给人看这个）
    preview = str(job.get("preview") or "").strip() or str(data.get("preview") or "").strip()
    if preview:
        out.append({"label": "试片", "url": f"/api/animation/{job_id}/preview",
                    "kind": "image"})
    if job.get("has_storyboard") or job.get("storyboard"):
        out.append({"label": "分镜表", "url": f"/api/animation/{job_id}/storyboard",
                    "kind": "link"})
    return out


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
            "artifacts": stage.get("artifacts") or [],
            "status_label": (
                # 流程自动推进的环节在面板上要能和「人工通过」区分开
                "自动通过" if str((stage.get("review") or {}).get("decision")) == "auto"
                else stage_defs.status_label(stage.get("status"))),
            "summary": stage.get("summary") or "",
            "attempts": int(stage.get("attempts") or 0),
            "review": stage.get("review") or {},
        }
        data = stage.get("data") or {}
        body = stage_text(data)
        # 文字类环节：面板按「上成果 / 下修改意见」排布，正文要完整给出来
        item["text"] = body
        item["is_text"] = bool(body)
        # 出图环节：把生成的图片接进 artifacts，面板才能显示出来。
        # 存的是文件名（不是绝对路径）：后端只暴露 <data>/images 这一层。
        image = str(data.get("image") or "").strip()
        if image:
            name = image.replace("\\", "/").split("/")[-1]
            url = f"/api/workflow/image?path={name}"
            item["image"] = url
            item["artifacts"] = list(item["artifacts"]) + [
                {"label": "生成的图片", "url": url}]

        # 成片环节：把渲染任务的试片/成片接进来，面板才能「看得到」动画。
        # 以前只存了 job_id，用户看到的是「已开始渲染」一行字，没有画面。
        job_id = str(data.get("job_id") or "").strip()
        if job_id:
            item["job_id"] = job_id
            extra = _job_artifacts(job_id, data)
            if extra:
                item["artifacts"] = list(item["artifacts"]) + extra
                first_image = next((a for a in extra if a.get("kind") == "image"), None)
                if first_image:
                    item["image"] = first_image["url"]
        if full:
            item["data"] = data
        else:
            item["data_preview"] = _preview(data)
        stages.append(item)
    return {
        "id": flow.get("id"),
        "kind": flow.get("kind"),
        "title": flow.get("title"),
        # 管理员总结：从流程状态现算，不依赖内存里传的字段——
        # 面板刷新（重新拉 /workflow/list）时也要能看到，不然一刷新就没了。
        "admin_note": str(flow.get("admin_note") or _admin_note(flow)),
        "task": flow.get("task"),
        "status": flow.get("status"),
        "current": int(flow.get("current") or 0),
        "stages": stages,
        # 这条流程产出的渲染任务：任务栏靠它把「工作流」和「渲染任务」对上，
        # 避免同一个任务在任务栏出现两行（一行 wf_、一行 anim_）。
        "job_id": _flow_job_id(flow),
        "duration": _flow_duration(flow),
        "created_at": flow.get("created_at"),
        "updated_at": flow.get("updated_at"),
    }


def _flow_job_id(flow: dict) -> str:
    """这条流程最后一次起的渲染任务 id（没有就空）。"""
    for stage in reversed(flow.get("stages") or []):
        job_id = str((stage.get("data") or {}).get("job_id") or "").strip()
        if job_id:
            return job_id
    return ""


def _flow_duration(flow: dict) -> float:
    """片长（从最后一个带 duration 的环节取）。"""
    for stage in reversed(flow.get("stages") or []):
        value = (stage.get("data") or {}).get("duration")
        try:
            number = float(value or 0)
        except (TypeError, ValueError):
            continue
        if number > 0:
            return round(number, 1)
    return 0.0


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
    """新建工作流并跑第一个环节（整体编排）。

    走 LangGraph：跑完首环节后在审核点 ``interrupt`` 停住，状态存 checkpoint。
    首环节比较慢（要调模型），所以放后台线程跑，面板轮询看进度。
    """
    kind = "image" if _is_image_request(text) else "mv"
    stages = stage_defs.default_stages(kind)
    flow = db.create_work_flow(
        conversation_id=conversation_id,
        shelf_id=shelf_id,
        user_id=user_id,
        kind=kind,
        title=_title(text),
        task=text,
        stages=stages,
        assets=list(assets or []),
    )
    flow_id = str(flow.get("id") or "")
    # 跑图到第一个审核点（interrupt）为止：和旧行为一致——start 返回时首环节已出结果
    try:
        from services.workflow import graph as graph_mod

        graph_mod.start(flow)
    except Exception:  # noqa: BLE001 - 图跑不起来就退回旧路径，别让用户没法开工
        logger.exception("工作流图启动失败，退回直接执行首环节：%s", flow_id)
        _run_and_save(flow_id, "outline")

    # 首环节（整体编排）跑完会自动放行，但图在 interrupt 处就返回了，
    # 不会自己往下走。这里补一刀：把中间环节继续跑下去，跑到最后一个环节
    # （汇总拼接）停下等用户确认。不补的话用户看到的就是「1/7 进行中」不动。
    try:
        from services.workflow import graph as graph_mod

        graph_mod.advance(flow_id)
    except Exception:  # noqa: BLE001 - 推进失败不能把已经起好的流程弄坏
        logger.exception("工作流首环节后推进失败：%s", flow_id)
    return get(flow_id) or flow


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
    # 需要看效果的环节：生成预览图给用户审核（设计稿/分镜胶片/时间轴）
    try:
        from services.workflow import artifacts as artifact_mod

        stage["artifacts"] = artifact_mod.render_stage_preview(
            flow_id, stage_key, str(stage.get("title") or stage_key), stage["data"],
        )
    except Exception:  # noqa: BLE001 - 预览失败不影响环节
        logger.exception("工作流预览生成失败：%s/%s", flow_id, stage_key)
        stage["artifacts"] = []
    # 保留这一轮的修改意见，审核面板能看到"按什么意见改的"
    stage["review"] = {"decision": "", "note": str(note or "")[:800], "at": ""}
    # 首环节的方案里如果给了环节拆分建议，先应用，让用户在审核时看到可调整的环节表
    if stage_key == "outline":
        # 单图需求不让模型改环节表：它只会照 MV 模板拆出「关键帧绘制/动效合成」
        # 这些出片才要的环节，用户点五遍审核只为拿一张图。
        if str(flow.get("kind") or "") == "image":
            plan = None
        else:
            plan = stage_defs.normalize_plan((stage.get("data") or {}).get("stages"))
        if plan:
            rebuilt = [stage] + stage_defs.build_plan(plan)[1:-1] + [stage_defs.build_plan(plan)[-1]]
            db.update_work_flow(flow_id, stages=rebuilt, current=0,
                                status="awaiting_review")
            # 环节表换了（design/storyboard/sync → step1..stepN），图必须跟着重建：
            # 不重建的话，条件边会按旧 key 去找节点，找到的节点用新 key 查库查不到，
            # 直接判 failed，流程就永远卡在「1/7 进行中」不动。
            _reset_graph(flow_id)
            logger.info("工作流 %s：首环节建议 %d 个环节", flow_id, len(rebuilt))
            return
    # 汇总环节产出的是渲染任务：流程仍是"等人工确认成片"，任务进度由任务栏负责
    db.update_work_flow(flow_id, stages=stages, current=index,
                        status="awaiting_review")
    logger.info("工作流 %s 环节 %s 完成，等审核", flow_id, stage_key)


# ---------------------------------------------------------------------------
# 图（LangGraph）用的状态标记：环节执行与审核决定分开落库
# ---------------------------------------------------------------------------
def _reset_graph(flow_id: str) -> None:
    """环节表重建后重置图：丢掉缓存的图 + 清掉旧 key 的检查点。

    为什么检查点也要清：旧图是按 design/storyboard/sync 建的，checkpoint 里
    记着「下一步去 stage_1」这种游标。环节表换成 step1..stepN 之后，这个游标
    指向的节点用新 key 查不到环节，节点会直接返回 failed，流程卡死在原地。
    清干净重新起，才走的是新表。
    """
    try:
        from services.workflow import graph as graph_mod

        graph_mod.drop_graph(flow_id)
        graph_mod.forget(flow_id)
    except Exception:  # noqa: BLE001 - 重置失败不该挡住环节执行
        logger.exception("工作流：重置图失败 %s", flow_id)


def _run_stage_sync(flow_id: str, stage_key: str, *, note: str = "") -> None:
    """图节点用：跑环节并落库。

    和 ``_run_and_save`` 的区别：这里不做「后面环节重置」这类流程控制——
    LangGraph 自己管节点顺序与 checkpoint，驳回只重跑当前节点，下游不被清空。
    """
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
    db.update_work_flow(flow_id, stages=stages, current=index, status="running")

    try:
        outcome = executor.run_stage(flow, stage_key, note=note)
    except Exception as exc:  # noqa: BLE001
        logger.exception("工作流环节失败：%s/%s", flow_id, stage_key)
        stage["status"] = "failed"
        stage["summary"] = f"环节执行失败：{exc}"
        db.update_work_flow(flow_id, stages=stages, status="failed")
        return

    stage["status"] = "awaiting_review"
    stage["summary"] = str(outcome.get("summary") or "")[:2000]
    stage["data"] = outcome.get("data") or {}
    try:
        from services.workflow import artifacts as artifact_mod

        stage["artifacts"] = artifact_mod.render_stage_preview(
            flow_id, stage_key, str(stage.get("title") or stage_key), stage["data"],
        )
    except Exception:  # noqa: BLE001 - 预览失败不影响环节
        logger.exception("工作流预览生成失败：%s/%s", flow_id, stage_key)
        stage["artifacts"] = []
    stage["review"] = {"decision": "", "note": str(note or "")[:800], "at": ""}
    # 首环节给了环节拆分建议：先应用，让用户审核时看到可调整的环节表
    if stage_key == "outline":
        # 单图需求不让模型改环节表：它只会照 MV 模板拆出「关键帧绘制/动效合成」
        # 这些出片才要的环节，用户点五遍审核只为拿一张图。
        if str(flow.get("kind") or "") == "image":
            plan = None
        else:
            plan = stage_defs.normalize_plan((stage.get("data") or {}).get("stages"))
        if plan:
            rebuilt = [stage] + stage_defs.build_plan(plan)[1:-1] + [stage_defs.build_plan(plan)[-1]]
            db.update_work_flow(flow_id, stages=rebuilt, current=0,
                                status="awaiting_review")
            # 环节表换了，图必须跟着重建（这是图节点实际走的路径，最要紧的一处）：
            # 不重建的话条件边按旧 key 找节点，节点用新 key 查库查不到直接 failed，
            # 用户看到的就是「1/7 进行中」永远不动。
            _reset_graph(flow_id)
            return
    db.update_work_flow(flow_id, stages=stages, current=index,
                        status="awaiting_review")


def _mark_approved(flow_id: str, stage_key: str, note: str = "",
                   *, auto: bool = False) -> None:
    """环节通过：标记 approved 并推进游标。

    ``auto=True`` 是流程自己往下走（中间环节不再逐个人工审核），
    面板上要显示成「自动通过」而不是「你点过通过」。
    """
    flow = get(flow_id)
    if not flow:
        return
    stages = flow.get("stages") or []
    index = _stage_index(flow, stage_key)
    if index < 0:
        return
    stage = stages[index]
    stage["status"] = "approved"
    stage["review"] = {
        "decision": "auto" if auto else "approved",
        "note": str(note or "")[:800],
        "at": _now(),
    }
    # 游标：还有下一个就指向下一个；已经是最后一个就停在原地。
    next_index = index + 1 if index + 1 < len(stages) else index
    db.update_work_flow(flow_id, stages=stages, current=next_index, status="running")
    logger.info("工作流 %s 环节 %s 通过", flow_id, stage_key)


def _advance_to_next_review(flow_id: str, stage_key: str, *, note: str = "") -> bool:
    """把当前环节之后的第一个未通过环节跑起来，停到它的审核点。

    图的正常流程会自己走到下一个节点；但跳回后用尾部子图重跑时，子图跑完就
    结束了，后面的环节停在 pending 没人拉起来。这里补上这一段。
    返回 True 表示确实跑了下一环节。
    """
    flow = get(flow_id)
    if not flow:
        return False
    stages = flow.get("stages") or []
    index = _stage_index(flow, stage_key)
    if index < 0:
        return False
    nxt = None
    for offset in range(index + 1, len(stages)):
        if str(stages[offset].get("status")) != "approved":
            nxt = offset
            break
    if nxt is None:
        if all(str(s.get("status")) == "approved" for s in stages):
            _mark_awaiting_final(flow_id)
            return False
        return False
    next_key = str(stages[nxt].get("key") or "")
    try:
        from services.workflow import graph as graph_mod

        graph_mod._run_from(flow, nxt, note=note)
    except Exception:  # noqa: BLE001
        logger.exception("拉起下一环节失败：%s/%s", flow_id, next_key)
        return False
    fresh = get(flow_id) or {}
    stages_now = fresh.get("stages") or []
    if nxt < len(stages_now) and str(
            stages_now[nxt].get("status")) in ("running", "pending", "rejected"):
        stages_now[nxt]["status"] = "awaiting_review"
        db.update_work_flow(flow_id, stages=stages_now, current=nxt,
                            status="awaiting_review")
    return True


def _mark_rejected(flow_id: str, stage_key: str, note: str = "") -> None:
    """环节驳回：只标记当前环节，**不动**后面的环节（这是和旧实现的关键区别）。"""
    flow = get(flow_id)
    if not flow:
        return
    stages = flow.get("stages") or []
    index = _stage_index(flow, stage_key)
    if index < 0:
        return
    stage = stages[index]
    # rejected：图的条件边据此自环回本节点重跑（不要设成 running，
    # 否则重跑判定会把它当成「已经在跑」而跳过）
    stage["status"] = "rejected"
    stage["note"] = str(note or "")[:800]
    stage["review"] = {"decision": "rejected", "note": str(note or "")[:800], "at": _now()}
    db.update_work_flow(flow_id, stages=stages, current=index, status="running")
    logger.info("工作流 %s 环节 %s 驳回重做", flow_id, stage_key)


def _mark_jumped(flow_id: str, stage_key: str, note: str = "") -> None:
    """跳回：目标环节及其后全部重置成 pending，准备重跑。

    这是「跳回」和「驳回」的区别：驳回只重跑当前环节（下游产物保留），
    跳回是用户明确要求从某处往回改，那之后的产物都不再算数。
    """
    flow = get(flow_id)
    if not flow:
        return
    stages = flow.get("stages") or []
    index = _stage_index(flow, stage_key)
    if index < 0:
        return
    for later in stages[index:]:
        later["status"] = "pending"
        later["review"] = {"decision": "", "note": "", "at": ""}
    stages[index]["status"] = "rejected"
    stages[index]["note"] = str(note or "")[:800]
    stages[index]["review"] = {"decision": "rejected", "note": str(note or "")[:800],
                               "at": _now()}
    db.update_work_flow(flow_id, stages=stages, current=index, status="running")
    logger.info("工作流 %s 跳回 %s 重做（其后环节重置）", flow_id, stage_key)
    # 重跑目标环节后要**接着往下推**：只重置不重跑，后面的环节会永远停在 pending，
    # 用户看到「还有环节没通过」却没有任何按钮可点。异步推，不阻塞这次请求。
    try:
        from services.workflow import graph

        graph._advance_next(get(flow_id) or {})
    except Exception:  # noqa: BLE001 - 推不动就等用户手动点，别让跳回失败
        logger.exception("工作流 %s：跳回后自动推进失败", flow_id)


def _mark_awaiting_final(flow_id: str) -> None:
    """所有环节通过：等用户点「完成」。"""
    db.update_work_flow(flow_id, status="awaiting_final")
    logger.info("工作流 %s 全部环节通过，待完成", flow_id)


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
# 环节方案（默认 5 环节，用户反馈后调整数量/名称）
# ---------------------------------------------------------------------------
def apply_plan(flow_id: str, middle: list[dict]) -> dict:
    """把中间环节换成用户确认的方案：固定首尾，中间 1~8 个。"""
    flow = get(flow_id)
    if not flow:
        return {"ok": False, "error": "工作流不存在"}
    plan = stage_defs.normalize_plan(middle)
    if not plan:
        return {"ok": False, "error": "环节方案是空的（至少保留 1 个中间环节）"}
    stages = flow.get("stages") or []
    first = stages[0] if stages else stage_defs.make_stage(
        "outline", stage_defs.stage_title("outline"), stage_defs.stage_goal("outline"))
    rebuilt = [first] + stage_defs.build_plan(plan)[1:-1] + [
        stage_defs.build_plan(plan)[-1]]
    db.update_work_flow(flow_id, stages=rebuilt, current=0,
                        status="awaiting_review" if str(first.get("status")) == "awaiting_review" else "running")
    return {"ok": True, "flow": public(get(flow_id))}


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
    stages: Optional[list[dict]] = None,
) -> dict:
    """审核一个环节：approve 进下一环节；reject/jump 带意见重跑。"""
    flow = get(flow_id)
    if not flow:
        return {"ok": False, "error": "工作流不存在"}
    if str(flow.get("status") or "") in ("done", "cancelled"):
        return {"ok": False, "error": "这条工作流已经结束了"}
    plan_from_user = stage_defs.normalize_plan(stages) if stages is not None else []
    stages = list(flow.get("stages") or [])
    target_key = jump_to or stage_key or (stages[int(flow.get("current") or 0)].get("key"))
    index = _stage_index(flow, target_key)
    if index < 0:
        return {"ok": False, "error": f"没有这个环节：{target_key}"}

    decision = "approve" if str(decision or "").strip() in ("approve", "通过", "yes") else "reject"
    note = str(note or "")[:800]

    # ---- 走 LangGraph：通过/驳回都从 checkpoint 恢复，只重跑当前节点 ----
    if _graph_ready(flow):
        result = _review_via_graph(
            flow, stage_key=target_key, decision=decision, note=note,
            jump_to=jump_to, plan_from_user=plan_from_user,
        )
    else:
        # 没有 checkpoint（图不可用 / 老流程）：退回手写状态机
        result = _review_legacy(
            flow, stage_key=target_key, decision=decision, note=note,
            jump_to=jump_to, plan_from_user=plan_from_user or [],
        )
    # 最后一环点了「通过」= 用户认可这一版，直接确认出片。
    # 以前面板通过了还要去任务栏再点一次「确认出片」，同一件事点两遍。
    if decision == "approve":
        _confirm_render_if_waiting(flow_id)
    return result


def _confirm_render_if_waiting(flow_id: str) -> None:
    """流程走到最后、渲染任务停在「等确认」时，替用户点掉那一步。

    面板上的「通过」就是用户看过试片后的确认动作，任务栏不该再问一次。
    只在任务真的停在 ``awaiting_confirmation`` 时才动手，其它状态一律不碰。
    """
    flow = get(flow_id)
    if not flow:
        return
    stages = flow.get("stages") or []
    if not stages:
        return
    # 只有全部环节都过了才算「用户认可整条流程」
    if not all(str(s.get("status")) == "approved" for s in stages):
        return
    job_id = ""
    for stage in reversed(stages):
        data = stage.get("data") or {}
        if data.get("job_id"):
            job_id = str(data["job_id"])
            break
    if not job_id:
        return
    try:
        from skills.work.animation import engine as animation_engine

        job = animation_engine.job_status(job_id) or {}
        if str(job.get("stage") or "") != "awaiting_confirmation":
            return
        animation_engine.confirm(job_id)
        logger.info("工作流 %s：面板通过后自动确认出片 %s", flow_id, job_id)
    except Exception:  # noqa: BLE001 - 自动确认失败就让用户手动点
        logger.exception("工作流 %s：自动确认出片失败 %s", flow_id, job_id)


def _graph_ready(flow: dict) -> bool:
    """这条工作流能不能用图恢复（有 checkpoint 才行）。"""
    try:
        from services.workflow import graph as graph_mod

        return graph_mod.has_checkpoint(str(flow.get("id") or ""))
    except Exception:  # noqa: BLE001 - 图不可用就退回旧路径
        logger.exception("检查工作流图失败（退回旧路径）")
        return False


def _review_via_graph(
    flow: dict,
    *,
    stage_key: str,
    decision: str,
    note: str,
    jump_to: str = "",
    plan_from_user: Optional[list[dict]] = None,
) -> dict:
    """用 LangGraph 处理审核：恢复 checkpoint，只重跑当前节点。

    和旧实现的区别（也是「审核作废」的根治点）：驳回时**不再把后面所有环节
    重置成 pending**，下游节点保留自己的 checkpoint，前面确认过的产物不会丢。
    """
    from services.workflow import graph as graph_mod

    flow_id = str(flow.get("id") or "")
    stages = flow.get("stages") or []
    index = _stage_index(flow, stage_key)
    if index < 0:
        return {"ok": False, "error": f"没有这个环节：{stage_key}"}
    stage = stages[index]

    # 用户对环节拆分有反馈：重建环节表，再重建图。
    # 以前只在「审首环节」时接受反馈——但中间环节现在自动通过、不再停下等审核，
    # 用户实际能点的只剩最后一步，反馈就永远传不进来了。
    if decision == "approve" and not jump_to and plan_from_user:
        plan_stages = stage_defs.build_plan(plan_from_user)
        head = dict(stages[0]) if stages else {}
        head["status"] = "approved"
        head.setdefault("review", {"decision": "auto", "note": "", "at": _now()})
        rebuilt = [head] + plan_stages[1:-1] + [plan_stages[-1]]
        stage = head
        stage["review"] = {"decision": "approved", "note": note, "at": _now()}
        db.update_work_flow(flow_id, stages=rebuilt, current=1, status="running")
        graph_mod.drop_graph(flow_id)
        fresh = get(flow_id) or flow
        # 重建图后从首环节重跑：首环节在库里已是 approved，节点会直接放行，
        # 一路走到第二个环节并停在它的审核点（不会重算首环节产物）。
        graph_mod.start(fresh)
        after = get(flow_id) or fresh
        stages_after = after.get("stages") or []
        if len(stages_after) > 1 and str(
                stages_after[1].get("status")) in ("pending", "running", "rejected"):
            # 图没推进到第二环节（比如环节表刚换、断点还没建）：直接跑它
            try:
                graph_mod._run_from(after, 1, note=note)
            except Exception:  # noqa: BLE001 - 推进失败不影响环节表已重建
                logger.exception("新方案的第二环节没跑起来")
            after2 = get(flow_id) or after
            st2 = after2.get("stages") or []
            if len(st2) > 1 and str(st2[1].get("status")) in (
                    "pending", "running", "rejected"):
                st2[1]["status"] = "awaiting_review"
                db.update_work_flow(flow_id, stages=st2, current=1,
                                    status="awaiting_review")
        return {"ok": True, "flow": public(get(flow_id)),
                "next": str(rebuilt[1].get("key")),
                "message": (f"环节按你的反馈调整为 {len(rebuilt)} 个："
                            + " → ".join(str(item.get("title")) for item in rebuilt)
                            + f"。接着做「{rebuilt[1].get('title')}」。")}

    outcome = graph_mod.resume(
        flow, decision=decision, note=note, jump_to=jump_to)
    if outcome.get("ok") and decision == "approve" and not jump_to:
        # 子图/跳回路径跑完可能把后面的环节留在 pending：统一补一次
        try:
            graph_mod._advance_next(flow, note=note)
        except Exception:  # noqa: BLE001 - 补推进失败不影响审核本身
            logger.exception("拉起下一环节失败（不影响审核）")
    if not outcome.get("ok"):
        # 图恢复失败：退回旧路径，至少让用户能继续
        logger.warning("图恢复失败，退回旧审核路径：%s", outcome.get("error"))
        return _review_legacy(
            flow, stage_key=stage_key, decision=decision, note=note,
            jump_to=jump_to, plan_from_user=plan_from_user or [])

    fresh = get(flow_id) or flow
    status = str(fresh.get("status") or "")
    if status == "failed":
        return {"ok": True, "flow": public(fresh),
                "message": f"「{stage.get('title')}」执行失败，可以驳回重做。"}

    if decision == "approve" and not jump_to:
        # 全部通过 → awaiting_final
        if status == "awaiting_final":
            return {"ok": True, "flow": public(fresh), "awaiting_final": True,
                    "message": ("全部环节都通过了，成片任务在任务栏里。确认成片后点「完成」收尾；"
                                "现在还可以点任意环节的「重做」回退。")}
        next_key = str(stages[index + 1].get("key")) if index + 1 < len(stages) else ""
        if next_key:
            return {"ok": True, "flow": public(fresh), "next": next_key,
                    "message": (f"「{stage.get('title')}」已通过，接着做"
                                f"「{stage_defs.stage_title(next_key)}」。")}
        return {"ok": True, "flow": public(fresh),
                "message": f"「{stage.get('title')}」已通过。"}
    return {"ok": True, "flow": public(fresh),
            "message": (f"已按意见重做「{stage.get('title')}」。" if decision == "reject"
                        else f"已跳回「{stage.get('title')}」重做。")}


def _review_legacy(
    flow: dict,
    *,
    stage_key: str,
    decision: str,
    note: str,
    jump_to: str = "",
    plan_from_user: Optional[list[dict]] = None,
) -> dict:
    """旧的手写状态机路径（图不可用时的兜底）。"""
    flow_id = str(flow.get("id") or "")
    stages = list(flow.get("stages") or [])
    index = _stage_index(flow, stage_key)
    if index < 0:
        return {"ok": False, "error": f"没有这个环节：{stage_key}"}
    stage = stages[index]

    if decision == "approve" and not jump_to:
        if str(stage.get("status")) != "awaiting_review":
            return {"ok": False, "error": "这个环节还没到审核阶段"}
        stage["status"] = "approved"
        stage["review"] = {"decision": "approved", "note": note, "at": _now()}
        if index >= len(stages) - 1:
            db.update_work_flow(flow_id, stages=stages, current=index,
                                status="awaiting_final")
            return {"ok": True, "flow": public(get(flow_id)), "awaiting_final": True,
                    "message": ("全部环节都通过了，成片任务在任务栏里。确认成片后点「完成」收尾；"
                                "现在还可以点任意环节的「重做」回退。")}
        plan = plan_from_user or []
        if index == 0 and plan:
            rebuilt = [stage] + stage_defs.build_plan(plan)[1:-1] + [stage_defs.build_plan(plan)[-1]]
            db.update_work_flow(flow_id, stages=rebuilt, current=1, status="running")
            _advance_async(flow_id, str(rebuilt[1].get("key")), note=note)
            return {"ok": True, "flow": public(get(flow_id)), "next": str(rebuilt[1].get("key")),
                    "message": (f"环节按你的反馈调整为 {len(rebuilt)} 个："
                                + " → ".join(str(item.get("title")) for item in rebuilt)
                                + f"。接着做「{rebuilt[1].get('title')}」。")}
        next_key = str(stages[index + 1].get("key"))
        db.update_work_flow(flow_id, stages=stages, current=index + 1, status="running")
        _advance_async(flow_id, next_key, note=note)
        return {"ok": True, "flow": public(get(flow_id)), "next": next_key,
                "message": f"「{stage.get('title')}」已通过，接着做「{stage_defs.stage_title(next_key)}」。"}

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


def complete(flow_id: str) -> dict:
    """用户点「完成」：整条工作流收尾（完成前都能回退任意环节）。"""
    flow = get(flow_id)
    if not flow:
        return {"ok": False, "error": "工作流不存在"}
    status = str(flow.get("status") or "")
    if status == "done":
        return {"ok": True, "flow": public(flow), "message": "这条工作流已经完成了。"}
    if status not in ("awaiting_final", "running", "awaiting_review"):
        return {"ok": False, "error": "这条工作流不能完成（已取消或失败）"}
    stages = flow.get("stages") or []
    waiting = [item for item in stages if str(item.get("status")) not in ("approved", "done")]
    if waiting:
        return {"ok": False, "error": "还有环节没通过，先把它们跑完再完成"}
    db.update_work_flow(flow_id, status="done")
    return {"ok": True, "flow": public(get(flow_id)), "done": True,
            "message": "工作流已完成。成片任务在任务栏里，可以确认出片/看视频。"}


def reopen(flow_id: str) -> dict:
    """把已完成的工作流重新打开（回到「待完成」），完成前可回退任意环节。"""
    flow = get(flow_id)
    if not flow:
        return {"ok": False, "error": "工作流不存在"}
    if str(flow.get("status")) not in ("done",):
        return {"ok": False, "error": "只有已完成的工作流需要重新打开"}
    db.update_work_flow(flow_id, status="awaiting_final")
    return {"ok": True, "flow": public(get(flow_id)),
            "message": "已重新打开：现在可以点任意环节的「重做」回退，改完再点「完成」。"}


def cancel(flow_id: str) -> dict:
    flow = get(flow_id)
    if not flow:
        return {"ok": False, "error": "工作流不存在"}
    db.update_work_flow(flow_id, status="cancelled")
    return {"ok": True, "flow": public(get(flow_id))}


# ---------------------------------------------------------------------------
# 聊天里的自然语言审核（用户懒得点按钮时）
# ---------------------------------------------------------------------------
def _parse_stage_plan(text: str) -> list[dict]:
    """从「分成 4 步：编排→设计→特效→成片」这类话里解出中间环节。"""
    body = " ".join(str(text or "").split())
    if not body or not any(word in body for word in ("环节", "步骤", "步", "拆成", "分成", "阶段")):
        return []
    segment = re.split(r"[：:]", body, maxsplit=1)[-1]
    parts = [
        part.strip(" 「」\"'。")
        for part in re.split(r"→|->|»|、|,|，|;|；", segment)
        if part.strip()
    ]
    titles: list[str] = []
    for part in parts:
        part = re.sub(r"^(?:第?[一二三四五六七八九十\d]+个?(?:环节|步骤|阶段)?[：:]?)", "", part).strip()
        part = re.sub(r"^(?:环节|步骤|阶段)[：:]?", "", part).strip()
        if not part or len(part) > 12:
            continue
        if part in ("整体编排", "汇总拼接", "编排", "成片", "出片", "汇总", "对接"):
            continue
        if part not in titles:
            titles.append(part)
    if len(titles) < 1:
        return []
    return [{"title": title, "goal": f"按用户反馈完成「{title}」"} for title in titles[:8]]


def parse_review_command(text: str) -> Optional[dict]:
    body = " ".join(str(text or "").split())
    if not body or len(body) > 200:
        return None

    plan = _parse_stage_plan(body)
    if plan:
        return {"decision": "keep", "stage_plan": plan, "note": body}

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


def remove(flow_id: str) -> dict:
    """删掉一个流程，**连它生成的文件一起删**。

    用户要的是「删除即文件也删了」：只删数据库记录的话，
    data/images 和任务目录里的产物会一直堆着，任务栏也清不干净。

    返回 ``{ok, removed, files, error}``。
    """
    flow = get(flow_id)
    if not flow:
        return {"ok": False, "removed": 0, "files": [], "error": "没有这个流程"}

    # 先把这一路产出的文件收集起来（出图 / 渲染目录 / 检查点）
    files: list[str] = []
    for stage in flow.get("stages") or []:
        data = stage.get("data") or {}
        for key in ("image", "video", "audio"):
            value = str(data.get(key) or "").strip()
            if value:
                files.append(value)
        for item in data.get("images") or []:
            text = str(item or "").strip()
            if text:
                files.append(text)
        for job_id in data.get("jobs") or []:
            files.extend(_job_files(str(job_id)))
        # 单个 job_id 也要删：成片/试片整个任务目录（几 MB 到几十 MB）
        single = str(data.get("job_id") or "").strip()
        if single:
            files.extend(_job_files(single))

    removed: list[str] = []
    for raw in dict.fromkeys(files):
        path = Path(raw)
        if not path.is_absolute():
            path = get_settings().data_path / path
        try:
            if path.is_file():
                path.unlink()
                removed.append(str(path))
            elif path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
                removed.append(str(path))
        except Exception:  # noqa: BLE001 - 删不掉的文件不影响流程删除
            logger.exception("工作流：删除产物失败 %s", path)

    # 渲染任务从内存里也摘掉：只删目录的话，_JOBS 里还挂着这个任务，
    # 任务栏下次轮询又会把它翻出来（用户看到「删了还在」）。
    for stage in flow.get("stages") or []:
        job_id = str((stage.get("data") or {}).get("job_id") or "").strip()
        if not job_id:
            continue
        try:
            from skills.work.animation import engine as animation_engine

            animation_engine.delete_job(job_id)
        except Exception:  # noqa: BLE001 - 任务已不存在等情况直接跳过
            logger.exception("工作流：删除渲染任务失败 %s", job_id)

    # 检查点也一起清：不然 checkpoint 库里留着这个流程的残影
    try:
        from services.workflow import graph as graph_mod

        graph_mod.forget(flow_id)
    except Exception:  # noqa: BLE001
        logger.exception("工作流：清理检查点失败 %s", flow_id)

    ok = db.delete_work_flow(flow_id)
    return {"ok": bool(ok), "removed": len(removed), "files": removed, "error": ""}


def remove_many(flow_ids: list[str]) -> dict:
    """批量删除。返回总共删了几个流程、清了多少文件。"""
    flows = 0
    files = 0
    for flow_id in flow_ids or []:
        result = remove(str(flow_id))
        if result.get("ok"):
            flows += 1
        files += int(result.get("removed") or 0)
    return {"ok": True, "flows": flows, "files": files}


def _job_files(job_id: str) -> list[str]:
    """渲染任务对应的目录（有就一起删）。"""
    if not job_id:
        return []
    try:
        from skills.work.animation import engine as animation_engine

        folder = animation_engine.jobs_dir() / job_id
        return [str(folder)] if folder.exists() else []
    except Exception:  # noqa: BLE001
        return []


def sweep_all(*, keep_orphans: bool = False) -> dict:
    """一键清理工作流相关的所有垃圾数据。

    清理项：
    1. **孤儿 checkpoint** —— 流程已删除但 thread 还在（实测占 94%）
    2. **共用工作区残留** —— 出图/预览的临时产物
    3. **孤儿上传素材** —— 没人引用的音频/歌词

    不会动：
    * 还活着的流程的 checkpoint
    * 正在跑的渲染任务
    * 24 小时内上传的素材

    返回 ``{checkpoints, workspace, assets, freed_mb, ...}``。
    """
    result: dict = {"ok": True, "freed_mb": 0.0}

    # ① 孤儿 checkpoint
    try:
        from services.workflow import graph as graph_mod

        result["checkpoints"] = graph_mod.sweep_checkpoints(keep_orphans=keep_orphans)
        result["freed_mb"] += float(result["checkpoints"].get("freed_mb") or 0)
    except Exception:  # noqa: BLE001 - 单项失败不影响其它
        logger.exception("清理 checkpoint 失败")
        result["checkpoints"] = {"ok": False, "error": "清理失败"}

    # ② 共用工作区残留
    try:
        from skills.work.animation import engine as animation_engine

        result["workspace"] = animation_engine.sweep_workspace()
        result["freed_mb"] += float(result["workspace"].get("freed_mb") or 0)
    except Exception:  # noqa: BLE001
        logger.exception("清理工作区失败")
        result["workspace"] = {"ok": False, "error": "清理失败"}

    # ③ 孤儿上传素材
    try:
        from skills.work.animation import engine as animation_engine

        result["assets"] = animation_engine.sweep_assets()
        result["freed_mb"] += float(result["assets"].get("freed_mb") or 0)
    except Exception:  # noqa: BLE001
        logger.exception("清理素材失败")
        result["assets"] = {"ok": False, "error": "清理失败"}

    result["freed_mb"] = round(result["freed_mb"], 2)
    logger.info("工作流清理完成：释放 %.1f MB", result["freed_mb"])
    return result


def can_start_new(conversation_id: str) -> bool:
    """这个对话能不能**再开一条**工作流。

    以前判的是 ``active(conversation_id) is None``：只要上一条还挂在
    「等确认成片」就永远返回 False，用户再要一个新东西（「帮我画一张橙色的
    clawd」）会被当成对旧任务的修改意见，新流程起不来、面板也不动。
    现在分三种情况：
    * 没有流程 -> 能开；
    * 有流程但停在最后一步等确认（用户没说改，直接提新需求）-> 能开新的；
    * 有流程且正在跑中间环节 -> 不能开，避免两个任务互相覆盖产物。
    """
    flow = active(conversation_id)
    if not flow:
        return True
    status = str(flow.get("status") or "")
    # 等成片确认 / 全部通过：旧任务已经出完东西，允许并存新任务
    if status in ("awaiting_final", "done", "failed", "cancelled"):
        return True
    if status == "awaiting_review":
        stages = flow.get("stages") or []
        index = int(flow.get("current") or 0)
        current = stages[index] if 0 <= index < len(stages) else {}
        # 停在最后一个环节 = 产物已经出完，只是等用户点确认
        return str(current.get("key") or "") in ("assembly", "") or (
            index >= len(stages) - 1)
    return False


def handle_chat_command(conversation_id: str, text: str, *, shelf_id: str = "",
                        user_id: str = "") -> Optional[dict]:
    """工作模式里收到一句话：是审核指令就执行并返回回复；否则返回 None。"""
    flow = active(conversation_id)
    if not flow:
        return None
    flow_status = str(flow.get("status") or "")
    if flow_status == "awaiting_final":
        if any(word in str(text or "") for word in ("完成", "收尾", "就这样", "确认成片", "结束")):
            result = complete(str(flow.get("id")))
            if not result.get("ok"):
                return {"reply": f"还不能完成：{result.get('error')}", "flow": public(flow)}
            return {"reply": str(result.get("message") or "工作流已完成。"),
                    "flow": public(get(str(flow.get("id"))))}
        command = parse_review_command(text)
        if command and command.get("jump_to"):
            result = review(str(flow.get("id")), decision="reject",
                            note=str(command.get("note") or ""),
                            jump_to=str(command.get("jump_to")))
            return {"reply": str(result.get("message") or "已回退。"), "flow": result.get("flow")}
        return {"reply": "所有环节都通过了：点「完成」收尾，或说「跳回分镜」回退到任意环节。",
                "flow": public(flow)}
    if flow_status != "awaiting_review":
        return None
    command = parse_review_command(text)
    if command is None:
        # 正在等审核时，用户说的话默认当作「对当前环节的修改意见」
        current = (flow.get("stages") or [{}])[int(flow.get("current") or 0)]
        if current.get("key") == "assembly":
            return None
        command = {"decision": "reject", "note": str(text)[:800]}
    if command.get("stage_plan"):
        applied = apply_plan(str(flow.get("id")), command["stage_plan"])
        if not applied.get("ok"):
            return {"reply": f"调整环节失败：{applied.get('error')}", "flow": public(flow)}
        titles = " → ".join(
            str(item.get("title")) for item in applied["flow"]["stages"])
        return {
            "reply": f"已按你的反馈把环节调整为 {len(applied['flow']['stages'])} 个：{titles}。"
                     "继续点「通过」或说「通过」开始下一个环节。",
            "flow": applied["flow"],
        }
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
    "active", "cancel", "complete", "get", "handle_chat_command", "latest", "looks_like_mv",
    "parse_review_command", "public", "review", "start",
]