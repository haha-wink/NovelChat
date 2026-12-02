"""工作模式的管理员 Agent：ReAct 调度器。

管理员不是书架成员（不写 characters / shelf_members，避免污染用户数据），
工作模式每一轮由 ``prepare_node`` 临时拉起：

```
Thought     拆目标：这件事该谁做、先做什么
Action      派发给角色 Agent（角色自己再跑一轮：思考 → 调工具 → 汇报）
Observation 收报告 + 任务状态
循环        没完成就重新规划，最多 MAX_CYCLES 轮
```

管理员自己的记忆分三层（和角色 Agent 对齐，但没有初始记忆——它不是小说里的人）：

* 工作记忆：当前对话的 plan / dispatch / observation（``working_memory``，agent_id=admin）
* 短期上下文：本次请求的对话（调用方传入最近几条），以及各角色共享的工作记忆
* 长期记忆：``manager_memories.kind='admin'``，按书架存，跨对话

管理员**只读**角色的工作记忆，用来校验/防冲突；自己的调度笔记写台账。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from typing import Any, Callable, Optional

from core import database as db
from core.config import get_settings

logger = logging.getLogger(__name__)

#: 管理员最多重新规划几次（每次规划最多派发 MAX_STEPS 个角色任务）
MAX_CYCLES = 3
MAX_STEPS = 3
#: 单次模型调用的 token 上限
MAX_TOKENS = 900

ADMIN_AGENT_ID = "admin"

_PLAN_PROMPT = """你是工作模式的管理员 Agent，负责统筹一个「角色群」完成用户的任务。

用户的话：
{text}

群里的角色（各自有专长和记忆，你看不到他们的完整记忆，但能看到共享工作记忆）：
{roster}

**这台机器现在可用的技能（按模块分好，派活时指明用哪个）**：
{skills}

这个对话已有的工作记忆（含各角色汇报）：
{notes}

管理员长期记忆（以前的书架经验）：
{long_term}

你是**调度者**：自己不生产任何东西（不写剧本、不调渲染、不生成图片），
只做三件事——认意图、派活、把子 Agent 的产出整合成一段话交给用户。

**认意图是第一步，也是最容易出错的一步。** 先问自己：
1. 用户这次要**交付什么**？（一段文字 / 一张图 / 一支成片 / 只是问个问题）
2. 这件事需要**哪些技能或工具**？（写作技能 / 出图 / 动画渲染 / 查任务状态）
3. 哪些部分能**并行**、哪些必须**等前一步的结果**？

只有想清楚「要什么」和「用什么」，才谈得上派给谁。**不要跳过这一步直接派人**：
先派人再想用什么工具，角色就会回你「我没有权限」——它确实没有，因为主 Agent
根本没规划该给它什么工具。

如果用户要的是一个**看得见的产出物**（图片/成片/动画），且当前对话还没有工作流
在跑，系统会先开工作流面板逐环节审核；这时你的任务是配合面板，不要另起一份任务。

请先判断意图，再拆解目标成子任务，并**标出子任务之间的依赖**（这决定并行还是串行）：
只输出 JSON：
{{"thought": "你的判断（一两句）",
  "intent": "produce_video | write_text | query_status | chitchat | unclear",
  "goal": "整体目标（一句话）",
  "steps": [{{"agent": "角色名",
             "task": "给这个角色的具体任务（一句话）",
             "depends_on": []}}],
  "done": false}}

规则：
- steps 最多 {max_steps} 个，只挑真正需要的角色；没人能做的部分在 thought 里说明。
- **depends_on** 填这一步依赖的前面步骤的**下标**（从 0 开始）。
  留空 `[]` 表示和别的步骤没有依赖，可以**并行**跑。
  例如：先定角色(0)、再出分镜(1，依赖 0)、同时写歌词(2，不依赖任何) → 2 和 1 可以并行。
- 有先后顺序就必须写 depends_on，别让两个会互相覆盖产物的步骤并行。
- 任务要具体、可执行；不要派「和用户聊天」这种空任务。
- 角色名必须从上面的名单里选，选不到就留空 steps。
- 你自己**没有**生产能力：不要指望「你自己顺手做掉」，要么派出去，要么说明做不了。

【渲染器硬边界，非常重要】
画面只能画：场景 / 天气 / 时间段 / 配色 / 镜头运动（车站、火车、雨、雪、月亮、星星、山、海、城市、窗、路、花、伞…）
以及逐句歌词字幕。做不到：人物长相/性别/服装、具体剧情表演、谐音梗字幕替换、
屏幕内外特效、逐帧卡点。
- 用户要的东西超出边界时，翻译成「画面里能出现的场景/物件」（例如「锦鲤」→ 画面里的鱼和河），
  并在汇总里如实说明哪些做不到；**不要替用户脑补分镜和人物**。
- 拆分任务时让角色只提「场景/镜头」层面的方案，不要让角色替用户编剧情。

【两条渲染路线怎么选】
- 需求里有人物/剧情（女主、男主、火车离站进站、首尾呼应、电视、锦鲤、谐音梗、
  字幕划改、小花贯穿）→ 派角色用 story_mv_start（action="story"）。
- 只有氛围/场景/天气/风格（雨夜车站、海边、星空）→ 用 animation_start。
- 两条路线不要同时用；剧情 MV 的人物只是剪影插画，不是写实，汇报里要说清。

【一个需求只起一个任务】
- 渲染任务只能派给**一个**角色去调工具；其他角色只出方案 / 分镜 / 配色建议，不要让他们也起任务。
- 方案型任务里别写「渲染/生成/做一版」，写「给出…方案」「列出…分镜」，否则角色会误以为要自己起任务。
- 用户同一个需求连续追问时，先看工作记忆里有没有刚起的任务；有就只补方案或换画质，别重复开新任务。

【派活必须可执行】
- 角色能做的只有：起渲染任务、查任务状态、改需求重渲、写文字方案。
- 不要派「看关键帧/确认画面/核对截图/检查成片内容」——角色看不了图，只会回「我做不到」。
- 派给执行角色时必须把用户的风格词原样带上（水墨/像素/赛博朋克/胶片…），
  不要改写成「写实」「电影感」，也不要省略；风格丢了渲染会退回默认水彩。
- 用户没提风格时**不要自己发明**「写实/电影感」：留空，系统用默认水彩；
  「写实」这种词会被识别成胶片风，但模板画不出写实画面，只会名不副实。
- 修改已渲染的任务：派「改需求并重渲」，任务里写清改哪一处，并带上任务号（anim_…）。

【必须派活的情况】
只要用户这句话是在提产出需求（视频 / MV / 动画 / 分镜 / 渲染 / 画面 / 成片 / 歌词画面…）
或者是在修改、补充这类需求，**steps 至少要有 1 个**，派给角色去执行（调用动画工具）。
不允许把它当成「信息整理」后直接汇总；只有纯闲聊、纯查询、纯记笔记才允许 steps 为空。
"""

_EVAL_PROMPT = """你是工作模式的管理员 Agent，正在循环推进用户的任务。

整体目标：{goal}
用户的话：{text}

本轮各角色汇报：
{reports}

当前任务状态：
{jobs}

