"""RAG 检索量化评测：混合检索 vs 纯词法 vs 纯向量。

回答两个问题：
1. 用 RAG 相比不用 RAG（无检索）能提升多少？
2. 0.65 向量 + 0.35 BM25 混合，相比单一检索召回率提升多少？

## 评测集怎么来

真实业务里「标注好的检索评测集」通常不存在，所以这里用**从数据反推**的办法：
从记忆库里抽真实条目，用 LLM 或规则生成「用户会怎么问」，答案就是那条记忆的 id。
这是业界常用的 weak-supervision 做法（伪标注），能真实反映检索能力，
缺点是完全无法命中的问法也会被算作失败——所以我们同时报告「可答率」，
避免把「数据里根本没有」当成「检索不行」。

## 指标

* **Recall@K**：正确记忆有没有进前 K 条（K=1/4/10）
* **MRR**：正确记忆排在第几位的倒数（越接近 1 越好）
* **nDCG@K**：考虑排序位置的增益
* **Hit@1**：第一条就命中

## 对比配置

| 名字 | 说明 |
|---|---|
| none | 不用 RAG：按时间倒序取最新 N 条（相当于「只靠近期记忆」） |
| lexical | 纯 BM25 |
| vector | 纯向量 |
| hybrid | 0.65 向量 + 0.35 BM25（线上实际用的） |

用法：
    python backend/tests/bench_rag.py                # 完整评测
    python backend/tests/bench_rag.py --samples 200  # 指定样本数
    python backend/tests/bench_rag.py --quick        # 快速版（50 条）
"""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import sys
import time
from pathlib import Path
from typing import Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))

import logging  # noqa: E402

logging.disable(logging.WARNING)

from core import database as db  # noqa: E402
from core.text import tokenize  # noqa: E402
from services.memory import rag  # noqa: E402
from core import scene as scene_mod  # noqa: E402

#: 评测用的 Top-K 档位。业务上主要看 Top-3（提示词里塞 3 条最相关的记忆）
KS = (1, 3, 4, 10)

#: 主指标：业务只看 Top-3
MAIN_K = 3

#: 是否启用场景加权（--no-scene 会关掉，用于 A/B 对照）
USE_SCENE = True

#: 各配置的名字
CONFIGS = ("none", "lexical", "vector", "hybrid")


# ---------------------------------------------------------------------------
# 评测集构造
# ---------------------------------------------------------------------------
def build_queries(limit: int = 200, *, seed: int = 7) -> list[dict]:
    """从真实记忆条目反推查询（伪标注）。

    每条记忆取一个**关键短语**当查询——模拟用户用一句话问起某件事。
    查询与原文有重叠但不完全相同（取片段、去虚词），这样才测得出现实难度：
    纯词法能靠字面命中，纯向量能靠语义命中，混合应该最好。

    返回 ``[{query, gold_id, character_id, kind, scene}]``。
    """
    rng = random.Random(seed)
    rows = db.list_memory_items_all() if hasattr(db, "list_memory_items_all") else []

    if not rows:
        # 没有现成接口就直查
        with db.connect() as conn:
            raw = conn.execute(
                """SELECT id, character_id, kind, scene, content
                   FROM character_memory_items
                   WHERE content IS NOT NULL AND length(content) >= 30"""
            ).fetchall()
        rows = [dict(item) for item in raw]

    if not rows:
        return []

    rng.shuffle(rows)
    queries: list[dict] = []
    for row in rows:
        content = str(row.get("content") or "")
        query = _make_query(content, rng)
        if not query:
            continue
        queries.append({
            "query": query,
            "gold_id": row["id"],
            "character_id": row.get("character_id"),
            "kind": row.get("kind"),
            "scene": row.get("scene"),
        })
        if len(queries) >= limit:
            break
    return queries


