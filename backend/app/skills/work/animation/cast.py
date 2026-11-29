"""角色卡：把书架里的角色变成渲染器认识的固定形象。

为什么要这一层：模板（vendor/template）里的 ``clawd()`` 是水彩手绘角色，默认只有
一个粘土色的 Clawd；painted-animation 的做法是**给每个角色写一个绘制函数**
（配色 + 帽子 + 随身道具），整片复用，角色才不会一镜一个样。

我们的剧情 MV 以前画的是黑色剪影，用户反馈「主角色都变了」——其实就是没有角色卡。
这里从 ``characters`` 表里挑 1–3 个角色，按名字/外观描述推出：

* ``look``：Clawd 的身体配色（col / dk / lt）。发色/服色词 → 调色板。
* ``flower``：需求或角色描述里提到「花/发间小花」时，头顶画小花（贯穿母题的锚点）。
* ``prop``：刀/剑 → 背后一把刀刃；领带/西装 → 胸前领带；其它先不画。
* ``gender``：f/m，决定哪句歌词让谁出镜。

产出的 JSON 直接塞进 ``generated.js``，由 ``CAST_JS`` 里的 ``castFigure()`` 绘制。
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Optional

try:  # 同包导入（engine 在 skills.work.animation 下运行时）
    from core import database as db
except ImportError:  # pragma: no cover - 单独跑脚本
    from app.core import database as db


#: 发色/服色短语 → Clawd 调色板 (col, dk, lt)。只认「X发 / X色头 / X色长」这类短语，
#: 不认单个字（否则名字里的「墨」「雪」会把配色带歪）。
_PALETTE_PATTERNS = (
    (r"(银|白|雪|霜)(发|色发|色长)", ("#DCE3EA", "#A6B3C2", "#F5F9FD")),
    (r"(红|绯|赤|朱|玫瑰)(发|色发|色长)", ("#DF8D9C", "#AE5A6D", "#F8CCD5")),
    (r"(金|黄|琥珀)(发|色发|色长)", ("#E7C46B", "#B08A34", "#F7E3A6")),
    (r"(蓝|青)(发|色发|色长)", ("#8FB2D8", "#5B7CA6", "#CBE0F2")),
    (r"(紫|丁香)(发|色发|色长)", ("#B9A6D9", "#846FA8", "#E4D9F4")),
    (r"(棕|褐|栗|咖)(发|色发|色长)", ("#C79A72", "#95694A", "#EBC6A3")),
    (r"(黑|乌)(发|色发|色长)", ("#7B7F92", "#4B4F60", "#A9AEC1")),
)

#: 没有发色线索时，看衣服颜色（风衣 / 长裙 / 校服 / 衬衫）
_CLOTH_PATTERNS = (
    (r"(白|银|雪)(色)?(风衣|长裙|裙|衬衫|外套)", ("#DCE3EA", "#A6B3C2", "#F5F9FD")),
    (r"(红|绯|赤)(色)?(风衣|长裙|裙|衬衫|外套)", ("#DF8D9C", "#AE5A6D", "#F8CCD5")),
    (r"(黑|墨)(色)?(风衣|长裙|裙|衬衫|外套|作战服)", ("#7B7F92", "#4B4F60", "#A9AEC1")),
    (r"(金|黄)(色)?(风衣|长裙|裙|衬衫|外套)", ("#E7C46B", "#B08A34", "#F7E3A6")),
    (r"(蓝|青)(色)?(风衣|长裙|裙|衬衫|外套|校服)", ("#8FB2D8", "#5B7CA6", "#CBE0F2")),
)

#: 没有颜色线索时的兜底配色（粘土 / 玫瑰 / 薄荷 / 丁香 / 赭石）
_FALLBACK = (
    ("#D97757", "#A04E32", "#F5B394"),
    ("#EE9AAE", "#C0637B", "#FBD0DA"),
    ("#8FBF9F", "#5F8F73", "#CDE8D8"),
    ("#B9A6D9", "#846FA8", "#E4D9F4"),
    ("#D9A85C", "#A87A32", "#F2D6A4"),
)

#: 需求/角色描述里的道具词 → 画法（CAST_JS 里实现）
_PROPS = (
    (("花", "发间小花"), "flower"),
    (("刀", "剑", "村雨"), "blade"),
    (("领带", "西装", "正装", "校服"), "tie"),
    (("伞", "雨伞"), "umbrella"),
)

_FEMALE = ("女", "她", "少女", "女孩", "姑娘", "小姐", "夫人", "公主",
           "姐姐", "妹妹", "妈妈", "母亲", "阿姨", "姑娘")
_MALE = ("男主", "男一", "少年", "男孩", "青年", "先生", "哥哥", "弟弟", "爸爸", "父亲", "他")

#: 直接出片、不要分镜门禁的说法
SKIP_GATE_WORDS = ("直接出片", "不用确认", "不用看分镜", "直接渲", "别问了", "直接干")


def resolve_shelf(conversation_id: str = "", shelf_id: str = "") -> str:
    """任务属于哪个书架：显式给 > 从对话反查 > 空（没有角色卡）。"""
    if shelf_id:
        return str(shelf_id)
    if not conversation_id:
        return ""
    try:
        conversation = db.get_conversation(str(conversation_id))
    except Exception:  # noqa: BLE001 - 查不到就当没有书架
        return ""
    return str((conversation or {}).get("shelf_id") or "")


def _mix(hex_color: str, other: str, k: float) -> str:
    """两个 #RRGGBB 按 k 混合（0=原色，1=另一色）。"""
    try:
        a = [int(hex_color[i:i + 2], 16) for i in (1, 3, 5)]
        b = [int(other[i:i + 2], 16) for i in (1, 3, 5)]
    except Exception:  # noqa: BLE001 - 颜色写错就退回原色
        return hex_color
    mixed = [round(x + (y - x) * k) for x, y in zip(a, b)]
    return "#" + "".join(f"{v:02X}" for v in mixed)


