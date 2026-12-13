"""镜头库：一个函数 = 一个镜头（事件），签名统一 ``fn(c, t, p)``。

``t`` 是**全片时间**（秒），``p`` 里带 ``start`` / ``dur`` / ``local`` 和镜头参数。
每个函数必须是 t 的纯函数——并行、乱序渲染都靠这个。

镜头之间靠 ``timeline.py`` 的 Shot 表串起来；一个镜头通常覆盖 1~4 句歌词。
"""

from __future__ import annotations

import math
from typing import Optional

from . import scenes
from .paint import (Canvas, arc_points, ellipse_points, hash01, hash_range,
                    rect_points, ramp, smooth, ease_out, window)
from .palette import CREAM, INK, INK_SOFT, mix, mood, shade, warm


# ======================================================================
# 通用小件
# ======================================================================

def _pal(p: dict) -> dict:
    return mood(p.get("mood") or "memory")


def _push(c: Canvas, t: float, p: dict, *, amount: float = 0.0) -> float:
    """镜头推进：返回 0..1 的进度，给场景做视差用。"""
    dur = max(0.1, float(p.get("dur") or 1.0))
    local = float(p.get("local") or 0.0)
    return smooth(ramp(local, 0, dur * (1.0 + amount)))


def _vary(p: dict) -> float:
    """同一个镜头重复出现时的「变体量」：0..1，由镜头序号决定。

    四次副歌都走星空，如果每次构图一模一样，观众会以为卡带了。
    用 variant 给镜头做一点位移/换边，重复镜头就各有各的样子。
    """
    index = int(p.get("variant") or 0)
    return (index * 0.6180339887) % 1.0


def _side(p: dict) -> int:
    """变体决定人物站左边还是右边（-1 / +1）。"""
    return -1 if _vary(p) < 0.5 else 1


def motes(c: Canvas, t: float, *, count: int = 26, color=(255, 246, 214),
          area=(0, 120, 1280, 620), seed: str = "mote", alpha: float = 0.55,
          drift: float = 22.0) -> None:
    """空气中的光尘：慢慢上浮，画面上立刻有「活着」的感觉。"""
    x0, y0, x1, y1 = area
    for index in range(count):
        bx = hash_range(f"{seed}{index}x", x0, x1)
        by = hash_range(f"{seed}{index}y", y0, y1)
        speed = hash_range(f"{seed}{index}v", 6, 26)
        sway = math.sin(t * hash_range(f"{seed}{index}s", 0.4, 1.2)
                        + hash01(f"{seed}{index}p") * 6.28) * drift
        y = y0 + ((by - y0 - t * speed) % (y1 - y0))
        r = hash_range(f"{seed}{index}r", 1.0, 2.8)
        a = alpha * (0.45 + 0.55 * math.sin(t * 0.8 + index))
        c.glow((bx + sway, y), r * 5.0, color, strength=max(0.0, a) * 0.35)
        c.blob((bx + sway, y), r, color, alpha=max(0.0, a) * 0.7,
               blur=r * 1.2, seed=f"{seed}b{index}", wobble=0)


def vignette_focus(c: Canvas, center, radius: float, strength: float = 0.45) -> None:
    """把注意力压到中心（特写镜头用）。"""
    if strength <= 0.01:
        return
    c.shade_area([(-40, -40), (c.w + 40, -40), (c.w + 40, c.h + 40), (-40, c.h + 40)],
                 (24, 20, 32), alpha=strength * 0.55, blur=c.h * 0.14)
    c.glow(center, radius, (255, 250, 236), strength=strength * 0.55)


def bokeh(c: Canvas, t: float, *, count: int = 14, color=(255, 236, 190),
          seed: str = "bokeh", area=(0, 0, 1280, 720), alpha: float = 0.35) -> None:
    """背景光斑（特写/夜景用）。"""
    x0, y0, x1, y1 = area
    for index in range(count):
        bx = hash_range(f"{seed}{index}x", x0, x1)
        by = hash_range(f"{seed}{index}y", y0, y1)
        r = hash_range(f"{seed}{index}r", 18, 64)
        pulse = 0.6 + 0.4 * math.sin(t * hash_range(f"{seed}{index}v", 0.3, 0.9)
                                     + index)
        c.glow((bx + math.sin(t * 0.3 + index) * 12, by), r, color,
               strength=alpha * pulse)


# ======================================================================
# 室内布景
# ======================================================================

def room(c: Canvas, pal: dict, *, t: float = 0.0, horizon: float = 0.70,
         window: bool = True, seed: str = "room", light: float = 1.0) -> None:
    """一间屋子：后墙 + 窗（外面是小镇/城市）+ 桌面。

    窗玻璃**不能太亮**：整块接近纸白时，一帧里就没有主体了（试片里那张
    「通知单」白到看不见东西就是这个原因）。所以玻璃压到中调，靠窗光提亮四周。
    """
    wall_top = mix(shade(pal["sky"][1], 0.30), (150, 132, 116), 0.35)
    wall_low = mix(shade(pal["ground"], 0.18), (128, 104, 86), 0.30)
    c.wash([(-40, -40), (c.w + 40, -40), (c.w + 40, c.h + 40), (-40, c.h + 40)],
           wall_top, alpha=0.88, blur=6, edge=0, seed=f"{seed}wall")
    c.wash([(-40, c.h * 0.42), (c.w + 40, c.h * 0.42),
            (c.w + 40, c.h + 40), (-40, c.h + 40)],
           wall_low, alpha=0.64, blur=8, edge=0, seed=f"{seed}wall2")

    if window:
        wx0, wy0 = c.w * 0.56, c.h * 0.12
        wx1, wy1 = c.w * 0.90, c.h * 0.54
        frame = shade(wall_top, 0.32)
        # 窗框（外圈先画，玻璃压在上面）
        c.wash(rect_points(wx0 - 12, wy0 - 12, wx1 + 12, wy1 + 12), frame,
               alpha=0.72, blur=2, edge=0.3, seed=f"{seed}frame")
        # 窗外：天空 + 远山（中调，不要纯白）
        c.wash(rect_points(wx0, wy0, wx1, wy1), mix(pal["sky"][2], CREAM, 0.02),
               alpha=0.96, blur=3, edge=0.18, seed=f"{seed}glass")
        c.wash(rect_points(wx0, wy1 - (wy1 - wy0) * 0.30, wx1, wy1),
               mix(pal["hill"], pal["sky"][2], 0.30), alpha=0.66, blur=6,
               edge=0, seed=f"{seed}out")
        c.wash(rect_points(wx0, wy1 - (wy1 - wy0) * 0.15, wx1, wy1),
               mix(pal["hill2"], pal["sky"][2], 0.22), alpha=0.58, blur=5,
               edge=0, seed=f"{seed}out2")
        for k in (0.36, 0.68):
            c.wash(rect_points(wx0 + (wx1 - wx0) * k - 4, wy0,
                               wx0 + (wx1 - wx0) * k + 4, wy1), frame,
                   alpha=0.80, blur=1.5, edge=0.25, seed=f"{seed}mull{k}")
        c.wash(rect_points(wx0, (wy0 + wy1) / 2 - 4, wx1, (wy0 + wy1) / 2 + 4),
               frame, alpha=0.80, blur=1.5, edge=0.25, seed=f"{seed}mullh")
        # 窗光：只提亮窗外一圈，不糊到整面墙
        c.glow((wx1, (wy0 + wy1) / 2), c.w * 0.22, pal["light"],
               strength=0.18 * light)
        # 光从窗斜着洒到桌面
        c.shade_area([(wx0, wy1), (wx1, wy1),
                      (wx1 + c.w * 0.18, c.h + 40),
                      (wx0 - c.w * 0.14, c.h + 40)],
                     mix(pal["light"], CREAM, 0.4), alpha=0.12 * light,
                     blur=c.w * 0.05)

    # 桌子
    desk_y = c.h * horizon
    c.wash([(-40, desk_y), (c.w + 40, desk_y),
            (c.w + 40, c.h + 40), (-40, c.h + 40)],
           mix(pal["ground2"], (128, 96, 72), 0.55), alpha=0.88, blur=4,
           edge=0.16, seed=f"{seed}desk")
    c.ink([(-20, desk_y), (c.w + 20, desk_y + 3)],
          color=shade(pal["ground2"], 0.45), width=3, alpha=0.6, t=t,
          seed=f"{seed}deskedge", taper=False)


