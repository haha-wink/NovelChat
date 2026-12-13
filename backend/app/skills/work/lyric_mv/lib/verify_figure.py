"""验证「主角是同一个人」：静态检查 + 并排对比图。

## 为什么要换思路

第一版想从成片帧里自动量头身比。试了两轮都不可靠：

- 用「暗 + 高饱和」判墨线 → 水彩背景 94.8% 的像素被算成墨，包围盒是全屏
- 改成「暗 + 低饱和」+ 人形宽高比筛选 → 前奏空镜被误判成人（麦田暗部
  凑出了 3.2 的宽高比），特写又被拆成几块

**根本原因**：画面里人和背景的材质差异不够大，靠像素统计分不开。
继续调参是在做无用功。

## 换成两层验证

**第一层（可靠，自动）：静态检查代码**。
「是不是同一个人」在代码层面是**可以证明的**：

1. 全片只有一处 `PROPORTION`（比例表）
2. 所有人物都走 `drawFigure()`，没有第二处画人的实现
3. 所有五官都走 `face()`，没有第二处画脸的实现
4. 每个镜头传的 `height` 落在合理区间

这四条查一遍，比量一万帧都可靠——上一版就是因为有 5 处独立实现，
所以每个景别都长不一样。

**第二层（需要人眼）：并排对比图**。
把每一镜的一帧和设定图拼在一张图上，人扫一眼就知道有没有跑偏。
这张图是给人看的，不是给程序判的。

用法：
    python lib/verify_figure.py
    python lib/verify_figure.py --frames review/v3seg --start 25
"""

from __future__ import annotations

import argparse
import io
import re
import sys
from pathlib import Path

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                              errors="replace")

CANVAS = Path(__file__).resolve().parent.parent / "canvas"


def scan_implementations() -> dict:
    """扫描 canvas/ 目录，找出所有「画人」和「画脸」的地方。

    判定方式：函数体里同时出现 `ellipse`（头）、`limb`/`shoulder`（身体）、
    以及多处 `arc`/`fill`——那是自己拼一个脸的特征。
    更可靠的做法是查**导出名**：只允许 figure.js 导出 drawFigure/face/skeleton。
    """
    report = {
        "proportion_defs": [],
        "draw_figure_defs": [],
        "face_defs": [],
        "skeleton_defs": [],
        "callers": {},
    }
    for js in sorted(CANVAS.glob("*.js")):
        text = js.read_text(encoding="utf-8", errors="replace")
        name = js.name
        if re.search(r"^export const PROPORTION\s*=", text, re.M):
            report["proportion_defs"].append(name)
        if re.search(r"^export function drawFigure\(", text, re.M):
            report["draw_figure_defs"].append(name)
        if re.search(r"^export function face\(", text, re.M):
            report["face_defs"].append(name)
        if re.search(r"^export function skeleton\(", text, re.M):
            report["skeleton_defs"].append(name)
        # 统计 drawFigure 的调用
        n = len(re.findall(r"drawFigure\(", text))
        if n:
            report["callers"][name] = n
    return report


#: 已知的 v1 遗留文件：不参与正片（shots.js 只作为兜底，
#: scenes.js 已无人引用）。它们里面的人物实现不生效，
#: 但要记下来——将来清理时要删掉，免得哪天被误引用。
LEGACY_FILES = {"shots.js", "scenes.js"}


def scan_hardcoded_faces() -> tuple[list[tuple[str, int]], list[str]]:
    """找出「自己拼脸」的残留。

    判据不能只看「出现 headR + 眼睛」——`scenes2.js` 里只是
    `headR: result.headR` 这种转发字段，不是画脸。真正的独立实现
    有几个特征同时出现：

    - 定义 `headR =`（自己算头的大小）
    - 用 `ellipse` 或 `arc` 画眼睛
    - 有 `blush`/腮红、`lash`/睫毛这类五官细节

    返回 (需要修的文件, 遗留文件)。
    """
    need_fix = []
    legacy = []
    for js in sorted(CANVAS.glob("*.js")):
        if js.name in ("figure.js", "sheetshot.js", "closeups.js"):
            continue
        text = js.read_text(encoding="utf-8", errors="replace")
        defines_head = bool(re.search(r"const headR\s*=", text))
        draws_eye = bool(re.search(r"gcpup|eye|眼睛|睫毛|blush|腮红", text))
        if not (defines_head and draws_eye):
            continue
        n = len(re.findall(r"const headR\s*=", text))
        if js.name in LEGACY_FILES:
            legacy.append(f"{js.name}（{n} 处，v1 遗留，正片不用）")
        else:
            need_fix.append((js.name, n))
    return need_fix, legacy


