"""三层意图识别：正则/关键词 → 轻量模型 → LLM 兜底。

为什么分三层，而不是直接问大模型：

* 绝大多数需求（「画一只粉色的 clawd」「做一支 MV」）第一层就能定，**零延迟**。
  每句话都过一次大模型，用户要多等 1~2 秒，还多花一次钱。
* 但关键词只认字面。遇到「帮我做个那种，就上次那个感觉，但换成蓝色的」这种
  指代/上下文依赖，关键词必然判错——这时候才需要模型。
* 所以按「代价从低到高」逐层升级，**第一层高置信就直接返回**，只有它说不准
  时才往下走。

每层都返回同一个结构::

    {
        "intent": "produce_image" | "produce_video" | "write_text" | "query" | "chat",
        "confidence": 0.0~1.0,
        "layer": "rule" | "small" | "llm",
        "reason": "为什么这么判（给日志和调试看）",
    }

阈值策略（可调，见 THRESHOLDS）：

* ``>= 0.85`` 直接采信，不再往下问；
* ``0.55 ~ 0.85`` 认为「拿不准」，交给下一层；
* ``< 0.55`` 视为没认出来，也交给下一层。

最后一层（LLM）无论给出多少置信度都采信——它已经是兜底，再犹豫没有意义；
但它的结果会记 ``layer="llm"``，方便事后看「有多少比例真的需要大模型」。
"""

from __future__ import annotations

import json
import logging
import re
from typing import Optional

logger = logging.getLogger(__name__)

#: 意图取值（和 admin_agent 里的常量保持一致）
INTENT_PRODUCE_IMAGE = "produce_image"
INTENT_PRODUCE_VIDEO = "produce_video"
INTENT_WRITE_TEXT = "write_text"
INTENT_QUERY = "query"
INTENT_CHAT = "chat"

ALL_INTENTS = (
    INTENT_PRODUCE_IMAGE,
    INTENT_PRODUCE_VIDEO,
    INTENT_WRITE_TEXT,
    INTENT_QUERY,
    INTENT_CHAT,
)

#: 阈值：高置信直接采信；低于「拿不准」就往下走一层。
#: 默认值会被 settings 覆盖（见 _thresholds），这里只是兜底。
ACCEPT = 0.85
UNSURE = 0.55


def _thresholds() -> tuple[float, float]:
    """从配置读阈值（改配置不用改代码）。"""
    try:
        from core.config import get_settings

        settings = get_settings()
        accept = float(getattr(settings, "intent_accept", ACCEPT) or ACCEPT)
        unsure = float(getattr(settings, "intent_unsure", UNSURE) or UNSURE)
        return accept, unsure
    except Exception:  # noqa: BLE001
        return ACCEPT, UNSURE


def _enabled(layer: str) -> bool:
    try:
        from core.config import get_settings

        settings = get_settings()
        if layer == "small":
            return bool(getattr(settings, "intent_enable_small", True))
        if layer == "llm":
            return bool(getattr(settings, "intent_enable_llm", True))
    except Exception:  # noqa: BLE001
        pass
    return True


# ---------------------------------------------------------------------------
# 第 1 层：正则 / 关键词
# ---------------------------------------------------------------------------
# 注意：这里用「完整词」而不是单字。「图」「画」这种单字会误伤「图书馆」
# 「计划」「动画片」以外的日常说法，所以宁可写成词组。
_QUERY_PAT = re.compile(
    r"(进度|好了吗|到哪了|还要多久|任务号|做得怎么样|跑到哪|渲染完了吗|"
    r"完成了吗|有结果了吗|那个任务)"
)

#: 要成片/动画（强信号：出现就能定 produce_video）
_VIDEO_PAT = re.compile(
    r"(MV|mv|音乐视频|视频|动画|短片|成片|宣传片|片头|片尾|动态壁纸|"
    r"动图|GIF|gif|循环动画|做个视频|做一段|剪一段|渲染成片|出片|"
    r"分镜|运镜|卡点|逐帧)"
)

