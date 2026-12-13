"""画法底层：水彩晕染、会抖的墨线、纸纹、光。

这一层只做「怎么画」，不知道画什么。场景（scenes.py）调用它。

三条硬规则（来自上游 ANIMATION_GUIDE，踩过就白渲）：

1. 每一帧必须是 t 的**纯函数**：没有跨帧状态，一切从 t 用闭式公式算；
2. 每个独立元素先 ``seed(key)``，否则前面会动的元素会把后面全带得每帧乱抖；
3. 不用纯黑纯白，用 ``INK`` / ``CREAM``。

随机数用**键哈希**（``hash01(key)``）而不是 random 模块：同样的键永远给同样的值，
帧与帧之间、进程与进程之间都稳定，可以放心分段渲染。

性能：每笔都只在自己的包围盒里建小图层再贴回去（``_region``），
1280×720 整幅 RGBA + 高斯模糊一次约 8ms，一笔一次就白干了。
"""

from __future__ import annotations

import hashlib
import math
from typing import Optional, Sequence

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from .palette import CREAM, INK, PAPER, mix, shade

W_DEFAULT, H_DEFAULT = 1280, 720

#: 抖动的「沸腾」节奏：每秒 12 次重抖，像手绘动画
BOIL = 12.0


# ---------------------------------------------------------------- 随机

def hash01(key: str) -> float:
    """稳定的 0..1 伪随机：同样的键永远同样的值。"""
    digest = hashlib.md5(str(key).encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") / 0xFFFFFFFF


def hash_range(key: str, lo: float, hi: float) -> float:
    return lo + (hi - lo) * hash01(key)


def jit(key: str, t: float, amount: float = 1.0) -> float:
    """会沸腾的抖动：每 1/BOIL 秒换一次值，幅度 amount。"""
    step = int(math.floor(t * BOIL))
    return (hash01(f"{key}:{step}") - 0.5) * 2.0 * amount


# ---------------------------------------------------------------- 缓动

def clamp(value: float, lo: float = 0.0, hi: float = 1.0) -> float:
    return lo if value < lo else hi if value > hi else value


def smooth(value: float) -> float:
    value = clamp(value)
    return value * value * (3 - 2 * value)


def ease_out(value: float) -> float:
    value = clamp(value)
    return 1 - (1 - value) ** 3


def ease_in(value: float) -> float:
    value = clamp(value)
    return value * value * value


def ramp(t: float, start: float, end: float) -> float:
    """t 在 [start, end] 上的进度（0..1，两端夹住）。"""
    if end <= start:
        return 1.0 if t >= end else 0.0
    return clamp((t - start) / (end - start))


def window(t: float, start: float, end: float, fade: float = 0.4) -> float:
    """淡入淡出窗口：start 前 0，end 后 0，中间 1，两端各 fade 秒过渡。"""
    if t < start or t > end:
        return 0.0
    rise = ramp(t, start, start + fade) if fade > 0 else 1.0
    fall = 1.0 - ramp(t, end - fade, end) if fade > 0 else 1.0
    return min(rise, fall)


# ---------------------------------------------------------------- 字体

_FONT_CACHE: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}
_FONT_BOLD = (
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\Dengb.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    "/System/Library/Fonts/PingFang.ttc",
)
_FONT_REG = (
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\Deng.ttf",
    r"C:\Windows\Fonts\simkai.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/System/Library/Fonts/PingFang.ttc",
)


def font(size: int, *, bold: bool = True) -> ImageFont.FreeTypeFont:
    size = max(8, int(size))
    key = ("b" if bold else "r", size)
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        return cached
    for path in (_FONT_BOLD if bold else _FONT_REG):
        try:
            loaded = ImageFont.truetype(path, size)
        except Exception:  # noqa: BLE001
            continue
        _FONT_CACHE[key] = loaded
        return loaded
    fallback = ImageFont.load_default()
    _FONT_CACHE[key] = fallback
    return fallback


# ---------------------------------------------------------------- 纸

_PAPER_CACHE: dict[tuple[int, int, str], Image.Image] = {}


