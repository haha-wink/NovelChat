"""image_gen 技能：真的出一张静态图（不是起渲染任务，也不是 SVG 示意图）。

为什么单独做一个技能：

* 用户说「帮我画一个 clawd」，要的是**一张图**。以前只能走 ``animation``，
  那会起一个后台渲染任务、生成一支片子，用户要的图和拿到的东西对不上；
* 工作流里的「画面设计」预览虽然也是真渲的 PNG，但那是审核用的缩略帧
  （最多 4 张、固定低分辨率），不是交付物。

实现上复用同一套 p5.js + p5.brush 渲染管线（``preview_render`` 的模板与
工作区），只是**只渲一帧**、按交付尺寸出图，产物直接落到 ``<data>/images/``。

设计要点：

* **失败要能降级**：没有 node/chrome 时返回 ``ok=False`` 和原因，不抛异常——
  调用方（技能流程/工作流）据此告诉用户「画不了」而不是假装完成；
* **串行**：和预览共用一把锁，避免多个 chrome 同时起来互相打死；
* **提示词清洗**：只保留画得出来的东西，MV 那套（时间轴/配乐/镜头运动）剔掉。
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Optional

from core.config import get_settings
from core.tools import protocol as tool_protocol

logger = logging.getLogger(__name__)

#: 交付尺寸（单图按这个出；预览帧用的是低分辨率）
_IMAGE_SIZE = (1920, 1080)

#: 单张超时（秒）：冷启动要起 chrome，给足
_TIMEOUT = 240

#: 渲染进程串行（和 preview_render 共用同一台机器/同一个模板工作区）
_LOCK = threading.Lock()

#: 需求里「这些是视频才有的概念」——不该出现在一张图的提示词里
_VIDEO_NOISE = (
    "时间轴", "分镜", "镜头运动", "推拉摇移", "配乐", "BPM", "bpm", "节拍",
    "逐帧", "转场", "MV", "mv", "成片", "渲染成片", "歌词", "副歌", "主歌",
)

#: 从需求里抽出「要画什么」：去掉客套和视频术语
_LEAD_NOISE = re.compile(
    r"^(帮我|请|麻烦|给我|帮忙|想|要|我要)?\s*"
    r"(画|绘制|生成|做|出)?\s*(一个|一张|个|张|幅|副)?\s*"
)


def clean_prompt(text: str) -> str:
    """把用户的话洗成一句「画得出来的」提示词。

    「帮我画一个 clawd，要能动的那种」→「clawd」：去掉客套动词和视频术语，
    留下主体和限定词。清洗后为空就退回原文（总比什么都不画好）。
    """
    body = " ".join(str(text or "").split())
    if not body:
        return ""
    cleaned = _LEAD_NOISE.sub("", body).strip()
    for word in _VIDEO_NOISE:
        cleaned = cleaned.replace(word, " ")
    cleaned = re.sub(r"[，,。.、；;：:]+", "，", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ，,。.")
    return cleaned or body[:200]


def _workspace_and_tools() -> tuple[Optional[Path], dict]:
    """拿渲染工作区 + 工具路径（和环节预览共用一份，省掉 npm install）。

    ``preview_render._prepare()`` 返回的是 ``{"node":…, "chrome":…}``，
    不是布尔值——它准备好模板后把要用的可执行路径一并给出来。
    """
    try:
        from services.workflow import preview_render

        workspace = preview_render._workspace()
        tools = preview_render._prepare(workspace)
        if not tools:
            return None, {}
        return workspace, dict(tools)
    except Exception:  # noqa: BLE001
        logger.exception("image_gen：准备工作区失败")
        return None, {}


def _out_dir() -> Path:
    """出图目录：``<data>/images``。

    必须用 ``data_path``（已解析成绝对路径），不能用 ``data_dir``——
    后者默认是空字符串，拼出来是相对路径 ``images/``，会落到**进程当前目录**，
    结果流程里存了路径、文件却不在那，面板显示不出图（前端拿不到文件）。
    """
    path = get_settings().data_path / "images"
    path.mkdir(parents=True, exist_ok=True)
    return path


#: 单图场景脚本。
#:
#: **不能自己写 setup/draw**：模板的 core.js 已经定义了它们（画布、纸纹、
#: window.ready、renderAt），再定义一次会盖掉，渲染器永远等不到 window.ready。
#: 正确接法是用模板的 shots() 注册镜头。
#:
#: 这个场景**必须真的读 SPEC**：上一版只用了 palette，主体颜色、背景、头顶
#: 装饰全写死，于是「粉色的戴小白花的 clawd」和「橙色 clawd」画出来一模一样——
#: 用户看到的是一张和提示词无关的图。
_SCENE_JS = """
// image_gen: 按 SPEC 画一张静态画面（用 shots 注册，交给 core.js 合成）
const SPEC = __SPEC__;