def window_night(c: Canvas, pal: dict, *, t: float = 0.0, seed: str = "wn",
                 lights: float = 0.9, rain: bool = True) -> None:
    """夜里的窗：窗框 + 窗外城市灯 + 玻璃雨。"""
    # 墙只压一点点：夜戏靠「窗比墙亮」立层次，不是靠把墙涂黑
    c.wash([(-40, -40), (c.w + 40, -40), (c.w + 40, c.h + 40), (-40, c.h + 40)],
           shade(pal["sky"][0], 0.10), alpha=0.92, blur=6, edge=0, seed=f"{seed}wall")
    wx0, wy0, wx1, wy1 = c.w * 0.06, c.h * 0.06, c.w * 0.94, c.h * 0.74
    c.wash(rect_points(wx0, wy0, wx1, wy1), mix(pal["sky"][1], CREAM, 0.12),
           alpha=0.94, blur=3, edge=0.15, seed=f"{seed}glass")
    # 窗外城市
    scenes.city_blocks(c, pal, t=t, horizon=0.62, layers=2, seed=f"{seed}city",
                       lit=lights)
    # 窗框
    frame = shade(pal["sky"][0], 0.28)
    for k in (0.5,):
        c.wash(rect_points(wx0 + (wx1 - wx0) * k - 6, wy0,
                           wx0 + (wx1 - wx0) * k + 6, wy1), frame,
               alpha=0.85, blur=1.5, edge=0.3, seed=f"{seed}mullv")
    c.wash(rect_points(wx0, wy0 + (wy1 - wy0) * 0.52 - 6,
                       wx1, wy0 + (wy1 - wy0) * 0.52 + 6), frame,
           alpha=0.85, blur=1.5, edge=0.3, seed=f"{seed}mullh")
    c.wash(rect_points(wx0 - 14, wy0 - 14, wx1 + 14, wy1 + 14), frame,
           alpha=0.35, blur=3, edge=0.1, seed=f"{seed}frame")
    if rain:
        scenes.rain_glass(c, t=t, alpha=0.42, seed=f"{seed}rg")


def train_window_frame(c: Canvas, pal: dict, *, t: float = 0.0,
                       seed: str = "tw", moving: float = 1.0) -> None:
    """车厢里的窗：圆角窗框 + 外面掠过的夜色 + 玻璃反光。"""
    c.wash([(-40, -40), (c.w + 40, -40), (c.w + 40, c.h + 40), (-40, c.h + 40)],
           shade(pal["sky"][0], 0.14), alpha=0.92, blur=6, edge=0, seed=f"{seed}wall")
    wx0, wy0, wx1, wy1 = c.w * 0.10, c.h * 0.10, c.w * 0.90, c.h * 0.70
    # 窗外：飞过的灯带
    c.wash(rect_points(wx0, wy0, wx1, wy1), mix(pal["sky"][1], CREAM, 0.10),
           alpha=0.92, blur=3, edge=0.12, seed=f"{seed}glass")
    for index in range(16):
        y = wy0 + (wy1 - wy0) * hash01(f"{seed}ly{index}")
        length = hash_range(f"{seed}ll{index}", 40, 200)
        speed = hash_range(f"{seed}lv{index}", 0.4, 1.6) * moving
        x = wx0 - 200 + ((hash01(f"{seed}lx{index}") * (wx1 - wx0 + 400)
                          + t * 520 * speed) % (wx1 - wx0 + 400))
        c.ink([(x, y), (x + length, y - 4)],
              color=mix(pal["light"], CREAM, 0.35), width=3,
              alpha=0.30 * (1 - abs((y - (wy0 + wy1) / 2) / (wy1 - wy0))),
              t=t, seed=f"{seed}streak{index}", boil=0.6, taper=False)
    # 窗外远景轮廓
    c.shade_area(rect_points(wx0, wy1 - (wy1 - wy0) * 0.22, wx1, wy1),
                 shade(pal["sky"][0], 0.22), alpha=0.55, blur=8)
    # 窗框（圆角）
    frame = shade(pal["sky"][0], 0.3)
    c.wash(rect_points(wx0 - 18, wy0 - 18, wx1 + 18, wy1 + 18), frame,
           alpha=0.6, blur=3, edge=0.1, seed=f"{seed}frame")
    c.wash(rect_points(wx0, wy0, wx1, wy1), shade(pal["sky"][1], 0.05),
           alpha=0.0, blur=0, edge=0.3, seed=f"{seed}hole")
    # 玻璃反光斜条
    c.shade_area([(wx0 + (wx1 - wx0) * 0.10, wy1),
                  (wx0 + (wx1 - wx0) * 0.34, wy0),
                  (wx0 + (wx1 - wx0) * 0.46, wy0),
                  (wx0 + (wx1 - wx0) * 0.22, wy1)],
                 (240, 248, 255), alpha=0.10, blur=10)
    scenes.rain_glass(c, t=t, alpha=0.30, seed=f"{seed}rg", slant=0.05)


def table_paper(c: Canvas, pal: dict, *, t: float = 0.0, center=(0.36, 0.72),
                seed: str = "tp") -> None:
    """桌上的一张通知单（有手去拿的动作由外部画）。"""
    cx, cy = c.w * center[0], c.h * center[1]
    size = c.h * 0.13
    c.shade_area(rect_points(cx - size * 1.05, cy + size * 0.42,
                             cx + size * 1.05, cy + size * 0.72),
                 (40, 30, 30), alpha=0.18, blur=10)
    scenes.envelope(c, (cx, cy), size, t=t, paper_color=(252, 247, 234),
                    ink_color=INK, alpha=1.0, seed=f"{seed}env")


# ======================================================================
# 镜头
# ======================================================================

def shot_title(c: Canvas, t: float, p: dict) -> None:
    """片头：小镇远景 + 日出 + 歌名淡入。"""
    pal = _pal(p)
    k = _push(c, t, p)
    scenes.sky(c, pal, t=t, horizon=0.66, seed="t_sky")
    sun_x = c.w * (0.62 + k * 0.05)
    sun_y = c.h * (0.46 - k * 0.10)
    scenes.sun(c, (sun_x, sun_y), c.h * 0.055, pal["light"], strength=0.85)
    scenes.hills(c, pal, horizon=0.66, layers=2, t=t, seed="t_hill")
    scenes.town(c, pal, horizon=0.645, scale=0.7, t=t, lights=0.25, seed="t_town")
    scenes.ground(c, pal, horizon=0.66, t=t, seed="t_g")
    scenes.wheat(c, pal, t=t, horizon=0.66, density=110, seed="t_w")
    motes(c, t, count=20, area=(0, 120, c.w, c.h * 0.85), seed="t_mote")

    # 歌名
    fade = window(t, p["start"] + 1.2, p["end"] - 0.6, fade=1.4)
    if fade > 0.01:
        c.text((c.w * 0.5, c.h * 0.30), p.get("title") or "小镇姑娘",
               size=int(c.h * 0.085), color=shade(INK, -0.05),
               alpha=fade * 0.92, halo=c.h * 0.008, halo_color=CREAM)
        c.text((c.w * 0.5, c.h * 0.40), p.get("subtitle") or "陶喆 · David Tao",
               size=int(c.h * 0.036), color=INK_SOFT,
               alpha=fade * 0.75, halo=c.h * 0.004, halo_color=CREAM)


