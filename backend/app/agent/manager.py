"""按角色构建 Agent：一个角色 = 一个 Agent，带 LRU 缓存。

相比旧版：
* Team/路由模式整套去掉，改为「选定角色 -> 单个 Agent」；
* system 指令由角色档案编译（services/prompts.py）；
* 会话记忆仍走 Agno + SQLite，按 user_id / session_id 隔离，
  这样换角色、开新对话都不会串味。
"""

from __future__ import annotations

import hashlib
import logging
import threading
from collections import OrderedDict
from typing import Optional

from agno.agent import Agent
from agno.db.sqlite import SqliteDb
from agno.memory import MemoryManager
from agno.models.deepseek import DeepSeek

from core.config import get_settings
from services.memory import agent_memory
from services.dialogue.prompts import build_character_prompt

logger = logging.getLogger(__name__)

#: 缓存键 -> Agent，按插入顺序淘汰
_agent_cache: "OrderedDict[str, Agent]" = OrderedDict()
_cache_lock = threading.Lock()

MEMORY_CAPTURE_INSTRUCTIONS = """从对话中提取值得长期记住的信息：
- 用户希望被怎么称呼、以及用户自称的身份
- 用户与当前角色的关系、称呼方式
- 用户在本角色面前透露的经历、喜好、忌讳
- 你与用户之间已经发生过的关键剧情（约定、冲突、承诺）"""


#: 工作模式下的子 Agent 身份：**执行者**，不是原著角色。
#:
#: 之前这里写的是「你是《{book_title}》里的角色「{name}」」，模型就会把原著里
#: 那个人的人格、语气、剧情带进生产任务——用户要的「林晚」是这次 MV 里的角色，
#: 不是这本书里的林晚。名字只是这张工牌，不代表要扮演谁。
_WORK_BLANK_INSTRUCTIONS = """你是「{name}」，一名{role}，在执行用户委托的制作任务。

**你不是作品里的角色，不要扮演任何人。**「{name}」只是你的工牌：用户这次要
做的片子里可能有个同名角色，那是要生产的素材，不是你自己。

工作纪律：
- 只做派给你的那一份小任务，做完用 2~3 句说明交付了什么、卡在哪；
- 不模仿任何原著性格、语气、口头禅，不引用剧情，不闲聊；
- 不假装完成：做不到、看不到图、改不了文件，就直说哪一步不行；
- 需要上下文时按需检索（见下方工作记忆），不要凭印象编。"""


def build_instructions(
    *, character: dict, book_title: str, user_name: str, work_mode: bool = False
) -> str:
    """**稳定部分**：角色档案 + 初始记忆 top-k + 跨书记忆摘要。

    ``work_mode=True``（工作流/管理员模式）：角色不带任何初始记忆（原著片段、
    说话样本、记忆摘要都不注入），只用名字 + 工作纪律——避免原著的性格/记忆
    干扰用户在工作流面板里的交互效果。

    易变的「此刻状态」故意不放这里——Agent 会被 LRU 缓存，``instructions`` 只在构建时
    读取；把每轮都变的状态写进来，要么缓存失效（每轮重建 Agent），要么状态永远停在
    第一轮。状态改走 ``Agent.additional_context``，见 services/character_agent.py。
    """
    if work_mode:
        name = (character.get("name") or "执行者").strip()
        role = (character.get("role") or "制作人员").strip()
        return _WORK_BLANK_INSTRUCTIONS.format(name=name, role=role)

    settings = get_settings()
    character_id = str(character.get("id") or "")
    memory = agent_memory.top(character_id, limit=max(1, int(settings.excerpt_chunks)))
    profile = dict(character)
    if memory:
        profile["excerpts"] = memory
    return build_character_prompt(
        profile,
        book_title=book_title,
        user_name=user_name,
        summary=agent_memory.summary(character_id),
    )


def cache_key(
    api_key: str, character: dict, user_name: str, *, work_mode: bool = False
) -> str:
    raw = "|".join(
        [
            api_key,
            str(character.get("id") or ""),
            str(character.get("updated_at") or ""),
            (user_name or "").strip(),
            str(work_mode),
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def build_agent(
    *,
    api_key: str,
    character: dict,
    book_title: str,
    user_name: str = "朋友",
    work_mode: bool = False,
    tools: Optional[list] = None,
) -> Agent:
    settings = get_settings()
    settings.ensure_dirs()

    model = DeepSeek(id=settings.deepseek_model, api_key=api_key)
    db = SqliteDb(db_file=str(settings.memory_db_path))

    memory_manager = MemoryManager(
        model=model,
        db=db,
        memory_capture_instructions=MEMORY_CAPTURE_INSTRUCTIONS,
    )

    prompt = build_instructions(
        character=character, book_title=book_title,
        user_name=user_name, work_mode=work_mode,
    )
    name = (character.get("name") or "角色").strip()[:32] or "角色"

    return Agent(
        name=name,
        role=(character.get("role") or "").strip() or None,
        model=model,
        instructions=[prompt],
        # 工作模式：把生产工具真的交给它（以前没传，工具列表是空的，
        # 角色只能说「我没有 image_generate 权限」——那是事实，不是幻觉）
        tools=list(tools or []),
        db=db,
        add_history_to_context=True,
        num_history_runs=settings.history_runs,
        memory_manager=memory_manager,
        # 工作模式：角色不带初始记忆、不写长期记忆，避免原著记忆干扰任务
        enable_agentic_memory=not work_mode,
        update_memory_on_run=not work_mode,
        add_memories_to_context=not work_mode,
        markdown=True,
    )


def get_agent(
    *,
    api_key: str,
    character: dict,
    book_title: str,
    user_name: str = "朋友",
    work_mode: bool = False,
    tools: Optional[list] = None,
) -> Agent:
    """取（或构建）该角色的 Agent；角色档案被编辑后缓存键会变，自动重建。

    ``work_mode=True`` 时缓存键带工作标记（与聊天模式分开缓存），Agent 不带初始记忆。
    """
    if not api_key or not api_key.strip():
        raise ValueError("缺少 DeepSeek API Key")

    # 工作模式的工具是**闭包**（绑了当前对话、素材、工作记忆），每次都不一样，
    # 缓存起来会把上一次对话的工具复用给这一次——任务会起在错的对话里。
    # 所以工作模式不进缓存，聊天模式照旧缓存。
    if work_mode:
        return build_agent(
            api_key=api_key.strip(),
            character=character,
            book_title=book_title,
            user_name=user_name,
            work_mode=True,
            tools=tools,
        )

    key = cache_key(api_key, character, user_name, work_mode=work_mode)

    with _cache_lock:
        cached = _agent_cache.get(key)
        if cached is not None:
            _agent_cache.move_to_end(key)
            return cached

    agent = build_agent(
        api_key=api_key.strip(),
        character=character,
        book_title=book_title,
        user_name=user_name,
        work_mode=work_mode,
        tools=tools,
    )

    settings = get_settings()
    with _cache_lock:
        _agent_cache[key] = agent
        _agent_cache.move_to_end(key)
        while len(_agent_cache) > max(1, settings.agent_cache_size):
            evicted, _ = _agent_cache.popitem(last=False)
            logger.debug("Agent 缓存淘汰：%s", evicted)

    logger.info("为角色「%s」构建 Agent（《%s》）", character.get("name"), book_title)
    return agent


def clear_cache() -> None:
    with _cache_lock:
        _agent_cache.clear()


def cached_agent_count() -> int:
    with _cache_lock:
        return len(_agent_cache)
