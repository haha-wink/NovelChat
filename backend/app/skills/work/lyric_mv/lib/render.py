"""渲染：逐帧合成 → ffmpeg 编码 → 混音。

分成两步是为了能重渲（只重编码不重画）：

1. ``render_frames()``：并行画帧，存 PNG 序列（每帧都是 t 的纯函数，可以乱序）；
2. ``encode()``：ffmpeg 吃 PNG 序列 + 原曲，出 mp4（H.264 + AAC）。

字幕在这里压（场景不画字，字统一走一条通道），这样：
* 换字体 / 改字号不用重画场景；
* 字始终压在最上层，不会被人物挡住；
* 长句自动折行、逐字淡入。
"""

from __future__ import annotations

import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Callable, Optional

from PIL import Image

from . import paint, shots
from .paint import Canvas, clamp, font, hash01, ramp, smooth, window
from .palette import CREAM, INK, INK_SOFT, mix, shade

DEFAULT_W, DEFAULT_H = 1280, 720
DEFAULT_FPS = 24


# ---------------------------------------------------------------- 字幕

def _wrap(text: str, size: int, max_width: float) -> list[str]:
    """按宽度折行（中文没有空格，按字切；英文按词切）。"""
    probe = Canvas(8, 8)
    text = str(text or "").strip()
    if not text:
        return []
    if probe.text_width(text, size) <= max_width:
        return [text]

    lines: list[str] = []
    current = ""
    for char in text:
        trial = current + char
        if probe.text_width(trial, size) > max_width and current:
            lines.append(current)
            current = char
        else:
            current = trial
    if current:
        lines.append(current)
    return lines


def draw_subtitle(c: Canvas, text: str, *, progress: float, alpha: float,
                  size: int, y: float, color=INK, halo=CREAM) -> None:
    """一句字幕：整句淡入 + 底部一条淡淡的墨带托底。"""
    if alpha <= 0.01 or not text:
        return
    lines = _wrap(text, size, c.w * 0.80)
    if not lines:
        return
    line_h = size * 1.34
    top = y - line_h * (len(lines) - 1) / 2

    # 托底：一条柔和的暗带，让字在任何画面上都读得清
    band_h = line_h * len(lines) + size * 0.85
    widest = max(c.text_width(line, size) for line in lines)
    c.shade_area(paint.rect_points((c.w - widest) / 2 - size * 1.1,
                                   top - line_h * 0.55,
                                   (c.w + widest) / 2 + size * 1.1,
                                   top + line_h * (len(lines) - 1) + line_h * 0.55),
                 (28, 22, 34), alpha=0.20 * alpha, blur=size * 0.55)

    for index, line in enumerate(lines):
        c.text((c.w / 2, top + index * line_h), line, size=size,
               color=color, alpha=alpha, halo=size * 0.10, halo_color=halo)


def _active_subtitle(subs: list[dict], t: float) -> tuple[str, float, float]:
    """返回 (文字, 淡入透明度, 进度)。"""
    for index, sub in enumerate(subs):
        if sub["start"] <= t < sub["end"]:
            span = max(0.2, sub["end"] - sub["start"])
            local = t - sub["start"]
            fade_in = smooth(ramp(local, 0.0, min(0.45, span * 0.5)))
            fade_out = 1.0 - smooth(ramp(t, sub["end"] - min(0.30, span * 0.35),
                                         sub["end"]))
            return sub["text"], min(fade_in, fade_out), clamp(local / span)
    return "", 0.0, 0.0


# ---------------------------------------------------------------- 转场

def _shot_at(plan: list[dict], t: float) -> tuple[dict, int]:
    for index, shot in enumerate(plan):
        if shot["start"] <= t < shot["end"]:
            return shot, index
    if plan:
        return (plan[-1] if t >= plan[-1]["end"] else plan[0]), len(plan) - 1
    return {}, 0


def _frame_alpha(t: float, shot: dict, plan: list[dict], index: int) -> float:
    """镜头淡入淡出（转场）：进镜 0.35s，出镜 0.30s，首尾黑场稍长。"""
    first = index == 0
    last = index == len(plan) - 1
    in_dur = 1.2 if first else 0.35
    out_dur = 1.4 if last else 0.30
    rise = smooth(ramp(t, shot["start"], shot["start"] + in_dur))
    fall = 1.0 - smooth(ramp(t, shot["end"] - out_dur, shot["end"]))
    return clamp(min(rise, fall))


# ---------------------------------------------------------------- 单帧

