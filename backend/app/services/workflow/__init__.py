"""工作模式子任务工作流（拆解 → 逐环节人工审核 → 串联成片）。"""

from services.workflow import executor, manager, stages  # noqa: F401
