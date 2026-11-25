"""剧情 MV 渲染层：把「分镜」画成水墨插画风（工作模式专用）。

和 ``scene_gen`` 的区别：
* ``scene_gen`` 是氛围镜头（车站/雨/山/海按关键词轮换），一句歌词一个背景；
* 本模块是**叙事分镜**：火车进站/离站、角色剪影、车窗、电视、鱼、花、星星，
  按事件而不是按关键词画，字幕支持「经理 → 锦鲤」的划改效果。

产物和 ``scene_gen`` 一样是 ``project/src/scenes/generated.js``：里面按
``timeline.js`` 的 ``shots()`` 注册每个镜头，渲染器（render.mjs）不用改。

当前版本（v1）覆盖四类镜头：

* ``station_depart``：小镇车站，火车出站，站台女主剪影 + 发间小花
* ``window``：夜车窗，雨丝，玻璃里的倒影
* ``tv``：电视屏里游动的鱼，字幕「经理」划线改成「锦鲤」
* ``stars``：鱼跃出画面化作星星，收在星空 + 小花星座

写实人物/真实表演做不到，这是插画剪影风格。
"""

from __future__ import annotations

import json
import re
from pathlib import Path

#: 镜头顺序（v1 固定四段，按歌词时间轴等分）
_BEATS = ("station_depart", "window", "tv", "stars")

#: 分镜 → 画面元素（写进 STORYBOARD 和 JS，方便以后扩展）
_ELEMENTS = {
    "station_depart": {"train": "leave", "char": "female", "flower": True},
    "window": {"rain": True, "char": "female", "flower": "reflection"},
    "tv": {"fish": True, "caption": {"from": "经理", "to": "锦鲤"}},
    "stars": {"fish": "leap", "flower": "star"},
}