def paper(size: tuple[int, int] = (W_DEFAULT, H_DEFAULT),
          base: Sequence[int] = PAPER, seed: str = "paper") -> Image.Image:
    """水彩纸：底色 + 纤维颗粒 + 很淡的污渍。同样的尺寸/种子只生成一次。"""
    key = (size[0], size[1], str(seed))
    cached = _PAPER_CACHE.get(key)
    if cached is not None:
        return cached.copy()

    width, height = size
    rng = np.random.default_rng(int(hash01(seed) * 1e9))
    arr = np.zeros((height, width, 3), dtype=np.float32)
    arr[:, :] = np.array(base, dtype=np.float32)

    # 低频污渍：缩到 1/32 再放大，得到大片柔和的深浅
    gh, gw = max(2, -(-height // 32)), max(2, -(-width // 32))
    stain = rng.normal(0, 6.0, (gh, gw, 1)).astype(np.float32)
    stain = np.repeat(np.repeat(stain, 32, axis=0), 32, axis=1)[:height, :width]
    arr += stain

    # 高频纤维
    arr += rng.normal(0, 3.5, (height, width, 1)).astype(np.float32)
    np.clip(arr, 0, 255, out=arr)

    image = Image.fromarray(arr.astype(np.uint8), "RGB")
    _PAPER_CACHE[key] = image
    return image.copy()


# ---------------------------------------------------------------- 画布

class Canvas:
    """一帧的画笔：所有笔触落在 self.layer 上，最后和纸合并。"""

    def __init__(self, width: int = W_DEFAULT, height: int = H_DEFAULT,
                 base: Sequence[int] = PAPER, seed: str = "paper",
                 base_image: Optional[Image.Image] = None):
        self.w = width
        self.h = height
        self.base = (base_image.convert("RGB").copy() if base_image is not None
                     else paper((width, height), base, seed))
        self.layer = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        self.draw = ImageDraw.Draw(self.layer)

    # -- 内部 -------------------------------------------------
    @staticmethod
    def _rgba(color, alpha: float) -> tuple[int, int, int, int]:
        return (int(color[0]), int(color[1]), int(color[2]),
                int(clamp(alpha, 0, 1) * 255))

    def _region(self, xs, ys, pad: float):
        x0 = max(0, int(math.floor(min(xs) - pad)))
        y0 = max(0, int(math.floor(min(ys) - pad)))
        x1 = min(self.w, int(math.ceil(max(xs) + pad)))
        y1 = min(self.h, int(math.ceil(max(ys) + pad)))
        if x1 - x0 < 2 or y1 - y0 < 2:
            return None
        return (x0, y0, x1, y1)

    def _local(self, box, radius: float = 0.0) -> Image.Image:
        layer = Image.new("RGBA", (box[2] - box[0], box[3] - box[1]), (0, 0, 0, 0))
        return layer

    def _flush(self, layer: Image.Image, box, radius: float = 0.0,
               alpha: float = 1.0) -> None:
        if radius > 0.05:
            layer = layer.filter(ImageFilter.GaussianBlur(radius))
        if alpha < 0.999:
            band = layer.getchannel("A").point(lambda v: int(v * alpha))
            layer.putalpha(band)
        self.layer.alpha_composite(layer, dest=(box[0], box[1]))
        self.draw = ImageDraw.Draw(self.layer)

    def _draw_local(self, pts, pad: float, fn, radius: float = 0.0,
                    alpha: float = 1.0) -> None:
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        box = self._region(xs, ys, pad)
        if box is None:
            return
        layer = Image.new("RGBA", (box[2] - box[0], box[3] - box[1]), (0, 0, 0, 0))
        offset = (-box[0], -box[1])
        fn(ImageDraw.Draw(layer), offset)
        self._flush(layer, box, radius, alpha)

    # -- 上色 -------------------------------------------------

    def wash(self, shape: Sequence[tuple[float, float]], color, *,
             alpha: float = 0.55, blur: float = 6.0, edge: float = 0.35,
             wobble: float = 3.0, seed: str = "wash") -> None:
        """水彩平涂：一块柔边色块 + 一圈更深的「水痕边」。"""
        pts = list(shape)
        if len(pts) < 3:
            return
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)

        def wobbled(tag: str, amount: float):
            out = []
            for index, (x, y) in enumerate(pts):
                dx = (hash01(f"{seed}{tag}{index}a") - 0.5) * 2 * amount
                dy = (hash01(f"{seed}{tag}{index}b") - 0.5) * 2 * amount
                vx, vy = x - cx, y - cy
                length = math.hypot(vx, vy) or 1.0
                # 往外推一点，别让抖动把形状收小
                out.append((x + dx + vx / length * amount * 0.55,
                            y + dy + vy / length * amount * 0.55))
            return out

        body = wobbled("body", wobble)
        fill = self._rgba(color, alpha)
        pad = blur * 2.5 + 4
        self._draw_local(body, pad, lambda d, off: d.polygon(
            [(x + off[0], y + off[1]) for x, y in body], fill=fill), blur)

        if edge > 0:
            rim = wobbled("rim", wobble * 1.7)
            darker = shade(color, 0.18)
            color_edge = self._rgba(darker, edge)
            width = max(1, int(round(blur * 0.55)))
            closed = rim + [rim[0]]
            self._draw_local(closed, pad, lambda d, off: d.line(
                [(x + off[0], y + off[1]) for x, y in closed],
                fill=color_edge, width=width, joint="curve"), blur * 0.5)

    def blob(self, center: tuple[float, float], radius: float, color, *,
             alpha: float = 0.6, blur: float = 5.0, squash: float = 1.0,
             seed: str = "blob", wobble: float = 0.14, edge: Optional[float] = None) -> None:
        """圆形色团（云、树冠、月亮、脑袋、星星）。"""
        if radius < 0.6:
            return
        cx, cy = center
        count = 12
        pts = []
        for index in range(count):
            angle = index / count * math.tau
            r = radius * (1.0 + (hash01(f"{seed}{index}") - 0.5) * 2 * wobble)
            pts.append((cx + math.cos(angle) * r,
                        cy + math.sin(angle) * r * squash))
        self.wash(pts, color, alpha=alpha, blur=blur, wobble=0.0, seed=seed,
                  edge=min(0.5, alpha * 0.6) if edge is None else edge)

    def ink(self, points: Sequence[tuple[float, float]], color=INK, *,
            width: float = 3.0, alpha: float = 0.85, boil: float = 0.9,
            t: float = 0.0, seed: str = "ink", closed: bool = False,
            taper: bool = True) -> None:
        """墨线：会沸腾的手绘线，起笔重收笔轻。"""
        pts = list(points)
        if len(pts) < 2:
            return
        if closed:
            pts = pts + [pts[0]]

        shaken = []
        for index, (x, y) in enumerate(pts):
            shaken.append((x + jit(f"{seed}{index}x", t, boil),
                           y + jit(f"{seed}{index}y", t, boil)))

        total = len(shaken) - 1
        segments = []
        for index in range(total):
            x0, y0 = shaken[index]
            x1, y1 = shaken[index + 1]
            if taper:
                k = index / max(1, total)
                w = width * (0.55 + 0.65 * math.sin(math.pi * clamp(k)))
            else:
                w = width
            segments.append((x0, y0, x1, y1, max(1, int(round(w)))))

        fill = self._rgba(color, alpha)
        pad = max(6.0, width * 2 + boil * 2)

        def _stroke(d, off):
            for x0, y0, x1, y1, w in segments:
                d.line([(x0 + off[0], y0 + off[1]), (x1 + off[0], y1 + off[1])],
                       fill=fill, width=w, joint="curve")

        self._draw_local(shaken, pad, _stroke, 0.7)

    def glow(self, center: tuple[float, float], radius: float, color, *,
             strength: float = 0.8, squash: float = 1.0) -> None:
        """加色的光（加法混合，避免黄光盖蓝变绿）。

        必须**按遮罩加权**再加：早期直接把整块纯色 add 上去，遮罩只用在 alpha 上，
        结果每个光点都糊成一块纯白（车站那张整片发白就是它）。
        """
        if strength <= 0.01 or radius < 2:
            return
        size = int(radius * 2)
        if size < 4:
            return
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).ellipse([0, 0, size - 1, size - 1], fill=255)
        mask = mask.filter(ImageFilter.GaussianBlur(max(1.0, radius * 0.42)))
        h = max(2, int(size * squash))
        if squash != 1.0:
            mask = mask.resize((size, h), Image.BILINEAR)

        cx = int(center[0] - size / 2)
        cy = int(center[1] - h / 2)
        x0, y0 = max(0, cx), max(0, cy)
        x1, y1 = min(self.w, cx + size), min(self.h, cy + h)
        if x1 - x0 < 2 or y1 - y0 < 2:
            return

        weight = np.asarray(mask.crop((x0 - cx, y0 - cy, x1 - cx, y1 - cy)),
                            dtype=np.float32) / 255.0
        # 注意单位：weight 是 0..1 的**比例**，直接乘颜色（0..255）。
        # 早期这里多乘了一个 255，于是每个光点都加爆成纯白。
        weight = weight[:, :, None] * clamp(strength)

        region = np.asarray(self.layer.crop((x0, y0, x1, y1)), dtype=np.float32)
        rgb = region[:, :, :3] + weight * np.array(
            [float(color[0]), float(color[1]), float(color[2])], dtype=np.float32)
        np.clip(rgb, 0, 255, out=rgb)
        # 透明区域不能被光「点实」：alpha 取「原来的 + 一点」，不然画面会被
        # 一串互相叠加的加法糊成白块（车站那版整片发白就是这么来的）
        alpha_add = weight[:, :, 0] * 0.10
        region[:, :, :3] = rgb
        region[:, :, 3] = np.clip(region[:, :, 3] + alpha_add, 0, 255)
        self.layer.paste(Image.fromarray(region.astype(np.uint8), "RGBA"), (x0, y0))
        self.draw = ImageDraw.Draw(self.layer)

    def shade_area(self, points: Sequence[tuple[float, float]], color,
                   alpha: float = 0.35, blur: float = 22.0) -> None:
        """大片压暗/压亮（前景剪影、夜里压暗地面）。"""
        if len(points) < 3:
            return
        pts = list(points)
        fill = self._rgba(color, alpha)
        self._draw_local(pts, blur * 2.5,
                         lambda d, off: d.polygon(
                             [(x + off[0], y + off[1]) for x, y in pts], fill=fill),
                         blur)

    def rain(self, *, t: float, count: int = 90, slant: float = 0.28,
             color=(226, 236, 248), alpha: float = 0.5, seed: str = "rain",
             speed: float = 520.0,
             area: Optional[tuple[float, float, float, float]] = None,
             width: float = 2.0) -> None:
        """雨丝：位置由 t 闭式算，不靠逐帧累加。"""
        x0, y0, x1, y1 = area or (0, -40, self.w, self.h + 60)
        span = y1 - y0 + 160
        segs = []
        for index in range(count):
            bx = hash_range(f"{seed}{index}x", x0, x1)
            length = hash_range(f"{seed}{index}l", 26, 78)
            fall = (hash01(f"{seed}{index}s") * span
                    + t * speed * hash_range(f"{seed}{index}v", 0.8, 1.5))
            y = y0 + (fall % span) - 40
            x = bx + (y - y0) * slant
            segs.append((x, y, x - length * slant, y - length,
                         self._rgba(color,
                                    alpha * hash_range(f"{seed}{index}a", 0.5, 1.0)),
                         max(1, int(width))))

        def _draw(d, off):
            for sx, sy, ex, ey, fill, w in segs:
                d.line([(sx + off[0], sy + off[1]), (ex + off[0], ey + off[1])],
                       fill=fill, width=w)

        pts = [(s[0], s[1]) for s in segs] + [(s[2], s[3]) for s in segs]
        self._draw_local(pts, 8, _draw, 1.1)

    def text(self, xy: tuple[float, float], content: str, size: int = 40, *,
             color=INK, alpha: float = 1.0, anchor: str = "mm",
             bold: bool = True, halo: float = 0.0,
             halo_color=CREAM) -> None:
        """写字。``halo`` 是浅色描边（压在水彩背景上才读得清）。"""
        if not content or alpha <= 0.01:
            return
        fnt = font(size, bold=bold)
        box = self.draw.textbbox((0, 0), content, font=fnt)
        pad = halo * 3 + size * 0.4 + 6
        pts = [(xy[0] - box[2] - pad, xy[1] - box[3] - pad),
               (xy[0] + box[2] + pad, xy[1] + box[3] + pad)]
        fill = self._rgba(color, alpha)
        halo_fill = self._rgba(halo_color, alpha * 0.85)

        def _draw(d, off):
            pos = (xy[0] + off[0], xy[1] + off[1])
            if halo > 0:
                d.text(pos, content, font=fnt, fill=halo_fill, anchor=anchor,
                       stroke_width=int(halo), stroke_fill=halo_fill)
            d.text(pos, content, font=fnt, fill=fill, anchor=anchor)

        self._draw_local(pts, 4, _draw, 0.0)

    def text_width(self, content: str, size: int, *, bold: bool = True) -> float:
        fnt = font(size, bold=bold)
        box = self.draw.textbbox((0, 0), content, font=fnt)
        return float(box[2] - box[0])

    # -- 收尾 -------------------------------------------------

    def finish(self, *, vignette: float = 0.20, grain: float = 1.0) -> Image.Image:
        """图层合到纸上，压一点暗角，加纸纹。"""
        out = Image.alpha_composite(self.base.convert("RGBA"), self.layer)

        if vignette > 0:
            mask = Image.new("L", (self.w, self.h), 0)
            md = ImageDraw.Draw(mask)
            ix, iy = self.w * 0.10, self.h * 0.10
            md.ellipse([-ix, -iy, self.w + ix, self.h + iy], fill=255)
            mask = mask.filter(ImageFilter.GaussianBlur(min(self.w, self.h) * 0.09))
            dark = Image.new("RGBA", (self.w, self.h), (26, 20, 34, 255))
            dark.putalpha(mask.point(lambda v: int((255 - v) * vignette)))
            out = Image.alpha_composite(out, dark)

        result = out.convert("RGB")
        if grain > 0:
            result = _apply_grain(result, grain)
        return result


