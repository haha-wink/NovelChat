"""场景库：每个函数画一个「事件镜头」，全部是 t 的纯函数。

镜头按《小镇姑娘》的叙事顺序排：麦田牵手 → 星空 → 通知单 → 车站送别 →
大城市 → 车窗 → 办公室 → 归乡。每个场景自己负责背景 + 人物 + 事件，
字幕由 timeline 统一压在下面，所以场景把地平线放在画面 62% 附近、人物别贴底。
"""

from __future__ import annotations

import math
from typing import Optional

from . import paint
from .paint import Canvas, arc_points, ellipse_points, hill_points, ramp, rect_points, smooth, window
from .palette import CREAM, INK, INK_SOFT, mix, mood, shade, warm


# ======================================================================
# 人物
# ======================================================================

def person(c: Canvas, x: float, ground_y: float, height: float, *,
           kind: str = "girl", facing: int = 1, t: float = 0.0,
           phase: float = 0.0, pose: str = "stand", seed: str = "p",
           skin=(246, 214, 190), hair=(58, 44, 52), cloth=(196, 122, 108),
           cloth2=(120, 138, 170), alpha: float = 1.0,
           look: float = 0.0, arm_lift: float = 0.0,
           outline: bool = True) -> dict:
    """画一个人（手绘水彩小像）。返回关键点，方便别的镜头接手势。

    ``height`` 是从脚底到头顶的像素高；宽按人形比例自动推。
    不是剪影：有发色、衣服、脸，只是笔触化。描边用比衣服深两档的同色系墨线，
    这样小尺寸下也能读出来（纯黑边会显脏）。
    """
    if height < 8:
        return {}
    hw = height * 0.205
    head_r = height * 0.115
    head_y = ground_y - height + head_r * 1.02
    neck_y = head_y + head_r * 0.92
    hip_y = ground_y - height * 0.45
    shoulder_y = neck_y + head_r * 0.30

    # 呼吸 / 走路的重心起伏
    bob = math.sin(t * 2.1 + phase) * height * 0.012
    if pose == "walk":
        bob = abs(math.sin(t * 3.4 + phase)) * height * 0.03
    body_y = -bob

    edge = shade(cloth, 0.42) if kind == "girl" else shade(cloth, 0.45)
    edge_alpha = 0.55 * alpha

    # ---- 腿 ----
    leg_color = shade(skin, 0.10)
    swing = math.sin(t * 3.4 + phase) * height * 0.085 if pose == "walk" else 0.0
    for side in (-1, 1):
        foot_x = x + side * hw * 0.36 + swing * side
        c.ink([(x + side * hw * 0.22, hip_y + body_y),
               (x + side * hw * 0.32, ground_y - height * 0.22),
               (foot_x, ground_y - height * 0.02)],
              color=leg_color, width=max(2, height * 0.032),
              alpha=0.90 * alpha, t=t, seed=f"{seed}leg{side}",
              boil=height * 0.006, taper=False)
        # 鞋
        c.blob((foot_x, ground_y - height * 0.015), height * 0.030,
               shade(cloth, 0.55), alpha=0.85 * alpha,
               blur=height * 0.006, seed=f"{seed}shoe{side}", squash=0.6)

    # ---- 身体（先描边后填色，读起来更硬朗）----
    if kind == "girl":
        hem = hw * 1.55
        waist = ground_y - height * 0.30
        body_shape = [(x - hw * 0.66, shoulder_y + body_y),
                      (x + hw * 0.66, shoulder_y + body_y),
                      (x + hw * 0.74, hip_y + body_y),
                      (x + hem, waist),
                      (x - hem, waist),
                      (x - hw * 0.74, hip_y + body_y)]
        c.wash(body_shape, cloth, alpha=0.80 * alpha,
               blur=height * 0.020, wobble=height * 0.012,
               edge=0.30, seed=f"{seed}dress")
        if outline:
            c.ink(body_shape, color=edge, width=max(2, height * 0.020),
                  alpha=edge_alpha, t=t, seed=f"{seed}dressline",
                  boil=height * 0.004, closed=True)
        # 裙摆被风吹
        sway = math.sin(t * 1.6 + phase) * hw * 0.16
        c.ink([(x - hem, waist), (x - hw * 0.45 + sway, waist + height * 0.03),
               (x + hw * 0.55 + sway, waist + height * 0.02),
               (x + hem, waist)],
              color=edge, width=max(1.5, height * 0.014),
              alpha=edge_alpha * 0.8, t=t, seed=f"{seed}hem",
              boil=height * 0.004)
        # 领口
        c.ink([(x - hw * 0.30, shoulder_y + body_y),
               (x, shoulder_y + body_y + head_r * 0.28),
               (x + hw * 0.30, shoulder_y + body_y)],
              color=edge, width=max(1.5, height * 0.013),
              alpha=edge_alpha * 0.9, t=t, seed=f"{seed}collar",
              boil=height * 0.003)
    else:
        torso = rect_points(x - hw * 0.70, shoulder_y + body_y,
                            x + hw * 0.70, hip_y + body_y)
        c.wash(torso, cloth, alpha=0.80 * alpha, blur=height * 0.018,
               wobble=height * 0.010, edge=0.28, seed=f"{seed}shirt")
        legs = rect_points(x - hw * 0.62, hip_y + body_y,
                           x + hw * 0.62, ground_y - height * 0.14)
        c.wash(legs, cloth2, alpha=0.78 * alpha, blur=height * 0.018,
               wobble=height * 0.010, edge=0.26, seed=f"{seed}pants")
        if outline:
            c.ink(torso, color=edge, width=max(2, height * 0.020),
                  alpha=edge_alpha, t=t, seed=f"{seed}shirtline",
                  boil=height * 0.004, closed=True)
            c.ink(legs, color=shade(cloth2, 0.45), width=max(2, height * 0.018),
                  alpha=edge_alpha * 0.9, t=t, seed=f"{seed}pantsline",
                  boil=height * 0.004, closed=True)

    # ---- 手臂 ----
    arm_swing = math.sin(t * 3.4 + phase) * height * 0.05 if pose == "walk" else 0.0
    hands = {}
    for side in (-1, 1):
        if pose == "hold" and side == facing:
            hands[side] = None
            continue
        lift = arm_lift * height * 0.30 * (1 if side == facing else 0.2)
        hand_x = x + side * hw * 0.94 + arm_swing * side
        hand_y = shoulder_y + height * 0.26 - lift + body_y
        if pose == "look_up":
            hand_y = shoulder_y + height * 0.31 + body_y
        c.ink([(x + side * hw * 0.60, shoulder_y + height * 0.04 + body_y),
               (x + side * hw * 0.88, shoulder_y + height * 0.16 - lift * 0.6 + body_y),
               (hand_x, hand_y)],
              color=shade(skin, 0.18), width=max(2, height * 0.028),
              alpha=0.95 * alpha, t=t, seed=f"{seed}arm{side}",
              boil=height * 0.006, taper=False)
        c.blob((hand_x, hand_y), height * 0.032, skin, alpha=0.95 * alpha,
               blur=height * 0.008, seed=f"{seed}hand{side}", wobble=0.05)
        hands[side] = (hand_x, hand_y)

    # ---- 头：后发 → 脸 → 刘海 ----
    head_c = (x, head_y + body_y)
    if kind == "girl":
        c.blob((x - facing * head_r * 0.10, head_y + body_y - head_r * 0.10),
               head_r * 1.16, hair, alpha=0.92 * alpha, blur=head_r * 0.16,
               seed=f"{seed}backhair", wobble=0.09, squash=1.05)
        for side in (-1, 1):
            sway = math.sin(t * 1.9 + phase + side) * head_r * 0.09
            c.wash([(x + side * head_r * 0.92, head_y + body_y - head_r * 0.25),
                    (x + side * head_r * 1.10, head_y + body_y + head_r * 1.55),
                    (x + side * head_r * 0.55 + sway, head_y + body_y + head_r * 2.15),
                    (x + side * head_r * 0.46, head_y + body_y + head_r * 0.45)],
                   hair, alpha=0.88 * alpha, blur=head_r * 0.12,
                   wobble=head_r * 0.08, edge=0.18, seed=f"{seed}hairside{side}")
    else:
        c.blob((x, head_y + body_y - head_r * 0.16), head_r * 1.06, hair,
               alpha=0.92 * alpha, blur=head_r * 0.15,
               seed=f"{seed}backhair", wobble=0.09)

    c.blob(head_c, head_r, skin, alpha=0.97 * alpha,
           blur=head_r * 0.10, seed=f"{seed}head", wobble=0.05)

    # 刘海（盖住额头一小块，脸就出来了）
    if kind == "girl":
        fringe = [(x - head_r * 1.02, head_y + body_y - head_r * 0.18),
                  (x - head_r * 0.86, head_y + body_y - head_r * 0.92),
                  (x, head_y + body_y - head_r * 1.10),
                  (x + head_r * 0.86, head_y + body_y - head_r * 0.90),
                  (x + head_r * 1.02, head_y + body_y - head_r * 0.14),
                  (x + head_r * 0.40, head_y + body_y - head_r * 0.34),
                  (x, head_y + body_y - head_r * 0.44),
                  (x - head_r * 0.42, head_y + body_y - head_r * 0.32)]
    else:
        fringe = [(x - head_r * 1.00, head_y + body_y - head_r * 0.22),
                  (x - head_r * 0.90, head_y + body_y - head_r * 0.95),
                  (x, head_y + body_y - head_r * 1.08),
                  (x + head_r * 0.90, head_y + body_y - head_r * 0.95),
                  (x + head_r * 1.00, head_y + body_y - head_r * 0.20),
                  (x + head_r * 0.55, head_y + body_y - head_r * 0.50),
                  (x - head_r * 0.10, head_y + body_y - head_r * 0.62),
                  (x - head_r * 0.60, head_y + body_y - head_r * 0.46)]
    c.wash(fringe, hair, alpha=0.94 * alpha, blur=head_r * 0.08,
           wobble=head_r * 0.05, edge=0.20, seed=f"{seed}fringe")

    # ---- 脸 ----
    if height > 46:
        eye_y = head_y + body_y + head_r * (0.10 if pose != "look_up" else -0.10)
        eye_dx = head_r * 0.36
        eye_r = max(1.4, head_r * 0.085)
        blink_phase = math.sin(t * 1.6 + phase * 3.1)
        blink = 0.15 if blink_phase > 0.94 else 1.0
        for side in (-1, 1):
            ex = x + side * eye_dx + facing * head_r * 0.06 + look * head_r * 0.16
            if blink < 0.4:
                c.ink([(ex - eye_r, eye_y), (ex + eye_r, eye_y)], color=INK,
                      width=max(1.2, head_r * 0.055), alpha=0.85 * alpha, t=t,
                      seed=f"{seed}blink{side}", boil=head_r * 0.015, taper=False)
            else:
                c.blob((ex, eye_y), eye_r, INK, alpha=0.85 * alpha,
                       blur=head_r * 0.02, seed=f"{seed}eye{side}", wobble=0.0,
                       edge=0)
        # 腮红（害羞）
        if kind == "girl":
            blush = 0.30 + 0.20 * math.sin(t * 0.9 + phase)
            for side in (-1, 1):
                c.blob((x + side * head_r * 0.62, eye_y + head_r * 0.34),
                       head_r * 0.17, (232, 150, 148), alpha=blush * alpha,
                       blur=head_r * 0.10, seed=f"{seed}blush{side}", wobble=0.1)
        # 嘴：小弧
        mouth_y = head_y + body_y + head_r * 0.48
        smile = 0.35 + 0.22 * math.sin(t * 1.1 + phase)
        c.ink(arc_points(x + facing * head_r * 0.06, mouth_y, head_r * 0.24,
                         head_r * 0.14 * smile, 0.18 * math.pi, 0.82 * math.pi, 6),
              color=(150, 84, 84), width=max(1.2, head_r * 0.05),
              alpha=0.70 * alpha, t=t, seed=f"{seed}mouth", boil=head_r * 0.012)

    return {
        "head": head_c,
        "head_r": head_r,
        "shoulder": (x, shoulder_y + body_y),
        "hand": hands.get(facing) or (x + facing * hw * 0.94,
                                      shoulder_y + height * 0.26 + body_y),
        "hip": (x, hip_y + body_y),
        "ground": (x, ground_y),
        "height": height,
        "width": hw,
    }