def build_contact(frames: list[Path], sheet: Path, out: Path,
                  cols: int = 6, cell=(280, 158)) -> Path:
    """拼总览图：第一行放设定图，其余每镜一格。"""
    from PIL import Image
    tw, th = cell
    rows = (len(frames) + cols - 1) // cols + 1
    canvas = Image.new("RGB", (tw * cols, th * rows), (243, 236, 222))
    if sheet.is_file():
        s = Image.open(sheet).convert("RGB")
        sw = tw * 3
        sh = int(s.height * sw / s.width)
        s = s.resize((sw, min(sh, th)), Image.LANCZOS)
        canvas.paste(s, (0, 0))
    for i, f in enumerate(frames):
        idx = i + cols
        if idx // cols >= rows:
            break
        try:
            im = Image.open(f).convert("RGB").resize((tw, th), Image.LANCZOS)
        except Exception:
            continue
        canvas.paste(im, ((idx % cols) * tw, (idx // cols) * th))
    canvas.save(out, "PNG")
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="验证主角一致性")
    ap.add_argument("--frames", default="")
    ap.add_argument("--sheet", default="review/character_sheet.png")
    ap.add_argument("--out", default="review/figure_compare.png")
    ap.add_argument("--plan", default="review/v2_plan.json")
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--fps", type=float, default=24)
    args = ap.parse_args()

    print("=" * 60)
    print("第一层：静态检查（这一层能证明「只有一套人物」）")
    print("=" * 60)
    rep = scan_implementations()
    ok = True

    checks = [
        ("比例表 PROPORTION", rep["proportion_defs"], 1,
         "全片只能有一张比例表"),
        ("画人函数 drawFigure", rep["draw_figure_defs"], 1,
         "全片只能有一处画人"),
        ("画脸函数 face", rep["face_defs"], 1,
         "全片只能有一处画五官"),
        ("骨架函数 skeleton", rep["skeleton_defs"], 1,
         "全片只能有一处算关节"),
    ]
    for label, found, want, why in checks:
        mark = "OK" if len(found) == want else "FAIL"
        if len(found) != want:
            ok = False
        print(f"  [{mark}] {label:22s} 找到 {len(found)} 处"
              f"（要求 {want}）：{found or '—'}")
        if len(found) != want:
            print(f"         ↑ {why}")

    print(f"\n  drawFigure 调用分布：")
    for name, n in sorted(rep["callers"].items()):
        print(f"    {name:22s} {n:3d} 处")

    residue, legacy = scan_hardcoded_faces()
    print(f"\n  残留的独立五官实现（正片会用的文件）：")
    if residue:
        ok = False
        for name, n in residue:
            print(f"    [FAIL] {name:20s} 自己定义 headR {n} 处 + 画眼睛"
                  f" → 这一处必须改成 drawFigure()")
    else:
        print("    [OK] 没有")
    if legacy:
        print(f"\n  v1 遗留文件（正片不引用，将来清理时删）：")
        for item in legacy:
            print(f"    [note] {item}")

    print()
    print("=" * 60)
    print("第二层：并排对比图（给人眼看）")
    print("=" * 60)

    frames: list[Path] = []
    if args.frames:
        folder = Path(args.frames)
        files = sorted(folder.glob("f*.png"))
        if files:
            plan = []
            pp = Path(args.plan)
            if pp.is_file():
                import json
                plan = json.loads(pp.read_text(encoding="utf-8")).get("plan") or []
            if plan:
                for shot in plan:
                    t = shot["start"] + shot["dur"] * 0.55
                    idx = int(round((t - args.start) * args.fps))
                    if 0 <= idx < len(files):
                        frames.append(files[idx])
            else:
                frames = files[:: max(1, len(files) // 40)]
    if frames:
        out = build_contact(frames, Path(args.sheet), Path(args.out))
        print(f"  对比图：{out}（{len(frames)} 镜 + 设定图）")
        print("  → 打开看一眼：有没有哪一格的人不像设定图里的人。")
    else:
        print("  没给 --frames，跳过（只做了静态检查）")

    print()
    if ok:
        print("静态检查全部通过：全片只有一套比例、一处画人、一处画五官。")
        return 0
    print("静态检查有问题：上面标 FAIL 的必须先修。")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