请判断整体目标是否已经完成。只输出 JSON：
{{"done": true/false,
  "thought": "一句话判断",
  "summary": "如果 done=true，给用户的最终汇总（两三句，说明做了什么、结果在哪）",
  "next": [{{"agent": "角色名", "task": "还差的部分派给谁"}}]}}

规则：
- 如果用户要的是成片（MV/视频/渲染），**必须看到本轮的渲染任务**（jobs 非空）或角色明确
  说明「渲染器做不到/缺少素材」才允许 done=true；只是聊完方案不算完成。
- 如果角色汇报里已经明确完成（例如「已开渲任务 anim_xxx」），done=true。
- 角色汇报出现「做不到 / 没有权限 / 看不了」时，**不要原样再派一次**：
  换成「改需求重渲」或直接收尾并在汇总里说明边界。
- 如果还缺关键信息/还有没做的部分，done=false，next 最多 {max_steps} 个。
- 做不了的部分要如实写进 summary，不要假装完成。
"""

#: 一眼能看出「这是要产出成片」的词：管理员不能只汇总，必须派活
_ACTION_HINTS = (
    "渲染", "视频", "MV", "mv", "动画", "成片", "歌词", "画面", "镜头", "分镜",
    "重渲", "做一段", "生成", "剪",
    # 图片/画面类：以前漏了这些，「帮我画一个 clawd」不算产出需求，
    # 角色就只会回一句「我没有权限」，什么也没做。
    "画一", "画个", "画张", "画一个", "画一张", "绘制", "出图", "做图",
    "插画", "立绘", "海报", "封面", "头像", "壁纸", "配图",
)


#: 「明显在要求动手做」的动词：光有场景词/画面词不算（"配色方案"不该起任务）
_EXECUTE_HINTS = (
    "起一个", "起个", "起一版", "开渲", "直接出", "出片",
    "做一段", "做一个", "做一版", "做成", "做版", "渲染成片", "渲染一版",
    "生成", "起一个", "起个", "开渲", "拍一段", "剪一段", "来一段", "出一段",
    "输出成片", "重渲",
)


def _looks_like_video_request(text: str) -> bool:
    return any(word in (text or "") for word in _ACTION_HINTS)


#: 渲染器做不到的东西 → 汇总里要明说，别让用户以为「画面元素对了 = 需求做完了」
_LIMIT_WORDS: tuple[tuple[str, str], ...] = (
    ("女主", "人物长相"),
    ("男主", "人物长相"),
    ("人物", "人物长相"),
    ("剧情", "剧情表演"),
    ("谐音", "谐音梗字幕"),
    ("字幕替换", "屏幕字幕替换"),
    ("特效", "屏幕内外特效"),
)


def _limits_note(text: str) -> str:
    """把用户需求里超出渲染器能力的那部分列出来，附在汇总后面。"""
    hits = [label for word, label in _LIMIT_WORDS if word in (text or "")]
    if not hits:
        return ""
    return "（说明：渲染器只能画场景/物件/镜头，" + "、".join(
        dict.fromkeys(hits)
    ) + "做不到，已用画面元素近似表达。）"


#: 只要一张图的需求词（和 workflow.manager._IMAGE_HINTS 保持一致）
_IMAGE_WORDS = (
    "画一", "画个", "画张", "画一个", "画一张", "帮我画", "给画", "画一下",
    "绘制", "生成图", "出图", "做图", "一张图", "图片", "插画", "立绘",
    "海报", "封面", "头像", "壁纸", "表情包", "配图", "改图", "抠图",
)

#: 出现这些说明要的是会动的东西，不是单张图
_MOTION_WORDS = ("MV", "mv", "视频", "动画", "成片", "短片", "镜头", "分镜",
                 "歌词", "配乐", "BPM", "bpm", "时间轴", "渲染成片")


def _wants_image(text: str) -> bool:
    """这句任务是不是「要一张静态图」（而不是成片）。

    给角色决策兜底用：模型有时把「画一个 clawd」当成要成片，
    起一个渲染任务，用户拿到一支视频却不是一张图。
    """
    body = str(text or "")
    if not any(word in body for word in _IMAGE_WORDS):
        return False
    return not any(word in body for word in _MOTION_WORDS)


def _asks_to_render(text: str) -> bool:
    """任务里既有产出物、又有「动手做」的动词，才算真的要起渲染任务。

    只写「给出配色与画面质感方案」的顾问型任务不在此列——否则三个角色
    会一人起一个任务，同一个需求变成三版成片。
    """
    body = text or ""
    if not any(word in body for word in _ACTION_HINTS):
        return False
    # 有产出物 + 有动手动词：要动手
    if any(word in body for word in _EXECUTE_HINTS):
        return True
    # 「帮我画一个 clawd」这类：只有产出物、没有显式动词，但用户就是在要东西。
    # 判据是「用户视角的请求语」——帮/给我/要一个，而不是「给方案」这种顾问语气。
    if any(word in body for word in ("帮我", "给我", "要一个", "要一张", "来一个", "来一张")):
        return not any(word in body for word in ("方案", "建议", "思路", "怎么画", "如何"))
    return False


_ROLE_DECIDE_PROMPT = """你是执行者「{name}」（{role}），主 Agent 把下面这件事派给你：

{task}

工作记忆（检索到的上下文 + 主 Agent 的计划）：
{notes}

**你不是作品里的角色，不要扮演任何人。**「{name}」只是工牌，用户这次要做的
片子里可能有同名角色，那是要生产的素材，不是你自己。

先想清楚：这件事你直接回答/汇报，还是需要调用工具？你有四个工具：

- image_generate：**画一张静态图**（action="image"，给 prompt）：插画/海报/
  封面/头像/立绘。用户要「一张图」就走它，**不要**用 animation——
  那是出片子的，用户会拿到一支视频而不是一张图
- animation_start：起一个氛围动画/MV（action="animation"）
- story_mv_start：起一个**剧情向** MV（action="story"）：人物剪影、火车进出站、
  电视/锦鲤、字幕划改这类叙事需求走它
- animation_status：查某个任务的进度/需求/风格（action="status"，给 job_id）
- animation_rerender：改任务的需求/风格并重渲（action="rerender"，给 job_id，可带新 prompt）
  你**没有**看图/看关键帧的能力：别说"确认了画面"，只能查状态、改需求、重渲。

只输出 JSON：
{{"thought": "一句话",
  "action": "reply" | "image" | "animation" | "story" | "status" | "rerender",
  "job_id": "action=status/rerender 时必填",
  "prompt": "action=image/animation/rerender 时写清楚要做什么"}}

你查任务用 action="status"（给 job_id），改已渲染任务用 action="rerender"
（给 job_id，可带新 prompt）；你**看不了关键帧/截图**，别声称核对过画面。

