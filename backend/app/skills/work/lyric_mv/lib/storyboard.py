"""分镜表（可读版）：把 plan 打印成 STORYBOARD.md，方便人工核对与改需求。

产物：任务目录里的 ``STORYBOARD.md``——逐句写清时间、镜头、地点/事件、读点。
改需求时先看它，再决定是改分镜还是换画质重渲。
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterable, Optional

#: 镜头名 → 中文说明（写分镜表用）
SHOT_LABELS = {
    "title": "片头 · 小镇远景 + 歌名",
    "field_hold": "麦田牵手 · 并肩走",
    "field_walk": "麦田前行 · 半身跟拍",
    "field_stars": "麦田仰头 · 星空",
    "girl_close": "女孩特写 · 害羞低头",
    "letter": "屋里 · 录取通知单",
    "boy_close": "男孩特写 · 皱眉",
    "two_backs": "两个背影 · 望小镇",
    "boy_alone": "男孩独站 · 她走远",
    "night_stars": "夜空 · 流星",
    "city_walk": "大城市白天 · 拖箱前行",
    "city_window": "城市夜窗 · 她一个人",
    "station": "车站 · 火车进站",
    "station_night": "雨夜车站 · 车头吐烟",
    "train_window": "车窗雨 · 玻璃里的脸",
    "office": "办公室 · 落地窗",
    "constellation": "星空 · 星座与花",
    "home_return": "归乡 · 麦田重逢",
    "outro": "尾奏 · 麦田空镜",
}

#: v2 的 71 个镜头。分镜表要能直接读出「这一镜在拍什么」，
#: 光给英文名字（``suitcase_close``）人工核对时还得回去查代码。
SHOT_LABELS_V2 = {
    # 前奏
    "sky_dawn": "天光 · 云压过来，山脊亮起来",
    "town_wide": "小镇全景 · 屋顶炊烟树梢",
    "road_walk": "田埂小路 · 麦穗扫过前景",
    "window_light": "木窗 · 纱帘鼓起，光斑晃墙",
    "title_card": "歌名 · 压在麦田远景上",
    # 主歌1
    "hands_close": "牵手特写 · 手指扣紧",
    "girl_close": "她低头 · 腮红睫毛",
    "look_up": "她抬头 · 星子一颗颗亮",
    "field_wide": "麦田远景 · 两个人很小",
    "field_walk": "并肩走 · 跟拍",
    "letter_hands": "手伸向通知单 · 指尖碰到纸边",
    "letter_close": "通知单特写 · 红章折痕",
    "boy_close": "男孩的脸 · 眉头皱起",
    # 副歌1
    "two_backs_wide": "两个背影 · 麦田尽头",
    "two_backs_mid": "中景 · 肩膀挨着",
    "hand_let_go": "手松开 · 手指一根根分开",
    "boy_back": "他一个人 · 背影",
    "girl_walk_away": "她走远 · 从大变小",
    "stars_wide": "夜空全景 · 银河流星",
    "constellation_draw": "星座 · 连成房子轮廓",
    "constellation_bloom": "星座 · 收成一朵花",
    "moon_close": "月亮特写 · 环形山光晕",
    "boy_look_up": "他仰头 · 眼里映星",
    "field_night_wide": "麦田夜景 · 暗蓝麦浪",
    # 主歌2
    "city_enter": "进城 · 高楼压过来",
    "city_crowd": "人潮 · 她夹在中间",
    "suitcase_close": "行李箱特写 · 轮子碾地砖",
    "city_window_wide": "夜窗全景 · 整城灯火",
    "city_window_rain": "玻璃雨 · 灯光拉成竖条",
    "girl_window_close": "她的侧脸 · 窗光勾轮廓",
    # 副歌2
    "rain_street": "雨夜街头 · 路灯在水里化开",
    "umbrella_close": "伞面特写 · 雨点砸布",
    "puddle_reflect": "水洼倒影 · 被脚步踩碎",
    "phone_screen": "手机屏幕 · 停在发送键",
    "subway_pass": "地铁掠过 · 车窗一格格",
    "escalator": "电梯往下 · 台阶往上滑",
    "train_depart": "火车开走 · 车尾变小",
    "platform_empty": "空月台 · 灯管在闪",
    "smoke_close": "车头吐烟 · 被灯照亮",
    "rail_recede": "铁轨延伸 · 并成一点",
    "signal_light": "信号灯 · 红光在雨里晕开",
    # 间奏2
    "station_wide": "车站全景 · 火车进站",
    "train_window_face": "车窗里的脸 · 泪痕",
    "hands_on_glass": "手贴玻璃 · 掌心压出雾",
    "office_wide": "办公室全景 · 整城灯火",
    "office_desk": "办公桌 · 铭牌盆栽文件",
    "office_girl": "她站在窗前 · 套装发髻",
    # 副歌3
    "field_reunion_wide": "麦田重逢 · 两边走进来",
    "field_reunion_run": "跑起来 · 麦穗被撞开",
    "embrace_close": "抱在一起 · 肩膀和手",
    "sunset_wide": "夕阳全景 · 天烧成橘红",
    "silhouette_close": "逆光剪影 · 一圈金边",
    "wheat_gold": "麦浪金黄 · 每根穗都发光",
    # 尾声
    "walk_together": "并肩走 · 影子拉长",
    "hands_hold_close": "牵着的手 · 慢慢晃",
    "sunset_deep": "夕阳更深 · 橘红转紫红",
    "town_dusk": "小镇远景 · 灯一盏盏亮",
    "road_dusk": "回家的路 · 土路延伸",
    "stars_rise": "星星出来 · 天转深蓝",
    "moon_rise": "月亮升起 · 爬上来",
    "field_dark": "麦田入夜 · 暗色的海",
    "window_lit": "一扇窗亮着 · 暖黄",
    "chimney_smoke": "炊烟 · 被风吹斜",
    "path_night": "小路夜 · 月光照纹理",
    "silhouette_night": "两个剪影 · 头顶是星",
    "field_far": "拉远 · 人越来越小",
    "sky_night_wide": "只剩天 · 满天星",
    # 尾奏
    "two_backs_dusk": "两个背影 · 望着小镇",
    "wheat_wind": "麦浪 · 被风吹倒又立起",
    "title_fade": "歌名淡出 · 压在麦田上",
    "fade_out": "最后一个画面 · 慢慢暗下去",
}


def _fmt_time(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    return f"{int(seconds // 60):02d}:{seconds % 60:05.2f}"


def storyboard_markdown(plan: list[dict], subs: list[dict], *, title: str = "",
                        total: float = 0.0, audio: str = "",
                        notes: Optional[Iterable[str]] = None) -> str:
    """生成 STORYBOARD.md 的正文。"""
    lines: list[str] = []
    lines.append(f"# {title or '歌词 MV'} · 分镜表")
    lines.append("")
    if total:
        lines.append(f"- 总长：{_fmt_time(total)}（{total:.1f}s）")
    if audio:
        lines.append(f"- 配乐：`{audio}`")
    lines.append(f"- 镜头数：{len(plan)}")
    lines.append(f"- 字幕句数：{len(subs)}")
    lines.append("")
    lines.append("> 画面按**事件**分镜，不是按关键词换背景。每镜都写清读点：")
    lines.append("> 观众先看到什么、再看到什么。")
    lines.append("")
    lines.append("| # | 时间 | 段落 | 镜头 | 画面 | 这一镜要读到的 | 歌词 |")
    lines.append("|---|---|---|---|---|---|---|")
    for index, shot in enumerate(plan, 1):
        shot_key = str(shot.get("shot") or "")
        label = (SHOT_LABELS_V2.get(shot_key) or SHOT_LABELS.get(shot_key)
                 or shot_key)
        lyric = " / ".join(str(t) for t in shot.get("lines_text") or [])
        if len(lyric) > 42:
            lyric = lyric[:41] + "…"
        note = str(shot.get("note") or "")
        section = str(shot.get("section") or "")
        lines.append(
            f"| {index} | {_fmt_time(shot['start'])}–{_fmt_time(shot['end'])} "
            f"| {section} | `{shot_key}` | {label} | {note} | {lyric} |")
    if notes:
        lines.append("")
        lines.append("## 备注")
        for note in notes:
            lines.append(f"- {note}")
    lines.append("")
    return "\n".join(lines)


def write_storyboard(path: Path, plan: list[dict], subs: list[dict], **kwargs) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(storyboard_markdown(plan, subs, **kwargs), encoding="utf-8")
    return path