_JS = r"""
// story generated.js —— 剧情 MV（水墨插画剪影），由 story_gen.py 生成，请勿手改

// 图片分镜：用 data URI 直接喂给 overlay 的 2D 层
// （p5 的 WEBGL 画布 + file:// 加载图片在无头 Chrome 里不可靠）
(() => {
  const STYLE = "ink";
  const PIXEL = false;

  // 无头 Chrome 里 'sans-serif' 可能没有中文字形，显式给 CJK 字体回退
  const FONT = 'Microsoft YaHei, SimHei, PingFang SC, Noto Sans SC, sans-serif';

  const P = {
    deep: '#141c26', bg1: '#1b2836', bg2: '#2b3d50', ink: '#e8f1f8',
    line: '#9db4c8', dim: '#6b8199', lamp: '#e7c27d', red: '#cf6a60',
    glass: '#0e151d'
  };

  const CAST = __CAST__;
__CAST_JS__

  const SCENES = __SCENES__;
  const BPM = __BPM__;
  const BEAT = BPM > 0 ? 60 / BPM : 0;
  const IMAGE_DATA = __IMAGES__;
  const IMG_OBJS = [];
  IMAGE_DATA.forEach((uri, index) => {
    const im = new Image();
    im.src = uri;
    IMG_OBJS[index] = im;
  });

  // 用户图片分镜：画面在 overlayHook（2D 层）里画，这里只铺底色
  function imageShot(S, t, lt, dur) {
    bgGrad(P.deep, '#0d141c');
    grain(10);
  }

  // ---------- 通用小件 ----------
  function bgGrad(top, bottom) {
    noStroke();
    for (let y = 0; y < H; y += 6) {
      const k = y / H;
      fill(lerpColor(color(top), color(bottom), k));
      rect(0, y, W, 7);
    }
  }

  function grain(alpha) {
    noStroke();
    for (let i = 0; i < 260; i++) {
      const x = (i * 7919 + 13) % W;
      const y = (i * 104729 + 7) % H;
      fill(255, 255, 255, alpha);
      rect(x, y, 1.6, 1.6);
    }
  }

  // 女主/男主剪影：头 + 肩 + 发间小花
  function figure(x, baseY, h, female, flower) {
    noStroke();
    fill(P.deep);
    const headR = h * 0.11;
    ellipse(x, baseY - h * 0.82, headR * 2, headR * 2.1);
    fill(P.deep);
    beginShape();
    vertex(x - h * 0.17, baseY);
    vertex(x - h * 0.13, baseY - h * 0.55);
    vertex(x, baseY - h * 0.66);
    vertex(x + h * 0.13, baseY - h * 0.55);
    vertex(x + h * 0.17, baseY);
    endShape(CLOSE);
    if (female) {
      // 长发
      fill(P.deep);
      rect(x - headR * 1.05, baseY - h * 0.84, headR * 2.1, h * 0.22, headR, headR, 0, 0);
    }
    if (flower) {
      fill(P.red);
      const fx = x + headR * 0.55, fy = baseY - h * 0.94;
      for (let k = 0; k < 5; k++) {
        const a = (k / 5) * TWO_PI;
        ellipse(fx + cos(a) * headR * 0.42, fy + sin(a) * headR * 0.42, headR * 0.55, headR * 0.55);
      }
      fill('#f3d9a8');
      ellipse(fx, fy, headR * 0.4, headR * 0.4);
    }
  }

  // 火车侧视：位置 x，车窗一排
  function train(x, y, w, h, lit) {
    noStroke();
    fill('#202b38');
    rect(x, y, w, h, h * 0.10);
    fill('#2b3b4d');
    rect(x + w * 0.03, y + h * 0.10, w * 0.94, h * 0.34, h * 0.06);
    // 车窗
    const n = 6;
    for (let i = 0; i < n; i++) {
      const wx = x + w * (0.06 + i * 0.15);
      fill(lit ? P.lamp : '#16202b');
      rect(wx, y + h * 0.18, w * 0.105, h * 0.20, 4);
    }
    // 车门
    fill('#18222d');
    rect(x + w * 0.80, y + h * 0.16, w * 0.09, h * 0.62, 4);
    // 车底
    fill('#0f171f');
    rect(x + w * 0.02, y + h * 0.86, w * 0.96, h * 0.10, 4);
  }

  function rails(y) {
    stroke(P.dim); strokeWeight(3);
    line(0, y, W, y);
    line(0, y + 26, W, y + 26);
    strokeWeight(2);
    for (let x = -40; x < W + 40; x += 64) {
      line(x, y, x + 34, y + 26);
    }
  }

  function station(S, t, lt, dur) {
    const k = lt / dur;
    bgGrad(P.bg1, P.bg2);
    // 远山
    noStroke(); fill('#22303f');
    beginShape();
    vertex(0, H * 0.52);
    for (let x = 0; x <= W; x += W / 8) {
      vertex(x, H * 0.50 - 40 * sin(x / W * PI * 1.3));
    }
    vertex(W, H * 0.62); vertex(0, H * 0.62);
    endShape(CLOSE);

    // 站台地面 + 轨
    fill('#2a3747');
    rect(0, H * 0.60, W, H * 0.40);
    fill('#33445a');
    rect(0, H * 0.60, W, 10);
    rails(H * 0.74);

    // 站台顶棚与灯柱
    fill('#1d2937');
    rect(0, H * 0.10, W, H * 0.06);
    for (let i = 0; i < 4; i++) {
      const px = W * (0.14 + i * 0.24);
      fill('#1a2532');
      rect(px, H * 0.14, 8, H * 0.42);
      fill(P.lamp); noStroke();
      ellipse(px + 4, H * 0.17, 26, 26);
      fill(231, 194, 125, 26);
      ellipse(px + 4, H * 0.20, 160, 90);
    }

    // 火车：开头出场、结尾进站
    const tw = W * 0.86, th = H * 0.34;
    const tx = S.train === 'arrive'
      ? -tw + (W * 0.05 + tw) * k
      : W * 0.05 - tw * k;
    train(tx, H * 0.40, tw, th, true);
    // 车头灯（离站时车尾灯）
    noStroke(); fill(231, 194, 125, 120);
    const lampX = S.train === 'arrive' ? tx + tw - 10 : tx + 10;
    ellipse(lampX, H * 0.55, 40, 40);

    // 主角站在站台（靠右，别和车身叠在一起）：角色卡优先，没有就退回剪影
    const c = castPick(S.char === 'male' ? 'male' : 'female');
    const sway = Math.sin(t * 1.2) * 2;
    if (!(c && castFigure(c, W * 0.80, H * 0.705 + sway, H * 0.034,
                          { view: 'q', flip: true, aR: .38 }))) {
      figure(W * 0.80, H * 0.705 + sway, H * 0.25, true, true);
    }

    // 小花瓣飘落
    noStroke(); fill(P.red, 180);
    for (let i = 0; i < 14; i++) {
      const x = ((i * 137 + t * 12) % (W + 80)) - 40;
      const y = (H * 0.20 + (i * 53 + t * 26) % (H * 0.45));
      ellipse(x, y, 5, 3);
    }
    grain(24);
  }

  function windowShot(S, t, lt, dur) {
    bgGrad(P.deep, '#101821');
    // 窗框
    fill('#0d141c');
    rect(W * 0.12, H * 0.12, W * 0.76, H * 0.70, 14);
    fill(P.glass);
    rect(W * 0.145, H * 0.145, W * 0.71, H * 0.64, 8);

    // 窗外夜色与远山
    fill('#16222e');
    rect(W * 0.145, H * 0.145, W * 0.71, H * 0.30, 8);
    fill('#1d2c3b');
    beginShape();
    vertex(W * 0.145, H * 0.42);
    for (let x = 0; x <= 8; x++) {
      vertex(W * (0.145 + 0.71 * x / 8), H * 0.36 - 26 * sin(x * 0.9));
    }
    vertex(W * 0.855, H * 0.42); vertex(W * 0.145, H * 0.42);
    endShape(CLOSE);

    // 雨丝
    stroke('#a8c4dc'); strokeWeight(2);
    for (let i = 0; i < 46; i++) {
      const x = W * 0.15 + ((i * 977 + t * 160) % (W * 0.70));
      const y = H * 0.15 + ((i * 613 + t * 380) % (H * 0.60));
      line(x, y, x - 6, y + 26);
    }

    // 玻璃倒影：角色卡优先（手绘 Clawd），没有就退回剪影
    const wc = castPick('female');
    if (wc) {
      castFigure(wc, W * 0.46, H * 0.72, H * 0.040, { view: 'front', aL: .5 });
      noStroke(); fill(232, 241, 248, 34);
      rect(W * 0.145, H * 0.145, W * 0.71, H * 0.64, 8);
    } else {
      noStroke(); fill(232, 241, 248, 58);
      figure(W * 0.46, H * 0.72, H * 0.34, true, true);
    }
    // 挂在玻璃上的水珠
    fill(232, 241, 248, 90);
    for (let i = 0; i < 18; i++) {
      const dx = W * 0.16 + ((i * 811 + t * 9) % (W * 0.66));
      const dy = H * 0.20 + ((i * 457 + t * 14) % (H * 0.42));
      ellipse(dx, dy, 4, 6);
    }

    // 玻璃高光
    fill(232, 241, 248, 16);
    triangle(W * 0.16, H * 0.15, W * 0.40, H * 0.15, W * 0.16, H * 0.55);
    grain(20);
  }

  function tvShot(S, t, lt, dur) {
    bgGrad('#111a24', '#1a2735');
    // 电视柜
    fill('#0f1720');
    rect(W * 0.20, H * 0.76, W * 0.60, H * 0.10, 6);
    // 电视机身
    fill('#0b1219');
    rect(W * 0.22, H * 0.16, W * 0.56, H * 0.58, 16);
    fill('#16222e');
    rect(W * 0.235, H * 0.175, W * 0.53, H * 0.53, 10);

    // 电视里的主角（小一号，站在屏左下），鱼从她身边游过
    const tc = castPick('female');
    if (tc) castFigure(tc, W * 0.33, H * 0.66, H * 0.016, { view: 'front', aR: .85 });

    // 屏里的鱼：来回游
    const cx = W * 0.50 + sin(t * 0.9) * W * 0.16;
    const cy = H * 0.44 + sin(t * 1.7) * H * 0.05;
    noStroke();
    fill('#7fb3d6');
    ellipse(cx, cy, W * 0.10, H * 0.055);
    triangle(cx - W * 0.05, cy, cx - W * 0.075, cy - H * 0.028,
             cx - W * 0.075, cy + H * 0.028);
    fill('#0e1a24');
    ellipse(cx + W * 0.028, cy - H * 0.004, 6, 6);
    // 水纹
    stroke(232, 241, 248, 40); strokeWeight(2);
    for (let i = 0; i < 3; i++) {
      line(W * 0.25, H * (0.52 + i * 0.03), W * 0.75, H * (0.52 + i * 0.03));
    }

    // 扫描线（老电视质感）
    noStroke();
    for (let y = H * 0.18; y < H * 0.70; y += 6) {
      fill(10, 16, 22, 46);
      rect(W * 0.236, y, W * 0.528, 2);
    }
    // 屏幕下方的字幕划改：经理 → 锦鲤
    noStroke();
    textAlign(CENTER, CENTER);
    textFont(FONT);
    textSize(H * 0.075);
    const q = Math.min(1, Math.max(0, (lt - 0.25) / 0.6));
    const strike = Math.min(1, q * 2);
    fill(P.ink);
    text('经理', W * 0.46, H * 0.70);
    stroke(P.red); strokeWeight(5);
    line(W * 0.46 - (W * 0.055) * strike, H * 0.70,
         W * 0.46 - W * 0.055 + (W * 0.12) * strike, H * 0.70);
    if (q > 0.5) {
      noStroke();
      fill(P.red, (q - 0.5) * 2 * 255);
      text('锦鲤', W * 0.58, H * 0.70);
    }
    grain(20);
  }

  function starsShot(S, t, lt, dur) {
    bgGrad('#0c131c', '#17222f');
    // 星
    noStroke();
    for (let i = 0; i < 90; i++) {
      const x = (i * 6151 + 17) % W;
      const y = (i * 3571 + 29) % (H * 0.72);
      const tw = 0.5 + 0.5 * sin(t * 2 + i);
      fill(232, 241, 248, 120 + 110 * tw);
      ellipse(x, y, 3 + 3 * tw, 3 + 3 * tw);
    }
    // 跃起的鱼：从右下到左上，尾巴带星尘
    const k = Math.min(1, lt / Math.max(0.6, dur * 0.55));
    const fx = W * (0.78 - 0.42 * k);
    const fy = H * (0.78 - 0.40 * k);
    noStroke(); fill('#8fc0e0');
    ellipse(fx, fy, W * 0.08, H * 0.045);
    triangle(fx + W * 0.04, fy, fx + W * 0.06, fy - H * 0.022,
             fx + W * 0.06, fy + H * 0.022);
    fill(232, 241, 248, 180);
    for (let i = 0; i < 12; i++) {
      const a = i * 0.7 + t;
      ellipse(fx - cos(a) * W * 0.05, fy + sin(a) * H * 0.04, 3, 3);
    }
    // 小花星座
    stroke(207, 106, 96, 200); strokeWeight(3);
    const bx = W * 0.30, by = H * 0.30, r = H * 0.10;
    for (let i = 0; i < 5; i++) {
      const a = i / 5 * TWO_PI - HALF_PI;
      const a2 = (i + 1) / 5 * TWO_PI - HALF_PI;
      line(bx + cos(a) * r, by + sin(a) * r, bx + cos(a2) * r, by + sin(a2) * r);
    }
    grain(16);
  }

  const DRAW = {
    station_depart: station,
    station_arrive: station,
    window: windowShot,
    tv: tvShot,
    stars: starsShot,
    image: imageShot,
  };

  // 字幕画在 core.js 的 overlayHook（清晰层）：p5 主画布上的 fillText 在无头 Chrome 里不可靠
  function sceneAt(t) {
    let scene = SCENES[0];
    for (const item of SCENES) if (t >= item.t) scene = item;
    const index = SCENES.indexOf(scene);
    const next = SCENES[index + 1];
    const dur = next ? next.t - scene.t : Math.max(1, DUR - scene.t);
    return { scene, lt: t - scene.t, dur };
  }

  window.overlayHook = (ctx, t) => {
    const { scene, lt, dur } = sceneAt(t);
    if (scene && scene.kind === 'image') {
      const im = IMG_OBJS[scene.img];
      if (im && im.complete && im.naturalWidth) {
        const k = Math.min(1, lt / Math.max(0.4, dur));
        const zoom = 1.04 + 0.06 * k;
        const w = W * zoom, h = H * zoom;
        const x = (W - w) / 2 + Math.sin(k * PI) * W * 0.015;
        const y = (H - h) / 2 - Math.sin(k * PI) * H * 0.01;
        ctx.drawImage(im, x, y, w, h);
        ctx.fillStyle = 'rgba(8, 12, 17, 0.28)';
        ctx.fillRect(0, 0, W, H);
      }
    }
    if (!scene || !scene.txt) return;
    const size = Math.round(H * 0.042);
    ctx.save();
    ctx.fillStyle = 'rgba(8, 12, 17, 0.86)';
    ctx.fillRect(0, H * 0.875, W, H * 0.085);
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.font = 'bold ' + size + 'px "Kaiti SC", "KaiTi", "STKaiti", "Microsoft YaHei", serif';
    ctx.fillStyle = '#f2e7d3';
    const cy = H * 0.917;
    if (scene.kind === 'tv' && scene.caption) {
      // 「经理」划线改成「锦鲤」：按整句时长推进
      const k = Math.min(1, Math.max(0, lt / Math.max(0.6, dur * 0.6)));
      const from = scene.caption.from;
      const to = scene.caption.to;
      ctx.fillText(from, W * 0.46, cy);
      const strike = Math.min(1, k * 2);
      ctx.strokeStyle = '#cf6a60';
      ctx.lineWidth = Math.max(3, size * 0.10);
      ctx.beginPath();
      ctx.moveTo(W * 0.46 - size * 0.05 * from.length * 0.5, cy);
      ctx.lineTo(W * 0.46 - size * 0.05 * from.length * 0.5 + size * from.length * strike, cy);
      ctx.stroke();
      if (k > 0.45) {
        ctx.globalAlpha = Math.min(1, (k - 0.45) * 2);
        ctx.fillStyle = '#e8b0a6';
        ctx.fillText(to, W * 0.58, cy);
      }
    } else {
      ctx.fillText(scene.txt, W / 2, cy);
    }
    ctx.restore();
  };

  shots(SCENES.map((S, i) => [S.t, (t, lt, dur) => {
    const draw = DRAW[S.kind] || station;
    draw(S, t, lt, dur);
    // 按 BPM 打拍：每拍一次轻呼吸，画面跟着 154 BPM 走
    if (BEAT > 0) {
      const phase = (t % BEAT) / BEAT;
      const k = Math.pow(1 - phase, 6);
      noStroke();
      fill(232, 241, 248, 22 * k);
      rect(0, 0, W, H);
    }
  }]));
})();
"""


