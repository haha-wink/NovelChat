# =============================================================================
# 后端镜像（Docker 轻量部署）
#
# 构建（在仓库根执行）：
#   docker build -t novelchat-backend ./backend
#   docker build -t novelchat-backend --build-arg INSTALL_ML=0 ./backend    # 最小
#
# 两个开关：
#   INSTALL_ML=1（默认）  装 CPU 版 torch + transformers + onnxruntime
#       → RAG 用 bge-small-zh 做向量检索、情绪走 ONNX 小模型（约 1.0GB）
#   INSTALL_ML=0          不装本地推理依赖
#       → RAG 自动降级词法检索（BM25），情绪走词表规则（约 500MB）
#       降级是代码既有行为，不是这里特判：services/memory/rag.py 的
#       _load_embedder() 捕获异常后走 lexical；所有重型 import 都在函数内部。
#
#   INSTALL_ANIMATION=0（默认）  不带动画渲染依赖（chrome-headless-shell 237MB +
#       ffmpeg 等 100MB）。animation 技能会自动隐身，聊天/工作模式不受影响。
#   INSTALL_ANIMATION=1          把 backend/app/skills/work/animation/bin 一起打进去
#
# 为什么要多阶段：同一 stage 里 `COPY app` 再 `RUN rm -rf ...` 是删不掉体积的，
# 删掉的字节仍留在上一层。所以先用 code 阶段裁剪，最终镜像只拷结果。
# 同理不用 `chown -R /app`（会把整份代码复制成新的一层），改用 COPY --chown。
# =============================================================================
FROM python:3.13-slim AS deps

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONIOENCODING=utf-8 \
    PIP_ROOT_USER_ACTION=ignore \
    # 模型是随 volume 挂进来的本地目录，禁止 transformers 再去 HF 拉一遍，
    # 否则离线/墙内环境启动会先卡几十秒超时再降级
    HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1

# libgomp1：torch / onnxruntime 依赖的 OpenMP 运行时，slim 基础镜像里没有。
# 不装的话 import torch 会直接报 libgomp.so.1: cannot open shared object file
RUN apt-get update \
 && apt-get install -y --no-install-recommends libgomp1 \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# 依赖单独一层：只改代码时不会重装那 1GB 的 torch
COPY requirements.txt ./

ARG INSTALL_ML=1
ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu
# 国内网络建议换清华源：--build-arg PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple
ARG PIP_INDEX_URL=https://pypi.org/simple

RUN set -eu; \
    if [ "$INSTALL_ML" = "1" ]; then \
        # 先装 CPU 版 torch：默认的 PyPI 轮子带整套 CUDA，光 wheel 就 2GB+
        pip install --index-url "$TORCH_INDEX" torch==2.15.0; \
        # requirements.txt 里 torch==2.15.0 此时已满足（2.15.0+cpu 符合 ==2.15.0），不会重装
        pip install --index-url "$PIP_INDEX_URL" -r requirements.txt; \
    else \
        # 单一事实来源仍是 requirements.txt：这里只滤掉需要本地推理的 4 个包
        grep -viE '^(torch|transformers|onnxruntime|onnx)([=<>!]|$)' requirements.txt > /tmp/req-lite.txt; \
        pip install --index-url "$PIP_INDEX_URL" -r /tmp/req-lite.txt; \
    fi


# ---------- 代码裁剪阶段：被删掉的东西不会进入最终镜像 ----------
FROM deps AS code

COPY app ./app

ARG INSTALL_ANIMATION=0
RUN find app -name '__pycache__' -type d -prune -exec rm -rf {} + ; \
    if [ "$INSTALL_ANIMATION" != "1" ]; then \
        rm -rf app/skills/work/animation/bin; \
    fi


# ---------- 运行镜像 ----------
FROM deps AS runtime

RUN useradd --create-home --uid 10001 appuser \
 && mkdir -p /app/data \
 && chown appuser:appuser /app/data

# --chown 直接落属主，不需要再 chown -R（那会多复制一份完整代码）
COPY --from=code --chown=appuser:appuser /app/app ./app
# 只有贴纸进镜像；data 其余内容（模型/数据库/800MB 动画产物）走 volume
COPY --chown=appuser:appuser data/stickers ./data/stickers

USER appuser

EXPOSE 8000

# /api/health 是现成端点。start-period 给足：首启要建库、体检技能包
HEALTHCHECK --interval=30s --timeout=6s --start-period=60s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=5).status == 200 else 1)"

# --app-dir app：backend/app 是导入根，模块名保持 core.* / services.*
CMD ["uvicorn", "main:app", "--app-dir", "app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]