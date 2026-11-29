"""fx_scene 技能：特殊场景 / 逐句特效。

从需求里识别「要在哪一句、哪种镜头里做什么特效」，输出结构化特效表：
- `tv_swap`：「经理」被划掉改成「锦鲤」（电视镜头内变鱼 + 字幕划改）
- `koi_leap`：锦鲤跃出屏幕
- `star`：锦鲤化作闪亮的星星 / 星座连成花
- `flash` 闪白、`wipe` 水彩擦除、`petals` 花瓣飘落、`echo` 首尾呼应
工作流的「歌词节拍串联」环节会把它合并进时间轴，作为逐句 fx 锚点。
"""

from __future__ import annotations

from core.tools import protocol as tool_protocol

#: (触发词, 特效 kind, 说明)
_EFFECT_RULES = (
    (("经理",), "tv_swap", "电视里的人物变锦鲤，字幕「经理」划掉改成「锦鲤」"),
    (("锦鲤跃", "跃出屏幕", "跃出画面"), "koi_leap", "锦鲤从电视/画面里跃出"),
    (("星星", "闪亮"), "star", "鱼尾洒下星尘，落成星星"),
    (("星座",), "star_field", "星星连成星座（可连成小花）"),
    (("闪白", "白闪", "闪屏"), "flash", "全屏闪白过渡"),
    (("擦除", "水彩擦"), "wipe", "水彩笔刷擦除转场"),
    (("花瓣", "落花"), "petals", "花瓣飘落"),
    (("首尾呼应", "呼应"), "echo", "结尾回到开场同一机位/同一列火车"),
)


def detect_effects(text: str) -> list[dict]:
    """识别需求里提到的特效（去重，保留触发词）。"""
    body = str(text or "")
    found: list[dict] = []
    seen: set[str] = set()
    for words, kind, note in _EFFECT_RULES:
        hit = next((word for word in words if word in body), "")
        if hit and kind not in seen:
            seen.add(kind)
            found.append({"kind": kind, "trigger": hit, "note": note})
    return found


def attach_to_timeline(timeline: list[dict], text: str) -> list[dict]:
    """把识别到的特效挂到具体歌词行的 fx 上。

    - 「经理」命中哪一句，就在那句第 4 拍出 tv_swap；
    - 含「锦鲤/星星」的句子补 koi_leap / star；
    - 其余特效放到开头 / 结尾。
    """
    effects = detect_effects(text)
    by_kind = {item["kind"]: item for item in effects}
    rows = [dict(item) for item in (timeline or [])]
    if not rows:
        return rows

    def push(row: dict, kind: str, beat: int, params: dict | None = None) -> None:
        fx = list(row.get("fx") or [])
        if any(str(item.get("kind")) == kind for item in fx):
            return
        fx.append({"beat": beat, "kind": kind, "params": params or {}})
        row["fx"] = fx

    for row in rows:
        lyric = str(row.get("lyric") or "")
        if "经理" in lyric and "tv_swap" in by_kind:
            push(row, "tv_swap", 4, {"from": "经理", "to": "锦鲤"})
        if "锦鲤" in lyric and "跃" in lyric and "koi_leap" in by_kind:
            push(row, "koi_leap", 5)
        if "星星" in lyric and "star" in by_kind:
            push(row, "star", 1)
        if "闪白" in lyric and "flash" in by_kind:
            push(row, "flash", 1)
    if "wipe" in by_kind and rows:
        push(rows[0], "wipe", 1)
    return rows


def _tool_fx_scene(args: dict) -> dict:
    text = str(args.get("text") or "").strip()
    if not text:
        return {"ok": False, "error": "缺少需求描述"}
    effects = detect_effects(text)
    if not effects:
        return {"ok": True, "text": "这条需求里没识别出需要逐句特效的地方。", "effects": []}
    lines = [f"{item['kind']}（触发：{item['trigger']}）—— {item['note']}" for item in effects]
    return {"ok": True, "text": "特效设计：\n" + "\n".join(lines), "effects": effects}


tool_protocol.register(
    tool_protocol.ToolSpec(
        name="fx_scene",
        description="设计特殊场景/逐句特效（锦鲤跃屏、化星、字幕划改、闪白、擦除、首尾呼应）",
        parameters={"text": {"type": "string", "description": "MV 需求（含特效描述）"}},
        handler=_tool_fx_scene,
        required=("text",),
        domain="work",
    )
)