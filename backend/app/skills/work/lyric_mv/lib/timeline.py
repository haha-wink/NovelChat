"""分镜表：歌词 → 镜头序列。

一条分镜 = ``{shot, start, end, mood, ...}``。分镜不是按句平均切的，而是按**事件**
（麦田牵手 / 星空 / 通知单 / 车站 / 城市 / 归乡）切，一句歌词落在哪个事件里就跟着走。

匹配方式：**按叙事顺序往下走的光标**（cursor）。

* 事件表按歌曲的叙事顺序排好，每个事件写自己的触发词；
* 只有光标之后的行才会被认领，认领后光标前移；
* 这样「不明白不明白」这种重复 4 次的句子会依次落到第 1/2/3/4 个副歌事件上，
  而「小镇姑娘」也不会被片头抢走尾奏的那一句。

歌词匹配优先用**行内容**（关键词），匹配不上再顺着上一个事件走，
所以换一版 LRC（多一句少一句）也不会整体错位。
"""

from __future__ import annotations

import re
from typing import Iterable, Optional

#: 内置分镜（《小镇姑娘》）。按叙事顺序排，光标只往后走。
DEFAULT_PLAN: list[dict] = [
    {
        "id": "intro",
        "lines": ["词：", "曲：", "小镇姑娘 - 陶喆"],
        "shot": "title", "mood": "memory",
        "title": "小镇姑娘", "subtitle": "陶喆 · David Tao",
        "note": "片头：小镇远景、日出、歌名淡入（前奏 25 秒）",
    },
    {
        "id": "hand_in_hand",
        "lines": ["还记得多年前跟你手牵手", "你都害羞都不敢抬头"],
        "shot": "field_hold", "mood": "memory",
        "note": "麦田牵手：两人并肩走，手牵着，光尘和麦浪在动",
    },
    {
        "id": "stars_girl",
        "lines": ["只会傻傻的看着天上的星星", "你就是那么的纯静"],
        "shot": "field_stars", "mood": "night",
        "note": "她抬头看星星，星子一颗颗亮起来",
    },
    {
        "id": "letter",
        "lines": ["知道你收到上榜的通知单", "我的心里就变得很乱",
                  "不知为你而高兴还为自己忧愁"],
        "shot": "letter", "mood": "dawn",
        "note": "通知单：屋里的桌子，一只手伸过来拿起那张纸",
    },
    {
        "id": "let_go",
        "lines": ["只好就放你走"],
        "shot": "boy_alone", "mood": "memory",
        "note": "她走远，他一个人站着，手抬起又放下",
    },
    {
        "id": "chorus1_a",
        "lines": ["不明白不明白", "为什么我不能放得开", "舍不得这个爱",
                  "你是一生一世不会了解"],
        "shot": "two_backs", "mood": "dawn",
        "note": "副歌一：两个背影望着小镇，天色慢慢冷下来",
    },
    {
        "id": "chorus1_b",
        "lines": ["我明白我明白", "在我心中你永远存在"],
        "shot": "night_stars", "mood": "night",
        "note": "副歌一：夜空、流星，他仰头",
    },
    {
        "id": "chorus1_c",
        "lines": ["或许你会有一天怀念", "可是我已不在"],
        "shot": "constellation", "mood": "night",
        "note": "副歌一：星子连成星座，再收成一朵花（间奏停在这）",
    },
    {
        "id": "big_city",
        "lines": ["还记得一开始你不能适应", "那个忙乱又吵的环境",
                  "一个小镇的姑娘到了大城市", "你一定听过这故事"],
        "shot": "city_walk", "mood": "cityday",
        "note": "大城市白天：楼很高，人很小，她拖着箱子往前走",
    },
    {
        "id": "lonely_city",
        "lines": ["当你最寂寞的时刻我陪伴你", "给你我的安慰和鼓励"],
        "shot": "city_window", "mood": "city",
        "note": "城市夜里：窗边她一个人，窗外整片灯、玻璃上有雨",
    },
    {
        "id": "selfish",
        "lines": ["自己矛盾的私心让我每天忧愁", "只好就让你走"],
        "shot": "boy_alone", "mood": "city",
        "note": "他一个人，手抬起又放下",
    },
    {
        "id": "chorus2_a",
        "lines": ["不明白不明白", "为什么我不能放得开", "舍不得这个爱",
                  "你是一生一世不会了解"],
        "shot": "field_walk", "mood": "sepia",
        "note": "副歌二：泛黄回忆里两个人一直往前走（换构图，不是重复星空）",
    },
    {
        "id": "chorus2_b",
        "lines": ["我明白我明白", "在我心中你永远存在"],
        "shot": "night_stars", "mood": "night",
        "note": "副歌二：流星划过",
    },
    {
        "id": "chorus2_c",
        "lines": ["或许你会有一天怀念", "可是我已不在"],
        "shot": "two_backs", "mood": "sepia",
        "note": "副歌二：泛黄的回忆，两个背影（间奏停在这）",
    },
    {
        "id": "station",
        "lines": ["还记得一年前站在火车站", "看着自己的悲剧演完"],
        "shot": "station", "mood": "station",
        "note": "车站：火车进站，两人隔着月台",
    },
    {
        "id": "window_tears",
        "lines": ["透过玻璃窗看见你的泪满面"],
        "shot": "train_window", "mood": "stationnight",
        "note": "车窗雨：玻璃里她的脸，雨丝往下滑",
    },
    {
        "id": "smoke",
        "lines": ["那车头依然吐着烟"],
        "shot": "station_night", "mood": "stationnight",
        "note": "雨夜车站：车头吐烟，站台一盏盏灯",
    },
    {
        "id": "manager",
        "lines": ["听说现在的你成了大经理", "前途好比闪亮的星星"],
        "shot": "office", "mood": "office",
        "note": "落地窗前的办公室：她现在是大经理，窗外整城灯火",
    },
    {
        "id": "wish_you",
        "lines": ["我只希望这所有能够让你欢喜", "我才能放心走 oh"],
        "shot": "constellation", "mood": "night",
        "note": "星空里的祝愿：星子连成小镇轮廓",
    },
    {
        "id": "chorus3_a",
        "lines": ["不明白不明白", "为什么我不能放得开", "舍不得这个爱",
                  "你是一生一世不会了解"],
        "shot": "night_stars", "mood": "night",
        "note": "副歌三：星空下他仰着头",
    },
    {
        "id": "chorus3_b",
        "lines": ["我明白我明白", "在我心中你永远存在"],
        "shot": "constellation", "mood": "night",
        "note": "副歌三：星座开花",
    },
    {
        "id": "chorus3_c",
        "lines": ["或许你会有一天怀念", "可是我已不在", "Oh no no",
                  "可是我已不在 oh no no", "可是我已", "我已不在"],
        "shot": "city_window", "mood": "city",
        "note": "副歌三：城市夜窗，雨一直下，她一个人",
    },
    {
        "id": "finale",
        "lines": ["哦喔 yeah", "我不明白", "No no no", "我不在", "我不明白",
                  "一生一世不会了解", "Oh yeah", "Da lalalalala", "Dododododo"],
        "shot": "home_return", "mood": "home",
        "note": "尾声：麦田里两个人终于站到一起，太阳落下去",
    },
    {
        "id": "outro",
        "lines": ["小镇姑娘", "小镇的姑娘", "小镇小镇小镇的姑娘", "小oh镇姑娘",
                  "小镇姑娘 baby", "永远不明白no no no"],
        "shot": "outro", "mood": "home",
        "outro": "小镇姑娘",
        "note": "尾奏：麦田空镜，天暗下来，歌名淡出",
    },
]

