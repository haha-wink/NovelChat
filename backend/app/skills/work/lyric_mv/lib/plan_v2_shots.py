"""分镜表 v2 的数据部分：87 个镜头。

## 为什么要重做

v1 是「一个事件 = 一个镜头」：24 个镜头撑 295 秒，**平均 12.3 秒一镜**。
huashu-art-motion 的镜头标准是 **2–6 秒一镜**，并且明确把「每镜同一个动作」
「死背景」「空画面」列为最常见的做坏方式。观众看到的是「一张图挂十几秒」，
所以节奏慢、画面重复。

## v2 的做法

1. **一镜一个动作**：不是「麦田牵手」一个 13 秒镜头，而是
   「走近 → 牵手特写 → 抬头 → 麦浪 → 远景」五个 3–5 秒的镜头。
2. **相邻镜头换构图**：同一场景连续两镜必须换景别或换视角。
3. **每个副歌用不同场景**：v1 三次副歌全是星空/星座（23 对相似镜头），
   v2 每段副歌给独立的事件线——副歌1 麦田离别、副歌2 雨夜城市、副歌3 重逢。
4. **前奏拆碎**：25 秒的前奏拆成 5 个 5 秒镜头，交代天光、小镇、田埂、窗、歌名。

## 字段

``id`` 前缀决定属于哪一段（in_ 前奏 / v1_ 主歌1 / c1_ 副歌1 / v2_ 主歌2 /
c2_ 副歌2 / b2_ 间奏2 / c3_ 副歌3 / o 尾声 / t 尾奏）。
``shot`` 用哪类镜头，``mood`` 配色，``dur`` 目标时长，``note`` 这一镜要读到什么。
"""

from __future__ import annotations

#: 一镜 2–6 秒是硬标准；按段落情绪微调。
#: 副歌 3–4 秒（快），主歌 4–6 秒（中），前奏/尾奏 5–6 秒（慢但不拖）。
SHOT_DURATION = {
    "chorus": 3.2,
    "verse": 4.8,
    "intro": 5.5,
    "bridge": 4.2,
    "outro": 5.0,
    "tail": 5.5,
}

#: 段落起止（来自 BEATS.md 实测值，154.2 BPM）
SECTIONS = [
    {"name": "前奏", "start": 0.0, "end": 25.0, "kind": "intro"},
    {"name": "主歌1", "start": 25.0, "end": 49.0, "kind": "verse"},
    {"name": "副歌1", "start": 49.0, "end": 87.0, "kind": "chorus"},
    {"name": "主歌2", "start": 87.0, "end": 112.0, "kind": "verse"},
    {"name": "副歌2", "start": 112.0, "end": 149.0, "kind": "chorus"},
    {"name": "间奏2", "start": 149.0, "end": 174.0, "kind": "bridge"},
    {"name": "副歌3", "start": 174.0, "end": 194.0, "kind": "chorus"},
    {"name": "尾声", "start": 194.0, "end": 265.0, "kind": "outro"},
    {"name": "尾奏", "start": 265.0, "end": 295.67, "kind": "tail"},
]

#: id 前缀 → 段落序号
PREFIX_SECTION = {
    "in_": 0, "v1_": 1, "c1_": 2, "v2_": 3,
    "c2_": 4, "b2_": 5, "c3_": 6, "o": 7, "t": 8,
}