# ======================================================================
# 背景零件
# ======================================================================

def sky(c: Canvas, pal: dict, *, t: float = 0.0, horizon: float = 0.62,
        bands: int = 26, seed: str = "sky", drift: float = 0.0) -> None:
    """天空：横向分带渐变，边缘揉开，像水彩刷过的底色。"""
    top, mid, low = pal["sky"]
    hy = c.h * horizon
    for index in range(bands):
        k = index / (bands - 1)
        if k < 0.55:
            color = mix(top, mid, k / 0.55)
        else:
            color = mix(mid, low, (k - 0.55) / 0.45)
        y0 = -4 + (hy + 6) * index / bands
        y1 = -4 + (hy + 6) * (index + 1) / bands + 2
        # 每带左右轻微错位，避免出现硬直边
        shift = math.sin(index * 1.3 + t * 0.3 + drift) * 5
        c.draw.polygon([(-20 + shift, y0), (c.w + 20 + shift, y0),
                        (c.w + 20 - shift, y1), (-20 - shift, y1)],
                       fill=(color[0], color[1], color[2], 255))
    # 地平线附近再揉一层雾
    c.wash(rect_points(-30, hy - c.h * 0.10, c.w + 30, hy + c.h * 0.04),
           mix(low, CREAM, 0.35), alpha=0.30, blur=c.h * 0.05, edge=0,
           seed=f"{seed}fog")