def render_frame(t: float, *, plan: list[dict], subs: list[dict],
                 width: int = DEFAULT_W, height: int = DEFAULT_H,
                 sub_size: Optional[int] = None, grain: float = 1.0,
                 vignette: float = 0.20) -> Image.Image:
    """画第 t 秒的一帧（纯函数：同样的 t 永远同样的画面）。"""
    shot, index = _shot_at(plan, t)
    params = dict(shot)
    params["start"] = shot.get("start", 0.0)
    params["end"] = shot.get("end", t + 1.0)
    params["dur"] = max(0.3, params["end"] - params["start"])
    params["local"] = t - params["start"]
    # 同一套镜头在片子里会重复出现（四次副歌都走星空）。
    # 传一个 variant 让重复的镜头每次构图略有不同，不然观众会以为卡带了。
    params["variant"] = index
    params["seed"] = str(shot.get("id") or "")

    c = Canvas(width, height, seed="paper")
    shots.draw(str(shot.get("shot") or "night_stars"), c, t, params)

    # 字幕
    text, sub_alpha, _ = _active_subtitle(subs, t)
    if text and sub_alpha > 0.01:
        size = sub_size or int(height * 0.055)
        draw_subtitle(c, text, progress=0.0, alpha=sub_alpha, size=size,
                      y=height * 0.885)

    image = c.finish(vignette=vignette, grain=grain)
    # 整片共用一条调色曲线：对比 + 暗部提亮 + 一点饱和，片子才像一套
    image = paint.grade(image, contrast=1.10, lift=0.06, saturation=1.08)

    # 转场：整帧往纸色里化，而不是直接黑屏
    alpha = _frame_alpha(t, shot, plan, index)
    if alpha < 0.999:
        paper = Image.new("RGB", image.size, (243, 236, 222))
        image = Image.blend(paper, image, alpha)
    return image


def _worker(args) -> tuple[int, str]:
    """进程池里的一帧。"""
    index, t, out_path, options = args
    image = render_frame(t, **options)
    image.save(out_path, "PNG", compress_level=1)
    return index, out_path


# ---------------------------------------------------------------- 批量