#: 要一张静态图
_IMAGE_PAT = re.compile(
    r"(画一[个张只幅]|画个|画张|画一下|帮我画|给我画|给画|绘制|"
    r"插画|立绘|海报|封面|头像|壁纸|表情包|配图|一张图|图片|"
    r"生成图|出图|做图|抠图|改图|画幅)"
)

#: 只要文字
_TEXT_PAT = re.compile(
    r"(写一[段首个份篇]|写个|写一份|写篇|帮我写|起草|润色|扩写|缩写|"
    r"总结|整理|归纳|纪要|大纲|文案|台词|剧本|对白|旁白|周报|邮件|"
    r"措辞|改一下这[段句]|复盘)"
)

#: 明确的否定信号：说了这些就不是要画面
_NOT_VISUAL_PAT = re.compile(
    r"(不要画|别画|不用画|先别做|不要渲染|别渲染|只要文字|不用出图|"
    r"只写方案|先给方案|不要生成|别生成)"
)

#: 「画」出现在这些词里时不代表要画面
_IMAGE_FALSE_FRIENDS = (
    "图书馆", "计划", "规划", "策划", "动画片名", "画外音", "笔画",
    "画面感", "刻画", "比画", "画风像",
)

_VIDEO_FALSE_FRIENDS = ("视频号", "视频会议")


def _clean(text: str) -> str:
    return re.sub(r"\s+", "", str(text or ""))


def rule_layer(text: str) -> dict:
    """第 1 层：正则/关键词。返回结构统一的判定结果。"""
    body = _clean(text)
    if not body:
        return _result(INTENT_CHAT, 0.99, "rule", "空输入")

    # ---- 明确的「不要画面」：优先级最高，避免「帮我写个剧本，不要画」被判成出片
    if _NOT_VISUAL_PAT.search(body):
        if _TEXT_PAT.search(body):
            return _result(INTENT_WRITE_TEXT, 0.9, "rule", "明确说不要画面、要文字")
        return _result(INTENT_CHAT, 0.8, "rule", "明确说不要产出")

    # ---- 问进度
    if _QUERY_PAT.search(body) and not _VIDEO_PAT.search(body):
        return _result(INTENT_QUERY, 0.9, "rule", "问进度/状态")

    has_video = bool(_VIDEO_PAT.search(body))
    has_image = bool(_IMAGE_PAT.search(body))
    has_text = bool(_TEXT_PAT.search(body))

    # 单字误伤：把「图书馆」「计划」这类词先挖掉再判断
    if has_image:
        stripped = body
        for word in _IMAGE_FALSE_FRIENDS:
            stripped = stripped.replace(word, "")
        if not _IMAGE_PAT.search(stripped):
            has_image = False
    if has_video:
        stripped = body
        for word in _VIDEO_FALSE_FRIENDS:
            stripped = stripped.replace(word, "")
        if not _VIDEO_PAT.search(stripped):
            has_video = False

    # ---- 视频 vs 图片：同时出现时看谁更像「主需求」
    if has_video and has_image:
        # 「做一支 MV，先出一张封面」——主需求是视频
        if re.search(r"(MV|mv|视频|动画|短片|成片)", body):
            return _result(INTENT_PRODUCE_VIDEO, 0.88, "rule",
                           "同时提到图和视频，以视频为主需求")
        return _result(INTENT_PRODUCE_IMAGE, 0.7, "rule",
                       "同时提到图和视频，视频信号较弱")

    if has_video:
        return _result(INTENT_PRODUCE_VIDEO, 0.9, "rule", "命中成片/动画词")

    if has_image:
        # 图片和文字同时出现：「画一只 clawd，顺便写句配文」——主需求是图
        if has_text and not re.search(r"(画|图|绘制)", body):
            return _result(INTENT_WRITE_TEXT, 0.75, "rule", "主要是文字需求")
        return _result(INTENT_PRODUCE_IMAGE, 0.9, "rule", "命中画图/图片词")

    if has_text:
        return _result(INTENT_WRITE_TEXT, 0.85, "rule", "命中写作词")

    # ---- 什么都没命中：不敢下结论，交下一层
    return _result(INTENT_CHAT, 0.3, "rule", "关键词没命中，需要模型判断")