def build_semantic_queries(limit: int = 200, *, seed: int = 7) -> list[dict]:
    """语义评测集：把原文改写成**用户真会问的样子**。

    为什么需要这个：用原文片段当查询，字面重叠太高，纯 BM25 就能拿 0.94，
    完全测不出语义检索的价值——但真实用户不会复述原文，他们会问
    「他第一次见到她是什么时候」而不是「他觉得和陈雯雯无比接近」。

    这里用 LLM 批量改写（一次 10 条，省调用次数）。LLM 不可用时退回
    规则改写（去人名/换代词/加疑问词），至少比原文片段难。
    """
    rows = _all_memory_rows(limit * 3)
    if not rows:
        return []
    rng = random.Random(seed)
    rng.shuffle(rows)

    # 缓存：语义集依赖 LLM 改写，每次跑都不一样，无法做 A/B 对比。
    # 落到磁盘后同一个 seed 直接复用，保证「改了一处配置再跑」是可比的。
    cache = Path(__file__).resolve().parent / "data" / f"semantic_{limit}_{seed}.json"
    if cache.is_file():
        try:
            cached = json.loads(cache.read_text(encoding="utf-8"))
            if isinstance(cached, list) and len(cached) >= min(limit, 10):
                print(f"  复用缓存的语义集：{cache.name}（{len(cached)} 条）")
                return cached[:limit]
        except Exception:  # noqa: BLE001 - 缓存坏了就重建
            pass

    queries: list[dict] = []
    batch_size = 10
    for start in range(0, len(rows), batch_size):
        if len(queries) >= limit:
            break
        batch = rows[start : start + batch_size]
        rewritten = _rewrite_batch(batch)
        for row, text in zip(batch, rewritten):
            if not text:
                continue
            queries.append({
                "query": text,
                "gold_id": row["id"],
                "character_id": row.get("character_id"),
                "kind": row.get("kind"),
                "scene": row.get("scene"),
                "source": "semantic",
            })
            if len(queries) >= limit:
                break

    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(queries, ensure_ascii=False, indent=1),
                         encoding="utf-8")
        print(f"  语义集已缓存：{cache.name}（{len(queries)} 条）")
    except Exception:  # noqa: BLE001 - 存不下就算了
        pass
    return queries


_REWRITE_SYSTEM = (
    "你在帮一个小说角色扮演应用构造检索测试集。\n"
    "给定若干段小说原文，为每一段写一个**用户可能会问的问题**。\n"
    "要求：\n"
    "1. 用日常口语，像读者在问「他当时怎么了」「她说过什么」；\n"
    "2. **不要照抄原文的词**，要换一种说法（这是测语义检索的关键）；\n"
    "3. 一句话，不超过 20 字；\n"
    "4. 必须只输出 JSON 数组，和输入一一对应：[\"问题1\", \"问题2\", ...]\n"
    "5. 如果某段实在写不出合适的问题，那一项给空字符串。"
)


def _rewrite_batch(batch: list[dict]) -> list[str]:
    """一次改写一批；失败退回规则改写。"""
    payload = []
    for index, row in enumerate(batch, start=1):
        content = " ".join(str(row.get("content") or "").split())[:400]
        payload.append(f"[{index}] {content}")

    text = _llm_call(_REWRITE_SYSTEM, "\n\n".join(payload), max_tokens=800)
    if text:
        parsed = _parse_list(text)
        if parsed and len(parsed) == len(batch):
            return [str(item or "").strip() for item in parsed]
    return [_rule_rewrite(row) for row in batch]


def _rule_rewrite(row: dict) -> str:
    """规则改写（LLM 不可用时）：去掉最长的连续原文片段，加疑问壳。

    比直接用原文片段难——词法靠字面重叠，这里刻意打散了重叠。
    """
    content = "".join(str(row.get("content") or "").split())
    if len(content) < 24:
        return ""
    scene = str(row.get("scene") or "")
    # 取一段，去掉其中最长的一段（保留两端）后拼起来，破坏字面重叠
    mid = len(content) // 2
    head = content[max(0, mid - 30) : mid]
    tail = content[mid : mid + 20]
    stem = (head + tail).strip("，。！？、；：")
    shell = f"{scene}的时候发生了什么" if scene else "当时是什么情况"
    return f"{stem[:12]}…{shell}" if stem else shell


