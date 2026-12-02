"""工作流环节执行器：每个环节先用管理员 LLM 出结构化产物，

需要分工的环节（设计 / 分镜）先派给角色 Agent 出草案，再由管理员统筹成 JSON。

设计原则：
* 环节产物必须是**结构化 JSON**，后面的环节和最终渲染直接读它，不靠自由文本；
* LLM 不可用时给确定性兜底（不阻塞流程，但会在 summary 里标注降级）；
* 产物字段尽量少而稳，渲染层再按需扩展。

本模块不依赖 FastAPI；线程里同步执行（manager 负责调度）。
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Optional

logger = logging.getLogger(__name__)

#: 环节产物字段说明（写进提示词，要求模型严格按这个结构输出）
_SCHEMAS = {
    "outline": """{
  "world": "一句话：整片发生在哪、什么时间（如：小镇火车站，黄昏→夜）",
  "background_lock": {
    "set": "全片共享的背景名",
    "invariant": ["始终不变的元素1", "元素2"],
    "palette": "整片调色（如：冷蓝灰水彩）"
  },
  "cast": [{"name": "角色名", "role": "在片中的定位", "screen": "lead|co-lead|background", "motif": "和母题的关系"}],
  "motif": "贯穿母题（例如：女主发间小花，从车窗→电视→锦鲤→星星）",
  "emotional_arc": [{"act": "段落", "mood": "情绪"}],
  "opening": "开场怎么演",
  "ending": "结尾怎么演（首尾呼应）",
  "constraints": ["必须满足的硬约束"],
  "cannot_do": ["渲染器做不到、需要用户决定的点"],
  "stages": [{"title": "环节名", "goal": "这个环节要交付什么"}]
}""",
    # 单图需求：要的是「一张画得出来的画面」，不是世界观+角色+母题那套
    "outline_image": """{
  "subject": "画面主体是什么（例如：一只 clawd 的爪形剪影）",
  "scene": "在哪、什么时间/天气（例如：深蓝夜色，远处一颗星）",
  "palette": ["深蓝", "暖橙"],
  "style": "风格（例如：水彩手绘）",
  "composition": "构图：主体位置、留白、景深（例如：主体居中偏下，上方大面积留白）",
  "constraints": ["必须满足的硬约束"],
  "cannot_do": ["画不出来、需要用户决定的点"]
}""",
    "design": """{
  "style": "风格键（watercolor|ink|pixel|neon|film|noir|pastel|anime|sunset 之一）",
  "palette": ["主色", "辅色", "点缀色"],
  "sets": [{"name": "set 名", "description": "画什么", "shared": true}],
  "cast": [{"name": "角色名", "look": {"hair": "发色/发型", "outfit": "服装", "color": "#RRGGBB"}, "props": ["道具"], "motif_carrier": "母题怎么挂在这个角色身上"}],
  "notes": "给分镜/渲染的补充说明"
}""",
    "storyboard": """{
  "rows": [
    {
      "t0": 0.0, "t1": 3.1,
      "lyric": "这一句歌词（没有歌词就写画面段落名）",
      "set": "用的背景 set 名",
      "cast": ["角色名1", "角色名2"],
      "blocking": "站位：谁在左/中/右、前景还是远景、朝哪边",
      "event": "这一镜发生什么（可拍的具体事件）",
      "camera": "镜头（景别/运动）",
      "transition": "出镜转场",
      "fx": "这一镜的特效（没有就留空）"
    }
  ]
}""",
    "sync": """{
  "bpm": 154,
  "beats_per_line": 8,
  "duration": 24.0,
  "timeline": [
    {
      "t0": 0.0, "t1": 3.1, "lyric": "歌词", "beats": 8,
      "fx": [{"beat": 4, "kind": "tv_swap|koi_leap|star|flash|wipe|none", "params": {"from": "经理", "to": "锦鲤"}}]
    }
  ],
  "notes": "时间轴说明（LRC 优先；没有 LRC 时按 BPM×拍数推算）"
}""",
}

_STAGE_ROLE_TASKS = {
    "outline": "帮管理员出这支 MV 的整体编排草案：世界观、背景怎么锁死、角色定位、母题、情绪线、首尾呼应。",
    "design": "帮管理员出场景/角色/风格设计草案：场景 set、角色造型配色道具、整体风格与调色板。",
    "storyboard": "帮管理员出你负责那几句的分镜草案：每句一行，写清 set、出镜角色与站位、画面事件、镜头、转场、特效。",
    "sync": "帮管理员核对歌词与节拍：哪句对应哪一拍、哪个字/哪一拍该出特效（如「经理」变异成锦鲤、锦鲤跃出变星星）。",
    "assembly": "",
}

#: 参与分工的环节（其余环节管理员直接做）
_ROLE_STAGES = {"design": 2, "storyboard": 3}


def _api_key() -> str:
    try:
        from core.config import get_settings

        return str(get_settings().deepseek_api_key or "").strip()
    except Exception:  # noqa: BLE001
        return ""


#: 最近一次 LLM 失败原因（给用户看"为什么走兜底"）
_LAST_ERROR = ""


def _llm_json(system: str, user: str, *, max_tokens: int = 6000) -> dict:
    """同步调 DeepSeek 并解析 JSON；失败重试一次，仍失败返回 {}（调用方走兜底）。"""
    global _LAST_ERROR
    from openai import OpenAI

    key = _api_key()
    if not key:
        _LAST_ERROR = "没有配置 DeepSeek API Key"
        return {}
    try:
        from core.config import get_settings

        settings = get_settings()
        client = OpenAI(api_key=key, base_url="https://api.deepseek.com", timeout=120)
    except Exception as exc:  # noqa: BLE001
        _LAST_ERROR = f"初始化模型客户端失败：{exc}"[:200]
        logger.exception("工作流环节模型客户端初始化失败")
        return {}

    for attempt in range(1, 3):
        try:
            response = client.chat.completions.create(
                model=settings.deepseek_model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                temperature=0.35,
                max_tokens=max_tokens,
                response_format={"type": "json_object"},
            )
            raw = (response.choices[0].message.content or "").strip()
            payload = _parse_json(raw)
            if payload:
                _LAST_ERROR = ""
                return payload
            _LAST_ERROR = f"模型返回的不是有效 JSON（{len(raw)} 字符）"
            logger.warning("工作流环节 LLM 返回无法解析（第 %d 次）：%s", attempt, raw[:200])
        except Exception as exc:  # noqa: BLE001 - 模型失败不能拖垮流程
            _LAST_ERROR = f"{type(exc).__name__}: {str(exc)[:180]}"
            logger.warning("工作流环节 LLM 调用失败（第 %d 次）：%s", attempt, _LAST_ERROR)
            time.sleep(1)
    return {}


def _parse_json(raw: str) -> dict:
    text = str(raw or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()
    try:
        payload = json.loads(text)
    except Exception:  # noqa: BLE001
        start, end = text.find("{"), text.rfind("}")
        if start < 0:
            return {}
        if end > start:
            try:
                payload = json.loads(text[start:end + 1])
                return payload if isinstance(payload, dict) else {}
            except Exception:  # noqa: BLE001
                pass
        # 模型写太长被 max_tokens 截断：把没闭合的括号补齐再试一次。
        # 不救的话这一环直接判「无法解析」，用户看到的是环节莫名重试两次。
        salvaged = _close_json(text[start:])
        if not salvaged:
            return {}
        try:
            payload = json.loads(salvaged)
        except Exception:  # noqa: BLE001
            return {}
    return payload if isinstance(payload, dict) else {}


def _close_json(text: str) -> str:
    """把被截断的 JSON 补成能解析的样子（去尾巴 + 补括号）。"""
    body = str(text or "").rstrip()
    if not body:
        return ""
    # 末尾如果是半个字符串/半个键，砍到最后一个完整的逗号或括号
    depth = 0
    in_string = False
    escaped = False
    cut = 0
    for index, char in enumerate(body):
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        else:
            if char == '"':
                in_string = True
            elif char in "{[(":
                depth += 1
                cut = index
            elif char in "}])":
                depth -= 1
                if depth <= 0:
                    return body[:index + 1]
                cut = index
    # 还在字符串里：把引号补上
    if in_string:
        body += '"'
    # 砍掉尾巴上不完整的片段（以逗号或冒号结尾说明后面还有内容）
    body = body.rstrip()
    while body and body[-1] in ",:":
        body = body[:-1].rstrip()
    # 补齐还没闭合的括号
    stack: list[str] = []
    in_string = False
    escaped = False
    for char in body:
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
        else:
            if char == '"':
                in_string = True
            elif char in "{[(":
                stack.append({"{" : "}", "[": "]", "(": ")"}[char])
            elif char in "}])" and stack:
                stack.pop()
    return body + "".join(reversed(stack))


def _members(flow: dict) -> list[dict]:
    try:
        from core import database as db

        return db.list_shelf_members(str(flow.get("shelf_id") or "")) or []
    except Exception:  # noqa: BLE001
        return []


def _role_drafts(flow: dict, stage_key: str, note: str = "", limit: int = 2) -> list[str]:
    """派给角色 Agent 出草案（ReAct 那一轮由角色自己跑）；失败返回空。

    ``note`` 是用户对上一版的修改意见，必须原样传达给每个角色 Agent——
    角色草稿是「驳回后」能落实修改意见的主要渠道，漏传会让驳回看起来像没被理解。
    """
    from agent import admin_agent

    api_key = _api_key()
    members = [m for m in _members(flow) if str(m.get("name") or "").strip()]
    if not api_key or not members:
        return []
    task = _STAGE_ROLE_TASKS.get(stage_key) or ""
    if not task:
        return []
    notes = f"用户需求：{str(flow.get('task') or '')[:800]}"
    if note and note.strip():
        notes += (
            f"\n\n用户对上一版的修改意见（必须满足，你负责的那部分要照做）：\n"
            f"{str(note).strip()[:800]}"
        )
    drafts: list[str] = []
    for member in members[:limit]:
        try:
            draft = admin_agent._role_reply(  # noqa: SLF001 - 复用管理员同一套角色入口
                api_key, member, task, notes, str(flow.get("conversation_id") or ""),
            )
            if draft:
                drafts.append(f"{member.get('name')}：{draft[:500]}")
        except Exception:  # noqa: BLE001
            logger.exception("工作流：角色草案失败：%s", member.get("name"))
    return drafts


def _prior(flow: dict, current_index: int) -> str:
    """前面已通过环节的产物摘要（给模型做上下文）。"""
    chunks: list[str] = []
    for stage in (flow.get("stages") or [])[:current_index]:
        if str(stage.get("status") or "") not in ("approved", "done"):
            continue
        data = stage.get("data") or {}
        chunks.append(
            f"【{stage.get('title')}】{str(stage.get('summary') or '')[:400]}\n"
            f"{json.dumps(data, ensure_ascii=False)[:1800]}"
        )
    return "\n\n".join(chunks)


#: 单图需求的系统提示：不要提「整片/背景锁定/角色调度」，那些是视频才有的概念。
#: 之前不分 kind 共用一套，模型就照抄 MV 模板，把「发间小花」「5 环节」「情绪线」
#: 这些塞进一张图的硬约束里，用户看到的东西全跑偏了。
_IMAGE_SYSTEM_PROMPT = (
    "你是 NovelChat 工作模式里的画面设计/出图统筹。用户要的是**一张静态画面**，不是视频。"
    "你只输出严格 JSON，不要解释。做不到的部分如实写进 cannot_do，不要编造能力。"
    "描述要落在「画得出来的东西」上：主体、位置、时间/天气、配色、构图、风格。"
    "不要写剧情、镜头运动、时间轴、配乐、角色调度——一张图没有这些。"
    "也不要提「母题贯穿」「情绪线」「首尾呼应」「环节方案/默认几个环节」："
    "这些是多画面叙事的概念，单张图用不上，写进 cannot_do 只会让用户困惑。"
    "cannot_do 只写**这张图本身**画不出来的东西（例如「具体物种未定」）。"
)


def _system_prompt(flow: Optional[dict] = None) -> str:
    if str((flow or {}).get("kind") or "") == "image":
        return _IMAGE_SYSTEM_PROMPT
    return (
        "你是 NovelChat 工作模式里的动画导演/统筹。用户要的是一支可渲染的 MV/短片。"
        "你只输出严格 JSON，不要解释。做不到的部分要如实写进 cannot_do，不要编造能力。"
        "整片要遵守「背景锁定」：全片共享同一个世界与背景元素，只换机位和角色调度。"
        "角色设计要能被 p5 手绘角色卡（clawd 造型）渲染：每个角色给 name/配色/道具/母题载体。"
        "\n\n拆环节的要求（这一步没做好，后面每一环都会跑空）：\n"
        "1. 每个环节必须交付**下一环能直接用**的结构化产物，不是一段感想。\n"
        "2. 环节之间不重复：定过的造型/背景后面不再重定，只说「沿用」。\n"
        "3. 必须包含一条**分镜环节**（产出逐镜的时间、画面、机位、转场），"
        "这是渲染器唯一认的输入；没有它出不了片。\n"
        "4. 环节数 3~6 个最合适。少于 3 个拆得不够，多于 6 个用户要点很多次。\n"
        "5. 不要写「校验/确认」这类没有产物的环节，除非它真的能指出具体问题。"
    )


def _task_context(flow: dict, stage_key: str, note: str) -> str:
    stages = flow.get("stages") or []
    index = next((i for i, s in enumerate(stages) if s.get("key") == stage_key), 0)
    prior = _prior(flow, index)
    drafts = _role_drafts(flow, stage_key, note=note) if stage_key in _ROLE_STAGES else []
    parts = [f"用户需求：\n{str(flow.get('task') or '')[:2500]}"]
    assets = [item for item in (flow.get("assets") or []) if isinstance(item, dict)]
    if assets:
        kinds = []
        for item in assets:
            kind = str(item.get("kind") or "")
            name = str(item.get("name") or item.get("path") or "")
            if kind and name:
                kinds.append(f"{kind}：{name}")
        if kinds:
            parts.append("已上传素材（时间轴以 LRC/音频为准，不要再说没拿到）：" + "；".join(kinds))
    is_image = str(flow.get("kind") or "") == "image"
    roster = ([] if is_image
              else [str(m.get("name") or "") for m in _members(flow)
                    if str(m.get("name") or "").strip()])
    if roster:
        parts.append(
            "群里的角色 Agent（角色名优先从这些真名里选，不要自己造「男主/女主」）："
            + "、".join(roster[:12]))
    if prior:
        parts.append(f"已通过的环节：\n{prior}")
    # 上一版（只在这一环节被驳回重跑时才有）：让模型对照着改，而不是凭空猜
    current_stage = stages[index] if index < len(stages) else {}
    previous = current_stage.get("data") or {}
    if note and previous:
        parts.append(
            "上一版（用户驳回的这一版，修改意见是针对它的）：\n"
            + json.dumps(previous, ensure_ascii=False)[:2200]
        )
    if drafts:
        parts.append("角色 Agent 的草案（供你统筹，不一定全采用）：\n" + "\n".join(drafts))
    if note:
        parts.append(f"用户对上一版的修改意见（必须满足）：\n{note[:800]}")
    return "\n\n".join(parts)


# ---------------------------------------------------------------------------
# 兜底：LLM 不可用时也要能往下走
# ---------------------------------------------------------------------------
def _fallback(flow: dict, stage_key: str) -> dict:
    task = str(flow.get("task") or "")
    bpm = _bpm(task)
    lyrics = _lines_from_task(task)
    if stage_key == "outline":
        return {
            "world": "用户需求里的小镇车站（背景锁定：同一个月台/铁轨/天色）",
            "background_lock": {"set": "小镇车站", "invariant": ["站台", "铁轨", "站牌", "夜色/天色"], "palette": "冷色水彩"},
            "cast": [], "motif": "发间小花", "emotional_arc": [{"act": "全片", "mood": "克制的怀念"}],
            "opening": "站台空镜/双主角同框", "ending": "同一列火车离站，首尾呼应",
            "constraints": [], "cannot_do": [],
        }
    if stage_key == "design":
        return {"style": "watercolor", "palette": ["#1F2550", "#3A4A78", "#E8AA38"],
                "sets": [{"name": "小镇车站", "description": "站台/铁轨/站牌/水洼", "shared": True}],
                "cast": [], "notes": "降级方案：未接模型，使用固定水彩风格"}
    if stage_key == "storyboard":
        rows = []
        per = 3.117 if bpm else 3.0
        for index, line in enumerate(lyrics or [""]):
            rows.append({
                "t0": round(index * per, 2), "t1": round((index + 1) * per, 2),
                "lyric": line, "set": "小镇车站", "cast": [], "blocking": "",
                "event": "按歌词内容演一个可拍场景", "camera": "中景", "transition": "切", "fx": "",
            })
        return {"rows": rows}
    if stage_key == "sync":
        per = 3.117 if bpm else 3.0
        timeline = []
        for index, line in enumerate(lyrics or [""]):
            fx = []
            if "经理" in line and "锦鲤" in task:
                fx.append({"beat": 4, "kind": "tv_swap", "params": {"from": "经理", "to": "锦鲤"}})
            if "星星" in line and "锦鲤" in task:
                fx.append({"beat": 1, "kind": "koi_leap"})
            timeline.append({"t0": round(index * per, 2), "t1": round((index + 1) * per, 2),
                             "lyric": line, "beats": 8, "fx": fx})
        return {"bpm": bpm, "beats_per_line": 8,
                "duration": round(max(per * len(timeline), 6.0), 2),
                "timeline": timeline, "notes": "降级方案：按 BPM/8 拍一句推算，没有 LRC"}
    return {}


def _bpm(text: str) -> float:
    match = re.search(r"(\d{2,3})\s*(?:bpm|BPM|拍/分|每分钟)", str(text or ""))
    return float(match.group(1)) if match else 0.0


def _lines_from_task(text: str) -> list[str]:
    """从需求里找引号里的歌词行（用户常把歌词贴成一行句）。"""
    lines = re.findall(r"[「\"“]([^」\"”\n]{2,40})[」\"”]", str(text or ""))
    return [line.strip() for line in lines if line.strip()][:40]


# ---------------------------------------------------------------------------
# 环节执行
# ---------------------------------------------------------------------------
def run_stage(flow: dict, stage_key: str, *, note: str = "") -> dict:
    """执行一个环节，返回 ``{summary, data, degraded}``（不写库，manager 负责落盘）。"""
    stages = flow.get("stages") or []
    index = next((i for i, s in enumerate(stages) if s.get("key") == stage_key), -1)
    if index < 0:
        return {"summary": f"未知环节 {stage_key}", "data": {}, "degraded": True}

    if stage_key == "assembly":
        # 必须把 note 传下去：用户在最后一环写的修改意见（「头上加个小白花」）
        # 以前在这里被直接丢掉，点了「驳回并修改」出来的还是原来那张图。
        return _assemble(flow, note=note)

    schema = _SCHEMAS.get(stage_key)
    # 单图需求的首环节用「画面」schema：MV 那套（世界观/角色/母题）对它没意义，
    # 模型会照抄模板，最后汇总时找不到能画的画面描述。
    if stage_key == "outline" and str(flow.get("kind") or "") == "image":
        schema = _SCHEMAS.get("outline_image") or schema
    if not schema:
        # 用户自定义环节（step1..N）：按环节标题/目标用通用执行器跑
        return _run_generic(flow, index, note)

    user_prompt = (
        f"{_task_context(flow, stage_key, note)}\n\n"
        f"请完成「{stages[index].get('title')}」这个环节：{stages[index].get('goal')}\n\n"
        f"严格按这个 JSON 结构输出（字段名不要改）：\n{schema}"
    )
    if stage_key in _SCHEMAS and str(flow.get("kind") or "") != "image":
        user_prompt += (
            "\n\n**环节拆分（stages 字段）**：给 3~6 个中间环节（不含「整体编排」和「汇总拼接」）。"
            "每条的 goal 要写清「交付什么具体产物」，让下一环能直接用。"
            "其中必须有一条是分镜环节（逐镜给时间/画面/机位/转场）。"
            "用户对流程有反馈时按反馈调整，否则给默认方案。"
        )
    payload = _llm_json(_system_prompt(flow), user_prompt)
    degraded = not bool(payload)
    if degraded:
        payload = _fallback(flow, stage_key)
        if isinstance(payload, dict):
            payload["_error"] = _LAST_ERROR or "模型返回为空"
    if stage_key == "design":
        payload = _merge_design(flow, payload)
    elif stage_key == "sync":
        payload = _merge_sync(flow, payload)
    summary = _summarize(stage_key, payload)
    return {"summary": summary, "data": payload, "degraded": degraded}


def _merge_design(flow: dict, payload: dict) -> dict:
    """把 character_design 技能的结果合并进设计稿：角色名落到真实成员。"""
    from skills.work.character_design import engine as design_engine

    members = _members(flow)
    design = design_engine.design_roster(str(flow.get("task") or ""), members)
    if not design:
        return payload
    real_names = {str(item.get("name") or "") for item in members}
    merged: list[dict] = []
    llm_cast = [item for item in (payload.get("cast") or []) if isinstance(item, dict)]
    for index, item in enumerate(design):
        name = str(item.get("name") or "")
        source = llm_cast[index] if index < len(llm_cast) else {}
        src_name = str(source.get("name") or "")
        entry = dict(item)
        if src_name and src_name in real_names and src_name != name:
            entry["name"] = src_name
        entry["look"] = {**(source.get("look") or {}), **(item.get("look") or {})}
        entry["props"] = list(entry.get("props") or []) + [
            str(prop) for prop in (source.get("props") or []) if prop not in (entry.get("props") or [])
        ]
        entry["role"] = str(source.get("role") or entry.get("role") or "主角")
        merged.append(entry)
    for item in llm_cast[len(design):]:
        name = str(item.get("name") or "")
        if name and name not in real_names:
            continue
        merged.append(item)
    payload = dict(payload)
    payload["cast"] = merged
    payload["roster"] = sorted(real_names)
    return payload


def _merge_sync(flow: dict, payload: dict) -> dict:
    """把 fx_scene 技能识别到的逐句特效合并进时间轴。"""
    from skills.work.fx_scene import engine as fx_engine

    task = str(flow.get("task") or "")
    timeline = [item for item in (payload.get("timeline") or []) if isinstance(item, dict)]
    if timeline:
        payload = dict(payload)
        payload["timeline"] = fx_engine.attach_to_timeline(timeline, task)
        payload.setdefault("beats_per_line", 8)
    effects = fx_engine.detect_effects(task)
    if effects:
        payload = dict(payload)
        payload["design_effects"] = effects
    return payload


#: 通用环节的产物结构。顺序很重要：先认「这一环交付什么」，再谈它叫什么名字。
#:
#: 以前只按标题关键词匹配（含「画面」就算分镜），结果「动画渲染」「关键帧绘制」
#: 都被当成分镜环节产出 rows，而「首尾呼应校验」不匹配任何词、落进兜底
#: {"这一步的结构化产物字段": ...}，等于交了一堆垃圾给汇总环节。
_GENERIC_SCHEMAS: tuple[tuple[tuple[str, ...], str, str], ...] = (
    # (关键词, 交付物说明, JSON 结构)
    # 「背景锁定」「角色卡」要排在最前：标题常写成「背景锁定与机位表」，
    # 同时含「机位表」——但这一环真正要交的是可复用的背景与角色，不是分镜。
    (("角色卡", "角色", "人设", "造型", "配色", "锁定", "背景"),
     "定下全片复用的角色造型与背景——后面每一镜都要照着它画，不能换",
     '{"summary": "本环节交付了什么", "data": {"style": "watercolor", '
     '"palette": ["#1F2550"], "sets": [{"name": "背景", "description": "画什么"}], '
     '"cast": [{"name": "角色名", "look": {"col": "#D97757"}, "props": ["flower"]}]}}'),
    (("分镜", "镜头表", "机位表", "storyboard", "逐镜"),
     "把内容切成镜头，给出每镜的时间/画面/机位——这是渲染器唯一认的分镜格式",
     '{"summary": "本环节交付了什么", "data": {"rows": [{"t0": 0, "t1": 3, '
     '"lyric": "歌词或段落名", "set": "背景", "cast": ["角色名"], '
     '"blocking": "站位", "event": "画面事件", "camera": "镜头", '
     '"transition": "转场", "fx": "特效"}]}}'),
    (("时间轴", "节拍", "配乐", "bpm", "BPM", "歌词对齐", "卡点"),
     "给出时间轴与节拍——渲染器按它把画面和音乐对齐",
     '{"summary": "本环节交付了什么", "data": {"bpm": 154, "beats_per_line": 8, '
     '"duration": 24.0, "timeline": [{"t0": 0, "t1": 3, "lyric": "歌词", '
     '"beats": 8, "fx": [{"beat": 4, "kind": "tv_swap", "params": {}}]}]}}'),
    (("关键帧", "绘制", "画面稿", "概念图"),
     "给出每个镜头要画成什么样（文字描述 + 关键姿态），供渲染环节照着做",
     '{"summary": "本环节交付了什么", "data": {"keyframes": [{"shot": 1, "t": 0, '
     '"description": "这一帧画什么", "poses": "角色姿态", "props": "道具位置"}]}}'),
    (("动画", "转场", "运镜", "动效", "调度", "动作"),
     "说明每个镜头怎么动（动作/运镜/转场），渲染器按它生成运动",
     '{"summary": "本环节交付了什么", "data": {"motion": [{"shot": 1, '
     '"camera": "推/拉/摇/移", "action": "角色做什么", "transition": "怎么切"}]}}'),
    (("校验", "检查", "确认", "呼应", "一致性"),
     "核对前面各环节是否自洽（首尾是否呼应、母题是否贯穿），发现问题直接指出",
     '{"summary": "校验结论（通过的点和有问题的点）", "data": {"passed": true, '
     '"checks": [{"item": "首尾呼应", "ok": true, "detail": "说明"}]}}'),
)


def _generic_schema(title: str, goal: str) -> tuple[str, str]:
    """按环节「要交付什么」选产物结构，返回 (JSON 结构, 定位说明)。

    先看标题（更可信），再看目标；都没命中就交一份结构化说明，
    **不要**塞一个「按环节目标自定」的空壳——那会让汇总环节拿不到任何能用的东西。
    """
    for field in (title, goal):
        text = str(field or "")
        for words, kind, schema in _GENERIC_SCHEMAS:
            if any(word in text for word in words):
                return schema, kind
    return ('{"summary": "本环节交付了什么（发给用户审核，2~3 句）", '
            '"data": {"points": ["这一环确定下来的要点"], '
            '"handoff": "下一环要接着做什么"}}',
            "把这一环定下来的结论写清楚，供后面环节接着做")


def _run_generic(flow: dict, index: int, note: str) -> dict:
    """自定义环节：没有专用 schema 时，用环节标题/目标 + 前序产物做通用执行。"""
    stages = flow.get("stages") or []
    stage = stages[index] if index < len(stages) else {}
    title = str(stage.get("title") or "")
    goal = str(stage.get("goal") or "")
    schema, kind = _generic_schema(title, goal)
    user_prompt = (
        f"{_task_context(flow, str(stage.get('key') or ''), note)}\n\n"
        f"请完成「{title}」这个环节：{goal}\n\n"
        f"这一环在整条流水线里的定位：{kind}\n"
        f"**只输出这个环节真正能交付的东西**，不要写别的环节的活。\n\n"
        f"只输出 JSON：{schema}"
    )
    payload = _llm_json(_system_prompt(flow), user_prompt)
    degraded = not bool(payload)
    if degraded:
        reason = _LAST_ERROR or "模型返回为空"
        payload = {"summary": f"{title}：模型调用失败（{reason}），已用兜底产物。点「重做」可重试。",
                   "data": {}}
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    summary = str(payload.get("summary") or "").strip() or f"{title}已完成，请审核。"
    return {"summary": summary[:2000], "data": data, "degraded": degraded}


def _summarize(stage_key: str, data: dict) -> str:
    if stage_key not in _SCHEMAS:
        return str(data.get("summary") or data.get("text") or "")
    # 单图版 outline：没有 world/cast，按画面字段拼
    if stage_key == "outline" and "subject" in data:
        palette = "、".join(str(c) for c in (data.get("palette") or [])[:4])
        return (f"主体：{data.get('subject') or '—'}；场景：{data.get('scene') or '—'}；"
                f"风格：{data.get('style') or '—'}" + (f"；配色：{palette}" if palette else ""))
    if stage_key == "outline":
        return (f"世界：{data.get('world') or '—'}；背景锁："
                f"{(data.get('background_lock') or {}).get('set') or '—'}；"
                f"角色 {len(data.get('cast') or [])} 个；母题：{data.get('motif') or '—'}")
    if stage_key == "design":
        return (f"风格：{data.get('style') or '—'}；场景 {len(data.get('sets') or [])} 个；"
                f"角色造型 {len(data.get('cast') or [])} 个")
    if stage_key == "storyboard":
        rows = data.get("rows") or []
        return f"分镜 {len(rows)} 行" + (f"；首句：{rows[0].get('lyric') or ''}" if rows else "")
    if stage_key == "sync":
        timeline = data.get("timeline") or []
        rows = timeline if isinstance(timeline, list) else []
        fx = sum(len(item.get("fx") or []) for item in rows)
        meta = timeline if isinstance(timeline, dict) else {}
        return (f"时间轴 {len(rows)} 句，BPM {data.get('bpm') or meta.get('bpm') or '—'}，"
                f"逐句特效 {fx} 处，片长 {data.get('duration') or meta.get('total_duration') or '—'}s")
    return ""


def _assemble(flow: dict, *, note: str = "") -> dict:
    """汇总拼接：把通过的环节转成渲染任务（spec），交给 animation 引擎。"""
    from skills.work.animation import engine as animation_engine

    # 单图需求：只要一张静态画面，不要求分镜/时间轴
    if str(flow.get("kind") or "") == "image":
        return _assemble_image(flow, note=note)

    spec = build_spec(flow)
    if not spec.get("storyboard", {}).get("rows"):
        # 用户自定义环节只交付了时间轴/歌词时：按时间轴切成逐句分镜，保证能出片
        spec["storyboard"]["rows"] = _rows_from_timeline(spec.get("sync") or {})
    if not spec.get("storyboard", {}).get("rows"):
        return {"summary": "前序环节里既没有分镜也没有时间轴，没法出片（请驳回补一个分镜环节）",
                "data": {}, "degraded": True}

    bpm = float((spec.get("sync") or {}).get("bpm") or 0) or 0.0
    duration = float((spec.get("sync") or {}).get("duration") or 0)
    style = str((spec.get("design") or {}).get("style") or "watercolor")
    task = str(flow.get("task") or "")
    lyrics_file = ""
    audio = ""
    for item in flow.get("assets") or []:
        kind = str(item.get("kind") or "")
        path = str(item.get("path") or "")
        if kind == "lyrics" and not lyrics_file:
            lyrics_file = path
        elif kind == "audio" and not audio:
            audio = path
    # 有 LRC：用真实时间轴覆盖分镜的临时时间区块（行数不一致时按顺序对齐）
    if lyrics_file:
        try:
            from pathlib import Path as _Path

            lrc_text = _Path(lyrics_file).read_text(encoding="utf-8", errors="replace")
            parsed = animation_engine.parse_lrc(lrc_text)
            rows = spec["storyboard"]["rows"]
            if parsed and rows:
                for index, row in enumerate(rows):
                    if index < len(parsed):
                        row["t0"] = round(float(parsed[index]["start"]), 2)
                        row["t1"] = round(float(parsed[index + 1]["start"]), 2) if index + 1 < len(parsed) else row["t0"] + 3.0
                        if parsed[index].get("text"):
                            row["lyric"] = str(parsed[index]["text"])
                duration = round(rows[-1]["t1"] + 0.5, 2)
        except Exception:  # noqa: BLE001 - LRC 解析失败就沿用工作流时间轴
            logger.exception("工作流：LRC 对齐失败（用时间轴环节的结果）")
    job = animation_engine.create_job(
        task[:600],
        style=style,
        quality="fast",
        conversation_id=str(flow.get("conversation_id") or ""),
        shelf_id=str(flow.get("shelf_id") or ""),
        renderer="story",
        bpm=bpm,
        duration=duration,
        lyrics_file=lyrics_file,
        audio=audio,
        spec=spec,
    )
    job_id = str(job.get("id") or "")
    # 片长以**引擎算出来的**为准：工作流只给了分镜行，真正时长是引擎按行算的
    # （sync 环节常常没有产出，直接取 spec.sync.duration 会拿到 0，面板就显示「片长 —s」）。
    real_duration = float(job.get("duration") or 0) or duration
    if not real_duration:
        rows = spec["storyboard"]["rows"]
        last = rows[-1] if rows else {}
        real_duration = float(last.get("t1") or 0) or 0.0
    preview = str(job.get("preview") or "")
    storyboard = str(job.get("dir") or "")
    return {
        "summary": (f"已开始渲染成片（任务 {job_id}），分镜 {len(spec['storyboard']['rows'])} 行、"
                    f"片长 {real_duration or '—'}s、风格 {style}。任务栏可以看试片/进度。"),
        "data": {"job_id": job_id, "duration": round(real_duration, 1), "style": style,
                 "preview": preview, "dir": storyboard},
        "degraded": False,
    }


def _assemble_image(flow: dict, *, note: str = "") -> dict:
    """单图汇总：把「画面设计」那一步的描述拼成一句提示词，渲一张图。

    图片需求没有分镜和时间轴，走成片那套会卡在「没有分镜」上直接失败。
    这里改成：用整体编排 + 画面设计的产物拼提示词，按 1 帧出图。
    """
    from skills.work.animation import engine as animation_engine

    stages = flow.get("stages") or []
    by_key = {str(item.get("key") or ""): item for item in stages}

    def _data(key: str) -> dict:
        stage = by_key.get(key) or {}
        data = stage.get("data")
        return data if isinstance(data, dict) else {}

    outline = _data("outline")
    design = _data("design") or {}
    # 自定义环节（step1..N）里第一个带描述的，当作画面设计
    picture = design
    if not picture:
        for stage in stages:
            key = str(stage.get("key") or "")
            if key in ("outline", "assembly") or not key.startswith("step"):
                continue
            data = stage.get("data")
            if isinstance(data, dict) and data:
                picture = data
                break

    bits: list[str] = []
    for source in (outline, picture):
        for field in ("subject", "scene", "composition", "style",
                      "summary", "text", "prompt", "description"):
            value = source.get(field)
            if isinstance(value, str) and value.strip():
                bits.append(value.strip())
        for field in ("palette", "elements", "props"):
            value = source.get(field)
            if isinstance(value, list):
                bits.extend(str(item) for item in value if str(item).strip())
        # 明确排除「做不到」的条目：那些不该被画进提示词
    for source in (outline, picture):
        for field in ("cannot_do", "constraints"):
            source.pop(field, None)
    style = str(picture.get("style") or design.get("style") or "watercolor")
    prompt = "，".join(dict.fromkeys(bits))[:600] or str(flow.get("task") or "")
    # 用户在这一环写的修改意见要拼进提示词，否则「驳回并修改」出来还是原图。
    # 放在最前面：后拼的部分容易被 600 字截断丢掉。
    note_text = str(note or "").strip()
    if note_text:
        prompt = f"{note_text[:200]}，{prompt}"[:600]
    if not prompt.strip():
        return {"summary": "前序环节没有给出画面描述，没法出图（请驳回补一个画面设计环节）",
                "data": {}, "degraded": True}

    # 用 image_gen 技能真画一张图：不是起渲染任务，也不是 SVG 示意图。
    # 以前这里走 animation_engine.create_job，用户要一张图却拿到一支片子。
    try:
        from skills.work.image_gen import engine as image_engine

        result = image_engine.render_image(prompt, style=style)
    except Exception as exc:  # noqa: BLE001 - 出图失败要让用户看到原因
        logger.exception("单图渲染失败：%s", flow.get("id"))
        return {"summary": f"出图失败：{exc}", "data": {}, "degraded": True}

    if not result.get("ok"):
        return {"summary": f"出图失败：{result.get('error') or '未知原因'}",
                "data": {}, "degraded": True}

    path = str(result.get("path") or "")
    return {
        "summary": (f"已按你的意见改：{note_text[:60]}；{prompt[:90]}（风格 {style}）"
                    if note_text else f"已出图：{prompt[:100]}（风格 {style}）"),
        "data": {"kind": "image", "style": style, "prompt": prompt,
                 "image": path, "images": [path]},
        "degraded": False,
    }


def _rows_from_timeline(sync: dict) -> list[dict]:
    """没有分镜环节时，用时间轴切出逐句分镜（保证自定义环节也能出片）。

    只认**逐句列表**（每项是带 t0/t1/lyric 的 dict）；「歌词节拍串联」环节把
    timeline 存成元信息字典（bpm/秒数）时返回空，让调用方按普通情况处理。
    """
    raw = sync.get("timeline") or []
    if not (isinstance(raw, list) and raw and all(isinstance(item, dict) for item in raw)):
        return []
    rows: list[dict] = []
    background = ""
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        t0 = float(item.get("t0") or 0)
        t1 = float(item.get("t1") or t0 + 3)
        rows.append({
            "t0": round(t0, 2), "t1": round(t1, 2),
            "lyric": str(item.get("lyric") or f"第 {index + 1} 句"),
            "set": str(item.get("set") or background),
            "cast": [], "blocking": "", "event": "",
            "camera": "中景" if index % 2 == 0 else "全景",
            "transition": "切", "fx": "",
        })
    return rows


def build_spec(flow: dict) -> dict:
    """工作流已通过环节 → 渲染 spec（engine.create_job(spec=...) 用）。"""
    approved = {
        str(stage.get("key")): stage.get("data") or {}
        for stage in (flow.get("stages") or [])
        if str(stage.get("status") or "") in ("approved", "done", "awaiting_review")
    }
    outline = approved.get("outline") or {}
    datas = [data for data in approved.values() if isinstance(data, dict)]

    def _pick(predicate) -> dict:
        return next((data for data in datas if predicate(data)), {})

    # 默认方案有语义 key；用户自定义环节按产物内容识别设计稿/分镜/时间轴
    design = approved.get("design") or _pick(
        lambda data: any(key in data for key in ("style", "sets", "palette")))
    storyboard = approved.get("storyboard") or _pick(
        lambda data: isinstance(data.get("rows"), list) and bool(data.get("rows")))
    if not storyboard:
        for data in datas:
            for field in ("rows", "shots", "scenes", "beats"):
                items = data.get(field)
                if isinstance(items, list) and items and isinstance(items[0], dict):
                    storyboard = {"rows": items}
                    break
            if storyboard:
                break
    sync = approved.get("sync") or _pick(
        lambda data: "timeline" in data or "bpm" in data)

    # 角色：把设计阶段/大纲里的名字对上书架角色卡；对不上就交给引擎按 prompt 选
    cast_names = [
        str(item.get("name") or "")
        for item in (design.get("cast") or outline.get("cast") or [])
        if isinstance(item, dict) and str(item.get("name") or "").strip()
    ]
    rows = []
    # 「歌词节拍串联」可能把 timeline 存成元信息字典（bpm/秒数），不是逐句列表；
    # 只有真正的逐句列表（每项是 dict、带 t0/t1）才拿来覆盖分镜行的时间/歌词
    timeline = sync.get("timeline") or []
    timeline_rows = (
        timeline
        if isinstance(timeline, list) and all(isinstance(item, dict) for item in timeline)
        else []
    )
    for index, row in enumerate(storyboard.get("rows") or []):
        item = dict(row)
        tl_item = timeline_rows[index] if index < len(timeline_rows) else None
        if tl_item:
            if not item.get("lyric"):
                item["lyric"] = str(tl_item.get("lyric") or "")
            item["t0"] = float(tl_item.get("t0") or item.get("t0") or 0)
            item["t1"] = float(tl_item.get("t1") or item.get("t1") or 0)
        item.setdefault("set", (outline.get("background_lock") or {}).get("set") or "")
        item.setdefault("cast", [])
        rows.append(item)
    # 时长与 BPM：环节数据里的 duration/bpm → 时间轴元信息 dict 里的
    # total_duration/bpm → 最后一行分镜的 t1。同步提升一份进 sync（浅拷贝，
    # 不污染库里存的环节数据），汇总拼接时按 sync.duration/sync.bpm 出片
    sync = dict(sync)
    timeline_meta = sync.get("timeline") if isinstance(sync.get("timeline"), dict) else {}
    if not sync.get("duration") and timeline_meta.get("total_duration"):
        sync["duration"] = float(timeline_meta["total_duration"])
    if not sync.get("bpm") and timeline_meta.get("bpm"):
        sync["bpm"] = float(timeline_meta["bpm"])
    duration = (
        float(sync.get("duration") or 0)
        or float(timeline_meta.get("total_duration") or 0)
        or float((rows[-1].get("t1") if rows else 0) or 0)
    )
    return {
        "world": outline.get("world") or "",
        "background_lock": outline.get("background_lock") or {},
        "motif": outline.get("motif") or "",
        "cast_names": cast_names,
        "design_cast": design.get("cast") or [],
        "sets": design.get("sets") or [],
        "style": design.get("style") or "watercolor",
        "storyboard": {"rows": rows},
        "sync": sync,
        "duration": duration,
    }


__all__ = ["build_spec", "run_stage", "stage_goal", "stage_title"]