_GRAIN_CACHE: dict[tuple[int, int], np.ndarray] = {}
_LUT_CACHE: dict[tuple[float, float], np.ndarray] = {}


def _curve_lut(contrast: float, lift: float) -> np.ndarray:
    """调色 LUT：S 形对比 + 提亮暗部（水彩片的「洗过一遍」的观感）。"""
    key = (round(contrast, 3), round(lift, 3))
    cached = _LUT_CACHE.get(key)
    if cached is not None:
        return cached
    x = np.arange(256, dtype=np.float32) / 255.0
    # 以 0.5 为轴的 S 曲线：contrast>1 拉对比，<1 压平
    y = 0.5 + (x - 0.5) * contrast
    y = np.clip(y, 0.0, 1.0)
    # 暗部提一点，别让阴影死黑（纸上没有纯黑）
    y = y + (1.0 - y) * 0.0 + lift * (1.0 - y) ** 2 * 0.5
    lut = np.clip(y * 255.0, 0, 255).astype(np.uint8)
    _LUT_CACHE[key] = lut
    return lut


def grade(image: Image.Image, *, contrast: float = 1.0, lift: float = 0.0,
          saturation: float = 1.0) -> Image.Image:
    """整幅调色：对比 + 暗部 + 饱和。所有镜头共用一条，片子才像一套的。"""
    if abs(contrast - 1.0) < 1e-3 and lift < 1e-3 and abs(saturation - 1.0) < 1e-3:
        return image
    lut = _curve_lut(contrast, lift)
    arr = np.asarray(image)
    out = lut[arr]
    if abs(saturation - 1.0) > 1e-3:
        work = out.astype(np.float32)
        grey = (0.299 * work[:, :, 0] + 0.587 * work[:, :, 1]
                + 0.114 * work[:, :, 2])[:, :, None]
        work = grey + (work - grey) * saturation
        out = np.clip(work, 0, 255).astype(np.uint8)
    return Image.fromarray(out, "RGB")