def shot_field_hold(c: Canvas, t: float, p: dict) -> None:
    """麦田牵手：两个人并肩走，手牵着，光尘和麦浪在动。"""
    pal = _pal(p)
    k = _push(c, t, p)
    hy = 0.64
    scenes.sky(c, pal, t=t, horizon=hy, seed="fh_sky")
    scenes.sun(c, (c.w * 0.80, c.h * 0.24), c.h * 0.05, pal["light"], strength=0.55)
    scenes.hills(c, pal, horizon=hy, layers=2, t=t, seed="fh_hill")
    scenes.town(c, pal, horizon=hy - 0.01, scale=0.55, t=t, lights=0.15, seed="fh_town")
    scenes.ground(c, pal, horizon=hy, t=t, seed="fh_g")

    ground_y = c.h * 0.90
    girl_x = c.w * (0.40 + 0.03 * k)
    boy_x = girl_x + c.w * 0.115
    h = c.h * 0.50
    girl = scenes.person(c, girl_x, ground_y, h * 0.96, kind="girl", facing=1,
                         t=t, pose="hold", seed="fh_girl",
                         cloth=(206, 128, 112), hair=(62, 44, 50))
    boy = scenes.person(c, boy_x, ground_y, h, kind="boy", facing=-1,
                        t=t, pose="hold", seed="fh_boy",
                        hair=(44, 38, 44), cloth=(132, 148, 176),
                        cloth2=(84, 92, 118))
    # 牵着的手 + 中间那只手
    hx = (girl["hand"][0] + boy["hand"][0]) / 2
    hyy = (girl["hand"][1] + boy["hand"][1]) / 2 + c.h * 0.012
    c.ink([girl["hand"], (hx, hyy), boy["hand"]], color=(150, 116, 96),
          width=c.h * 0.014, alpha=0.92, t=t, seed="fh_hands", taper=False)
    c.blob((hx, hyy), c.h * 0.020, (246, 214, 190), alpha=0.95,
           blur=c.h * 0.004, seed="fh_hand")

    scenes.wheat(c, pal, t=t, horizon=hy, density=120, seed="fh_wheat")

    # 飘起来的小光点
    motes(c, t, count=24, area=(0, c.h * 0.28, c.w, c.h * 0.95), seed="fh_mote")
    if k > 0.2:
        heart_a = 0.30 * smooth(ramp(t, p["start"] + 0.8, p["start"] + 3.0))
        scenes.heart(c, (hx, hyy - c.h * 0.22), c.h * 0.10, (216, 104, 112),
                     alpha=heart_a, t=t, seed="fh_heart")


def shot_field_walk(c: Canvas, t: float, p: dict) -> None:
    """麦田里往前走：只拍下半身和麦穗（特写），有「一直在走」的感觉。"""
    pal = _pal(p)
    k = _push(c, t, p)
    hy = 0.58
    scenes.sky(c, pal, t=t, horizon=hy, seed="fw_sky")
    scenes.sun(c, (c.w * 0.22, c.h * 0.22), c.h * 0.05, pal["light"], strength=0.5)
    scenes.hills(c, pal, horizon=hy, layers=2, t=t, seed="fw_hill")
    scenes.ground(c, pal, horizon=hy, t=t, seed="fw_g")
    ground_y = c.h * 1.02
    h = c.h * 0.86
    gx = c.w * (0.30 + 0.04 * k)
    bx = gx + c.w * 0.20
    girl = scenes.person(c, gx, ground_y, h * 0.96, kind="girl", facing=1,
                         t=t, pose="walk", seed="fw_girl",
                         cloth=(206, 128, 112), hair=(62, 44, 50))
    boy = scenes.person(c, bx, ground_y, h, kind="boy", facing=-1, t=t,
                        pose="walk", seed="fw_boy", hair=(44, 38, 44),
                        cloth=(132, 148, 176), cloth2=(84, 92, 118))
    hx = (girl["hand"][0] + boy["hand"][0]) / 2
    hyy = (girl["hand"][1] + boy["hand"][1]) / 2
    c.ink([girl["hand"], (hx, hyy), boy["hand"]], color=(150, 116, 96),
          width=c.h * 0.016, alpha=0.92, t=t, seed="fw_hands", taper=False)
    scenes.wheat(c, pal, t=t, horizon=hy, density=170, seed="fw_w")
    motes(c, t, count=20, area=(0, c.h * 0.3, c.w, c.h), seed="fw_mote")


def shot_field_stars(c: Canvas, t: float, p: dict) -> None:
    """麦田仰头看星星：地平线压低，天上星子在长，女孩抬头。"""
    pal = _pal(p)
    k = _push(c, t, p)
    hy = 0.78
    scenes.sky(c, pal, t=t, horizon=hy, seed="fs_sky")
    scenes.stars(c, t=t, count=90, area=(0, 0, c.w, c.h * 0.58),
                 seed="fs_star", alpha=0.85 * smooth(ramp(t, p["start"], p["start"] + 4)))
    scenes.hills(c, pal, horizon=hy, layers=2, t=t, seed="fs_hill")
    scenes.ground(c, pal, horizon=hy, t=t, seed="fs_g")
    scenes.wheat(c, pal, t=t, horizon=hy, density=90, seed="fs_w")

    h = c.h * 0.46
    scenes.person(c, c.w * (0.34 + 0.02 * k), c.h * 0.96, h, kind="girl",
                  facing=1, t=t, pose="look_up", seed="fs_girl",
                  cloth=(206, 128, 112), hair=(62, 44, 50), look=-0.3)
    motes(c, t, count=18, area=(0, c.h * 0.2, c.w, c.h * 0.9), seed="fs_mote")