#: 没有分镜表时，按关键词自动派镜头（顺序 = 优先级）
AUTO_RULES: list[tuple[tuple[str, ...], str, str]] = [
    (("火车站", "车站", "月台", "车头", "火车"), "station", "station"),
    (("玻璃窗", "车窗", "窗", "泪"), "train_window", "stationnight"),
    (("大经理", "办公室", "经理", "事业", "成功"), "office", "office"),
    (("城市", "大楼", "霓虹", "忙乱", "吵"), "city_walk", "cityday"),
    (("星星", "银河", "星座", "流星", "夜空", "夜"), "night_stars", "night"),
    (("海边", "海", "浪", "沙滩"), "field_stars", "night"),
    (("雨", "淋"), "station_night", "stationnight"),
    (("手牵手", "牵手", "小时候", "多年", "从前", "那年", "记得"), "field_hold", "memory"),
    (("小镇", "故乡", "回家", "麦田", "田野"), "home_return", "home"),
    (("通知单", "录取", "榜", "考试", "毕业"), "letter", "dawn"),
    (("走", "离开", "送", "远"), "boy_alone", "dawn"),
]

_LRC_STAMP = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")
_LRC_META = re.compile(r"^\[(ar|ti|al|by|offset|re|ve|length):", re.I)
_CREDIT = re.compile(r"^(词|曲|编曲|制作|作词|作曲|演唱|专辑|发行|监制|混音|录音|OP|SP)\s*[:：]")