调用动画工具时，prompt 必须写成**渲染器看得懂的镜头描述**：只写场景、天气、物件、时间段、
配色和风格（例如「水墨风，雨夜车站，站台，伞，远处的月亮，蓝色鱼影」），
不要写人物长相、剧情、谐音梗或屏幕文字特效——这些渲染器做不到，写了也只会得到默认画面。
做不到的部分放在给管理员的汇报里，不要假装完成。
"""


# ---------------------------------------------------------------------------
# 模型调用
# ---------------------------------------------------------------------------
def _llm(
    api_key: str,
    messages: list[dict],
    *,
    json_mode: bool = True,
    temperature: float = 0.3,
) -> str:
    """同步调一次 DeepSeek；在调用方用 to_thread 包起来。"""
    from openai import OpenAI

    settings = get_settings()
    client = OpenAI(api_key=api_key, base_url="https://api.deepseek.com", timeout=60)
    kwargs: dict[str, Any] = {
        "model": settings.deepseek_model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": MAX_TOKENS,
    }
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    response = client.chat.completions.create(**kwargs)
    return (response.choices[0].message.content or "").strip()


def _json(text: str) -> dict:
    """尽量把模型输出解析成 dict；失败返回空 dict（调用方走兜底）。"""
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = raw.strip("`")
        if raw.lower().startswith("json"):
            raw = raw[4:]
        raw = raw.strip()
    try:
        data = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        start, end = raw.find("{"), raw.rfind("}")
        if start < 0 or end <= start:
            return {}
        try:
            data = json.loads(raw[start:end + 1])
        except (json.JSONDecodeError, ValueError):
            return {}
    return data if isinstance(data, dict) else {}


# ---------------------------------------------------------------------------
# 记忆
# ---------------------------------------------------------------------------
def _shared_notes(conversation_id: str, query: str = "") -> str:
    """管理员视角的工作记忆：所有 agent 的笔记（自己 + 角色）。

    给了 ``query`` 就走检索（只捞和这次需求相关的几条），否则退回最近若干条。
    """
    try:
        if query:
            from services.memory import working_memory

            picked = working_memory.recall(
                conversation_id, query, limit=10, max_chars=1800)
            if picked:
                return picked
        return db.working_memory_text(conversation_id, limit=40)[:1800]
    except Exception:  # noqa: BLE001
        return ""


def _recall_for(conversation_id: str, task: str, *, limit: int = 6) -> str:
    """给子 Agent 的检索式工作记忆。

    子 Agent **没有初始记忆**（不注入原著片段、不带上次任务的上下文），
    每次只按派给它的任务检索几条相关的，用完即弃。
    """
    try:
        from services.memory import working_memory

        return working_memory.recall(
            conversation_id, task, limit=limit, max_chars=900)
    except Exception:  # noqa: BLE001
        return ""


def _long_term(shelf_id: str) -> str:
    try:
        rows = db.list_manager_memories(shelf_id, kind="admin", limit=6)
    except Exception:  # noqa: BLE001
        return ""
    if not rows:
        return ""
    return "\n".join(f"- {str(row.get('content') or '')[:160]}" for row in rows)


def _remember(
    conversation_id: str,
    content: str,
    *,
    kind: str,
    shelf_id: str = "",
    user_id: str = "",
    agent_id: str = ADMIN_AGENT_ID,
) -> None:
    if not conversation_id or not content:
        return
    try:
        from services.memory import working_memory

        working_memory.remember(
            conversation_id, content, shelf_id=shelf_id, user_id=user_id,
            kind=kind, mode="work", agent_id=agent_id,
        )
    except Exception:  # noqa: BLE001 - 记忆失败不能挡住调度
        logger.exception("管理员写工作记忆失败（已忽略）")


# ---------------------------------------------------------------------------
# 角色 Agent 的 ReAct（收到任务 -> 思考 -> 调工具/回答 -> 汇报）
# ---------------------------------------------------------------------------
def build_role_tools(
    *,
    notes: str,
    conversation_id: str,
    assets: list[dict],
    allow_tool: bool,
) -> list:
    """给子 Agent 一套**真能调**的工具。

    以前角色 Agent 构造时根本没传 ``tools=``，它的工具列表是空的——所以它
    如实回一句「本会话工具列表中仍无 image_generate」，这不是模型幻觉，是事实。
    生产动作全靠 ``_role_react`` 里 if/else 硬编码，模型只能靠提示词猜自己
    能干什么，猜不到就报「没有权限」。

    这里把生产工具绑上当前上下文（对话/素材/记忆），交给 Agent 自己决定调哪个。
    ``allow_tool=False`` 时只给只读的查询工具：工作流已接管或本轮已起过任务时，
    不能再起第二份，否则任务栏会出现重复成片。
    """
    from agno.tools import Function

    def image_generate(prompt: str, style: str = "watercolor") -> str:
        """按描述画一张静态图（插画/海报/封面/头像/立绘），返回图片路径。

        Args:
            prompt: 要画什么（主体、场景、配色、构图、风格）
            style: 风格，默认 watercolor（水彩）
        """
        try:
            from skills.work.image_gen import engine as image_engine

            result = image_engine._tool_image_generate(
                {"prompt": prompt, "style": style})
        except Exception as exc:  # noqa: BLE001 - 失败要如实告诉模型
            return f"出图失败：{exc}"
        if not result.get("ok"):
            return f"出图失败：{result.get('error') or '未知原因'}"
        return f"已出图：{result.get('path')}"

    def animation_status(job_id: str) -> str:
        """查某个渲染任务的进度/需求/风格。

        Args:
            job_id: 任务号（anim_ 开头）
        """
        return _job_status_report(job_id)

    tools: list = [Function.from_callable(image_generate),
                   Function.from_callable(animation_status)]
    if not allow_tool:
        return tools

    def animation_start(prompt: str) -> str:
        """起一个氛围动画/MV 渲染任务，返回任务号。

        Args:
            prompt: 要做什么（场景、天气、物件、配色、风格）
        """
        tool = _animation_tool(prompt, notes, assets, conversation_id)
        if tool.get("ok"):
            return f"已开渲动画任务：{'、'.join(tool.get('jobs') or [])}"
        return f"起渲染任务失败：{tool.get('error') or '未知原因'}"

    def story_mv_start(prompt: str) -> str:
        """起一个**剧情向** MV（人物剪影、火车进出站、车窗、字幕划改）。

        Args:
            prompt: 剧情需求（事件顺序、画面元素）
        """
        tool = _story_tool(prompt, notes, assets, conversation_id)
        if tool.get("ok"):
            return f"已开渲剧情 MV：{'、'.join(tool.get('jobs') or [])}"
        return f"起剧情 MV 失败：{tool.get('error') or '未知原因'}"

    tools.extend([Function.from_callable(animation_start),
                  Function.from_callable(story_mv_start)])
    return tools


def _role_agent(api_key: str, member: dict, *, tools: Optional[list] = None) -> Optional[Any]:
    from agent import manager

    character = db.get_character(str(member.get("character_id") or ""))
    if not character:
        return None
    book = db.get_book(str(character.get("book_id") or "")) or {}
    try:
        return manager.get_agent(
            api_key=api_key,
            character=character,
            book_title=book.get("title") or "",
            user_name="朋友",
            work_mode=True,
            tools=tools,
        )
    except Exception:  # noqa: BLE001
        logger.exception("管理员：构建角色 Agent 失败：%s", member.get("name"))
        return None


def _role_reply(api_key: str, member: dict, task: str, notes: str,
                conversation_id: str, *, tools: Optional[list] = None) -> str:
    agent = _role_agent(api_key, member, tools=tools)
    if agent is None:
        return f"（{member.get('name')} 不在线，没能接这个任务）"
    prompt = (
        f"【派给你的任务】{task}\n\n"
        f"【工作记忆（检索到的上下文）】\n{notes[:1200] or '（空）'}\n\n"
        "汇报你这一步交付了什么、下一步该谁做。用两三句话，说事实不说客套；"
        "做不到就直说卡在哪，不要假装完成。\n"
        "注意：不要扮演作品里的角色，也不要模仿任何人的语气——你只是在汇报工作。"
    )
    response = agent.run(
        prompt,
        user_id="",
        session_id=f"work:{conversation_id}:{member.get('character_id') or ''}",
    )
    return str(getattr(response, "content", "") or "").strip()


def _bpm_hint(text: str) -> float:
    """从需求里认 BPM（"154 BPM" / "154BPM"），认不出来返回 0。"""
    import re as _re

    match = _re.search(r"(\d{2,3})\s*(?:bpm|BPM|拍/分|每分钟)", str(text or ""))
    return float(match.group(1)) if match else 0.0


def _section_hint(text: str) -> str:
    """从需求里认「主歌 / 副歌」：认不出来交给引擎，认出来只渲这一段。"""
    body = str(text or "")
    if any(word in body for word in ("副歌", "高潮", "chorus")):
        return "chorus"
    if any(word in body for word in ("主歌", "verse")):
        return "verse"
    return ""


_STAGE_TEXT = {
    "queued": "排队中", "scaffold": "搭项目", "storyboard": "写分镜",
    "awaiting_confirmation": "等确认", "render": "逐帧渲染", "encode": "编码",
    "done": "完成", "failed": "失败",
}


def _job_status_report(job_id: str) -> str:
    """查任务状态：角色不会「看不见任务」了，能如实汇报进度。"""
    if not job_id:
        return "没给任务号，也没在本轮笔记里找到最近的动画任务。"
    try:
        from skills.work.animation import engine as animation_engine

        job = animation_engine.job_status(job_id)
    except Exception as exc:  # noqa: BLE001
        return f"查任务 {job_id} 失败：{exc}"
    if not job:
        return f"没有找到任务 {job_id}（可能已被删除）。"
    stage = _STAGE_TEXT.get(str(job.get("stage") or ""), str(job.get("stage") or "未知"))
    percent = int(round(float(job.get("progress") or 0) * 100))
    return (
        f"任务 {job_id}：{stage}（{percent}%），风格 {job.get('style') or '水彩'}，"
        f"需求：{str(job.get('prompt') or '')[:80]}"
    )


def _job_rerender(job_id: str, prompt: str, notes: str) -> str:
    """改需求/风格并重渲：这是「修改已渲染任务」唯一靠谱的做法。"""
    if not job_id:
        return "没给任务号，也没在本轮笔记里找到最近的动画任务，无法重渲。"
    try:
        from skills.work.animation import engine as animation_engine
        from skills.work.animation.styles import resolve_style

        job = animation_engine.job_status(job_id)
        if not job:
            return f"没有找到任务 {job_id}（可能已被删除）。"
        new_prompt = " ".join(str(prompt or "").split())
        if not new_prompt:
            # 没给新需求：只按原需求+补充笔记重渲（风格也重新解析一次）
            new_prompt = str(job.get("prompt") or "")
        style = resolve_style(f"{new_prompt} {notes}")
        updated = animation_engine.update_prompt(job_id, new_prompt, style=style)
        if not updated.get("ok"):
            return f"改需求失败：{updated.get('error') or '未知原因'}"
        result = animation_engine.rerender(job_id, str(job.get("quality") or "fast"))
        if not result.get("ok"):
            return f"{job_id} 已改需求，但重渲没起来：{result.get('error') or '未知原因'}"
        return f"已按新需求重渲 {job_id}（风格 {style}），进度看任务栏。"
    except Exception as exc:  # noqa: BLE001
        logger.exception("角色：重渲任务失败")
        return f"重渲任务失败：{exc}"


def _story_tool(
    prompt: str, notes: str, assets: list[dict], conversation_id: str
) -> dict:
    """剧情 MV：人物/火车/电视/锦鲤/字幕划改，走 story 渲染路线。"""
    from skills.work.animation import engine

    text = " ".join(str(prompt or "").split())
    if not any(word in text for word in ("女主", "男主")):
        tail = " ".join(str(notes or "").split())[-300:]
        text = f"{text}；用户需求：{tail}".strip()

    lyrics_file = ""
    audio = ""
    images: list[str] = []
    for asset in assets or []:
        kind = str(asset.get("kind") or "")
        path = str(asset.get("path") or "")
        if kind == "lyrics":
            lyrics_file = path
        elif kind == "audio":
            audio = path
        elif kind in ("storyboard", "image", "picture"):
            if path:
                images.append(path)
    if not lyrics_file or not audio or not images:
        try:
            previous = engine.list_jobs(limit=5, conversation_id=conversation_id)
        except Exception:  # noqa: BLE001
            previous = []
        if previous:
            last = previous[0]
            lyrics_file = lyrics_file or str(last.get("lyrics_file") or "")
            audio = audio or str(last.get("audio") or "")
            images = images or list(last.get("images") or [])

    job = engine.create_job(
        text,
        style="ink",
        lyrics_file=lyrics_file,
        audio=audio,
        section=_section_hint(f"{prompt} {notes}"),
        quality="fast",
        conversation_id=conversation_id,
        renderer="story",
        images=images,
        bpm=_bpm_hint(f"{prompt} {notes}"),
    )
    return {
        "ok": bool(job.get("id")),
        "jobs": [job["id"]] if job.get("id") else [],
        "error": "" if job.get("id") else "剧情渲染没起任务",
    }


def _animation_tool(
    prompt: str, notes: str, assets: list[dict], conversation_id: str
) -> dict:
    """角色 Agent 的工具：起一个动画/MV 任务。

    ``notes``（共享工作记忆）里往往有用户前面说过的场景/风格词，但角色给的工具 prompt
    可能只写了一句「做这个 MV」。这里把笔记里的场景词并进去：引擎按关键词排镜头，
    没有关键词时只会轮换 8 种默认构图——那正是"视频没接住需求"的根因。
    """
    import skills
    from skills.work.animation.scene_gen import scene_keywords
    from skills.work.animation.styles import resolve_style

    skill = skills.get("animation")
    if skill is None:
        return {"ok": False, "error": "动画技能没加载"}
    text = prompt
    try:
        words = scene_keywords(f"{prompt} {notes}")
        if words:
            text = f"{prompt}；画面元素：{'、'.join(words[:12])}"
    except Exception:  # noqa: BLE001 - 关键词提取失败就把原 prompt 交出去
        logger.exception("管理员：提取画面关键词失败（已忽略）")
    payload = {
        "text": text,
        "emotion": "平静",
        "intent": "work",
        "style": resolve_style(f"{prompt} {notes}"),
        "section": _section_hint(f"{prompt} {notes}"),
        "lyrics": "",
        "lyrics_file": "",
        "audio": "",
        "duration": 0,
        "conversation_id": conversation_id,
    }
    for asset in assets or []:
        kind = str(asset.get("kind") or "")
        path = str(asset.get("path") or "")
        if kind == "lyrics":
            payload["lyrics_file"] = path
        elif kind == "audio":
            payload["audio"] = path
    # 「再改一版」这类消息通常不带附件，但歌和歌词早就传过了：
    # 从本对话最近一个任务里继承，否则新任务会变成没有歌词/配乐的默认画面。
    if not payload["lyrics_file"] or not payload["audio"]:
        try:
            from skills.work.animation import engine as animation_engine

            previous = animation_engine.list_jobs(
                limit=5, conversation_id=conversation_id
            )
        except Exception:  # noqa: BLE001 - 查历史失败就当没有
            previous = []
        if previous:
            last = previous[0]
            if not payload["lyrics_file"]:
                payload["lyrics_file"] = str(last.get("lyrics_file") or "")
            if not payload["audio"]:
                payload["audio"] = str(last.get("audio") or "")
    try:
        result = skill.run(payload)
    except Exception as exc:  # noqa: BLE001
        logger.exception("管理员：动画工具失败")
        return {"ok": False, "error": str(exc)}
    jobs = []
    for output in getattr(result, "outputs", []) or []:
        if isinstance(output, dict) and output.get("ok") and output.get("job_id"):
            jobs.append(str(output["job_id"]))
    return {"ok": bool(jobs), "jobs": jobs,
            "error": "" if jobs else "动画技能没有起任务"}


def _plan_layers(steps: list[dict]) -> list[list[int]]:
    """按 depends_on 把步骤分层：同一层之间没有依赖，可以并行。

    返回 ``[[0, 2], [1]]`` 这样的下标分层。依赖成环时退化成逐层单跑
    （宁可慢，也不能让两个会互相覆盖产物的步骤同时跑）。
    """
    total = len(steps)
    deps: list[set[int]] = []
    for index, step in enumerate(steps):
        raw = step.get("depends_on") if isinstance(step, dict) else None
        picked: set[int] = set()
        if isinstance(raw, list):
            for item in raw:
                try:
                    value = int(item)
                except (TypeError, ValueError):
                    continue
                # 只认「前面」的步骤：依赖后面的或自己都是无效的
                if 0 <= value < index:
                    picked.add(value)
        deps.append(picked)

    layers: list[list[int]] = []
    placed: set[int] = set()
    while len(placed) < total:
        ready = [i for i in range(total)
                 if i not in placed and deps[i] <= placed]
        if not ready:
            # 成环：把还没放进去的按顺序逐个放，保证能跑完
            ready = [min(i for i in range(total) if i not in placed)]
        layers.append(ready)
        placed.update(ready)
    return layers


async def _run_step(api_key: str, member: dict, task: str, **kwargs) -> dict:
    """跑一个子 Agent 的步骤（并行时被 gather 调）。"""
    try:
        return await _role_react(api_key, member, task, **kwargs)
    except Exception as exc:  # noqa: BLE001 - 单个子 Agent 失败不能拖垮整层
        logger.exception("子 Agent 执行失败：%s", member.get("name"))
        return {"agent": member.get("name") or "", "action": "reply",
                "thought": "", "report": f"（执行失败：{exc}）", "jobs": []}


async def _role_react(
    api_key: str,
    member: dict,
    task: str,
    *,
    notes: str,
    conversation_id: str,
    assets: list[dict],
    allow_tool: bool = True,
) -> dict:
    """子 Agent 自己的一轮 ReAct：思考 -> 决定调工具还是直接汇报。

    ``notes`` 是主 Agent 的计划；这里再按**这个子任务**检索几条相关工作记忆，
    两者拼起来给它——子 Agent 没有初始记忆，只有这次任务需要的那一点上下文。
    """
    # 真的把工具交给它：以前 Agent 构造时没传 tools，它的工具列表是空的，
    # 只能说「我没有 image_generate 权限」——那是事实。
    role_tools = build_role_tools(
        notes=notes, conversation_id=conversation_id,
        assets=assets, allow_tool=allow_tool,
    )
    recalled = await asyncio.to_thread(_recall_for, conversation_id, task)
    context = (notes or "").strip()
    if recalled:
        context = f"{context}\n\n【按任务检索到的记忆】\n{recalled}".strip()
    decision_prompt = _ROLE_DECIDE_PROMPT.format(
        name=member.get("name") or "执行者",
        role=member.get("role") or "制作人员",
        task=task,
        notes=(context or "（空）")[:1400],
    )
    decision: dict = {}
    try:
        decision = _json(await asyncio.to_thread(
            _llm, api_key,
            [{"role": "user", "content": decision_prompt}],
        ))
    except Exception:  # noqa: BLE001 - 决定失败就直接按普通汇报走
        logger.exception("管理员：角色 ReAct 决策失败：%s", member.get("name"))

    action = str(decision.get("action") or "reply").strip().lower()
    thought = str(decision.get("thought") or "").strip()
    # 起任务的三条路（animation / story / rerender）都要受 allow_tool 管：
    # 工作流已经接管，或本轮已有角色起过任务时，一律只汇报。
    if not allow_tool and action in ("animation", "story", "rerender", "image"):
        action = "reply"
        thought = thought or "本轮已有任务在跑（或工作流已接管），我只汇报方案"
    # 模型有时把「做 MV」当成「聊方案」，任务里明明写着渲染/分镜还选 reply。
    # 这种硬需求直接改走工具，不让它用一段话把活糊过去。
    if (allow_tool and action not in ("animation", "story", "status", "rerender", "image")
            and _asks_to_render(task)):
        # 要一张图就别起渲染任务：用户会拿到一支视频而不是一张图
        action = "image" if _wants_image(task) else "animation"
        thought = thought or ("这是要一张图，直接出图"
                              if action == "image" else "这是产出需求，直接调动画工具")
    job_id = str(decision.get("job_id") or "").strip()
    if action in ("status", "rerender") and not job_id:
        # 没给任务号：从共享笔记里捞一个最近的任务号
        found = re.findall(r"anim_[0-9a-f]{6,}", notes or "")
        job_id = found[-1] if found else ""

    if action == "status":
        report = await asyncio.to_thread(_job_status_report, job_id)
        return {
            "agent": member.get("name") or "",
            "action": "status",
            "thought": thought or "查一下任务进度",
            "report": report,
            "jobs": [],
        }

    if action == "rerender":
        tool_prompt = str(decision.get("prompt") or "").strip()
        report = await asyncio.to_thread(
            _job_rerender, job_id, tool_prompt, notes
        )
        return {
            "agent": member.get("name") or "",
            "action": "rerender",
            "thought": thought or "按新需求重渲",
            "report": report,
            "jobs": [],
        }

    if action == "image":
        tool_prompt = str(decision.get("prompt") or task).strip()
        try:
            from skills.work.image_gen import engine as image_engine

            result = await asyncio.to_thread(
                image_engine._tool_image_generate, {"prompt": tool_prompt}
            )
        except Exception as exc:  # noqa: BLE001 - 出图失败要如实汇报
            logger.exception("管理员：出图失败")
            result = {"ok": False, "error": str(exc)}
        if result.get("ok"):
            report = f"已出图：{result.get('summary') or tool_prompt[:60]}"
        else:
            report = f"想画图但没成功：{result.get('error') or '未知原因'}"
        return {
            "agent": member.get("name") or "",
            "action": "image",
            "thought": thought or "这是要一张图，直接出图",
            "report": report,
            "jobs": [],
        }

    if action == "story":
        tool_prompt = str(decision.get("prompt") or task).strip()
        tool = await asyncio.to_thread(
            _story_tool, tool_prompt, notes, assets, conversation_id
        )
        jobs = "、".join(tool.get("jobs") or [])
        return {
            "agent": member.get("name") or "",
            "action": "story",
            "thought": thought or "这是剧情向 MV，走剧情分镜",
            "report": (f"已开渲剧情 MV：{jobs}。" if jobs
                       else f"剧情 MV 没起来：{tool.get('error') or '未知原因'}"),
            "jobs": list(tool.get("jobs") or []),
        }

    if action == "animation":
        tool_prompt = str(decision.get("prompt") or task).strip()
        tool = await asyncio.to_thread(
            _animation_tool, tool_prompt, notes, assets, conversation_id
        )
        if tool.get("ok"):
            jobs = "、".join(tool.get("jobs") or [])
            return {
                "agent": member.get("name") or "",
                "action": "animation",
                "thought": thought,
                "report": f"已开渲动画任务：{jobs}。",
                "jobs": list(tool.get("jobs") or []),
            }
        return {
            "agent": member.get("name") or "",
            "action": "animation",
            "thought": thought,
            "report": f"想调动画工具但没成功：{tool.get('error') or '未知原因'}",
            "jobs": [],
        }

    try:
        reply = await asyncio.to_thread(
            _role_reply, api_key, member, task, context, conversation_id,
            tools=role_tools,
        )
    except Exception as exc:  # noqa: BLE001
        logger.exception("管理员：角色汇报失败：%s", member.get("name"))
        reply = f"（汇报失败：{exc}）"
    return {
        "agent": member.get("name") or "",
        "action": "reply",
        "thought": thought,
        "report": reply,
        "jobs": [],
    }


# ---------------------------------------------------------------------------
# 管理员主循环
# ---------------------------------------------------------------------------
#: 意图分类：主 Agent 第一步要回答的「用户这次要交付什么」。
#:
#: 这个判断决定后面所有事——开不开工作流面板、派给谁、用哪个技能。
#: 放在代码里而不是全交给模型：模型偶尔会把「画一张图」当成「聊方案」，
#: 判错一次用户就白等一轮。
INTENT_PRODUCE_IMAGE = "produce_image"    # 要一张静态图
INTENT_PRODUCE_VIDEO = "produce_video"    # 要成片/动画
INTENT_WRITE_TEXT = "write_text"          # 只要文字
INTENT_QUERY = "query"                    # 问进度/状态
INTENT_CHAT = "chat"                      # 闲聊


def _recent_context(conversation_id: str, limit: int = 6) -> str:
    """取最近几轮对话，给意图识别做指代还原用。"""
    try:
        from core import database as db

        # list_chat_turns 第一个参数是 shelf_id 且必填，先从对话反查出来
        conv = db.get_conversation(conversation_id) or {}
        shelf_id = str(conv.get("shelf_id") or "")
        if not shelf_id:
            return ""
        turns = db.list_chat_turns(shelf_id, conversation_id=conversation_id,
                                   limit=limit, ascending=False) or []
        turns = list(reversed(turns))
    except Exception:  # noqa: BLE001 - 取不到上下文不影响判定
        return ""
    lines = []
    for turn in turns[-limit:]:
        role = str(turn.get("role") or "")
        name = str(turn.get("speaker_name") or "")
        content = " ".join(str(turn.get("content") or "").split())
        if not content:
            continue
        who = "用户" if role == "user" else (name or role)
        lines.append(f"{who}：{content[:160]}")
    return "\n".join(lines)


def _classify_with_context(text: str, conversation_id: str) -> dict:
    """三层意图识别 + 上下文。失败退回 chat，绝不抛。"""
    try:
        from agent import intent as intent_mod

        context = _recent_context(conversation_id)
        result = intent_mod.classify(text, context=context)
        logger.info("意图：%s -> %s（第 %s 层，置信 %.2f）%s", text[:40],
                    result.get("intent"), result.get("layer"),
                    float(result.get("confidence") or 0), result.get("reason"))
        return result
    except Exception:  # noqa: BLE001
        logger.exception("管理员：意图判定失败（按闲聊处理）")
        return {"intent": INTENT_CHAT, "confidence": 0.0, "layer": "error",
                "reason": "判定异常"}


def classify_intent(text: str, *, context: str = "") -> str:
    """认意图：先认「要交付什么」，再谈派给谁、用什么工具。

    这是主 Agent 的第一职责。判错的代价很实在：
    * 把「画一张图」当成聊天 -> 角色只能说「我没权限」，什么也不产出；
    * 把「写文案」当成要出片 -> 开一堆审核面板，用户只想看一段字。

    判定本身交给 ``agent.intent`` 的三层流水线（关键词 → 小模型 → LLM 兜底）：
    常见需求第一层就定、零延迟；只有「再做一个，就上次那个感觉」这种指代
    才升级到模型，避免每句话都多等一次大模型。
    """
    try:
        from agent import intent as intent_mod

        return intent_mod.classify_intent(text, context=context)
    except Exception:  # noqa: BLE001 - 三层全挂也不能挡住这一轮
        logger.exception("管理员：意图判定失败（按闲聊处理）")
        return INTENT_CHAT


def _open_workflow(*, conversation_id: str, shelf_id: str, user_id: str,
                   text: str, assets: list[dict]) -> Optional[dict]:
    """把工作流面板拉起来（要产出物时由主 Agent 触发）。

    这是主 Agent 的第三步：认完意图，知道「要一张图/一支成片」，就开面板。
    面板会拆环节、逐环节产出、最后把结果给用户预览和修改；主 Agent 随后
    只负责把子 Agent 的产出整合成一段话。

    返回 ``None`` 表示没开（已有流程在跑、或面板不可用），调用方继续走普通
    派活流程——不能让开面板失败把整轮堵死。
    """
    try:
        from services.workflow import manager as workflow_manager

        if not workflow_manager.can_start_new(conversation_id):
            return None
        started = workflow_manager.start(
            conversation_id=conversation_id, shelf_id=shelf_id,
            user_id=user_id, text=text, assets=assets,
        )
        view = workflow_manager.public(started) or {}
        stages = view.get("stages") or []
        titles = " → ".join(str(item.get("title") or "") for item in stages)
        kind = "图片" if str(view.get("kind")) == "image" else "成片"
        reply = (
            f"已开一个{kind}任务，拆成 {len(stages)} 个环节：{titles}。\n"
            "中间环节会自动往下跑，跑到最后一步把结果放上面板，"
            "你在面板里预览、写修改意见或点「通过」。"
        )
        return {"reply": reply, "flow": view}
    except Exception:  # noqa: BLE001 - 开面板失败不能挡住这一轮
        logger.exception("管理员：开工作流面板失败（退回普通派活）")
        return None


def _skill_catalog() -> str:
    """这台机器现在能用的技能，按模块分组（给规划提示用）。

    主 Agent 得知道「有什么工具」才谈得上「派活时指明用哪个」。
    以前它只能凭角色描述猜，猜错了就派给一个没有该工具的角色，
    角色回一句「我没有权限」，用户什么也拿不到。
    """
    try:
        from skills import registry

        return registry.catalog_text("work") or "（没有可用技能）"
    except Exception:  # noqa: BLE001 - 读不到清单不能挡住规划
        logger.exception("管理员：读取技能目录失败")
        return "（技能目录读取失败）"


def _roster(members: list[dict]) -> str:
    lines = []
    for member in members[:24]:
        name = str(member.get("name") or "").strip()
        if not name:
            continue
        role = str(member.get("role") or member.get("profile") or "").strip()
        lines.append(f"- {name}" + (f"（{role[:30]}）" if role else ""))
    return "\n".join(lines) or "（这个书架还没有角色）"


def _strip_name(value: str, members: list[dict]) -> dict:
    """把模型给的角色名对回成员（容忍空格/全半角）。"""
    wanted = value.strip()
    if not wanted:
        return {}
    for member in members:
        name = str(member.get("name") or "").strip()
        if name and (name == wanted or name in wanted or wanted in name):
            return member
    return {}


def _jobs_text(jobs: list[dict]) -> str:
    if not jobs:
        return "（本轮没有新任务）"
    return "\n".join(
        f"- {job.get('id')}：{job.get('prompt') or ''}（{job.get('stage') or '排队'}）"
        for job in jobs
    )


async def run(
    *,
    api_key: str,
    shelf_id: str,
    conversation_id: str,
    text: str,
    members: list[dict],
    emit: Callable[[dict], None],
    user_id: str = "",
    assets: Optional[list[dict]] = None,
    #: 产出需求要不要先开工作流面板。生产默认开；测试派活逻辑时可关掉。
    open_panel: bool = True,
) -> dict:
    """跑一轮管理员 ReAct。

    返回 ``{"claimed": bool, "summary": str}``：
    ``claimed=False`` 表示这轮管理员没接（没有 key / 模型失败 / 没有角色），
    调用方照旧走单技能流程。
    """
    cleaned = " ".join(str(text or "").split())
    if not api_key or not conversation_id or not cleaned:
        return {"claimed": False, "summary": ""}
    if not members:
        return {"claimed": False, "summary": ""}
    if len(cleaned) <= 3 and cleaned not in ("做",):
        # 太短的话大概率是「嗯」「好」：别为一句附和跑三轮模型
        return {"claimed": False, "summary": ""}

    # ---- 第一步：认意图。先弄清「用户要交付什么」，再谈派给谁、用什么工具 ----
    # 带上最近几轮对话：「再做一个，就上次那个感觉」这类指代只能靠上下文还原。
    intent_info = _classify_with_context(cleaned, conversation_id)
    intent = str(intent_info.get("intent") or INTENT_CHAT)
    emit({"type": "admin_intent", "intent": intent, "text": cleaned[:120],
          "layer": intent_info.get("layer"), "confidence": intent_info.get("confidence")})

    # ---- 第二步：要看得见的产出物，就先开工作流面板 ----
    # 面板负责「拆环节 + 逐环节产出 + 最后给你预览和修改」；
    # 主 Agent 不亲自生产，只在这里把面板拉起来，然后配合它调度。
    if open_panel and intent in (INTENT_PRODUCE_IMAGE, INTENT_PRODUCE_VIDEO):
        opened = await asyncio.to_thread(
            _open_workflow, conversation_id=conversation_id, shelf_id=shelf_id,
            user_id=user_id, text=cleaned, assets=assets or [],
        )
        if opened:
            return {"claimed": True, "summary": str(opened.get("reply") or "")}

    notes = await asyncio.to_thread(_shared_notes, conversation_id, cleaned)
    long_term = await asyncio.to_thread(_long_term, shelf_id)
    roster = _roster(members)

    # 工作流已经接管这一轮（等审核 / 正在跑环节）：管理员不能再派「起渲染任务」的活，
    # 否则任务栏会同时出现工作流的成片和管理员另起的一份。只让它汇总/回答。
    workflow_busy = False
    try:
        from services.workflow import manager as workflow_manager

        workflow_busy = workflow_manager.active(conversation_id) is not None
    except Exception:  # noqa: BLE001 - 查不到就当没有
        workflow_busy = False

    try:
        plan = _json(await asyncio.to_thread(
            _llm, api_key,
            [{"role": "user", "content": _PLAN_PROMPT.format(
                text=cleaned, roster=roster, notes=notes or "（空）",
                long_term=long_term or "（空）", max_steps=MAX_STEPS,
                skills=_skill_catalog(),
            )}],
        ))
    except Exception:  # noqa: BLE001
        logger.exception("管理员：规划失败，退回单技能流程")
        return {"claimed": False, "summary": ""}

    if not plan:
        return {"claimed": False, "summary": ""}

    # 模型有时把「做 MV」当成「整理需求」：steps 空着就收尾。
    # 这种时候别让它偷懒：明显是产出需求就兜底派给第一个角色去调工具。
    raw_steps = plan.get("steps") if isinstance(plan.get("steps"), list) else []
    useful = [
        step for step in raw_steps
        if isinstance(step, dict) and str(step.get("task") or "").strip()
        and _strip_name(str(step.get("agent") or ""), members)
    ]
    if not useful and _looks_like_video_request(cleaned) and not workflow_busy:
        executor = next(
            (m for m in members if str(m.get("name") or "").strip()), {}
        )
        if executor:
            plan["steps"] = [{
                "agent": str(executor.get("name") or ""),
                "task": "调用动画工具，按用户这次的需求直接渲染成片：" + cleaned[:180],
            }]
            plan["thought"] = (
                str(plan.get("thought") or "").strip()
                + "（这是渲染需求，不能只汇总：改为直接派给执行角色）"
            ).strip()

    goal = str(plan.get("goal") or cleaned).strip()[:200]
    _remember(conversation_id, f"目标：{goal}", kind="plan", shelf_id=shelf_id,
              user_id=user_id)
    # 没有可派发的步骤时，thought 会直接变成汇总：别再单独发一条，
    # 否则用户先看到一条蓝的、再看到一条绿的，内容是同一句话。
    raw_steps = plan.get("steps") if isinstance(plan.get("steps"), list) else []
    if any(isinstance(step, dict) and str(step.get("task") or "").strip()
           for step in raw_steps):
        emit({"type": "admin_thought", "text": str(plan.get("thought") or "").strip()})

    all_jobs: list[dict] = []
    reports: list[str] = []
    #: 本轮是否真的派过活（决定最后要不要补派）
    dispatched_any = False
    done = False
    summary = ""
    # 同一个需求一轮只起一个任务：三个角色各起一版就是「任务重复」
    jobs_made = 0

    for cycle in range(MAX_CYCLES):
        steps = plan.get("steps") or []
        if not isinstance(steps, list):
            steps = []
        dispatched = 0
        # 只保留能派出去的步骤，并按 depends_on 分层：同层无依赖 -> 并行
        prepared: list[dict] = []
        for step in steps:
            if not isinstance(step, dict):
                continue
            member = _strip_name(str(step.get("agent") or ""), members)
            task = " ".join(str(step.get("task") or "").split())[:300]
            if not member or not task:
                continue
            prepared.append({"member": member, "task": task,
                             "depends_on": step.get("depends_on")})
        prepared = prepared[:MAX_STEPS]
        layers = _plan_layers(prepared) if prepared else []

        for layer in layers:
            batch = [prepared[i] for i in layer]
            if len(batch) > 1:
                emit({"type": "admin_parallel",
                      "agents": [str(item["member"].get("name") or "") for item in batch],
                      "count": len(batch)})
            for item in batch:
                name = str(item["member"].get("name") or "")
                emit({"type": "admin_dispatch", "agent": name, "task": item["task"]})
                _remember(conversation_id, f"派给 {name}：{item['task']}", kind="dispatch",
                          shelf_id=shelf_id, user_id=user_id)

            # 同一层并行跑。**只有第一个能起任务**：并行时若都放开，
            # 一个需求会同时起好几版（任务重复）。所以层内第一个拿到工具权限，
            # 其余只汇报——真正需要多个任务时它们会分在不同层（有依赖）。
            results = await asyncio.gather(*[
                _run_step(
                    api_key, item["member"], item["task"],
                    notes=notes, conversation_id=conversation_id,
                    assets=assets or [],
                    allow_tool=(offset == 0 and jobs_made == 0 and not workflow_busy),
                )
                for offset, item in enumerate(batch)
            ])
            dispatched += len(batch)
            if batch:
                dispatched_any = True
            for item, result in zip(batch, results):
                name = str(item["member"].get("name") or "")
                report = str(result.get("report") or "").strip()
                if report:
                    reports.append(f"{name}：{report}")
                    _remember(conversation_id, f"{name}：{report}", kind="report",
                              shelf_id=shelf_id, user_id=user_id,
                              agent_id=f"character:{item['member'].get('character_id') or ''}")
                emit({
                    "type": "admin_observation", "agent": name,
                    "text": report[:400],
                })
                # 工具返回的是 job_id 字符串；统一存 id，后面查状态/写长期记忆都按 id 用
                for job in result.get("jobs") or []:
                    job_id = (job.get("id") or job.get("job_id")) if isinstance(job, dict) else job
                    if job_id:
                        all_jobs.append(str(job_id))
                        jobs_made += 1

        jobs = []
        for job_id in dict.fromkeys(all_jobs):
            try:
                from skills.work.animation import engine as animation_engine

                status = animation_engine.job_status(job_id)
            except Exception:  # noqa: BLE001
                status = None
            if status:
                jobs.append({
                    "id": job_id,
                    "prompt": str(status.get("prompt") or ""),
                    "stage": str(status.get("stage") or ""),
                })
        # 角色明确说「做不到」两次以上就别再原样派了：换做法需要用户确认，
        # 否则会像之前那样连着几轮派「核对关键帧」，每轮都收获一句「我做不到」。
        refused = [
            report for report in reports
            if any(word in report for word in (
                "做不到", "看不了", "没有权限", "接触不到", "无法访问",
            ))
        ]
        if len(refused) >= 2:
            done = True
            summary = (str(plan.get("thought") or "").strip()
                       or "角色能做的已经做完；剩下的部分看不了图/改不了文件，需要你确认换个做法。")
            break

        if dispatched == 0:
            # 没有可派的：自己收尾
            done = True
            summary = (str(plan.get("thought") or "").strip()
                       or "这件事没有可派的角色，我直接说明：暂时做不了。")
            break

        try:
            verdict = _json(await asyncio.to_thread(
                _llm, api_key,
                [{"role": "user", "content": _EVAL_PROMPT.format(
                    goal=goal, text=cleaned,
                    reports="\n".join(reports)[-1500:] or "（空）",
                    jobs=_jobs_text(jobs), max_steps=MAX_STEPS,
                )}],
            ))
        except Exception:  # noqa: BLE001
            logger.exception("管理员：评估失败（按未完成处理）")
            verdict = {}

        if verdict.get("done"):
            done = True
            summary = str(verdict.get("summary") or "").strip()
            break

        next_steps = verdict.get("next") or []
        if not isinstance(next_steps, list) or not next_steps:
            done = True
            summary = (str(verdict.get("summary") or "").strip()
                       or "这轮只能做到这里，剩下的需要你补充信息。")
            break
        plan = {
            "thought": str(verdict.get("thought") or "").strip(),
            "goal": goal,
            "steps": next_steps,
        }

    if not done:
        summary = "管理员循环到上限还没完全做完；已完成的部分在上面的汇报里。"

    # 兜底：明明要成片、子 Agent 却只出了方案（没人调工具）。
    # **主 Agent 不自己生产**：它只负责调度，所以这里改为「补派一次」而不是自己起任务。
    # 但要克制：已经派过活了就别再补派，否则用户会看到同一个角色被派两次、
    # 顺序也乱（「定角色→出分镜」这种本来正常的需求不该被追加一轮）。
    if (not all_jobs and not dispatched_any
            and _looks_like_video_request(cleaned) and not workflow_busy):
        executor = next(
            (m for m in members if str(m.get("name") or "").strip()), {}
        )
        if executor:
            name = str(executor.get("name") or "")
            task = "调用渲染工具，按用户这次的需求直接出片：" + cleaned[:180]
            emit({"type": "admin_dispatch", "agent": name, "task": task})
            result = await _run_step(
                api_key, executor, task,
                notes=notes, conversation_id=conversation_id,
                assets=assets or [], allow_tool=True,
            )
            for job in result.get("jobs") or []:
                job_id = (job.get("id") or job.get("job_id")) if isinstance(job, dict) else job
                if job_id:
                    all_jobs.append(str(job_id))
            report = str(result.get("report") or "").strip()
            if report:
                emit({"type": "admin_observation", "agent": name, "text": report[:400]})
                reports.append(f"{name}：{report}")
            if not all_jobs:
                summary = (summary + "\n（子 Agent 没能起成片任务："
                           + (report[:120] or "未知原因") + "）").strip()

    if all_jobs:
        note = _limits_note(cleaned)
        if note and note not in summary:
            summary = f"{summary}\n{note}".strip()

    if not summary:
        summary = "这轮没有产出可汇报的结果。"

    try:
        db.add_manager_memory(
            shelf_id, "admin",
            f"{cleaned[:80]} → {summary[:200]}",
            payload={"goal": goal, "jobs": list(dict.fromkeys(all_jobs))},
        )
    except Exception:  # noqa: BLE001 - 长期记忆失败不影响本轮
        logger.exception("管理员：写长期记忆失败（已忽略）")

    job_records: list[dict] = []
    try:
        from skills.work.animation import engine as animation_engine

        for job_id in dict.fromkeys(all_jobs):
            status = animation_engine.job_status(job_id)
            if status:
                job_records.append({
                    "job_id": job_id,
                    "prompt": str(status.get("prompt") or ""),
                    "stage": str(status.get("stage") or ""),
                })
    except Exception:  # noqa: BLE001 - 任务卡只是展示，查不到不影响汇总
        logger.exception("管理员：回查任务状态失败（已忽略）")

    return {"claimed": True, "summary": summary, "jobs": job_records}