def shot_girl_close(c: Canvas, t: float, p: dict) -> None:
    """女孩特写：害羞低头，腮红，背景是糊掉的麦田光斑。"""
    pal = _pal(p)
    k = _push(c, t, p)
    c.wash([(-40, -40), (c.w + 40, -40), (c.w + 40, c.h + 40), (-40, c.h + 40)],
           mix(pal["sky"][2], CREAM, 0.25), alpha=0.9, blur=8, edge=0, seed="gc_bg")
    c.wash([(-40, c.h * 0.55), (c.w + 40, c.h * 0.55),
            (c.w + 40, c.h + 40), (-40, c.h + 40)],
           mix(pal["ground"], CREAM, 0.30), alpha=0.75, blur=10, edge=0, seed="gc_bg2")
    bokeh(c, t, count=16, seed="gc_bokeh", alpha=0.30,
          area=(0, 0, c.w, c.h * 0.75))
    scenes.wheat(c, pal, t=t, horizon=0.55, density=60, seed="gc_w")

    head_r = c.h * 0.30
    cx = c.w * (0.50 + 0.012 * k)
    cy = c.h * 0.56
    # 肩
    c.wash([(cx - head_r * 1.9, c.h + 40), (cx + head_r * 1.9, c.h + 40),
            (cx + head_r * 1.35, cy + head_r * 0.72),
            (cx - head_r * 1.35, cy + head_r * 0.72)],
           (206, 128, 112), alpha=0.85, blur=head_r * 0.10, edge=0.16,
           wobble=head_r * 0.05, seed="gc_shoulder")
    # 后发
    c.blob((cx, cy + head_r * 0.05), head_r * 1.22, (62, 44, 50), alpha=0.95,
           blur=head_r * 0.06, seed="gc_hairback", wobble=0.05, squash=1.06)
    for side in (-1, 1):
        c.wash([(cx + side * head_r * 0.98, cy - head_r * 0.30),
                (cx + side * head_r * 1.30, cy + head_r * 1.10),
                (cx + side * head_r * 1.05, cy + head_r * 1.85),
                (cx + side * head_r * 0.55, cy + head_r * 0.60)],
               (62, 44, 50), alpha=0.92, blur=head_r * 0.05, edge=0.14,
               seed=f"gc_hairside{side}")
    # 脸
    c.blob((cx, cy), head_r, (248, 220, 198), alpha=0.98, blur=head_r * 0.04,
           seed="gc_face", wobble=0.03, squash=1.05)
    # 刘海
    c.wash([(cx - head_r * 1.04, cy - head_r * 0.20),
            (cx - head_r * 0.90, cy - head_r * 0.95),
            (cx, cy - head_r * 1.16),
            (cx + head_r * 0.90, cy - head_r * 0.95),
            (cx + head_r * 1.04, cy - head_r * 0.16),
            (cx + head_r * 0.44, cy - head_r * 0.40),
            (cx + head_r * 0.04, cy - head_r * 0.52),
            (cx - head_r * 0.46, cy - head_r * 0.36)],
           (62, 44, 50), alpha=0.96, blur=head_r * 0.03, edge=0.16,
           seed="gc_fringe")
    # 眼睛：低头，视线往下
    eye_y = cy + head_r * 0.16
    for side in (-1, 1):
        ex = cx + side * head_r * 0.40
        blink = 0.2 if math.sin(t * 1.4 + (0.0 if side < 0 else 1.7)) > 0.93 else 1.0
        if blink < 0.4:
            c.ink([(ex - head_r * 0.12, eye_y), (ex + head_r * 0.12, eye_y)],
                  color=INK, width=head_r * 0.045, alpha=0.9, t=t,
                  seed=f"gc_blink{side}", boil=head_r * 0.006, taper=False)
        else:
            # 上眼睑弧 + 瞳
            c.ink(arc_points(ex, eye_y, head_r * 0.15, head_r * 0.10,
                             0.15 * math.pi, 0.85 * math.pi, 8),
                  color=INK, width=head_r * 0.040, alpha=0.88, t=t,
                  seed=f"gc_lid{side}", boil=head_r * 0.006)
            c.blob((ex, eye_y + head_r * 0.02), head_r * 0.070, INK,
                   alpha=0.85, blur=head_r * 0.008, seed=f"gc_pupil{side}",
                   wobble=0, edge=0)
    # 腮红 + 嘴
    blush = 0.34 + 0.10 * math.sin(t * 1.0)
    for side in (-1, 1):
        c.blob((cx + side * head_r * 0.58, cy + head_r * 0.42), head_r * 0.20,
               (236, 156, 152), alpha=blush, blur=head_r * 0.05,
               seed=f"gc_blush{side}", wobble=0.08, edge=0)
    c.ink(arc_points(cx, cy + head_r * 0.56, head_r * 0.16, head_r * 0.10,
                     0.2 * math.pi, 0.8 * math.pi, 6),
          color=(158, 88, 88), width=head_r * 0.028, alpha=0.7, t=t,
          seed="gc_mouth", boil=head_r * 0.005)

    vignette_focus(c, (cx, cy), c.h * 0.34, strength=0.35)


def shot_letter(c: Canvas, t: float, p: dict) -> None:
    """录取通知单：屋里，桌上那张纸，手伸过来拿起它。"""
    pal = _pal(p)
    k = _push(c, t, p)
    room(c, pal, t=t, horizon=0.72, window=True, seed="lt", light=1.0)
    table_paper(c, pal, t=t, center=(0.34, 0.78), seed="lt_p")

    # 一只手从右下伸进来（用袖口 + 手形暗示）
    reach = smooth(ramp(p["local"], 0.6, 2.6))
    if reach > 0.01:
        hx = c.w * (0.66 - 0.30 * reach)
        hy = c.h * (0.94 - 0.12 * reach)
        c.wash([(hx + c.w * 0.10, c.h + 40), (hx + c.w * 0.02, hy + c.h * 0.03),
                (hx - c.w * 0.03, hy), (hx + c.w * 0.06, c.h + 40)],
               (132, 148, 176), alpha=0.90, blur=c.h * 0.012, edge=0.2,
               seed="lt_sleeve")
        c.blob((hx - c.w * 0.005, hy), c.h * 0.045, (246, 214, 190),
               alpha=0.95, blur=c.h * 0.010, seed="lt_hand", squash=0.82)

    motes(c, t, count=14, area=(c.w * 0.4, c.h * 0.1, c.w, c.h * 0.7),
          seed="lt_mote", alpha=0.45)


def shot_boy_close(c: Canvas, t: float, p: dict) -> None:
    """男孩特写：手里捏着通知单，眉头是皱的。"""
    pal = _pal(p)
    k = _push(c, t, p)
    c.wash([(-40, -40), (c.w + 40, -40), (c.w + 40, c.h + 40), (-40, c.h + 40)],
           mix(pal["sky"][1], CREAM, 0.45), alpha=0.9, blur=8, edge=0, seed="bc_bg")
    c.wash([(-40, c.h * 0.60), (c.w + 40, c.h * 0.60),
            (c.w + 40, c.h + 40), (-40, c.h + 40)],
           mix(pal["ground"], CREAM, 0.30), alpha=0.7, blur=10, edge=0, seed="bc_bg2")
    bokeh(c, t, count=12, seed="bc_bokeh", alpha=0.24)

    head_r = c.h * 0.28
    cx = c.w * (0.46 + 0.010 * k)
    cy = c.h * 0.50
    # 肩 + 衣领
    c.wash([(cx - head_r * 2.0, c.h + 40), (cx + head_r * 2.0, c.h + 40),
            (cx + head_r * 1.45, cy + head_r * 0.78),
            (cx - head_r * 1.45, cy + head_r * 0.78)],
           (132, 148, 176), alpha=0.88, blur=head_r * 0.10, edge=0.16,
           seed="bc_shoulder")
    c.ink([(cx - head_r * 0.42, cy + head_r * 0.80),
           (cx, cy + head_r * 1.16),
           (cx + head_r * 0.42, cy + head_r * 0.80)],
          color=shade((132, 148, 176), 0.45), width=head_r * 0.035,
          alpha=0.55, t=t, seed="bc_collar")
    # 后发 + 脸
    c.blob((cx, cy - head_r * 0.10), head_r * 1.10, (44, 38, 44), alpha=0.95,
           blur=head_r * 0.05, seed="bc_hair", wobble=0.05, squash=0.98)
    c.blob((cx, cy), head_r, (244, 214, 190), alpha=0.98, blur=head_r * 0.04,
           seed="bc_face", wobble=0.03, squash=1.06)
    c.wash([(cx - head_r * 1.02, cy - head_r * 0.30),
            (cx - head_r * 0.86, cy - head_r * 1.00),
            (cx, cy - head_r * 1.14),
            (cx + head_r * 0.86, cy - head_r * 1.00),
            (cx + head_r * 1.02, cy - head_r * 0.26),
            (cx + head_r * 0.50, cy - head_r * 0.52),
            (cx - head_r * 0.16, cy - head_r * 0.66),
            (cx - head_r * 0.66, cy - head_r * 0.48)],
           (44, 38, 44), alpha=0.96, blur=head_r * 0.03, edge=0.16,
           seed="bc_fringe")
    # 眉（皱着）+ 眼
    for side in (-1, 1):
        ex = cx + side * head_r * 0.40
        brow_y = cy - head_r * 0.14
        c.ink([(ex - head_r * 0.18, brow_y + (head_r * 0.03 if side < 0 else 0)),
               (ex + head_r * 0.16, brow_y - (head_r * 0.03 if side < 0 else 0))],
              color=(60, 46, 48), width=head_r * 0.038, alpha=0.8, t=t,
              seed=f"bc_brow{side}", boil=head_r * 0.005, taper=False)
        c.blob((ex, cy + head_r * 0.10), head_r * 0.075, INK, alpha=0.88,
               blur=head_r * 0.008, seed=f"bc_eye{side}", wobble=0, edge=0)
        c.blob((ex - head_r * 0.02, cy + head_r * 0.075), head_r * 0.026,
               (255, 250, 240), alpha=0.8, blur=head_r * 0.004,
               seed=f"bc_hl{side}", wobble=0, edge=0)
    # 嘴：抿着
    c.ink([(cx - head_r * 0.16, cy + head_r * 0.56),
           (cx, cy + head_r * 0.545),
           (cx + head_r * 0.16, cy + head_r * 0.56)],
          color=(150, 88, 88), width=head_r * 0.030, alpha=0.75, t=t,
          seed="bc_mouth", boil=head_r * 0.005)

    # 手里的通知单（右下角，露出一个角）
    if p.get("paper", True):
        px = c.w * 0.80
        py = c.h * 0.86
        c.wash([(px - c.w * 0.16, py), (px + c.w * 0.14, py - c.h * 0.04),
                (px + c.w * 0.16, c.h + 40), (px - c.w * 0.14, c.h + 40)],
               (252, 247, 234), alpha=0.95, blur=3, edge=0.22,
               wobble=3, seed="bc_paper")
        c.ink([(px - c.w * 0.10, py + c.h * 0.05),
               (px + c.w * 0.06, py + c.h * 0.035)],
              color=(180, 170, 160), width=3, alpha=0.5, t=t,
              seed="bc_paperline", taper=False)

    vignette_focus(c, (cx, cy), c.h * 0.34, strength=0.32)


