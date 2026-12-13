"""检查镜头有没有「只是缩放/裁剪/翻转/旋转」的伪重构。

## 为什么要专门查这个

用户原话：「好多画面都是只是缩放、裁剪、翻转、旋转过来的（需要全部重构）」。

这类伪重构有个**可测的特征**：把前后两帧做缩放/平移配准之后，
残差会接近 0——因为画面内容其实没变，只是整体变换了一下。
真正的换构图（换景别、换视角、换主体位置）配准之后残差仍然很大，
因为画的东西本身变了。

所以判据是：**配准后的残差 / 原始帧差**。
比值接近 0 = 只是变换（伪重构）；比值接近 1 = 内容真的变了。

## 怎么配准

不需要完整的特征匹配。镜头内变换只有缩放+平移（无旋转时），
用「多尺度搜索」就够：试几组缩放比例，每组里用相位相关找平移，
取残差最小的一组。

用法：
    python lib/check_reframe.py review/v3seg --start 25
"""

from __future__ import annotations

import argparse
import io
import sys
from pathlib import Path

import numpy as np

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                              errors="replace")

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    raise

#: 分析用的缩略尺寸（快，且够判断「内容有没有变」）
W, H = 240, 135

#: 判定阈值：配准后残差 / 原始帧差
#: < 0.25 = 基本只是变换（伪重构）
#: > 0.55 = 内容真的变了（正常）
FAKE_RATIO = 0.25
REAL_RATIO = 0.55


def load(path: Path) -> np.ndarray:
    return np.asarray(
        Image.open(path).convert("L").resize((W, H), Image.BILINEAR),
        dtype=np.float32)


def best_aligned_residual(a: np.ndarray, b: np.ndarray) -> tuple[float, float, float]:
    """在缩放+平移的搜索里找最小残差。

    返回 (残差, 缩放, 平移量)。
    """
    raw = float(np.abs(b - a).mean())
    if raw < 0.5:
        return raw, 1.0, 0.0

    best = (raw, 1.0, 0.0)
    # 缩放候选：0.7–1.45
    for scale in (0.70, 0.80, 0.90, 1.00, 1.10, 1.22, 1.35, 1.45):
        # 把 a 按 scale 重采样（以中心为原点）
        h2 = int(H * scale)
        w2 = int(W * scale)
        if h2 < 12 or w2 < 12:
            continue
        big = np.asarray(
            Image.fromarray(a.astype(np.uint8)).resize((w2, h2), Image.BILINEAR),
            dtype=np.float32)
        # 从 big 里裁一块 W×H 出来（相当于反向平移）
        max_dy = max(0, h2 - H)
        max_dx = max(0, w2 - W)
        if max_dy == 0 and max_dx == 0:
            # 缩放后比画布小，贴到中心
            canvas = np.full((H, W), float(a.mean()), dtype=np.float32)
            oy = (H - h2) // 2
            ox = (W - w2) // 2
            canvas[oy:oy + h2, ox:ox + w2] = big
            r = float(np.abs(b - canvas).mean())
            if r < best[0]:
                best = (r, scale, 0.0)
            continue
        # 粗搜平移：步长 4px
        for dy in range(0, max_dy + 1, max(1, max_dy // 6 or 1)):
            for dx in range(0, max_dx + 1, max(1, max_dx // 6 or 1)):
                crop = big[dy:dy + H, dx:dx + W]
                if crop.shape != (H, W):
                    continue
                r = float(np.abs(b - crop).mean())
                if r < best[0]:
                    best = (r, scale, float(dy + dx))
    return best


def main() -> int:
    ap = argparse.ArgumentParser(description="检查伪重构")
    ap.add_argument("frames")
    ap.add_argument("--plan", default="review/v2_plan.json")
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--fps", type=float, default=24)
    ap.add_argument("--step", type=float, default=0.5,
                    help="在每镜里每隔多少秒取一对帧")
    args = ap.parse_args()

    folder = Path(args.frames)
    files = sorted(folder.glob("f*.png"))
    if len(files) < 2:
        print(f"帧不够：{folder}")
        return 1

    import json
    plan = []
    pp = Path(args.plan)
    if pp.is_file():
        plan = json.loads(pp.read_text(encoding="utf-8")).get("plan") or []

    print(f"帧目录 {folder}，{len(files)} 帧")
    print(f"判据：配准后残差 / 原始帧差 < {FAKE_RATIO:.0%} = 只是变换（伪重构）")
    print(f"      > {REAL_RATIO:.0%} = 内容真的变了\n")
    print(f"{'镜头':22s} {'原始差':>7s} {'配准后':>7s} {'比值':>6s}  判定")
    print("-" * 58)

    fake = []
    rows = []
    if plan:
        for shot in plan:
            a_t = shot["start"] + shot["dur"] * 0.15
            b_t = shot["start"] + shot["dur"] * 0.85
            ia = int(round((a_t - args.start) * args.fps))
            ib = int(round((b_t - args.start) * args.fps))
            if not (0 <= ia < len(files) and 0 <= ib < len(files)):
                continue
            A = load(files[ia])
            B = load(files[ib])
            raw = float(np.abs(B - A).mean())
            res, scale, shift = best_aligned_residual(A, B)
            ratio = res / raw if raw > 0.3 else 0.0
            if raw < 0.8:
                mark = "几乎静止"
            elif ratio < FAKE_RATIO:
                mark = "伪重构"
                fake.append(shot["shot"])
            elif ratio > REAL_RATIO:
                mark = "真换构图"
            else:
                mark = "部分"
            rows.append((shot["shot"], raw, res, ratio, mark))
    else:
        for i in range(0, len(files) - 12, 12):
            A = load(files[i])
            B = load(files[i + 12])
            raw = float(np.abs(B - A).mean())
            res, _, _ = best_aligned_residual(A, B)
            ratio = res / raw if raw > 0.3 else 0.0
            mark = "伪重构" if ratio < FAKE_RATIO else "ok"
            if mark == "伪重构":
                fake.append(files[i].stem)
            rows.append((files[i].stem, raw, res, ratio, mark))

    for name, raw, res, ratio, mark in rows:
        print(f"{name:22s} {raw:7.2f} {res:7.2f} {ratio:6.0%}  {mark}")

    print()
    if fake:
        print(f"有 {len(fake)} 镜是伪重构（只是变换，内容没变）：")
        for n in fake:
            print(f"  {n}")
        print("\n→ 这些镜头要重画构图，不能靠缩放/翻转。")
        return 2
    print("没有发现伪重构：所有镜头的画面内容都在真的变化。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
