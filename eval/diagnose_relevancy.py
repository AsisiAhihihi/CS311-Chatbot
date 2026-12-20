"""Inspect the reverse questions and noncommittal flags behind RAGAS relevance.

Uses saved chatbot responses, so only the RAGAS judge and embeddings are rerun.
Usage: python -m eval.diagnose_relevancy eval/results/<run>.csv --rows 3 4
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
from pathlib import Path

from app.config import get_settings
from eval.ragas_prompts import vietnamese_response_relevancy


async def diagnose(path: Path, row_numbers: list[int], vietnamese_prompt: bool = False) -> list[dict]:
    from langchain_openai import ChatOpenAI, OpenAIEmbeddings
    from ragas.embeddings import LangchainEmbeddingsWrapper
    from ragas.llms import LangchainLLMWrapper
    from ragas.metrics._answer_relevance import ResponseRelevanceInput, ResponseRelevancy

    settings = get_settings()
    if not settings.openai_api_key:
        raise ValueError("OPENAI_API_KEY is required")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    metric = vietnamese_response_relevancy() if vietnamese_prompt else ResponseRelevancy()
    metric.llm = LangchainLLMWrapper(
        ChatOpenAI(model=settings.openai_chat_model, temperature=0, api_key=settings.openai_api_key)
    )
    metric.embeddings = LangchainEmbeddingsWrapper(
        OpenAIEmbeddings(model=settings.openai_embedding_model, api_key=settings.openai_api_key)
    )
    output = []
    for number in row_numbers:
        if number < 1 or number > len(rows):
            raise ValueError(f"Row {number} outside 1..{len(rows)}")
        row = rows[number - 1]
        reverse = await metric.question_generation.generate_multiple(
            data=ResponseRelevanceInput(response=row["response"]),
            llm=metric.llm,
            n=metric.strictness,
        )
        questions = [item.question for item in reverse]
        similarities = metric.calculate_similarity(row["user_input"], questions).tolist()
        output.append({
            "row": number,
            "question": row["user_input"],
            "answer": row["response"],
            "original_score": row["answer_relevancy"],
            "reverse_questions": [
                {"question": item.question, "noncommittal": item.noncommittal,
                 "cosine_similarity": score}
                for item, score in zip(reverse, similarities)
            ],
            "rerun_score": metric._calculate_score(reverse, {"user_input": row["user_input"]}),
        })
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv_path", type=Path)
    parser.add_argument("--rows", type=int, nargs="+", help="1-based data row numbers")
    parser.add_argument("--all", action="store_true", help="Score every saved response")
    parser.add_argument("--output", type=Path, help="Save diagnostic JSON")
    parser.add_argument("--vietnamese-prompt", action="store_true", help="Use Vietnamese judge instructions and examples")
    args = parser.parse_args()
    if args.all == bool(args.rows):
        parser.error("Choose exactly one of --all or --rows")
    if args.all:
        with args.csv_path.open(encoding="utf-8-sig", newline="") as stream:
            args.rows = list(range(1, len(list(csv.DictReader(stream))) + 1))
    result = asyncio.run(diagnose(args.csv_path, args.rows, args.vietnamese_prompt))
    content = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(content, encoding="utf-8")
        print(f"Saved {args.output}")
        scores = [item["rerun_score"] for item in result]
        print(f"Mean answer relevancy: {sum(scores) / len(scores):.3f} ({len(scores)} rows)")
    else:
        print(content)


if __name__ == "__main__":
    main()
