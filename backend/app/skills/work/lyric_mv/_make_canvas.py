"""Canvas 版出片入口：分镜 → 交给 Node/CDP 逐帧渲染 → ffmpeg 编码。

和 lib/render.py 的关系：
* 分镜（timeline.py）、字幕、调色都是同一套；
* 画法换成 canvas（canvas/*.js），由无头 Chrome 渲，快 4~5 倍。

用法：
    python _make_canvas.py                 # 全片
    python _make_canvas.py 0 40            # 只渲 0..40 秒
    python _make_canvas.py 0 40 --workers=6
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lyric_mv import build
from lyric_mv.lib import render as pyrender

LRC = Path(r"D:\edge 下载\小镇姑娘-陶喆-歌词.lrc")
AUDIO = Path(r"D:\edge 下载\M500000ZsfxD0ZTeV6.mp3")
OUT_DIR = ROOT / "lyric_mv" / "out"
CANVAS_DIR = ROOT / "lyric_mv" / "canvas"

DRIVER = CANVAS_DIR / "driver.mjs"


def find_node() -> str:
    import shutil
    for name in ("node", "node.exe"):
        found = shutil.which(name)
        if found:
            return found
    for candidate in (r"D:\edge 下载\node\node.exe", "/usr/local/bin/node"):
        if Path(candidate).is_file():
            return candidate
    raise RuntimeError("找不到 node")


def main() -> None:
    argv = sys.argv[1:]
    positional = [a for a in argv if not a.startswith("--")]
    flags = {}
    for item in argv:
        if item.startswith("--"):
            key, _, value = item[2:].partition("=")
            flags[key] = value or "true"

    start = float(positional[0]) if positional else 0.0
    end = float(positional[1]) if len(positional) > 1 else None

    fps = int(flags.get("fps") or 24)
    workers = int(flags.get("workers") or 4)
    width = int(flags.get("width") or 1280)
    height = int(flags.get("height") or 720)

    lrc_text = LRC.read_text(encoding="utf-8", errors="ignore")
    duration = pyrender.probe_duration(AUDIO) or 295.67
    plan, subs, total = build(lrc_text, duration=duration)
    end = end or total
    span = end - start

    print(f"镜头 {len(plan)} 个，字幕 {len(subs)} 句，"
          f"总长 {total:.1f}s，渲 {start}-{end}s @{fps}fps，{workers} 并行", flush=True)

    name = (f"小镇姑娘_MV_{int(start)}-{int(end)}s.mp4"
            if (start or end < total) else "小镇姑娘_MV.mp4")
    out = OUT_DIR / name

    payload = OUT_DIR / f"plan_{int(start)}_{int(end)}.json"
    # 节拍表：副歌加强 / 重拍反馈 / 镜头内快切都靠它。
    # 找不到就退化成「所有段落一样强」——老分镜表照样能渲。
    beats_path = CANVAS_DIR.parent / "lib" / "song.beats.json"
    beats = None
    if beats_path.is_file():
        try:
            beats = json.loads(beats_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            beats = None
    payload.write_text(json.dumps({
        "plan": plan, "subs": subs, "duration": total, "beats": beats,
    }, ensure_ascii=False), encoding="utf-8")
    if beats:
        print(f"节拍已加载：{len(beats.get('beats', []))} 拍 / "
              f"{len(beats.get('sections', []))} 段 / {beats.get('bpm')} BPM", flush=True)

    cmd = [
        find_node(), str(DRIVER),
        f"--plan={payload}",
        f"--out={out}",
        f"--audio={AUDIO}",
        f"--fps={fps}",
        f"--width={width}",
        f"--height={height}",
        f"--workers={workers}",
        f"--start={start}",
        f"--duration={span}",
        f"--audio-start={start}",
        f"--ffmpeg={pyrender.find_ffmpeg() or ''}",
        f"--chrome={find_chrome() or ''}",
    ]

    started = time.time()
    proc = subprocess.run(cmd, capture_output=True)
    stdout = (proc.stdout or b"").decode("utf-8", errors="replace")
    stderr = (proc.stderr or b"").decode("utf-8", errors="replace")
    if stderr.strip():
        print(stderr.strip(), flush=True)
    print(f"总耗时 {time.time() - started:.1f}s", flush=True)

    result = None
    for line in stdout.strip().splitlines():
        line = line.strip()
        if line.startswith("{"):
            try:
                result = json.loads(line)
            except json.JSONDecodeError:
                continue
    if not result or not result.get("ok"):
        raise SystemExit(f"渲染失败：{result or stdout or stderr}")
    print(f"完成：{result['out']}  "
          f"（{result['frames']} 帧 / 画帧 {result['renderSeconds']}s / "
          f"{result['bytes'] / 1024 / 1024:.1f}MB）")


def find_chrome() -> str:
    from lyric_mv.lib import render as pyrender
    candidates = [
        ROOT / "lyric_mv" / "bin" / "chrome" / "chrome-headless-shell.exe",
        ROOT.parent / "backend/app/skills/work/animation/bin/chrome/chrome-headless-shell.exe",
        Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe"),
    ]
    for item in candidates:
        if item.is_file():
            return str(item)
    return ""


if __name__ == "__main__":
    import io
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    main()