def sun(c: Canvas, center, radius: float, color, *, strength: float = 0.9) -> None:
    c.glow(center, radius * 2.6, color, strength=strength * 0.7)
    c.blob(center, radius, mix(color, CREAM, 0.55), alpha=0.55,
           blur=radius * 0.35, seed="sun", wobble=0.03)


def moon(c: Canvas, center, radius: float, color=(250, 240, 208), *,
         strength: float = 1.0) -> None:
    c.glow(center, radius * 3.4, color, strength=0.55 * strength)
    c.blob(center, radius, color, alpha=0.92, blur=radius * 0.16,
           seed="moon", wobble=0.04)
    c.blob((center[0] - radius * 0.30, center[1] - radius * 0.25), radius * 0.22,
           shade(color, 0.10), alpha=0.35, blur=radius * 0.12, seed="moonc1")
    c.blob((center[0] + radius * 0.22, center[1] + radius * 0.30), radius * 0.16,
           shade(color, 0.08), alpha=0.30, blur=radius * 0.10, seed="moonc2")


def stars(c: Canvas, *, t: float, count: int = 70, area=(0, 0, 1280, 430),
          color=(255, 246, 214), seed: str = "star", alpha: float = 0.9) -> None:
    x0, y0, x1, y1 = area
    for index in range(count):
        sx = paint.hash_range(f"{seed}{index}x", x0, x1)
        sy = paint.hash_range(f"{seed}{index}y", y0, y1)
        size = paint.hash_range(f"{seed}{index}s", 0.8, 2.6)
        twinkle = 0.55 + 0.45 * math.sin(t * (0.9 + paint.hash01(f"{seed}{index}w") * 2.2)
                                         + paint.hash01(f"{seed}{index}p") * 6.28)
        a = alpha * twinkle * paint.hash_range(f"{seed}{index}a", 0.35, 1.0)
        c.blob((sx, sy), size, color, alpha=a, blur=size * 0.8,
               seed=f"{seed}b{index}", wobble=0.0)
        if size > 2.0:
            c.glow((sx, sy), size * 4.0, color, strength=a * 0.25)


