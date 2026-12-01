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
#: **不能自己写 setup/draw**：模板的 core.js 已经定义了 setup/draw（它管画布、
#: 纸纹、像素密度、window.ready 和 renderAt），再定义一次会把它们盖掉，
#: 渲染器就永远等不到 window.ready，直接超时失败。
#: 正确接法是用模板提供的 shots() 注册一个镜头，画布和合成交给 core.js。
_SCENE_JS = """
// image_gen: 一张静态画面（用 shots 注册，交给 core.js 合成）
const SPEC = __SPEC__;
shots([[0, (t) => {
  const [a, b] = SPEC.palette;
  // 背景：从下往上压深的夜色，再加一层水彩晕染
  paint(rectPts(-200, -200, W + 400, H + 400), { wash: a, washOp: 210, ink: null });
  paint(ellPts(W * 0.5, H * 0.92, W * 0.85, H * 0.5, 30, 10),
        { fill: b, fillOp: 60, bleed: .35, tex: .6, ink: null });
  // 远山：两道低饱和的山脊
  paint(ellPts(W * 0.28, H * 0.98, W * 0.5, H * 0.26, 40, 2),
        { wash: mixCol(a, PAL.night, .4), fillOp: 120, bleed: .1, tex: .6, ink: PAL.ink, sw: 1 });
  paint(ellPts(W * 0.78, H * 0.99, W * 0.45, H * 0.22, 40, 2),
        { wash: mixCol(a, PAL.night, .55), fillOp: 110, bleed: .1, tex: .6, ink: PAL.ink, sw: 1 });
  // 星星：固定种子，保证同一提示词每次画出来一样
  for (let i = 0; i < 34; i++) {
    boilSeed('s' + i);
    const x = hash(i) * W, y = hash(i + 90) * H * 0.62;
    paint(starPts(x, y, 2.5 + 4 * hash(i + 40), .35, 4),
          { wash: PAL.cream, washOp: 200, ink: null });
  }
  // 月亮
  boilSeed('moon');
  paint(ellPts(W * 0.76, H * 0.17, 78, 78, 24, 1.5),
        { wash: PAL.cream, fill: PAL.ochre, fillOp: 40, ink: null });
  // 主体：Clawd 站在地面上（模板自带角色，配色跟主题走）
  clawd(W * 0.5, H * 0.72, 26, feel('happy', 0));
  // 地面
  paint(rectPts(-100, H * 0.78, W + 200, H * 0.3),
        { wash: mixCol(a, PAL.ink, .35), washOp: 150, ink: null });
}]]);
"""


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
    spec = {
        "width": int(width),
        "height": int(height),
        "prompt": str(prompt or "")[:400],
        "palette": (palette or ["#0f2a4a", "#f0b060"])[:2],
        "subjectColor": "#f7f3ea",
    }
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
    produced = sorted((workspace / "out" / out_name).glob("*.png"))
    if not produced:
        return {"ok": False, "path": "", "error": "渲染完成但没有产出图片"}

    target = _out_dir() / f"{out_name}.png"
    try:
        shutil.copy2(produced[0], target)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "path": "", "error": f"图片落盘失败：{exc}"}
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