# ---------------------------------------------------------------------------
# 第 2 层：轻量小模型
# ---------------------------------------------------------------------------
_SMALL_SYSTEM = (
    "你是意图分类器。只输出一行 JSON，不要解释、不要 markdown。\n"
    "格式：{\"intent\":\"<取值>\",\"confidence\":<0到1的小数>}\n"
    "取值只能是：produce_image / produce_video / write_text / query / chat\n"
    "含义：\n"
    "  produce_image = 用户要一张静态图（画/插画/立绘/海报/头像）\n"
    "  produce_video = 用户要成片、动画、MV、短片、动图\n"
    "  write_text    = 用户只要文字（文案/剧本/邮件/总结/润色）\n"
    "  query         = 用户在问**刚才那个任务/生成的东西**的进度或结果\n"
    "  chat          = 闲聊、提问、讨论方案，不需要产出新东西\n"
    "注意：query 只用于问「我刚才让你做的事怎么样了」；问书里有没有某个东西、\n"
    "问知识、问剧情、问设定，都算 chat。\n"
    "confidence 表示你对这个判断的把握：拿不准就给 0.5 左右。"
)


def small_layer(text: str, *, context: str = "") -> Optional[dict]:
    """第 2 层：小模型。失败返回 None（交给第 3 层）。"""
    if not _enabled("small"):
        return None
    payload = _call_model(_SMALL_SYSTEM, _user_prompt(text, context),
                          model=_small_model_name(), max_tokens=60, temperature=0)
    if not payload:
        return None
    intent = str(payload.get("intent") or "").strip()
    if intent not in ALL_INTENTS:
        return None
    try:
        confidence = float(payload.get("confidence"))
    except (TypeError, ValueError):
        confidence = 0.6
    confidence = max(0.0, min(1.0, confidence))
    return _result(intent, confidence, "small", "小模型判定")


# ---------------------------------------------------------------------------
# 第 3 层：LLM 兜底
# ---------------------------------------------------------------------------
_LLM_SYSTEM = (
    "你在帮一个小说角色扮演应用判断用户想干什么。只输出一行 JSON，不要解释。\n"
    "格式：{\"intent\":\"<取值>\",\"confidence\":<0到1>,\"reason\":\"一句话理由\"}\n"
    "取值：produce_image / produce_video / write_text / query / chat\n"
    "判断要点：\n"
    "* 用户说「上次那个」「再做一个」时，结合上下文判断他上次要的是什么。\n"
    "* 指代（那个/它/这个）要靠上下文还原成具体要产出的东西。\n"
    "* 只是讨论、评价、提问 -> chat；明确要交付物才选前三个。\n"
    "* query 只用于问「我刚让你做的任务」的进度/结果；问知识、问剧情、\n"
    "  问书里有没有某物，都算 chat。\n"
    "* 要视频（动画/MV/动图）选 produce_video，要单张图选 produce_image。\n"
)


def llm_layer(text: str, *, context: str = "") -> Optional[dict]:
    """第 3 层：LLM 兜底。失败返回 None（调用方退回 chat）。"""
    if not _enabled("llm"):
        return None
    payload = _call_model(_LLM_SYSTEM, _user_prompt(text, context),
                          model="", max_tokens=120, temperature=0)
    if not payload:
        return None
    intent = str(payload.get("intent") or "").strip()
    if intent not in ALL_INTENTS:
        return None
    try:
        confidence = float(payload.get("confidence"))
    except (TypeError, ValueError):
        confidence = 0.7
    return _result(intent, max(0.0, min(1.0, confidence)), "llm",
                   str(payload.get("reason") or "LLM 兜底判定")[:120])


# ---------------------------------------------------------------------------
# 编排：逐层升级
# ---------------------------------------------------------------------------
#: 各层命中计数（进程内，给 /api/system/intent-stats 看实际分布）
_STATS: dict[str, int] = {"rule": 0, "small": 0, "llm": 0, "error": 0}
_STATS_LOCK = __import__("threading").Lock()


