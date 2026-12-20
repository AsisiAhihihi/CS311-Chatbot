"""Chấm điểm chất lượng RAG bằng RAGAS.

Chạy: python -m eval.run_ragas [--dataset eval/dataset.jsonl] [--limit N]
Lưu ý: gọi OpenAI cho cả bước trả lời và bước chấm điểm → tốn token.
"""

from __future__ import annotations

import argparse
import json
import logging
import warnings
from datetime import datetime
from pathlib import Path

from app.chain import build_pipeline
from app.config import get_settings
from app.logging_utils import setup_logging
from eval.ragas_prompts import vietnamese_response_relevancy

logger = logging.getLogger(__name__)
RESULTS_DIR = Path(__file__).parent / "results"


def load_dataset(path: Path) -> list[dict[str, str]]:
    rows = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        if not row.get("question") or not row.get("ground_truth"):
            raise ValueError(f"Dòng {i} thiếu 'question' hoặc 'ground_truth'")
        rows.append(row)
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description="Đánh giá RAG bằng RAGAS")
    parser.add_argument("--dataset", type=Path, default=Path(__file__).parent / "dataset.jsonl")
    parser.add_argument("--limit", type=int, default=None, help="Chỉ chạy N câu đầu")
    args = parser.parse_args()

    settings = get_settings()
    setup_logging(settings)
    if not settings.openai_api_key:
        raise SystemExit("Thiếu OPENAI_API_KEY trong .env")

    from langchain_openai import ChatOpenAI, OpenAIEmbeddings

    # ragas 0.4 cảnh báo deprecate các metric "legacy" nhưng evaluate() vẫn dùng chúng.
    warnings.filterwarnings("ignore", category=DeprecationWarning, module="ragas")
    from ragas import EvaluationDataset, evaluate
    from ragas.embeddings import LangchainEmbeddingsWrapper
    from ragas.llms import LangchainLLMWrapper
    from ragas.metrics import (
        AnswerCorrectness,
        Faithfulness,
        LLMContextPrecisionWithReference,
        LLMContextRecall,
    )

    rows = load_dataset(args.dataset)[: args.limit]
    pipeline = build_pipeline(settings)

    samples = []
    for i, row in enumerate(rows, 1):
        logger.info("[%d/%d] %s", i, len(rows), row["question"])
        answer = pipeline.answer(row["question"], history=[])
        contexts = pipeline.last_trace.contexts if pipeline.last_trace else []
        samples.append(
            {
                "user_input": row["question"],
                "response": answer,
                "retrieved_contexts": contexts,
                "reference": row["ground_truth"],
            }
        )

    judge_llm = LangchainLLMWrapper(
        ChatOpenAI(model=settings.openai_chat_model, temperature=0, api_key=settings.openai_api_key)
    )
    judge_emb = LangchainEmbeddingsWrapper(
        OpenAIEmbeddings(model=settings.openai_embedding_model, api_key=settings.openai_api_key)
    )
    result = evaluate(
        dataset=EvaluationDataset.from_list(samples),
        metrics=[
            Faithfulness(),
            vietnamese_response_relevancy(),
            AnswerCorrectness(),
            LLMContextPrecisionWithReference(),
            LLMContextRecall(),
        ],
        llm=judge_llm,
        embeddings=judge_emb,
    )

    df = result.to_pandas()
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = RESULTS_DIR / f"{datetime.now():%Y%m%d_%H%M%S}.csv"
    df.to_csv(out, index=False, encoding="utf-8-sig")

    metric_cols = [c for c in df.columns if df[c].dtype.kind == "f"]
    print("\n=== Điểm trung bình ===")
    print(df[metric_cols].mean().round(3).to_string())
    print("\n=== Chi tiết ===")
    print(df[["user_input", *metric_cols]].round(3).to_string(max_colwidth=60))
    print(f"\nĐã lưu: {out}")


if __name__ == "__main__":
    main()
