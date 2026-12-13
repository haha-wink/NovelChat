"""把 v2 分镜铺到时间轴：段落起点 + 镜头偏移 → 绝对时间。

v2 的分镜是「按段落排」的（前奏 5 镜、主歌1 5 镜……），
每段有自己的起点（由音频分析得出），镜头在段内按目标时长铺开。

这样改一个镜头的时长不会影响别的段落，也不会和 LRC 时间轴错位。
"""
from __future__ import annotations

from typing import Optional

from .plan_v2_shots import PREFIX_SECTION, SECTIONS, SHOTS_V2


def _section_index(shot_id: str) -> Optional[int]:
    """按 id 前缀判断属于哪个段落。"""
    for prefix, index in PREFIX_SECTION.items():
        if shot_id.startswith(prefix):
            return index
    return None


def build_plan_v2(*, duration: float = 295.67,
                  entries: Optional[list[dict]] = None) -> list[dict]:
    """把 SHOTS_V2 铺成带绝对时间的镜头表。

    每段内的镜头按 ``dur`` 排开；如果总时长和段落实际长度不符，
    按比例缩放（保证段落边界和音频对齐，这是硬约束）。

    ``entries`` 是解析后的歌词行（``{start, text}``）。给了就把每句挂到
    它落在的那个镜头上——分镜表要能一眼看出「这一镜在唱哪句」，
    不然 73 个镜头只有画面说明、对不上歌词，改需求时没法判断改哪里。
    """
    sections = [dict(s) for s in SECTIONS]
    if duration and duration > sections[-1]["end"]:
        sections[-1]["end"] = duration

    grouped: dict[int, list[dict]] = {}
    for shot in SHOTS_V2:
        index = _section_index(shot["id"])
        if index is None:
            continue
        grouped.setdefault(index, []).append(dict(shot))

    plan: list[dict] = []
    for index, section in enumerate(sections):
        shots = grouped.get(index) or []
        if not shots:
            continue
        span = section["end"] - section["start"]
        wanted = sum(float(s.get("dur") or 4) for s in shots)
        # 缩放系数：让镜头总时长刚好填满段落
        scale = span / wanted if wanted > 0 else 1.0

        cursor = section["start"]
        for position, shot in enumerate(shots):
            dur = float(shot.get("dur") or 4) * scale
            # 最后一镜吃掉剩余时间，避免累积误差
            if position == len(shots) - 1:
                dur = section["end"] - cursor
            start = round(cursor, 3)
            end = round(min(section["end"], cursor + dur), 3)
            if end <= start:
                continue
            plan.append({
                "id": shot["id"],
                "shot": shot["shot"],
                "mood": shot["mood"],
                "start": start,
                "end": end,
                "dur": round(end - start, 3),
                "section": section["name"],
                "kind": section["kind"],
                "note": shot.get("note", ""),
                **{k: v for k, v in shot.items()
                   if k in ("title", "subtitle", "outro", "fade", "at")},
            })
            cursor = end
    # 镜头运动：按叙事分配，相邻两镜不重复（连着三镜往里推 = PPT）
    for index, shot in enumerate(plan):
        shot["cam"] = _cam_for(shot, index, plan)
    if entries:
        _anchor(plan, entries)
        _snap_to_lyrics(plan, entries)
        _attach_lyrics(plan, entries)
    return plan


def _anchor(plan: list[dict], entries: list[dict]) -> None:
    """把带 ``at`` 的镜头拽到那句歌词的起点上。

    等比铺开时「通知单特写」会落到第 43 秒，可那句
    「知道你收到上榜的通知单」在第 37 秒——观众听到通知单时画面还在麦田。
    这类**叙事锚点**必须在分镜里写死，不能让时长算法决定。

    ``at`` 是歌词里的一个片段（不用写全句），找不到就跳过。
    移动时保持前后镜头首尾相接：上一镜的尾巴让给这一镜，
    这一镜的尾巴让给下一镜。
    """
    for index, shot in enumerate(plan):
        key = str(shot.get("at") or "").strip()
        if not key:
            continue
        hit = next((e for e in entries if key in str(e.get("text") or "")), None)
        if not hit:
            continue
        want = round(float(hit.get("start") or 0.0), 3)
        delta = round(want - shot["start"], 3)
        if abs(delta) < 0.05:
            continue

        old_end = shot["end"]
        new_end = round(min(old_end + delta, shot["end"] + (plan[index + 1]["end"]
                                                            - old_end if index + 1 < len(plan) else 0)), 3)
        # 新起点不能越过自己的尾巴
        if want >= old_end - MIN_SHOT:
            continue
        # 上一镜不能被压碎
        if index > 0 and want - plan[index - 1]["start"] < MIN_SHOT:
            continue

        shot["start"] = want
        shot["end"] = new_end
        shot["dur"] = round(new_end - want, 3)
        if index > 0:
            prev = plan[index - 1]
            prev["end"] = want
            prev["dur"] = round(want - prev["start"], 3)
        if index + 1 < len(plan):
            nxt = plan[index + 1]
            nxt["start"] = new_end
            nxt["dur"] = round(nxt["end"] - new_end, 3)


