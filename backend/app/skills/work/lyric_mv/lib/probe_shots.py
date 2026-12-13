"""把 71 个 v2 镜头各渲几帧，检查有没有报错、画面是不是空。

为什么单独写这个：全片渲一遍 520 秒，改一个镜头就等一次太慢。
这里每个镜头只取 2–3 帧，20 秒内就能看出哪个镜头炸了、哪个是空白。

用法：
    python lib/probe_shots.py            # 渲 71 个镜头 → review/shots2/
    python lib/probe_shots.py --sheet    # 再拼一张总览图
"""

from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from lib.plan_v2_shots import SHOTS_V2  # noqa: E402
from lib import render_canvas  # noqa: E402

OUT_DIR = ROOT / "review" / "shots2"
#: 每个镜头取几帧（0.25 / 0.55 / 0.85 进度，覆盖动作的头中尾）
FRACTIONS = (0.25, 0.55, 0.85)
#: 探测用的镜头时长（秒）——只要够取到三个时刻，跟真实时长无关
PROBE_DUR = 1.2


def build_probe_plan() -> list[dict]:
    """把 71 个镜头排成一条紧凑的时间轴。"""
    plan = []
    cursor = 0.0
    seen = set()
    for shot in SHOTS_V2:
        name = shot["shot"]
        if name in seen:
            continue
        seen.add(name)
        plan.append({
            "id": shot["id"], "shot": name, "mood": shot["mood"],
            "start": round(cursor, 3), "end": round(cursor + PROBE_DUR, 3),
            "dur": PROBE_DUR,
            "title": shot.get("title", "小镇姑娘"),
            "subtitle": shot.get("subtitle", "陶喆 · David Tao"),
        })
        cursor += PROBE_DUR
    return plan


def main() -> int:
    plan = build_probe_plan()
    total = plan[-1]["end"]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for old in OUT_DIR.glob("*.png"):
        old.unlink()

    payload = OUT_DIR / "probe_plan.json"
    payload.write_text(json.dumps({"plan": plan, "subs": [],
                                   "duration": total}, ensure_ascii=False),
                       encoding="utf-8")

    caps = render_canvas.available()
    if not caps["available"]:
        print("缺：" + "、".join(caps["missing"]))
        return 1

    cmd = [
        caps["node"], str(render_canvas.DRIVER),
        f"--plan={payload}",
        f"--out={OUT_DIR / 'probe.mp4'}",
        "--fps=24", "--width=1280", "--height=720",
        "--workers=8", "--keep-frames",
        f"--frame-dir={OUT_DIR / 'frames'}",
        f"--chrome={caps['chrome']}",
        f"--ffmpeg={caps['ffmpeg']}",
        "--crf=26",
    ]
    print("渲 71 个镜头…")
    proc = subprocess.run(cmd, capture_output=True)
    stderr = (proc.stderr or b"").decode("utf-8", errors="replace")
    stdout = (proc.stdout or b"").decode("utf-8", errors="replace")
    for line in stderr.strip().splitlines()[-12:]:
        print(" ", line.strip())
    for line in stdout.strip().splitlines():
        if line.strip().startswith("{"):
            print(" ", line.strip()[:300])
    if proc.returncode != 0:
        print("失败：", stderr[-1500:])
        return 1

    frames = sorted((OUT_DIR / "frames").glob("f*.png"))
    print(f"渲出 {len(frames)} 帧")

    # 逐镜头抽帧 + 打分：亮度/标准差/饱和度/细节，空帧一眼看出
    from PIL import Image, ImageStat
    report = []
    for shot in plan:
        picks = []
        for frac in FRACTIONS:
            t = shot["start"] + shot["dur"] * frac
            index = int(round(t * 24))
            path = OUT_DIR / "frames" / f"f{index:05d}.png"
            if path.is_file():
                picks.append((frac, path))
        if not picks:
            report.append({"shot": shot["shot"], "ok": False, "why": "没帧"})
            continue
        stats = []
        for frac, path in picks:
            image = Image.open(path).convert("RGB")
            grey = image.convert("L")
            stat = ImageStat.Stat(grey)
            hsv = image.convert("HSV")
            sat = ImageStat.Stat(hsv).mean[1]
            # 细节：相邻像素差的均值（越低越像一块纯色）
            small = grey.resize((160, 90), Image.BILINEAR)
            px = list(small.getdata())
            diff = sum(abs(px[i] - px[i + 1]) for i in range(len(px) - 1)) / (len(px) - 1)
            stats.append({"frac": frac, "p50": stat.mean[0],
                          "std": stat.stddev[0], "sat": sat, "detail": diff})
        worst = min(s["std"] for s in stats)
        report.append({
            "shot": shot["shot"],
            "ok": worst > 4.0,
            "p50": round(sum(s["p50"] for s in stats) / len(stats), 1),
            "std_min": round(worst, 1),
            "sat": round(sum(s["sat"] for s in stats) / len(stats), 1),
            "detail": round(sum(s["detail"] for s in stats) / len(stats), 1),
        })

    bad = [r for r in report if not r.get("ok")]
    print(f"\n{'镜头':26s} {'p50':>5s} {'std':>5s} {'sat':>5s} {'detail':>6s}")
    for row in report:
        flag = "" if row.get("ok") else "  ← 空/平"
        print(f'{row["shot"]:26s} {row.get("p50", 0):5.1f} '
              f'{row.get("std_min", 0):5.1f} {row.get("sat", 0):5.1f} '
              f'{row.get("detail", 0):6.1f}{flag}')
    print(f"\n{len(report) - len(bad)}/{len(report)} 个镜头有画面")
    if bad:
        print("有问题的镜头：" + "、".join(r["shot"] for r in bad))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
