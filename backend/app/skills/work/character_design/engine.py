"""character_design 技能：主角/角色设计。

输入用户需求 + 书架群成员，输出可直接给渲染器用的角色卡草案：
真名（从群成员里选，不造「男主/女主」）、性别、定位（主角/配角）、
Clawd 配色、道具（发间小花 / 长刀 / 领带）、母题载体。

规则 + 词表，零模型调用（结果稳定、零延迟）；工作流的「场景·角色·风格设计」
环节会把它和 LLM 草案合并，保证角色名一定落在真实角色上。
"""

from __future__ import annotations

import re

from core.tools import protocol as tool_protocol

_FEMALE = ("女主", "女一", "少女", "女孩", "姑娘", "她", "姐姐", "妹妹")
_MALE = ("男主", "男一", "少年", "男孩", "青年", "他", "哥哥", "弟弟")
_PROPS = (
    (("发间", "小花", "头花", "花"), "flower"),
    (("刀", "剑", "村雨"), "blade"),
    (("领带", "西装", "正装", "校服"), "tie"),
    (("伞", "雨伞"), "umbrella"),
)
_PALETTES = (
    (("银", "白", "雪", "霜"), ("#DCE3EA", "#A6B3C2", "#F5F9FD")),
    (("红", "绯", "赤", "朱"), ("#DF8D9C", "#AE5A6D", "#F8CCD5")),
    (("金", "黄", "琥珀"), ("#E7C46B", "#B08A34", "#F7E3A6")),
    (("蓝", "青", "海"), ("#8FB2D8", "#5B7CA6", "#CBE0F2")),
    (("紫", "丁香"), ("#B9A6D9", "#846FA8", "#E4D9F4")),
    (("棕", "褐", "栗"), ("#C79A72", "#95694A", "#EBC6A3")),
    (("黑", "墨", "乌"), ("#7B7F92", "#4B4F60", "#A9AEC1")),
)


def _hint(text: str, words: tuple[str, ...]) -> bool:
    return any(word in text for word in words)


def _look(name: str, text: str, index: int) -> dict:
    col, dk, lt = "", "", ""
    for words, palette in _PALETTES:
        if _hint(f"{name} {text}", words):
            col, dk, lt = palette
            break
    if not col:
        fallback = (
            ("#D97757", "#A04E32", "#F5B394"),
            ("#EE9AAE", "#C0637B", "#FBD0DA"),
            ("#8FBF9F", "#5F8F73", "#CDE8D8"),
            ("#B9A6D9", "#846FA8", "#E4D9F4"),
            ("#D9A85C", "#A87A32", "#F2D6A4"),
        )
        col, dk, lt = fallback[index % len(fallback)]
    prop = ""
    for words, kind in _PROPS:
        if _hint(text, words):
            prop = kind
            break
    # 母题（发间小花）只给主角色，配角戴同一朵花会削弱"这是她"的辨识
    if prop == "flower" and index > 0:
        prop = ""
    return {"col": col, "dk": dk, "lt": lt, "prop": prop}


def design_roster(text: str, members: list[dict] | None = None) -> list[dict]:
    """把需求 + 群成员变成角色卡草案（真名 + 造型 + 道具）。"""
    body = str(text or "")
    roster = [m for m in (members or []) if str(m.get("name") or "").strip()]
    if not roster:
        return []
    wanted_f = _hint(body, _FEMALE)
    wanted_m = _hint(body, _MALE)
    ordered: list[dict] = []
    if wanted_f:
        ordered += [m for m in roster if _hint(str(m.get("name") or ""), _FEMALE)]
    if wanted_m:
        ordered += [m for m in roster if _hint(str(m.get("name") or ""), _MALE)]
    ordered += [m for m in roster if m not in ordered]

    cast: list[dict] = []
    for index, member in enumerate(ordered[:3]):
        name = str(member.get("name") or "")
        gender = "f" if _hint(body + name, _FEMALE) else ("m" if _hint(body + name, _MALE) else "")
        look = _look(name, body, index)
        cast.append({
            "name": name,
            "role": "主角" if index == 0 else "配角",
            "screen": "lead" if index == 0 else "support",
            "gender": gender,
            "look": look,
            "props": [look["prop"]] if look["prop"] else [],
            "motif_carrier": "发间小花" if look["prop"] == "flower" else "",
        })
    return cast


def _tool_character_design(args: dict) -> dict:
    text = str(args.get("text") or "").strip()
    if not text:
        return {"ok": False, "error": "缺少需求描述"}
    members = []
    try:
        from core import database as db

        shelf_id = str(args.get("shelf_id") or "")
        if shelf_id:
            members = db.list_shelf_members(shelf_id)
    except Exception:  # noqa: BLE001
        members = []
    cast = design_roster(text, members)
    if not cast:
        return {"ok": True, "cast": [], "text": "没拿到群成员，角色设计先留空（由渲染时按需求选角）。"}
    lines = []
    for item in cast:
        bits = [f"{item['name']}（{item['role']}）", f"配色 {item['look']['col']}"]
        if "flower" in item["props"]:
            bits.append("发间小花=母题")
        elif "blade" in item["props"]:
            bits.append("背长刀")
        lines.append("、".join(bits))
    return {"ok": True, "cast": cast, "text": "角色设计：" + "；".join(lines)}


tool_protocol.register(
    tool_protocol.ToolSpec(
        name="character_design",
        description="给 MV/短片设计主角与配角（从书架角色里选真名，定配色/道具/母题载体）",
        parameters={
            "text": {"type": "string", "description": "MV 需求（含角色描述）"},
            "shelf_id": {"type": "string", "description": "书架 id（从群成员里选角）"},
        },
        handler=_tool_character_design,
        required=("text",),
        domain="work",
    )
)