#: 镜头运动分配表（按 shot id）。
#:
#: huashu 的 ``film_gate.py`` 实测：快动帧占比 <0.035 红灯、<0.06 黄灯。
#: 我们上一版 0.017、86% 的帧只是缓慢漂移——这是「节奏慢」的客观读数。
#: 病根是**镜头不动**：场景里的草在摆、云在飘，但幅度太小，
#: 12fps 下相邻帧几乎一样，读起来是「一张会呼吸的图」。
#:
#: 所以每一镜都要有镜头运动，但**不能全是缓推**（huashu 把「每镜硬塞
#: 一次推近」列为 PPT 感）。按叙事分配：
#:
#: * ``push``  推近：接近、蓄力、情绪上升（前奏空镜、副歌冲上来）
#: * ``pull``  拉远：离开、放手、收（她走远、尾声拉远）
#: * ``glide`` 横移：跟着人走、扫过风景
#: * ``punch`` 重拍顿：副歌里踩拍子的镜头
#: * ``drift`` 手持微漂：特写、私密（脸、手、纸）
CAM_TABLE = {
    # 前奏：慢但不拖，推为主（交代空间）
    "sky_dawn": "push", "town_wide": "glide", "road_walk": "glide",
    "window_light": "push", "title_card": "push",
    # 主歌1：特写用漂，风景用移
    "hands_close": "drift", "girl_close": "drift", "look_up": "push",
    "field_wide": "push", "field_walk": "glide",
    "letter_hands": "drift", "letter_close": "push", "boy_close": "drift",
    # 副歌1：踩拍 + 推拉交替
    "two_backs_wide": "push", "two_backs_mid": "glide", "hand_let_go": "drift",
    "boy_back": "pull", "girl_walk_away": "pull", "stars_wide": "push",
    "constellation_draw": "drift", "constellation_bloom": "push",
    "moon_close": "push", "boy_look_up": "drift", "field_night_wide": "glide",
    # 主歌2：进城压迫感用推，人潮用移
    "city_enter": "push", "city_crowd": "glide", "suitcase_close": "drift",
    "city_window_wide": "push", "city_window_rain": "drift",
    "girl_window_close": "drift",
    # 副歌2：雨夜，动作多，用顿和移
    "rain_street": "glide", "umbrella_close": "push", "puddle_reflect": "drift",
    "phone_screen": "drift", "subway_pass": "glide", "escalator": "pull",
    "train_depart": "pull", "platform_empty": "glide", "smoke_close": "push",
    "rail_recede": "push", "signal_light": "drift",
    # 间奏2：车站和办公室，收着
    "station_wide": "push", "train_window_face": "drift",
    "hands_on_glass": "drift", "office_wide": "push",
    "office_desk": "glide", "office_girl": "pull",
    # 副歌3：全片最强，推 + 顿
    "field_reunion_wide": "push", "field_reunion_run": "push",
    "embrace_close": "drift", "sunset_wide": "pull",
    "silhouette_close": "push", "wheat_gold": "glide",
    # 尾声：一镜一动作，推拉交替，别重复
    "walk_together": "glide", "hands_hold_close": "drift",
    "sunset_deep": "pull", "town_dusk": "push", "road_dusk": "glide",
    "stars_rise": "push", "moon_rise": "pull", "field_dark": "glide",
    "window_lit": "push", "chimney_smoke": "drift", "path_night": "glide",
    "silhouette_night": "push", "field_far": "pull", "sky_night_wide": "pull",
    # 尾奏
    "two_backs_dusk": "pull", "wheat_wind": "glide",
    "title_fade": "push", "fade_out": "pull",
}

#: 副歌里的重拍镜头改用 ``punch``（踩拍顿一下）。
CHORUS_PUNCH = True


