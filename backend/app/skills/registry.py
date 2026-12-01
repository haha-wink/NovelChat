"""技能注册表：按**模式**过滤 + 按**信号**打分选人。

``mode`` 是唯一的功能闸门：

```
chat（默认）：情感聊天 + 简单任务     → comfort / steady / suggest / greeting
work（工作模式）：可以调专业技能      → 上面全部 + animation / 未来的 writing、research
```

在注册表这一层过滤，而不是在 agent 里写 ``if mode == 'work'``——
这样加一个新技能只需要放一个目录，不用改任何分支。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

from skills.base import Skill, SkillResult
from skills import loader

logger = logging.getLogger(__name__)

#: 模式 -> 说明（前端开关文案用它）
MODES: dict[str, str] = {
    "chat": "情感聊天（默认）",
    "work": "工作模式（可调用专业技能）",
}

#: 技能目录：chat/ 与 work/ 两个子目录
SKILLS_DIR = Path(__file__).resolve().parent

_SKILLS: dict[str, Skill] = {}
_LOADED = False


def _extra_dirs() -> list[Path]:
    """外部可插拔技能目录（settings.skills_extra_dirs，逗号分隔）。"""
    from core.config import get_settings

    raw = str(getattr(get_settings(), "skills_extra_dirs", "") or "")
    return [Path(item.strip()) for item in raw.split(",") if item.strip()]


def _ensure_loaded() -> None:
    global _LOADED
    if _LOADED:
        return
    _LOADED = True

    for folder in ("chat", "work"):
        directory = SKILLS_DIR / folder
        # 先加载引擎（注册工具），再解析 SKILL.md（引用工具名）
        try:
            loader.load_engines(directory)
        except Exception:  # noqa: BLE001
            logger.exception("加载技能引擎失败：%s", directory)
        for skill in loader.load_skill_dir(directory):
            register(skill, replace=True)

    # 外部技能包：把一个目录丢进去就能用，不用改代码
    for directory in _extra_dirs():
        try:
            loader.load_engines(directory)
            for skill in loader.load_skill_dir(directory):
                register(skill, replace=True)
                logger.info("外部技能已加载：%s（%s）", skill.name, directory)
        except Exception:  # noqa: BLE001
            logger.exception("加载外部技能失败：%s", directory)

    logger.info("技能加载完成：%d 个（%s）", len(_SKILLS), "、".join(_SKILLS))
    _validate_after_load()


#: 加载时发现的技能问题（健康检查会暴露出去）
_ISSUES: list[dict] = []


def _validate_after_load() -> None:
    """加载完立刻体检：写错的 SKILL.md 在启动时就报，而不是静默不生效。"""
    global _ISSUES
    try:
        from skills import validate

        report = validate.validate_skills(_SKILLS.values())
        _ISSUES = [item.as_dict() for item in report.issues]
        for item in report.errors:
            logger.error("技能配置错误 %s", item)
        for item in report.warnings:
            logger.warning("技能配置提醒 %s", item)
    except Exception:  # noqa: BLE001 - 校验本身出错不能拖垮加载
        logger.exception("技能校验失败（已忽略）")


def issues() -> list[dict]:
    """加载时发现的技能问题。"""
    _ensure_loaded()
    return list(_ISSUES)


def register(skill: Skill, *, replace: bool = False) -> None:
    if skill.name in _SKILLS and not replace:
        logger.warning("技能重名，已忽略：%s", skill.name)
        return
    _SKILLS[skill.name] = skill


def reload() -> list[Skill]:
    """重新扫目录（改完 SKILL.md 不用重启进程）。"""
    global _LOADED, _ISSUES
    _SKILLS.clear()
    _ISSUES = []
    _LOADED = False
    _ensure_loaded()
    return list(_SKILLS.values())


def all_skills() -> list[Skill]:
    _ensure_loaded()
    return list(_SKILLS.values())


def get(name: str) -> Optional[Skill]:
    _ensure_loaded()
    return _SKILLS.get(name)


def _usable(skill: Skill) -> tuple[bool, list[str]]:
    from pathlib import Path as _Path

    from skills import capabilities

    package_dir = _Path(skill.path).parent if skill.path else None
    return capabilities.check(skill.requires, package_dir=package_dir)


def available(mode: str = "chat") -> list[Skill]:
    """当前模式下**且依赖齐全**的技能。"""
    wanted = (mode or "chat").strip().lower()
    result = []
    for skill in all_skills():
        if wanted not in skill.modes:
            continue
        usable, _missing = _usable(skill)
        if usable:
            result.append(skill)
    return result


def unavailable(mode: str = "chat") -> list[dict]:
    """该模式下可用但缺依赖的技能（前端/health 用来解释为什么没有）。"""
    wanted = (mode or "chat").strip().lower()
    result = []
    for skill in all_skills():
        if wanted not in skill.modes:
            continue
        usable, missing = _usable(skill)
        if not usable:
            result.append({"name": skill.name, "missing": missing})
    return result


#: 技能 -> 模块。主 Agent 按模块挑技能，比让它面对一长串名字可靠得多。
#: 新技能没登记时落到 ``other``，不会因为漏填而消失。
MODULES: dict[str, tuple[str, str]] = {
    # 模块名 -> (中文标题, 交付什么)
    "text": ("文字", "一段可读的文字"),
    "image": ("图像", "一张静态图"),
    "video": ("影像", "一支会动的成片"),
    "design": ("设计", "出片前的结构化设计稿"),
    "companion": ("陪伴", "一段情绪支持回复"),
}

_SKILL_MODULE: dict[str, str] = {
    "writing": "text",
    "notes": "text",
    "planning": "text",
    "image_gen": "image",
    "animation": "video",
    "mv_story": "video",
    "character_design": "design",
    "fx_scene": "design",
    "comfort": "companion",
    "steady": "companion",
    "suggest": "companion",
}


def module_of(name: str) -> str:
    return _SKILL_MODULE.get(str(name or ""), "other")


def catalog(mode: str = "work") -> dict[str, list[dict]]:
    """按模块分组的技能清单（给主 Agent 编排、给子 Agent 查工具）。

    只列**这台机器现在能用**的技能：缺 node/chrome 的技能列出来也没用，
    主 Agent 会照着派活，角色再回一句「我没有权限」。
    """
    grouped: dict[str, list[dict]] = {key: [] for key in MODULES}
    grouped.setdefault("other", [])
    for skill in available(mode):
        module = module_of(skill.name)
        grouped.setdefault(module, []).append({
            "name": skill.name,
            "description": str(getattr(skill, "description", "") or ""),
            # steps 形如 [("image_generate", {...})]：取工具名
            "tools": [str(step[0]) for step in (getattr(skill, "steps", None) or [])
                      if isinstance(step, (list, tuple)) and step],
        })
    return {key: items for key, items in grouped.items() if items}


def catalog_text(mode: str = "work") -> str:
    """把清单拼成一段可直接塞进提示词的文本。"""
    grouped = catalog(mode)
    if not grouped:
        return ""
    lines: list[str] = []
    for key, items in grouped.items():
        title, delivers = MODULES.get(key, (key, ""))
        head = f"【{title}】" + (f"（交付：{delivers}）" if delivers else "")
        lines.append(head)
        for item in items:
            tools = f" 工具：{'、'.join(item['tools'])}" if item["tools"] else ""
            lines.append(f"- {item['name']}：{item['description']}{tools}")
    return "\n".join(lines)


def choose(signals: dict, *, mode: str = "chat") -> Optional[Skill]:
    """在该模式的技能里挑分最高的一个。"""
    best: Optional[Skill] = None
    best_score = 0.0
    for skill in available(mode):
        score = skill.score(signals or {})
        if score > best_score:
            best, best_score = skill, score
    return best


def run_for(
    signals: dict, *, mode: str = "chat", extra: Optional[dict] = None
) -> Optional[SkillResult]:
    """挑一个技能并执行；没有合适的返回 None。

    ``extra["workflow_active"]`` 为真时，**不执行会起任务的技能**：这一轮工作流
    已经接管了（正在等审核/正在跑环节），技能再起一个渲染任务就会出现两份成片。
    """
    skill = choose(signals or {}, mode=mode)
    if skill is None:
        return None
    if skill.starts_job and (extra or {}).get("workflow_active"):
        logger.info("技能 %s 会起任务，但工作流已接管这一轮：跳过", skill.name)
        return None
    context = {
        "emotion": (signals or {}).get("emotion") or "难过",
        "topic": (extra or {}).get("topic") or "",
        # 技能里用 $text 引用用户原话
        "text": (signals or {}).get("text") or "",
        "intent": (signals or {}).get("intent") or "chat",
        "mode": mode,
        **(extra or {}),
    }
    return skill.run(context)


def _capabilities() -> dict:
    from skills import capabilities

    try:
        return capabilities.describe()["available"]
    except Exception:  # noqa: BLE001
        return {}


def describe() -> dict:
    return {
        "modes": [{"key": key, "label": label} for key, label in MODES.items()],
        "skills": [
            {
                "name": skill.name,
                "description": skill.description,
                "modes": list(skill.modes),
                "tools": [name for name, _ in skill.steps],
                "requires": list(skill.requires),
                "external": skill.external,
                "starts_job": skill.starts_job,
                "available": _usable(skill)[0],
                "missing": _usable(skill)[1],
            }
            for skill in all_skills()
        ],
        "disabled": {"chat": unavailable("chat"), "work": unavailable("work")},
        "issues": issues(),
        "capabilities": _capabilities(),
    }