def shot_two_backs(c: Canvas, t: float, p: dict) -> None:
    """两个人背对镜头，望着小镇；中间的空气开始变冷。"""
    pal = _pal(p)
    k = _push(c, t, p)
    hy = 0.62
    scenes.sky(c, pal, t=t, horizon=hy, seed="tb_sky")
    scenes.sun(c, (c.w * 0.24, c.h * 0.22), c.h * 0.048, pal["light"], strength=0.65)
    scenes.hills(c, pal, horizon=hy, layers=3, t=t, seed="tb_hill")
    scenes.town(c, pal, horizon=hy - 0.005, scale=0.62, t=t, lights=0.35,
                seed="tb_town")
    scenes.ground(c, pal, horizon=hy, t=t, seed="tb_g")

    ground_y = c.h * 0.92
    h = c.h * 0.44
    scenes.person(c, c.w * (0.42 + 0.02 * k), ground_y, h * 0.95, kind="girl",
                  facing=1, t=t, seed="tb_girl", cloth=(206, 128, 112),
                  hair=(62, 44, 50))
    scenes.person(c, c.w * (0.56 + 0.02 * k), ground_y, h, kind="boy",
                  facing=-1, t=t, seed="tb_boy", hair=(44, 38, 44),
                  cloth=(132, 148, 176), cloth2=(84, 92, 118))
    scenes.wheat(c, pal, t=t, horizon=hy, density=100, seed="tb_w")
    motes(c, t, count=16, area=(0, c.h * 0.3, c.w, c.h * 0.9), seed="tb_mote",
          alpha=0.4)


def shot_boy_alone(c: Canvas, t: float, p: dict) -> None:
    """男孩一个人站着，女孩的背影越走越远——「只好就放你走」。"""
    pal = _pal(p)
    k = _push(c, t, p)
    hy = 0.66
    scenes.sky(c, pal, t=t, horizon=hy, seed="ba_sky")
    scenes.sun(c, (c.w * 0.86, c.h * 0.34), c.h * 0.055, pal["light"], strength=0.7)
    scenes.hills(c, pal, horizon=hy, layers=2, t=t, seed="ba_hill")
    scenes.ground(c, pal, horizon=hy, t=t, seed="ba_g")

    ground_y = c.h * 0.94
    # 女孩越走越远（缩小 + 往右）
    away = smooth(ramp(p["local"], 0.0, max(1.0, p["dur"] * 0.9)))
    girl_h = c.h * (0.30 - 0.20 * away)
    girl_x = c.w * (0.66 + 0.16 * away)
    girl_y = ground_y - (ground_y - c.h * hy) * away * 0.55
    scenes.person(c, girl_x, girl_y, girl_h, kind="girl", facing=1, t=t,
                  pose="walk", seed="ba_girl", cloth=(206, 128, 112),
                  hair=(62, 44, 50))
    # 男孩在前景，大一点
    scenes.person(c, c.w * 0.34, ground_y + c.h * 0.02, c.h * 0.58, kind="boy",
                  facing=1, t=t, seed="ba_boy", hair=(44, 38, 44),
                  cloth=(132, 148, 176), cloth2=(84, 92, 118))
    scenes.wheat(c, pal, t=t, horizon=hy, density=110, seed="ba_w")
    # 他抬起又放下的手
    lift = math.sin(clamp01(p["local"] / max(0.5, p["dur"])) * math.pi) * 0.6
    if lift > 0.05:
        c.ink([(c.w * 0.34 + c.w * 0.028, c.h * 0.62),
               (c.w * 0.34 + c.w * 0.045, c.h * (0.58 - 0.06 * lift)),
               (c.w * 0.34 + c.w * 0.050, c.h * (0.56 - 0.09 * lift))],
              color=(214, 172, 148), width=c.h * 0.012, alpha=0.85 * lift,
              t=t, seed="ba_hand", taper=False)
    motes(c, t, count=14, area=(0, c.h * 0.3, c.w, c.h * 0.9), seed="ba_mote",
          alpha=0.35)


def clamp01(value: float) -> float:
    return 0.0 if value < 0 else 1.0 if value > 1 else value


def shot_night_stars(c: Canvas, t: float, p: dict) -> None:
    """夜里的星空，男孩仰着头；流星偶尔划过。

    这个镜头在片子里出现 3 次（三次副歌），靠 ``variant`` 换人物位置和月亮位置，
    不然观众会觉得画面卡住了。
    """
    pal = _pal(p)
    k = _push(c, t, p)
    side = _side(p)
    hy = 0.80
    scenes.sky(c, pal, t=t, horizon=hy, seed="ns_sky")
    scenes.stars(c, t=t, count=130, area=(0, 0, c.w, c.h * 0.66),
                 seed="ns_star", alpha=0.9)
    scenes.moon(c, (c.w * (0.78 if side > 0 else 0.20), c.h * 0.18),
                c.h * 0.052, strength=0.9)
    # 流星：每隔几秒一颗
    for index in range(2):
        period = 6.0 + index * 3.0
        phase = ((t - p["start"]) % period) / period
        if phase < 0.22:
            prog = phase / 0.22
            sx = c.w * (0.20 + 0.55 * prog + index * 0.10)
            sy = c.h * (0.10 + 0.22 * prog)
            c.ink([(sx - c.w * 0.09, sy - c.h * 0.05), (sx, sy)],
                  color=(255, 250, 226), width=3,
                  alpha=0.75 * (1 - prog), t=t, seed=f"ns_meteor{index}",
                  boil=0.3, taper=False)
            c.glow((sx, sy), c.h * 0.05, (255, 250, 226),
                   strength=0.35 * (1 - prog))
    scenes.hills(c, pal, horizon=hy, layers=2, t=t, seed="ns_hill")
    scenes.ground(c, pal, horizon=hy, t=t, seed="ns_g")

    px = c.w * ((0.30 if side > 0 else 0.70) + 0.015 * k * side)
    scenes.person(c, px, c.h * 0.98, c.h * 0.48, kind="boy",
                  facing=1 if side > 0 else -1, t=t, pose="look_up",
                  seed="ns_boy", hair=(44, 38, 44), cloth=(120, 136, 168),
                  cloth2=(76, 84, 110), look=-0.25)
    motes(c, t, count=16, area=(0, c.h * 0.2, c.w, c.h * 0.95), seed="ns_mote",
          alpha=0.4)