def wheat(c: Canvas, pal: dict, *, t: float, horizon: float = 0.62,
          density: int = 150, seed: str = "wheat", wind: float = 1.0) -> None:
    """麦浪：一排排会摆的麦穗，越近越大。"""
    hy = c.h * horizon
    for index in range(density):
        k = index / density
        depth = paint.hash01(f"{seed}d{index}")
        y = hy + depth * (c.h - hy) * 1.05
        x = paint.hash_range(f"{seed}x{index}", -20, c.w + 20)
        scale = 0.5 + depth * 1.5
        sway = math.sin(t * 1.7 + x * 0.012 + depth * 3) * 9 * scale * wind
        height = 26 * scale
        color = mix(shade(pal["ground"], 0.05), (226, 196, 128), 0.45 + depth * 0.4)
        c.ink([(x, y), (x + sway * 0.4, y - height * 0.6),
               (x + sway, y - height)],
              color=color, width=max(1, 2.2 * scale), alpha=0.55 + depth * 0.3,
              t=t, seed=f"{seed}s{index}", boil=1.1 * scale)
        c.blob((x + sway, y - height), 2.6 * scale, (236, 206, 138),
               alpha=0.55 + depth * 0.35, blur=1.6 * scale, seed=f"{seed}h{index}")


def ground(c: Canvas, pal: dict, *, horizon: float = 0.62, seed: str = "ground",
           t: float = 0.0) -> None:
    hy = c.h * horizon
    c.wash([(-40, hy - 4), (c.w + 40, hy - 4), (c.w + 40, c.h + 40), (-40, c.h + 40)],
           pal["ground"], alpha=0.62, blur=c.h * 0.05, edge=0.10,
           seed=f"{seed}base")
    # 近处压深，做出纵深
    c.wash([(-40, c.h * 0.86), (c.w + 40, c.h * 0.86),
            (c.w + 40, c.h + 40), (-40, c.h + 40)],
           pal["ground2"], alpha=0.42, blur=c.h * 0.06, edge=0, seed=f"{seed}near")