def _apply_grain(image: Image.Image, strength: float) -> Image.Image:
    size = image.size
    noise = _GRAIN_CACHE.get(size)
    if noise is None:
        rng = np.random.default_rng(20240501)
        noise = rng.normal(0, 1.0, (size[1], size[0], 1)).astype(np.float32)
        _GRAIN_CACHE[size] = noise
    arr = np.asarray(image).astype(np.float32)
    arr += noise * (4.5 * strength)
    np.clip(arr, 0, 255, out=arr)
    return Image.fromarray(arr.astype(np.uint8), "RGB")


# ---------------------------------------------------------------- 常用形状

def rect_points(x0: float, y0: float, x1: float, y1: float):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def ellipse_points(cx: float, cy: float, rx: float, ry: float, count: int = 20):
    return [(cx + math.cos(i / count * math.tau) * rx,
             cy + math.sin(i / count * math.tau) * ry) for i in range(count)]


def arc_points(cx: float, cy: float, rx: float, ry: float,
               start: float, end: float, count: int = 18):
    return [(cx + math.cos(start + (end - start) * i / (count - 1)) * rx,
             cy + math.sin(start + (end - start) * i / (count - 1)) * ry)
            for i in range(count)]


def hill_points(width: float, base_y: float, amplitude: float,
                seed: str = "hill", count: int = 9, phase: float = 0.0):
    """远山的起伏轮廓（闭合到画面底部）。"""
    pts = []
    for index in range(count + 1):
        x = width * index / count
        h = (hash01(f"{seed}{index}") - 0.5) * 2 * amplitude
        wave = math.sin(index * 1.7 + phase) * amplitude * 0.45
        pts.append((x, base_y + h + wave))
    pts.append((width, base_y + amplitude * 3))
    pts.append((0, base_y + amplitude * 3))
    return pts
