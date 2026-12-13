"""lyric_mv 技能的工具：起任务、查进度、看能力。

和 animation 技能一样的契约：**起任务立刻返回**，渲染在后台线程跑，
每步写 ``status.json``，前端任务栏读它显示进度。

```
聊天回合内                       后台线程
lyric_mv_start ──起任务──►  分镜 → 画帧 → 编码 → 混音
   400ms 返回 job_id             每帧/每步写 status.json
        │                              │
        └── 素材: "正在做，好了发你" ───┘
```

工具：

* ``lyric_mv_start``：起任务（prompt / lyrics / lyrics_file / audio / duration / section）
* ``lyric_mv_status``：查进度（stage / percent / out / storyboard）
* ``lyric_mv_capabilities``：这台机器能不能渲（ffmpeg / 字体 / 中文字体）
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import traceback
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

from core.config import get_settings
from core.paths import DATA_DIR, PROJECT_ROOT
from core.tools import protocol as tool_protocol

from .lib import palette, paint, render, scenes, shots, storyboard, timeline
from .lib import render_canvas

logger = logging.getLogger(__name__)

_LOCK = threading.RLock()
_JOBS: dict[str, dict] = {}
_SLOT = threading.Semaphore(1)      # 同一时间只渲一个（CPU 全给一个任务更快）

STAGE_QUEUED = "queued"
STAGE_STORYBOARD = "storyboard"
STAGE_FRAMES = "frames"
STAGE_ENCODE = "encode"
STAGE_DONE = "done"
STAGE_FAILED = "failed"

STAGE_LABELS = {
    STAGE_QUEUED: "排队中",
    STAGE_STORYBOARD: "写分镜",
    STAGE_FRAMES: "画画面",
    STAGE_ENCODE: "编码混音",
    STAGE_DONE: "完成",
    STAGE_FAILED: "失败",
}

_LRC_STAMP = re.compile(r"\[\d{1,3}:\d{1,2}(?:[.:]\d{1,3})?\]")


# ---------------------------------------------------------------------------
# 目录与状态
# ---------------------------------------------------------------------------

def jobs_dir() -> Path:
    path = Path(DATA_DIR) / "lyric_mv"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_status(job: dict) -> None:
    try:
        target = Path(job["dir"]) / "status.json"
        target.write_text(json.dumps(job, ensure_ascii=False, indent=2),
                          encoding="utf-8")
    except Exception:  # noqa: BLE001 - 状态写不进去不该影响渲染
        logger.exception("写任务状态失败")


def _touch(job_id: str, stage: str, **extra) -> None:
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is None:
            return
        job.update(extra)
        job["stage"] = stage
        job["stage_label"] = STAGE_LABELS.get(stage, stage)
        job["updated_at"] = datetime.now().isoformat(timespec="seconds")
        _write_status(job)


# ---------------------------------------------------------------------------
# 能力探测
# ---------------------------------------------------------------------------

def capabilities() -> dict:
    """这台机器能不能渲：两条路线分别报。

    * ``canvas``：node + Chrome/Edge + ffmpeg（**快，默认**）
    * ``pillow``：Pillow + numpy + ffmpeg（慢 7 倍，但没有浏览器也能出片）
    """
    ffmpeg = render.find_ffmpeg()
    try:
        import PIL  # noqa: F401
        has_pillow = True
    except Exception:  # noqa: BLE001
        has_pillow = False
    try:
        import numpy  # noqa: F401
        has_numpy = True
    except Exception:  # noqa: BLE001
        has_numpy = False

    # 中文字体：字幕全靠它，没有字体会渲成豆腐块
    font_ok = False
    try:
        probe = paint.font(32)
        font_ok = getattr(probe, "path", "") != ""
    except Exception:  # noqa: BLE001
        font_ok = False

    canvas_caps = render_canvas.available()
    pillow_missing = []
    if not ffmpeg:
        pillow_missing.append("ffmpeg")
    if not has_pillow:
        pillow_missing.append("Pillow")
    if not has_numpy:
        pillow_missing.append("numpy")
    if not font_ok:
        pillow_missing.append("中文字体")

    # 默认路线：canvas 能用就用 canvas
    if canvas_caps["available"]:
        renderer = "canvas"
        missing: list[str] = []
    elif not pillow_missing:
        renderer = "pillow"
        missing = []
    else:
        renderer = ""
        missing = canvas_caps["missing"] + pillow_missing

    return {
        "available": bool(renderer),
        "renderer": renderer,
        "missing": missing,
        "ffmpeg": ffmpeg or "",
        "pillow": has_pillow,
        "numpy": has_numpy,
        "font": font_ok,
        "canvas": canvas_caps,
        "workers": os.cpu_count() or 4,
        "shots": sorted(shots.SHOTS),
        "moods": sorted(palette.MOODS),
    }


# ---------------------------------------------------------------------------
# 歌词 / 音频
# ---------------------------------------------------------------------------

def _decode_text(raw: bytes) -> str:
    """LRC 编码很杂：先 UTF-8，再 GB18030，最后按错误忽略。"""
    for encoding in ("utf-8-sig", "utf-8", "gb18030", "big5"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


def read_lyrics(*, lyrics: str = "", lyrics_file: str = "") -> tuple[str, str]:
    """拿到歌词文本：直接给的 > 文件 > 音频内嵌标签 > 同名 .lrc。返回 (文本, 来源)。"""
    if str(lyrics or "").strip():
        return str(lyrics), "prompt"
    if lyrics_file:
        path = Path(lyrics_file)
        if path.is_file():
            return _decode_text(path.read_bytes()), str(path)
    return "", ""


def id3_title(audio: str) -> str:
    """读 mp3 的 TIT2（歌名）。读不到返回空串。

    用途只有一个：音频文件名是乱码串（`M500000ZsfxD0ZTeV6.mp3` 这种抖音下载名）时，
    靠歌名去找旁边那个 `小镇姑娘-陶喆-歌词.lrc`。
    """
    if not audio or not Path(audio).is_file():
        return ""
    try:
        raw = Path(audio).read_bytes()[:65536]
    except Exception:  # noqa: BLE001
        return ""
    if not raw.startswith(b"ID3") or len(raw) < 20:
        return ""
    version = raw[3]
    if version >= 4:
        size = ((raw[6] & 0x7F) << 21) | ((raw[7] & 0x7F) << 14) \
               | ((raw[8] & 0x7F) << 7) | (raw[9] & 0x7F)
    else:
        size = int.from_bytes(raw[6:10], "big")
    body = raw[10:10 + size]
    index = body.find(b"TIT2")
    if index < 0:
        return ""
    frame = body[index + 4:index + 4 + 400]
    if len(frame) < 6:
        return ""
    frame_size = int.from_bytes(frame[:4], "big")
    # ID3v2.3/2.4 的帧头是 ID(4) + size(4) + flags(2)，payload 从第 6 个字节开始。
    # 漏掉 flags 那两字节，编码位就会读成 0x00，整串歌名变成乱码。
    payload = frame[6:6 + frame_size - 2] if 0 < frame_size < 400 else frame[6:]
    if not payload:
        return ""
    encoding, text_bytes = payload[0], payload[1:]
    if encoding == 1:
        try:
            return text_bytes.decode("utf-16", errors="ignore").strip("\x00 ").strip()
        except Exception:  # noqa: BLE001
            return ""
    if encoding == 2:
        return text_bytes.decode("utf-16-be", errors="ignore").strip("\x00 ").strip()
    if encoding == 3:
        return text_bytes.decode("utf-8", errors="ignore").strip("\x00 ").strip()
    return text_bytes.decode("latin-1", errors="ignore").strip("\x00 ").strip()


def find_sidecar_lrc(audio: str) -> str:
    """音频旁边的同名 .lrc。

    查找顺序：`歌.mp3` → `歌.lrc` → 用 ID3 歌名匹配 → 用文件名里的词匹配。
    抖音下载的文件名是一串 ID，所以 ID3 那条很关键。
    """
    if not audio:
        return ""
    path = Path(audio)
    folder = path.parent
    if not folder.is_dir():
        return ""

    stem = path.stem
    for candidate in (folder / f"{stem}.lrc", folder / f"{stem}.LRC"):
        if candidate.is_file():
            return str(candidate)

    lrc_files = list(folder.glob("*.lrc")) + list(folder.glob("*.LRC"))
    if not lrc_files:
        return ""

    # 用 ID3 歌名匹配
    title = id3_title(audio)
    if title:
        core = re.split(r"[（(\[]", title)[0].strip()
        for candidate in lrc_files:
            if core and core in candidate.stem:
                return str(candidate)

    # 用文件名里的词匹配
    keywords = [part for part in re.split(r"[-_\s.]", stem) if len(part) >= 2]
    for candidate in lrc_files:
        name = candidate.stem
        if any(word in name for word in keywords):
            return str(candidate)
    return ""


def probe_duration(audio: str) -> float:
    """用 ffmpeg 读音频时长（秒）。读不到返回 0。

    ``text=True`` 在中文 Windows 上会按 GBK 解码 ffmpeg 的 stderr，遇到非 GBK
    字节直接抛 UnicodeDecodeError（ffmpeg 的 banner 里有版权符号）。所以这里
    显式按 UTF-8 + replace 解码。
    """
    ffmpeg = render.find_ffmpeg()
    if not ffmpeg or not audio or not Path(audio).is_file():
        return 0.0
    try:
        result = subprocess.run([ffmpeg, "-i", str(audio)], capture_output=True,
                                timeout=60)
        stderr = (result.stderr or b"").decode("utf-8", errors="replace")
        match = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", stderr)
        if match:
            hours, minutes, seconds = match.groups()
            return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    except Exception:  # noqa: BLE001
        logger.exception("读音频时长失败：%s", audio)
    return 0.0


def parse_section(text: str) -> str:
    """从用户话里认出「只做副歌 / 只做主歌」。"""
    body = str(text or "").lower()
    if any(word in body for word in ("副歌", "高潮", "chorus", "重复最多")):
        return "chorus"
    if any(word in body for word in ("主歌", "第一段", "verse")):
        return "verse"
    return ""


def slice_section(entries: list[dict], section: str) -> tuple[list[dict], float]:
    """截一段歌词，返回 (截后的行, 起点秒)。副歌 = 重复最多的连续段。"""
    if not entries or not section:
        return entries, 0.0
    texts = [str(item.get("text") or "") for item in entries]
    if section == "verse":
        # 主歌：第一段副歌之前
        for index, text in enumerate(texts):
            if text.strip() and texts.count(text) >= 2:
                if index > 0:
                    return entries[:index], 0.0
        return entries, 0.0

    # chorus：找重复次数最多的那一句，取它第一次出现到下一个非重复句为止
    best_text, best_count = "", 0
    for text in texts:
        text = text.strip()
        if len(text) < 4:
            continue
        count = texts.count(text)
        if count > best_count:
            best_text, best_count = text, count
    if best_count < 2:
        return entries, 0.0
    start_index = next(i for i, t in enumerate(texts) if t.strip() == best_text)
    # 往前收到上一句重复句开始的位置（一整段副歌）
    while start_index > 0 and texts.count(texts[start_index - 1].strip()) >= 2:
        start_index -= 1
    end_index = start_index
    while end_index < len(entries) and texts.count(texts[end_index].strip()) >= 2:
        end_index += 1
    chunk = entries[start_index:end_index]
    return chunk, float(chunk[0]["start"]) if chunk else 0.0


# ---------------------------------------------------------------------------
# 分镜
# ---------------------------------------------------------------------------

def _build_plan(entries: list[dict], *, total: float, section: str,
                offset: float) -> list[dict]:
    """选哪套分镜。

    **全片走 v2**（71 个镜头，2–6 秒一镜）：v1 是「一个事件一个镜头」，
    24 个镜头撑 295 秒，平均 12.3 秒一镜，观众看到的是「一张图挂十几秒」。
    v2 把每段拆成 3–5 秒的镜头，相邻镜头换景别。

    **截段还是 v1**：v2 的分镜表是按段落起点铺的绝对时间（前奏 5 镜、
    主歌1 5 镜……），截中间一段时那些镜头对不上歌词。截段走 v1 的
    「歌词行 → 事件」匹配，画面和句子仍然同步。
    """
    if section:
        return timeline.build_plan(entries, audio_end=total)
    try:
        from .lib.plan_v2 import build_plan_v2
        plan = build_plan_v2(duration=total, entries=entries)
    except Exception:  # noqa: BLE001 - v2 出问题不能把整片拖死
        logger.exception("v2 分镜生成失败，退回 v1")
        return timeline.build_plan(entries, audio_end=total)
    return plan or timeline.build_plan(entries, audio_end=total)


# ---------------------------------------------------------------------------
# 起任务
# ---------------------------------------------------------------------------

def create_job(*, prompt: str, lyrics: str = "", lyrics_file: str = "",
               audio: str = "", duration: float = 0.0, section: str = "",
               width: int = 1280, height: int = 720, fps: int = 24,
               quality: str = "", conversation_id: str = "",
               title: str = "") -> dict:
    caps = capabilities()
    if not caps["available"]:
        return {"ok": False,
                "error": "这台机器还不能渲 MV，缺：" + "、".join(caps["missing"])}

    text, source = read_lyrics(lyrics=lyrics, lyrics_file=lyrics_file)
    if not text and audio:
        sidecar = find_sidecar_lrc(audio)
        if sidecar:
            text = _decode_text(Path(sidecar).read_bytes())
            source = sidecar
    if not text:
        return {"ok": False,
                "error": "没找到歌词：贴歌词、给 .lrc 路径，或把同名 .lrc 放在歌旁边"}

    entries = timeline.parse_lrc(text)
    if len(entries) < 2:
        # 没有时间戳：按行平均分配，至少让画面能跟着句子走
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        entries = []
        span = duration or max(10.0, len(lines) * 4.0)
        for index, line in enumerate(lines):
            entries.append({"start": round(span * index / max(1, len(lines)), 3),
                            "text": line})

    request = parse_section(section) or parse_section(prompt)
    if request:
        entries, offset = slice_section(entries, request)
    else:
        offset = 0.0

    audio_path = str(audio or "")
    audio_len = probe_duration(audio_path) if audio_path else 0.0
    if audio_len:
        audio_len = max(0.0, audio_len - offset)
    total = float(duration or audio_len or (entries[-1]["start"] + 4.0))
    if request and audio_len:
        total = min(total, audio_len)

    # 时间轴平移到 0：截段后所有 start 减 offset
    if offset:
        for entry in entries:
            entry["start"] = max(0.0, float(entry["start"]) - offset)

    plan = _build_plan(entries, total=total, section=request, offset=offset)
    subs = timeline.subtitles(entries)
    if not plan:
        return {"ok": False, "error": "分镜没生成出来（歌词解析为空）"}

    job_id = uuid.uuid4().hex[:12]
    folder = jobs_dir() / job_id
    folder.mkdir(parents=True, exist_ok=True)

    fast = str(quality or "").lower() in ("fast", "720", "720p", "quick")
    job = {
        "id": job_id,
        "dir": str(folder),
        "prompt": str(prompt or ""),
        "title": str(title or ""),
        "audio": audio_path,
        "audio_offset": offset,
        "lyrics_source": source,
        "duration": round(total, 2),
        "section": request or "full",
        "width": int(width),
        "height": int(height),
        "fps": 12 if fast else int(fps),
        "quality": "fast" if fast else "standard",
        "renderer": caps["renderer"],
        # 节拍表：副歌加强 / 重拍反馈 / 镜头内快切都靠它
        "beats": render_canvas.default_beats(),
        "conversation_id": str(conversation_id or ""),
        "stage": STAGE_QUEUED,
        "stage_label": STAGE_LABELS[STAGE_QUEUED],
        "percent": 0,
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "out": "",
        "storyboard": "",
        "preview": "",
        "shots": len(plan),
        "subtitle_lines": len(subs),
        "error": "",
    }
    with _LOCK:
        _JOBS[job_id] = job
    _write_status(job)
    (folder / "plan.json").write_text(
        json.dumps({"plan": plan, "subs": subs}, ensure_ascii=False, indent=2),
        encoding="utf-8")

    thread = threading.Thread(target=_run_job, args=(job_id,), daemon=True,
                              name=f"lyric-mv-{job_id}")
    thread.start()
    return {"ok": True, "job_id": job_id, "dir": str(folder),
            "shots": len(plan), "duration": round(total, 2),
            "section": request or "full",
            "note": f"分镜 {len(plan)} 个镜头、字幕 {len(subs)} 句，"
                    f"时长 {total:.0f} 秒，正在后台渲染"}


# ---------------------------------------------------------------------------
# 后台渲染
# ---------------------------------------------------------------------------

def _run_job(job_id: str) -> None:
    with _LOCK:
        job = dict(_JOBS.get(job_id) or {})
    if not job:
        return

    folder = Path(job["dir"])
    out_path = folder / f"{job.get('title') or '歌词MV'}.mp4"
    slot_held = False
    try:
        if not _SLOT.acquire(blocking=False):
            _touch(job_id, STAGE_QUEUED, note="排队中（前面还有一个 MV 在渲）")
            _SLOT.acquire()
        slot_held = True

        payload = json.loads((folder / "plan.json").read_text(encoding="utf-8"))
        plan = payload["plan"]
        subs = payload["subs"]

        # 1. 分镜表：先把要拍什么写下来，出问题好对
        _touch(job_id, STAGE_STORYBOARD, percent=2)
        board = storyboard.write_storyboard(
            folder / "STORYBOARD.md", plan, subs,
            title=job.get("title") or "歌词 MV", total=job["duration"],
            audio=job.get("audio") or "")
        _touch(job_id, STAGE_STORYBOARD, storyboard=str(board), percent=4)

        # 2. 关键帧（任务栏先给用户看几张，不用等全片）
        preview_path = folder / "preview.png"
        _render_preview(plan, subs, preview_path, job)
        _touch(job_id, STAGE_FRAMES, preview=str(preview_path), percent=6)

        # 3. 全片
        started = time.time()

        def _log(message: str) -> None:
            # 两条路线的日志格式都认：pillow 是「画帧 120/7096」，
            # canvas 是「帧 120/7096  1.5 帧/秒  剩 7 秒」
            match = re.search(r"(\d+)/(\d+)", message)
            if match and ("画帧" in message or message.lstrip().startswith("帧")):
                done, total = int(match.group(1)), int(match.group(2))
                percent = 6 + int(88 * done / max(1, total))
                _touch(job_id, STAGE_FRAMES, percent=percent,
                       frames_done=done, frames_total=total,
                       elapsed=round(time.time() - started, 1))
            elif message.startswith("ffmpeg") or "编码" in message:
                _touch(job_id, STAGE_ENCODE, percent=95)

        # 两条渲染路线：canvas（快，默认）失败或不可用时退回 pillow（慢但稳）
        caps_now = capabilities()
        renderer = str(job.get("renderer") or caps_now["renderer"] or "pillow")
        _touch(job_id, STAGE_FRAMES, renderer=renderer, percent=6)
        if renderer == "canvas":
            result = render_canvas.produce(
                plan=plan, subs=subs, duration=job["duration"],
                audio=job.get("audio") or "", out_path=out_path,
                fps=job.get("fps") or 24, width=job.get("width") or 1280,
                height=job.get("height") or 720,
                workers=job.get("canvas_workers") or min(8, caps_now["workers"]),
                beats=job.get("beats"),
                log=_log)
        else:
            result = render.produce(
                plan=plan, subs=subs, duration=job["duration"],
                audio=job.get("audio") or "", out_path=out_path,
                fps=job.get("fps") or 24, width=job.get("width") or 1280,
                height=job.get("height") or 720,
                workers=job.get("workers") or 0, log=_log)
        _touch(job_id, STAGE_DONE, percent=100, out=result["out"],
               seconds=result["seconds"], renderer=renderer)
    except Exception as exc:  # noqa: BLE001 - 后台线程不能把异常漏出去
        logger.exception("歌词 MV 渲染失败：%s", job_id)
        _touch(job_id, STAGE_FAILED, error=f"{type(exc).__name__}: {exc}",
               traceback=traceback.format_exc()[-1500:])
    finally:
        if slot_held:
            _SLOT.release()


def _render_preview(plan: list[dict], subs: list[dict], path: Path,
                    job: dict) -> None:
    """四宫格关键帧：每个镜头抽一格，拼成一张联系表。"""
    try:
        from PIL import Image
    except Exception:  # noqa: BLE001
        return
    picks = _spread(plan, 4)
    thumbs = []
    for shot in picks:
        t = shot["start"] + shot["dur"] * 0.6
        image = render.render_frame(t, plan=plan, subs=subs,
                                    width=job.get("width") or 1280,
                                    height=job.get("height") or 720)
        thumbs.append(image.resize((480, 270), Image.BILINEAR))
    if not thumbs:
        return
    sheet = Image.new("RGB", (480 * 2, 270 * 2), (243, 236, 222))
    for index, thumb in enumerate(thumbs[:4]):
        sheet.paste(thumb, ((index % 2) * 480, (index // 2) * 270))
    sheet.save(path, "PNG")


def _spread(items: list[dict], count: int) -> list[dict]:
    if not items:
        return []
    if len(items) <= count:
        return list(items)
    step = (len(items) - 1) / (count - 1)
    return [items[int(round(i * step))] for i in range(count)]


# ---------------------------------------------------------------------------
# 查进度
# ---------------------------------------------------------------------------

def job_status(job_id: str) -> Optional[dict]:
    with _LOCK:
        job = _JOBS.get(job_id)
        if job:
            return dict(job)
    path = jobs_dir() / str(job_id) / "status.json"
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return None
    return None


def list_jobs(limit: int = 20, conversation_id: str = "") -> list[dict]:
    rows = []
    for folder in jobs_dir().iterdir():
        if not folder.is_dir():
            continue
        status = folder / "status.json"
        if not status.is_file():
            continue
        try:
            job = json.loads(status.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if conversation_id and job.get("conversation_id") != conversation_id:
            continue
        rows.append(job)
    rows.sort(key=lambda item: item.get("created_at") or "", reverse=True)
    return rows[:limit]


# ---------------------------------------------------------------------------
# 工具实现
# ---------------------------------------------------------------------------

def _tool_capabilities(args: dict) -> dict:
    caps = capabilities()
    if caps["available"]:
        text = (f"能渲：ffmpeg={caps['ffmpeg']}，"
                f"{caps['workers']} 核，可用镜头 {len(caps['shots'])} 个")
    else:
        text = "还不能渲，缺：" + "、".join(caps["missing"])
    return {"ok": True, "text": text, **caps}


def _tool_start(args: dict) -> dict:
    result = create_job(
        prompt=str(args.get("prompt") or ""),
        lyrics=str(args.get("lyrics") or ""),
        lyrics_file=str(args.get("lyrics_file") or ""),
        audio=str(args.get("audio") or ""),
        duration=float(args.get("duration") or 0),
        section=str(args.get("section") or ""),
        quality=str(args.get("quality") or ""),
        conversation_id=str(args.get("conversation_id") or ""),
        title=str(args.get("title") or ""),
    )
    if not result.get("ok"):
        return {"ok": False, "text": result.get("error") or "起任务失败", **result}
    return {
        "ok": True,
        "job_id": result["job_id"],
        "text": (f"MV 已经起任务了（{result['shots']} 个镜头，"
                 f"{result['duration']:.0f} 秒），在后台渲，好了发你"),
        "materials": [f"歌词 MV 正在渲染：{result['shots']} 个镜头、"
                      f"{result['duration']:.0f} 秒"],
        **result,
    }


def _tool_status(args: dict) -> dict:
    job_id = str(args.get("job_id") or "").strip()
    if not job_id:
        jobs = list_jobs(limit=5)
        if not jobs:
            return {"ok": True, "text": "现在没有 MV 任务"}
        lines = [f"{item['id']}：{item.get('stage_label')} "
                 f"{item.get('percent') or 0}%" for item in jobs]
        return {"ok": True, "text": "最近的 MV 任务：" + "；".join(lines),
                "jobs": jobs}
    job = job_status(job_id)
    if not job:
        return {"ok": False, "text": f"没有这个任务：{job_id}"}
    percent = job.get("percent") or 0
    if job["stage"] == STAGE_DONE:
        text = f"MV 做好了：{job.get('out')}"
    elif job["stage"] == STAGE_FAILED:
        text = f"MV 渲染失败：{job.get('error')}"
    else:
        text = f"MV 还在{job.get('stage_label')}（{percent}%），稍等"
    return {"ok": True, "text": text, "job": job, "materials": [text]}


tool_protocol.register(
    tool_protocol.ToolSpec(
        name="lyric_mv_start",
        description="用户要一首歌的歌词 MV（画面跟着歌词走）时：起一个渲染任务（异步）",
        parameters={
            "prompt": {"type": "string", "description": "用户的原话：想拍成什么样"},
            "lyrics": {"type": "string", "description": "歌词全文（多行，带时间轴更好）"},
            "lyrics_file": {"type": "string", "description": "歌词文件路径（.lrc 优先）"},
            "audio": {"type": "string", "description": "配乐文件路径（mp3/wav/m4a）"},
            "duration": {"type": "number", "description": "时长秒（可选），不给按音频算"},
            "section": {"type": "string",
                        "description": "只做一段：full 整首（默认）/ chorus 副歌 / verse 主歌"},
            "quality": {"type": "string",
                        "description": "standard（默认 720p24fps）/ fast（12fps，快一倍）"},
            "title": {"type": "string", "description": "成片文件名（默认「歌词MV」）"},
            "conversation_id": {"type": "string", "description": "属于哪个对话"},
        },
        handler=_tool_start,
        required=("prompt",),
        domain="media",
    )
)

tool_protocol.register(
    tool_protocol.ToolSpec(
        name="lyric_mv_status",
        description="查歌词 MV 任务的进度和成片路径（不传 job_id 就列最近的）",
        parameters={"job_id": {"type": "string", "description": "任务 id"}},
        handler=_tool_status,
        domain="media",
    )
)

tool_protocol.register(
    tool_protocol.ToolSpec(
        name="lyric_mv_capabilities",
        description="这台机器能不能渲歌词 MV（ffmpeg / Pillow / numpy / 中文字体）",
        parameters={},
        handler=_tool_capabilities,
        domain="media",
    )
)


def describe() -> dict:
    caps = capabilities()
    return {
        "available": caps["available"],
        "missing": caps["missing"],
        "tools": ["lyric_mv_start", "lyric_mv_status", "lyric_mv_capabilities"],
        "shots": caps["shots"],
        "jobs": len(list_jobs(limit=200)),
    }