def hills(c: Canvas, pal: dict, *, horizon: float = 0.62, layers: int = 2,
          t: float = 0.0, seed: str = "hill") -> None:
    hy = c.h * horizon
    for layer in range(layers, 0, -1):
        depth = layer / layers
        base_y = hy - depth * c.h * 0.10
        color = mix(pal["hill2"], pal["hill"], 1.0 - depth)
        color = mix(color, pal["sky"][2], depth * 0.45)
        pts = hill_points(c.w, base_y, c.h * (0.035 + 0.05 * depth),
                          seed=f"{seed}{layer}", count=7,
                          phase=math.sin(t * 0.2) * 0.4)
        c.wash(pts, color, alpha=0.55 - depth * 0.12, blur=c.h * 0.02,
               edge=0.14, wobble=4, seed=f"{seed}w{layer}")


def town(c: Canvas, pal: dict, *, horizon: float = 0.62, t: float = 0.0,
         scale: float = 1.0, seed: str = "town", lights: float = 0.0) -> None:
    """远处的小镇：一排小房子 + 教堂尖顶 + 树。"""
    hy = c.h * horizon
    base_y = hy + c.h * 0.012
    body = mix(pal["hill2"], (206, 196, 186), 0.35)
    roof = mix(pal["accent"], (150, 110, 100), 0.35)
    x = -30.0
    index = 0
    while x < c.w + 30:
        w = paint.hash_range(f"{seed}w{index}", 46, 108) * scale
        h = paint.hash_range(f"{seed}h{index}", 34, 92) * scale
        if paint.hash01(f"{seed}t{index}") > 0.72:
            # 树
            c.blob((x + w * 0.4, base_y - h * 0.35), h * 0.42,
                   mix(body, (110, 140, 110), 0.5), alpha=0.55,
                   blur=6 * scale, seed=f"{seed}tree{index}")
            c.ink([(x + w * 0.4, base_y), (x + w * 0.4, base_y - h * 0.4)],
                  color=shade(body, 0.3), width=2 * scale, alpha=0.5, t=t,
                  seed=f"{seed}trunk{index}")
        else:
            c.wash(rect_points(x, base_y - h, x + w, base_y), body,
                   alpha=0.62, blur=4 * scale, edge=0.12, wobble=2,
                   seed=f"{seed}b{index}")
            c.wash([(x - 6 * scale, base_y - h),
                    (x + w / 2, base_y - h - paint.hash_range(f"{seed}r{index}", 14, 34) * scale),
                    (x + w + 6 * scale, base_y - h)],
                   roof, alpha=0.66, blur=4 * scale, edge=0.15, wobble=2,
                   seed=f"{seed}roof{index}")
            if lights > 0:
                for k in range(2):
                    if paint.hash01(f"{seed}l{index}{k}") < lights:
                        wx = x + w * (0.25 + 0.45 * k)
                        c.glow((wx, base_y - h * 0.55), 16 * scale,
                               (255, 214, 140), strength=0.55 * lights)
        x += w + paint.hash_range(f"{seed}g{index}", 4, 26) * scale
        index += 1


