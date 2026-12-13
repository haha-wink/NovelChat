"""节拍驱动：把 BEATS 数据变成画面能用的参数。

分镜和渲染都从这里取：
* ``section_at(t)``：这一秒属于主歌/副歌/间奏/尾奏，给强度和配色；
* ``pulse(t)``：重拍脉冲（0..1），驱动「轻顿」和光效；
* ``build_up(t)``：副歌前的蓄力进度（0..1），驱动景别推近和切换加快。

设计原则（来自 BEATS.md 的实测数据）：
* 副歌 RMS 是主歌的 1.2 倍、前奏的 1.5 倍 —— 画面亮度/饱和要按这个比例抬；
* 重拍强度是连续的（0..1），不是「有/没有」，所以反馈幅度也连续；
* 蓄力只有 2 小节（3.1 秒），太长会显得拖。
"""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Optional

#: 段落强度（0..1）。副歌 1.0、主歌 0.55、前奏/尾奏 0.3。
#: 数值来自 BEATS.md 的 RMS 相对值（副歌 1.49–1.63x，主歌 1.22x，前奏 1.0x），
#: 归一化后就是这个比例。
SECTION_INTENSITY = {
    "intro": 0.30,
    "verse": 0.55,
    "chorus": 1.00,
    "bridge": 0.65,
    "outro": 0.60,
    "tail": 0.25,
}

#: 段落配色强度：饱和倍率 / 亮度偏移。副歌最艳最亮。
SECTION_LOOK = {
    "intro": {"sat": 0.85, "light": -8, "contrast": 0.95},
    "verse": {"sat": 1.00, "light": 0, "contrast": 1.00},
    "chorus": {"sat": 1.45, "light": +14, "contrast": 1.12},
    "bridge": {"sat": 1.10, "light": +2, "contrast": 1.02},
    "outro": {"sat": 1.05, "light": -2, "contrast": 1.00},
    "tail": {"sat": 0.80, "light": -14, "contrast": 0.92},
}

#: 副歌前蓄力时长（秒）。2 小节 = 8 拍 × 0.389 = 3.11s
BUILD_UP = 3.11

#: 重拍脉冲的衰减时间（秒）。0.12s 内完成「放大-回落」。
PULSE_DECAY = 0.12


