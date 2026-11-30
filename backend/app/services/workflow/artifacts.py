"""工作流环节产物：把「需要看效果」的子任务输出成可直接在面板里审核的预览图。

设计原则：
* 不依赖 Pillow / chromium：直接生成 SVG（浏览器原生可显示，中文用系统字体）；
* 产物跟环节数据走：设计稿 → 角色卡/场景色板；分镜/关键帧 → 分镜胶片条；
  时间轴 → 节拍条；都可点开看大图；
* 读不到结构化字段就不硬造图（返回空，不耽误流程）。

文件落在 ``<data>/workflow/<flow_id>/``，由 API ``/api/workflow/{id}/artifact/{name}`` 提供。
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Optional
from xml.sax.saxutils import escape

from core.config import get_settings

logger = logging.getLogger(__name__)

_MAX_ITEMS = 8
_FONT = "'Microsoft YaHei','PingFang SC','Noto Sans CJK SC',sans-serif"

#: 应该产出「图/视频/动画」的环节：只有这些才生成预览图
_VISUAL_WORDS = (
    "分镜", "关键帧", "画面", "动画", "动效", "特效", "镜头", "概念图", "预览图",
    "角色", "人设", "角色卡", "场景", "风格", "设计", "概念", "配色", "造型",
    # 视频/成片类节点：能给出分镜/关键帧就先给动画分镜预览
    "渲染", "合成", "对拍", "输出", "成片", "视频",
)

#: 纯数据/流程/文案环节：即使带着 rows/cast 也不生成预览
_DATA_ONLY_WORDS = (
    "整体编排", "编排", "大纲", "歌词", "节拍", "时间轴", "串联", "拆分", "整合",
    "校验", "交付", "汇总", "拼接", "素材", "音频", "文案", "审核", "对齐",
)


def wants_visual_preview(title: str) -> bool:
    """这个环节是不是「应该产出图片/视频/动画」的节点。"""
    text = str(title or "")
    if not text:
        return False
    if any(word in text for word in _DATA_ONLY_WORDS):
        return False
    return any(word in text for word in _VISUAL_WORDS)


def _sheet_for(title: str, data: dict) -> str:
    """按环节标题选预览类型：设计类→设计稿；分镜/关键帧类→胶片条。"""
    text = str(title or "")
    board_words = ("分镜", "关键帧", "画面", "动画", "动效", "特效", "镜头", "预览图",
                   "渲染", "合成", "对拍", "输出", "成片", "视频")
    design_words = ("角色", "人设", "角色卡", "场景", "风格", "设计", "概念", "配色", "造型")
    if any(word in text for word in board_words) and not any(word in text for word in design_words):
        return "board"
    if any(word in text for word in design_words):
        return "design"
    return "board" if (data.get("rows") or data.get("shots") or data.get("keyframes")) else "design"


def _folder(flow_id: str) -> Path:
    safe = re.sub(r"[^0-9a-zA-Z_-]", "", flow_id or "") or "unknown"
    folder = get_settings().data_path / "workflow" / safe
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def _text(value: Any) -> str:
    return escape(str(value or "").strip())[:80]


def _wrap(value: Any, limit: int = 46) -> list[str]:
    text = str(value or "").strip()
    if not text:
        return []
    lines: list[str] = []
    while text and len(lines) < 2:
        lines.append(escape(text[:limit]))
        text = text[limit:]
    return lines


def _svg(width: int, height: int, body: str, title: str) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="{_FONT}">'
        f'<rect width="{width}" height="{height}" fill="#141824"/>'
        f'<text x="24" y="38" fill="#e8d9c8" font-size="20" font-weight="600">'
        f"{escape(title)}</text>"
        f'<line x1="24" y1="52" x2="{width - 24}" y2="52" stroke="#3a4256" stroke-width="1"/>'
        f"{body}</svg>"
    )


def _color(value: Any) -> str:
    palette = ("#D97757", "#EE9AAE", "#8FBF9F", "#B9A6D9", "#D9A85C", "#8FB2D8", "#C79A72", "#7B7F92")
    text = str(value or "")
    if re.fullmatch(r"#[0-9a-fA-F]{6}", text):
        return text
    return palette[sum(ord(ch) for ch in text) % len(palette)] if text else palette[0]


def _design_sheet(flow_id: str, title: str, data: dict) -> Optional[dict]:
    cast = [item for item in (data.get("cast") or data.get("characters") or [])
            if isinstance(item, dict)][: _MAX_ITEMS]
    sets = [item for item in (data.get("sets") or []) if isinstance(item, dict)][: _MAX_ITEMS]
    if not cast and not sets:
        return None
    card_w, card_h = 250, 150
    columns = 4
    rows = max(1, (len(cast) + len(sets) + columns - 1) // columns)
    width = 24 * 2 + columns * card_w + (columns - 1) * 16
    height = 96 + rows * (card_h + 16)
    parts: list[str] = []
    for index, item in enumerate(cast + sets):
        x = 24 + (index % columns) * (card_w + 16)
        y = 76 + (index // columns) * (card_h + 16)
        name = item.get("name") or item.get("title") or "—"
        look = item.get("look") if isinstance(item.get("look"), dict) else {}
        color = _color(look.get("col") or ((item.get("palette") or [""])[0] if isinstance(item.get("palette"), list) else ""))
        detail = look.get("outfit") or item.get("description") or item.get("role") or ""
        props = item.get("props") or item.get("motif_carrier") or ""
        parts.append(
            f'<g><rect x="{x}" y="{y}" rx="12" width="{card_w}" height="{card_h}" '
            f'fill="#20263a" stroke="#3a4256"/>'
            f'<rect x="{x + 14}" y="{y + 16}" rx="8" width="54" height="54" fill="{color}"/>'
            f'<text x="{x + 82}" y="{y + 40}" fill="#f2ece2" font-size="16" font-weight="600">'
            f"{_text(name)}</text>"
            f'<text x="{x + 82}" y="{y + 62}" fill="#9aa3b8" font-size="12">'
            f"{_text('角色卡' if index < len(cast) else '场景')}</text>"
            f'<text x="{x + 14}" y="{y + 100}" fill="#c9d2e6" font-size="12">'
            f"{' '.join(_wrap(detail, 40))}</text>"
            f'<text x="{x + 14}" y="{y + 122}" fill="#8fb2d8" font-size="12">'
            f"{_text(props)}</text></g>"
        )
    svg = _svg(width, height, "".join(parts), f"{title} · 设计稿预览")
    name = f"{flow_id}_{title}_design.svg"
    _folder(flow_id).joinpath(name).write_text(svg, encoding="utf-8")
    return {"kind": "image", "label": f"{title}（设计稿）", "name": name}


def _storyboard_sheet(flow_id: str, title: str, rows: list[dict]) -> Optional[dict]:
    rows = [item for item in rows if isinstance(item, dict)][: _MAX_ITEMS]
    if not rows:
        return None
    frame_w, frame_h = 260, 190
    columns = min(4, len(rows))
    line_rows = (len(rows) + columns - 1) // columns
    width = 24 * 2 + columns * frame_w + (columns - 1) * 16
    height = 96 + line_rows * (frame_h + 16)
    parts: list[str] = []
    for index, row in enumerate(rows):
        x = 24 + (index % columns) * (frame_w + 16)
        y = 76 + (index // columns) * (frame_h + 16)
        t0 = row.get("t0") or 0
        t1 = row.get("t1") or 0
        time_text = f"{float(t0):.1f}s–{float(t1):.1f}s" if t1 else str(t0)
        color = _color(str(row.get("set") or row.get("camera") or index))
        lyric = row.get("lyric") or row.get("event") or row.get("image") or ""
        cast = row.get("cast") or row.get("characters") or []
        cast_text = "、".join(str(name) for name in cast) if isinstance(cast, list) else str(cast)
        parts.append(
            f'<g><rect x="{x}" y="{y}" rx="10" width="{frame_w}" height="{frame_h}" '
            f'fill="#20263a" stroke="#3a4256"/>'
            f'<rect x="{x + 8}" y="{y + 8}" width="{frame_w - 16}" height="78" rx="6" '
            f'fill="{color}" opacity="0.55"/>'
            f'<text x="{x + 16}" y="{y + 34}" fill="#f7f2e8" font-size="13" font-weight="600">'
            f"#{index + 1} {_text(time_text)}</text>"
            f'<text x="{x + 16}" y="{y + 56}" fill="#1b1410" font-size="12">'
            f"{' '.join(_wrap(row.get('set') or row.get('camera') or '', 26))}</text>"
            f'<text x="{x + 12}" y="{y + 108}" fill="#e6ecfa" font-size="12">'
            f"{' '.join(_wrap(lyric, 26))}</text>"
            f'<text x="{x + 12}" y="{y + 136}" fill="#9aa3b8" font-size="11">'
            f"{_text(cast_text)[:40]}</text>"
            f'<text x="{x + 12}" y="{y + 162}" fill="#8fb2d8" font-size="11">'
            f"{' '.join(_wrap(row.get('event') or row.get('fx') or '', 30))}</text></g>"
        )
    svg = _svg(width, height, "".join(parts), f"{title} · 分镜/关键帧预览")
    name = f"{flow_id}_{title}_board.svg"
    _folder(flow_id).joinpath(name).write_text(svg, encoding="utf-8")
    return {"kind": "image", "label": f"{title}（分镜/关键帧）", "name": name}


def render_stage_preview(flow_id: str, stage_key: str, title: str, data: dict) -> list[dict]:
    """只给「该产出图片/视频/动画」的环节生成预览图；其余环节返回空。

    优先用 ClaudeAnimationBase 引擎渲**真实画面**（角色卡实拍 / 逐句分镜），
    渲不出来（没 node/chrome、超时、页面报错）再退回 SVG 示意图——降级不能
    挡住流程，但能渲就一定要渲真图，用户审核的是画面本身。
    """
    if not isinstance(data, dict) or not data:
        return []
    if not wants_visual_preview(title):
        return []
    real = _real_preview(flow_id, stage_key, title, data)
    if real:
        return real
    safe_key = re.sub(r"[^0-9a-zA-Z_-]", "", stage_key or "stage")
    label = str(title or safe_key)[:20]
    artifacts: list[dict] = []
    try:
        rows = data.get("rows") or data.get("shots") or data.get("keyframes")
        design_data = data.get("cast") or data.get("characters") or data.get("sets")
        kind = _sheet_for(title, data)
        if kind == "board" and isinstance(rows, list) and rows:
            sheet = _storyboard_sheet(flow_id, label, rows)
            if sheet:
                target = f"{flow_id}_{safe_key}_board.svg"
                _rename(flow_id, sheet["name"], target)
                artifacts.append({**sheet, "name": target})
        if not artifacts and kind == "design":
            sheet = _design_sheet(flow_id, label, data)
            if sheet:
                target = f"{flow_id}_{safe_key}_design.svg"
                _rename(flow_id, sheet["name"], target)
                artifacts.append({**sheet, "name": target})
        # 走错类型时兜底：设计类没有 cast/sets 但给了分镜行，反之亦然
        if not artifacts and isinstance(rows, list) and rows:
            sheet = _storyboard_sheet(flow_id, label, rows)
            if sheet:
                target = f"{flow_id}_{safe_key}_board.svg"
                _rename(flow_id, sheet["name"], target)
                artifacts.append({**sheet, "name": target})
        if not artifacts and design_data:
            sheet = _design_sheet(flow_id, label, data)
            if sheet:
                target = f"{flow_id}_{safe_key}_design.svg"
                _rename(flow_id, sheet["name"], target)
                artifacts.append({**sheet, "name": target})
    except Exception:  # noqa: BLE001 - 预览生成失败不能影响环节
        logger.exception("工作流预览生成失败：%s/%s", flow_id, stage_key)
        return []
    for item in artifacts:
        item["url"] = f"/api/workflow/{flow_id}/artifact/{item['name']}"
    return artifacts


def _rename(flow_id: str, old: str, new: str) -> None:
    folder = _folder(flow_id)
    source = folder / old
    if source.exists() and old != new:
        source.replace(folder / new)


def _real_preview(flow_id: str, stage_key: str, title: str, data: dict) -> list[dict]:
    """真实画面预览：交给 ClaudeAnimationBase 引擎渲染，失败返回 []（回退 SVG）。"""
    try:
        from services.workflow import preview_render

        return preview_render.render_preview(
            flow_id, stage_key, title, data, folder=_folder(flow_id))
    except Exception:  # noqa: BLE001 - 真实渲染失败必须能降级
        logger.exception("预览：真实渲染失败，回退示意图（%s/%s）", flow_id, stage_key)
        return []


def artifact_file(flow_id: str, name: str) -> Optional[Path]:
    safe = re.sub(r"[^0-9a-zA-Z_.-]", "", name or "")
    if not safe or not safe.endswith((".svg", ".png")):
        return None
    path = _folder(flow_id) / safe
    return path if path.is_file() else None


__all__ = ["artifact_file", "render_stage_preview"]