def shot_city_walk(c: Canvas, t: float, p: dict) -> None:
    """大城市白天：楼很高，人很小，女孩拖着箱子往前走。

    城市戏必须有**前景暗部**（马路、路牌、近处楼角），否则整张画面全是中调，
    远看就是一张灰纸（试片里就是这样，std 只有 21）。
    """
    pal = _pal(p)
    k = _push(c, t, p)
    hy = 0.64
    scenes.sky(c, pal, t=t, horizon=hy, seed="cw_sky")
    scenes.city_blocks(c, pal, t=t, horizon=hy, layers=3, seed="cw_city", lit=0.35)
    scenes.ground(c, pal, horizon=hy, t=t, seed="cw_g")

    # 马路（近处压深）
    road_y = c.h * 0.80
    c.wash([(-40, road_y), (c.w + 40, road_y - c.h * 0.02),
            (c.w + 40, c.h + 40), (-40, c.h + 40)],
           (74, 72, 78), alpha=0.88, blur=4, edge=0.12, seed="cw_road")
    # 路面虚线
    for index in range(7):
        x = c.w * (index / 6.5) - c.w * 0.05 + (t * 26) % (c.w * 0.16)
        c.wash(rect_points(x, c.h * 0.93, x + c.w * 0.055, c.h * 0.945),
               (216, 210, 196), alpha=0.55, blur=2, edge=0.2,
               seed=f"cw_dash{index}")

    # 人行道
    c.wash([(-40, hy + c.h * 0.02), (c.w + 40, hy + c.h * 0.02),
            (c.w + 40, road_y + c.h * 0.01), (-40, road_y + c.h * 0.01)],
           mix(pal["ground"], (170, 162, 152), 0.45), alpha=0.86, blur=5,
           edge=0.12, seed="cw_walk")

    # 前景：左边的楼角 + 路牌（框住画面，压出暗部）
    c.wash([(-40, -40), (c.w * 0.075, -40), (c.w * 0.055, c.h + 40),
            (-40, c.h + 40)], shade(pal["build"][2], 0.35), alpha=0.95,
           blur=3, edge=0.14, seed="cw_fgL")
    pole_x = c.w * 0.90
    c.wash(rect_points(pole_x - c.w * 0.007, c.h * 0.16,
                       pole_x + c.w * 0.007, c.h + 40),
           (66, 62, 68), alpha=0.92, blur=2, edge=0.25, seed="cw_pole")
    c.wash(rect_points(pole_x - c.w * 0.055, c.h * 0.16,
                       pole_x + c.w * 0.055, c.h * 0.235),
           (196, 88, 80), alpha=0.90, blur=2, edge=0.3, wobble=1.5,
           seed="cw_sign")

    ground_y = c.h * 0.90
    # 路人（灰一点、小一点、在背景层）
    for index in range(7):
        px = c.w * (0.13 + 0.115 * index) + math.sin(t * 0.4 + index) * 12
        scenes.person(c, px, c.h * 0.855, c.h * 0.17,
                      kind="boy" if index % 2 else "girl",
                      facing=1 if index % 2 else -1, t=t, pose="walk",
                      seed=f"cw_crowd{index}", cloth=(122, 124, 132),
                      cloth2=(96, 98, 106), hair=(60, 56, 62),
                      skin=(226, 206, 190), alpha=0.70, outline=False)

    # 女孩：拖着行李箱，往画面右边走
    gx = c.w * (0.34 + 0.09 * k)
    scenes.person(c, gx, ground_y, c.h * 0.50, kind="girl", facing=1, t=t,
                  pose="walk", seed="cw_girl", cloth=(212, 118, 104),
                  hair=(52, 38, 44))
    # 行李箱
    bx = gx + c.w * 0.052
    by = ground_y - c.h * 0.02
    c.wash(rect_points(bx - c.w * 0.030, by - c.h * 0.16,
                       bx + c.w * 0.030, by), (150, 96, 78),
           alpha=0.92, blur=3, edge=0.28, wobble=2, seed="cw_case")
    c.ink([(bx, by - c.h * 0.16), (bx + c.w * 0.004, by - c.h * 0.215)],
          color=(96, 66, 56), width=c.h * 0.008, alpha=0.8, t=t,
          seed="cw_handle", taper=False)
    # 楼宇玻璃反光
    c.shade_area([(c.w * 0.60, hy), (c.w * 0.68, 0),
                  (c.w * 0.76, 0), (c.w * 0.68, hy)],
                 (255, 250, 236), alpha=0.10, blur=12)


def shot_city_window(c: Canvas, t: float, p: dict) -> None:
    """城市夜里，窗边的女孩；窗外是整片灯。"""
    pal = _pal(p)
    k = _push(c, t, p)
    window_night(c, pal, t=t, seed="cwn", lights=0.85, rain=True)
    # 窗边的人（背对，靠窗）
    scenes.person(c, c.w * (0.24 + 0.010 * k), c.h * 0.92, c.h * 0.56,
                  kind="girl", facing=1, t=t, seed="cwn_girl",
                  cloth=(96, 100, 128), hair=(50, 40, 46), alpha=0.95)
    # 窗玻璃上的城市倒影在她身上
    c.shade_area([(0, 0), (c.w * 0.30, 0), (c.w * 0.30, c.h), (0, c.h)],
                 shade(pal["sky"][0], 0.2), alpha=0.22, blur=14)
    c.glow((c.w * 0.50, c.h * 0.30), c.w * 0.30, pal["light"], strength=0.22)


def shot_station(c: Canvas, t: float, p: dict) -> None:
    """火车站：火车进站/离站，月台上两个人。"""
    pal = _pal(p)
    k = _push(c, t, p)
    scenes.train_station_bg(c, pal, t=t, night=False, seed="st")
    # 火车：从右边开进来，慢慢停
    arrive = smooth(ramp(p["local"], 0.0, max(1.0, p["dur"] * 0.75)))
    tx = c.w * (0.95 - 0.62 * arrive)
    scenes.train(c, t=t, x=tx, y=c.h * 0.735, scale=c.h / 720 * 0.95,
                 body=(84, 96, 116), seed="st_train", smoke=0.9)
    scenes.platform(c, pal, horizon=0.82, t=t, lamps=3, lamp_light=1.0)

    ground_y = c.h * 0.965
    # 男孩在月台上，女孩在车门口（或反过来：她上车）
    boy = scenes.person(c, c.w * 0.30, ground_y, c.h * 0.52, kind="boy",
                        facing=1, t=t, seed="st_boy", hair=(44, 38, 44),
                        cloth=(132, 148, 176), cloth2=(84, 92, 118))
    girl_x = c.w * (0.62 + 0.10 * arrive)
    scenes.person(c, girl_x, ground_y, c.h * 0.48, kind="girl", facing=-1,
                  t=t, seed="st_girl", cloth=(206, 128, 112),
                  hair=(62, 44, 50))
    # 中间的空气：一条淡光
    c.glow(((boy["head"][0] + girl_x) / 2, c.h * 0.60), c.h * 0.22,
           pal["light"], strength=0.20)


def shot_train_window(c: Canvas, t: float, p: dict) -> None:
    """车窗：外面下着雨，玻璃里是男孩的脸——「透过玻璃窗看见你的泪满面」。"""
    pal = _pal(p)
    k = _push(c, t, p)
    train_window_frame(c, pal, t=t, seed="tw", moving=1.0)
    # 玻璃里的脸（半透明，像倒影）
    ghost = 0.30 + 0.10 * math.sin(t * 0.8)
    scenes.person(c, c.w * (0.34 + 0.010 * k), c.h * 0.88, c.h * 0.62,
                  kind="girl", facing=1, t=t, seed="tw_ghost",
                  cloth=(140, 120, 130), hair=(60, 48, 54),
                  skin=(240, 216, 200), alpha=ghost, outline=False)
    # 玻璃上的雾 + 手印
    c.shade_area(rect_points(c.w * 0.10, c.h * 0.10, c.w * 0.90, c.h * 0.70),
                 (226, 232, 240), alpha=0.10, blur=20)
    c.glow((c.w * 0.50, c.h * 0.30), c.w * 0.26, (255, 240, 200),
           strength=0.18)


