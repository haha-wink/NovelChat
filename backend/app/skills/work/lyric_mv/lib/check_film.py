"""按 huashu-art-motion 的 ``film_gate.py`` 标准自检成片。

## 为什么要有这个脚本

「节奏慢」「画面重复」这类反馈靠感觉说不清，改完也没法证明改好了。
huashu 的 ``film_gate.py`` 给了可标定的口径：

* **快动帧占比**：12fps、320 宽灰度、屏蔽底部字幕带，相邻帧平均绝对差
  ≥9/255 算「快动帧」。这是唯一一个单独就能把「认可 / 不认可」两组片子
  干净分开的指标（标定集 13 支：认可的 ≥0.068，否定的 ≤0.021）。
  **<0.035 红灯、<0.06 黄灯。**
* **空画面**：整帧梯度 >24 的像素不到 0.2%，连续 ≥0.3 秒 → 红灯。
* **蓝紫底占比**：色相 225°–300°、饱和度 ≥0.30 的像素占一帧 ≥30%
  算蓝紫帧。**≥0.30 红灯、≥0.12 黄灯**（作者原话「非常 AI slop」）。

其余指标（静止帧、最长无事件间隔、推近次数）只报告，不判死——
huashu 明确说静止类指标会把「停住→猛动→停住」的好片判反。

## 用法

    python lib/check_film.py review/v2.mp4
    python lib/check_film.py review/v2.mp4 --json

不依赖 huashu 仓库（那是个外部 skill，不能假设一定在）。
口径照抄，代码自己写，只用 numpy + ffmpeg。
"""

from __future__ import annotations

import argparse
import io
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                              errors="replace")

FPS = 12            # 分析帧率（和 huashu 一致）
WIDTH = 320         # 分析宽度
SAMPLE_FPS = 2      # 面积类指标的抽样帧率
SUB_BAND = 0.15     # 屏蔽底部字幕带

#: 判定阈值（照抄 huashu 的标定值，别随手改）
STILL, DRIFT_HI, FAST = 0.30, 3.0, 9.0
BP_HUE, BP_SAT, BP_VAL, BP_FRAME = (225, 300), 0.30, (0.06, 0.90), 0.30

METRICS = {
    "fast_ratio": ("快速运动帧占比", "low_bad", 0.06, 0.035, True),
    "blank_run_s": ("中段近乎纯色的空画面（最长连续）", "high_bad", None, 0.3, True),
    "blue_purple_share": ("蓝紫底画面时长占比", "high_bad", 0.12, 0.30, True),
    "drift_ratio": ("慢漂帧占比", "high_bad", 0.65, None, False),
    "still_ratio": ("静止帧占比", "info", None, None, False),
    "longest_still_s": ("最长连续静止", "high_bad", 6.0, None, False),
    "event_rate": ("视觉事件密度", "low_bad", 2.0, None, False),
    "max_event_gap_s": ("最长无事件间隔", "high_bad", 15.0, None, False),
    "dead_bg": ("死背景（扣相机后镜内不变）", "high_bad", 0.80, None, False),
    "fast_ratio_worst_window": ("最差30秒窗口的快动帧占比", "low_bad", 0.02, None, False),
    "slow_zoom_share": ("匀速慢缩放镜头时长占比", "high_bad", 0.70, None, False),
    "push_in_per_min": ("推近次数（下限）", "high_bad", 8.0, None, False),
}


def find_ffmpeg() -> str:
    import os
    import shutil
    env = os.environ.get("DSH_FFMPEG_PATH", "")
    if env and Path(env).is_file():
        return env
    for name in ("ffmpeg", "ffmpeg.exe"):
        hit = shutil.which(name)
        if hit:
            return hit
    for cand in (
        r"E:\NovelChat\.tools\ffmpeg-7.1.1-essentials_build\bin\ffmpeg.exe",
        r"E:\NovelChat\backend\app\skills\work\animation\bin\ffmpeg.exe",
        "/usr/bin/ffmpeg",
    ):
        if Path(cand).is_file():
            return cand
    raise RuntimeError("找不到 ffmpeg")


def probe(path: Path, ffmpeg: str) -> tuple[int, int, float]:
    """取宽、高、时长（不依赖 ffprobe，用 ffmpeg 自己解析）。"""
    res = subprocess.run(
        [ffmpeg, "-hide_banner", "-i", str(path)],
        capture_output=True)
    text = (res.stderr or b"").decode("utf-8", errors="replace")
    width = height = 0
    duration = 0.0
    for line in text.splitlines():
        if "Video:" in line and "x" in line:
            for token in line.split(","):
                token = token.strip()
                if "x" in token and token.replace("x", "").isdigit():
                    parts = token.split("x")
                    if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                        width, height = int(parts[0]), int(parts[1])
                        break
        if "Duration:" in line:
            stamp = line.split("Duration:")[1].split(",")[0].strip()
            try:
                hh, mm, ss = stamp.split(":")
                duration = int(hh) * 3600 + int(mm) * 60 + float(ss)
            except ValueError:
                pass
    return width, height, duration