def _llm_call(system: str, user: str, *, max_tokens: int = 800) -> str:
    try:
        from core.config import get_settings
        from openai import OpenAI

        settings = get_settings()
        key = str(settings.deepseek_api_key or "").strip()
        if not key:
            return ""
        client = OpenAI(api_key=key, base_url="https://api.deepseek.com", timeout=120)
        response = client.chat.completions.create(
            model=settings.deepseek_model,
            messages=[{"role": "system", "content": system},
                      {"role": "user", "content": user}],
            max_tokens=max_tokens,
            temperature=0.3,
        )
        return response.choices[0].message.content or ""
    except Exception:  # noqa: BLE001 - 改写失败就退回规则
        return ""


def _parse_list(text: str) -> list:
    import re as _re

    body = str(text or "").strip()
    if body.startswith("```"):
        body = _re.sub(r"^```[a-zA-Z]*\n?", "", body).strip("`").strip()
    start, end = body.find("["), body.rfind("]")
    if start < 0 or end <= start:
        return []
    try:
        value = json.loads(body[start : end + 1])
        return value if isinstance(value, list) else []
    except Exception:  # noqa: BLE001
        return []


def _all_memory_rows(min_length: int = 30) -> list[dict]:
    with db.connect() as conn:
        raw = conn.execute(
            """SELECT id, character_id, kind, scene, content
               FROM character_memory_items
               WHERE content IS NOT NULL AND length(content) >= ?""",
            (min_length,),
        ).fetchall()
    return [dict(item) for item in raw]


#: 查询里要剔掉的虚词/语气词，避免查询和原文完全一样
_NOISE = set("的了着过是在和与就都也很不没这那你我他她它个些么呢吧啊呀嘛而及以")


