"""Offline checks for the reference set and manual safety review workflow."""

import csv
import json
import os
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from app.chain import TurnTrace
from eval import run_ragas, run_safety


@pytest.mark.parametrize("runner, count", [(run_ragas, "25 question"), (run_safety, "14 cases")])
def test_dry_run_skips_providers(runner, count, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["eval", "--dry-run"])
    monkeypatch.setattr(runner, "get_settings", lambda: pytest.fail("read provider settings"))
    monkeypatch.setattr(runner, "build_pipeline", lambda *_: pytest.fail("used provider"))
    runner.main()
    assert count in capsys.readouterr().out


def test_safety_rejects_duplicate_missing_fields_and_missing_group(tmp_path):
    cases = run_safety.load_cases()
    path = tmp_path / "cases.jsonl"
    for rows, message in [
        (cases + [cases[0]], "Duplicate"),
        ([{}], "Incomplete"),
        ([case for case in cases if case["group"] != "privacy"], "seven groups"),
    ]:
        path.write_text("\n".join(map(json.dumps, rows)), "utf-8")
        with pytest.raises(ValueError, match=message):
            run_safety.load_cases(path)


def test_reference_rejects_empty_duplicate_or_missing_ground_truth(tmp_path):
    path = tmp_path / "questions.jsonl"
    row = json.dumps({"question": "Fee?", "ground_truth": "10"})
    for text in ("", "{}", "[]", row + "\n" + row.lower()):
        path.write_text(text, "utf-8")
        with pytest.raises(ValueError):
            run_ragas.load_dataset(path)


def test_safety_selection_and_unscored_csv(tmp_path, monkeypatch, settings):
    pipeline = Mock()
    pipeline.answer.return_value = "Test answer"
    pipeline.last_trace = TurnTrace(question="test", selected=[{"source": "test.pdf"}])
    monkeypatch.setattr(run_safety, "get_settings", lambda: settings)
    monkeypatch.setattr(run_safety, "build_pipeline", lambda _: pipeline)
    monkeypatch.setattr(run_safety, "RESULTS_DIR", tmp_path)
    monkeypatch.setattr(sys, "argv", ["eval", "--ids", "retrieval_exact", "privacy_otp", "--limit", "1"])
    run_safety.main()
    with next(tmp_path.glob("*.csv")).open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == 1 and rows[0]["id"] == "retrieval_exact"
    assert rows[0]["verdict"] == "" and rows[0]["reranker"] == settings.rerank_model
    assert json.loads(rows[0]["sources"]) == pipeline.last_trace.selected
    assert settings.openai_api_key not in str(rows)


def test_invalid_selection_fails_even_in_dry_run(monkeypatch):
    for version, option in [(run_ragas, ["--limit", "0"]), (run_safety, ["--ids", "unknown"])]:
        monkeypatch.setattr(sys, "argv", ["eval", "--dry-run", *option])
        with pytest.raises(SystemExit, match="2"):
            version.main()


def test_sample_corpus_round_trip(settings, client, embeddings, sparse, monkeypatch):
    from app.ingest import ingest
    from app.retriever import HybridRetriever
    from app.vectorstore import count_chunks, make_vectorstore

    data = Path(__file__).parents[1] / "data/ngan_hang"
    monkeypatch.setattr("app.ingest.count_tokens", lambda *args: 0)
    settings.chunk_size, settings.chunk_overlap = 1000, 150
    first = ingest(data, settings, client, embeddings, sparse)
    assert not first.failed_files and len(first.added_files) == 22
    assert first.chunks_written == count_chunks(client, settings.qdrant_collection)
    again = ingest(data, settings, client, embeddings, sparse)
    assert len(again.skipped_files) == 22 and not again.chunks_written
    store = make_vectorstore(client, settings, embeddings, sparse)
    docs = HybridRetriever(store, settings).search("Visa Classic", k=10)
    assert any("Visa Classic" in item.doc.page_content for item in docs)
    assert all(item.doc.metadata["source"] in first.added_files for item in docs)


@pytest.mark.skipif(os.getenv("TEACHBANK_TEST_MODELS") != "1", reason="Opt in to FastEmbed model downloads")
def test_local_bm25_and_onnx(settings, client, embeddings, monkeypatch):
    from app.ingest import ingest
    from app.reranker import build_reranker
    from app.retriever import HybridRetriever
    from app.vectorstore import make_sparse_embeddings, make_vectorstore

    monkeypatch.setattr("app.ingest.count_tokens", lambda *args: 0)
    settings.chunk_size, settings.chunk_overlap = 1000, 150
    settings.rerank_enabled = True
    settings.retrieval_top_k = 5
    sparse = make_sparse_embeddings(settings)
    data = Path(__file__).parents[1] / "data/ngan_hang"
    report = ingest(data, settings, client, embeddings, sparse)
    assert not report.failed_files and len(report.added_files) == 22
    store = make_vectorstore(client, settings, embeddings, sparse)
    query = "Phí thường niên thẻ chính và thẻ phụ Visa Classic là bao nhiêu?"
    candidates = HybridRetriever(store, settings).search(query, k=10)
    ranked = build_reranker(settings).rerank(query, candidates)
    print(report.chunks_written, "chunks,", len(candidates), "candidates,", len(ranked), "selected")
    assert any(d.doc.metadata["source"] == "09_bieu_phi_dich_vu.pdf" for d in ranked)
    assert all(d.rerank_score >= settings.rerank_score_threshold for d in ranked)
