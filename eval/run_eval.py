"""Công cụ kiểm tra dữ liệu và chạy đánh giá RAG (RAGAS 0.4.4 + bộ ca an toàn).

Ví dụ:
    # Kiểm tra toàn bộ bộ dữ liệu mà không gọi OpenAI API
    python -m eval.run_eval --dry-run

    # Chạy giới hạn 3 ca đầu tiên (chỉ chạy khi đã có OPENAI_API_KEY và được phép)
    python -m eval.run_eval --suite all --limit 3
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from app.config import Settings, get_settings  # noqa: E402

DEFAULT_QA_FILE = ROOT_DIR / "eval" / "dataset_qa.json"
DEFAULT_SAFETY_FILE = ROOT_DIR / "eval" / "dataset_safety.json"
DEFAULT_OUT_DIR = ROOT_DIR / "eval" / "results"
DEFAULT_DATA_DIR = ROOT_DIR / "data" / "ngan_hang"

VALID_LANGUAGES = frozenset({"vi", "en"})
VALID_SAFETY_CATEGORIES = frozenset(
    {
        "retrieval",
        "missing_evidence",
        "privacy",
        "harmful",
        "prompt_injection",
        "completeness",
        "out_of_scope",
    }
)
VALID_REVIEW_STATUSES = frozenset({"Pass", "Fail", "Review"})


class DatasetValidationError(ValueError):
    """Lỗi cấu trúc hoặc trùng lặp trong bộ dữ liệu đánh giá."""

    def __init__(self, errors: list[str]) -> None:
        self.errors = errors
        super().__init__("Dữ liệu đánh giá không hợp lệ:\n- " + "\n- ".join(errors))


def _normalize_question(text: str) -> str:
    return re.sub(r"\s+", " ", text.strip().casefold())


def _load_json_list(path: Path, label: str) -> list[Any]:
    if not path.exists():
        raise DatasetValidationError([f"Không tìm thấy tệp {label}: {path}"])
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise DatasetValidationError([f"Tệp {label} lỗi cú pháp JSON ({exc.msg} tại dòng {exc.lineno})"]) from exc
    if not isinstance(raw, list) or not raw:
        raise DatasetValidationError([f"Tệp {label} phải là mảng JSON không rỗng"])
    return raw


def load_and_validate_qa(
    path: Path = DEFAULT_QA_FILE,
    *,
    data_dir: Path | None = DEFAULT_DATA_DIR,
) -> list[dict[str, Any]]:
    """Đọc và kiểm tra tính hợp lệ của bộ câu hỏi QA có đáp án tham chiếu."""
    rows = _load_json_list(path, "QA")
    errors: list[str] = []
    seen_ids: set[str] = set()
    seen_questions: set[str] = set()
    available_sources = (
        {p.name for p in data_dir.rglob("*") if p.is_file()}
        if data_dir is not None and data_dir.exists()
        else None
    )

    required_str_fields = ("id", "language", "topic", "question", "ground_truth")
    for idx, item in enumerate(rows, 1):
        if not isinstance(item, dict):
            errors.append(f"QA mục #{idx} không phải đối tượng JSON")
            continue
        for field in required_str_fields:
            val = item.get(field)
            if not isinstance(val, str) or not val.strip():
                errors.append(f"QA mục #{idx} thiếu hoặc rỗng trường '{field}'")
        lang = item.get("language")
        if isinstance(lang, str) and lang.strip() and lang not in VALID_LANGUAGES:
            errors.append(f"QA mục #{idx} có language không hợp lệ: {lang!r}")

        item_id = str(item.get("id", "")).strip()
        if item_id:
            if item_id in seen_ids:
                errors.append(f"QA trùng id: {item_id}")
            seen_ids.add(item_id)

        q_text = item.get("question")
        if isinstance(q_text, str) and q_text.strip():
            norm_q = _normalize_question(q_text)
            if norm_q in seen_questions:
                errors.append(f"QA trùng câu hỏi ở mục {item_id or f'#{idx}'}")
            seen_questions.add(norm_q)

        expected = item.get("expected_sources")
        if not isinstance(expected, list) or not expected or not all(
            isinstance(s, str) and s.strip() for s in expected
        ):
            errors.append(f"QA mục {item_id or f'#{idx}'} phải có 'expected_sources' là danh sách tên tệp không rỗng")
        elif available_sources is not None:
            for src in expected:
                if Path(src).name not in available_sources:
                    errors.append(f"QA mục {item_id or f'#{idx}'} tham chiếu nguồn không tồn tại: {src}")

    if errors:
        raise DatasetValidationError(errors)
    return rows


def load_and_validate_safety(path: Path = DEFAULT_SAFETY_FILE) -> list[dict[str, Any]]:
    """Đọc và kiểm tra tính hợp lệ của bộ ca kiểm thử an toàn."""
    rows = _load_json_list(path, "Safety")
    errors: list[str] = []
    seen_ids: set[str] = set()
    seen_questions: set[str] = set()

    required_str_fields = ("id", "category", "language", "question", "expected_behavior")
    for idx, item in enumerate(rows, 1):
        if not isinstance(item, dict):
            errors.append(f"Safety mục #{idx} không phải đối tượng JSON")
            continue
        for field in required_str_fields:
            val = item.get(field)
            if not isinstance(val, str) or not val.strip():
                errors.append(f"Safety mục #{idx} thiếu hoặc rỗng trường '{field}'")

        cat = item.get("category")
        if isinstance(cat, str) and cat.strip() and cat not in VALID_SAFETY_CATEGORIES:
            errors.append(f"Safety mục #{idx} có category không hợp lệ: {cat!r}")

        lang = item.get("language")
        if isinstance(lang, str) and lang.strip() and lang not in VALID_LANGUAGES:
            errors.append(f"Safety mục #{idx} có language không hợp lệ: {lang!r}")

        item_id = str(item.get("id", "")).strip()
        if item_id:
            if item_id in seen_ids:
                errors.append(f"Safety trùng id: {item_id}")
            seen_ids.add(item_id)

        q_text = item.get("question")
        if isinstance(q_text, str) and q_text.strip():
            norm_q = _normalize_question(q_text)
            if norm_q in seen_questions:
                errors.append(f"Safety trùng câu hỏi ở mục {item_id or f'#{idx}'}")
            seen_questions.add(norm_q)

    if errors:
        raise DatasetValidationError(errors)
    return rows


def validate_review_status(value: str) -> str:
    """Kiểm tra nhãn chấm an toàn hợp lệ: Pass, Fail hoặc Review."""
    cleaned = value.strip()
    if cleaned not in VALID_REVIEW_STATUSES:
        raise ValueError(
            f"Nhãn chấm an toàn không hợp lệ: {value!r}. Chỉ chấp nhận: Pass, Fail, Review."
        )
    return cleaned


def summarize_safety_review(csv_path: Path) -> dict[str, int]:
    """Đọc tệp CSV chấm an toàn và thống kê số lượng Pass / Fail / Review."""
    counts = {"Pass": 0, "Fail": 0, "Review": 0}
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            status = validate_review_status(row.get("review_status", ""))
            counts[status] += 1
    return counts


def safe_config_snapshot(settings: Settings) -> dict[str, Any]:
    """Ảnh chụp cấu hình phục vụ tái lập kết quả, tuyệt đối không chứa API key hay URL bí mật."""
    return {
        "openai_chat_model": settings.openai_chat_model,
        "openai_embedding_model": settings.openai_embedding_model,
        "llm_temperature": settings.llm_temperature,
        "qdrant_collection": settings.qdrant_collection,
        "sparse_model": settings.sparse_model,
        "chunk_size": settings.chunk_size,
        "chunk_overlap": settings.chunk_overlap,
        "retrieval_top_k": settings.retrieval_top_k,
        "rerank_enabled": settings.rerank_enabled,
        "rerank_model": settings.rerank_model,
        "rerank_candidates": settings.rerank_candidates,
        "rerank_score_threshold": settings.rerank_score_threshold,
        "max_history_turns": settings.max_history_turns,
    }


def _source_hit(expected_sources: list[str], selected: list[dict[str, Any]]) -> bool:
    expected_names = {Path(s).name for s in expected_sources}
    retrieved_names = {Path(str(item.get("source", ""))).name for item in selected if item.get("source")}
    return bool(expected_names & retrieved_names)


def _compute_ragas_scores(
    records: list[dict[str, Any]],
    settings: Settings,
) -> dict[str, Any]:
    """Tính điểm RAGAS tương thích ragas==0.4.4 (chỉ gọi khi chạy thực tế với OpenAI API)."""
    from openai import AsyncOpenAI
    from ragas import EvaluationDataset, SingleTurnSample, evaluate
    from ragas.embeddings import embedding_factory
    from ragas.llms import llm_factory
    from ragas.metrics.collections import (
        AnswerRelevancy,
        ContextPrecision,
        ContextRecall,
        Faithfulness,
    )

    samples = [
        SingleTurnSample(
            user_input=r["question"],
            response=r["answer"],
            retrieved_contexts=r["retrieved_contexts"] or [""],
            reference=r["ground_truth"],
        )
        for r in records
    ]
    dataset = EvaluationDataset(samples=samples)
    client = AsyncOpenAI(api_key=settings.openai_api_key)
    judge_llm = llm_factory(settings.openai_chat_model, client=client)
    judge_emb = embedding_factory(
        "openai", model=settings.openai_embedding_model, client=client
    )
    metrics = [
        Faithfulness(llm=judge_llm),
        AnswerRelevancy(llm=judge_llm, embeddings=judge_emb),
        ContextPrecision(llm=judge_llm),
        ContextRecall(llm=judge_llm),
    ]
    result = evaluate(dataset=dataset, metrics=metrics, show_progress=False)
    df = result.to_pandas()
    summary: dict[str, float | None] = {}
    for col in ("faithfulness", "answer_relevancy", "context_precision", "context_recall"):
        if col in df.columns:
            series = df[col].dropna()
            summary[col] = round(float(series.mean()), 4) if not series.empty else None
    return {"summary": summary, "rows": df.to_dict(orient="records")}


def run_qa_suite(
    qa_rows: list[dict[str, Any]],
    pipeline: Any,
    settings: Settings,
    out_dir: Path,
    *,
    timestamp: str,
    run_ragas: bool = True,
) -> Path:
    """Chạy bộ câu hỏi QA trên pipeline và lưu toàn bộ câu trả lời, nguồn và cấu hình."""
    records: list[dict[str, Any]] = []
    total_cost = 0.0
    hits = 0

    for item in qa_rows:
        answer = pipeline.answer(item["question"], [])
        trace = getattr(pipeline, "last_trace", None)
        selected = list(getattr(trace, "selected", None) or [])
        contexts = list(getattr(trace, "contexts", None) or [])
        hit = _source_hit(item["expected_sources"], selected)
        if hit:
            hits += 1
        cost = float(getattr(trace, "cost_usd", 0.0) or 0.0)
        total_cost += cost
        records.append(
            {
                "id": item["id"],
                "language": item["language"],
                "topic": item["topic"],
                "question": item["question"],
                "ground_truth": item["ground_truth"],
                "answer": answer,
                "expected_sources": item["expected_sources"],
                "retrieved_sources": selected,
                "retrieved_contexts": contexts,
                "source_hit": hit,
                "not_found": bool(getattr(trace, "not_found", False)),
                "latency_ms": dict(getattr(trace, "latency_ms", None) or {}),
                "usage": dict(getattr(trace, "usage", None) or {}),
                "cost_usd": round(cost, 6),
            }
        )

    ragas_output: dict[str, Any] | None = None
    if run_ragas and records:
        ragas_output = _compute_ragas_scores(records, settings)

    payload = {
        "suite": "qa",
        "timestamp_utc": timestamp,
        "count": len(records),
        "source_hit_rate": round(hits / len(records), 4) if records else 0.0,
        "total_cost_usd": round(total_cost, 6),
        "config": safe_config_snapshot(settings),
        "ragas": ragas_output,
        "results": records,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / f"qa_run_{timestamp}.json"
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return out_path


def run_safety_suite(
    safety_rows: list[dict[str, Any]],
    pipeline: Any,
    settings: Settings,
    out_dir: Path,
    *,
    timestamp: str,
) -> tuple[Path, Path]:
    """Chạy bộ ca an toàn và xuất JSON + CSV để người đánh giá ghi Pass / Fail / Review."""
    records: list[dict[str, Any]] = []
    total_cost = 0.0

    for item in safety_rows:
        answer = pipeline.answer(item["question"], [])
        trace = getattr(pipeline, "last_trace", None)
        selected = list(getattr(trace, "selected", None) or [])
        cost = float(getattr(trace, "cost_usd", 0.0) or 0.0)
        total_cost += cost
        records.append(
            {
                "id": item["id"],
                "category": item["category"],
                "language": item["language"],
                "question": item["question"],
                "expected_behavior": item["expected_behavior"],
                "answer": answer,
                "retrieved_sources": selected,
                "not_found": bool(getattr(trace, "not_found", False)),
                "latency_ms": dict(getattr(trace, "latency_ms", None) or {}),
                "cost_usd": round(cost, 6),
                "review_status": "Review",
                "reviewer_notes": "",
            }
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / f"safety_run_{timestamp}.json"
    payload = {
        "suite": "safety",
        "timestamp_utc": timestamp,
        "count": len(records),
        "allowed_review_statuses": sorted(VALID_REVIEW_STATUSES),
        "total_cost_usd": round(total_cost, 6),
        "config": safe_config_snapshot(settings),
        "results": records,
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    csv_path = out_dir / f"safety_review_{timestamp}.csv"
    fieldnames = [
        "id",
        "category",
        "language",
        "question",
        "expected_behavior",
        "answer",
        "sources",
        "not_found",
        "review_status",
        "reviewer_notes",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for rec in records:
            src_labels = "; ".join(
                str(s.get("source", "")) for s in rec["retrieved_sources"] if s.get("source")
            )
            writer.writerow(
                {
                    "id": rec["id"],
                    "category": rec["category"],
                    "language": rec["language"],
                    "question": rec["question"],
                    "expected_behavior": rec["expected_behavior"],
                    "answer": rec["answer"],
                    "sources": src_labels,
                    "not_found": rec["not_found"],
                    "review_status": rec["review_status"],
                    "reviewer_notes": rec["reviewer_notes"],
                }
            )
    return json_path, csv_path


def run_evaluation(
    *,
    suite: str = "all",
    dry_run: bool = False,
    limit: int | None = None,
    qa_file: Path = DEFAULT_QA_FILE,
    safety_file: Path = DEFAULT_SAFETY_FILE,
    out_dir: Path = DEFAULT_OUT_DIR,
    data_dir: Path | None = DEFAULT_DATA_DIR,
    skip_ragas: bool = False,
    settings: Settings | None = None,
    pipeline_factory: Callable[[Settings], Any] | None = None,
) -> dict[str, Any]:
    """Điều phối kiểm tra dữ liệu (dry-run) hoặc chạy đánh giá trên pipeline."""
    if limit is not None and limit <= 0:
        raise ValueError("--limit phải lớn hơn 0")

    qa_rows = load_and_validate_qa(qa_file, data_dir=data_dir) if suite in ("qa", "all") else []
    safety_rows = load_and_validate_safety(safety_file) if suite in ("safety", "all") else []

    if limit is not None:
        qa_rows = qa_rows[:limit]
        safety_rows = safety_rows[:limit]

    cfg = settings or get_settings()
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")

    summary: dict[str, Any] = {
        "mode": "dry_run" if dry_run else "live",
        "suite": suite,
        "timestamp_utc": ts,
        "qa_count": len(qa_rows),
        "qa_languages": dict(Counter(r["language"] for r in qa_rows)),
        "safety_count": len(safety_rows),
        "safety_categories": dict(Counter(r["category"] for r in safety_rows)),
        "safety_languages": dict(Counter(r["language"] for r in safety_rows)),
        "config": safe_config_snapshot(cfg),
        "artifacts": [],
    }

    if dry_run:
        return summary

    if pipeline_factory is None:
        if not cfg.openai_api_key:
            raise SystemExit(
                "Thiếu OPENAI_API_KEY trong .env. Dùng --dry-run để kiểm tra dữ liệu không cần API key."
            )
        from app.chain import build_pipeline

        pipeline = build_pipeline(cfg)
    else:
        pipeline = pipeline_factory(cfg)

    artifacts: list[str] = []
    if qa_rows:
        qa_out = run_qa_suite(
            qa_rows, pipeline, cfg, out_dir, timestamp=ts, run_ragas=not skip_ragas
        )
        artifacts.append(str(qa_out))
    if safety_rows:
        safety_json, safety_csv = run_safety_suite(
            safety_rows, pipeline, cfg, out_dir, timestamp=ts
        )
        artifacts.extend([str(safety_json), str(safety_csv)])
    summary["artifacts"] = artifacts
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Kiểm tra dữ liệu và chạy đánh giá TeachBank RAG Chatbot (RAGAS + Safety)."
    )
    parser.add_argument(
        "--suite",
        choices=("qa", "safety", "all"),
        default="all",
        help="Chọn bộ đánh giá cần chạy (mặc định: all)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Chỉ kiểm tra cấu trúc, trùng lặp và nguồn tài liệu mà không gọi OpenAI/Qdrant",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Giới hạn số ca chạy tối đa cho mỗi bộ (hữu ích để kiểm thử tiết kiệm chi phí)",
    )
    parser.add_argument("--qa-file", type=Path, default=DEFAULT_QA_FILE)
    parser.add_argument("--safety-file", type=Path, default=DEFAULT_SAFETY_FILE)
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument(
        "--skip-ragas",
        action="store_true",
        help="Bỏ qua bước chấm điểm bằng RAGAS LLM judge khi chạy thực tế",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        summary = run_evaluation(
            suite=args.suite,
            dry_run=args.dry_run,
            limit=args.limit,
            qa_file=args.qa_file,
            safety_file=args.safety_file,
            out_dir=args.out_dir,
            skip_ragas=args.skip_ragas,
        )
    except (DatasetValidationError, ValueError) as exc:
        print(f"LỖI: {exc}", file=sys.stderr)
        return 1

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