def render_frames(*, plan: list[dict], subs: list[dict], duration: float,
                  fps: int = DEFAULT_FPS, out_dir: Path,
                  width: int = DEFAULT_W, height: int = DEFAULT_H,
                  workers: int = 0, sub_size: Optional[int] = None,
                  progress: Optional[Callable[[int, int], None]] = None,
                  start_frame: int = 0, end_frame: Optional[int] = None,
                  start_time: float = 0.0) -> list[str]:
    """并行画完整段帧序列，返回按顺序排好的文件路径。

    ``start_time`` 是这段的第一帧对应的**全片时间**（片段渲染用）：
    帧序号从 0 开始，但画面取的是全片 t=start_time 那一刻，
    这样分镜、字幕、事件都对得上，最后混音只要按 start_time 裁音频。
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    total = int(round(duration * fps))
    end_frame = total if end_frame is None else min(end_frame, total)
    workers = workers or max(2, (os.cpu_count() or 4))

    options = dict(plan=plan, subs=subs, width=width, height=height,
                   sub_size=sub_size)
    tasks = []
    for index in range(start_frame, end_frame):
        t = start_time + index / fps
        path = out_dir / f"f{index:05d}.png"
        if path.exists() and path.stat().st_size > 0:
            continue
        tasks.append((index, t, str(path), options))

    paths: dict[int, str] = {}
    done = 0
    if workers <= 1 or len(tasks) <= 2:
        for task in tasks:
            index, path = _worker(task)
            paths[index] = path
            done += 1
            if progress:
                progress(done, len(tasks))
        return [paths[i] for i in sorted(paths)]

    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_worker, task) for task in tasks]
        for future in as_completed(futures):
            index, path = future.result()
            paths[index] = path
            done += 1
            if progress:
                progress(done, len(tasks))
    return [paths[i] for i in sorted(paths)]


# ---------------------------------------------------------------- 编码

def probe_duration(path) -> float:
    """用 ffmpeg 读媒体时长（秒）。读不到返回 0。"""
    import re as _re
    exe = find_ffmpeg()
    if not exe or not Path(str(path)).is_file():
        return 0.0
    try:
        result = subprocess.run([exe, "-i", str(path)], capture_output=True)
        text = (result.stderr or b"").decode("utf-8", errors="replace")
        match = _re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", text)
        if match:
            hours, minutes, seconds = match.groups()
            return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    except Exception:  # noqa: BLE001
        pass
    return 0.0


def find_ffmpeg(explicit: Optional[str] = None) -> Optional[str]:
    """找 ffmpeg：显式路径 → 环境变量 → 本包 bin/ → PATH → 同仓库 animation 包里的。

    没有全局 ffmpeg 的机器上，动画技能包里那个（``skills/work/animation/bin/ffmpeg.exe``）
    也能直接用，所以按仓库结构往上找一遍。
    """
    if explicit and Path(explicit).is_file():
        return str(explicit)

    env = os.environ.get("LYRIC_MV_FFMPEG") or os.environ.get("FFMPEG_PATH")
    if env and Path(env).is_file():
        return env

    here = Path(__file__).resolve().parent           # .../lyric_mv/lib
    roots = [here.parent, here.parent.parent, here.parent.parent.parent]
    for root in roots:
        for candidate in (root / "bin" / "ffmpeg.exe", root / "bin" / "ffmpeg"):
            if candidate.is_file():
                return str(candidate)

    found = shutil.which("ffmpeg")
    if found:
        return found

    # 同仓库的动画技能包（自包含，带 ffmpeg）
    for root in roots:
        for candidate in (root / "work" / "animation" / "bin" / "ffmpeg.exe",
                          root / "skills" / "work" / "animation" / "bin" / "ffmpeg.exe",
                          root / "backend" / "app" / "skills" / "work" / "animation"
                          / "bin" / "ffmpeg.exe"):
            if candidate.is_file():
                return str(candidate)
    return None


def encode(*, frames_dir: Path, fps: int, out_path: Path,
           audio: Optional[str] = None, ffmpeg: Optional[str] = None,
           crf: int = 20, preset: str = "medium",
           audio_start: float = 0.0, audio_duration: Optional[float] = None,
           progress: Optional[Callable[[str], None]] = None) -> str:
    """PNG 序列 + 原曲 → mp4。"""
    exe = find_ffmpeg(ffmpeg)
    if not exe:
        raise RuntimeError("找不到 ffmpeg：把它放到技能包 bin/ 或加进 PATH")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    cmd = [exe, "-y", "-hide_banner", "-loglevel", "error",
           "-framerate", str(fps), "-i", str(Path(frames_dir) / "f%05d.png")]
    if audio and Path(audio).is_file():
        if audio_start > 0:
            cmd += ["-ss", f"{audio_start:.3f}"]
        if audio_duration:
            cmd += ["-t", f"{audio_duration:.3f}"]
        cmd += ["-i", str(audio)]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", str(crf),
            "-preset", preset, "-movflags", "+faststart"]
    if audio and Path(audio).is_file():
        cmd += ["-c:a", "aac", "-b:a", "192k", "-shortest"]
    cmd += [str(out_path)]
    if progress:
        progress(f"ffmpeg 编码 {out_path.name}")
    # 不用 text=True：中文 Windows 上会按 GBK 解码 ffmpeg 输出，banner 里的
    # 版权符号直接让 subprocess 抛 UnicodeDecodeError
    result = subprocess.run(cmd, capture_output=True)
    if result.returncode != 0:
        detail = (result.stderr or b"").decode("utf-8", errors="replace")
        raise RuntimeError(f"ffmpeg 失败（{result.returncode}）：{detail[-800:]}")
    return str(out_path)


# ---------------------------------------------------------------- 一键

def produce(*, plan: list[dict], subs: list[dict], duration: float,
            audio: str, out_path: Path, fps: int = DEFAULT_FPS,
            width: int = DEFAULT_W, height: int = DEFAULT_H,
            workers: int = 0, keep_frames: bool = False,
            ffmpeg: Optional[str] = None, crf: int = 20,
            start_time: float = 0.0,
            log: Optional[Callable[[str], None]] = None) -> dict:
    """画帧 + 编码 + 混音，返回 {out, frames, seconds}。

    ``duration`` 是**这一段**的长度；``start_time`` 是它在全片里的起点。
    给 ``start_time`` 就能只渲一小段试片（时间轴、字幕、事件都还是全片的）。
    """
    started = time.time()
    say = log or (lambda _msg: None)
    out_path = Path(out_path)
    frames_dir = out_path.parent / "frames"
    if frames_dir.exists() and not keep_frames:
        shutil.rmtree(frames_dir, ignore_errors=True)
    frames_dir.mkdir(parents=True, exist_ok=True)

    total = int(round(duration * fps))

    def _tick(done: int, all_count: int) -> None:
        if all_count and (done % max(1, all_count // 20) == 0 or done == all_count):
            say(f"画帧 {done}/{all_count}")

    render_frames(plan=plan, subs=subs, duration=duration, fps=fps,
                  out_dir=frames_dir, width=width, height=height,
                  workers=workers, progress=_tick, start_time=start_time)
    encode(frames_dir=frames_dir, fps=fps, out_path=out_path, audio=audio,
           ffmpeg=ffmpeg, crf=crf, audio_start=start_time,
           audio_duration=duration, progress=say)
    if not keep_frames:
        shutil.rmtree(frames_dir, ignore_errors=True)
    return {"out": str(out_path), "frames": total,
            "seconds": round(time.time() - started, 1)}