def shot_constellation(c: Canvas, t: float, p: dict) -> None:
    """星空里，星子连成一个小镇的轮廓，再收成一朵花。

    出现 4 次，用 ``variant`` 换星座的落点和花的位置。
    """
    pal = _pal(p)
    k = _push(c, t, p)
    vary = _vary(p)
    scenes.sky(c, pal, t=t, horizon=0.88, seed="co_sky")
    scenes.stars(c, t=t, count=150, area=(0, 0, c.w, c.h * 0.82),
                 seed="co_star", alpha=0.9)
    scenes.moon(c, (c.w * (0.16 + 0.10 * vary), c.h * 0.16), c.h * 0.040,
                strength=0.75)

    # 星座：几个点按顺序连起来（房子轮廓）
    base_x = 0.38 + 0.10 * vary
    pts = [(base_x, 0.52), (base_x + 0.10, 0.40), (base_x + 0.20, 0.52),
           (base_x + 0.20, 0.66), (base_x, 0.66), (base_x, 0.52),
           (base_x + 0.10, 0.30)]
    order = list(range(len(pts)))
    draw = smooth(ramp(p["local"], 1.2, max(2.0, p["dur"] * 0.7)))
    scaled = [(c.w * x, c.h * y) for x, y in pts]
    for index in range(len(order) - 1):
        seg = smooth(ramp(draw, index / (len(order) - 1),
                          (index + 1) / (len(order) - 1)))
        if seg <= 0.01:
            continue
        a, b = scaled[order[index]], scaled[order[index + 1]]
        end = (a[0] + (b[0] - a[0]) * seg, a[1] + (b[1] - a[1]) * seg)
        c.ink([a, end], color=(255, 246, 214), width=2.2,
              alpha=0.55 * draw, t=t, seed=f"co_line{index}", boil=0.4,
              taper=False)
    for index, (x, y) in enumerate(scaled):
        c.glow((x, y), c.h * 0.055, (255, 250, 226), strength=0.45 * draw)
        c.blob((x, y), c.h * 0.008, (255, 252, 236), alpha=0.95 * draw,
               blur=2.5, seed=f"co_node{index}", wobble=0.05, edge=0)

    # 收尾：花
    bloom = smooth(ramp(p["local"], max(1.0, p["dur"] * 0.72), p["dur"] * 0.98))
    if bloom > 0.02:
        cx = c.w * (0.44 + 0.12 * vary)
        cy = c.h * 0.50
        for index in range(6):
            angle = index / 6 * math.tau + t * 0.1
            r = c.h * 0.10 * bloom
            c.blob((cx + math.cos(angle) * r, cy + math.sin(angle) * r),
                   c.h * 0.045 * bloom, (255, 236, 214), alpha=0.55 * bloom,
                   blur=c.h * 0.012, seed=f"co_petal{index}", wobble=0.10)
        c.glow((cx, cy), c.h * 0.16, (255, 240, 200), strength=0.35 * bloom)
        c.blob((cx, cy), c.h * 0.030 * bloom, (255, 214, 140),
               alpha=0.85 * bloom, blur=c.h * 0.008, seed="co_core")


def shot_home_return(c: Canvas, t: float, p: dict) -> None:
    """归乡：麦田里两个人终于站在一起，太阳落下去。"""
    pal = _pal(p)
    k = _push(c, t, p)
    hy = 0.64
    scenes.sky(c, pal, t=t, horizon=hy, seed="hr_sky")
    scenes.sun(c, (c.w * (0.52 + 0.02 * k), c.h * (0.44 + 0.05 * k)),
              c.h * 0.062, pal["light"], strength=0.95)
    scenes.hills(c, pal, horizon=hy, layers=2, t=t, seed="hr_hill")
    scenes.town(c, pal, horizon=hy - 0.008, scale=0.60, t=t, lights=0.5,
                seed="hr_town")
    scenes.ground(c, pal, horizon=hy, t=t, seed="hr_g")

    ground_y = c.h * 0.93
    h = c.h * 0.44
    # 两个人从两边靠近
    close = smooth(ramp(p["local"], 0.0, max(1.5, p["dur"] * 0.55)))
    gx = c.w * (0.34 + 0.055 * close)
    bx = c.w * (0.66 - 0.055 * close)
    girl = scenes.person(c, gx, ground_y, h * 0.96, kind="girl", facing=1,
                         t=t, pose="hold", seed="hr_girl",
                         cloth=(206, 128, 112), hair=(62, 44, 50))
    boy = scenes.person(c, bx, ground_y, h, kind="boy", facing=-1, t=t,
                        pose="hold", seed="hr_boy", hair=(44, 38, 44),
                        cloth=(132, 148, 176), cloth2=(84, 92, 118))
    if close > 0.6:
        hx = (girl["hand"][0] + boy["hand"][0]) / 2
        hyy = (girl["hand"][1] + boy["hand"][1]) / 2 + c.h * 0.010
        c.ink([girl["hand"], (hx, hyy), boy["hand"]], color=(150, 116, 96),
              width=c.h * 0.013, alpha=0.9 * close, t=t, seed="hr_hands",
              taper=False)
        c.blob((hx, hyy), c.h * 0.019, (246, 214, 190), alpha=0.95 * close,
               blur=c.h * 0.004, seed="hr_hand")
    scenes.wheat(c, pal, t=t, horizon=hy, density=130, seed="hr_w")
    motes(c, t, count=30, area=(0, c.h * 0.2, c.w, c.h * 0.95), seed="hr_mote",
          alpha=0.6, drift=30)


def shot_outro(c: Canvas, t: float, p: dict) -> None:
    """尾奏：麦田空镜，天色慢慢暗下来，字淡出。"""
    pal = _pal(p)
    k = _push(c, t, p)
    hy = 0.66
    scenes.sky(c, pal, t=t, horizon=hy, seed="ot_sky")
    scenes.sun(c, (c.w * 0.70, c.h * 0.50), c.h * 0.055, pal["light"],
              strength=0.8)
    scenes.stars(c, t=t, count=60, area=(0, 0, c.w, c.h * 0.42),
                 seed="ot_star", alpha=0.5)
    scenes.hills(c, pal, horizon=hy, layers=2, t=t, seed="ot_hill")
    scenes.town(c, pal, horizon=hy - 0.006, scale=0.6, t=t, lights=0.6,
                seed="ot_town")
    scenes.ground(c, pal, horizon=hy, t=t, seed="ot_g")
    scenes.wheat(c, pal, t=t, horizon=hy, density=140, seed="ot_w")

    ground_y = c.h * 0.93
    gx = c.w * (0.46 + 0.02 * k)
    bx = gx + c.w * 0.085
    h = c.h * 0.36
    girl = scenes.person(c, gx, ground_y, h * 0.96, kind="girl", facing=1,
                         t=t, pose="hold", seed="ot_girl",
                         cloth=(206, 128, 112), hair=(62, 44, 50))
    boy = scenes.person(c, bx, ground_y, h, kind="boy", facing=-1, t=t,
                        pose="hold", seed="ot_boy", hair=(44, 38, 44),
                        cloth=(132, 148, 176), cloth2=(84, 92, 118))
    hx = (girl["hand"][0] + boy["hand"][0]) / 2
    hyy = (girl["hand"][1] + boy["hand"][1]) / 2 + c.h * 0.008
    c.ink([girl["hand"], (hx, hyy), boy["hand"]], color=(150, 116, 96),
          width=c.h * 0.011, alpha=0.9, t=t, seed="ot_hands", taper=False)
    motes(c, t, count=26, area=(0, c.h * 0.2, c.w, c.h * 0.95), seed="ot_mote",
          alpha=0.55)

    fade = 1.0 - smooth(ramp(p["local"], p["dur"] * 0.70, p["dur"]))
    if fade > 0.01:
        c.text((c.w * 0.5, c.h * 0.20), p.get("outro") or "小镇姑娘",
               size=int(c.h * 0.062), color=shade(INK, -0.02),
               alpha=fade * 0.75, halo=c.h * 0.006, halo_color=CREAM)