// 颜色工具：'#rrggbb' <-> [r,g,b]
function toRgb(hex) {
  const h = String(hex || '#888888').replace('#', '');
  const s = h.length === 3 ? h.split('').map(c => c + c).join('') : h;
  const n = parseInt(s, 16);
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
}
function toHex(rgb) {
  return '#' + rgb.map(v => Math.max(0, Math.min(255, Math.round(v)))
    .toString(16).padStart(2, '0')).join('');
}
function shade(hex, k) {          // k<1 变暗，k>1 变亮
  const c = toRgb(hex);
  return toHex(k <= 1 ? c.map(v => v * k) : c.map(v => v + (255 - v) * (k - 1)));
}
function tintMix(a, b, k) {       // 按比例混两色
  const A = toRgb(a), B = toRgb(b);
  return toHex(A.map((v, i) => v + (B[i] - v) * k));
}

shots([[0, (t) => {
  const body = SPEC.bodyColor || '#c9855a';
  const bg   = SPEC.bgColor   || '#0f2a4a';
  const fg   = SPEC.fgColor   || '#f7f3ea';
  const deco = SPEC.decor || [];

  // 1) 背景：整幅铺满，再压一层同色晕染做纸感
  paint(rectPts(-200, -200, W + 400, H + 400),
        { wash: bg, washOp: 255, ink: null });
  paint(ellPts(W * .5, H * .58, W * .78, H * .55, 36, 8),
        { fill: shade(bg, 1.18), fillOp: 55, bleed: .4, tex: .55, ink: null });

  // 2) 场景元素：按 decor 里的关键词挑（夜景/月亮/星星/山/地面/花）
  const has = (k) => deco.includes(k);
  if (has('night') || has('stars')) {
    for (let i = 0; i < 32; i++) {
      boilSeed('star' + i);
      const x = hash(i) * W, y = hash(i + 90) * H * .6;
      paint(starPts(x, y, 2.5 + 4 * hash(i + 40), .35, 4),
            { wash: fg, washOp: 200, ink: null });
    }
  }
  if (has('moon')) {
    boilSeed('moon');
    paint(ellPts(W * .76, H * .17, 76, 76, 24, 1.5),
          { wash: fg, fill: '#e8d9b0', fillOp: 45, ink: null });
  }
  if (has('hill') || has('ground')) {
    paint(ellPts(W * .26, H * .99, W * .52, H * .24, 40, 2),
          { wash: shade(bg, .72), fillOp: 130, bleed: .1, tex: .6,
            ink: shade(bg, .55), sw: 1 });
    paint(ellPts(W * .8, H * .995, W * .46, H * .2, 40, 2),
          { wash: shade(bg, .62), fillOp: 120, bleed: .1, tex: .6,
            ink: shade(bg, .48), sw: 1 });
  }

  // 3) 主体：clawd。颜色来自 SPEC，不是写死的橙色
  const u = SPEC.unit || 26;
  const cx = W * (SPEC.cx != null ? SPEC.cx : .5);
  const cy = H * (SPEC.cy != null ? SPEC.cy : .72);
  // 表情：默认微笑（用户没说心情时也别画成睡着的样子）
  const mood = has('happy') ? 'happy' : (has('sad') ? 'sad' : 'happy');
  // 颜色必须用 col/dk/lt 直接给：tint 只按 55% 混进默认的陶土色，
  // 而且 feel() 自带的 tint 会把它盖掉——那正是「要粉色却出橙色」的原因。
  const opt = Object.assign({}, feel(mood, 0), {
    col: body,
    dk: shade(body, .72),
    lt: tintMix(body, '#ffffff', .45),
  });
  clawd(cx, cy, u, opt);

  // 4) 头顶装饰：花。clawd() 没有花的样式，这里直接画在头顶
  if (has('flower')) {
    const fy = cy - u * 8.6, fr = u * (SPEC.flowerSize || 1.15);
    const petal = SPEC.flowerColor || '#ffffff';
    boilSeed('flower');
    for (let i = 0; i < 5; i++) {
      const a = -Math.PI / 2 + i * Math.PI * 2 / 5;
      paint(ellPts(cx + Math.cos(a) * fr * .82, fy + Math.sin(a) * fr * .82,
                   fr * .72, fr * .62, 18, 1),
            { wash: petal, washOp: 255, ink: shade(petal, .55), sw: 1.1 });
    }
    paint(ellPts(cx, fy, fr * .42, fr * .42, 16, .8),
          { wash: '#f4c95d', washOp: 255, ink: shade('#f4c95d', .55), sw: 1 });
  }
  if (has('hat')) {
    clawd(cx, cy, u, Object.assign({}, opt, { hat: SPEC.hat || 'party' }));
  }

  // 5) 留白时给一层极淡的边角压暗，避免大面积纯色发空
  paint(rectPts(-100, H * .84, W + 200, H * .3),
        { wash: shade(bg, .8), washOp: 40, ink: null });
}]]);
"""


#: 颜色词 -> 色值。中文提示词里最常见的那些，按「主体色」和「背景色」分开用。
_COLOR_WORDS = {
    "粉": "#e8a0b8", "粉红": "#e888a8", "玫红": "#d4567a", "桃": "#f0a888",
    "橙": "#c9855a", "橘": "#c9855a", "黄": "#e8c46a", "金": "#d9a84a",
    "绿": "#7aa87a", "草绿": "#8fbc6a", "墨绿": "#3f6b52", "青": "#6ab8b8",
    "蓝": "#5a8ac9", "深蓝": "#1b2a4a", "天蓝": "#8fc4e8", "紫": "#9a7ac9",
    "红": "#c9564a", "棕": "#8a6a4a", "褐": "#8a6a4a", "米": "#e8ddc8",
    "白": "#f7f3ea", "灰": "#9a9a9a", "黑": "#2b2233",
    "watercolor": "#1b2a4a", "水彩": "#1b2a4a",
}

#: 背景/场景关键词 -> 场景元素（场景脚本按这些挑要画什么）
_SCENE_WORDS = {
    "夜": "night", "星": "stars", "月": "moon", "山": "hill", "地面": "ground",
    "草地": "ground", "沙": "ground", "海": "ground", "雪": "ground",
}


def _color_of(text: str, default: str) -> str:
    """从提示词里挑一个颜色（优先长的词，避免「深蓝」被「蓝」抢走）。"""
    body = str(text or "")
    for word in sorted(_COLOR_WORDS, key=len, reverse=True):
        if word in body:
            return _COLOR_WORDS[word]
    return default


def _subject_unit(width: int, text: str) -> int:
    """按画布宽度算主体尺寸：占画面宽度的 1/3 左右才撑得住 16:9。"""
    ratio = 0.30
    if any(word in text for word in ("特写", "近景", "大头")):
        ratio = 0.42
    elif any(word in text for word in ("远景", "全身", "小一点")):
        ratio = 0.22
    # clawd 身体宽度约 10u，所以 u = 画宽 * ratio / 10
    return max(14, int(int(width) * ratio / 10))


def build_spec(prompt: str, *, style: str = "", palette=None,
               width: int = _IMAGE_SIZE[0], height: int = _IMAGE_SIZE[1]) -> dict:
    """把一句中文提示词翻成场景脚本能用的 SPEC。

    这里做的事很朴素但关键：**把提示词里的颜色/装饰/场景真的变成绘制参数**。
    上一版没有这一步，场景脚本只拿 palette，于是不管你要粉色还是橙色，
    画出来都是同一张图。
    """
    body = str(prompt or "")
    text = f"{body} {style or ''}"

    # ---- 主体色 vs 背景色：必须分开找，否则会搞反 ----
    #
    # 踩过的坑：提示词「一只粉色的 clawd…，浅奶油色纯色背景」里，
    # 「clawd」**后面**还有个颜色词（奶油色）。上一版只取「clawd 前面 12 字」，
    # 找不到就退回「整句第一个颜色词」——于是背景色被当成主体色，
    # 画出来是棕色 clawd + 粉色背景，正好反了（用户截图里就是）。
    #
    # 正确做法：先把「背景/底色/留白」那段切出去，剩下的才是主体描述。
    bg_markers = ("背景", "底色", "背板", "画布")
    body_part, bg_part = body, ""
    for marker in bg_markers:
        pos = body.find(marker)
        if pos >= 0:
            # 往前带一点，把「浅奶油色」这类定语包进来——但**只跨过颜色词本身**，
            # 不能越过上一个分句。固定回退 10 字会把「浅粉背景」里的「粉」
            # 切给背景段，主体就找不到颜色了（上一版正是这样翻车的）。
            cut = pos
            for sep in ("，", "。", "、", "；", ","):
                before = body.rfind(sep, 0, pos)
                if before >= 0:
                    cut = max(cut, before + 1)
                    break
            else:
                cut = max(0, pos - 4)
            body_part, bg_part = body[:cut], body[cut:]
            break

    def _nearest_color(segment: str, anchors: tuple) -> str:
        """在 segment 里找离 anchors 最近的颜色词（长的词优先，避免「蓝」抢「深蓝」）。"""
        best, best_dist = "", 10 ** 9
        for word in sorted(_COLOR_WORDS, key=len, reverse=True):
            pos = segment.find(word)
            if pos < 0:
                continue
            dist = 10 ** 8
            for anchor in anchors:
                apos = segment.lower().find(anchor)
                if apos >= 0:
                    dist = min(dist, abs(pos - apos))
            if dist < best_dist:
                best, best_dist = word, dist
        return _COLOR_WORDS.get(best, "")

    # 修改意见拼在提示词最前面（见 executor._assemble_image），
    # 所以「第一个分句」里的颜色词是用户最新要求，优先于后面对主体的描述。
    # 但要排除「花/帽子」这类装饰分句里的颜色：用户写「头上加个小白花」，
    # 那个「白」是花的颜色，不是主体的颜色。
    def _subject_clause(text: str) -> str:
        for clause in text.replace("。", "，").split("，"):
            body_ = clause.strip()
            if not body_:
                continue
            if any(word in body_ for word in ("花", "帽", "围巾", "背景", "地面")):
                continue
            return body_
        return ""

    first_clause = _subject_clause(body_part)
    body_color = _color_of(first_clause, "") if first_clause else ""
    if not body_color:
        body_color = _nearest_color(
            body_part, ("clawd", "主体", "角色", "人物", "它", "小生物"))
    if not body_color:
        body_color = _color_of(body_part, "")
    # 主体段里没颜色词（「一只 clawd，浅粉背景」）时，别退回去捡背景色：
    # 用一个和背景能拉开的默认色。
    if not body_color:
        body_color = _color_of(text, "") if not bg_part else ""
    if not body_color:
        body_color = "#c9855a"

    bg = _nearest_color(bg_part, ("背景", "底色", "背板", "画布")) if bg_part else ""
    if not bg:
        # 没写背景：给个和主体明显不同的，别让主体糊进背景
        bg = "#f2ece0" if _is_light(body_color) else "#1b2a4a"
    if palette and len(palette) >= 2:
        bg = palette[0] if _is_light(str(palette[0])) == _is_light(bg) else bg
    # 主体和背景撞色时拉开一档
    if body_color.lower() == bg.lower():
        body_color = "#e8a0b8" if not _is_light(bg) else "#8a5a3a"

    decor = []
    for word, tag in _SCENE_WORDS.items():
        if word in text and tag not in decor:
            decor.append(tag)
    for word, tag in (("花", "flower"), ("帽", "hat"), ("笑", "happy"),
                      ("开心", "happy")):
        if word in text and tag not in decor:
            decor.append(tag)

    return {
        "width": int(width),
        "height": int(height),
        "prompt": body[:400],
        "bodyColor": body_color,
        "bgColor": bg,
        "fgColor": "#f7f3ea" if not _is_light(bg) else "#2b2233",
        "decor": decor,
        "flowerColor": _color_of(body[body.find("花") - 6:body.find("花") + 4], "#ffffff")
        if "花" in body else "#ffffff",
        # 主体大小：clawd 的 u 是「一个身体单位」，22 在 1920×1080 下只有
        # 画面 1/6 宽（用户反馈"主体太小"）。按画布宽度换算，留出留白余量。
        "unit": _subject_unit(width, text),
        "cx": 0.5,
        "cy": 0.72,
    }


def _is_light(hex_color: str) -> bool:
    """判断颜色是不是浅色（决定前景用深还是浅）。"""
    try:
        h = str(hex_color).lstrip("#")
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
        return (0.299 * r + 0.587 * g + 0.114 * b) > 150
    except Exception:  # noqa: BLE001 - 解析不了就当深色
        return False


def render_image(
    prompt: str,
    *,
    style: str = "watercolor",
    palette: Optional[list[str]] = None,
    width: int = _IMAGE_SIZE[0],
    height: int = _IMAGE_SIZE[1],
) -> dict:
    """真渲一张 PNG，返回 ``{"ok": bool, "path": str, "error": str}``。"""
    workspace, tools = _workspace_and_tools()
    if workspace is None or not tools:
        return {"ok": False, "path": "",
                "error": "这台机器没有可用的渲染器（缺 node/chrome）或模板准备失败"}

    # 渲染器固定读 src/scenes/preview.js（studio.html 里写死的），
    # 所以这里必须写同一个文件名——写成 image_gen.js 会渲染上一次的残留场景。
    from services.workflow import preview_render

    scene_path = workspace / "src" / "scenes" / preview_render._SCENE_FILE
    scene_path.parent.mkdir(parents=True, exist_ok=True)
    spec = build_spec(prompt, style=style, palette=palette,
                      width=width, height=height)
    scene_path.write_text(
        _SCENE_JS.replace("__SPEC__", json.dumps(spec, ensure_ascii=False)),
        encoding="utf-8")
    # studio.html 要指向这个场景文件，否则渲染器加载的还是模板自带的场景
    if not preview_render._rewrite_studio(workspace / "studio.html"):
        logger.warning("image_gen：studio.html 改写失败")

    out_name = f"img_{int(time.time() * 1000)}"
    cmd = [
        tools["node"], "render.mjs",
        "--stills=0",
        f"--out=out/{out_name}",
        f"--chrome={tools['chrome']}",
    ]
    with _LOCK:
        try:
            completed = subprocess.run(
                cmd, cwd=str(workspace), capture_output=True, text=True,
                timeout=_TIMEOUT, encoding="utf-8", errors="replace",
            )
        except subprocess.TimeoutExpired:
            return {"ok": False, "path": "", "error": f"出图超时（>{_TIMEOUT}s）"}
        except Exception as exc:  # noqa: BLE001
            logger.exception("image_gen：渲染进程失败")
            return {"ok": False, "path": "", "error": f"渲染进程失败：{exc}"}

    if completed.returncode != 0:
        detail = (completed.stderr or "")[-300:]
        return {"ok": False, "path": "", "error": f"渲染失败：{detail}"}

    # 渲染器把帧写到 out/<name>/ 下，找第一张 png
    staging = workspace / "out" / out_name
    produced = sorted(staging.glob("*.png"))
    if not produced:
        return {"ok": False, "path": "", "error": "渲染完成但没有产出图片"}

    target = _out_dir() / f"{out_name}.png"
    try:
        shutil.copy2(produced[0], target)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "path": "", "error": f"图片落盘失败：{exc}"}
    finally:
        # 临时目录必须删：它落在**共用工作区** _preview/out/ 下，
        # 每次出图留一个 4MB 的 img_* 目录，40 次就是 160MB，
        # 而且永远不会有人来清（用户看到的「全局占用只涨不降」）。
        shutil.rmtree(staging, ignore_errors=True)
    return {"ok": True, "path": str(target), "error": ""}


def _tool_image_generate(arguments: dict) -> dict:
    """工具入口：给子 Agent / 工作流调用。"""
    raw = str(arguments.get("prompt") or arguments.get("text") or "").strip()
    prompt = clean_prompt(raw)
    if not prompt:
        return {"ok": False, "error": "没有说要画什么"}
    style = str(arguments.get("style") or "watercolor").strip()
    palette = arguments.get("palette")
    result = render_image(
        prompt,
        style=style,
        palette=palette if isinstance(palette, list) else None,
    )
    if not result.get("ok"):
        return {"ok": False, "error": result.get("error") or "出图失败"}
    return {
        "ok": True,
        "prompt": prompt,
        "style": style,
        "path": result["path"],
        "summary": f"已出图：{prompt[:60]}（{style}）",
    }


tool_protocol.register(
    tool_protocol.ToolSpec(
        name="image_generate",
        description="按描述画一张静态图（插画/海报/封面/头像/立绘），返回图片路径",
        parameters={
            "prompt": {"type": "string",
                       "description": "要画什么：主体、场景、配色、构图、风格"},
            "style": {"type": "string",
                      "description": "风格，默认 watercolor（水彩）"},
            "palette": {"type": "array", "items": {"type": "string"},
                        "description": "配色，例如 [\"#0f2a4a\", \"#f0b060\"]"},
        },
        handler=_tool_image_generate,
        required=("prompt",),
        domain="work",
    )
)