#: 87 个镜头。``dur`` 是目标时长，实际会按段落长度等比缩放。
SHOTS_V2: list[dict] = [
    # ------------------------------------------------------------ 前奏 0–25（5 镜）
    {"id": "in_sky", "shot": "sky_dawn", "mood": "memory", "dur": 5,
     "note": "天光：云从左边压过来，远处山脊一点点亮"},
    {"id": "in_town", "shot": "town_wide", "mood": "memory", "dur": 5,
     "note": "小镇全景：屋顶、炊烟、树梢在风里摆"},
    {"id": "in_road", "shot": "road_walk", "mood": "memory", "dur": 5,
     "note": "田埂小路：麦穗从前景扫过，露水反光"},
    {"id": "in_window", "shot": "window_light", "mood": "memory", "dur": 5,
     "note": "木窗：纱帘被风鼓起，光斑在墙上晃"},
    {"id": "in_title", "shot": "title_card", "mood": "memory", "dur": 5,
     "title": "小镇姑娘", "subtitle": "陶喆 · David Tao",
     "note": "歌名压在麦田远景上，不是居中字卡"},

    # ------------------------------------------------------------ 主歌1 25–49（5 镜）
    {"id": "v1_hands", "shot": "hands_close", "mood": "memory", "dur": 5,
     "at": "跟你手牵手",
     "note": "两只手牵着：手指扣紧，麦秆从手边扫过"},
    {"id": "v1_shy", "shot": "girl_close", "mood": "memory", "dur": 5,
     "at": "都不敢抬头",
     "note": "她低头害羞：腮红、睫毛、头发被风吹到脸前"},
    {"id": "v1_stars", "shot": "look_up", "mood": "night", "dur": 5,
     "at": "看着天上的星星",
     "note": "她抬头看天：下巴抬高，天上星子一颗颗亮"},
    {"id": "v1_pure", "shot": "field_wide", "mood": "memory", "dur": 5,
     "note": "麦田远景：两个人很小，风吹出一整片麦浪"},
    {"id": "v1_walk", "shot": "field_walk", "mood": "memory", "dur": 4,
     "note": "并肩往前走：跟拍，麦穗从镜头前掠过"},

    # ------------------------------------------------------------ 通知单 37–49（3 镜）
    {"id": "v1_letter", "shot": "letter_hands", "mood": "dawn", "dur": 4,
     "at": "收到上榜的通知单",
     "note": "手伸向桌上的通知单：指尖碰到纸边"},
    {"id": "v1_paper", "shot": "letter_close", "mood": "dawn", "dur": 4,
     "at": "为你而高兴",
     "note": "通知单特写：红章、折痕、纸的纤维"},
    {"id": "v1_boyface", "shot": "boy_close", "mood": "dawn", "dur": 4,
     "at": "只好就放你走",
     "note": "男孩的脸：眉头皱起来，眼睛垂下去"},

    # ------------------------------------------------------------ 副歌1 49–87（11 镜）
    {"id": "c1_a1", "shot": "two_backs_wide", "mood": "night", "dur": 3.5,
     "at": "不明白不明白",
     "note": "两个背影：麦田尽头，天色正在暗"},
    {"id": "c1_a2", "shot": "two_backs_mid", "mood": "night", "dur": 3.5,
     "note": "中景：两个人的肩膀挨着，风吹动衣角"},
    {"id": "c1_a3", "shot": "hand_let_go", "mood": "night", "dur": 3.5,
     "at": "舍不得这个爱",
     "note": "手松开：手指一根根分开，慢动作"},
    {"id": "c1_b1", "shot": "boy_back", "mood": "night", "dur": 3.5,
     "note": "他一个人站着：背影，麦浪在腿边"},
    {"id": "c1_b2", "shot": "girl_walk_away", "mood": "night", "dur": 3.5,
     "note": "她越走越远：从大变小，最后成一个点"},
    {"id": "c1_b3", "shot": "stars_wide", "mood": "night", "dur": 3.5,
     "note": "夜空全景：银河斜着铺开，流星划一道"},
    {"id": "c1_c1", "shot": "constellation_draw", "mood": "night", "dur": 3.5,
     "note": "星子被连起来：一笔一笔连成房子轮廓"},
    {"id": "c1_c2", "shot": "constellation_bloom", "mood": "night", "dur": 3.5,
     "note": "星座收成一朵花：花瓣一层层打开"},
    {"id": "c1_c3", "shot": "moon_close", "mood": "night", "dur": 3.5,
     "note": "月亮特写：月面的环形山、边缘的光晕"},
    {"id": "c1_c4", "shot": "boy_look_up", "mood": "night", "dur": 3.5,
     "note": "他仰头：眼睛里映着星"},
    {"id": "c1_c5", "shot": "field_night_wide", "mood": "night", "dur": 3.5,
     "note": "麦田夜景全景：暗蓝的麦浪，远处一点灯火"},

    # ------------------------------------------------------------ 主歌2 87–112（6 镜）
    {"id": "v2_city_in", "shot": "city_enter", "mood": "cityday", "dur": 4,
     "at": "一个小镇的姑娘到了大城市",
     "note": "进城：高楼从画面两侧压过来"},
    {"id": "v2_crowd", "shot": "city_crowd", "mood": "cityday", "dur": 4,
     "note": "人潮：无数背影从镜头前走过，她夹在中间"},
    {"id": "v2_suitcase", "shot": "suitcase_close", "mood": "cityday", "dur": 4,
     "at": "忙乱又吵的环境",
     "note": "行李箱特写：轮子碾过地砖，箱子在抖"},
    {"id": "v2_window_night", "shot": "city_window_wide", "mood": "city", "dur": 4.5,
     "note": "夜窗全景：整座城的灯，她站在窗前"},
    {"id": "v2_window_rain", "shot": "city_window_rain", "mood": "city", "dur": 4.5,
     "note": "玻璃雨：水珠往下滑，把灯光拉成竖条"},
    {"id": "v2_alone", "shot": "girl_window_close", "mood": "city", "dur": 4,
     "note": "她的侧脸：窗光勾出轮廓，眼里有反光"},

    # ------------------------------------------------------------ 副歌2 112–149（11 镜）
    {"id": "c2_a1", "shot": "rain_street", "mood": "stationnight", "dur": 3.5,
     "at": "站在火车站",
     "note": "雨夜街头：路灯在水里化开，行人撑伞跑过"},
    {"id": "c2_a2", "shot": "umbrella_close", "mood": "stationnight", "dur": 3.5,
     "note": "伞面特写：雨点砸在布上，水花四溅"},
    {"id": "c2_a3", "shot": "puddle_reflect", "mood": "stationnight", "dur": 3.5,
     "note": "水洼倒影：霓虹在水里晃，被脚步踩碎"},
    {"id": "c2_b1", "shot": "phone_screen", "mood": "city", "dur": 3.5,
     "note": "手机屏幕：亮着的对话框，手指停在发送键"},
    {"id": "c2_b2", "shot": "subway_pass", "mood": "city", "dur": 3.5,
     "at": "透过玻璃窗",
     "note": "地铁驶过：车窗一格格掠过，光扫过她的脸"},
    {"id": "c2_b3", "shot": "escalator", "mood": "city", "dur": 3.5,
     "note": "扶梯上行：她往下走，人群往上"},
    {"id": "c2_c1", "shot": "train_depart", "mood": "station", "dur": 3.5,
     "note": "火车出站：车厢一节节加速，站台在退"},
    {"id": "c2_c2", "shot": "platform_empty", "mood": "station", "dur": 3.5,
     "note": "空站台：只剩他一个人，风把纸吹起来"},
    {"id": "c2_c3", "shot": "smoke_close", "mood": "stationnight", "dur": 3.5,
     "at": "车头依然吐着烟",
     "note": "车头吐烟：黑烟往上翻，被灯光照亮"},
    {"id": "c2_c4", "shot": "rail_recede", "mood": "stationnight", "dur": 3.5,
     "note": "铁轨延伸：两条线在远处并成一点"},
    {"id": "c2_c5", "shot": "signal_light", "mood": "stationnight", "dur": 3.5,
     "note": "信号灯：红光在雨里晕开，一明一暗"},

    # ------------------------------------------------------------ 间奏2 149–174（6 镜）
    {"id": "b2_station", "shot": "station_wide", "mood": "station", "dur": 4,
     "note": "车站全景：火车进站，月台上人很少"},
    {"id": "b2_window_tears", "shot": "train_window_face", "mood": "stationnight", "dur": 4,
     "note": "车窗里的脸：玻璃反光叠在她脸上，泪痕"},
    {"id": "b2_hands_glass", "shot": "hands_on_glass", "mood": "stationnight", "dur": 4,
     "note": "手贴在玻璃上：掌心压出雾，慢慢散开"},
    {"id": "b2_office", "shot": "office_wide", "mood": "office", "dur": 4.5,
     "at": "成了大经理",
     "note": "办公室全景：落地窗，整城灯火铺满"},
    {"id": "b2_office_desk", "shot": "office_desk", "mood": "office", "dur": 4.5,
     "note": "办公桌：铭牌、盆栽、一叠文件"},
    {"id": "b2_office_girl", "shot": "office_girl", "mood": "office", "dur": 4,
     "note": "她站在窗前：背影，套装，头发盘起来"},

    # ------------------------------------------------------------ 副歌3 174–194（6 镜）
    {"id": "c3_a1", "shot": "field_reunion_wide", "mood": "home", "dur": 3.5,
     "at": "不明白不明白",
     "note": "麦田重逢：两个人从两边走进画面"},
    {"id": "c3_a2", "shot": "field_reunion_run", "mood": "home", "dur": 3.5,
     "note": "跑起来：麦穗被撞开，衣服在风里鼓"},
    {"id": "c3_a3", "shot": "embrace_close", "mood": "home", "dur": 3.5,
     "note": "抱在一起：只拍肩膀和手，头发贴在脸上"},
    {"id": "c3_b1", "shot": "sunset_wide", "mood": "home", "dur": 3.5,
     "note": "夕阳全景：太阳贴着地平线，天烧成橘红"},
    {"id": "c3_b2", "shot": "silhouette_close", "mood": "home", "dur": 3.5,
     "note": "逆光剪影：两个人的轮廓，边缘一圈金边"},
    {"id": "c3_b3", "shot": "wheat_gold", "mood": "home", "dur": 3,
     "note": "麦浪金黄：逆光下每一根麦穗都在发光"},

    # ------------------------------------------------------------ 尾声 194–265（14 镜）
    {"id": "o1_walk", "shot": "walk_together", "mood": "home", "dur": 5,
     "note": "并肩走：跟拍，两个人的影子拉长"},
    {"id": "o2_hands", "shot": "hands_hold_close", "mood": "home", "dur": 5,
     "note": "牵着的手特写：手指交扣，慢慢晃"},
    {"id": "o3_sunset", "shot": "sunset_deep", "mood": "home", "dur": 5,
     "note": "夕阳更深：颜色从橘红转紫红"},
    {"id": "o4_town_far", "shot": "town_dusk", "mood": "home", "dur": 5,
     "note": "小镇远景：灯一盏盏亮起来"},
    {"id": "o5_road_home", "shot": "road_dusk", "mood": "home", "dur": 5,
     "note": "回家的路：土路延伸，两边是麦田"},
    {"id": "o6_stars_rise", "shot": "stars_rise", "mood": "night", "dur": 5,
     "note": "星星出来：天从橘红转深蓝，星子一颗颗冒"},
    {"id": "o7_moon_rise", "shot": "moon_rise", "mood": "night", "dur": 5,
     "note": "月亮升起：从地平线一点点爬上来"},
    {"id": "o8_field_dark", "shot": "field_dark", "mood": "night", "dur": 5,
     "note": "麦田入夜：麦浪变成暗色的海"},
    {"id": "o9_window_lit", "shot": "window_lit", "mood": "night", "dur": 5,
     "note": "一扇窗亮着：远处小镇的窗，暖黄的"},
    {"id": "o10_smoke", "shot": "chimney_smoke", "mood": "night", "dur": 5,
     "note": "炊烟：屋顶的烟慢慢升，被风吹斜"},
    {"id": "o11_path", "shot": "path_night", "mood": "night", "dur": 5,
     "note": "小路夜：月光照出土路的纹理"},
    {"id": "o12_silhouette_two", "shot": "silhouette_night", "mood": "night", "dur": 5,
     "note": "两个剪影：站在麦田里，头顶是星"},
    {"id": "o13_far_away", "shot": "field_far", "mood": "night", "dur": 6,
     "note": "拉远：两个人越来越小，麦田越来越大"},
    {"id": "o14_sky_only", "shot": "sky_night_wide", "mood": "night", "dur": 6,
     "note": "只剩天：麦田压到画面底边，满天星"},

    # ------------------------------------------------------------ 尾奏 265–296（6 镜）
    {"id": "t1_back_wide", "shot": "two_backs_dusk", "mood": "home", "dur": 5,
     "note": "两个背影：站在麦田里望着小镇"},
    {"id": "t2_hand", "shot": "hands_hold_close", "mood": "home", "dur": 5,
     "note": "手：握着，轻轻晃一下"},
    {"id": "t3_wheat_wind", "shot": "wheat_wind", "mood": "home", "dur": 5,
     "note": "麦浪：一整片被风吹倒又立起来"},
    {"id": "t4_town_lights", "shot": "town_dusk", "mood": "home", "dur": 5,
     "note": "小镇灯火：窗户一格格亮"},
    {"id": "t5_title_out", "shot": "title_fade", "mood": "home", "dur": 5,
     "at": "小镇姑娘",
     "outro": "小镇姑娘",
     "note": "歌名淡出：压在麦田上，不是黑底白字"},
    {"id": "t6_black", "shot": "fade_out", "mood": "home", "dur": 6,
     "fade": "dusk",
     "note": "最后一个画面慢慢暗下去，不留纯黑"},
]