def _cam_for(shot: dict, index: int, plan: list[dict]) -> str:
    """决定这一镜用哪种镜头运动。

    规则：先查表；表里没有就按段落给默认（副歌推、主歌移、特写漂）。
    另外**相邻两镜不能同一种运动**——连着三镜往里推就是 PPT，
    huashu 把它叫「每页硬塞一次推近」。
    """
    name = str(shot.get("shot") or "")
    cam = CAM_TABLE.get(name)
    if not cam:
        kind = str(shot.get("kind") or "verse")
        cam = {"chorus": "push", "verse": "glide", "intro": "push",
               "bridge": "glide", "outro": "push", "tail": "pull"}.get(kind, "push")
    # 和上一镜撞车就换一个（推↔拉、移↔漂）
    if index > 0:
        prev = str(plan[index - 1].get("cam") or "")
        if prev == cam:
            alt = {"push": "pull", "pull": "push", "glide": "drift",
                   "drift": "glide", "punch": "glide"}
            cam = alt.get(cam, cam)
    return cam


#: 镜头边界往歌词行上吸附的最大距离（秒）。
#: 0.9 秒 ≈ 两拍多：再远就不算「跟着句子换镜」了，硬拽会把镜头拽成一样长。
SNAP_TOLERANCE = 0.9

#: 吸附后每个镜头的最短时长（秒）。低于这个就放弃这次吸附——
#: 否则会出现 1.2 秒的碎镜头，比不吸附更难看。
MIN_SHOT = 1.8


def _snap_to_lyrics(plan: list[dict], entries: list[dict]) -> None:
    """把镜头边界挪到最近的歌词行起点上。

    为什么要做：分镜表里「通知单特写」这一镜必须落在
    「知道你收到上榜的通知单」那一句上。按目标时长等比铺开时它会偏 4 秒，
    观众看到的是「唱到通知单了，画面还在麦田」。

    只动边界，不动镜头顺序；每个边界都要过 ``MIN_SHOT`` 检查，
    宁可不动也不要把镜头挤碎。
    """
    starts = sorted({round(float(e.get("start") or 0.0), 3) for e in entries})
    if not starts:
        return

    for index in range(len(plan) - 1):
        shot = plan[index]
        boundary = shot["end"]
        # 只吸附「段内」的边界：段落交界是音频硬约束，不能动
        if shot["section"] != plan[index + 1]["section"]:
            continue
        nearest = min(starts, key=lambda s: abs(s - boundary))
        if abs(nearest - boundary) > SNAP_TOLERANCE:
            continue
        if nearest - shot["start"] < MIN_SHOT:
            continue
        if plan[index + 1]["end"] - nearest < MIN_SHOT:
            continue
        shot["end"] = round(nearest, 3)
        shot["dur"] = round(shot["end"] - shot["start"], 3)
        plan[index + 1]["start"] = round(nearest, 3)
        plan[index + 1]["dur"] = round(plan[index + 1]["end"] - nearest, 3)


def _attach_lyrics(plan: list[dict], entries: list[dict]) -> None:
    """把歌词行挂到覆盖它的镜头上（一句歌词跨两镜就两镜都记）。"""
    for shot in plan:
        shot["lines_text"] = []
    for entry in entries:
        text = str(entry.get("text") or "").strip()
        if not text:
            continue
        start = float(entry.get("start") or 0.0)
        for shot in plan:
            if shot["start"] - 0.01 <= start < shot["end"]:
                shot["lines_text"].append(text)
                break


def stats(plan: list[dict]) -> dict:
    """镜头统计：数量、平均时长、最长/最短、重复度。"""
    if not plan:
        return {}
    durations = [s["dur"] for s in plan]
    from collections import Counter
    reuse = Counter(s["shot"] for s in plan)
    return {
        "count": len(plan),
        "avg": round(sum(durations) / len(durations), 2),
        "min": round(min(durations), 2),
        "max": round(max(durations), 2),
        "over6s": sum(1 for d in durations if d > 6.0),
        "reused_types": [(name, n) for name, n in reuse.most_common() if n > 1],
        "unique_types": len(reuse),
    }


if __name__ == "__main__":
    import io
    import sys

    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                                  errors="replace")
    plan = build_plan_v2()
    info = stats(plan)
    print(f'镜头 {info["count"]} 个  平均 {info["avg"]}s  '
          f'最短 {info["min"]}s  最长 {info["max"]}s  超 6s 的 {info["over6s"]} 个')
    print(f'唯一镜头类型 {info["unique_types"]} 种')
    if info["reused_types"]:
        print("重复使用的镜头：")
        for name, n in info["reused_types"]:
            print(f'  {name:24s} {n} 次')
    print()
    for section in SECTIONS:
        rows = [s for s in plan if s["section"] == section["name"]]
        if not rows:
            continue
        total = sum(s["dur"] for s in rows)
        print(f'{section["name"]:6s} {len(rows):2d} 镜  {total:5.1f}s  '
              f'（{section["start"]:.0f}-{section["end"]:.0f}）')