def city_blocks(c: Canvas, pal: dict, *, t: float = 0.0, horizon: float = 0.62,
                layers: int = 3, seed: str = "city", lit: float = 0.7,
                contrast: float = 1.0, lights: float = 0.0) -> None:
    """大城市：三层楼群（远淡近深），窗户是暖色小灯。

    楼群**必须比天空深**：早期把楼色往 sky[2] 里混了 55%，结果整片糊成一张灰纸，
    远看什么都没有。现在按深度往墨色走，只给最远一层留一点空气感。
    """
    hy = c.h * horizon
    build = pal.get("build") or [mix(pal["sky"][2], shade(pal["hill2"], 0.35), 0.5),
                                 shade(pal["hill2"], 0.30),
                                 shade(pal["hill2"], 0.55)]
    for layer in range(layers, 0, -1):
        depth = layer / layers          # 1 = 最远
        near = 1.0 - depth              # 1 = 最近
        base_y = hy + c.h * (0.02 + 0.05 * near)
        # 远处那层用 build[0]，最近那层用 build[-1]
        stop = min(len(build) - 1, max(0, int(round(near * (len(build) - 1)))))
        color = build[stop]
        x = -40.0
        index = 0
        while x < c.w + 40:
            w = paint.hash_range(f"{seed}{layer}w{index}", 40, 130) * (0.6 + depth * 0.6)
            h = paint.hash_range(f"{seed}{layer}h{index}", 60, 300) * (0.5 + depth * 0.8)
            c.wash(rect_points(x, base_y - h, x + w, base_y + 6), color,
                   alpha=0.86 + near * 0.12, blur=2 + near * 3,
                   edge=0.18, wobble=1.5, seed=f"{seed}{layer}b{index}")
            # 楼顶压一道更深的边，楼群才有轮廓
            c.ink([(x, base_y - h), (x + w, base_y - h)],
                  color=shade(color, 0.35), width=2, alpha=0.35 + near * 0.25,
                  t=t, seed=f"{seed}{layer}top{index}", boil=0.6, taper=False)
            # 窗。``lights`` 越大：灯越多、越亮、越大——城市夜戏全靠这层暖光立起来
            cols = max(1, int(w / (14 + 8 * (1 - depth))))
            rows = max(1, int(h / (20 + 10 * (1 - depth))))
            win_size = (2.6 + lights * 2.4) * (0.7 + depth * 0.7)
            for cc in range(cols):
                for rr in range(rows):
                    key = f"{seed}{layer}{index}{cc}{rr}"
                    if paint.hash01(key) > lit:
                        continue
                    wx = x + 6 + (w - 12) * (cc + 0.5) / cols
                    wy = base_y - h + 8 + (h - 16) * (rr + 0.5) / rows
                    flick = 0.7 + 0.3 * math.sin(t * 0.7 + paint.hash01(key + "f") * 6.28)
                    c.blob((wx, wy), win_size,
                           mix(pal["light"], (255, 214, 140), 0.45),
                           alpha=min(0.95, 0.55 + lights * 0.4) * flick
                                 * (0.55 + near * 0.45), blur=2.0,
                           seed=f"{seed}win{key}", wobble=0)
            # 灯多的时候给整片楼加一层暖光晕，远处看就是「一片灯海」
            if lights > 0.5:
                for cc in range(5):
                    gx = x + w * (cc + 0.5) / 5
                    c.glow((gx, base_y - h * 0.45), w * 0.30,
                           (255, 206, 132),
                           strength=0.10 * lights * (0.4 + near * 0.6))
            x += w + paint.hash_range(f"{seed}{layer}g{index}", 2, 16)
            index += 1