def shot_office(c: Canvas, t: float, p: dict) -> None:
    """落地窗前的办公室：她现在是大经理了。桌上一个铭牌（不写字）。"""
    pal = _pal(p)
    k = _push(c, t, p)
    # 整面落地窗（墙只压一点点，室内外才有明暗差）
    c.wash([(-40, -40), (c.w + 40, -40), (c.w + 40, c.h + 40), (-40, c.h + 40)],
           shade(pal["sky"][0], 0.12), alpha=0.94, blur=6, edge=0, seed="of_wall")
    wx0, wy0, wx1, wy1 = c.w * 0.05, c.h * 0.05, c.w * 0.95, c.h * 0.78
    # 窗外：深底 + 楼群铺满整块窗 + 一片灯海（灯是这块画面的暖色重心）
    c.wash(rect_points(wx0, wy0, wx1, wy1),
           mix(shade(pal["sky"][1], 0.42), (96, 78, 54), 0.28),
           alpha=0.98, blur=3, edge=0.14, seed="of_glass")
    scenes.city_blocks(c, pal, t=t, horizon=0.86, layers=3, seed="of_city",
                       lit=0.94, lights=1.0)
    c.shade_area(rect_points(wx0, wy0, wx1, wy1), (255, 198, 116),
                 alpha=0.16, blur=c.h * 0.04)
    c.shade_area(rect_points(wx0, c.h * 0.05, wx1, c.h * 0.52),
                 mix(pal["light"], (255, 190, 120), 0.5),
                 alpha=0.22, blur=c.h * 0.08)
    # 窗框竖条（要细：五根粗竖条会把窗外灯海挡掉一半，只剩青色）
    frame = shade(pal["sky"][0], 0.3)
    for index in range(1, 5):
        x = wx0 + (wx1 - wx0) * index / 5
        c.wash(rect_points(x - 2.5, wy0, x + 2.5, wy1), frame, alpha=0.55,
               blur=1, edge=0.25, seed=f"of_mull{index}")
    c.wash(rect_points(wx0 - 12, wy0 - 12, wx1 + 12, wy1 + 12), frame,
           alpha=0.30, blur=3, edge=0.1, seed="of_frame")

    # 室内地面：比窗外暗，画面才有「窗内 / 窗外」两层
    c.wash([(-40, wy1), (c.w + 40, wy1), (c.w + 40, c.h + 40), (-40, c.h + 40)],
           shade(pal["sky"][0], 0.34), alpha=0.94, blur=4, edge=0, seed="of_floor")
    # 窗光洒在地板上
    c.shade_area([(wx0, wy1), (wx1, wy1),
                  (wx1 + c.w * 0.12, c.h + 40), (wx0 - c.w * 0.06, c.h + 40)],
                 mix(pal["light"], CREAM, 0.4), alpha=0.18, blur=c.w * 0.05)

    # 办公桌（前景右下一角）
    desk_y = c.h * 0.86
    c.wash([(c.w * 0.58, desk_y), (c.w + 40, desk_y - c.h * 0.02),
            (c.w + 40, c.h + 40), (c.w * 0.52, c.h + 40)],
           mix(pal["ground2"], (120, 92, 74), 0.5), alpha=0.92, blur=4,
           edge=0.18, seed="of_desk")
    # 铭牌
    c.wash(rect_points(c.w * 0.74, desk_y - c.h * 0.045,
                       c.w * 0.88, desk_y - c.h * 0.005),
           (206, 176, 118), alpha=0.85, blur=2, edge=0.3, wobble=1.5,
           seed="of_plate")
    c.ink([(c.w * 0.775, desk_y - c.h * 0.025),
           (c.w * 0.845, desk_y - c.h * 0.025)],
          color=(120, 96, 60), width=3, alpha=0.5, t=t, seed="of_platemark",
          taper=False)
    # 一盆小植物
    c.wash(ellipse_points(c.w * 0.62, desk_y - c.h * 0.020, c.w * 0.020,
                          c.h * 0.020, 14), (150, 116, 92), alpha=0.85,
           blur=2, edge=0.25, seed="of_pot")
    for index in range(5):
        angle = -1.9 + index * 0.35
        c.ink([(c.w * 0.62, desk_y - c.h * 0.030),
               (c.w * 0.62 + math.cos(angle) * c.w * 0.028,
                desk_y - c.h * 0.030 + math.sin(angle) * c.h * 0.055)],
              color=(120, 146, 112), width=3, alpha=0.6, t=t,
              seed=f"of_leaf{index}", boil=0.8)

    # 她站在窗前（背对，套装）
    gx = c.w * (0.34 + 0.012 * k)
    gy = c.h * 0.84
    h = c.h * 0.56
    scenes.person(c, gx, gy, h, kind="girl", facing=1, t=t, seed="of_girl",
                  cloth=(72, 78, 104), hair=(48, 38, 44), alpha=0.97)
    # 窗光勾边
    c.glow((gx + h * 0.10, gy - h * 0.78), h * 0.16, pal["light"],
           strength=0.35)
    bokeh(c, t, count=10, seed="of_bokeh", alpha=0.22,
          area=(c.w * 0.6, 0, c.w, c.h * 0.6))


def shot_station_night(c: Canvas, t: float, p: dict) -> None:
    """夜里的车站：雨、灯、冒烟的火车头。"""
    pal = _pal(p)
    k = _push(c, t, p)
    scenes.train_station_bg(c, pal, t=t, night=True, seed="sn")
    scenes.train(c, t=t, x=c.w * (0.42 - 0.04 * k), y=c.h * 0.735,
                 scale=c.h / 720 * 0.95, body=(52, 60, 78), seed="sn_train",
                 smoke=1.2)
    scenes.platform(c, pal, horizon=0.82, t=t, lamps=3, lamp_light=1.15)
    c.rain(t=t, count=110, alpha=0.45, seed="sn_rain")
    # 站台上的一个人（背影）
    scenes.person(c, c.w * 0.26, c.h * 0.965, c.h * 0.52, kind="boy",
                  facing=1, t=t, seed="sn_boy", hair=(40, 36, 42),
                  cloth=(84, 96, 124), cloth2=(56, 62, 86), alpha=0.96)
    c.glow((c.w * 0.26, c.h * 0.62), c.h * 0.20, pal["light"], strength=0.18)


#: 镜头名 → 函数
SHOTS = {
    "title": shot_title,
    "field_hold": shot_field_hold,
    "field_walk": shot_field_walk,
    "field_stars": shot_field_stars,
    "girl_close": shot_girl_close,
    "letter": shot_letter,
    "boy_close": shot_boy_close,
    "two_backs": shot_two_backs,
    "boy_alone": shot_boy_alone,
    "night_stars": shot_night_stars,
    "city_walk": shot_city_walk,
    "city_window": shot_city_window,
    "station": shot_station,
    "station_night": shot_station_night,
    "office": shot_office,
    "train_window": shot_train_window,
    "constellation": shot_constellation,
    "home_return": shot_home_return,
    "outro": shot_outro,
}


def draw(name: str, c: Canvas, t: float, p: dict) -> None:
    fn = SHOTS.get(str(name))
    if fn is None:
        # 认不出来的镜头退回星空，别让整帧白掉
        fn = shot_night_stars
    fn(c, t, p)
