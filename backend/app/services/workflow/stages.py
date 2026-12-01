"""动态环节表：默认 5 个环节，但第一轮对接（整体编排）后用户可以调整环节数量。

* 固定两端：第一个永远是「整体编排」（对接/方案），最后一个永远是「汇总拼接」（出片）；
* 中间环节数量和名称可由用户反馈决定（1~8 个），key 用 step1..stepN，通用执行器能跑；
* 默认中间三段：场景·角色·风格设计 / 分镜预设 / 歌词节拍串联。
"""

from __future__ import annotations

from typing import Any, Optional

#: 默认 5 环节（MV）：整体编排 + 3 个中间环节 + 汇总拼接
_DEFAULT_MIDDLE = [
    {
        "title": "场景·角色·风格设计",
        "goal": (
            "在整体编排的基础上给出可渲染的设计稿：场景 set 列表（元素与可复用性）、"
            "每个角色的造型/配色/道具/母题载体、整体风格与调色板。"
        ),
    },
    {
        "title": "分镜预设",
        "goal": (
            "把整首歌拆成逐句分镜：每句一行，给出临时时间区块、所在 set、"
            "出镜角色与站位、画面事件、镜头、转场。临时时间只给后续串联用。"
        ),
    },
    {
        "title": "歌词节拍串联",
        "goal": (
            "把歌词按 BPM（或 LRC）排成时间轴，并给每句标出节拍数和逐句特效锚点"
            "（例如唱到「经理」那一拍变锦鲤、字幕划改，下一句锦鲤跃出化星）。"
        ),
    },
]

#: 兼容旧代码的固定定义（MV 默认五环节）
MV_STAGES = ("outline", "design", "storyboard", "sync", "assembly")

_STAGE_META = {
    "outline": {
        "title": "整体编排",
        "goal": (
            "和用户对接后把需求编排成整体方案：世界观（整片在哪、什么时间）、"
            "背景怎么锁死（全片共享的场景/元素/palette）、有哪些角色、谁是主角、"
            "母题（例如发间小花）怎么贯穿、情绪线与首尾呼应，并给出这支片子的环节方案"
            "（用户对流程有反馈就按反馈拆；没有就用默认 5 环节），做不到的部分如实列出。"
        ),
    },
    "assembly": {
        "title": "汇总拼接",
        "goal": "把前面环节通过的产物串起来渲染成片，并去掉分镜的临时时间区块。",
    },
}


def stage_title(key: str) -> str:
    return _STAGE_META.get(key, {}).get("title", key)


def stage_goal(key: str) -> str:
    return _STAGE_META.get(key, {}).get("goal", "")


#: 单图需求的默认中间环节：定画面（不要分镜/时间轴，出片才需要那些）
_IMAGE_MIDDLE = [
    {
        "title": "画面设计",
        "goal": (
            "把需求翻译成一张能画出来的画面：主体是什么、在哪、什么时间/天气、"
            "配色与风格、构图（主体位置/留白/景深）。只写画得出来的东西。"
        ),
    },
]


def default_stages(kind: str = "mv") -> list[dict]:
    """新建工作流：默认 5 环节（整体编排 + 3 中间 + 汇总拼接）。

    ``kind="image"`` 是「只要一张图」的需求：中间只留一个「画面设计」，
    不需要分镜和时间轴——那些是出片才要的，硬加进去用户得点四遍审核。
    """
    if kind == "image":
        return build_plan([dict(item) for item in _IMAGE_MIDDLE])
    if kind == "mv":
        return build_plan()
    return build_plan([])


def default_middle() -> list[dict]:
    return [dict(item) for item in _DEFAULT_MIDDLE]


def make_stage(key: str, title: str, goal: str, *, status: str = "pending") -> dict:
    return {
        "key": key,
        "title": str(title or key)[:40],
        "goal": str(goal or "")[:600],
        "status": status,
        "summary": "",
        "data": {},
        "note": "",
        "attempts": 0,
        "review": {"decision": "", "note": "", "at": ""},
    }


#: 默认中间环节的语义 key（执行器/汇总按它取产物）
_DEFAULT_KEYS = ("design", "storyboard", "sync")


def build_plan(middle: Optional[list[dict]] = None) -> list[dict]:
    """整体编排 + 中间环节 + 汇总拼接。

    * 默认方案（middle=None）：中间三段用语义 key（design/storyboard/sync），
      执行器有专用提示词、汇总环节能直接取产物；
    * 用户自定义方案：中间用 step1..N，执行器按环节标题/目标走通用提示词，
      汇总环节按产物内容（rows/timeline/style）识别分镜/时间轴/设计稿。
    """
    explicit = middle is not None
    items = middle if explicit else default_middle()
    stages = [make_stage("outline", stage_title("outline"), stage_goal("outline"))]
    for index, item in enumerate(items[:8]):
        title = str(item.get("title") or "").strip() or f"环节 {index + 1}"
        goal = str(item.get("goal") or "").strip() or f"按用户需求完成「{title}」。"
        key = f"step{index + 1}"
        if not explicit:
            key = _DEFAULT_KEYS[index] if index < len(_DEFAULT_KEYS) else key
        stages.append(make_stage(key, title, goal))
    stages.append(make_stage("assembly", stage_title("assembly"), stage_goal("assembly")))
    return stages


def middle_of(stages: list[dict]) -> list[dict]:
    """从环节表里取中间环节（去掉首尾固定环节）。"""
    return [
        {"title": stage.get("title") or "", "goal": stage.get("goal") or ""}
        for stage in (stages or [])[1:-1]
    ]


def index_of(stages: list[dict], key: str) -> int:
    for index, stage in enumerate(stages or []):
        if str(stage.get("key") or "") == key:
            return index
    return -1


def status_label(status: str) -> str:
    return {
        "pending": "未开始",
        "running": "进行中",
        "awaiting_review": "待审核",
        "approved": "已通过",
        "rejected": "已驳回",
        "cancelled": "已取消",
        "done": "已完成",
        "failed": "失败",
    }.get(str(status or ""), str(status or ""))


def normalize_plan(raw: Any) -> list[dict]:
    """把前端/模型给的环节方案洗成 [{title, goal}]（1~8 个）。"""
    if isinstance(raw, dict):
        raw = raw.get("stages") or raw.get("items") or []
    if not isinstance(raw, list):
        return []
    cleaned: list[dict] = []
    for item in raw[:8]:
        if isinstance(item, str):
            title, goal = item, ""
        elif isinstance(item, dict):
            title = str(item.get("title") or item.get("name") or "").strip()
            goal = str(item.get("goal") or item.get("description") or "").strip()
        else:
            continue
        if not title:
            continue
        if title in ("整体编排", "汇总拼接"):
            continue
        cleaned.append({"title": title[:40], "goal": goal[:600]})
    return cleaned


__all__ = [
    "MV_STAGES",
    "build_plan",
    "default_middle",
    "default_stages",
    "index_of",
    "make_stage",
    "middle_of",
    "normalize_plan",
    "stage_goal",
    "stage_title",
    "status_label",
]