def train(c: Canvas, *, t: float = 0.0, x: float = 0.0, y: float = 0.0,
          scale: float = 1.0, body=(70, 84, 104), moving: float = 0.0,
          seed: str = "train", smoke: float = 1.0) -> None:
    """火车：车厢 + 车窗 + 轮子 + 烟。x 是车头位置。"""
    w = 520 * scale
    h = 150 * scale
    roof_y = y - h
    c.wash(rect_points(x, roof_y, x + w, y), body, alpha=0.85,
           blur=4 * scale, edge=0.22, wobble=2, seed=f"{seed}body")
    c.wash(rect_points(x, roof_y - 10 * scale, x + w, roof_y + 6 * scale),
           shade(body, 0.25), alpha=0.85, blur=3 * scale, edge=0.15,
           seed=f"{seed}roof")
    # 车窗
    win_count = 6
    for index in range(win_count):
        wx = x + w * (0.06 + index * 0.155)
        ww = w * 0.10
        c.wash(rect_points(wx, roof_y + h * 0.20, wx + ww, roof_y + h * 0.62),
               mix(body, (250, 226, 170), 0.72), alpha=0.9, blur=2 * scale,
               edge=0.2, seed=f"{seed}win{index}")
    # 轮
    for index in range(3):
        cx = x + w * (0.14 + index * 0.34)
        c.blob((cx, y), h * 0.20, shade(body, 0.4), alpha=0.9,
               blur=2 * scale, seed=f"{seed}wheel{index}")
        c.blob((cx, y), h * 0.09, mix(body, (200, 196, 190), 0.6), alpha=0.9,
               blur=1.5 * scale, seed=f"{seed}hub{index}")
    # 烟
    for index in range(6):
        k = index / 5
        rise = (t * 0.55 + k) % 1.0
        sx = x + w * 0.10 - rise * 90 * scale
        sy = roof_y - 12 * scale - rise * 120 * scale
        c.blob((sx, sy), (16 + rise * 40) * scale * smoke,
               mix(CREAM, body, 0.25), alpha=(1 - rise) * 0.55 * smoke,
               blur=(8 + rise * 12) * scale, seed=f"{seed}smoke{index}",
               wobble=0.18)


def platform(c: Canvas, pal: dict, *, horizon: float = 0.72, t: float = 0.0,
             seed: str = "plat", lamps: int = 3, lamp_light: float = 1.0) -> None:
    """站台：地面 + 雨棚柱 + 一排暖灯。"""
    hy = c.h * horizon
    c.wash([(-40, hy), (c.w + 40, hy), (c.w + 40, c.h + 40), (-40, c.h + 40)],
           mix(pal["ground"], (120, 120, 124), 0.35), alpha=0.72,
           blur=c.h * 0.02, edge=0.08, seed=f"{seed}floor")
    # 站台边线
    c.ink([(-20, hy + 6), (c.w + 20, hy + 8)], color=shade(pal["ground"], 0.35),
          width=3, alpha=0.5, t=t, seed=f"{seed}edge")
    # 柱子与灯
    for index in range(lamps):
        x = c.w * (0.18 + index * 0.32)
        top = c.h * 0.10
        c.wash(rect_points(x - 6, top, x + 6, hy), shade(pal["ground"], 0.35),
               alpha=0.55, blur=3, edge=0.2, seed=f"{seed}p{index}")
        ly = top + c.h * 0.04
        c.glow((x, ly), 90, pal["light"], strength=0.45 * lamp_light)
        c.blob((x, ly), 12, mix(pal["light"], CREAM, 0.6), alpha=0.85,
               blur=5, seed=f"{seed}lamp{index}")
        # 灯光洒在站台上：用 wash 而不是 squash 过的 glow（squash 那条路会算错缩放）
        c.wash(ellipse_points(x, hy + c.h * 0.10, 150, c.h * 0.075, 18),
               mix(pal["light"], pal["ground"], 0.35),
               alpha=0.22 * lamp_light, blur=c.h * 0.03, edge=0,
               seed=f"{seed}pool{index}")


def rain_glass(c: Canvas, *, t: float, color=(214, 228, 240), alpha: float = 0.5,
               seed: str = "glass", slant: float = 0.10) -> None:
    """玻璃上的雨：会往下滑的水珠 + 拖尾。"""
    for index in range(26):
        bx = paint.hash_range(f"{seed}{index}x", 0, c.w)
        speed = paint.hash_range(f"{seed}{index}v", 24, 90)
        y = (paint.hash01(f"{seed}{index}o") * (c.h + 120) + t * speed) % (c.h + 120) - 60
        r = paint.hash_range(f"{seed}{index}r", 2.0, 6.0)
        c.ink([(bx, y - r * 9), (bx + slant * 6, y)], color=color,
              width=max(1, r * 0.7), alpha=alpha * 0.5, t=t,
              seed=f"{seed}trail{index}", boil=0.4, taper=False)
        c.blob((bx, y), r, color, alpha=alpha * 0.85, blur=r * 0.7,
               seed=f"{seed}d{index}", wobble=0.05)
        c.glow((bx, y), r * 3, (240, 248, 255), strength=alpha * 0.25)


