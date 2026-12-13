"""Canvas 渲染路径（Python 侧）：分镜 JSON → Node/CDP 逐帧 → ffmpeg。

和 ``lib/render.py`` 的关系：
* 分镜（timeline）、字幕、调色规则**完全共用**；
* 画法换成 canvas（``canvas/*.js``），由无头 Chrome 渲。

为什么值得多一条路：
* 纯 Python 画帧 ~500ms/帧（PIL 逐笔高斯模糊），全片 12 分钟；
* Canvas 版 **71ms/帧**，8 个浏览器并行，全片 ~2 分钟。
  瓶颈从「画笔」变成「PNG 编码」，而编码是并行的。

依赖：node（跑 driver.mjs）+ Chrome/Edge（画 canvas）+ ffmpeg（编码）。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable, Optional

from . import render as pyrender

#: canvas 代码目录（和 lib/ 同级）
CANVAS_DIR = Path(__file__).resolve().parent.parent / "canvas"
DRIVER = CANVAS_DIR / "driver.mjs"


def find_node() -> str:
    """找 node：PATH → 常见安装位置。"""
    for name in ("node", "node.exe"):
        found = shutil.which(name)
        if found:
            return found
    for candidate in (r"D:\edge 下载\node\node.exe",
                      r"C:\Program Files\nodejs\node.exe",
                      "/usr/local/bin/node", "/usr/bin/node"):
        if Path(candidate).is_file():
            return candidate
    return ""


def find_chrome(explicit: str = "") -> str:
    """找 Chrome/Edge：显式 → 本包 bin/ → 同仓库 animation 包 → 系统安装。"""
    if explicit and Path(explicit).is_file():
        return explicit
    env = os.environ.get("LYRIC_MV_CHROME", "")
    if env and Path(env).is_file():
        return env

    here = Path(__file__).resolve().parent.parent
    roots = [here, here.parent, here.parent.parent, here.parent.parent.parent]
    for root in roots:
        for rel in (("bin", "chrome", "chrome-headless-shell.exe"),
                    ("bin", "chrome.exe"),
                    ("work", "animation", "bin", "chrome", "chrome-headless-shell.exe"),
                    ("skills", "work", "animation", "bin", "chrome",
                     "chrome-headless-shell.exe")):
            candidate = root.joinpath(*rel)
            if candidate.is_file():
                return str(candidate)

    for candidate in (
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        str(Path.home() / "AppData/Local/Google/Chrome/Application/chrome.exe"),
        "/usr/bin/google-chrome", "/usr/bin/chromium",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ):
        if candidate and Path(candidate).is_file():
            return candidate
    return ""


def available() -> dict:
    node = find_node()
    chrome = find_chrome()
    ffmpeg = pyrender.find_ffmpeg()
    missing = []
    if not node:
        missing.append("node")
    if not chrome:
        missing.append("Chrome/Edge")
    if not ffmpeg:
        missing.append("ffmpeg")
    return {"available": not missing, "missing": missing,
            "node": node, "chrome": chrome, "ffmpeg": ffmpeg or ""}


def default_beats() -> Optional[dict]:
    """内置节拍表（《小镇姑娘》实测值，154.2 BPM / 9 段）。

    副歌加强、重拍反馈、镜头内快切都靠它。没有就用 None，
    退化成「所有段落一样强」——老分镜表照样能渲。
    """
    path = Path(__file__).resolve().parent / "song.beats.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None


def produce(*, plan: list[dict], subs: list[dict], duration: float,
            audio: str, out_path: Path, fps: int = 24,
            width: int = 1280, height: int = 720, workers: int = 4,
            start_time: float = 0.0, crf: int = 20,
            keep_frames: bool = False,
            beats: Optional[dict] = None,
            log: Optional[Callable[[str], None]] = None) -> dict:
    """画帧 + 编码（canvas 路线）。返回 {out, frames, seconds}。"""
    caps = available()
    if not caps["available"]:
        raise RuntimeError("canvas 路线缺：" + "、".join(caps["missing"]))

    say = log or (lambda _msg: None)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    payload = out_path.parent / f"plan_canvas_{int(start_time)}.json"
    if beats is None:
        beats = default_beats()
    payload.write_text(json.dumps({"plan": plan, "subs": subs,
                                   "duration": duration + start_time,
                                   "beats": beats},
                                  ensure_ascii=False), encoding="utf-8")

    cmd = [
        caps["node"], str(DRIVER),
        f"--plan={payload}",
        f"--out={out_path}",
        f"--fps={fps}",
        f"--width={width}",
        f"--height={height}",
        f"--workers={workers}",
        f"--start={start_time}",
        f"--duration={duration}",
        f"--audio-start={start_time}",
        f"--crf={crf}",
        f"--chrome={caps['chrome']}",
        f"--ffmpeg={caps['ffmpeg']}",
    ]
    if audio and Path(audio).is_file():
        cmd.append(f"--audio={audio}")
    if keep_frames:
        cmd.append("--keep-frames")

    started = time.time()
    proc = subprocess.run(cmd, capture_output=True)
    stdout = (proc.stdout or b"").decode("utf-8", errors="replace")
    stderr = (proc.stderr or b"").decode("utf-8", errors="replace")
    for line in stderr.strip().splitlines():
        say(line.strip())

    result = None
    for line in stdout.strip().splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                result = json.loads(line)
            except json.JSONDecodeError:
                continue
    if not result or not result.get("ok"):
        raise RuntimeError(f"canvas 渲染失败：{result or stdout[-800:] or stderr[-800:]}")
    result["seconds"] = round(time.time() - started, 1)
    return result