def build_storyboard(
    timeline, prompt: str = "", duration: float = 0.0,
    images: list[str] | None = None,
) -> list[dict]:
    """歌词时间轴 → 叙事分镜（v1：四段等分）。

    ``images`` 给了就用用户自己的图当分镜：一句歌词一张（不够就循环），
    不再按事件画剪影。
    """
    rows = [row for row in (timeline or []) if row and str(row[2] or "").strip()]
    if not rows:
        total = float(duration or 12.0)
        rows = [(0.0, total, "")]

    pictures = [str(path) for path in (images or []) if str(path or "").strip()]
    if pictures:
        return [
            {
                "t": round(float(start), 3),
                "kind": "image",
                "img": index % len(pictures),
                "txt": str(line),
            }
            for index, (start, _end, line) in enumerate(rows)
        ]

    # 需求里点到的元素决定细节：没有女主就退成空镜
    text = str(prompt or "")
    female = any(word in text for word in ("女主", "女", "她"))
    male = any(word in text for word in ("男主", "男", "他"))
    story = []
    count = len(rows)
    for index, (_start, _end, line) in enumerate(rows):
        beat = _BEATS[min(len(_BEATS) - 1, index * len(_BEATS) // max(1, count))]
        scene = dict(_ELEMENTS.get(beat, {}))
        scene.update({"t": round(float(_start), 3), "kind": beat, "txt": str(line)})
        if beat == "station_depart":
            if male and not female:
                scene.update({"kind": "station_arrive", "char": "male",
                              "train": "arrive"})
            else:
                scene.update({"kind": "station_depart", "char": "female",
                              "train": "leave"})
        story.append(scene)
    return story


def _scenes_js(story: list[dict]) -> str:
    rows = []
    for scene in story:
        rows.append("  " + json.dumps(scene, ensure_ascii=False) + ",")
    return "[\n" + "\n".join(rows) + "\n  ]"


def _image_data_uris(paths: list[str]) -> list[str]:
    """把分镜图压成 1280×720 JPEG 后转 data URI（无头 Chrome 里最稳的加载方式）。"""
    import base64
    import subprocess

    uris: list[str] = []
    for path in paths:
        source = Path(path)
        if not source.is_file():
            continue
        raw = b""
        try:
            from skills.work.animation import engine as animation_engine

            ffmpeg = animation_engine._which("ffmpeg")  # noqa: SLF001 - 同包工具
            if ffmpeg:
                import tempfile

                with tempfile.TemporaryDirectory() as tmp:
                    target = Path(tmp) / "panel.jpg"
                    subprocess.run(
                        [ffmpeg, "-y", "-loglevel", "error", "-i", str(source),
                         "-vf", "scale=1280:720:force_original_aspect_ratio=decrease,"
                                "pad=1280:720:(ow-iw)/2:(oh-ih)/2:color=black",
                         "-q:v", "4", str(target)],
                        capture_output=True, timeout=60,
                    )
                    if target.is_file():
                        raw = target.read_bytes()
        except Exception:  # noqa: BLE001 - 压图失败就用原图
            raw = b""
        if not raw:
            try:
                raw = source.read_bytes()
            except Exception:  # noqa: BLE001
                continue
        suffix = "jpeg" if raw[:3] == b"\xff\xd8\xff" else "png"
        uris.append(f"data:image/{suffix};base64," + base64.b64encode(raw).decode())
    return uris


def build_scene(
    story: list[dict], images: list[str] | None = None, bpm: float = 0.0,
    cast: list[dict] | None = None,
) -> str:
    """把分镜渲染成 generated.js 源码；``images`` 是 data URI 列表。"""
    from . import cast as cast_module

    payload = _scenes_js(story)
    files = json.dumps(images or [], ensure_ascii=False)
    cast_json = cast_module.cast_js(list(cast or []))
    # JS 里用单引号字符串，JSON 里的双引号在这里同样合法
    return (
        _JS.replace("__SCENES__", payload)
        .replace("__IMAGES__", files)
        .replace("__BPM__", json.dumps(float(bpm or 0)))
        .replace("__CAST_JS__", cast_module.CAST_JS)
        .replace("__CAST__", cast_json)
    )


_STUDIO_DEMO = re.compile(r'<script\s+src="src/scenes/demo\.js"\s*>\s*</script>')
_STUDIO_GEN = '<script src="src/scenes/generated.js"></script>'


def install(
    project: Path, story: list[dict], *, style: str = "ink",
    images: list[str] | None = None, bpm: float = 0.0,
    cast: list[dict] | None = None,
) -> dict:
    """把剧情分镜写进模板：generated.js + 换掉 studio.html 的 demo.js。

    给了图片就拷到 ``src/assets/story/``，JS 里按相对路径加载
    （render.mjs 用 file:// 打开 studio.html，同目录资源能直接读）。
    """
    import shutil

    src = Path(project) / "src"
    scenes = src / "scenes"
    scenes.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    if images:
        folder = src / "assets" / "story"
        folder.mkdir(parents=True, exist_ok=True)
        for index, path in enumerate(images):
            source = Path(path)
            if not source.is_file():
                continue
            suffix = source.suffix.lower() or ".png"
            target_img = folder / f"panel_{index:02d}{suffix}"
            try:
                shutil.copyfile(source, target_img)
                copied.append(str(target_img))
            except Exception:  # noqa: BLE001 - 单张图坏了不影响其它分镜
                continue
    payload = _image_data_uris(copied)
    target = scenes / "generated.js"
    target.write_text(build_scene(story, payload, bpm=bpm, cast=cast), encoding="utf-8")

    studio = Path(project) / "studio.html"
    replaced = False
    if studio.exists():
        html = studio.read_text(encoding="utf-8", errors="ignore")
        if _STUDIO_DEMO.search(html):
            html = _STUDIO_DEMO.sub(_STUDIO_GEN, html)
            studio.write_text(html, encoding="utf-8")
            replaced = True
        elif "src/scenes/generated.js" not in html:
            # 兜底：demo.js 的标签格式变了，就退到在 demo 后补一行
            html = html.replace(
                "</body>", _STUDIO_GEN + "\n</body>"
            )
            studio.write_text(html, encoding="utf-8")
            replaced = True

    # 剧情版自己画字幕：把模板的卡拉OK清空，避免两套字幕叠在一起
    karaoke = src / "karaoke.js"
    if karaoke.exists():
        karaoke.write_text(
            "// story mode: 字幕由 generated.js 绘制\n"
            "const LY = [];\nwindow.overlayHook = null;\n",
            encoding="utf-8",
        )

    return {"file": str(target), "scenes": len(story),
            "replaced_demo": replaced, "style": style,
            "images": len(copied),
            "kinds": [scene.get("kind") for scene in story]}


def _prompt_storyboard(prompt: str) -> bool:
    """需求里有没有「剧情向」的信号（管理员/技能路由用）。"""
    text = str(prompt or "")
    markers = ("女主", "男主", "剧情", "锦鲤", "谐音", "电视", "字幕", "划去",
               "首尾呼应", "车厢", "车窗", "小花", "故事", "电影")
    return any(word in text for word in markers)