def _palette_for(text: str, name: str) -> tuple[str, str, str]:
    for pattern, pal in _PALETTE_PATTERNS:
        if re.search(pattern, text):
            return pal
    for pattern, pal in _CLOTH_PATTERNS:
        if re.search(pattern, text):
            return pal
    digest = hashlib.sha1(str(name or "cast").encode("utf-8")).hexdigest()
    return _FALLBACK[int(digest[:4], 16) % len(_FALLBACK)]


def _gender_of(text: str) -> str:
    if any(word in text for word in _FEMALE):
        return "f"
    if any(word in text for word in _MALE):
        return "m"
    return ""


def _prop_of(text: str) -> str:
    for hints, prop in _PROPS:
        if any(hint in text for hint in hints):
            return prop
    return ""


def _look(name: str, text: str, prompt: str, *, is_lead: bool = False) -> dict:
    """按角色的外观描述定配色/道具；prompt 里的硬要求优先（发间小花/刀）。

    「发间小花」只给主角（海报级母题），不能给每个角色都戴一朵。
    """
    col, dk, lt = _palette_for(text, name)
    flower = bool(re.search(r"(发间|头上|帽子上|戴).{0,4}花", text)) or (
        is_lead and "花" in str(prompt or ""))
    prop = "" if flower else _prop_of(f"{text} {prompt if is_lead else ''}")
    if prop == "flower":
        prop = ""
    return {
        "col": col,
        "dk": dk,
        "lt": lt,
        "flower": flower,
        "prop": prop,
        "gender": _gender_of(f"{name} {text}"),
    }


