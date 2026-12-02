"""动画技能（接入 painted-animation skill 包）。

## 为什么不能照搬

`painted-animation` 原本是给**有 bash 权限的 agent** 用的：
它要建项目、`npm install`、写场景代码、用无头 Chrome 逐帧渲、ffmpeg 编码，
中间还有人看图确认——**分钟级**流程。

而本项目第③层（``services/skills.py`` 的 ``Skill``）是**聊天回合内同步执行**的：
`when(打分) → steps(工具) → as_block()` 拼成【可用素材】，全程 200ms 量级。

硬塞进去 = 一次回复卡十几分钟。

## 怎么接

把技能拆成「**起任务**」和「**跑任务**」两半：

```
聊天回合内                     后台线程
animation_start  ──起任务──►   scaffold → storyboard → render → encode
  400ms 返回 job_id              每步写 status.json
        │                               │
        └── 素材: "正在做，好了发你" ─────┘
                                        │
animation_status / GET /api/animation/{id} ─┘  查进度
```

这样第③层拿到的仍然是一个**立刻返回的素材块**，符合原有契约。

## 依赖与降级

真渲染需要 node + ffmpeg + 无头 Chrome。缺任何一个：
- ``capabilities()`` 如实报告
- ``animation_start`` 返回 ``ok: False`` + 缺什么，聊天里说清而不是假装在做
- 设 ``ANIMATION_RENDERER=fake`` 可跑通全流程（测试用，不产真视频）

MIT 许可（John Heibel），模板拷自技能包的 ``template/``。
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Optional

from core.tools import protocol as tool_protocol
from core.config import get_settings
from core.paths import DATA_DIR, PROJECT_ROOT

try:  # 同包内的风格目录（单独跑 engine.py 时退回绝对导入）
    from . import styles as style_catalog
except ImportError:  # pragma: no cover
    from skills.work.animation import styles as style_catalog

logger = logging.getLogger(__name__)

#: 任务状态流转
STAGE_QUEUED = "queued"
STAGE_SCAFFOLD = "scaffold"
STAGE_STORYBOARD = "storyboard"
STAGE_AWAITING = "awaiting_confirmation"   # 歌词 MV：分镜要先给用户看
STAGE_RENDER = "render"
STAGE_ENCODE = "encode"
STAGE_DONE = "done"
STAGE_FAILED = "failed"

#: 触发词（用户明确要一段动的东西）
ANIMATION_HINTS = (
    "动画", "短片", "视频", "片头", "mv", "MV", "动图", "gif", "GIF",
    "做一段", "剪一段", "渲染", "水彩动画", "像素动画", "歌词",
)

#: 需要先确认分镜的类型（技能包里的硬门禁）
STORYBOARD_GATE_HINTS = ("歌词", "mv", "MV", "音乐", "歌曲", "配上歌")

#: 自动推算的片长上限（秒）：再长这台机器渲不完
MAX_AUTO_DURATION = 90.0

_LOCK = threading.Lock()
_JOBS: dict[str, dict] = {}
#: 同一时刻只允许一个渲染任务跑：Chrome / ffmpeg / npm 并发会互相打死
_RENDER_SLOT = threading.Semaphore(1)


# ---------------------------------------------------------------------------
# 能力探测
# ---------------------------------------------------------------------------

def _which(*names: str) -> Optional[str]:
    """先找包内 bin/，再找 PATH。"""
    for name in names:
        for candidate in (BIN_DIR / name, BIN_DIR / f"{name}.exe"):
            if candidate.is_file():
                return str(candidate)
    for name in names:
        found = shutil.which(name)
        if found:
            return found
    return None


def _find_npm() -> Optional[str]:
    """找 npm 可执行文件。

    Windows 上 ``shutil.which("npm")`` 可能返回 ``npm.ps1``——那是 PowerShell 脚本，
    subprocess 直接跑会失败（rc=4294963248）。所以优先找同目录的 ``npm.cmd``。
    """
    for candidate in (BIN_DIR / "npm.cmd", BIN_DIR / "npm"):
        if candidate.is_file():
            return str(candidate)

    node = _which("node")
    if node:
        folder = Path(node).parent
        for name in ("npm.cmd", "npm.bat", "npm"):
            candidate = folder / name
            if candidate.is_file():
                return str(candidate)

    for name in ("npm.cmd", "npm.bat", "npm"):
        found = shutil.which(name)
        if found:
            return found
    return None


def _find_chrome() -> Optional[str]:
    # 包内自带的 Chrome 优先（含 headless-shell：比全量 Chrome 小 80MB）
    for candidate in (
        BIN_DIR / "chrome" / "chrome.exe",
        BIN_DIR / "chrome" / "chrome",
        BIN_DIR / "chrome" / "chrome-headless-shell.exe",
        BIN_DIR / "chrome" / "chrome-headless-shell",
        BIN_DIR / "chrome-linux64" / "chrome",
        BIN_DIR / "chrome-headless-shell.exe",
        BIN_DIR / "chrome.exe",
    ):
        if candidate.is_file():
            return str(candidate)

    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        str(Path.home() / "AppData/Local/Google/Chrome/Application/chrome.exe"),
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ]
    for item in candidates:
        if item and Path(item).exists():
            return item
    return None


#: 本技能包目录（engine.py 所在位置）
PACKAGE_DIR = Path(__file__).resolve().parent
#: 包内自带的引擎素材
VENDOR_DIR = PACKAGE_DIR / "vendor"
#: 可选：把 ffmpeg / chrome 放进这里，包就完全自包含
BIN_DIR = PACKAGE_DIR / "bin"


def skill_dir() -> Path:
    """上游引擎目录（要有 template/）。

    优先级：配置 > 包内 vendor/ > 老位置 _external/ai--main。
    包内带了一份拷贝，所以整个技能包可以单独拷走。
    """
    configured = (get_settings().animation_skill_dir or "").strip()
    if configured:
        return Path(configured)
    if (VENDOR_DIR / "template").exists():
        return VENDOR_DIR
    return PROJECT_ROOT / "_external" / "ai--main"


def capabilities() -> dict:
    """这台机器能不能真渲染。"""
    renderer = (get_settings().animation_renderer or "auto").strip().lower()
    fake = renderer == "fake"
    node = _which("node")
    ffmpeg = _which("ffmpeg")
    chrome = _find_chrome()
    root = skill_dir()
    # 包内 vendor/ 没有自己的 SKILL.md（上游那份改名 UPSTREAM_SKILL.md），
    # 所以按"有没有 template/"判断素材齐不齐
    has_package = (root / "template").exists() or (root / "SKILL.md").exists()
    ok = fake or bool(node and ffmpeg and chrome and has_package)
    bundled = sorted(
        item.name for item in BIN_DIR.iterdir()
    ) if BIN_DIR.exists() else []
    return {
        "renderer": "fake" if fake else "real",
        "available": ok,
        "skill_dir": str(root),
        "skill_package": has_package,
        #: 包内 bin/ 里放了什么（ffmpeg.exe / chrome/ …）
        "bundled": bundled,
        "self_contained": bool(bundled) or has_package,
        "node": node or "",
        "ffmpeg": ffmpeg or "",
        "chrome": chrome or "",
        "missing": [
            name for name, value in (
                ("node", node), ("ffmpeg", ffmpeg), ("chrome", chrome),
            ) if not value and not fake
        ] + ([] if has_package or fake else ["skill 包"]),
    }


def available() -> bool:
    return bool(capabilities()["available"])


# ---------------------------------------------------------------------------
# 任务
# ---------------------------------------------------------------------------

def jobs_dir() -> Path:
    path = Path(DATA_DIR) / "animation"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _write_status(job: dict) -> None:
    try:
        target = Path(job["dir"]) / "status.json"
        target.write_text(
            json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except Exception:  # noqa: BLE001 - 状态写不进去不该影响渲染
        logger.exception("写任务状态失败")


def _touch(job_id: str, stage: str, **extra) -> None:
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is None:
            return
        job.update(extra)
        job["stage"] = stage
        job["updated_at"] = datetime.now().isoformat(timespec="seconds")
        _write_status(job)


def _resolve_cast_names(names: list, cast_list: list[dict]) -> list[str]:
    """把「男主/女主/她」这类描述映射到角色卡真名；找不到的（道具/群众）不进 cast。"""
    by_name = {str(item.get("name") or ""): str(item.get("name") or "") for item in cast_list}
    females = [str(item.get("name") or "") for item in cast_list if item.get("gender") == "f"]
    males = [str(item.get("name") or "") for item in cast_list if item.get("gender") == "m"]
    resolved: list[str] = []
    for raw in names or []:
        text = str(raw or "").strip()
        if not text:
            continue
        if text in by_name:
            resolved.append(text)
            continue
        if any(word in text for word in ("女主", "女一", "少女", "她")) and females:
            resolved.append(females[0])
        elif any(word in text for word in ("男主", "男一", "少年", "他")) and males:
            resolved.append(males[0])
        elif any(word in text for word in ("男主", "女主")) and cast_list:
            resolved.append(str(cast_list[0].get("name") or ""))
    return list(dict.fromkeys(item for item in resolved if item))


def _resolve_duration(
    duration: float, spec: Optional[dict], lyrics: str = "", lrc: str = ""
) -> float:
    """片长以「分镜/时间轴的实际结束时间」为准，显式给的值只在更大时才采信。

    为什么：工作流把 12 行分镜铺到 62s，但 create_job 只收到默认值（0 或 24s）。
    试片按 duration 均匀取样，片长写小了就只覆盖开头几个镜头，用户看到
    「4 帧几乎一样」——这正是「剧不对本」的直接原因。
    """
    explicit = float(duration or 0)
    end = 0.0
    if isinstance(spec, dict):
        sync = spec.get("sync") if isinstance(spec.get("sync"), dict) else {}
        for key in ("duration", "total_duration"):
            try:
                end = max(end, float(sync.get(key) or 0))
            except (TypeError, ValueError):
                pass
        for row in (spec.get("storyboard") or {}).get("rows") or []:
            if isinstance(row, dict):
                try:
                    end = max(end, float(row.get("t1") or 0))
                except (TypeError, ValueError):
                    pass
        for item in (sync.get("timeline") or []):
            if isinstance(item, dict):
                try:
                    end = max(end, float(item.get("t1") or 0))
                except (TypeError, ValueError):
                    pass
    if not end and (lyrics or lrc):
        # 没有分镜也没有时间轴：按歌词行数估（每行 3s，和默认分镜节奏一致）
        try:
            from skills.work.animation import engine as _self

            rows = _self.parse_lrc(lrc) if lrc else []
            count = len(rows) if rows else len([x for x in str(lyrics).splitlines() if x.strip()])
            end = max(0.0, count * 3.0)
        except Exception:  # noqa: BLE001 - 估算失败就沿用原值
            end = 0.0
    # 显式值更大时采信它（用户要求「做 90 秒」这类）
    return round(max(explicit, end), 2) if (explicit or end) else 0.0


def _board_from_spec(spec: dict, job: dict, cast_list: list[dict]) -> dict:
    """工作流 spec → storyboard dict（scene_author/story_gen 都吃这一套）。"""
    sync = spec.get("sync") or {}
    rows = []
    for index, row in enumerate((spec.get("storyboard") or {}).get("rows") or []):
        item = dict(row) if isinstance(row, dict) else {}
        item.setdefault("t0", 0.0)
        item.setdefault("t1", float(item.get("t0") or 0) + 3.0)
        item.setdefault("lyric", "")
        item.setdefault("set", (spec.get("background_lock") or {}).get("set") or "")
        item["cast"] = _resolve_cast_names(list(item.get("cast") or []), cast_list)
        item.setdefault("blocking", "")
        item.setdefault("event", "")
        item.setdefault("camera", "")
        item.setdefault("transition", "")
        item.setdefault("fx", "")
        item["_index"] = index
        rows.append(item)
    duration = float(sync.get("duration") or spec.get("duration") or 0)
    if not duration and rows:
        duration = float(rows[-1].get("t1") or 0)
    return {
        "logline": f"{str(job.get('prompt') or '')[:80]}",
        "style": str((spec.get("design") or {}).get("style") or job.get("style") or "watercolor"),
        "bpm": float(sync.get("bpm") or job.get("bpm") or 0),
        "duration": duration,
        "medium": "watercolor",
        "world": str(spec.get("world") or ""),
        "background_lock": spec.get("background_lock") or {},
        "motif": str(spec.get("motif") or ""),
        "cast": cast_list,
        "rows": rows,
        "limits": [],
        "prompt": str(job.get("prompt") or "")[:400],
        "spec": spec,
    }


def _needs_storyboard(prompt: str) -> bool:
    text = str(prompt or "")
    return any(hint in text for hint in STORYBOARD_GATE_HINTS)


#: 连续几次几乎相同的需求 = 卡住了（不问用户不换思路就会一直重复同样的画面）
STUCK_REPEAT_LIMIT = 3


def _prompt_fingerprint(prompt: str) -> str:
    """需求指纹：去空白后取 sha1 前 16 位（空白/标点差异不算新需求）。"""
    import hashlib

    text = re.sub(r"\s+", "", str(prompt or ""))[:400]
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _repeat_count(conversation_id: str, fingerprint: str) -> int:
    """同一个对话里、同一个需求指纹之前起过几次（用于“卡住”判定）。"""
    if not conversation_id:
        return 0
    try:
        recent = list_jobs(limit=10, conversation_id=conversation_id, prune=False)
    except Exception:  # noqa: BLE001 - 列表失败不能阻止起任务
        return 0
    return sum(1 for job in recent if job.get("fingerprint") == fingerprint)


def _fake_render(job_id: str, project: Path, seconds: float = 0.6) -> str:
    """测试用渲染器：不碰 node/ffmpeg，产出占位文件。"""
    out = project / "out"
    out.mkdir(parents=True, exist_ok=True)
    time.sleep(seconds)
    target = out / "video.mp4"
    target.write_bytes(b"\x00\x00\x00\x18ftypmp42fake-render")
    return str(target)


def _job_env(project: Path) -> dict:
    """给子进程一份干净环境：缓存和临时目录都落在项目内。

    默认的 TEMP 在用户目录，沙箱（以及某些 Docker 配置）写不进去——
    Puppeteer 建临时 profile 时会直接 EPERM。
    """
    cache = project / ".npm-cache"
    temp = project / ".tmp"
    cache.mkdir(parents=True, exist_ok=True)
    temp.mkdir(parents=True, exist_ok=True)

    env = dict(os.environ)
    # 渲染脚本会直接 spawn("ffmpeg")，所以把技能包的 bin/ 塞进 PATH。
    # 这样即使 ffmpeg 没装到系统里，包内那份也能被找到。
    if BIN_DIR.exists():
        env["PATH"] = str(BIN_DIR) + os.pathsep + env.get("PATH", "")
    env["npm_config_cache"] = str(cache)
    env["npm_config_logs_dir"] = str(cache / "_logs")
    env["npm_config_update_notifier"] = "false"
    env["TMPDIR"] = str(temp)
    env["TEMP"] = str(temp)
    env["TMP"] = str(temp)
    return env


#: 共用依赖目录缓存（stats() 会被任务栏高频调用，别每次都去 import + 探测）
_SHARED_CACHE: dict[str, object] = {}


def _shared_node_modules() -> Optional[Path]:
    """全项目共用的一份渲染依赖（p5 / p5.brush / puppeteer-core）。

    为什么要共用：每个任务都跑一遍 npm install 会拷 63MB / 4087 个文件，
    10 个任务就是 630MB，而内容**完全一样**。用户看到的就是「删了任务，
    全局占用一点不减，下一个任务又涨回来」。
    """
    cached = _SHARED_CACHE.get("path")
    if cached is not None:
        path = Path(str(cached))
        return path if path.is_dir() else None
    from services.workflow.preview_render import _workspace

    try:
        shared = _workspace() / "node_modules"
        if (shared / "p5").is_dir():
            _SHARED_CACHE["path"] = str(shared)
            return shared
    except Exception:  # noqa: BLE001 - 取不到就退回逐任务安装
        logger.exception("共用依赖目录不可用")
    return None


def _link_node_modules(job_id: str, project: Path, shared: Path) -> bool:
    """把共用的 node_modules 链到任务目录（Windows junction / 其它 symlink）。

    失败返回 False，调用方退回 npm install。
    """
    target = project / "node_modules"
    if target.exists() or target.is_symlink():
        return True
    try:
        if os.name == "nt":
            import subprocess as _sp

            completed = _sp.run(
                ["cmd", "/c", "mklink", "/J", str(target.resolve()), str(shared.resolve())],
                capture_output=True, text=True, timeout=60,
            )
            if completed.returncode != 0:
                return False
        else:
            os.symlink(shared.resolve(), target, target_is_directory=True)
        return target.exists()
    except Exception:  # noqa: BLE001 - 链接失败就走安装
        logger.exception("共用依赖链接失败：%s", target)
        return False


def _ensure_node_modules(job_id: str, project: Path) -> None:
    """第一次渲染前准备依赖（p5 / p5.brush / puppeteer-core）。

    优先**链到全项目共用的那一份**（63MB 只存一份）；链不上才自己 npm install。
    装过就跳过（判断 node_modules 是否存在）。
    """
    node_modules = project / "node_modules"
    if node_modules.exists() and any(node_modules.iterdir()):
        return

    shared = _shared_node_modules()
    if shared is not None and _link_node_modules(job_id, project, shared):
        logger.info("复用共用渲染依赖：%s", shared)
        return

    npm = _find_npm()
    if not npm:
        raise RuntimeError("没有 npm，无法安装渲染依赖")

    _touch(job_id, STAGE_SCAFFOLD, note="安装渲染依赖（首次较慢）")
    logger.info("安装渲染依赖：%s", project)
    env = _job_env(project)

    completed = subprocess.run(
        [npm, "install", "--no-audit", "--no-fund"],
        cwd=str(project),
        capture_output=True,
        text=True,
        timeout=int(get_settings().animation_render_timeout or 900),
        env=env,
    )
    if completed.returncode != 0:
        tail = (completed.stderr or completed.stdout or "")[-300:]
        raise RuntimeError(f"npm install 失败（{completed.returncode}）：{tail}")


def _kill_tree(pid: int) -> None:
    """杀掉整棵进程树（Windows 上 Chrome 会留一堆子进程，不杀干净下次更慢）。"""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                           capture_output=True, timeout=60)
        else:
            import signal
            os.killpg(os.getpgid(pid), signal.SIGKILL)
    except Exception:  # noqa: BLE001
        logger.warning("清理渲染进程失败（pid=%s）", pid)


def _pick_fps(duration: float, fast: bool) -> int:
    """按片长挑帧率。

    实测（12 核机器，水彩场景，1280×720）：
      单帧约 0.80 秒，**和分辨率无关**（480 宽和 1280 宽都是 0.8s/帧）——
      瓶颈是 p5.brush 的笔刷计算，不是像素填充。
      加 worker 进程也没用：1/4/8 workers 都是 0.78~0.80s/帧，
      因为多个 worker 共享同一个浏览器进程，JS 是单线程的。

    所以唯一的有效杠杆是**帧数**：
      30 秒 @12fps = 360 帧 ≈ 4.8 分钟
      30 秒 @8fps  = 240 帧 ≈ 3.2 分钟（省 33%）
      69 秒 @12fps = 834 帧 ≈ 11 分钟
      69 秒 @8fps  = 552 帧 ≈ 7.4 分钟

    水彩是「笔触每两帧抖一次」的手绘观感（见 core.js 的 BOIL / onTwos），
    8fps 对这类片子完全够看，不会像 3D 那样卡顿；24fps 只给短氛围片用。
    """
    if fast:
        return 8 if duration > 20 else 12
    if duration > 60:
        return 8
    if duration > 30:
        return 10
    return 12 if duration > 10 else 24


def _render_timeout(duration: float, fps: int) -> int:
    """按帧数估算超时：这台机器实测约 1.1s/帧，留 1.2 倍余量。"""
    frames = max(1, int(float(duration or 10) * fps))
    estimated = frames * 1.2 + 120
    return int(min(7200, max(600, estimated)))


def _kill_leftover_chrome() -> None:
    """清掉上次残留的 headless chrome（占内存，还会拖慢下一次）。"""
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/IM", "chrome-headless-shell.exe", "/F", "/T"],
                capture_output=True, timeout=60,
            )
        else:
            subprocess.run(["pkill", "-f", "chrome-headless-shell"],
                           capture_output=True, timeout=60)
    except Exception:  # noqa: BLE001
        pass


def _render_once(job_id: str, project: Path, cmd: list[str], timeout: int) -> tuple[int, str]:
    """跑一次渲染，边跑边把"第几帧"写回任务状态（用户能看见进度）。"""
    import re as _re

    process = subprocess.Popen(
        cmd,
        cwd=str(project),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=_job_env(project),
    )

    expired = threading.Event()

    def watchdog() -> None:
        if process.poll() is None:
            expired.set()
            _kill_tree(process.pid)

    guard = threading.Timer(timeout, watchdog)
    guard.daemon = True
    guard.start()

    lines: list[str] = []
    truncated = False
    try:
        for line in process.stdout:  # type: ignore[union-attr]
            lines.append(line.rstrip("\n"))
            if len(lines) > 400:
                del lines[:200]
            match = _re.search(r"frame\s+(\d+)\s*/\s*(\d+)", line)
            if match:
                done, total = int(match.group(1)), int(match.group(2))
                # 注意用 STAGE_RENDER：写成 SCAFFOLD 会让界面从"逐帧渲染"退回去
                _touch(job_id, STAGE_RENDER, progress=round(done / max(1, total), 3),
                       note=f"渲染 {done}/{total} 帧")
        process.wait(timeout=60)
    except Exception:  # noqa: BLE001
        truncated = True
    finally:
        guard.cancel()

    if expired.is_set():
        raise RuntimeError(
            f"渲染超时（{timeout}s）：这台机器一帧约 1.1 秒，"
            f"按当前片长算渲不完。把时长改短，或减少歌词行数。"
        )
    return process.returncode or 0, "\n".join(lines)


def _sheet_times(job: dict, duration: float, count: int = 4) -> list[float]:
    """试片取样时间：按分镜逐镜取，保证 4 张覆盖不同的镜头。

    以前是 duration×0.12/0.37/0.62/0.87 均匀取——分镜有 12 个镜头时，
    4 个取样点可能全落在同一个长镜头里，用户看到「4 帧一模一样」。
    现在优先按分镜行的中点取（每个镜头一张），分镜不够时才均匀补。
    """
    span = max(1.0, float(duration or 10))
    rows = []
    spec = job.get("spec") if isinstance(job.get("spec"), dict) else {}
    for row in (spec.get("storyboard") or {}).get("rows") or []:
        if isinstance(row, dict):
            try:
                rows.append((float(row.get("t0") or 0), float(row.get("t1") or 0)))
            except (TypeError, ValueError):
                continue
    rows = [(a, b) for a, b in rows if b > a]
    if not rows:
        return [round(span * k, 2) for k in (0.12, 0.37, 0.62, 0.87)]

    # 从分镜里均匀挑 count 个镜头，各取中点（避开切点附近的转场）
    picks: list[float] = []
    total = len(rows)
    for index in range(count):
        slot = int(index * total / count)
        start, end = rows[min(slot, total - 1)]
        picks.append(round(start + (end - start) * 0.55, 2))
    return picks


def _render_sheet(job_id: str, project: Path, duration: float) -> Path:
    """渲 4 张接触片当「试片」：用户在任务栏确认后才渲全片。"""
    node = _which("node")
    if not node:
        raise RuntimeError("没有 node，无法生成试片")
    chrome = _find_chrome()
    job = job_status(job_id) or {}
    times = _sheet_times(job, duration)
    out = project / "out" / "check" / "sheet.jpg"
    out.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        node, "render.mjs",
        "--sheet=" + ",".join(f"{value:.2f}" for value in times),
        "--cols=4", "--w=560",
        "--out=" + out.relative_to(project).as_posix(),
    ]
    if chrome:
        cmd.append(f"--chrome={chrome}")
    _touch(job_id, STAGE_STORYBOARD, note="渲染试片（4 张接触片）")
    code, output = _render_once(job_id, project, cmd, 900)
    if code != 0 or not out.is_file():
        raise RuntimeError(f"试片渲染失败：{(output or '')[-300:]}")
    folder = Path(str((job_status(job_id) or {}).get("dir") or project.parent))
    target = folder / "preview.jpg"
    shutil.copyfile(out, target)
    return target


def _real_render(job_id: str, project: Path) -> str:
    """真渲染：调技能包里的 render.mjs。失败重试一次（headless 偶尔会崩）。"""
    node = _which("node")
    if not node:
        raise RuntimeError("没有 node，无法渲染")
    chrome = _find_chrome()

    job = job_status(job_id) or {}
    duration = float(job.get("duration") or 10)
    fast = _normalize_quality(job.get("quality")) == FAST_QUALITY
    fps = _pick_fps(duration, fast)
    timeout = _render_timeout(duration, fps)

    size = ["--w=1280", "--h=720"] if fast else []
    cmd = [node, "render.mjs", "--clip", "--out=out/video.mp4", f"--fps={fps}", *size]
    song = str(job.get("audio") or "")
    if song and Path(song).is_file():
        # 短片走 --clip（不经过 _encode_frames），配乐得直接交给 render.mjs 混
        cmd.append(f"--audio={song}")
    if chrome:
        cmd.append(f"--chrome={chrome}")

    # 长片：分段渲染再拼接。
    # 之前的多进程并行帧渲染在 Windows 上会卡死（多个 headless Chrome 抢 GPU，
    # 20 分钟一帧不出），改成"每段一个 clip 进程、顺序渲染、最后 concat"，
    # 每段都在单进程里完成，失败只影响这一段，重试也便宜。
    frames = int(duration * fps)
    if frames > 240:
        return _render_segmented(job_id, project, duration, fps, fast=fast)

    target = project / "out" / "video.mp4"
    attempts = 2
    last_error = ""
    for attempt in range(1, attempts + 1):
        logger.info("开始渲染（第 %d/%d 次）：时长 %.1fs，%dfps，超时 %ds",
                    attempt, attempts, duration, fps, timeout)
        try:
            code, output = _render_once(job_id, project, cmd, timeout)
        except RuntimeError as exc:
            last_error = str(exc)
            if attempt < attempts:
                _kill_leftover_chrome()
                _touch(job_id, STAGE_SCAFFOLD, note="重试渲染（上次中断）")
                time.sleep(3)
                continue
            raise
        if code == 0 and target.exists():
            return str(target)

        last_error = f"render.mjs 退出码 {code}：{(output or '')[-500:]}"
        try:
            (project / "out" / "render.log").write_text(output or "", encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
        if attempt < attempts:
            logger.warning("渲染失败，重试一次：%s", last_error[:200])
            _kill_leftover_chrome()
            _touch(job_id, STAGE_SCAFFOLD, note="重试渲染（上次失败）")
            time.sleep(3)

    raise RuntimeError(last_error or "渲染失败")


def _run_job(job_id: str) -> None:
    """后台线程：脚手架 → 分镜 → 渲染 → 编码。"""
    with _LOCK:
        job = dict(_JOBS.get(job_id) or {})

    if not job:
        # 进程重启后内存里没有：从 status.json 捞回来，否则 confirm 续跑会直接崩
        job = job_status(job_id) or {}
        if not job:
            logger.warning("动画任务不存在，无法续跑：%s", job_id)
            return
        with _LOCK:
            _JOBS[job_id] = dict(job)

    project = Path(job.get("dir") or "") / "project"

    lyric_info: dict = {}
    slot_held = False
    try:
        caps = capabilities()

        # 排队：真渲染才需要（Chrome/ffmpeg 并发会互相打死）；
        # 假渲染器是毫秒级的，排队只会拖慢测试
        if caps["renderer"] != "fake":
            if not _RENDER_SLOT.acquire(blocking=False):
                _touch(job_id, STAGE_QUEUED, note="排队中（前面还有任务在渲染）")
                _RENDER_SLOT.acquire()
                slot_held = True
                _touch(job_id, STAGE_SCAFFOLD, note="排到了，开始渲染")
            else:
                slot_held = True
                _touch(job_id, STAGE_SCAFFOLD)
        else:
            _touch(job_id, STAGE_SCAFFOLD)
        if caps["renderer"] == "fake":
            project.mkdir(parents=True, exist_ok=True)
        else:
            template = skill_dir() / "template"
            if not template.exists():
                raise RuntimeError(f"技能包模板不存在：{template}")
            reuse = (project.exists() and (project / "studio.html").is_file()
                     and bool(job.get("reuse_project")))
            if reuse:
                # 用户确认分镜后续跑：项目、node_modules、场景代码都还在，别重搭
                logger.info("续跑：复用已搭好的项目 %s", project)
            else:
                if project.exists():
                    shutil.rmtree(project, ignore_errors=True)
                shutil.copytree(template, project)

        # 改一版时先留底上一版画面：新一版烂到全是保底就回滚
        previous_generated = ""
        generated_path = project / "src" / "scenes" / "generated.js"
        if generated_path.is_file():
            try:
                previous_generated = generated_path.read_text(
                    encoding="utf-8", errors="replace")[:200000]
            except Exception:  # noqa: BLE001
                previous_generated = ""

        # 分镜：剧情 MV 走 storyboard_gen（逐句表 + 角色卡），其它任务写一份简表
        try:
            from . import cast as cast_module
            from . import storyboard_gen as board_gen
        except ImportError:  # pragma: no cover - 单独跑脚本
            import skills.work.animation.cast as cast_module
            import skills.work.animation.storyboard_gen as board_gen

        _touch(job_id, STAGE_STORYBOARD)
        storyboard_dir = Path(job["dir"])
        storyboard_md = storyboard_dir / "STORYBOARD.md"
        cast_list: list[dict] = []
        shelf_id = str(job.get("shelf_id") or "") or cast_module.resolve_shelf(
            str(job.get("conversation_id") or ""))
        is_story = str(job.get("renderer") or "") == "story"
        board = None
        if is_story:
            # 角色卡：书架里的主角，整片复用同一套 Clawd 配色/道具
            cast_list = cast_module.build_cast(shelf_id, str(job.get("prompt") or ""))
            (storyboard_dir / "cast.json").write_text(
                json.dumps(cast_list, ensure_ascii=False, indent=2), encoding="utf-8")
            spec = job.get("spec") if isinstance(job.get("spec"), dict) else None
            board = None
            if spec and (spec.get("storyboard") or {}).get("rows"):
                # 工作流已经把分镜/角色/背景锁定/逐句特效审过了：直接采用
                board = _board_from_spec(spec, job, cast_list)
                logger.info("采用工作流 spec：%d 行分镜，背景锁=%s",
                            len(board.get("rows") or []),
                            (spec.get("background_lock") or {}).get("set") or "")
            if board is None:
                board = board_gen.load(storyboard_dir)
            if not board or not board.get("rows"):
                board = board_gen.build(
                    _lyric_timeline(job)[0],
                    prompt=str(job.get("prompt") or ""),
                    style=str(job.get("style") or "watercolor"),
                    cast=cast_list,
                    images=list(job.get("images") or []),
                    bpm=float(job.get("bpm") or 0),
                    duration=float(job.get("duration") or 0),
                    use_llm=(caps["renderer"] != "fake"),
                )
            board_gen.save(storyboard_dir, board)
            logger.info(
                "分镜：%d 句，角色 %s", len(board.get("rows") or []),
                "、".join(item.get("name") or "" for item in cast_list) or "无",
            )
            _touch(job_id, STAGE_STORYBOARD,
                   storyboard=str(storyboard_md), cast=len(cast_list))
        else:
            lyric_lines = [text for _s, _e, text in _lyric_timeline(job)[0]]
            if not lyric_lines:
                lyric_lines = _lyric_lines(job)
            storyboard_md.write_text(
                "# 分镜（记录）\n\n"
                f"- 需求：{job.get('prompt') or ''}\n"
                f"- 风格：{style_catalog.style_label(str(job.get('style') or ''))}"
                f"（{job.get('style') or 'watercolor'}）\n"
                f"- 歌词：{len(lyric_lines)} 行\n\n"
                "由 animation 技能按关键词/段落自动生成；需要逐句剧情请走 story 路线。\n",
                encoding="utf-8",
            )
        # 非剧情任务自动开渲；剧情任务的试片门禁在场景装好之后（见下面 gate 段）。

        # 歌词 MV：把歌词真正填进模板（不然渲染出来只是模板默认画面）
        lyric_info = _prepare_lyric_project(project, job)

        # 非歌词任务也认时长和风格：模板默认 11s，不写回去「前30s / 3秒」就永远被忽略
        style = str(job.get("style") or "watercolor")
        if not lyric_info.get("lines"):
            wanted = float(job.get("duration") or 0)
            if wanted > 0:
                _write_project_duration(project, wanted)
            # 像素风以前只有歌词 MV 会套配置，非歌词任务不写等于没设
            _apply_style_config(project, style)

        # 剧情分镜：人物剪影 / 火车进站离站 / 电视里的鱼 / 字幕划改
        # 确认出片时复用试片那一版场景代码，保证「审过的画面 == 成片」
        already_built = bool(
            job.get("gate_passed") and job.get("reuse_project")
            and (project / "src" / "scenes" / "generated.js").is_file()
        )
        story_done = False
        if str(job.get("renderer") or "") == "story" and already_built:
            story_done = True
            karaoke = project / "src" / "karaoke.js"
            if karaoke.exists():
                karaoke.write_text(
                    "// story mode: 字幕由 generated.js 绘制\nconst LY = [];\n"
                    "window.overlayHook = null;\n", encoding="utf-8")
            _touch(job_id, STAGE_RENDER, note="复用已确认的画面")
            logger.info("续跑：复用试片已确认的场景代码")
        elif str(job.get("renderer") or "") == "story":
            try:
                from skills.work.animation import story_gen

                timeline = _lyric_timeline(job)[0]
                story = story_gen.build_storyboard(
                    timeline, str(job.get("prompt") or ""),
                    float(job.get("duration") or 0),
                    images=list(job.get("images") or []),
                )
                info = story_gen.install(
                    project, story, style=style,
                    images=list(job.get("images") or []),
                    bpm=float(job.get("bpm") or 0),
                    cast=cast_list,
                )
                story_done = True
                logger.info("剧情分镜：%d 个（%s），图片分镜 %d 张",
                            info.get("scenes", 0),
                            "、".join(info.get("kinds") or []),
                            info.get("images", 0))
                _touch(job_id, STAGE_RENDER, scenes=info.get("scenes", 0),
                       note=f"剧情分镜 {info.get('scenes', 0)} 个")
            except Exception:  # noqa: BLE001 - 剧情层失败就退回普通场景
                logger.exception("剧情分镜生成失败（退回普通场景）")

        # 场景作者（Phase 2）：按 STORYBOARD.md 让 LLM 写每个镜头的水彩场景代码；
        # 失败/用户给了分镜图时保留 story_gen 的固定分镜（不阻塞出片）
        if (str(job.get("renderer") or "") == "story" and not already_built
                and caps["renderer"] != "fake"
                and not list(job.get("images") or [])):
            try:
                from skills.work.animation import scene_author

                # 场景作者要先装依赖：试渲一帧才能发现运行时错误
                if caps["renderer"] != "fake":
                    try:
                        _ensure_node_modules(job_id, project)
                    except Exception:  # noqa: BLE001 - 装不上就跳过试渲
                        logger.warning("场景作者：渲染依赖没装好，跳过试渲检查")

                authored = scene_author.author(
                    project, board or {}, cast_list,
                    note=str(job.get("author_note") or ""),
                    spec=job.get("spec") if isinstance(job.get("spec"), dict) else None,
                )
                generated = generated_path
                fallback = int(authored.get("used_fallback") or 0)
                total_shots = int(authored.get("shots") or 0)
                too_bland = bool(authored.get("ok")) and fallback > max(1, total_shots // 3)
                if too_bland and previous_generated:
                    generated.write_text(previous_generated, encoding="utf-8")
                    authored["ok"] = False
                    authored["error"] = (f"这一版有 {fallback}/{total_shots} 个镜头退回保底，"
                                         "画面反而更差，已保留上一版")
                    logger.warning("改版退回上一版：%s", authored["error"])

                if authored.get("ok"):
                    story_done = True
                    _touch(job_id, STAGE_RENDER, author={
                        "mode": "llm",
                        "attempts": authored.get("attempts", 1),
                        "bytes": authored.get("bytes", 0),
                        "used_fallback": fallback,
                        "errors": list(authored.get("errors") or [])[:3],
                        "note": str(job.get("author_note") or "")[:160],
                    }, note="水彩场景代码已生成（LLM 按分镜）")
                    logger.info("场景作者：%s 字节，%s 次尝试，保底 %s 个",
                                authored.get("bytes"), authored.get("attempts"), fallback)
                else:
                    _touch(job_id, STAGE_RENDER, author={
                        "mode": "kept" if previous_generated else "fixed",
                        "attempts": authored.get("attempts", 0),
                        "used_fallback": fallback,
                        "error": str(authored.get("error") or "")[:300],
                    }, note="场景作者没通过，保留上一版画面")
                    logger.warning("场景作者失败（保留上一版）：%s", authored.get("error"))
            except Exception:  # noqa: BLE001 - 场景作者挂了不能拖垮出片
                logger.exception("场景作者异常（保留上一版）")

        # 逐句场景：不再永远用 demo 的"小人+月亮"
        try:
            from skills.work.animation import scene_gen

            timeline = _lyric_timeline(job)[0]
            if timeline and not story_done:
                info = scene_gen.install(project, timeline,
                                         style=style,
                                         prompt=str(job.get("prompt") or ""))
                logger.info("逐句场景：%d 个（替换 demo=%s）",
                            info.get("scenes", 0), info.get("replaced_demo"))
                _touch(job_id, STAGE_RENDER, scenes=info.get("scenes", 0),
                       note=f"{info.get('scenes', 0)} 个镜头")
        except Exception:  # noqa: BLE001 - 场景生成失败就退回 demo 画面
            logger.exception("逐句场景生成失败（用 demo 兜底）")

        # 非歌词任务：以前模板 demo 是水彩「小人+月亮」，用户给的约束完全没用上。
        # 现在有画面关键词时按 prompt 拆镜头（最多 4 段），水彩/像素/其他风格都生成 generated.js；
        # 纯水彩且一个关键词都没有时保留模板 demo（demo 的笔刷质量比程序化构图好）。
        if not lyric_info.get("lines"):
            try:
                from skills.work.animation import scene_gen

                prompt_text = str(job.get("prompt") or "")
                theme = scene_gen.scene_keywords(prompt_text)
                if not theme and style_catalog.resolve_style(style) == "watercolor":
                    logger.info("非歌词水彩且无关键词：保留模板 demo")
                    _touch(job_id, STAGE_RENDER, note="无关键词，用模板画面")
                else:
                    span = float(job.get("duration") or 0) or _project_duration(project)
                    shots = _prompt_shots(prompt_text, span)
                    info = scene_gen.install(
                        project, shots, style=style, prompt=prompt_text,
                    )
                    logger.info("非歌词镜头：%d 个（%ss，替换 demo=%s）",
                                info.get("scenes", 0), span, info.get("replaced_demo"))
                    _touch(job_id, STAGE_RENDER, scenes=info.get("scenes", 0),
                           note=f"{info.get('scenes', 0)} 个镜头")
            except Exception:  # noqa: BLE001 - 生成失败就退回 demo 画面
                logger.exception("非歌词镜头生成失败（用 demo 兜底）")
        if lyric_info["lines"]:
            # 时长要写回任务：渲染阶段靠它算超时和帧率
            _touch(job_id, STAGE_RENDER, duration=lyric_info["duration"],
                   note=f"填入 {lyric_info['lines']} 行歌词（{lyric_info['duration']}s）")
            job["duration"] = lyric_info["duration"]
            job["clip_start"] = float(lyric_info.get("offset") or 0.0)

        # 分镜门禁：剧情 MV 先渲 4 张接触片，用户确认后才渲全片
        if (caps["renderer"] != "fake" and bool(job.get("gate"))
                and not bool(job.get("gate_passed"))):
            _ensure_node_modules(job_id, project)
            preview = _render_sheet(
                job_id, project,
                float(job.get("duration") or lyric_info.get("duration") or 10),
            )
            _touch(job_id, STAGE_AWAITING,
                   storyboard=str(storyboard_md), preview=str(preview),
                   note="分镜和试片已出，确认后渲全片")
            logger.info("任务 %s 停在等确认：%s", job_id, preview)
            return

        _touch(job_id, STAGE_RENDER)
        if caps["renderer"] == "fake":
            video = _fake_render(job_id, project)
        else:
            _ensure_node_modules(job_id, project)
            _touch(job_id, STAGE_RENDER, note="逐帧渲染")
            video = _real_render(job_id, project)
            # 配乐统一在渲染之后混一次：短片 --clip 自带音轨，_mux_audio 会覆盖成单条
            song = str(job.get("audio") or "")
            if song and Path(song).is_file() and Path(video).exists():
                video = _mux_audio(
                    video, song,
                    start=float(job.get("clip_start") or 0.0),
                    duration=float(job.get("duration") or 0.0),
                )

        _touch(job_id, STAGE_ENCODE)
        size = Path(video).stat().st_size if Path(video).exists() else 0
        _touch(
            job_id, STAGE_DONE,
            video=video, size=size,
            note="渲染完成" if size else "渲染完成（产物为空）",
        )
        logger.info("动画任务完成：%s -> %s", job_id, video)

    except Exception as exc:  # noqa: BLE001 - 任务失败要让用户能查到原因
        logger.exception("动画任务失败：%s", job_id)
        _touch(job_id, STAGE_FAILED, error=str(exc)[:1800])
    finally:
        if slot_held:
            try:
                _RENDER_SLOT.release()
            except Exception:  # noqa: BLE001
                pass



#: 画质档位：standard = 1080p；fast = 720p + 12fps
STANDARD_QUALITY = "standard"
FAST_QUALITY = "fast"


def _normalize_quality(value) -> str:
    """把用户/模型给的各种写法归一到两档；认不出就当 standard。"""
    raw = str(value or "").strip().lower()
    if raw in ("fast", "720p", "720", "quick", "快速"):
        return FAST_QUALITY
    return STANDARD_QUALITY


def _story_gate(renderer: str, prompt: str, *,
                has_lyrics: bool = False, duration: float = 0.0) -> bool:
    """要不要「先出分镜+试片，等用户确认再渲全片」。

    只有**真正的歌词 MV** 才需要这道门：它有逐句歌词要跟画面卡点，渲错了
    重来成本高，所以先给人看试片。

    一段没有配乐、没有歌词的简单动画（「帮我做个 clawd 拿着小白花的动画」）
    不需要确认——用户要的就是一段画面，直接渲完给他看更省事。以前不分情况
    一律拦，用户得在任务栏再点一次「确认出片」，白白多一步。

    用户明说「直接出片 / 不用确认」时也不拦。
    """
    if str(renderer or "") != "story":
        return False
    try:
        from . import cast as cast_module
    except ImportError:  # pragma: no cover - 单独跑脚本
        return True
    if cast_module.skip_gate(str(prompt or "")):
        return False
    # 没有歌词 = 不是歌词 MV = 不需要确认分镜
    if not has_lyrics:
        return False
    return True


def create_job(
    prompt: str,
    *,
    style: str = "watercolor",
    user_id: str = "",
    background: bool = True,
    lyrics: str = "",
    audio: str = "",
    duration: float = 0.0,
    lrc: str = "",
    lyrics_file: str = "",
    quality: str = "standard",
    section: str = "",
    conversation_id: str = "",
    #: 任务属于哪个书架：角色卡（Clawd 造型）从这里取
    shelf_id: str = "",
    renderer: str = "",
    images: Optional[list[str]] = None,
    bpm: float = 0.0,
    #: 工作流产出的渲染 spec：{background_lock, cast_names, design_cast, storyboard{rows}, sync, ...}
    spec: Optional[dict] = None,
) -> dict:
    """起一个渲染任务，立刻返回（渲染在后台线程）。"""
    job_id = f"anim_{uuid.uuid4().hex[:12]}"
    folder = jobs_dir() / job_id
    folder.mkdir(parents=True, exist_ok=True)
    fingerprint = _prompt_fingerprint(prompt)
    previous = _repeat_count(conversation_id, fingerprint)
    stuck = previous >= STUCK_REPEAT_LIMIT - 1
    # 片长必须和分镜/时间轴对得上：工作流给了 12 行分镜铺到 62s，而这里只拿到
    # 默认 24s 时，试片按 24s 取样只会覆盖前 4 个镜头——用户看到的就是
    # 「4 帧长得一样、剧不对本」。所以以分镜/时间轴的实际结束时间为准。
    duration = _resolve_duration(duration, spec, lyrics, lrc)
    job = {
        "id": job_id,
        "prompt": str(prompt or "")[:2000],
        "style": style_catalog.resolve_style(str(style or "")),
        #: standard = 1920×1080；fast = 1280×720 + 12fps（渲染约 3 倍快，画面略软）
        "quality": _normalize_quality(quality),
        "user_id": str(user_id or ""),
        #: 属于哪个对话：任务栏按对话隔离，不再全局混在一起
        "conversation_id": str(conversation_id or ""),
        "shelf_id": str(shelf_id or ""),
        "stage": STAGE_QUEUED,
        #: 剧情 MV 先出分镜 + 试片，用户确认后才渲全片；其它任务直渲
        "requires_confirmation": False,
        "gate": _story_gate(renderer, prompt,
                            has_lyrics=bool(lyrics or lrc or lyrics_file),
                            duration=duration),
        "gate_passed": False,
        "storyboard": "",
        "preview": "",
        "dir": str(folder),
        "video": "",
        "error": "",
        "lyrics": str(lyrics or "")[:8000],
        "lrc": str(lrc or "")[:20000],
        "lyrics_file": str(lyrics_file or ""),
        "audio": str(audio or ""),
        "section": str(section or ""),
        #: 渲染路线："" = 氛围镜头（scene_gen）；"story" = 剧情分镜（story_gen）
        "renderer": str(renderer or ""),
        #: 用户自己的分镜图（按顺序对应歌词句；不给就按事件画剪影）
        "images": [str(path) for path in (images or []) if str(path or "").strip()],
        #: 节拍（154 = 每拍 0.3896s）：剧情镜头按这个做呼吸/切点脉冲
        "bpm": float(bpm or 0),
        #: 工作流给的结构化 spec（分镜/角色/背景锁/逐句特效）；没有就按需求现生成
        "spec": spec if isinstance(spec, dict) else None,
        #: 需求指纹 + 这是第几次：连续相似时提示 agent 换思路，而不是重做一遍
        "fingerprint": fingerprint,
        "repeat_count": previous + 1,
        "stuck": stuck,
        "duration": float(duration or 0),
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "updated_at": datetime.now().isoformat(timespec="seconds"),
    }
    with _LOCK:
        _JOBS[job_id] = job
    if isinstance(job.get("spec"), dict):
        try:
            (folder / "spec.json").write_text(
                json.dumps(job["spec"], ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:  # noqa: BLE001 - spec 写不进去不影响渲染
            logger.exception("写 spec.json 失败")
    _write_status(job)

    if background:
        thread = threading.Thread(target=_run_job, args=(job_id,), daemon=True)
        thread.start()
    else:
        _run_job(job_id)
    return job_status(job_id) or job


#: 这些状态说明还有后台线程在干活
RUNNING_STAGES = (STAGE_QUEUED, STAGE_SCAFFOLD, STAGE_STORYBOARD,
                  STAGE_RENDER, STAGE_ENCODE)


def _annotate(job: dict, *, live: bool) -> dict:
    """补两个现场字段：live（本进程真有线程吗）/ stale（是不是重启留下的）。

    注意：live 必须由调用方在**持锁时**取好再传进来。
    这里不能再抢 _LOCK——threading.Lock 不可重入，会直接把整个进程卡死。
    """
    stage = str(job.get("stage") or "")
    running = stage in RUNNING_STAGES
    job["live"] = live
    job["stale"] = running and not live
    folder = Path(str(job.get("dir") or ""))
    job["has_storyboard"] = bool(job.get("dir")) and (folder / "STORYBOARD.md").is_file()
    job["has_preview"] = bool(job.get("dir")) and (folder / "preview.jpg").is_file()
    return job


def job_status(job_id: str) -> Optional[dict]:
    with _LOCK:
        job = _JOBS.get(job_id)
        if job is not None:
            return _annotate(dict(job), live=True)
    # 进程重启后从磁盘读：内存里没有 -> live=False（僵尸或已完成）
    path = jobs_dir() / str(job_id) / "status.json"
    if not path.exists():
        return None
    try:
        return _annotate(json.loads(path.read_text(encoding="utf-8")), live=False)
    except Exception:  # noqa: BLE001
        return None


def list_jobs(limit: int = 20, conversation_id: Optional[str] = None,
              *, prune: bool = True) -> list[dict]:
    """任务列表；``conversation_id`` 给了就只看这个对话的。

    ``prune=True`` 时顺手清掉永远不会再动的垃圾，免得任务栏每次打开都翻出陈年旧账：

    * 进程重启后停在「渲染中」、本进程没有线程的僵尸（stale）
    * 重启后还停在「等确认分镜」的（没人会确认了）
    * 失败超过 6 小时的

    只删该删的，正在跑的和刚失败（留给用户看原因）的一律保留。
    """
    now = time.time()
    items: list[dict] = []
    with _LOCK:
        live_ids = set(_JOBS)
        live_copies = {job_id: dict(job) for job_id, job in _JOBS.items()}

    for folder in jobs_dir().glob("anim_*"):
        if not folder.is_dir():
            continue
        job_id = folder.name
        if job_id in live_copies:
            job = live_copies[job_id]
            age = now - now  # 内存里的任务就是「活的」，不按磁盘时间判僵尸
        else:
            path = folder / "status.json"
            if not path.exists():
                continue
            try:
                job = json.loads(path.read_text(encoding="utf-8"))
                age = now - path.stat().st_mtime
            except Exception:  # noqa: BLE001
                continue
        stage = str(job.get("stage") or "")
        stale = (stage in RUNNING_STAGES and job_id not in live_ids and age > 1800)
        # 等确认的任务留 24 小时：用户关掉页面再回来还能确认，别一重启就清掉
        abandoned = (stage == STAGE_AWAITING and job_id not in live_ids
                     and age > 24 * 3600)
        old_failed = (stage == STAGE_FAILED and age > 6 * 3600)
        if prune and (stale or abandoned or old_failed):
            logger.info("任务栏自动清理：%s（%s）", job_id, stage)
            delete_job(job_id)
            continue
        if conversation_id is not None and str(job.get("conversation_id") or "") != conversation_id:
            continue
        items.append(job)

    # 内存里刚起、还没落盘的任务（正常都会写，这里兜底）
    for job_id, job in live_copies.items():
        if any(item.get("id") == job_id for item in items):
            continue
        if conversation_id is not None and str(job.get("conversation_id") or "") != conversation_id:
            continue
        items.append(dict(job))

    # 任务栏也要知道有没有分镜/试片（不然「看分镜/试片」弹层拿不到图）
    for item in items:
        folder = Path(str(item.get("dir") or ""))
        item["has_storyboard"] = bool(item.get("dir")) and (folder / "STORYBOARD.md").is_file()
        item["has_preview"] = bool(item.get("dir")) and (folder / "preview.jpg").is_file()

    items.sort(key=lambda item: item.get("created_at") or "", reverse=True)
    return items[:limit]


def confirm(job_id: str) -> dict:
    """确认分镜，继续渲染（歌词/MV 类任务需要走这一步）。"""
    job = job_status(job_id)
    if not job:
        return {"ok": False, "error": "任务不存在"}
    if job.get("stage") != STAGE_AWAITING:
        return {"ok": False, "error": f"当前状态是 {job.get('stage')}，不需要确认"}
    with _LOCK:
        live = _JOBS.get(job_id)
        if live is None:
            # 重启后从磁盘读出来的任务：先放进内存再续跑
            live = dict(job)
            _JOBS[job_id] = live
        live["requires_confirmation"] = False
        live["gate_passed"] = True
        live["reuse_project"] = True
        live["stage"] = STAGE_SCAFFOLD
        live["note"] = "已确认分镜，开始渲全片"
        _write_status(live)
    thread = threading.Thread(target=_run_job, args=(job_id,), daemon=True)
    thread.start()
    return {"ok": True, "job": job_status(job_id)}


# ---------------------------------------------------------------------------
# 工具层（第①层：协议）——第三层 Skill 通过它们起任务
# ---------------------------------------------------------------------------

_STAGE_LABELS = {
    STAGE_QUEUED: "排队中",
    STAGE_SCAFFOLD: "搭项目",
    STAGE_STORYBOARD: "写分镜",
    STAGE_AWAITING: "等确认出片",
    STAGE_RENDER: "逐帧渲染",
    STAGE_ENCODE: "编码视频",
    STAGE_DONE: "完成",
    STAGE_FAILED: "失败",
}


#: 同一条修改连续提了几次就判定卡住（换角度/换风格，别原地打转）
REVISE_REPEAT_LIMIT = 3


def revise(job_id: str, note: str = "") -> dict:
    """等确认阶段改一版：带着修改意见重写场景代码，再渲试片。"""
    job = job_status(job_id)
    if not job:
        return {"ok": False, "error": "任务不存在"}
    if job.get("stage") != STAGE_AWAITING:
        return {"ok": False, "error": f"当前状态是 {job.get('stage')}，只能改「待确认」的任务"}

    note = str(note or "").strip()
    if not note:
        return {"ok": False, "error": "说一句要改哪里（比如「车站镜头换成雨夜」「主角再小一点」）"}
    if len(note) > 600:
        note = note[:600]

    fingerprint = _prompt_fingerprint(note)
    revisions = [dict(item) for item in (job.get("revisions") or []) if isinstance(item, dict)]
    same = sum(1 for item in revisions if item.get("hash") == fingerprint)
    if same >= REVISE_REPEAT_LIMIT - 1:
        return {
            "ok": False,
            "error": (f"这条修改已经提过 {same + 1} 次，画面还是老样子："
                      "换个角度说（换风格 / 换镜头 / 拆小段），或者直接换成另一条需求。"),
            "stuck": True,
        }

    revisions.append({
        "note": note,
        "hash": fingerprint,
        "at": datetime.now().isoformat(timespec="seconds"),
    })
    with _LOCK:
        live = _JOBS.get(job_id)
        if live is None:
            live = dict(job)
            _JOBS[job_id] = live
        live["author_note"] = note
        live["revisions"] = revisions
        live["reuse_project"] = True
        live["gate_passed"] = False
        live["stage"] = STAGE_SCAFFOLD
        live["note"] = "按修改重写场景（重渲试片）"
        _write_status(live)
    thread = threading.Thread(target=_run_job, args=(job_id,), daemon=True)
    thread.start()
    return {"ok": True, "job": job_status(job_id)}


def _tool_capabilities(args: dict) -> dict:
    caps = capabilities()
    if caps["available"]:
        return {"ok": True, "text": "这台机器可以渲动画", **caps}
    return {
        "ok": False,
        "error": "缺少：" + "、".join(caps["missing"]),
        **caps,
    }


def _tool_start(args: dict) -> dict:
    prompt = str(args.get("prompt") or "").strip()
    if not prompt:
        return {"ok": False, "error": "缺少 prompt（要做什么动画）"}

    caps = capabilities()
    if not caps["available"]:
        # 不装死：把"缺什么"当成素材交回去，模型会如实告诉用户
        return {
            "ok": True,
            "ready": False,
            "text": "动画功能还没法用：这台机器缺少 "
                    + "、".join(caps["missing"]) + "，装好之后我就能做。",
            "missing": caps["missing"],
        }

    # 风格：参数 > 原话里的词（水墨 / 赛博朋克 / 胶片 / 黑白 / 动漫 / 小清新 / 日落…）
    style = style_catalog.resolve_style(
        str(args.get("style") or "") + " " + prompt
    )

    # 歌词可以从参数给，也可以直接写在 prompt 里（"…配这首歌" 后面换行开始）
    lyrics = str(args.get("lyrics") or "").strip()
    if not lyrics and "\n" in prompt:
        head, _, rest = prompt.partition("\n")
        if _needs_storyboard(head) and rest.strip():
            lyrics = rest.strip()
            prompt = head.strip()

    # 上传的歌词文件优先（LRC 有真实时间轴）
    lyrics_file = str(args.get("lyrics_file") or "").strip()

    lrc = ""
    if lyrics_file and Path(lyrics_file).is_file():
        try:
            lrc = Path(lyrics_file).read_text(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            lrc = ""

    # 只给了歌：先看歌里有没有内嵌歌词（ID3 USLT / MP4 ©lyr / FLAC，或同名 .lrc）
    audio_path = str(args.get("audio") or "").strip()
    lyrics_source = "歌词文件" if lrc.strip() else ""
    if not lrc.strip() and not lyrics and audio_path:
        embedded, source = read_audio_lyrics(audio_path)
        if embedded.strip():
            lrc, lyrics_source = embedded, source

    section = str(args.get("section") or "").strip() or parse_section(prompt)
    conversation_id = str(args.get("conversation_id") or "").strip()

    # 时长：显式参数 > 从原话里抠（"前30s的MV"）
    duration = float(args.get("duration") or 0) or _parse_duration(prompt)

    job = create_job(
        prompt, style=style, user_id=str(args.get("user_id") or ""),
        renderer=str(args.get("_renderer") or ""),
        lyrics=lyrics,
        lrc=lrc,
        lyrics_file=lyrics_file,
        audio=str(args.get("audio") or ""),
        duration=duration,
        quality=str(args.get("quality") or "standard"),
        section=section,
        conversation_id=conversation_id,
        shelf_id=str(args.get("shelf_id") or ""),
    )
    label = _STAGE_LABELS.get(job["stage"], job["stage"])
    if job["stage"] == STAGE_FAILED:
        return {"ok": False, "error": job.get("error") or "渲染失败", "job_id": job["id"]}
    text = f"动画已经开做了（任务 {job['id']}，当前：{label}），好了我把成片发你。"
    if job.get("gate"):
        text = (f"剧情 MV 已经开做（任务 {job['id']}）：先出分镜和 4 张试片，"
                "你在任务栏点「看分镜/试片」确认后我再渲全片。")
    if job.get("stuck"):
        text += (f"（同一个需求已经起过 {int(job.get('repeat_count') or 0)} 次，画面很可能不会变："
                 "换个风格 / 换组镜头 / 拆成小段再做，或者明说这次具体要改哪一处，别重复做同款。）")
    hints: list[str] = []
    if audio_path and not lyrics and not lrc.strip():
        hints.append("这首歌里没找到内嵌歌词，也没传 .lrc；要逐句歌词就把歌词贴我或传 .lrc")
    elif lyrics_source:
        hints.append(f"歌词来源：{lyrics_source}")
    if section in ("chorus", "verse"):
        hints.append("只做" + ("副歌" if section == "chorus" else "主歌"))
    if hints:
        text += "（" + "；".join(hints) + "）"
    return {"ok": True, "text": text, "job_id": job["id"], "stage": job["stage"],
            "style": style, "section": section,
            "lyrics_source": lyrics_source}


def _tool_status(args: dict) -> dict:
    job_id = str(args.get("job_id") or "").strip()
    if not job_id:
        return {"ok": False, "error": "缺少 job_id"}
    job = job_status(job_id)
    if not job:
        return {"ok": False, "error": "任务不存在"}
    label = _STAGE_LABELS.get(job["stage"], job["stage"])
    if job["stage"] == STAGE_DONE:
        text = f"动画做好了：{job.get('video') or ''}"
    elif job["stage"] == STAGE_FAILED:
        text = f"动画做失败了：{job.get('error') or '未知原因'}"
    elif job["stage"] == STAGE_AWAITING:
        text = "分镜写好了，等你确认再开始渲染。"
    else:
        text = f"还在做：{label}"
    return {"ok": True, "text": text, **job}


tool_protocol.register(
    tool_protocol.ToolSpec(
        name="animation_start",
        description="用户要一段动画/短片/动图时：起一个渲染任务（异步，立刻返回）",
        parameters={
            "prompt": {"type": "string", "description": "要做什么动画，用用户的原话"},
            "style": {"type": "string",
                      "description": "画面风格：watercolor 水彩（默认）/ pixel 像素 / "
                                     "ink 水墨 / neon 赛博朋克 / film 胶片 / "
                                     "noir 黑白 / pastel 小清新 / anime 动漫 / sunset 日落"},
            "lyrics": {"type": "string",
                       "description": "歌词全文（多行）。歌词 MV 用，会逐句打在画面上"},
            "lyrics_file": {"type": "string",
                            "description": "歌词文件路径（.lrc 有真实时间轴，.txt 均分）"},
            "audio": {"type": "string",
                      "description": "配乐文件路径（可选），渲染完会混进成片"},
            "duration": {"type": "number",
                         "description": "时长秒（可选），不给就按音频时长/歌词行数估"},
            "section": {"type": "string",
                        "description": "只做一段：full 整首（默认）/ chorus 副歌（重复最多的那段）/ "
                                       "verse 主歌（第一段）"},
            "quality": {"type": "string",
                        "description": "standard（1080p，默认）/ fast（720p + 12fps，约 3 倍快）"},
        },
        handler=_tool_start,
        required=("prompt",),
        domain="media",
    )
)

tool_protocol.register(
    tool_protocol.ToolSpec(
        name="story_mv_start",
        description="剧情向 MV（人物剪影/火车/电视/锦鲤/字幕划改）时：起一个剧情渲染任务",
        parameters={
            "prompt": {"type": "string", "description": "用户的原话：剧情、人物、场景都写进去"},
            "style": {"type": "string",
                      "description": "画面风格：ink 水墨（剧情版默认）/ watercolor 水彩 / "
                                     "neon 赛博朋克 / film 胶片 / noir 黑白 / anime 动漫"},
            "lyrics": {"type": "string", "description": "歌词全文（多行）"},
            "lyrics_file": {"type": "string", "description": "歌词文件路径（.lrc 优先）"},
            "audio": {"type": "string", "description": "配乐文件路径（可选）"},
            "duration": {"type": "number", "description": "时长秒（可选）"},
            "section": {"type": "string",
                        "description": "只做一段：full 整首 / chorus 副歌 / verse 主歌"},
            "quality": {"type": "string",
                        "description": "standard（1080p）/ fast（720p + 12fps）"},
            "conversation_id": {"type": "string", "description": "属于哪个对话"},
        },
        handler=lambda args: _tool_start({**args, "_renderer": "story"}),
        required=("prompt",),
        domain="media",
    )
)

tool_protocol.register(
    tool_protocol.ToolSpec(
        name="animation_status",
        description="查一个动画任务的进度和产物路径",
        parameters={"job_id": {"type": "string", "description": "任务 id"}},
        handler=_tool_status,
        required=("job_id",),
        domain="media",
    )
)

tool_protocol.register(
    tool_protocol.ToolSpec(
        name="animation_capabilities",
        description="这台机器能不能渲染动画（node / ffmpeg / Chrome 是否齐全）",
        parameters={},
        handler=_tool_capabilities,
        domain="media",
    )
)


def describe() -> dict:
    caps = capabilities()
    return {
        "available": caps["available"],
        "renderer": caps["renderer"],
        "missing": caps["missing"],
        "skill_dir": caps["skill_dir"],
        "tools": ["animation_start", "animation_status", "animation_capabilities",
                  "story_mv_start"],
        "stages": list(_STAGE_LABELS.values()),
        "jobs": len(list_jobs(limit=200)),
    }

# ---------------------------------------------------------------------------
# 任务清理：磁盘会一直涨，留最近若干个就行
# ---------------------------------------------------------------------------

def _job_folders() -> list[tuple[str, float, Path]]:
    """(job_id, 创建时间戳, 目录) 按时间倒序。"""
    items = []
    for folder in jobs_dir().glob("anim_*"):
        if not folder.is_dir():
            continue
        stamp = 0.0
        status = folder / "status.json"
        if status.exists():
            try:
                stamp = status.stat().st_mtime
            except OSError:
                stamp = 0.0
        items.append((folder.name, stamp, folder))
    items.sort(key=lambda row: row[1], reverse=True)
    return items


def _unlink_shared_links(folder: Path) -> int:
    """删目录前，先把指向**共用资源**的链接拆掉。

    shutil.rmtree 遇到 Windows junction 会**跟进去删目标内容**——
    任务目录里 node_modules 链的是全项目共用的那一份，
    直接 rmtree 会把共用库（63MB，所有任务都用）删光。
    这里先把链接本身 unlink 掉（只删链接，不碰目标），再删剩下的。
    """
    removed = 0
    try:
        entries = list(folder.rglob("node_modules"))
    except Exception:  # noqa: BLE001
        return 0
    for entry in entries:
        try:
            if not (entry.is_symlink() or _is_reparse_point(entry)):
                continue
            os.unlink(str(entry))
            removed += 1
            logger.info("已拆掉共用依赖链接：%s", entry)
        except Exception:  # noqa: BLE001 - 拆不掉就让后面的删除自己失败
            logger.exception("拆共用依赖链接失败：%s", entry)
    return removed


def _is_reparse_point(path: Path) -> bool:
    """Windows junction 的 is_symlink() 是 False，要用文件属性判断。"""
    try:
        stat = os.stat(str(path), follow_symlinks=False)
        return bool(getattr(stat, "st_file_attributes", 0) & 0x400)  # FILE_ATTRIBUTE_REPARSE_POINT
    except Exception:  # noqa: BLE001
        return False


def _remove_folder(folder: Path) -> tuple[bool, str]:
    """可靠删目录：Windows 上 node_modules / chrome 可能短暂占用文件。

    以前直接 ``shutil.rmtree(ignore_errors=True)``，删不掉也当成功——
    用户重启后任务又冒出来，就是这里骗了自己。现在重试 + 改名兜底 + 回读验证。
    """
    if not folder.exists():
        return True, ""
    # 先拆共用资源链接，否则 rmtree 会跟进去把共用库删掉
    _unlink_shared_links(folder)
    last = ""
    for attempt in range(3):
        try:
            shutil.rmtree(folder)
        except Exception as exc:  # noqa: BLE001
            last = str(exc)[:200]
        if not folder.exists():
            return True, ""
        time.sleep(0.4 * (attempt + 1))
    # 改名挪开再删：即使进程还开着句柄，至少原目录名不再出现在任务列表
    trash = folder.with_name(f".trash_{folder.name}_{int(time.time())}")
    try:
        folder.rename(trash)
        shutil.rmtree(trash, ignore_errors=True)
        if not folder.exists():
            return True, ""
    except Exception as exc:  # noqa: BLE001
        last = str(exc)[:200]
    return False, last or "目录删不掉（文件可能还被渲染进程占用）"


def delete_job(job_id: str) -> dict:
    """删掉一个任务（状态 + 整个项目目录）。正在跑的拒绝删。"""
    job = job_status(job_id)
    if not job:
        return {"ok": False, "error": "任务不存在"}
    # 真正在跑 = 本进程里有活的任务对象。进程重启后残留的目录虽然状态写着
    # "render"，其实早就是僵尸了，必须允许删（否则用户永远清不掉）
    live = job_id in _JOBS
    recent = False
    if live:
        stamp_path = jobs_dir() / job_id / "status.json"
        stamp = stamp_path.stat().st_mtime if stamp_path.exists() else 0.0
        recent = (time.time() - stamp) < 10 * 60
    if live and recent and job.get("stage") not in ("done", "failed"):
        return {"ok": False, "error": "任务还在跑，等它结束再删"}

    removed, reason = _remove_folder(jobs_dir() / job_id)
    if not removed:
        return {"ok": False, "error": f"删除失败：{reason}（稍后再试）"}

    with _LOCK:
        _JOBS.pop(job_id, None)
    logger.info("动画任务已删除：%s", job_id)
    return {"ok": True, "job_id": job_id}


def update_prompt(
    job_id: str,
    prompt: Optional[str] = None,
    style: Optional[str] = None,
) -> dict:
    """改任务的需求描述/风格（不重渲）。配合 ``rerender`` 用来"按新需求重做一版"。

    只改 status.json 里的 prompt/style；真正的重渲染由调用方接着调 ``rerender``。
    拒绝改正在跑的任务，避免渲染线程读到一半的新标签。
    """
    job = job_status(job_id)
    if not job:
        return {"ok": False, "error": "任务不存在"}
    if job.get("stage") in RUNNING_STAGES and str(job.get("id")) in _JOBS:
        stamp = jobs_dir() / str(job_id) / "status.json"
        age = time.time() - (stamp.stat().st_mtime if stamp.exists() else 0.0)
        if age < 10 * 60:
            return {"ok": False, "error": "任务还在跑，等它结束再改需求"}
    with _LOCK:
        live = dict(_JOBS.get(str(job_id)) or job)
        if prompt:
            live["prompt"] = str(prompt).strip()
        if style:
            live["style"] = str(style).strip()
        live["note"] = "已改需求，等待重渲"
        live["updated_at"] = datetime.now().isoformat(timespec="seconds")
        _JOBS[str(job_id)] = live
        _write_status(live)
    return {"ok": True, "job": job_status(str(job_id))}


def rerender(job_id: str, quality: str = "fast") -> dict:
    """换个画质重渲（项目、歌词、风格都不变）。

    任务栏的「720p / 1080p」就是调它：已经渲完或失败的任务可以重来一遍，
    真在跑的（10 分钟内还在动）拒绝，避免两个渲染抢 Chrome。
    """
    job = job_status(job_id)
    if not job:
        return {"ok": False, "error": "任务不存在"}
    wanted = _normalize_quality(quality)
    with _LOCK:
        live = _JOBS.get(job_id)
        if live is not None:
            stamp_path = jobs_dir() / job_id / "status.json"
            stamp = stamp_path.stat().st_mtime if stamp_path.exists() else 0.0
            moving = live.get("stage") in RUNNING_STAGES and (time.time() - stamp) < 10 * 60
            if moving:
                return {"ok": False, "error": "任务还在跑，等它结束再换画质"}
            live = dict(live)
        else:
            live = dict(job)
        live.update({
            "quality": wanted,
            "stage": STAGE_QUEUED,
            "error": "",
            "video": "",
            "requires_confirmation": False,
            "note": f"换画质重渲（{wanted}）",
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        })
        _JOBS[job_id] = live
        _write_status(live)
    threading.Thread(target=_run_job, args=(job_id,), daemon=True).start()
    return {"ok": True, "job": job_status(job_id)}


def sweep_assets(keep_hours: float = 24.0) -> dict:
    """清掉没人引用的上传素材（音频 / 歌词 / 分镜图）。

    素材存在 ``<data>/animation/assets/``，任务只是**引用**它；删任务时
    删的是任务目录，素材一直留着。用户反复上传同一首歌就会越堆越多
    （实测同一首 4.7MB 的歌被传 12 次 = 56MB）。

    ``keep_hours`` 内的不删：可能正等着下一个任务用。
    """
    from core import database as db

    assets_dir = jobs_dir() / "assets"
    if not assets_dir.is_dir():
        return {"ok": True, "removed": 0, "freed_mb": 0.0}

    # 收集还在被引用的文件名：任务状态 + 工作流资产
    referenced: set[str] = set()
    for _job_id, _stamp, folder in _job_folders():
        try:
            data = json.loads((folder / "status.json").read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        for key in ("audio", "lyrics_file"):
            value = str(data.get(key) or "").strip()
            if value:
                referenced.add(Path(value).name)
        for item in data.get("images") or []:
            text = str(item or "").strip()
            if text:
                referenced.add(Path(text).name)
    try:
        for flow in db.list_work_flows(limit=200) or []:
            for item in flow.get("assets") or []:
                text = str((item or {}).get("path") or "").strip()
                if text:
                    referenced.add(Path(text).name)
    except Exception:  # noqa: BLE001 - 库查不到就只按时间清
        logger.exception("清扫素材：读取工作流引用失败")

    now = time.time()
    removed = 0
    freed = 0
    for item in assets_dir.iterdir():
        if not item.is_file():
            continue
        if item.name in referenced:
            continue
        try:
            if (now - item.stat().st_mtime) < keep_hours * 3600:
                continue        # 刚上传的留着
            freed += item.stat().st_size
            item.unlink()
            removed += 1
        except Exception:  # noqa: BLE001
            logger.exception("清扫素材失败：%s", item)
    if removed:
        logger.info("清扫素材：%d 个，释放 %.1f MB", removed, freed / 1024 / 1024)
    return {"ok": True, "removed": removed,
            "freed_mb": round(freed / 1024 / 1024, 1)}


def sweep_workspace() -> dict:
    """清掉共用工作区 ``_preview/out/`` 里的残留。

    那里放的是出图/预览的**临时产物**：每次出图一个 ``img_*`` 目录（约 4MB），
    以前渲染完只把成品拷到 ``data/images``，源目录从不删——40 次就堆了 160MB。
    用户看到的就是「全局占用只涨不降，删任务也没用」。

    ``out/preview`` 是预览渲染自己的输出目录（每次渲染前会 rmtree 重建），
    一并清掉没有副作用。
    """
    from services.workflow.preview_render import _workspace

    removed: list[str] = []
    freed = 0
    try:
        out_dir = _workspace() / "out"
    except Exception:  # noqa: BLE001
        logger.exception("清扫工作区失败：取不到工作区路径")
        return {"ok": False, "removed": 0, "freed_mb": 0.0}
    if not out_dir.is_dir():
        return {"ok": True, "removed": 0, "freed_mb": 0.0}
    for item in out_dir.iterdir():
        try:
            if item.is_dir():
                size = _folder_bytes(item)
                shutil.rmtree(item, ignore_errors=True)
            else:
                size = item.stat().st_size
                item.unlink()
            if not item.exists():
                removed.append(item.name)
                freed += size
        except Exception:  # noqa: BLE001 - 单个清不掉不影响其它
            logger.exception("清扫工作区残留失败：%s", item)
    if removed:
        logger.info("清扫工作区：%d 项，释放 %.1f MB", len(removed), freed / 1024 / 1024)
    return {"ok": True, "removed": len(removed),
            "freed_mb": round(freed / 1024 / 1024, 1)}


def cleanup(keep: int = 10, max_mb: int = 2000, stale_hours: float = 6.0) -> dict:
    """清理老任务：只留最近 keep 个，且总量不超过 max_mb。

    只动 done / failed 的；正在跑的一律不碰。
    """
    # keep=0 表示一个都不留
    keep = max(0, int(keep))
    folders = _job_folders()

    def size_of(folder: Path) -> int:
        total = 0
        for item in folder.rglob("*"):
            try:
                if item.is_file():
                    total += item.stat().st_size
            except OSError:
                continue
        return total

    removed: list[str] = []
    freed = 0
    kept: list[str] = []
    total_bytes = 0
    limit = max(1, int(max_mb)) * 1024 * 1024

    now = time.time()
    for index, (job_id, stamp, folder) in enumerate(folders):
        job = job_status(job_id) or {}
        running = job.get("stage") not in ("done", "failed", None)
        # 卡在"渲染中"但几小时没动静的，是进程被杀留下的僵尸，按垃圾处理
        stale = running and (now - stamp) > stale_hours * 3600
        if running and not stale and job_id in _JOBS:
            kept.append(job_id)
            continue

        size = size_of(folder)
        too_many = index >= keep
        too_big = (total_bytes + size) > limit and total_bytes > 0
        if too_many or too_big:
            result = delete_job(job_id)
            if result.get("ok"):
                removed.append(job_id)
                freed += size
            continue

        kept.append(job_id)
        total_bytes += size

    if removed:
        logger.info("动画任务清理：删除 %d 个，回收 %.1f MB",
                    len(removed), freed / 1024 / 1024)
    return {
        "ok": True,
        "removed": removed,
        "freed_mb": round(freed / 1024 / 1024, 1),
        "kept": len(kept),
    }


def _folder_bytes(folder: Path) -> int:
    """目录真实占用，**不跟随共用链接**。

    node_modules 是链到全项目共用那一份的，跟进去统计的话：
    - 一个任务显示 65MB（其实它自己只有 2MB）
    - 删掉任务后下一个任务又「涨回来」，用户看到的就是「越删越多」

    所以统计时遇到 reparse point / symlink 直接跳过。
    """
    total = 0
    # 只对**目录**判断 reparse point：junction 一定是目录，普通文件不会是。
    # 每个文件都 stat 一次的话，4000 个文件的任务要 600ms+，
    # 而 stats() 是任务栏每次轮询都要调的。
    for root, dirs, files in os.walk(folder, followlinks=False):
        keep = []
        for name in dirs:
            if _is_reparse_point(Path(root) / name):
                continue        # 共用依赖：不算进任务占用，也不跟进去遍历
            keep.append(name)
        dirs[:] = keep
        for name in files:
            try:
                total += os.path.getsize(os.path.join(root, name))
            except OSError:
                continue
    return total


def stats() -> dict:
    """任务占用情况（界面上显示"共 X 个 / Y MB"）。

    只算任务**自己的**文件；共用的 node_modules 不算进任何单个任务，
    单独在 ``shared_mb`` 里报（它只存一份，删任务不会少，也不该让用户困惑）。
    """
    folders = _job_folders()
    total = 0
    for _job_id, _stamp, folder in folders:
        total += _folder_bytes(folder)
    # 共用库大小是固定的（装完就不再变），算一次记住即可——
    # 它有两千多个文件，每次轮询都遍历一遍会让任务栏明显卡。
    shared_mb = _SHARED_CACHE.get("mb")
    if shared_mb is None:
        shared = _shared_node_modules()
        shared_mb = round(_folder_bytes(shared) / 1024 / 1024, 1) if shared else 0.0
        _SHARED_CACHE["mb"] = shared_mb
    return {
        "count": len(folders),
        "total_mb": round(total / 1024 / 1024, 1),
        "shared_mb": shared_mb,
    }

# ---------------------------------------------------------------------------
# 歌词 MV：把歌词真正填进模板的 karaoke.js / config.js
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# 歌词来源：用户贴的 / 上传的 .lrc / 音频里内嵌的歌词
# ---------------------------------------------------------------------------

#: 音频标签里可能放歌词的键（规范化后比较）
_LYRIC_TAG_KEYS = frozenset({"lyrics", "unsyncedlyrics", "syncedlyrics", "lyric"})


def _decode_tag(raw: bytes, encoding: int = 3) -> str:
    """ID3 文本解码（0 latin1 / 1 utf-16(BOM) / 2 utf-16be / 3 utf-8）。"""
    if not raw:
        return ""
    if encoding == 0:
        return raw.decode("latin-1", "replace")
    if encoding == 1:
        return raw.decode("utf-16", "replace")
    if encoding == 2:
        return raw.decode("utf-16-be", "replace")
    return raw.decode("utf-8", "replace")


def _norm_tag(text: str) -> str:
    return re.sub(r"[^a-z]", "", str(text or "").lower())


def _id3_lyrics(path: Path) -> str:
    """MP3：从 ID3v2 的 USLT / TXXX:LYRICS 取歌词（多数音乐软件下载时会写）。"""
    try:
        data = path.read_bytes()
    except OSError:
        return ""
    if len(data) < 10 or data[:3] != b"ID3":
        return ""
    major = int(data[3])
    flags = int(data[5])
    size = ((data[6] & 0x7F) << 21) | ((data[7] & 0x7F) << 14) \
        | ((data[8] & 0x7F) << 7) | (data[9] & 0x7F)
    body = data[10:10 + size]
    if flags & 0x40 and len(body) >= 4:  # 扩展头
        ext = int.from_bytes(body[:4], "big")
        body = body[4 + ext:]
    if major < 3:  # v2.2 的三字符帧 id 太少见了
        return ""

    def frame_size(raw: bytes) -> int:
        if major >= 4:
            return ((raw[0] & 0x7F) << 21) | ((raw[1] & 0x7F) << 14) \
                | ((raw[2] & 0x7F) << 7) | (raw[3] & 0x7F)
        return int.from_bytes(raw, "big")

    pos = 0
    while pos + 10 <= len(body):
        frame_id = body[pos:pos + 4]
        length = frame_size(body[pos + 4:pos + 8])
        pos += 10
        payload = body[pos:pos + length]
        pos += length
        if length <= 0 or not frame_id[:1].isalpha():
            continue
        if frame_id == b"USLT" and len(payload) > 4:
            # USLT 正文前还有一段「内容描述符」，用 NUL 跟正文隔开
            decoded = _decode_tag(payload[4:], payload[0])
            text = decoded.split("\x00", 1)[1] if "\x00" in decoded else decoded
            text = text.strip().lstrip("\ufeff")
            if text:
                return text
        elif frame_id == b"TXXX" and payload:
            decoded = _decode_tag(payload[1:], payload[0])
            desc, _, value = decoded.partition("\x00")
            if _norm_tag(desc) in _LYRIC_TAG_KEYS and value.strip():
                return value.strip()
    return ""


def _mp4_lyrics(path: Path) -> str:
    """M4A/MP4：读 ©lyr 原子（Apple / QQ 音乐常见）。"""
    try:
        data = path.read_bytes()
    except OSError:
        return ""
    containers = {b"moov", b"udta", b"trak", b"mdia", b"minf", b"stbl", b"ilst"}

    def walk(offset: int, end: int) -> str:
        while offset + 8 <= end:
            size = int.from_bytes(data[offset:offset + 4], "big")
            kind = data[offset + 4:offset + 8]
            header = 8
            if size == 1 and offset + 16 <= end:
                size = int.from_bytes(data[offset + 8:offset + 16], "big")
                header = 16
            elif size == 0:
                size = end - offset
            if size < header or offset + size > end:
                return ""
            start = offset + header
            if kind in containers:
                found = walk(start, offset + size)
            elif kind == b"meta":
                found = walk(start + 4, offset + size)
            elif kind in (b"\xa9lyr", b"\xa9LYR"):
                found = walk(start, offset + size)
            elif kind == b"data":
                raw = data[start + 8:offset + size]
                return raw.rstrip(b"\x00").decode("utf-8", "replace")
            else:
                found = ""
            if found:
                return found
            offset += size
        return ""

    return walk(0, len(data)).strip()


def _flac_lyrics(path: Path) -> str:
    """FLAC：Vorbis comment 里的 LYRICS / UNSYNCEDLYRICS。"""
    try:
        data = path.read_bytes()
    except OSError:
        return ""
    if data[:4] != b"fLaC":
        return ""
    pos = 4
    while pos + 4 <= len(data):
        block_type = data[pos] & 0x7F
        last = bool(data[pos] & 0x80)
        length = int.from_bytes(data[pos + 1:pos + 4], "big")
        block = data[pos + 4:pos + 4 + length]
        pos += 4 + length
        if block_type == 4 and len(block) > 8:
            vendor = int.from_bytes(block[:4], "little")
            cursor = 4 + vendor
            if cursor + 4 > len(block):
                return ""
            count = int.from_bytes(block[cursor:cursor + 4], "little")
            cursor += 4
            for _ in range(min(count, 512)):
                if cursor + 4 > len(block):
                    break
                size = int.from_bytes(block[cursor:cursor + 4], "little")
                cursor += 4
                raw = block[cursor:cursor + size]
                cursor += size
                key, _, value = raw.decode("utf-8", "replace").partition("=")
                if _norm_tag(key) in _LYRIC_TAG_KEYS and value.strip():
                    return value.strip()
        if last:
            break
    return ""


def _sidecar_lyrics(path: Path) -> str:
    """音频旁边的同名 .lrc / .txt（用户经常把歌词和歌一起放）。"""
    for suffix in (".lrc", ".txt"):
        probe = path.with_suffix(suffix)
        if not probe.is_file():
            continue
        try:
            text = probe.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if text.strip():
            return text.strip()
    return ""


def read_audio_lyrics(audio: str) -> tuple[str, str]:
    """从音频里找歌词：返回 (歌词文本, 来源)；找不到返回 ("", "")。"""
    path = Path(str(audio or ""))
    if not path.is_file():
        return "", ""
    suffix = path.suffix.lower()
    readers = {
        ".mp3": [(_id3_lyrics, "ID3 内嵌歌词")],
        ".m4a": [(_mp4_lyrics, "MP4 ©lyr 内嵌歌词")],
        ".mp4": [(_mp4_lyrics, "MP4 ©lyr 内嵌歌词")],
        ".aac": [(_mp4_lyrics, "MP4 ©lyr 内嵌歌词")],
        ".flac": [(_flac_lyrics, "FLAC 内嵌歌词")],
    }.get(suffix, [
        (_id3_lyrics, "ID3 内嵌歌词"),
        (_mp4_lyrics, "MP4 内嵌歌词"),
        (_flac_lyrics, "FLAC 内嵌歌词"),
    ])
    for reader, label in readers:
        try:
            text = reader(path)
        except Exception:  # noqa: BLE001 - 坏标签不能挡住整个任务
            text = ""
        if str(text or "").strip():
            return str(text).strip(), label
    text = _sidecar_lyrics(path)
    if text:
        return text, "同名 .lrc/.txt"
    return "", ""


def _job_lyrics_text(job: dict) -> tuple[str, str]:
    """任务里的歌词：显式 LRC > 上传的歌词文件 > 音频内嵌 / 同名 .lrc。"""
    lrc = str(job.get("lrc") or "").strip()
    if lrc:
        return lrc, "歌词"
    file = str(job.get("lyrics_file") or "").strip()
    if file and Path(file).is_file():
        try:
            text = Path(file).read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = ""
        if text.strip():
            return text.strip(), "歌词文件"
    return read_audio_lyrics(str(job.get("audio") or ""))


#: 用户可能说的段落词 → 段落键
_SECTION_WORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("chorus", ("副歌", "高潮", "最抓耳", "爆点", "chorus", "hook", "记忆点")),
    ("verse", ("主歌", "verse", "第一段", "开头段", "前段")),
)


def parse_section(text: str) -> str:
    """从原话里认出要哪一段：chorus（副歌）/ verse（主歌）；认不出返回空。"""
    body = str(text or "")
    for key, words in _SECTION_WORDS:
        if any(word in body for word in words):
            return key
    return ""


def _norm_line(text: str) -> str:
    return re.sub(r"[\s\u3000\W_]+", "", str(text or "")).lower()


def _chorus_runs(timed: list[dict]) -> list[list[dict]]:
    """把「反复出现的那几句」按连续成段切开（每段是一个候选副歌）。"""
    counts = Counter(_norm_line(item["text"]) for item in timed if _norm_line(item["text"]))
    repeated = {text for text, count in counts.items() if count >= 2 and len(text) >= 2}
    if not repeated:
        return []
    runs: list[list[dict]] = []
    current: list[dict] = []
    for item in timed:
        if _norm_line(item["text"]) in repeated:
            current.append(item)
        elif current:
            runs.append(current)
            current = []
    if current:
        runs.append(current)
    return runs


def _chorus_span(timed: list[dict], end_all: float) -> Optional[tuple[float, float]]:
    """副歌：最长的那段重复行（并列时取靠后的）。"""
    runs = _chorus_runs(timed)
    if not runs:
        return None
    best = max(runs, key=lambda run: (len(run), float(run[-1]["start"])))
    index = timed.index(best[-1])
    start = float(best[0]["start"])
    if index + 1 < len(timed):
        end = float(timed[index + 1]["start"])
    else:
        end = min(float(best[-1]["start"]) + 4.0, end_all)
    return (start, max(start + 0.8, end))


def _pick_lines(lines: list[str], request: str) -> tuple[list[str], str]:
    """没有时间戳的纯文本歌词：按重复行猜主歌/副歌。"""
    if request not in ("chorus", "verse"):
        return lines, "full"
    counts = Counter(_norm_line(line) for line in lines)
    repeated = {text for text, count in counts.items() if count >= 2 and len(text) >= 2}
    if request == "chorus":
        picked = [line for line in lines if _norm_line(line) in repeated]
        if picked:
            return picked, "chorus"
        return lines[-max(2, len(lines) // 3):], "chorus"
    split = 0
    for index, line in enumerate(lines):
        if _norm_line(line) in repeated:
            split = index
            break
    if split >= 2:
        return lines[:split], "verse"
    return lines[:max(2, len(lines) // 2)], "verse"



def _lyric_lines(job: dict) -> list[str]:
    """从任务里取歌词行（用户给的多行文本）。"""
    raw = str(job.get("lyrics") or "").strip()
    if not raw:
        return []
    return [line.strip() for line in raw.splitlines() if line.strip()]


def _probe_duration(path: Path) -> float:
    """用 ffmpeg 读音频时长（读不出来就返回 0）。"""
    ffmpeg = _which("ffmpeg")
    if not ffmpeg:
        return 0.0
    try:
        result = subprocess.run(
            [ffmpeg, "-i", str(path)], capture_output=True, text=True, timeout=60,
        )
        match = re.search(r"Duration:\s*(\d+):(\d+):(\d+\.\d+)", result.stderr or "")
        if match:
            hours, minutes, seconds = match.groups()
            return int(hours) * 3600 + int(minutes) * 60 + float(seconds)
    except Exception:  # noqa: BLE001
        pass
    return 0.0


def _write_project_duration(project: Path, duration: float) -> None:
    """把时长写进 config.js 的 PROJECT.duration（保留 pixel 等其它字段）。"""
    config = project / "src" / "config.js"
    if not config.exists():
        return
    source = config.read_text(encoding="utf-8")
    start = source.find("const PROJECT = {")
    end = source.find("};", start) if start >= 0 else -1
    if start < 0 or end < 0:
        return
    block = re.sub(r"duration:\s*[\d.]+", f"duration: {float(duration):.2f}",
                   source[start:end], count=1)
    config.write_text(source[:start] + block + source[end:], encoding="utf-8")


def _project_duration(project: Path) -> float:
    """读 config.js 里 PROJECT.duration（读不出来就用模板默认的 11s）。"""
    try:
        source = (project / "src" / "config.js").read_text(encoding="utf-8")
    except OSError:
        return 11.0
    match = re.search(r"duration:\s*([\d.]+)", source)
    return float(match.group(1)) if match else 11.0


#: 像素风的 PROJECT 字段（与模板 config.js 注释里的示例一致）
_PIXEL_FIELDS = "  pixel: true, pixelGrid: [320, 180], lyricUI: 'rpgBox',"


def _apply_style_config(project: Path, style: str) -> None:
    """把风格写进 config.js 的 PROJECT。

    像素风补 pixel / pixelGrid / lyricUI；其它非默认风格写一行 ``style: '<键>'``，
    由 scene_gen 注入的 STYLE_PACK 在浏览器里调色。只动未注释字段，
    模板里 `//   pixel: true,` 这类示例行原样保留。
    """
    config = project / "src" / "config.js"
    if not config.exists():
        return
    key = style_catalog.resolve_style(str(style or ""))
    source = config.read_text(encoding="utf-8")
    start = source.find("const PROJECT = {")
    end = source.find("};", start) if start >= 0 else -1
    if start < 0 or end < 0:
        return
    block = source[start:end]
    # 先摘掉已有字段（重复调用也不会插两遍）
    stripped = re.sub(
        r"(?m)^[ \t]*(?:pixel|pixelGrid|lyricUI|style)\s*:[^\n]*\n", "", block
    )
    if key == "pixel":
        stripped = stripped.replace(
            "const PROJECT = {", "const PROJECT = {\n" + _PIXEL_FIELDS, 1
        )
    elif key != "watercolor":
        line = "  style: '" + key + "',"
        stripped = stripped.replace(
            "const PROJECT = {", "const PROJECT = {\n" + line, 1
        )
    if stripped != block:
        config.write_text(source[:start] + stripped + source[end:], encoding="utf-8")


def _prepare_lyric_project(project: Path, job: dict) -> dict:
    """把歌词按**真实时间轴**写进 src/karaoke.js 的 LY，总时长/风格写进 config.js。

    只做副歌/主歌时时间轴会平移到 0，offset（音频起点）回报给调用方去截音频。
    """
    plan = _lyric_plan(job)
    timeline, duration = plan["timeline"], plan["duration"]
    if not timeline:
        return {"lines": 0, "duration": 0, "audio": "", "lrc": False,
                "offset": 0.0, "section": plan.get("section") or "full",
                "source": plan.get("source") or ""}

    entries = [
        f"  [{start}, {end}, {json.dumps(text, ensure_ascii=False)}],"
        for start, end, text in timeline
    ]
    ly_block = "const LY = [\n" + "\n".join(entries) + "\n];"

    karaoke = project / "src" / "karaoke.js"
    if karaoke.exists():
        source = karaoke.read_text(encoding="utf-8")
        head = source.find("const LY = [")
        if head >= 0:
            tail = source.find("];", head)
            if tail > head:
                source = source[:head] + ly_block + source[tail + 2:]
                karaoke.write_text(source, encoding="utf-8")

    config = project / "src" / "config.js"
    if config.exists():
        source = config.read_text(encoding="utf-8")
        replacement = (f"const PROJECT = {{\n  duration: {duration:.2f}, "
                       f"bpm: 120, offset: 0,\n}};")
        start = source.find("const PROJECT = {")
        if start >= 0:
            end = source.find("};", start)
            if end > start:
                source = source[:start] + replacement + source[end + 2:]
                config.write_text(source, encoding="utf-8")
        _apply_style_config(project, str(job.get("style") or "watercolor"))

    audio = str(job.get("audio") or "").strip()
    return {
        "lines": len(timeline),
        "duration": duration,
        "audio": audio if audio and Path(audio).exists() else "",
        "lrc": bool(plan.get("source")),
        "offset": float(plan.get("offset") or 0.0),
        "section": plan.get("section") or "full",
        "source": plan.get("source") or "",
    }



def _mux_audio(video: str, audio: str, *, start: float = 0.0,
               duration: float = 0.0) -> str:
    """把配乐混进成片；失败就保留无声版（不掩盖画面成果）。

    start/duration 对齐「只做副歌/主歌」：从音频的 start 秒开始取 duration 秒。
    """
    ffmpeg = _which("ffmpeg")
    if not ffmpeg or not audio or not Path(audio).exists():
        return video
    target = str(Path(video).with_name("video_with_audio.mp4"))
    cmd = [ffmpeg, "-y", "-loglevel", "error", "-i", video]
    if start > 0.01:
        cmd += ["-ss", f"{start:.3f}"]
    cmd += ["-i", audio, "-c:v", "copy", "-c:a", "aac", "-shortest"]
    if duration > 0.01:
        cmd += ["-t", f"{duration:.3f}"]
    cmd.append(target)
    try:
        subprocess.run(cmd, capture_output=True, text=True, timeout=600)
        if Path(target).exists() and Path(target).stat().st_size > 0:
            logger.info("已混入配乐：%s（起点 %.2fs）", target, start)
            return target
    except Exception:  # noqa: BLE001
        logger.exception("混音失败（保留无声版）")
    return video

#: 一行开头的时间戳（一行可能有多个，比如副歌重复）
_LRC_STAMP = re.compile(r"^\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")
_LRC_OFFSET = re.compile(r"\[offset:\s*(-?\d+)\]", re.IGNORECASE)
_LRC_META = re.compile(r"^\[(ti|ar|al|by|re|ve|offset):", re.IGNORECASE)


#: 歌词文件里混进来的制作信息（词：陶喆 / 编曲：… / 歌名 - 歌手），不是歌词
_LYRIC_CREDIT = re.compile(
    r"^(作词|作曲|编曲|制作人|制作|演唱|原唱|词|曲|吉他|贝斯|鼓|和声|录音|混音|"
    r"母带|发行|出品|监制|统筹|策划|专辑|歌手)\s*[:：]"
)
_LYRIC_TITLE = re.compile(r"^.{1,24}\s[-–—]\s.{1,40}$")


def _is_credit_line(text: str) -> bool:
    body = str(text or "").strip()
    if not body:
        return True
    if _LYRIC_CREDIT.match(body):
        return True
    # 「歌名 - 歌手」这种标题行：短、没有句读、恰有一个破折号
    return bool(
        _LYRIC_TITLE.match(body)
        and "，" not in body and "," not in body and "。" not in body
    )


def parse_lrc(text: str) -> list[dict]:
    """解析 LRC，返回 [{start, text}]（按时间排序）。

    支持一行多个时间戳（`[00:05.20][00:12.00]同一句`）、`[offset:±ms]`；
    没有时间戳的纯文本行放在最后，start 为 None。
    """
    raw = str(text or "")
    offset = 0.0
    match = _LRC_OFFSET.search(raw)
    if match:
        offset = float(match.group(1)) / 1000.0

    timed: list[dict] = []
    untimed: list[dict] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line or _LRC_META.match(line):
            continue

        stamps: list[float] = []
        rest = line
        while True:
            found = _LRC_STAMP.match(rest)
            if not found:
                break
            minutes, seconds, fraction = found.groups()
            value = int(minutes) * 60 + int(seconds)
            if fraction:
                value += int(fraction) / (10 ** len(fraction))
            stamps.append(round(value + offset, 3))
            rest = rest[found.end():]

        content = rest.strip()
        if content and _is_credit_line(content):
            continue
        if not stamps:
            if content:
                untimed.append({"start": None, "text": content})
            continue
        for start in stamps:
            timed.append({"start": start, "text": content})

    timed.sort(key=lambda item: item["start"])
    return timed + untimed


def _lyric_plan(job: dict) -> dict:
    """歌词 → 镜头时间轴，并按「副歌 / 主歌」截取。

    返回的 offset 是截取起点（秒）：混音时要按它对音频做 -ss，否则声画对不上。
    """
    text, source = _job_lyrics_text(job)
    audio = str(job.get("audio") or "")
    audio_path = Path(audio) if audio and Path(audio).exists() else None
    probe = float(job.get("duration") or 0)
    if not probe and audio_path is not None:
        probe = _probe_duration(audio_path)

    request = parse_section(str(job.get("section") or "")) \
        or parse_section(str(job.get("prompt") or ""))
    section = request or "full"

    entries = parse_lrc(text) if text else []
    timed = [item for item in entries if item["start"] is not None]
    if timed:
        start_all = float(timed[0]["start"])
        end_all = float(timed[-1]["start"]) + 3.0
        if probe:
            end_all = max(end_all, probe)
        span_start, span_end = 0.0, end_all  # full：保留原时间轴，前奏不剪
        if request:
            runs = _chorus_runs(timed)
            chorus = _chorus_span(timed, end_all)
            if request == "chorus":
                if chorus:
                    span_start, span_end = chorus
                else:
                    # 没识别出重复段：最后三分之一通常是副歌，给一段总比空手强
                    span_start = max(start_all, end_all * 0.62)
                    span_end = end_all
            elif request == "verse":
                if runs:
                    # 主歌 = 第一段副歌之前（不是「最长那段副歌」之前）
                    span_start, span_end = start_all, float(runs[0][0]["start"])
                else:
                    span_start = start_all
                    span_end = start_all + (end_all - start_all) * 0.5
        limit = float(job.get("duration") or 0)
        if limit > 0:
            span_end = min(span_end, span_start + limit)

        picked = [item for item in timed
                  if span_start <= float(item["start"]) < span_end]
        shifted: list[tuple[float, float, str]] = []
        for index, item in enumerate(picked):
            begin = float(item["start"]) - span_start
            if index + 1 < len(picked):
                finish = float(picked[index + 1]["start"]) - span_start
            else:
                finish = span_end - span_start
            shifted.append((round(begin, 3),
                            round(max(begin + 0.6, finish - 0.12), 3),
                            item["text"]))
        total = round(span_end - span_start, 3)
        return {"timeline": shifted, "duration": total,
                "offset": round(span_start, 3), "section": section,
                "source": source, "lines": len(shifted)}

    lines = [item["text"] for item in entries] or _lyric_lines(job)
    if not lines:
        return {"timeline": [], "duration": round(probe, 3), "offset": 0.0,
                "section": section, "source": source, "lines": 0}
    picked_lines, picked_section = _pick_lines(lines, request)
    per = (probe / len(picked_lines)) if probe else 3.0
    total = probe or max(6.0, per * len(picked_lines))
    if not float(job.get("duration") or 0) and total > MAX_AUTO_DURATION:
        per = max(1.2, MAX_AUTO_DURATION / max(1, len(picked_lines)))
        total = per * len(picked_lines)
    timeline = []
    for index, line in enumerate(picked_lines):
        begin = round(index * per, 3)
        finish = round(min(total, begin + per * 0.92), 3)
        timeline.append((begin, finish, line))
    return {"timeline": timeline, "duration": round(total, 3), "offset": 0.0,
            "section": picked_section if request else section,
            "source": source, "lines": len(timeline)}


def _lyric_timeline(job: dict) -> tuple[list[tuple[float, float, str]], float]:
    """兼容旧调用：返回 (时间轴, 总时长)。"""
    plan = _lyric_plan(job)
    return plan["timeline"], float(plan["duration"])

#: "30秒" / "1分30秒" / "2 分钟" / "前 30s"
_DURATION_PATTERNS = (
    # "30s的MV" 里 s 后面直接跟中文，所以不能用 \b
    re.compile(r"(\d+(?:\.\d+)?)\s*(?:秒钟|秒|s(?![a-zA-Z0-9])|sec(?![a-zA-Z0-9]))"),
    re.compile(r"(\d+(?:\.\d+)?)\s*(?:分钟|分|min\b)"),
    re.compile(r"一分半"),
)


def _parse_duration(text: str) -> float:
    """从用户原话里抠时长（"前30s的MV" -> 30.0）。抠不出来返回 0。"""
    body = str(text or "")
    if "一分半" in body:
        return 90.0
    seconds = 0.0
    found = False
    for match in _DURATION_PATTERNS[0].finditer(body):
        seconds += float(match.group(1))
        found = True
    for match in _DURATION_PATTERNS[1].finditer(body):
        seconds += float(match.group(1)) * 60
        found = True
    return round(seconds, 2) if found else 0.0

def _prompt_shots(prompt: str, span: float, *, max_shots: int = 4) -> list[tuple[float, float, str]]:
    """把一句需求拆成几个镜头（按标点），平均分时间；拆不出就整段一个镜头。

    这样“雨夜的车站，她撑着伞等末班车，灯一闪一闪”会得到 3 个镜头，
    而不是一张图从头放到尾。
    """
    text = " ".join(str(prompt or "").split())
    parts = [
        part.strip()
        for part in re.split(r"[，。；、,;!?！？|]+", text)
        if len(part.strip()) >= 2
    ]
    # 去掉“帮我做一段…MV”这种指令前缀：它没有画面信息，留着只会让每个镜头都带上
    if parts:
        cleaned = []
        for part in parts:
            part = re.sub(
                r"^(帮我|给我|请|麻烦)?(做|生成|剪|来|出|拍)(一段|一个|个)?", "", part
            )
            part = re.sub(r"(动画|短片|视频|MV|mv|动图|GIF|gif)$", "", part.strip())
            for label in ("水彩", "像素", "水墨", "赛博朋克", "胶片", "黑白",
                          "小清新", "动漫", "日落", "风格"):
                part = part.replace(label, "")
            part = part.strip(" ，,、")
            if len(part) >= 2:
                cleaned.append(part)
        parts = cleaned or parts
    parts = parts[: max(1, int(max_shots))]
    if not parts:
        return [(0.0, max(1.0, float(span or 11.0)), text or "一段动画")]
    step = max(1.0, float(span or 11.0)) / len(parts)
    return [
        (round(index * step, 2), round((index + 1) * step, 2), part)
        for index, part in enumerate(parts)
    ]


def _workers() -> int:
    """并行渲染用几个 worker。核多就多开，最多 6 个（再多人机都卡）。"""
    try:
        cores = os.cpu_count() or 4
    except Exception:  # noqa: BLE001
        cores = 4
    return max(2, min(6, cores // 2))


def _encode_frames(job_id: str, project: Path, fps: int, audio: str = "") -> str:
    """把 out/frames/*.jpg 编成 mp4（顺带混音）。"""
    ffmpeg = _which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("没有 ffmpeg，无法编码")

    out = project / "out" / "video.mp4"
    has_audio = bool(audio) and Path(audio).is_file()
    # ffmpeg 的选项绑定「下一个输入/输出」：所有输入写在一起，编码参数放后面。
    # 以前把 -c:v libx264 夹在两个 -i 之间，它被当成第二个输入的解码器，
    # 于是带配乐的任务必崩：Unknown decoder 'libx264' + Decoder not found。
    cmd = [
        ffmpeg, "-y", "-loglevel", "error",
        "-framerate", str(fps),
        "-i", "out/frames/f%05d.jpg",
    ]
    if has_audio:
        cmd += ["-i", audio]
    cmd += [
        # 编码参数：原来 medium/crf18 又慢又大（69s 视频 37MB，约 4.4Mbps，
        # 浏览器打开要等好几秒）。实测同一支片子：
        #   medium/crf18 → 37MB
        #   veryfast/crf23 → 25MB，5.6 秒编完
        #   veryfast/crf26 → 17MB（降 54%，画质损失很小）
        # 这是本地预览用的成片，不是交付母版，取 crf26。
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "26",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
    ]
    if has_audio:
        cmd += ["-map", "0:v:0", "-map", "1:a:0",
                "-c:a", "aac", "-b:a", "192k", "-shortest"]
    cmd.append("out/video.mp4")

    _touch(job_id, STAGE_ENCODE, progress=0.98, note="编码视频")
    completed = subprocess.run(cmd, cwd=str(project), capture_output=True,
                               text=True, timeout=1800, env=_job_env(project))
    if completed.returncode != 0:
        raise RuntimeError(f"编码失败：{(completed.stderr or '')[-400:]}")
    if not out.exists():
        raise RuntimeError("编码结束但没找到 out/video.mp4")
    return str(out)


def _segment_seconds(fps: int) -> float:
    """每段最多 180 帧（12fps=15s / 24fps=7.5s），单段渲染约 1.5~3 分钟。"""
    return max(4.0, 180.0 / max(1, fps))


def _render_segmented(job_id: str, project: Path, duration: float, fps: int,
                      fast: bool = False) -> str:
    """把长片切成若干段，每段用 render.mjs --clip 单进程渲染，再 ffmpeg concat。"""
    node = _which("node")
    if not node:
        raise RuntimeError("没有 node，无法渲染")
    chrome = _find_chrome()

    span = _segment_seconds(fps)
    count = max(1, int(math.ceil(duration / span)))
    segments_dir = project / "out" / "segments"
    if segments_dir.exists():
        shutil.rmtree(segments_dir, ignore_errors=True)
    segments_dir.mkdir(parents=True, exist_ok=True)

    size = ["--w=1280", "--h=720"] if fast else []
    total_frames = max(1, int(duration * fps))
    rendered_frames = 0

    for index in range(count):
        begin = index * span
        end = min(duration, (index + 1) * span)
        target = segments_dir / f"seg{index:02d}.mp4"
        cmd = [node, "render.mjs", "--clip", f"--out={target}",
               f"--range={begin:.2f}:{end:.2f}", f"--fps={fps}", *size]
        if chrome:
            cmd.append(f"--chrome={chrome}")
        logger.info("分段渲染 %d/%d：%.1f~%.1f 秒", index + 1, count, begin, end)
        _touch(job_id, STAGE_RENDER, progress=round(rendered_frames / total_frames, 3),
               note=f"分段渲染 {index + 1}/{count}（{begin:.0f}~{end:.0f}s）")
        timeout = _render_timeout(end - begin, fps)
        code, output = _render_once(job_id, project, cmd, timeout)
        if code != 0 or not target.exists():
            try:
                (project / "out" / f"segment-{index}.log").write_text(
                    output or "", encoding="utf-8")
            except Exception:  # noqa: BLE001
                pass
            raise RuntimeError(
                f"第 {index + 1} 段渲染失败（退出码 {code}）：{(output or '')[-300:]}")
        rendered_frames += max(1, int((end - begin) * fps))

    video = project / "out" / "video.mp4"
    parts = sorted(segments_dir.glob("seg*.mp4"))
    if len(parts) == 1:
        shutil.copyfile(parts[0], video)
    else:
        listing = project / "out" / "segments.txt"
        listing.write_text(
            "\n".join(f"file '{item.as_posix()}'" for item in parts) + "\n",
            encoding="utf-8",
        )
        ffmpeg = _which("ffmpeg") or "ffmpeg"
        completed = subprocess.run(
            [ffmpeg, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
             "-i", str(listing), "-c", "copy", "-movflags", "+faststart", str(video)],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            env=_job_env(project), timeout=300,
        )
        if completed.returncode != 0 or not video.exists():
            raise RuntimeError(f"分段拼接失败：{(completed.stdout or '')[-300:]}{(completed.stderr or '')[-300:]}")
    logger.info("分段渲染完成：%s（%d 段）", video, len(parts))
    return str(video)


def _render_parallel(job_id: str, project: Path, duration: float, fps: int,
                     audio: str = "", fast: bool = False) -> str:
    """长片子：把时间轴切成几片，**起多个 render.mjs 进程**同时渲。

    注意 --workers 参数没用：多个 worker 共享同一个浏览器进程，
    JS/Cairo 是单线程的，实测没有提速。真正的并行要靠多进程。
    """
    node = _which("node")
    if not node:
        raise RuntimeError("没有 node，无法渲染")
    chrome = _find_chrome()

    # 每个进程约吃 500MB 内存，别开太多
    try:
        cores = os.cpu_count() or 4
    except Exception:  # noqa: BLE001
        cores = 4
    shards = max(1, min(4, cores // 3))
    span = duration / shards

    timeout = _render_timeout(duration / shards, fps) * 2
    processes = []
    outputs: dict[int, list[str]] = {}

    for index in range(shards):
        begin = index * span
        end = duration if index == shards - 1 else (index + 1) * span
        cmd = [node, "render.mjs", "--frames", "--workers=1",
               f"--range={begin:.2f}:{end:.2f}", f"--fps={fps}"]
        if fast:
            cmd += ["--w=1280", "--h=720"]
        if chrome:
            cmd.append(f"--chrome={chrome}")
        logger.info("分片 %d/%d：%.1f~%.1f 秒", index + 1, shards, begin, end)
        processes.append(subprocess.Popen(
            cmd, cwd=str(project), stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, encoding="utf-8",
            errors="replace", env=_job_env(project),
        ))
        outputs[index] = []

    import re as _re
    deadline = time.time() + timeout
    finished: dict[int, int] = {}

    while any(p.poll() is None for p in processes):
        for index, proc in enumerate(processes):
            if proc.poll() is not None and index not in finished:
                finished[index] = proc.returncode or 0
        total_done = _count_frames(project)
        total_frames = max(1, int(duration * fps))
        _touch(job_id, STAGE_RENDER,
               progress=round(min(0.97, total_done / total_frames), 3),
               note=f"渲染 {total_done}/{total_frames} 帧（{shards} 个进程）")
        if time.time() > deadline:
            for proc in processes:
                if proc.poll() is None:
                    _kill_tree(proc.pid)
            raise RuntimeError(f"渲染超时（{timeout}s）：把时长改短一些再试")
        time.sleep(3)

    for index, proc in enumerate(processes):
        try:
            tail, _ = proc.communicate(timeout=60)
        except Exception:  # noqa: BLE001
            tail = ""
        code = proc.returncode or 0
        if code != 0:
            try:
                (project / "out" / f"render-{index}.log").write_text(tail or "", encoding="utf-8")
            except Exception:  # noqa: BLE001
                pass
            raise RuntimeError(f"分片 {index} 渲染失败（退出码 {code}）：{(tail or '')[-300:]}")

    return _encode_frames(job_id, project, fps, audio)


def _count_frames(project: Path) -> int:
    folder = project / "out" / "frames"
    if not folder.exists():
        return 0
    return sum(1 for item in folder.glob("f*.jpg") if item.stat().st_size > 1000)
