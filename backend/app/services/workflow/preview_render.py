"""环节预览的**真实画面**：用 ClaudeAnimationBase（p5.js + p5.brush）把环节产物渲成 PNG。

以前 ``artifacts.py`` 只画 SVG 示意图（色块 + 文字），用户看到的「设计稿/分镜」其实
不是片子的画面。这里把同一份环节数据交给上游引擎真渲：

* 设计环节 → 每个角色一张「角色卡实拍」（Clawd 手绘形象 + 配色/帽子/道具），
  再拼成一张设计稿；
* 分镜环节 → 每句一张真实画面（背景 set + 出镜角色 + 镜头），拼成胶片条。

设计要点：

* **失败必须降级**：没有 node/chrome、渲染超时、页面报错，一律返回 ``[]``，
  调用方（``artifacts.render_stage_preview``）照旧出 SVG 示意图，流程不受影响；
* **工作区复用**：``<data>/animation/_preview/`` 放一份模板副本 + node_modules，
  第一次渲完就一直用，不必每个环节都 ``npm install``（那要几分钟）；
* **串行**：预览是审核用的，不值得为它抢渲染槽；一把锁保证同一时刻只有一个
  渲染进程，避免多个 chrome 互相打死。
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any, Optional

from core.config import get_settings

logger = logging.getLogger(__name__)

#: 一次预览最多渲几张（审核看得清就够，不是成片）
MAX_FRAMES = 4

#: 单帧超时（秒）：实测 1080p 水彩约 1–3s/帧，冷启动（起 chrome）另算
_FRAME_TIMEOUT = 180

#: 同一时刻只允许一个预览渲染进程
_LOCK = threading.Lock()

#: 工作区是否已经准备好（模板 + node_modules）
_READY: dict[str, bool] = {}

#: 预览场景脚本文件名（写进工作区 src/scenes/）
_SCENE_FILE = "preview.js"


def _workspace() -> Path:
    """预览工作区：模板副本 + node_modules，跨调用复用。

    和动画任务的 jobs_dir 放一起（同一个 data 根），这样能直接借用任务目录里
    已经装好的 node_modules，不必自己 npm install。
    """
    from skills.work.animation import engine as animation_engine

    return animation_engine.jobs_dir() / "_preview"


def _template_dir() -> Path:
    from skills.work.animation import engine as animation_engine

    return animation_engine.skill_dir() / "template"


def available() -> bool:
    """这台机器能不能渲真实预览（node + chrome + 模板）。"""
    try:
        from skills.work.animation import engine as animation_engine

        caps = animation_engine.capabilities()
        return bool(caps.get("renderer") != "fake" and caps.get("available"))
    except Exception:  # noqa: BLE001 - 探测失败就当不可用
        return False


def _prepare(workspace: Path) -> Optional[dict]:
    """准备好工作区（模板 + node_modules），返回渲染要用的工具路径。"""
    from skills.work.animation import engine as animation_engine

    template = _template_dir()
    if not (template / "render.mjs").is_file():
        logger.warning("预览：模板不存在 %s", template)
        return None
    node = animation_engine._which("node")
    chrome = animation_engine._find_chrome()
    if not node or not chrome:
        logger.info("预览：缺 node/chrome，跳过真实渲染")
        return None

    key = str(workspace)
    if not _READY.get(key):
        workspace.mkdir(parents=True, exist_ok=True)
        # 模板文件按需覆盖（不动 node_modules）
        for item in template.iterdir():
            if item.name in ("node_modules", "out"):
                continue
            target = workspace / item.name
            if item.is_dir():
                shutil.copytree(item, target, dirs_exist_ok=True)
            elif not target.exists() or item.stat().st_mtime > target.stat().st_mtime:
                shutil.copy2(item, target)
        # node_modules：能从旧任务目录借就借（省几分钟 npm install）
        modules = workspace / "node_modules"
        if not modules.exists() or not any(modules.iterdir()):
            if not _borrow_node_modules(modules):
                _READY[key] = False
                logger.info("预览：没有可复用的 node_modules，跳过真实渲染")
                return None
        _READY[key] = True
    return {"node": node, "chrome": chrome, "workspace": workspace}


def _borrow_node_modules(target: Path) -> bool:
    """从已有动画任务里复制一份 node_modules（比 npm install 快得多）。"""
    try:
        from skills.work.animation import engine as animation_engine

        for job in animation_engine.list_jobs(limit=8):
            folder = Path(str(job.get("dir") or ""))
            modules = folder / "project" / "node_modules"
            if modules.is_dir() and any(modules.iterdir()):
                logger.info("预览：复用 %s 的 node_modules", job.get("id"))
                shutil.copytree(modules, target, dirs_exist_ok=True)
                return True
    except Exception:  # noqa: BLE001
        logger.exception("预览：复用 node_modules 失败")
    return False


# ---------------------------------------------------------------------------
# 场景脚本：把环节数据变成 p5 场景
# ---------------------------------------------------------------------------
#: 预览场景脚本：按 JSON 描述渲一帧（每个 frame 一个 shot）
_SCENE_JS = r"""
// preview.js —— 工作流环节预览（由 preview_render.py 生成，勿手改）
(() => {
  const SPEC = __SPEC__;
  const CAST = SPEC.cast || [];

  function castByKey(key) { return CAST.find(c => c.key === key) || null; }
  function castByName(name) {
    if (!name) return null;
    return CAST.find(c => c.name === name)
        || CAST.find(c => String(c.name || '').indexOf(String(name)) >= 0) || null;
  }
  function castPick(gender) {
    if (!CAST.length) return null;
    if (gender) {
      const hit = CAST.find(c => c.gender === (gender === 'female' ? 'f' : 'm'));
      if (hit) return hit;
    }
    return CAST[0];
  }

  function necktieProp(u, sw) {
    paint([[-1.6 * u, -3.9 * u], [0, -3.1 * u], [-.5 * u, -2.4 * u]], { wash: PAL.cream, ink: PAL.ink, sw: sw * .5 });
    paint([[1.6 * u, -3.9 * u], [0, -3.1 * u], [.5 * u, -2.4 * u]], { wash: PAL.cream, ink: PAL.ink, sw: sw * .5 });
    paint([[-.35 * u, -3.4 * u], [.35 * u, -3.4 * u], [.45 * u, -2.3 * u], [0, -1.8 * u], [-.45 * u, -2.3 * u]], { wash: '#34488A', ink: PAL.ink, sw: sw * .55 });
  }
  function bladeProp(u, sw) {
    paint([[-4.9 * u, -1.4 * u], [-2.1 * u, -10.2 * u], [-1.4 * u, -9.9 * u], [-4.2 * u, -1.1 * u]],
          { wash: PAL.cream, fill: '#B9C4CF', fillOp: 120, ink: PAL.ink, sw: sw * .55 });
    paint([[-4.7 * u, -1.7 * u], [-4.3 * u, -1.0 * u], [-4.0 * u, -1.7 * u]], { wash: PAL.ochre, ink: PAL.ink, sw: sw * .4 });
  }
  function castFigure(c, x, y, u, o = {}) {
    if (!c || !c.look) return false;
    const opts = Object.assign({ view: 'front' }, o);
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

  // 背景：按 set 名字挑一套配色/构图（水彩 wash + fill）
  const SETS = {
    station: { sky: PAL.sky, ground: PAL.sap, far: PAL.indigo },
    night:   { sky: PAL.night, ground: '#2A3358', far: PAL.violet },
    window:  { sky: '#22304A', ground: '#1A2436', far: PAL.teal },
    sea:     { sky: PAL.sky, ground: PAL.teal, far: PAL.indigo },
    city:    { sky: '#2C3550', ground: '#3A4058', far: PAL.ochre },
    room:    { sky: PAL.cream, ground: PAL.ochre, far: PAL.clay },
    meadow:  { sky: PAL.sky, ground: PAL.sap, far: PAL.teal },
    mountain:{ sky: PAL.sky, ground: PAL.sap, far: PAL.indigo },
  };
  function pickSet(name) {
    const text = String(name || '');
    // 注意「月台」里的「月」不是夜景：先认站台，再认夜/星/月亮
    if (/站|台|铁|车|站牌/.test(text)) return SETS.station;
    if (/窗|车厢/.test(text)) return SETS.window;
    if (/夜|星|月亮|月色|黄昏|傍晚/.test(text)) return SETS.night;
    if (/海|湖|水|河/.test(text)) return SETS.sea;
    if (/城|街|楼|巷/.test(text)) return SETS.city;
    if (/屋|室|房|厅|内/.test(text)) return SETS.room;
    if (/山/.test(text)) return SETS.mountain;
    if (/草|花|原|野/.test(text)) return SETS.meadow;
    return SETS.station;
  }

  // 角色卡的情绪：让脸有表情，审的是造型不是表情，但空脸看起来像没画完
  const FEELS = ['happy', 'hopeful', 'proud', 'shy', 'excited', 'cool'];

  // 场景特征：光有配色看不出是车站/车厢，加几笔特征物（水彩，不写实）
  function setProps(kind, t) {
    if (kind === 'station') {
      // 站台边缘 + 铁轨 + 灯柱
      paint(rectPts(-100, 800, W + 200, 26), { wash: PAL.cream, ink: PAL.ink, sw: .9 });
      for (let i = 0; i < 26; i++) {
        boilSeed('rail' + i);
        paint(rectPts(-40 + i * 80, 890, 46, 12), { wash: '#8A8378', ink: null });
      }
      inkLine([[0, 850], [W, 850]], 3.2, '#6E6A62', 'ink', 0);
      inkLine([[0, 902], [W, 902]], 3.2, '#6E6A62', 'ink', 0);
      for (const x of [300, 1620]) {
        boilSeed('lamp' + x);
        inkLine([[x, 800], [x, 470]], 2.6, PAL.ink, 'ink', 0);
        paint(ellPts(x, 452, 30, 17, 14), { wash: PAL.ochre, ink: PAL.ink, sw: 1.1 });
        // 灯光：加光晕而不是涂黄（p5.brush 混色会把黄叠蓝变绿）
        glow(x, 460, 130, PAL.ochre, 60);
      }
    } else if (kind === 'window') {
      paint(rectPts(120, 180, W - 240, H - 420), { fill: '#0E151D', fillOp: 120, bleed: .1, ink: PAL.ink, sw: 2 });
      for (let i = 0; i < 14; i++) {
        boilSeed('rain' + i);
        inkLine([[hash(i) * W, 200 + hash(i + 7) * 500], [hash(i) * W - 30, 320 + hash(i + 7) * 500]],
                1.6, '#9DB4C8', 'ink', .3);
      }
    } else if (kind === 'night') {
      for (let i = 0; i < 22; i++) {
        boilSeed('nstar' + i);
        paint(starPts(hash(i) * W, 60 + hash(i + 30) * 420, 2.5 + hash(i + 60) * 5, .45, 5),
              { wash: PAL.cream, ink: null });
      }
      paint(ellPts(1560, 210, 90, 90, 24), { wash: PAL.cream, ink: null });
    } else if (kind === 'city') {
      for (let i = 0; i < 9; i++) {
        boilSeed('bld' + i);
        const bw = 90 + hash(i + 5) * 130, bh = 180 + hash(i + 11) * 380;
        paint(rectPts(i * 220 - 40, 860 - bh, bw, bh), { wash: '#3A4058', ink: PAL.ink, sw: 1.1 });
      }
    }
  }

  function paintScene(frame, t, lt) {
    // frame.night：整片是星空夜景时用深蓝夜空，别把夜景画成白天
    const palette = frame.night
      ? { sky: PAL.night, ground: '#2A3358', far: PAL.violet }
      : pickSet(frame.set);
    // 角色卡预览（单角色、无歌词）用近景，看清造型；分镜用中景，看清站位
    const portrait = !!frame.portrait;
    const zoom = portrait ? 1.35 : 1;
    camBegin(960 + 10 * Math.sin(lt * .5), 560, zoom + .012 * lt);
    paint(rectPts(-200, -200, W + 400, H + 400), { wash: palette.sky, ink: null });
    // 远景：两层水彩 fill，越远越淡
    paint([[0, 740], [420, 500 + hash(3) * 80], [900, 690], [1400, 490], [1920, 720],
           [1920, 1080], [0, 1080]],
          { fill: palette.far, fillOp: 80, bleed: .2, tex: .6, ink: null });
    paint(rectPts(-100, 850, W + 200, 400), { wash: palette.ground, ink: PAL.ink, sw: 1.1 });
    setProps(frame.kind || 'station', t);
    // 夜景额外：月亮 + 满天星（背景锁要求「星空常驻」）
    if (frame.night) {
      boilSeed('moon');
      glow(1560, 200, 190, PAL.cream, 70);
      paint(ellPts(1560, 200, 78, 78, 26), { wash: PAL.cream, ink: null });
      for (let i = 0; i < 26; i++) {
        boilSeed('night' + i);
        paint(starPts(hash(i + 3) * W, 50 + hash(i + 21) * 480, 2.5 + hash(i + 44) * 5, .45, 5),
              { wash: PAL.cream, ink: null });
      }
    }
    // 角色：按分镜 cast 站位（左/中/右）
    const names = (frame.cast || []).filter(Boolean).slice(0, 3);
    const spots = names.length <= 1 ? [0.5] : names.length === 2 ? [0.38, 0.64] : [0.3, 0.5, 0.7];
    const size = portrait ? 28 : 26;
    names.forEach((name, index) => {
      const c = castByName(name) || castPick(index === 0 ? 'female' : '');
      if (!c) return;
      boilSeed('cast' + index);
      const mood = feel(FEELS[index % FEELS.length], t);
      // 夜戏：角色背后加一层暖光，免得深蓝底上人物发黑看不清
      if (frame.night) glow(W * spots[index], 800, portrait ? 300 : 240, PAL.ochre, 46);
      castFigure(c, W * spots[index], 880, index === 0 ? size : size * .88,
                 { ...mood,
                   view: portrait ? 'front' : (index === 0 ? 'q' : 'front'),
                   lookX: portrait ? 0 : (index === 0 ? .2 : -.3) });
    });
    // 星点/花瓣：给画面一点活气
    for (let i = 0; i < 10; i++) {
      boilSeed('dot' + i);
      paint(starPts(hash(i) * W, 70 + hash(i + 40) * 300, 3 + hash(i + 90) * 4, .45, 5),
            { wash: PAL.cream, ink: null });
    }
    camEnd();
  }

  const frames = SPEC.frames || [];
  const shotsList = frames.map((frame, index) => [index * SPEC.step, (t, lt) => paintScene(frame, t, lt)]);
  shots(shotsList.length ? shotsList : [[0, () => {}]]);
})();
"""


def _js(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def _cast_from_data(data: dict) -> list[dict]:
    """环节数据里的 cast → 渲染器认识的角色卡（缺字段就补默认）。"""
    palette = ("#D97757", "#EE9AAE", "#8FBF9F", "#B9A6D9", "#D9A85C", "#8FB2D8")
    items: list[dict] = []
    for index, item in enumerate(data.get("cast") or []):
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        look = item.get("look") if isinstance(item.get("look"), dict) else {}
        color = str(look.get("color") or look.get("col") or "").strip()
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
            color = palette[index % len(palette)]
        props = item.get("props") if isinstance(item.get("props"), list) else []
        prop_text = " ".join(str(p) for p in props) + str(item.get("motif_carrier") or "")
        prop = ""
        if any(word in prop_text for word in ("花", "发间")):
            prop = "flower"
        elif any(word in prop_text for word in ("刀", "剑")):
            prop = "blade"
        elif any(word in prop_text for word in ("领带", "西装")):
            prop = "tie"
        items.append({
            "key": f"c{index}",
            "name": name,
            "gender": "f" if str(item.get("role") or "").find("女") >= 0 else "",
            "look": {"col": color, "dk": color, "lt": color},
            "flower": prop == "flower",
            "prop": prop,
        })
    return items


#: set 名字 → 场景类型（JS 里的 setProps 按它画特征物）
_KINDS = (
    (("站", "台", "铁", "站牌"), "station"),
    (("窗", "车厢"), "window"),
    (("夜", "星", "月亮", "月色", "黄昏", "傍晚"), "night"),
    (("城", "街", "楼", "巷"), "city"),
    (("海", "湖", "水", "河"), "sea"),
    (("屋", "室", "房", "厅"), "room"),
    (("山",), "mountain"),
    (("草", "花", "原", "野"), "meadow"),
)


def _scene_kind(name: str) -> str:
    """set 名字 → 场景类型（和 JS 的 pickSet 保持一致，顺序也一致）。"""
    text = str(name or "")
    for words, kind in _KINDS:
        if any(word in text for word in words):
            return kind
    return "station"


def _night_hint(data: dict, set_name: str) -> bool:
    """这个环节是不是夜景（决定用深蓝天空还是白天）。

    设计环节会把「深蓝夜空 / 星空常驻 / 月亮 / 夜」写进 world、background_lock
    或 set 描述里；只看 set 名字会漏掉（「小镇火车站月台」本身不含「夜」）。
    """
    lock = data.get("background_lock") if isinstance(data.get("background_lock"), dict) else {}
    parts = [
        str(data.get("world") or ""),
        str(data.get("style") or ""),
        str(lock.get("palette") or ""),
        " ".join(str(x) for x in (lock.get("invariant") or [])),
        " ".join(str(x) for x in (lock.get("set") or "")),
        set_name,
    ]
    for item in data.get("sets") or []:
        if isinstance(item, dict):
            parts.append(str(item.get("name") or ""))
            parts.append(str(item.get("description") or ""))
    text = " ".join(parts)
    return any(word in text for word in ("夜", "星空", "月亮", "月色", "星常驻", "黄昏", "傍晚"))


def _frames_from_data(data: dict, title: str) -> list[dict]:
    """环节数据 → 要渲的帧（设计环节渲角色卡，分镜环节渲逐句画面）。"""
    frames: list[dict] = []
    rows = data.get("rows") or data.get("shots") or data.get("keyframes")
    if isinstance(rows, list) and rows:
        for row in rows[:MAX_FRAMES]:
            if not isinstance(row, dict):
                continue
            set_name = str(row.get("set") or data.get("world") or title)
            frames.append({
                "set": set_name,
                "kind": _scene_kind(set_name),
                # 夜景：分镜自己写了「夜」或整片的背景锁是星空
                "night": _scene_kind(set_name) == "night" or _night_hint(data, set_name),
                "cast": [str(n) for n in (row.get("cast") or row.get("characters") or [])
                         if str(n).strip()][:3],
                "lyric": str(row.get("lyric") or row.get("event") or "")[:40],
            })
    if frames:
        return frames
    # 设计环节：每个角色一帧（单人近景，最容易看清造型）
    cast = _cast_from_data(data)
    first_set = (data.get("sets") or [{}])[0]
    design_set = str(data.get("world") or (
        first_set.get("name") if isinstance(first_set, dict) else "") or title)
    for item in cast[:MAX_FRAMES]:
        frames.append({
            "set": design_set,
            "kind": _scene_kind(design_set),
            # 整片是星空夜景（背景锁写了）就用夜空配色，别画成白天
            "night": _night_hint(data, design_set),
            "cast": [item["name"]],
            "portrait": True,
        })
    if not frames and data.get("sets"):
        # 只有场景：渲一张空场景
        for item in (data.get("sets") or [])[:MAX_FRAMES]:
            name = str((item or {}).get("name") or title) if isinstance(item, dict) else title
            frames.append({"set": name, "cast": []})
    return frames


def render_preview(
    flow_id: str,
    stage_key: str,
    title: str,
    data: dict,
    *,
    folder: Path,
) -> list[dict]:
    """把环节产物渲成真实 PNG（每个环节最多 ``MAX_FRAMES`` 张）。

    返回 ``[{"kind": "image", "label": ..., "name": ..., "url": ...}]``；
    渲不出来返回 ``[]``（调用方回退 SVG 示意图）。
    """
    if not isinstance(data, dict) or not data:
        return []
    if not available():
        return []

    frames = _frames_from_data(data, title)
    if not frames:
        return []

    workspace = _workspace()
    tools = _prepare(workspace)
    if not tools:
        return []

    cast = _cast_from_data(data)
    if not cast:
        # 分镜行里只有名字：也补上角色卡，至少画出配色不同的人
        names: list[str] = []
        for frame in frames:
            for name in frame.get("cast") or []:
                if name not in names:
                    names.append(name)
        cast = _cast_from_data({"cast": [{"name": n} for n in names]})

    spec = {
        "step": 1.0,
        "cast": cast,
        "frames": frames,
    }
    scene_path = workspace / "src" / "scenes" / _SCENE_FILE
    scene_path.parent.mkdir(parents=True, exist_ok=True)
    scene_path.write_text(
        _SCENE_JS.replace("__SPEC__", _js(spec)), encoding="utf-8")

    # studio.html 指到预览场景（重复调用不会重复插）
    if not _rewrite_studio(workspace / "studio.html"):
        logger.warning("预览：studio.html 改写失败")
        return []

    out_dir = workspace / "out" / "preview"
    shutil.rmtree(out_dir, ignore_errors=True)
    times = ",".join(f"{index * spec['step']:.2f}" for index in range(len(frames)))

    cmd = [
        tools["node"], "render.mjs",
        f"--stills={times}",
        "--out=out/preview",
        f"--chrome={tools['chrome']}",
    ]
    with _LOCK:
        try:
            completed = subprocess.run(
                cmd, cwd=str(workspace), capture_output=True, text=True,
                timeout=_FRAME_TIMEOUT * max(1, len(frames)),
                encoding="utf-8", errors="replace",
            )
        except subprocess.TimeoutExpired:
            logger.warning("预览：渲染超时（%s）", flow_id)
            return []
        except Exception:  # noqa: BLE001
            logger.exception("预览：渲染进程失败（%s）", flow_id)
            return []

    if completed.returncode != 0:
        logger.info("预览：渲染失败 rc=%s %s", completed.returncode,
                    (completed.stderr or "")[-300:])
        return []

    # 复制到流程目录，由 /api/workflow/{id}/artifact 提供
    safe_key = re.sub(r"[^0-9a-zA-Z_-]", "", stage_key or "stage")
    folder.mkdir(parents=True, exist_ok=True)
    artifacts: list[dict] = []
    produced = sorted(out_dir.glob("t*.png")) if out_dir.is_dir() else []
    for index, source in enumerate(produced[:MAX_FRAMES]):
        name = f"{flow_id}_{safe_key}_real{index}.png"
        try:
            shutil.copyfile(source, folder / name)
        except Exception:  # noqa: BLE001
            continue
        label = str(title or safe_key)[:20]
        if index < len(frames):
            frame = frames[index]
            cast_text = "、".join(frame.get("cast") or [])
            if cast_text:
                label = f"{title} · {cast_text}"[:28]
        artifacts.append({
            "kind": "image",
            "label": label,
            "name": name,
            "url": f"/api/workflow/{flow_id}/artifact/{name}",
        })
    return artifacts


def _rewrite_studio(path: Path) -> bool:
    """把 studio.html 的场景引用换成 preview.js。"""
    try:
        html = path.read_text(encoding="utf-8")
    except OSError:
        return False
    pattern = re.compile(r'<script src="src/scenes/[^"]+"></script>')
    tag = f'<script src="src/scenes/{_SCENE_FILE}"></script>'
    if _SCENE_FILE in html:
        return True
    if pattern.search(html):
        html = pattern.sub(tag, html, count=1)
    elif "</body>" in html:
        html = html.replace("</body>", f"  {tag}\n</body>", 1)
    else:
        return False
    try:
        path.write_text(html, encoding="utf-8")
    except OSError:
        return False
    return _SCENE_FILE in html


__all__ = ["available", "render_preview"]