def load(path: str | Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


class BeatMap:
    """一首歌的节拍地图。"""

    def __init__(self, data: dict, sections: Optional[list[dict]] = None):
        self.data = data
        self.bpm = float(data.get("bpm") or 120)
        self.period = float(data.get("beat_period") or 60 / self.bpm)
        self.beats = data.get("beats") or []
        self.sections = sections or self._default_sections()

    def _default_sections(self) -> list[dict]:
        """默认段落表（《小镇姑娘》实测值）。"""
        return [
            {"name": "前奏", "start": 0.0, "end": 25.0, "kind": "intro"},
            {"name": "主歌1", "start": 25.0, "end": 49.0, "kind": "verse"},
            {"name": "副歌1", "start": 49.0, "end": 87.0, "kind": "chorus"},
            {"name": "间奏1", "start": 87.0, "end": 112.0, "kind": "bridge"},
            {"name": "副歌2", "start": 112.0, "end": 149.0, "kind": "chorus"},
            {"name": "间奏2", "start": 149.0, "end": 174.0, "kind": "bridge"},
            {"name": "副歌3", "start": 174.0, "end": 194.0, "kind": "chorus"},
            {"name": "尾声", "start": 194.0, "end": 265.0, "kind": "outro"},
            {"name": "尾奏", "start": 265.0, "end": 295.7, "kind": "tail"},
        ]

    # -- 查询 -------------------------------------------------

    def section_at(self, t: float) -> dict:
        for section in self.sections:
            if section["start"] <= t < section["end"]:
                return section
        return self.sections[-1] if t >= self.sections[-1]["end"] else self.sections[0]

    def kind_at(self, t: float) -> str:
        return str(self.section_at(t).get("kind") or "verse")

    def intensity_at(self, t: float) -> float:
        """这一段的基础强度（0..1）。"""
        return SECTION_INTENSITY.get(self.kind_at(t), 0.55)

    def look_at(self, t: float) -> dict:
        return SECTION_LOOK.get(self.kind_at(t), SECTION_LOOK["verse"])

    def beat_before(self, t: float) -> Optional[dict]:
        """t 之前（含）最近的一拍。

        含 t 本身很重要：渲染时经常正好取在拍点上（比如 78.66），
        不含的话 `pulse()` 会返回 0，重拍反馈就永远不触发。
        """
        last = None
        for beat in self.beats:
            if beat["t"] > t + 1e-6:
                break
            last = beat
        return last

    def pulse(self, t: float, *, floor: float = 0.82) -> float:
        """重拍脉冲：0..1，重拍瞬间接近 1，然后按指数衰减。

        ``floor`` 是「多弱的拍才不产生脉冲」——默认 0.82，
        也就是说只有强度前 ~18% 的拍会让画面动一下。

        实现上遍历所有拍而不是只找「最近一拍」：拍点有 ±3ms 的抖动，
        只取最近的话，t=33.585 会落到 33.59 前面，脉冲就丢了。
        """
        best = 0.0
        for beat in self.beats:
            delta = t - float(beat["t"])
            if delta < -0.02:
                break  # 拍点已过 t，后面的更远
            if delta > PULSE_DECAY * 3:
                continue
            impact = float(beat.get("impact") or 0)
            if impact < floor:
                continue
            decay = math.exp(-((delta / PULSE_DECAY) ** 2))
            value = decay * (impact - floor) / (1 - floor)
            if value > best:
                best = value
        return round(min(1.0, best), 4)

    def build_up(self, t: float) -> float:
        """副歌前蓄力进度：0（还早）→ 1（副歌第一拍）。"""
        for section in self.sections:
            if section.get("kind") != "chorus":
                continue
            start = float(section["start"])
            if start - BUILD_UP <= t < start:
                return round((t - (start - BUILD_UP)) / BUILD_UP, 4)
        return 0.0

    def next_chorus(self, t: float) -> Optional[float]:
        for section in self.sections:
            if section.get("kind") == "chorus" and float(section["start"]) > t:
                return float(section["start"])
        return None

    def heavy_beats(self, start: float, end: float, *,
                    floor: float = 0.85) -> list[dict]:
        """某段里的重拍。"""
        return [b for b in self.beats
                if start <= b["t"] < end and float(b.get("impact") or 0) >= floor]

    # -- 派生参数 ---------------------------------------------

    def shot_duration(self, t: float) -> float:
        """按段落给推荐镜头时长：副歌快、主歌中、前奏尾奏慢。"""
        kind = self.kind_at(t)
        if kind == "chorus":
            return 4.0
        if kind == "verse":
            return 8.0
        if kind in ("intro", "tail"):
            return 10.0
        return 7.0

    def zoom_at(self, t: float) -> float:
        """整幅缩放（重拍轻顿 + 蓄力推近）。

        返回 1.0 = 原尺寸；>1 = 放大。
        """
        zoom = 1.0
        # 重拍：0.04 的脉冲放大
        zoom += self.pulse(t) * 0.04
        # 蓄力：从 1.0 推到 1.06
        zoom += self.build_up(t) * 0.06
        return round(zoom, 4)

    def flash_at(self, t: float) -> float:
        """光效强度（0..1），副歌第一拍最亮。"""
        flash = 0.0
        # 重拍脉冲
        flash += self.pulse(t) * 0.35
        # 副歌刚进来那一下：额外爆一下
        for section in self.sections:
            if section.get("kind") != "chorus":
                continue
            delta = t - float(section["start"])
            if 0 <= delta < 0.6:
                flash += 0.55 * math.exp(-(delta / 0.22) ** 2)
        return round(min(1.0, flash), 4)


def from_file(path: str | Path) -> BeatMap:
    return BeatMap(load(path))


if __name__ == "__main__":
    import io
    import sys

    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                                  errors="replace")
    path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(
        "skills-dev/lyric_mv/review/audio/song.beats.json")
    bm = from_file(path)
    print(f'BPM {bm.bpm}  拍长 {bm.period}s  段落 {len(bm.sections)} 段')
    print()
    print(f'{"t":>7s} {"段落":6s} {"强度":>4s} {"脉冲":>5s} {"蓄力":>5s} {"缩放":>5s} {"闪光":>5s}')
    for t in [10, 30, 40, 45, 47, 48.5, 49.0, 49.2, 50, 60, 78.66, 90, 111,
              112.0, 145.21, 175, 194, 282.54, 290]:
        sec = bm.section_at(t)
        print(f'{t:7.2f} {sec["name"]:6s} {bm.intensity_at(t):4.2f} '
              f'{bm.pulse(t):5.3f} {bm.build_up(t):5.3f} '
              f'{bm.zoom_at(t):5.3f} {bm.flash_at(t):5.3f}')