def stats() -> dict:
    """各层命中次数。用来回答「到底有多少句子真的需要大模型」。"""
    with _STATS_LOCK:
        total = sum(_STATS.values()) or 0
        return {
            "counts": dict(_STATS),
            "total": total,
            "rule_ratio": round(_STATS["rule"] / total, 3) if total else 0.0,
            "llm_ratio": round(_STATS["llm"] / total, 3) if total else 0.0,
        }


def reset_stats() -> None:
    with _STATS_LOCK:
        for key in _STATS:
            _STATS[key] = 0


def _bump(layer: str) -> None:
    with _STATS_LOCK:
        _STATS[layer] = _STATS.get(layer, 0) + 1


def classify(text: str, *, context: str = "", use_llm: bool = True) -> dict:
    """三层依次尝试，返回最终判定。

    ``context`` 是最近几轮对话（可选）。有关联指代时它能显著提升第 2/3 层
    的准确率；第一层用不到它。
    """
    body = str(text or "").strip()
    if not body:
        return _result(INTENT_CHAT, 0.99, "rule", "空输入")

    accept, _unsure = _thresholds()

    # ---- 第 1 层
    first = rule_layer(body)
    if first["confidence"] >= accept:
        _bump("rule")
        return first

    # ---- 第 2 层
    second = small_layer(body, context=context)
    if second and second["confidence"] >= accept:
        _bump("small")
        return second

    # ---- 第 3 层
    if use_llm:
        third = llm_layer(body, context=context)
        if third:
            _bump("llm")
            return third

    # 全都没成：第 2 层拿不准就用它（比第 1 层的 0.3 更有信息量），否则用第 1 层
    if second:
        _bump("small")
        return second
    _bump("error")
    return first


def classify_intent(text: str, *, context: str = "") -> str:
    """只要意图字符串的便捷入口（给 admin_agent 用）。"""
    return str(classify(text, context=context).get("intent") or INTENT_CHAT)


# ---------------------------------------------------------------------------
# 内部工具
# ---------------------------------------------------------------------------
def _result(intent: str, confidence: float, layer: str, reason: str) -> dict:
    return {
        "intent": intent,
        "confidence": round(float(confidence), 3),
        "layer": layer,
        "reason": str(reason or "")[:160],
    }


def _user_prompt(text: str, context: str) -> str:
    parts = []
    if context.strip():
        parts.append(f"最近的对话：\n{context.strip()[:1200]}")
    parts.append(f"用户这句话：\n{text.strip()[:600]}")
    return "\n\n".join(parts)


def _small_model_name() -> str:
    """第 2 层用哪个模型：配了 intent_small_model 就用它，否则复用主模型。"""
    try:
        from core.config import get_settings

        settings = get_settings()
        return str(getattr(settings, "intent_small_model", "")
                   or settings.deepseek_model or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def _call_model(system: str, user: str, *, model: str,
                max_tokens: int, temperature: float) -> dict:
    """调一次模型并解析 JSON。失败返回 {}（由调用方决定怎么退）。"""
    try:
        from core.config import get_settings

        settings = get_settings()
        key = str(settings.deepseek_api_key or "").strip()
        if not key:
            return {}
        from openai import OpenAI

        client = OpenAI(api_key=key,
                        base_url=str(getattr(settings, "deepseek_base_url", "")
                                     or "https://api.deepseek.com"))
        response = client.chat.completions.create(
            model=model or str(settings.deepseek_model or "deepseek-chat"),
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": user}],
            max_tokens=max_tokens,
            temperature=temperature,
        )
        raw = (response.choices[0].message.content or "").strip()
        return _parse_json(raw)
    except Exception:  # noqa: BLE001 - 意图判定失败不能拖垮整轮
        logger.exception("意图识别：模型调用失败")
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
        return payload if isinstance(payload, dict) else {}
    except Exception:  # noqa: BLE001
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            return {}
        try:
            payload = json.loads(text[start:end + 1])
            return payload if isinstance(payload, dict) else {}
        except Exception:  # noqa: BLE001
            return {}