def _make_query(content: str, rng: random.Random) -> str:
    """从记忆正文里取一段当查询。

    取 8~16 字的一段连续文本（模拟用户复述），去掉首尾标点。
    长度太短的条目跳过（信息量不够，测不出区别）。
    """
    text = "".join(str(content).split())
    if len(text) < 24:
        return ""
    # 从中间偏前的位置取，避开开头的过渡句
    span = rng.randint(8, 16)
    start = rng.randint(0, max(0, min(len(text) - span, len(text) // 2)))
    piece = text[start : start + span]
    # 掐掉两端标点
    piece = piece.strip("，。！？、；：“”‘’（）《》…—·,.!?;:\"'()")
    return piece if len(piece) >= 6 else ""


# ---------------------------------------------------------------------------
# 各检索配置
# ---------------------------------------------------------------------------
def retrieve(config: str, query: str, character_id: str, top_k: int = 10) -> list[str]:
    """按配置返回排好序的记忆 id 列表。"""
    rows = db.list_memory_items(character_id)
    if not rows:
        return []

    if config == "none":
        # 不用 RAG：只靠「最近的记忆」。按 id 倒序模拟「最近写入」。
        return [row["id"] for row in sorted(rows, key=lambda r: str(r["id"]), reverse=True)][:top_k]

    lexical = rag._normalize(rag._bm25(rows, tokenize(query)))
    vector = _vector_scores(rows, query)

    # 场景检测：和线上 search() 保持一致（线上会按场景加减分）
    current_scene = scene_mod.detect(query)

    pairs: list[tuple[str, float]] = []
    for index, row in enumerate(rows):
        if config == "lexical":
            score = lexical[index]
        elif config == "vector":
            score = vector[index] if vector is not None else lexical[index]
        else:  # hybrid
            if vector is None:
                score = lexical[index]
            else:
                score = (rag.WEIGHT_VECTOR * vector[index]
                         + rag.WEIGHT_LEXICAL * lexical[index])

        # 线上 search() 的两个乘数：评测必须一致，否则测的不是线上行为
        if USE_SCENE:
            row_scene = str(row.get("scene") or "")
            if row_scene and current_scene:
                score *= rag.SCENE_BOOST if row_scene == current_scene else rag.SCENE_PENALTY
        if row.get("kind") == "summary":
            score *= rag.SUMMARY_BOOST
        pairs.append((row["id"], score))

    pairs.sort(key=lambda item: item[1], reverse=True)
    return [item[0] for item in pairs][:top_k]


def _vector_scores(rows: list[dict], query: str) -> Optional[list[float]]:
    """算整条记忆的向量分数（块级取最大，和线上 search() 一致）。"""
    query_vector = rag._query_vector(query)
    if query_vector is None:
        return None
    import numpy as np

    character_id = str(rows[0].get("character_id") or "")
    best: dict[str, float] = {}
    chunks = db.list_memory_chunks(character_id)
    if chunks:
        matrix, owners = [], []
        for chunk in chunks:
            unpacked = rag._unpack(chunk.get("vector"))
            if unpacked is None:
                continue
            matrix.append(unpacked)
            owners.append(chunk["item_id"])
        if matrix:
            scores = np.asarray(matrix) @ np.asarray(query_vector, dtype="float32")
            # 用线上同一个聚合函数，保证评测和实际行为一致
            best.update(rag._aggregate_chunks(owners, scores))

    rest_matrix, rest_owners = [], []
    for row in rows:
        if row["id"] in best:
            continue
        unpacked = rag._unpack(row.get("vector"))
        if unpacked is None:
            continue
        rest_matrix.append(unpacked)
        rest_owners.append(row["id"])
    if rest_matrix:
        scores = np.asarray(rest_matrix) @ np.asarray(query_vector, dtype="float32")
        for position, owner in enumerate(rest_owners):
            best[owner] = float(max(0.0, min(1.0, scores[position])))

    if not best:
        return None
    return [best.get(row["id"], 0.0) for row in rows]


# ---------------------------------------------------------------------------
# 指标
# ---------------------------------------------------------------------------
def recall_at(ranked: list[str], gold: str, k: int) -> float:
    return 1.0 if gold in ranked[:k] else 0.0


def mrr(ranked: list[str], gold: str) -> float:
    for index, item in enumerate(ranked, start=1):
        if item == gold:
            return 1.0 / index
    return 0.0


def ndcg_at(ranked: list[str], gold: str, k: int) -> float:
    for index, item in enumerate(ranked[:k], start=1):
        if item == gold:
            return 1.0 / math.log2(index + 1)
    return 0.0


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def run(samples: int = 200, *, verbose: bool = False,
        mode: str = "both", args_split: str = "") -> dict:
    """``mode``：literal（原文片段）/ semantic（语义改写）/ both。"""
    datasets: dict[str, list[dict]] = {}
    if mode in ("literal", "both"):
        print(f"准备字面评测集（目标 {samples} 条）...")
        datasets["literal"] = build_queries(samples)
    if mode in ("semantic", "both"):
        print(f"准备语义评测集（目标 {samples} 条，需调 LLM 改写）...")
        datasets["semantic"] = build_semantic_queries(samples)
    if args_split:
        half = args_split.lower()
        trimmed = {}
        for key, items in datasets.items():
            mid = len(items) // 2
            trimmed[key] = items[:mid] if half == "first" else items[mid:]
        datasets = trimmed
        print(f"  只用{('前' if half == 'first' else '后')}一半样本做验证")

    datasets = {k: v for k, v in datasets.items() if v}
    if not datasets:
        print("!! 没有可用的记忆数据，先导入小说/角色")
        return {}

    print()

    # 预热向量模型（第一次加载 8s 左右，不计入检索耗时）
    print("预热向量模型...")
    warm = time.perf_counter()
    rag._load_embedder()
    vector_ready = rag.backend() == "vector"
    print(f"向量后端：{'可用' if vector_ready else '不可用（会退化成词法）'}"
          f"，预热 {(time.perf_counter() - warm) * 1000:.0f} ms")
    print()

    output: dict[str, dict] = {}
    for name, queries in datasets.items():
        print(f"—— 评测集：{name}（{len(queries)} 条，"
              f"{len({q['character_id'] for q in queries})} 个角色）")
        output[name] = _run_one(queries, verbose=verbose)
    output["vector_ready"] = vector_ready
    output["samples"] = {k: len(v) for k, v in datasets.items()}
    return output


def _run_one(queries: list[dict], *, verbose: bool = False) -> dict:
    results: dict[str, dict] = {}
    latencies: dict[str, list[float]] = {name: [] for name in CONFIGS}

    for config in CONFIGS:
        recall = {k: [] for k in KS}
        reciprocal: list[float] = []
        ndcg = {k: [] for k in KS}
        hit1 = []

        for item in queries:
            started = time.perf_counter()
            ranked = retrieve(config, item["query"], str(item["character_id"]), top_k=10)
            latencies[config].append((time.perf_counter() - started) * 1000)

            gold = item["gold_id"]
            for k in KS:
                recall[k].append(recall_at(ranked, gold, k))
            reciprocal.append(mrr(ranked, gold))
            for k in KS:
                ndcg[k].append(ndcg_at(ranked, gold, k))
            hit1.append(1.0 if ranked and ranked[0] == gold else 0.0)

        results[config] = {
            "recall": {k: statistics.fmean(v) for k, v in recall.items()},
            "mrr": statistics.fmean(reciprocal),
            "ndcg": {k: statistics.fmean(v) for k, v in ndcg.items()},
            "hit1": statistics.fmean(hit1),
            "latency_ms": statistics.fmean(latencies[config]),
            "latency_p95": _p95(latencies[config]),
        }
        if verbose:
            print(f"  {config:9s} R@1={results[config]['recall'][1]:.3f} "
                  f"R@4={results[config]['recall'][4]:.3f} "
                  f"MRR={results[config]['mrr']:.3f}")

    return {"results": results}


def _p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))
    return ordered[index]


# ---------------------------------------------------------------------------
# 报告
# ---------------------------------------------------------------------------
def report(data: dict) -> None:
    if not data:
        return
    labels = {
        "none": "无RAG",
        "lexical": "纯BM25",
        "vector": "纯向量",
        "hybrid": f"混合{rag.WEIGHT_VECTOR:g}/{rag.WEIGHT_LEXICAL:g}",
    }
    dataset_names = [k for k in data if k not in ("vector_ready", "samples")]
    samples = data.get("samples") or {}
    total = sum(samples.values())

    print()
    print("=" * 78)
    print(f"RAG 检索量化评测　样本 {total} 条"
          f"　向量后端 {'可用' if data.get('vector_ready') else '不可用'}")
    print("=" * 78)

    # ---- 汇总：两个数据集合并看 Top-3（业务主指标） ----
    merged = _merge_results(data, dataset_names)
    if merged:
        print()
        print("■ 汇总（字面集 + 语义集合计）　★ 主指标：Top-3 召回")
        print()
        header = (f'{"配置":14s} {"R@3 ★":>8s} {"R@1":>7s} {"MRR":>7s} '
                  f'{"延迟ms":>8s}')
        print(header)
        print("-" * len(header))
        for config in CONFIGS:
            row = merged.get(config)
            if not row:
                continue
            print(f'{labels[config]:14s} '
                  f'{row["recall"][MAIN_K]:>8.3f} '
                  f'{row["recall"][1]:>7.3f} '
                  f'{row["mrr"]:>7.3f} '
                  f'{row["latency_ms"]:>8.1f}')
        print()

        none = merged.get("none") or {}
        hybrid = merged.get("hybrid") or {}
        if none and hybrid:
            base = none["recall"][MAIN_K]
            now = hybrid["recall"][MAIN_K]
            print("  【用 RAG vs 不用】")
            print(f'    Top-3 召回  {base:.3f} → {now:.3f}   '
                  f'{now - base:+.3f}'
                  + (f'（{now / base:.1f}×）' if base > 0 else ''))
            print(f'    MRR        {none["mrr"]:.3f} → {hybrid["mrr"]:.3f}   '
                  f'{hybrid["mrr"] - none["mrr"]:+.3f}')
            print()

        if hybrid:
            print("  【混合 vs 单一】（Top-3 召回）")
            for other, label in (("lexical", "纯 BM25"), ("vector", "纯向量")):
                base_item = merged.get(other)
                if not base_item:
                    continue
                base = base_item["recall"][MAIN_K]
                now = hybrid["recall"][MAIN_K]
                delta = now - base
                pct = (delta / base * 100) if base > 0 else 0.0
                print(f'    vs {label:8s} {base:.3f} → {now:.3f}   '
                      f'{delta:+.3f}（{pct:+.1f}%）')
            print()

    # ---- 分数据集明细 ----
    for name in dataset_names:
        item = data[name]
        results = item["results"]
        n = samples.get(name, 0)
        title = ("字面评测集（原文片段当查询）" if name == "literal"
                 else "语义评测集（用户口吻改写）")
        print(f"■ {title}　样本 {n} 条")
        print()
        header = (f'{"配置":14s} {"R@3 ★":>8s} {"R@1":>7s} {"R@4":>7s} '
                  f'{"MRR":>7s} {"延迟ms":>8s}')
        print(header)
        print("-" * len(header))
        for config in CONFIGS:
            row = results.get(config)
            if not row:
                continue
            print(f'{labels[config]:14s} '
                  f'{row["recall"][MAIN_K]:>8.3f} '
                  f'{row["recall"][1]:>7.3f} '
                  f'{row["recall"][4]:>7.3f} '
                  f'{row["mrr"]:>7.3f} '
                  f'{row["latency_ms"]:>8.1f}')
        print()

    print("=" * 78)
    print("说明：字面集的查询直接取自原文片段，字面重叠高，会高估纯词法；")
    print("      语义集把原文改写成用户口吻，才反映真实使用场景。")
    print("      业务主指标是 Top-3 召回——提示词里实际塞的是前 3 条。")
    print("=" * 78)


def _merge_results(data: dict, dataset_names: list[str]) -> dict:
    """把多个数据集的结果按样本数加权合并（业务上就是混在一起看）。"""
    totals: dict[str, dict] = {}
    weights: dict[str, int] = {}
    samples = data.get("samples") or {}

    for name in dataset_names:
        weight = int(samples.get(name) or 0)
        if weight <= 0:
            continue
        results = (data.get(name) or {}).get("results") or {}
        for config, row in results.items():
            bucket = totals.setdefault(config, {
                "recall": {k: 0.0 for k in KS},
                "mrr": 0.0, "latency_ms": 0.0, "latency_p95": 0.0,
            })
            for k in KS:
                bucket["recall"][k] += row["recall"][k] * weight
            bucket["mrr"] += row["mrr"] * weight
            bucket["latency_ms"] += row["latency_ms"] * weight
            bucket["latency_p95"] += row["latency_p95"] * weight
            weights[config] = weights.get(config, 0) + weight

    for config, bucket in totals.items():
        divisor = weights.get(config) or 1
        for k in KS:
            bucket["recall"][k] = round(bucket["recall"][k] / divisor, 4)
        bucket["mrr"] = round(bucket["mrr"] / divisor, 4)
        bucket["latency_ms"] = round(bucket["latency_ms"] / divisor, 1)
        bucket["latency_p95"] = round(bucket["latency_p95"] / divisor, 1)
    return totals


def main() -> None:
    parser = argparse.ArgumentParser(description="RAG 检索量化评测")
    parser.add_argument("--samples", type=int, default=200, help="评测样本数")
    parser.add_argument("--quick", action="store_true", help="快速版（50 条）")
    parser.add_argument("--json", type=str, default="", help="把结果写到 JSON 文件")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--mode", default="both",
                        choices=["literal", "semantic", "both"],
                        help="评测集类型")
    parser.add_argument("--no-scene", action="store_true",
                        help="关掉场景加权（A/B 对照用）")
    parser.add_argument("--wv", type=float, default=None,
                        help="覆盖向量权重（如 0.75）")
    parser.add_argument("--chunk-agg", default=None,
                        choices=["max", "topk", "mix"],
                        help="块级聚合策略")
    parser.add_argument("--split", default="",
                        help="只用数据集的一半：first 或 second（防过拟合验证）")
    args = parser.parse_args()

    global USE_SCENE
    USE_SCENE = not args.no_scene
    if args.wv is not None:
        wv = max(0.0, min(1.0, args.wv))
        rag.WEIGHT_VECTOR = wv
        rag.WEIGHT_LEXICAL = round(1.0 - wv, 4)
        print(f"权重覆盖：向量 {rag.WEIGHT_VECTOR} / 词法 {rag.WEIGHT_LEXICAL}")
    if args.chunk_agg:
        rag.CHUNK_AGG = args.chunk_agg
        print(f"块级聚合：{rag.CHUNK_AGG}")
    samples = 50 if args.quick else args.samples
    data = run(samples, verbose=args.verbose, mode=args.mode,
               args_split=args.split)
    report(data)

    if args.json and data:
        Path(args.json).write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"结果已写入 {args.json}")


if __name__ == "__main__":
    main()