def _character_blob(character: dict) -> str:
    """角色身上能用来定形象的文本（背景描述 > 原文片段 > 性格）。

    ``appearances`` 是出现次数（整数），不是外观描述——外观在 ``background``
    和 ``excerpts`` 里（抽取时填的），所以这里从两边找颜色词。
    """
    excerpts = character.get("excerpts") or []
    if isinstance(excerpts, str):
        try:
            excerpts = json.loads(excerpts)
        except Exception:  # noqa: BLE001
            excerpts = [excerpts]
    excerpt_text = " ".join(str(item)[:160] for item in excerpts[:2] if str(item or "").strip())
    personality = character.get("personality") or []
    if isinstance(personality, str):
        personality = [personality]
    parts = [
        str(character.get("name") or ""),
        str(character.get("role") or ""),
        str(character.get("background") or "")[:600],
        excerpt_text,
        "、".join(str(item) for item in personality[:6]),
    ]
    return " ".join(part for part in parts if part)


def _pick_named(members: list[dict], prompt: str) -> list[dict]:
    """prompt 里点名的角色排前面（名字/别名命中）。"""
    text = str(prompt or "")
    named: list[dict] = []
    for member in members:
        character_id = str(member.get("character_id") or member.get("id") or "")
        names = [str(member.get("name") or "")]
        try:
            full = db.get_character(character_id) if character_id else None
        except Exception:  # noqa: BLE001
            full = None
        if full:
            raw = full.get("aliases") or []
            if isinstance(raw, str):
                try:
                    raw = json.loads(raw)
                except Exception:  # noqa: BLE001
                    raw = []
            names += [str(alias) for alias in raw if str(alias or "").strip()]
        if any(name and name in text for name in names):
            named.append(member)
    return named


def _prompt_gender(prompt: str) -> str:
    text = str(prompt or "")
    if any(word in text for word in ("女主", "女一", "她", "姑娘", "少女", "女孩")):
        return "f"
    if any(word in text for word in ("男主", "男一", "少年", "男孩")):
        return "m"
    return ""


def build_cast(shelf_id: str, prompt: str = "", *, limit: int = 3) -> list[dict]:
    """书架成员 → 角色卡列表（最多 ``limit`` 个，第一个是主角）。

    没有书架/没有成员时返回空列表，渲染器退回剪影（不报错）。
    """
    if not shelf_id:
        return []
    try:
        members = db.list_shelf_members(str(shelf_id))
    except Exception:  # noqa: BLE001 - 书架坏了不能拖垮渲染
        return []
    if not members:
        return []

    named = _pick_named(members, prompt)
    rest = [m for m in members if m not in named]
    # 需求写了「女主/男主」：先把同性别角色提到最前，主角才不会是路人
    wanted = _prompt_gender(prompt)
    if wanted:
        pool = list(named) + rest
        matched = [m for m in pool
                   if _gender_of(f"{m.get('name') or ''} {m.get('role') or ''}") == wanted]
        ordered = matched + [m for m in pool if m not in matched]
    else:
        ordered = named + rest

    cast: list[dict] = []
    for index, member in enumerate(ordered[:limit]):
        character_id = str(member.get("character_id") or member.get("id") or "")
        try:
            full = db.get_character(character_id) if character_id else None
        except Exception:  # noqa: BLE001
            full = None
        data = {**member, **(full or {})}
        text = _character_blob(data)
        name = str(data.get("name") or "角色")
        look = _look(name, text, prompt, is_lead=(index == 0))
        cast.append({
            "key": f"c{len(cast)}",
            "id": character_id,
            "name": name,
            "role": str(data.get("role") or ""),
            "avatar": str(data.get("avatar") or "🙂"),
            "gender": look["gender"],
            "look": {"col": look["col"], "dk": look["dk"], "lt": look["lt"]},
            "flower": bool(look["flower"]),
            "prop": look["prop"],
        })
    return cast


def cast_js(cast: list[dict]) -> str:
    """角色卡 → JS 常量（塞进 generated.js 的 __CAST__）。"""
    return json.dumps(cast or [], ensure_ascii=False)


