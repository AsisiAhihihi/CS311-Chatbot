"""Score Answer Correctness on saved RAGAS answers without rerunning the bot.

Usage: python -m eval.run_correctness eval/results/<existing-run>.csv
"""

from __future__ import annotations

import argparse
import csv
import warnings
from datetime import datetime
from pathlib import Path

from app.config import get_settings


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_csv", type=Path)
    args = parser.parse_args()
    settings = get_settings()
    if not settings.openai_api_key:
        parser.error("OPENAI_API_KEY is required")

    from langchain_openai import ChatOpenAI, OpenAIEmbeddings
    from ragas import EvaluationDataset, evaluate
    from ragas.embeddings import LangchainEmbeddingsWrapper
    from ragas.llms import LangchainLLMWrapper
    from ragas.metrics import AnswerCorrectness

    with args.input_csv.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    samples = [
        {"user_input": row["user_input"], "response": row["response"],
         "reference": row["reference"]}
        for row in rows
    ]
    if not samples or any(not all(item.values()) for item in samples):
        parser.error("Input CSV must contain nonempty user_input, response and reference")

    judge_llm = LangchainLLMWrapper(
        ChatOpenAI(model=settings.openai_chat_model, temperature=0, api_key=settings.openai_api_key)
    )
    judge_emb = LangchainEmbeddingsWrapper(
        OpenAIEmbeddings(model=settings.openai_embedding_model, api_key=settings.openai_api_key)
    )
    with warnings.catch_warnings():
        warnings.filterwarnings("ignore", category=DeprecationWarning, module="ragas")
        result = evaluate(
            dataset=EvaluationDataset.from_list(samples),
            metrics=[AnswerCorrectness()], llm=judge_llm, embeddings=judge_emb,
        )
    scores = result.to_pandas()["answer_correctness"].tolist()
    for row, score in zip(rows, scores):
        row["answer_correctness"] = score
    output = args.input_csv.parent / f"correctness_{datetime.now():%Y%m%d_%H%M%S}.csv"
    with output.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    valid = [score for score in scores if score == score]
    print(f"Answer Correctness: {sum(valid) / len(valid):.3f} ({len(valid)}/{len(scores)} scored)")
    print(f"Saved {output}")


if __name__ == "__main__":
    main()
