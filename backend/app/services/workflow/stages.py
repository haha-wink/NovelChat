"""工作流环节定义：把一个 MV/大任务拆成「逐环节执行 + 人工审核」的子任务。

管理员不再一次性跑完整个任务，而是在每个环节停下来等用户审核：
通过才进下一环节；驳回就带着意见重跑当前环节；也可以跳到之前任意环节重来。
全部通过后才把各环节产物串联成最终成片。

环节（MV 类任务）：
1. outline    整体编排：世界观 / 背景锁定 / 角色定位 / 母题 / 情绪线 / 首尾呼应
2. design     场景·角色·风格设计：set 列表、角色造型与道具、色调、风格
3. storyboard 分镜预设：逐句（或逐段）分镜，带临时时间区块
4. sync       歌词节拍串联：BPM / LRC → 时间轴、逐句特效锚点
5. assembly   汇总拼接：把上面产物交给渲染器出片（去临时时间区块）

每个环节的数据（``data``）是结构化 JSON，后面的环节直接读前面的产物。
"""

from __future__ import annotations

#: MV 类任务的环节顺序
MV_STAGES = ("outline", "design", "storyboard", "sync", "assembly")

_STAGE_META = {
    "outline": {
        "title": "整体编排",
        "goal": (
            "把用户需求编排成一支片子的整体方案：世界观（整片在哪、什么时间）、"
            "背景怎么锁死（全片共享的场景/元素/palette）、有哪些角色、谁是主角、"
            "母题（例如发间小花）怎么贯穿、情绪线与首尾呼应、以及做不到的部分要如实列出。"
        ),
    },
    "design": {
        "title": "场景·角色·风格设计",
        "goal": (
            "在整体编排的基础上，给出可渲染的设计稿：场景 set 列表（每个 set 的元素与可复用性）、"
            "每个角色的造型/配色/道具/母题载体、整体风格与调色板。"
            "角色设计要 service 同框多角色：每个角色有 key、造型描述和默认比例。"
        ),
    },
    "storyboard": {
        "title": "分镜预设",
        "goal": (
            "把整首歌（或用户给的片段）拆成逐句分镜：每句一行，给出临时时间区块、"
            "所在 set、出镜角色与站位、画面事件、镜头、转场。"
            "临时时间区块只是给后续串联用，最终渲染会按 BPM/LRC 重排。"
        ),
    },
    "sync": {
        "title": "歌词节拍串联",
        "goal": (
            "把歌词按 BPM（或 LRC）排成时间轴，并给每句标出节拍数和逐句特效锚点"
            "（例如唱到「经理」那一拍电视里人物变锦鲤、字幕划改；下一句锦鲤跃出变星星）。"
            "时间轴要能被渲染器直接使用。"
        ),
    },
    "assembly": {
        "title": "汇总拼接",
        "goal": "把前四个环节通过的产物串起来渲染成片，并去掉分镜的临时时间区块。",
    },
}


def stage_title(key: str) -> str:
    return _STAGE_META.get(key, {}).get("title", key)


def stage_goal(key: str) -> str:
    return _STAGE_META.get(key, {}).get("goal", "")


def default_stages(kind: str = "mv") -> list[dict]:
    """新建工作流时的环节列表（全部 pending）。"""
    keys = MV_STAGES if kind == "mv" else ("outline", "design", "storyboard", "assembly")
    return [
        {
            "key": key,
            "title": stage_title(key),
            "goal": stage_goal(key),
            "status": "pending",
            "summary": "",
            "data": {},
            "note": "",
            "attempts": 0,
            "review": {"decision": "", "note": "", "at": ""},
        }
        for key in keys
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


__all__ = [
    "MV_STAGES",
    "default_stages",
    "index_of",
    "stage_goal",
    "stage_title",
    "status_label",
]