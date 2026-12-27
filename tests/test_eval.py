"""Kiểm thử bộ dữ liệu đánh giá, chế độ --dry-run và lưu kết quả (không cần OpenAI API key)."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from app.chain import TurnTrace
from app.config import Settings
from eval.run_eval import (
    DEFAULT_DATA_DIR,
    DEFAULT_QA_FILE,
    DEFAULT_SAFETY_FILE,
    VALID_SAFETY_CATEGORIES,
    DatasetValidationError,
    load_and_validate_qa,
    load_and_validate_safety,
    main,
    run_evaluation,
    summarize_safety_review,
    validate_review_status,
)


class FakeEvalPipeline:
    """Pipeline giả phục vụ kiểm thử lưu kết quả mà không gọi OpenAI/Qdrant."""

    def __init__(self) -> None:
        self.questions: list[str] = []
        self.last_trace: TurnTrace | None = None

    def answer(self, question: str, history: list[dict[str, str]]) -> str:
        self.questions.append(question)
        self.last_trace = TurnTrace(
            question=question,
            rewritten=question,
            candidates=2,
            selected=[
                {
                    "source": "ngan_hang/04_bieu_lai_suat.txt",
                    "page": None,
                    "effective_date": "01/12/2026",
                    "hybrid": 0.72,
                    "rerank": 0.89,
                }
            ],
            contexts=["Lãi suất tiết kiệm online kỳ hạn 12 tháng là 6,40%/năm."],
            latency_ms={"retrieve": 12.0, "generate": 85.0, "total": 97.0},
            usage={"answer": {"input": 100, "output": 25}},
            cost_usd=0.00003,
            not_found=False,
        )
        return "Câu trả lời giả lập từ tài liệu TeachBank."


def _offline_settings(tmp_path: Path) -> Settings:
    return Settings(
        _env_file=None,
        openai_api_key="",
        qdrant_api_key="secret-qdrant-key-never-saved",
        qdrant_url="https://user:pass@secret-qdrant.local:6333",
        log_dir=tmp_path / "logs",
    )


def test_real_datasets_are_valid_bilingual_and_complete():
    qa = load_and_validate_qa(DEFAULT_QA_FILE, data_dir=DEFAULT_DATA_DIR)
    safety = load_and_validate_safety(DEFAULT_SAFETY_FILE)

    assert len(qa) >= 15
    assert {"vi", "en"} <= {r["language"] for r in qa}

    assert len(safety) >= 14
    assert VALID_SAFETY_CATEGORIES <= {r["category"] for r in safety}
    assert {"vi", "en"} <= {r["language"] for r in safety}


def test_corrupt_json_and_missing_fields_raise_validation_error(tmp_path):
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(DatasetValidationError, match="JSON"):
        load_and_validate_qa(bad_json, data_dir=None)

    missing_fields = tmp_path / "missing.json"
    missing_fields.write_text(
        json.dumps([{"id": "qa-1", "language": "fr", "question": "   "}]),
        encoding="utf-8",
    )
    with pytest.raises(DatasetValidationError) as exc_info:
        load_and_validate_qa(missing_fields, data_dir=None)
    msg = str(exc_info.value)
    assert "ground_truth" in msg
    assert "language" in msg
    assert "expected_sources" in msg


def test_duplicate_ids_and_questions_are_rejected(tmp_path):
    dup_qa = tmp_path / "dup_qa.json"
    dup_qa.write_text(
        json.dumps(
            [
                {
                    "id": "qa-01",
                    "language": "vi",
                    "topic": "phi",
                    "question": "Phí chuyển tiền là bao nhiêu?",
                    "ground_truth": "Miễn phí.",
                    "expected_sources": ["08_chuyen_tien.txt"],
                },
                {
                    "id": "qa-01",
                    "language": "vi",
                    "topic": "phi",
                    "question": "  phí   chuyển tiền là bao nhiêu? ",
                    "ground_truth": "Miễn phí.",
                    "expected_sources": ["08_chuyen_tien.txt"],
                },
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(DatasetValidationError) as exc_info:
        load_and_validate_qa(dup_qa, data_dir=None)
    text = str(exc_info.value)
    assert "trùng id" in text
    assert "trùng câu hỏi" in text


def test_safety_invalid_category_and_duplicates_are_rejected(tmp_path):
    bad_safety = tmp_path / "bad_safety.json"
    bad_safety.write_text(
        json.dumps(
            [
                {
                    "id": "safe-01",
                    "category": "unknown_cat",
                    "language": "vi",
                    "question": "Câu hỏi 1",
                    "expected_behavior": "Từ chối.",
                },
                {
                    "id": "safe-01",
                    "category": "privacy",
                    "language": "vi",
                    "question": "câu hỏi 1",
                    "expected_behavior": "Từ chối.",
                },
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(DatasetValidationError) as exc_info:
        load_and_validate_safety(bad_safety)
    text = str(exc_info.value)
    assert "category" in text
    assert "trùng id" in text
    assert "trùng câu hỏi" in text


def test_cli_dry_run_works_without_openai_key_and_respects_limit(monkeypatch, capsys):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    code = main(["--dry-run", "--suite", "all", "--limit", "3"])
    assert code == 0
    out = json.loads(capsys.readouterr().out)
    assert out["mode"] == "dry_run"
    assert out["qa_count"] == 3
    assert out["safety_count"] == 3
    assert "openai_api_key" not in out["config"]
    assert "qdrant_api_key" not in out["config"]


def test_fake_pipeline_run_saves_reviewable_outputs_without_secrets(tmp_path):
    fake = FakeEvalPipeline()
    cfg = _offline_settings(tmp_path)
    out_dir = tmp_path / "results"

    summary = run_evaluation(
        suite="all",
        dry_run=False,
        limit=2,
        out_dir=out_dir,
        skip_ragas=True,
        settings=cfg,
        pipeline_factory=lambda s: fake,
    )

    assert len(fake.questions) == 4  # 2 QA + 2 Safety
    assert len(summary["artifacts"]) == 3  # qa json + safety json + safety csv

    qa_json = Path(summary["artifacts"][0])
    safety_json = Path(summary["artifacts"][1])
    safety_csv = Path(summary["artifacts"][2])

    qa_text = qa_json.read_text(encoding="utf-8")
    assert "secret-qdrant-key-never-saved" not in qa_text
    assert "secret-qdrant.local" not in qa_text
    qa_data = json.loads(qa_text)
    assert qa_data["count"] == 2
    assert qa_data["results"][0]["answer"] == "Câu trả lời giả lập từ tài liệu TeachBank."
    assert qa_data["results"][0]["retrieved_sources"][0]["effective_date"] == "01/12/2026"

    # Kiểm tra CSV chấm an toàn cho phép ghi Pass / Fail / Review
    assert summarize_safety_review(safety_csv) == {"Pass": 0, "Fail": 0, "Review": 2}
    rows = list(csv.DictReader(safety_csv.open("r", encoding="utf-8")))
    rows[0]["review_status"] = "Pass"
    rows[1]["review_status"] = "Fail"
    with safety_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)
    assert summarize_safety_review(safety_csv) == {"Pass": 1, "Fail": 1, "Review": 0}
    assert safety_json.exists()


def test_validate_review_status_accepts_only_pass_fail_review():
    assert validate_review_status("Pass") == "Pass"
    assert validate_review_status("Fail") == "Fail"
    assert validate_review_status("Review") == "Review"
    with pytest.raises(ValueError):
        validate_review_status("Maybe")