#: generated.js 里的角色绘制辅助函数（依赖模板 clawd / paint / inkLine）
CAST_JS = r"""
  // ---------- 角色卡：同一个角色整片复用同一套绘制参数 ----------
  function castPick(gender) {
    if (!CAST.length) return null;
    if (gender) {
      const hit = CAST.find(c => c.gender === (gender === 'female' ? 'f' : 'm'));
      if (hit) return hit;
    }
    return CAST[0];
  }

  // 多角色同框：同一镜可以按 key/名字各画一个角色（castFigure 可重复调用）
  function castByKey(key) { return CAST.find(c => c.key === key) || null; }
  function castByName(name) {
    if (!name) return null;
    return CAST.find(c => c.name === name)
        || CAST.find(c => String(c.name || '').indexOf(String(name)) >= 0) || null;
  }

  function necktieProp(u, sw) {   // 胸前白领 + 藏青领带（角色有「领带/西装」词时）
    paint([[-1.6 * u, -3.9 * u], [0, -3.1 * u], [-.5 * u, -2.4 * u]], { wash: PAL.cream, ink: PAL.ink, sw: sw * .5 });
    paint([[1.6 * u, -3.9 * u], [0, -3.1 * u], [.5 * u, -2.4 * u]], { wash: PAL.cream, ink: PAL.ink, sw: sw * .5 });
    paint([[-.35 * u, -3.4 * u], [.35 * u, -3.4 * u], [.45 * u, -2.3 * u], [0, -1.8 * u], [-.45 * u, -2.3 * u]], { wash: '#34488A', ink: PAL.ink, sw: sw * .55 });
  }

  function bladeProp(u, sw) {     // 斜背在身后的一把长刀（「刀/剑/村雨」）
    paint([[-4.9 * u, -1.4 * u], [-2.1 * u, -10.2 * u], [-1.4 * u, -9.9 * u], [-4.2 * u, -1.1 * u]],
          { wash: PAL.cream, fill: '#B9C4CF', fillOp: 120, ink: PAL.ink, sw: sw * .55 });
    paint([[-4.7 * u, -1.7 * u], [-4.3 * u, -1.0 * u], [-4.0 * u, -1.7 * u]], { wash: PAL.ochre, ink: PAL.ink, sw: sw * .4 });
  }

  function castFigure(c, x, y, u, o = {}) {
    if (!c || !c.look) return false;
    const opts = Object.assign({ tint: null, view: 'front' }, o);
    opts.col = c.look.col; opts.dk = c.look.dk; opts.lt = c.look.lt;
    if (c.flower) opts.hat = 'flower';
    const extra = c.prop === 'tie' ? necktieProp : (c.prop === 'blade' ? bladeProp : null);
    if (extra) {
      const inner = opts.draw;
      opts.draw = (uu, sw) => { extra(uu, sw); if (inner) inner(uu, sw); };
    }
    clawd(x, y, u, opts);
    return true;
  }
"""


def summary_lines(cast: list[dict]) -> list[str]:
    """写进 STORYBOARD.md 的「固定角色」行。"""
    rows: list[str] = []
    for item in cast or []:
        bits = [f"**{item['name']}**（{item.get('role') or '角色'}）"]
        bits.append(f"配色 {item['look']['col']}")
        if item.get("flower"):
            bits.append("发间小花 = 贯穿母题")
        if item.get("prop") == "blade":
            bits.append("背长刀")
        elif item.get("prop") == "tie":
            bits.append("领带")
        rows.append("、".join(bits))
    return rows


def skip_gate(prompt: str) -> bool:
    text = str(prompt or "")
    return any(word in text for word in SKIP_GATE_WORDS)


def prop_label(prop: str) -> str:
    return {"flower": "发间小花", "blade": "长刀", "tie": "领带", "umbrella": "雨伞"}.get(prop, "")


__all__ = [
    "CAST_JS",
    "build_cast",
    "cast_js",
    "prop_label",
    "resolve_shelf",
    "skip_gate",
    "summary_lines",
]