def parse_lrc(text: str) -> list[dict]:
    """解析 LRC → ``[{start, text}]``（按时间排序）。

    支持一行多个时间戳、``[offset:±ms]``；没有时间戳的行丢掉（不参与分镜）。
    """
    raw = str(text or "")
    offset = 0.0
    meta = re.search(r"\[offset:\s*([+-]?\d+)\s*\]", raw, re.I)
    if meta:
        offset = float(meta.group(1)) / 1000.0

    timed: list[dict] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line or _LRC_META.match(line):
            continue
        stamps: list[float] = []
        rest = line
        while True:
            found = _LRC_STAMP.match(rest)
            if not found:
                break
            minutes, seconds, fraction = found.groups()
            value = int(minutes) * 60 + int(seconds)
            if fraction:
                value += int(fraction) / (10 ** len(fraction))
            stamps.append(round(value + offset, 3))
            rest = rest[found.end():]
        content = rest.strip()
        if not content:
            continue
        for start in stamps:
            timed.append({"start": start, "text": content})
    timed.sort(key=lambda item: item["start"])
    return timed


def _norm(text: str) -> str:
    """比对用：去空白、去标点、统一大小写（中文歌的 LRC 标点很乱）。"""
    cleaned = str(text or "").replace("　", "").replace(" ", "")
    cleaned = re.sub(r"[，,。.、！!？?；;：:（）()「」“”\"'~～\-—_…]+", "", cleaned)
    return cleaned.lower()


def _is_credit(text: str) -> bool:
    return bool(_CREDIT.match(str(text or "").strip()))


def _matches(line: str, keyword: str) -> bool:
    """关键词必须是**行的一部分**（单向）。

    单向很重要：早期写成双向（``line in key`` 也算命中），结果片头关键词
    「小镇姑娘 -」被归一成「小镇姑娘」后，把尾奏那一句也认领了，
    光标一跳到结尾，中间 60 多句全落进片头——整片只剩两个镜头。
    """
    key = _norm(keyword)
    if not key:
        return False
    return key in line