def decode(path: Path, ffmpeg: str, fps: float, width: int) -> np.ndarray:
    """解码成 (n, h, w, 3) 的 uint8。"""
    w, h, _ = probe(path, ffmpeg)
    if not w:
        raise RuntimeError(f"读不了视频：{path}")
    hh = max(2, int(round(h * width / w / 2)) * 2)
    raw = subprocess.run(
        [ffmpeg, "-v", "error", "-i", str(path),
         "-vf", f"fps={fps},scale={width}:{hh}",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True, check=True).stdout
    return np.frombuffer(raw, np.uint8).reshape(-1, hh, width, 3)


def analyse(path: Path) -> dict:
    ffmpeg = find_ffmpeg()
    F = decode(path, ffmpeg, FPS, WIDTH)
    if len(F) < 4:
        raise RuntimeError("帧太少，无法分析")
    n = len(F)
    hc = int(round(F.shape[1] * (1 - SUB_BAND)))
    F = np.ascontiguousarray(F[:, :hc])
    G = F.astype(np.int16)

    # 逐帧对差（灰度均值绝对差）
    d = np.array([np.abs(G[i + 1] - G[i]).mean() for i in range(n - 1)])

    # 硬切识别：**必须和 huashu 一样窄**，否则会把快推误判成切点。
    #
    # 这里踩过一个坑：一开始用 `d > max(12, med*6)` 判切点，
    # 结果 0.26 秒快推（每帧差 15–30）全被当成切点排除了，
    # 自检报 1.85%，而 huashu 原版报 6.59%——差了 3.5 倍。
    #
    # huashu 的做法是「帧差远大于邻域中位」：只有孤立的一两个尖峰才算切，
    # 连续几帧都大的（快推）不算。所以门槛要按**局部**算，不是全片中位。
    cut = np.zeros(n - 1, bool)
    for i in range(1, n - 2):
        local = np.median(d[max(0, i - 6):i + 7])
        # 切点：自身远高于局部（3 倍以上），且绝对值够大
        if d[i] > max(14.0, local * 3.0):
            cut[i] = True
    # 连续 3 帧以上都超阈值 = 快推/快摇，不是切点，撤销
    for i in range(1, n - 3):
        if cut[i] and cut[i + 1] and cut[i + 2]:
            cut[i:i + 3] = False
    # 交叉淡化窗口：切点前后各 2 帧
    trans = np.zeros(n - 1, bool)
    for i in np.where(cut)[0]:
        trans[max(0, i - 1):min(n - 1, i + 2)] = True

    mv = np.where(trans, np.nan, d)
    good = ~np.isnan(mv)
    mvv = mv[good]
    if not len(mvv):
        raise RuntimeError("全是转场帧，无法分析")

    still = mvv < STILL
    fast = mvv >= FAST
    drift = (~still) & (~fast) & (mvv < DRIFT_HI)

    # 最长连续静止
    st_full = (d < STILL) & ~trans
    longest = run = 0
    for v in st_full:
        run = run + 1 if v else 0
        longest = max(longest, run)

    # 事件：切点 + 快动段起点
    fast_full = np.zeros(n - 1, bool)
    fast_full[good] = fast
    ev = list(np.where(cut)[0])
    prev = False
    for i, v in enumerate(fast_full):
        if v and not prev:
            ev.append(i)
        prev = v
    ev = sorted(ev)
    secs = n / FPS
    gaps = np.diff([0] + ev + [n - 1]) / FPS if ev else np.array([secs])

    # 空画面：整帧几乎没有边缘。
    #
    # huashu 的口径：一帧里梯度 >24 的像素不到 0.2% 算空帧。
    # 按边缘判、不按颜色判——黑底细线、白板笔画都是边缘，不会误伤；
    # 「95% 是同一色」那种按颜色的判法会把白板片误判成空画面。
    #
    # **去掉首尾各 0.5 秒**：片头从纸色淡入、片尾往纸色淡出，那几帧
    # 本来就是纯色（是刻意的留白），算成「空画面」是误伤。
    step = max(1, FPS // 2)
    trim = max(1, int(round(0.5 * FPS)))
    edge_ratio = []
    for i in range(trim, n - trim, step):
        f = F[i].astype(np.int16)
        # **必须用二维梯度**（横 + 纵取较大覆盖率），不能只用横向差分：
        # 水彩天空是垂直渐变，横向差分恒为 0，会把整段黄昏/夜空误判成
        # 空画面（实测误报 8 个镜头、最长连续 4.5 秒）。
        # huashu 的原始实现用 cv2 的二维梯度，这里用 numpy 复现同一口径。
        gx = np.abs(np.diff(f, axis=1)) > 24
        gy = np.abs(np.diff(f, axis=0)) > 24
        edge_ratio.append(float(max(gx.mean(), gy.mean())))
    edge_ratio = np.array(edge_ratio) if edge_ratio else np.array([1.0])
    blank = edge_ratio < 0.002
    longest_blank = run = 0
    for v in blank:
        run = run + 1 if v else 0
        longest_blank = max(longest_blank, run)
    blank_s = longest_blank * (step / FPS)

    # 蓝紫底
    S = decode(path, ffmpeg, SAMPLE_FPS, 160).astype(np.float32) / 255
    r, g, b = S[..., 0], S[..., 1], S[..., 2]
    mx, mn = S.max(-1), S.min(-1)
    dd = mx - mn + 1e-6
    sat = dd / (mx + 1e-6)
    hue = np.where(mx == r, ((g - b) / dd) % 6,
                   np.where(mx == g, (b - r) / dd + 2, (r - g) / dd + 4)) * 60
    mask = ((hue >= BP_HUE[0]) & (hue <= BP_HUE[1]) & (sat >= BP_SAT)
            & (mx >= BP_VAL[0]) & (mx <= BP_VAL[1]))
    bp_frames = mask.reshape(len(S), -1).mean(1) >= BP_FRAME
    bp_share = float(bp_frames.mean()) if len(bp_frames) else 0.0

    # 最差 30 秒窗口（片长不足 30 秒就取全片）
    win = min(30 * FPS, len(fast_full))
    worst = 1.0
    worst_at = 0.0
    if win > 0:
        for start in range(0, max(1, len(fast_full) - win + 1), FPS):
            seg = fast_full[start:start + win]
            if len(seg) and seg.mean() < worst:
                worst = float(seg.mean())
                worst_at = start / FPS

    by10 = []
    for start in range(0, len(fast_full), 10 * FPS):
        seg = fast_full[start:start + 10 * FPS]
        if len(seg):
            by10.append(round(float(seg.mean()), 3))

    return {
        "file": str(path),
        "duration_s": round(secs, 1),
        "fast_ratio": round(float(fast.mean()), 4),
        "drift_ratio": round(float(drift.mean()), 4),
        "still_ratio": round(float(still.mean()), 4),
        "longest_still_s": round(longest / FPS, 2),
        "event_rate": round(len(ev) / secs * 10, 2),
        "max_event_gap_s": round(float(gaps.max()), 2),
        "mean_diff": round(float(np.nanmean(mv)), 2),
        "fast_ratio_worst_window": round(worst, 4),
        "worst_window_start_s": round(worst_at, 1),
        "fast_ratio_by_10s": by10,
        "blank_run_s": round(blank_s, 2),
        "blue_purple_share": round(bp_share, 3),
        "hard_cuts": int(cut.sum()),
        "shots": int(cut.sum()) + 1,
        "asl_s": round(secs / max(1, int(cut.sum()) + 1), 2),
    }


def light(key: str, value) -> str:
    if key not in METRICS or value is None:
        return "--"
    _name, direction, yellow, red, gate = METRICS[key]
    if not gate:
        if direction == "info":
            return "--"
        if direction == "low_bad":
            return "yellow" if value < yellow else "green"
        return "yellow" if value > yellow else "green"
    if direction == "low_bad":
        return "red" if value < red else ("yellow" if value < yellow else "green")
    return "red" if value > red else ("yellow" if value > yellow else "green")


def report(result: dict) -> int:
    print(f"\n{result['file']}")
    print(f"  时长 {result['duration_s']}s  "
          f"硬切 {result['hard_cuts']} 次  "
          f"平均镜头 {result['asl_s']}s\n")
    print(f"  {'指标':34s} {'值':>9s}  判定")
    print(f"  {'-' * 34} {'-' * 9}  ----")
    order = [
        "fast_ratio", "blank_run_s", "blue_purple_share",
        "drift_ratio", "still_ratio", "longest_still_s",
        "event_rate", "max_event_gap_s", "fast_ratio_worst_window",
    ]
    worst = "green"
    for key in order:
        value = result.get(key)
        name = METRICS[key][0]
        mark = light(key, value)
        if mark == "red":
            worst = "red"
        elif mark == "yellow" and worst != "red":
            worst = "yellow"
        print(f"  {name:34s} {str(value):>9s}  {mark}")

    print(f"\n  每 10 秒快动帧占比：{result['fast_ratio_by_10s']}")
    print(f"  最差 30 秒窗口：{result['worst_window_start_s']}s 起，"
          f"快动帧 {result['fast_ratio_worst_window']}")

    fr = result["fast_ratio"]
    print()
    if worst == "red":
        print("  ✗ 有门禁红灯——按上面指标改，别交片。")
    elif worst == "yellow":
        print(f"  △ 快动帧 {fr:.3f}：越过了红灯线 0.035，但没到绿线 0.06。"
              "huashu 的标定里「认可」的片子最低 0.068。")
    else:
        print(f"  ✓ 全绿。快动帧 {fr:.3f}（huashu 认可的片子 ≥0.068）。")
    print()
    return 2 if worst == "red" else 0


def main() -> int:
    parser = argparse.ArgumentParser(description="按 huashu film_gate 标准自检")
    parser.add_argument("video")
    parser.add_argument("--json", action="store_true", help="只输出 JSON")
    args = parser.parse_args()
    path = Path(args.video)
    if not path.is_file():
        print(f"没有这个文件：{path}")
        return 1
    result = analyse(path)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=1))
        return 0
    return report(result)


if __name__ == "__main__":
    raise SystemExit(main())