def heart(c: Canvas, center, size: float, color, *, alpha: float = 0.7,
          t: float = 0.0, seed: str = "heart", beat: float = 1.0) -> None:
    """手绘心形（用两团 + 一个三角，比贝塞尔好写且更像笔触）。"""
    cx, cy = center
    pulse = 1.0 + 0.06 * math.sin(t * 4.2) * beat
    r = size * 0.34 * pulse
    c.blob((cx - r * 0.78, cy - r * 0.35), r, color, alpha=alpha,
           blur=size * 0.05, seed=f"{seed}a", wobble=0.08)
    c.blob((cx + r * 0.78, cy - r * 0.35), r, color, alpha=alpha,
           blur=size * 0.05, seed=f"{seed}b", wobble=0.08)
    c.wash([(cx - r * 1.52, cy - r * 0.12), (cx + r * 1.52, cy - r * 0.12),
            (cx, cy + r * 1.75)], color, alpha=alpha, blur=size * 0.05,
           edge=0.18, wobble=size * 0.02, seed=f"{seed}c")


def note(c: Canvas, center, size: float, color, *, alpha: float = 0.8,
         t: float = 0.0, seed: str = "note") -> None:
    """音符（八分音符）：符头 + 符干 + 符尾。"""
    cx, cy = center
    c.blob((cx, cy), size * 0.30, color, alpha=alpha, blur=size * 0.06,
           seed=f"{seed}h", wobble=0.06, squash=0.82)
    c.ink([(cx + size * 0.26, cy), (cx + size * 0.26, cy - size * 0.95)],
          color=color, width=max(2, size * 0.09), alpha=alpha, t=t,
          seed=f"{seed}stem", boil=0.5, taper=False)
    c.ink([(cx + size * 0.26, cy - size * 0.95),
           (cx + size * 0.70, cy - size * 0.62),
           (cx + size * 0.62, cy - size * 0.30)],
          color=color, width=max(2, size * 0.08), alpha=alpha, t=t,
          seed=f"{seed}flag", boil=0.5)


def envelope(c: Canvas, center, size: float, *, t: float = 0.0,
             paper_color=(250, 244, 230), ink_color=INK, alpha: float = 1.0,
             seed: str = "env") -> None:
    """录取通知单：一张纸 + 折线 + 一枚红章。"""
    cx, cy = center
    w, h = size * 1.5, size
    c.wash(rect_points(cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2),
           paper_color, alpha=0.95 * alpha, blur=2, edge=0.25, wobble=1.5,
           seed=f"{seed}paper")
    # 文字行（不写字，用短横线暗示）
    for index in range(4):
        y = cy - h * 0.26 + index * h * 0.16
        length = w * (0.62 if index == 0 else 0.48)
        c.ink([(cx - w * 0.34, y), (cx - w * 0.34 + length, y)],
              color=mix(ink_color, paper_color, 0.45), width=max(2, h * 0.045),
              alpha=0.55 * alpha, t=t, seed=f"{seed}line{index}", boil=0.4,
              taper=False)
    # 红章
    c.blob((cx + w * 0.28, cy + h * 0.26), h * 0.13, (188, 82, 74),
           alpha=0.55 * alpha, blur=1.6, seed=f"{seed}stamp", wobble=0.12)


def train_station_bg(c: Canvas, pal: dict, *, t: float = 0.0,
                     night: bool = False, seed: str = "st") -> None:
    """车站背景：天空 + 远山 + 铁轨。"""
    sky(c, pal, t=t, horizon=0.70, seed=f"{seed}sky")
    hills(c, pal, horizon=0.70, layers=2, t=t, seed=f"{seed}hill")
    hy = c.h * 0.72
    # 铁轨
    for index, offset in enumerate((0.0, 26.0)):
        c.ink([(-40, hy + offset), (c.w + 40, hy + offset - 6)],
              color=shade(pal["ground"], 0.45), width=4, alpha=0.55, t=t,
              seed=f"{seed}rail{index}", taper=False)
    for index in range(26):
        x = c.w * index / 25 - 20
        c.ink([(x, hy - 8), (x + 3, hy + 34)], color=shade(pal["ground"], 0.35),
              width=3, alpha=0.35, t=t, seed=f"{seed}sl{index}", taper=False)