def assign(entries: list[dict], plan: list[dict]) -> list[Optional[str]]:
    """按叙事顺序认领歌词行，返回每行归属的事件 id。

    每个事件只认领**一段连续的行**（一次副歌就是一段），认领完光标就停在那段后面。
    早期写成「扫到列表末尾、所有命中都算」，结果第一段副歌把后面三次重复的副歌
    全吃掉了，中间三个间奏、车站、办公室整段消失——所以这里必须是「一段」。
    """
    assigned: list[Optional[str]] = [None] * len(entries)
    cursor = 0
    for event in plan:
        keywords = event.get("lines") or []
        if not keywords or cursor >= len(entries):
            continue

        # 1. 找到这一段的第一行
        start = None
        for index in range(cursor, len(entries)):
            line = _norm(entries[index]["text"])
            if line and any(_matches(line, keyword) for keyword in keywords):
                start = index
                break
        if start is None:
            continue

        # 2. 顺着往下吃连续命中的行
        end = start
        while end < len(entries):
            line = _norm(entries[end]["text"])
            if line and any(_matches(line, keyword) for keyword in keywords):
                end += 1
                continue
            break
        for index in range(start, end):
            if assigned[index] is None:
                assigned[index] = event["id"]
        cursor = end

    # 片头 credits 行归第一个事件
    if plan:
        for index, entry in enumerate(entries):
            if assigned[index] is None and _is_credit(entry["text"]):
                assigned[index] = plan[0]["id"]

    # 剩下没认领的行：跟前面走；开头没认领的跟第一个事件走
    last = None
    for index in range(len(entries)):
        if assigned[index] is None:
            assigned[index] = last
        else:
            last = assigned[index]
    first_known = next((a for a in assigned if a), plan[0]["id"] if plan else None)
    for index in range(len(entries)):
        if assigned[index] is None:
            assigned[index] = first_known
    return assigned


def build_plan(entries: list[dict], *, plan: Optional[list[dict]] = None,
               audio_end: float = 0.0) -> list[dict]:
    """把歌词行分配给事件，产出连续覆盖全片的镜头序列。"""
    plan = plan or DEFAULT_PLAN
    entries = [e for e in entries if str(e.get("text") or "").strip()]
    if not entries:
        return []

    assigned = assign(entries, plan)
    by_id = {event["id"]: event for event in plan}

    # 合并成连续的镜头段
    shots: list[dict] = []
    for index, entry in enumerate(entries):
        event_id = assigned[index]
        if shots and shots[-1]["id"] == event_id:
            shots[-1]["end_line"] = index
            shots[-1]["lines_text"].append(entry["text"])
        else:
            extra = {k: v for k, v in by_id.get(event_id, {}).items()
                     if k in ("title", "subtitle", "outro", "note")}
            shots.append({
                "id": event_id,
                "shot": by_id.get(event_id, {}).get("shot", "night_stars"),
                "mood": by_id.get(event_id, {}).get("mood", "memory"),
                "start_line": index,
                "end_line": index,
                "lines_text": [entry["text"]],
                **extra,
            })

    # 时间：镜头从自己的第一行开始，到下一镜头的第一行结束
    total = audio_end or (entries[-1]["start"] + 4.0)
    for position, shot in enumerate(shots):
        shot["start"] = entries[shot["start_line"]]["start"]
        if position + 1 < len(shots):
            shot["end"] = entries[shots[position + 1]["start_line"]]["start"]
        else:
            shot["end"] = max(total, shot["start"] + 2.0)
        shot["dur"] = max(0.5, shot["end"] - shot["start"])
    return shots


def auto_plan(entries: list[dict]) -> list[dict]:
    """没有内置分镜时，按关键词一句一句派镜头（相邻同镜头会合并）。"""
    events = []
    for keywords, shot, mood in AUTO_RULES:
        events.append({"id": f"auto_{shot}_{len(events)}", "lines": list(keywords),
                       "shot": shot, "mood": mood})
    return build_plan(entries, plan=events)


def subtitles(entries: list[dict], *, lead: float = 0.0) -> list[dict]:
    """字幕条目：每句从自己的时间点到下一句，去掉 credits 行。"""
    rows = [e for e in entries if not _is_credit(e["text"])]
    out = []
    for index, entry in enumerate(rows):
        start = entry["start"] + lead
        end = rows[index + 1]["start"] + lead if index + 1 < len(rows) else start + 4.0
        out.append({"start": start, "end": end, "text": entry["text"]})
    return out
