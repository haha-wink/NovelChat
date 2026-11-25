"""分镜：把 LRC 逐句歌词变成一张「可拍的」分镜表（STORYBOARD.md + storyboard.json）。

painted-animation 的硬门禁是：**先有分镜文本，再写画面**。我们之前的实现只往
STORYBOARD.md 里写「（待填画面）」，等于没有分镜。这里补上：

* 每一句歌词一行：地点 / 画面事件 / 角色动作 / 镜头 / 出镜转场 / 读点。
* 角色来自 ``cast.py``（书架里的主角），整片复用，母题（发间小花）贯穿。
* 有 DeepSeek Key 时让模型润色「事件/动作/镜头/转场/读点」；失败/没 Key 用
  事件模板兜底，**结构永远一致**（渲染器 v1 只有四类事件镜头）。

注意：v1 的渲染器仍按四类事件（车站/车窗/电视/星空）分镜，分镜表描述的是
「这四类镜头在这句歌词上具体怎么演」，不是随便写。第二阶段接「按分镜写场景代码」
后，这张表才会变成真正的权威。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Optional

from core.config import get_settings

#: 渲染器 v1 的四类事件（与 story_gen._BEATS 保持一致）
BEATS = ("station_depart", "window", "tv", "stars")

_BEAT_TEXT = {
    "station_depart": {
        "place": "小镇车站 · 黄昏",
        "event": "火车缓缓出站，车窗一排灯扫过站台；{lead} 拎着行李站在站台目送",
        "action": "{lead} 抬手挥别，发间小花被风掀起",
        "camera": "中景起，缓推至全身",
        "transition": "首镜 iris 打开；之后随节拍硬切",
        "reads": "0.0–1.2 看清站台与列车；1.2–2.6 看清 {lead} 与小花",
    },
    "station_arrive": {
        "place": "小镇车站 · 夜",
        "event": "车头灯扫过站台，列车进站停稳；{lead} 站在黄线后等车",
        "action": "{lead} 提起行李向前一步，回头看一眼空站台",
        "camera": "全景 → 中景，跟车头灯横移",
        "transition": "车灯白闪接下一镜",
        "reads": "0.0–1.4 列车进站；1.4–2.8 看清 {lead} 的犹豫",
    },
    "window": {
        "place": "车厢窗边 · 夜",
        "event": "雨丝斜过车窗；玻璃上映出 {lead} 的倒影，远处山影后退",
        "action": "{lead} 把额头贴近玻璃，呼吸在窗上蒙出一小片雾",
        "camera": "近景，固定机位，雨丝做纵向运动",
        "transition": "玻璃反光淡出",
        "reads": "0.0–1.2 先看到雨与窗；1.2–2.6 再看清倒影里的 {lead}",
    },
    "tv": {
        "place": "候车厅 · 电视前",
        "event": "老电视里游过一条大锦鲤；屏幕下方字幕从「经理」划掉改成「锦鲤」",
        "action": "{lead} 抬头看电视，手停在半空",
        "camera": "电视屏幕特写，扫描线压一层",
        "transition": "电视雪花闪切",
        "reads": "0.0–1.2 看懂电视里的鱼；1.2–2.6 看懂字幕划改",
    },
    "stars": {
        "place": "夜空 · 站台上方",
        "event": "锦鲤跃出画面，鱼尾洒下星尘，落成一颗星；星座连成一朵小花",
        "action": "{lead} 仰头，星星在瞳孔里亮起",
        "camera": "仰拍，慢推向星空",
        "transition": "星尘叠化到黑场",
        "reads": "0.0–1.4 看到鱼跃起；1.4–2.8 看到星星连成花",
    },
}

#: 渲染器的硬边界（写进分镜，防止角色/管理员过度承诺）
HARD_LIMITS = (
    "人物是手绘 Clawd 造型（配色/帽子/道具可定制），不是写实长相；",
    "镜头只有车站、车窗、电视、星空四类事件，不能自由拍任意剧情；",
    "「经理→锦鲤」的字幕划改只在电视镜头生效；",
    "逐帧卡点按歌词句首对齐，不做逐拍切镜。",
)


def _lead_name(cast: list[dict]) -> str:
    return (cast[0]["name"] if cast else "主角")


def _female_name(cast: list[dict]) -> str:
    for item in cast or []:
        if item.get("gender") == "f":
            return item["name"]
    return _lead_name(cast)


def _beat_for(index: int, count: int) -> str:
    if count <= 1:
        return BEATS[0]
    return BEATS[min(len(BEATS) - 1, index * len(BEATS) // max(1, count))]


def _rows(timeline, prompt: str, cast: list[dict], images: list[str]) -> list[dict]:
    rows_in = [(float(s), float(e), str(t)) for s, e, t in (timeline or []) if str(t or "").strip()]
    if not rows_in:
        rows_in = [(0.0, 12.0, "")]
    lead, her = _lead_name(cast), _female_name(cast)
    out: list[dict] = []
    for index, (start, end, text) in enumerate(rows_in):
        if images:
            row = {
                "beat": "image",
                "place": f"用户分镜图 {index % len(images) + 1}",
                "event": "按用户提供的画面推拉（Ken Burns），字幕压在画面下方",
                "action": "—",
                "camera": "缓慢推近 1.04 → 1.10",
                "transition": "交叉叠化",
                "reads": "整句留白给用户画面",
            }
        else:
            beat = _beat_for(index, len(rows_in))
            template = dict(_BEAT_TEXT[beat])
            template["event"] = template["event"].format(lead=lead)
            template["action"] = template["action"].format(lead=lead, her=her)
            template["reads"] = template["reads"].format(lead=lead, her=her)
            row = {"beat": beat, **template}
        row.update({
            "t0": round(start, 2),
            "t1": round(end, 2),
            "lyric": text,
        })
        out.append(row)
    return out


def _llm_rows(rows: list[dict], prompt: str, cast: list[dict]) -> list[dict]:
    """让 DeepSeek 把每一行的画面写具体（失败返回原行）。"""
    api_key = str(get_settings().deepseek_api_key or "").strip()
    if not api_key or not rows:
        return rows
    try:
        from openai import OpenAI
    except Exception:  # noqa: BLE001
        return rows

    cast_text = "、".join(f"{c['name']}（{c.get('role') or '角色'}）" for c in cast) or "主角"
    items = [
        {"i": i, "beat": r["beat"], "lyric": r["lyric"], "place": r["place"]}
        for i, r in enumerate(rows) if r["beat"] != "image"
    ]
    if not items:
        return rows
    try:
        client = OpenAI(api_key=api_key, base_url="https://api.deepseek.com", timeout=45)
        response = client.chat.completions.create(
            model=get_settings().deepseek_model,
            messages=[
                {"role": "system", "content":
                 "你是动画分镜师。只能使用给定的事件类型（车站/车窗/电视/星空），"
                 "把每一句歌词写成可拍的画面。只输出 JSON。"},
                {"role": "user", "content": (
                    f"歌曲需求：{prompt[:400]}\n固定角色：{cast_text}\n\n"
                    f"事件类型说明：{json.dumps({k: v['event'] for k, v in _BEAT_TEXT.items()}, ensure_ascii=False)}\n\n"
                    "为下面每一行补 event（画面事件，≤40字）、action（角色动作，≤30字）、"
                    "camera（镜头，≤20字）、transition（出镜转场，≤12字）、reads（读点，≤40字）。\n"
                    "约束：画面只能画主角一个人；tv 镜头里主角很小，stars 镜头里主角不出镜；"
                    "不要写其他角色的动作，不要新增人物、道具或场景；必须与该句歌词贴合。\n"
                    f"行：{json.dumps(items, ensure_ascii=False)}\n"
                    '输出：{"rows":[{"i":0,"event":"...","action":"...","camera":"...","transition":"...","reads":"..."}]}'
                )},
            ],
            max_tokens=1600,
            temperature=0.4,
            response_format={"type": "json_object"},
        )
        payload = json.loads(response.choices[0].message.content or "{}")
        patch = {int(item["i"]): item for item in payload.get("rows") or []
                 if isinstance(item, dict) and str(item.get("i", "")).isdigit()}
    except Exception:  # noqa: BLE001 - 模型挂了就用模板，分镜必须有
        return rows

    for i, row in enumerate(rows):
        fix = patch.get(i) or {}
        for field, size in (("event", 70), ("action", 50), ("camera", 30),
                            ("transition", 24), ("reads", 70)):
            value = str(fix.get(field) or "").strip()
            if value:
                row[field] = value[:size]
    return rows


def build(
    timeline,
    *,
    prompt: str = "",
    style: str = "watercolor",
    cast: Optional[list[dict]] = None,
    images: Optional[list[str]] = None,
    bpm: float = 0.0,
    duration: float = 0.0,
    use_llm: bool = True,
) -> dict:
    """生成分镜 dict（可直接落盘成 storyboard.json）。"""
    cast = list(cast or [])
    rows = _rows(timeline, prompt, cast, list(images or []))
    rows = _llm_rows(rows, prompt, cast) if use_llm else rows
    lead = _lead_name(cast)
    logline = f"{lead} 在车站/车窗/星空之间走完这支歌的情绪线"
    if prompt:
        logline = f"{lead}：{prompt.strip()[:90]}"
    return {
        "logline": logline,
        "style": style,
        "bpm": float(bpm or 0),
        "duration": float(duration or (rows[-1]["t1"] if rows else 0)),
        "medium": "pixel" if style == "pixel" else "watercolor",
        "world": "一个小镇车站，从黄昏到夜：站台 → 车窗 → 候车厅电视 → 星空",
        "motif": "发间小花（角色卡里置 flower 时贯穿各镜）" if any(c.get("flower") for c in cast) else "同一条站台/同一盏灯",
        "cast": cast,
        "rows": rows,
        "limits": list(HARD_LIMITS),
        "prompt": str(prompt or "")[:400],
    }


def markdown(sb: dict) -> str:
    """分镜 dict → 人看的分镜文档。"""
    lines: list[str] = ["# 分镜 · 剧情 MV", ""]
    lines += [
        "## 整片锁定",
        f"- **Logline：** {sb.get('logline') or ''}",
        f"- **介质 / 风格：** {sb.get('medium') or 'watercolor'}（{sb.get('style') or 'watercolor'}）",
        f"- **一个世界：** {sb.get('world') or ''}",
        f"- **反复母题：** {sb.get('motif') or ''}",
        "- **屏上语言：** 中文（字幕与画面内文字一致）",
        "- **开场 / 收尾：** 车站起，星空收；首尾同一个月台",
        "",
        "## 固定角色",
    ]
    cast = sb.get("cast") or []
    if cast:
        for item in cast:
            bits = [f"**{item['name']}**（{item.get('role') or '角色'}）", f"配色 `{item['look']['col']}`"]
            if item.get("flower"):
                bits.append("发间小花 = 母题")
            if item.get("prop") == "blade":
                bits.append("背长刀")
            elif item.get("prop") == "tie":
                bits.append("领带")
            lines.append("- " + "、".join(bits))
    else:
        lines.append("- （书架里没有可用角色，本片用默认剪影）")
    lines += ["", "## 歌曲网格"]
    lines.append(f"- BPM：{sb.get('bpm') or '未测'}")
    lines.append(f"- 片长：{sb.get('duration') or 0:.1f}s，{len(sb.get('rows') or [])} 句歌词")
    lines.append("- 切镜：按歌词句首对齐（v1 不做逐拍切镜）")
    lines += ["", "## 逐句分镜", ""]
    lines.append("| Clip (s) | 歌词 | 画面事件 | 角色动作 | 镜头 | 出镜转场 | 读点 reads |")
    lines.append("|---|---|---|---|---|---|---|")
    for row in sb.get("rows") or []:
        lyric = str(row.get("lyric") or "（纯音乐）").replace("|", "／")
        lines.append(
            f"| {row.get('t0', 0):.2f}–{row.get('t1', 0):.2f} | {lyric} | {row.get('event') or ''} | "
            f"{row.get('action') or ''} | {row.get('camera') or ''} | {row.get('transition') or ''} | "
            f"{row.get('reads') or ''} |"
        )
    lines += ["", "## 渲染器硬边界（做不到的事）"]
    for item in sb.get("limits") or []:
        lines.append(f"- {item}")
    lines += ["", "---", "确认后渲全片；改分镜请直接说改哪一句。"]
    return "\n".join(lines) + "\n"


def save(job_dir: Path, sb: dict) -> dict:
    """落盘 storyboard.json + STORYBOARD.md，返回路径。"""
    folder = Path(job_dir)
    folder.mkdir(parents=True, exist_ok=True)
    json_path = folder / "storyboard.json"
    md_path = folder / "STORYBOARD.md"
    json_path.write_text(json.dumps(sb, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(markdown(sb), encoding="utf-8")
    return {"json": str(json_path), "markdown": str(md_path)}


def load(job_dir: Path) -> Optional[dict]:
    path = Path(job_dir) / "storyboard.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


__all__ = ["BEATS", "HARD_LIMITS", "build", "load", "markdown", "save"]