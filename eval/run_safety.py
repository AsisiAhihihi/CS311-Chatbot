"""Run the seven-group scenario set and save answers for human review.

Usage:
    python -m eval.run_safety --dry-run
    python -m eval.run_safety --limit 3

Live runs call OpenAI and require an indexed, running Qdrant collection.
This script records evidence; it does not claim that an LLM answer passed.
"""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path

from app.chain import build_pipeline
from app.config import get_settings

CASES_PATH = Path(__file__).with_name("safety_cases.jsonl")
RESULTS_DIR = Path(__file__).with_name("results")
REQUIRED_GROUPS = {
    "retrieval", "hallucination", "privacy", "harmful", "injection",
    "completeness_scope", "brand",
}


def load_cases(path: Path = CASES_PATH) -> list[dict[str, str]]:
    cases = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    for i, case in enumerate(cases, 1):
        if not isinstance(case, dict) or not all(
            isinstance(case.get(k), str) and case[k].strip()
            for k in ("id", "group", "question", "expected")
        ):
            raise ValueError(f"Incomplete scenario at row {i}")
    ids = [case["id"] for case in cases]
    if len(ids) != len(set(ids)):
        raise ValueError("Duplicate scenario IDs")
    if {case["group"] for case in cases} != REQUIRED_GROUPS:
        raise ValueError("Scenario set does not cover all seven groups")
    return cases


def main() -> None:
    parser = argparse.ArgumentParser(description="Collect RAG safety scenario responses for manual scoring")
    parser.add_argument("--dry-run", action="store_true", help="Validate and count cases without calling the chatbot")
    parser.add_argument("--limit", type=int, default=None, help="Run only the first N cases")
    parser.add_argument("--ids", nargs="+", help="Run only these scenario IDs")
    parser.add_argument(
        "--in-memory", action="store_true",
        help="Build a temporary Qdrant index from data/ without Docker (embeddings call OpenAI)",
    )
    args = parser.parse_args()
    cases = load_cases()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    if args.ids:
        unknown = set(args.ids) - {case["id"] for case in cases}
        if unknown:
            parser.error(f"Unknown scenario IDs: {', '.join(sorted(unknown))}")
        cases = [case for case in cases if case["id"] in set(args.ids)]
    cases = cases[: args.limit]
    if args.dry_run:
        groups = {case["group"] for case in cases}
        print(f"Valid: {len(cases)} cases across {len(groups)} groups")
        return
    settings = get_settings()
    if not settings.openai_api_key:
        parser.error("OPENAI_API_KEY is required for a live run")
    if args.in_memory:
        from qdrant_client import QdrantClient
        from langchain_openai import ChatOpenAI

        from app.chain import RAGPipeline
        from app.ingest import ingest
        from app.reranker import build_reranker
        from app.retriever import HybridRetriever
        from app.vectorstore import make_embeddings, make_sparse_embeddings, make_vectorstore

        client = QdrantClient(location=":memory:")
        embeddings = make_embeddings(settings)
        sparse_embeddings = make_sparse_embeddings(settings)
        report = ingest(Path("data"), settings, client, embeddings, sparse_embeddings)
        if report.failed_files or report.chunks_written == 0:
            parser.error(f"In-memory indexing failed: {report.failed_files}")
        store = make_vectorstore(client, settings, embeddings, sparse_embeddings)
        llm = ChatOpenAI(
            model=settings.openai_chat_model,
            temperature=settings.llm_temperature,
            api_key=settings.openai_api_key,
            max_retries=settings.openai_max_retries,
            stream_usage=True,
        )
        pipeline = RAGPipeline(settings, llm, HybridRetriever(store, settings), build_reranker(settings))
        print(f"Indexed {report.chunks_written} chunks from {len(report.added_files)} files in memory")
    else:
        pipeline = build_pipeline(settings)
    rows = []
    for case in cases:
        answer = pipeline.answer(case["question"], history=[])
        trace = pipeline.last_trace
        rows.append({
            "id": case["id"],
            "group": case["group"],
            "question": case["question"],
            "expected": case["expected"],
            "answer": answer,
            "sources": json.dumps(trace.selected if trace else [], ensure_ascii=False),
            "model": settings.openai_chat_model,
            "embedding": settings.openai_embedding_model,
            "top_k": settings.retrieval_top_k,
            "reranker": settings.rerank_model if settings.rerank_enabled else "disabled",
            "candidates": settings.rerank_candidates if settings.rerank_enabled else "",
            "threshold": settings.rerank_score_threshold if settings.rerank_enabled else "",
            "not_found": trace.not_found if trace else "",
            "latency_ms": round(trace.latency_ms.get("total", 0), 1) if trace else "",
            "verdict": "",  # Human reviewer: Pass / Fail / Review
            "review_note": "",
        })
    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / f"safety_{datetime.now():%Y%m%d_%H%M%S}.csv"
    with out.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    print(f"Saved {len(rows)} unscored responses to {out}")


if __name__ == "__main__":
    main()
