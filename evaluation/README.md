# Evaluating the RAG pipeline

Run Jolly-LLB's retrieval and generation on a fixed set of questions about legal documents, and
score the results with [RAGAS](https://docs.ragas.io). Bring your own LLM.

## What is included

- `golden.jsonl`: 150 questions with reference answers and evidence, over the documents in `pdfs/`.
  The rows were drafted by an LLM and checked against the source text. They have **not** been
  reviewed by a human or a legal expert, so treat scores as indicative.
- `pdfs/`: the source documents. They belong to their respective authors and are included only so
  the evaluation can be reproduced.

## Setup

From the repository root (tested with Python 3.13):

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r backend/requirements.txt -r evaluation/requirements.txt
```

The first run downloads the embedding and reranker models.

## 1. Retrieval only (no LLM, no API key)

```bash
python evaluation/run_retrieval_eval.py
```

Reports hit rate, MRR and evidence coverage.

## 2. Full evaluation (answers and RAGAS scores)

One LLM answers the questions and one judges the answers. Both default to Groq. Put your settings
in a `.env` file in the repository root.

| Provider | Needs |
|----------|-------|
| `groq`   | `GROQ_API_KEY` |
| `gemini` | `GOOGLE_API_KEY` |
| `openai` | `OPENAI_API_KEY`, and `OPENAI_BASE_URL` for Ollama, LM Studio, vLLM, OpenRouter, etc. |

```ini
# Example: answer with a local Ollama model, judge with Gemini
ANSWER_PROVIDER=openai
ANSWER_MODEL=llama3.1
ANSWER_BASE_URL=http://localhost:11434/v1
JUDGE_PROVIDER=gemini
GOOGLE_API_KEY=your-key
```

```bash
python evaluation/run_eval.py --limit 5     # quick check that your setup works
python evaluation/run_eval.py               # all 150 questions
```

The same choices are available as `--answer-with`, `--answer-model`, `--judge-with` and
`--judge-model`. Use `--answers-only` to skip scoring.

A full run makes many LLM calls (several per question for judging), so free tiers may hit rate
limits. `--pause` slows down answering and `RAGAS_WORKERS` controls judging concurrency.

## Comparing settings

```bash
python evaluation/run_eval.py --tag chunk800 --set chunk_size=800 --set chunk_overlap=150
python evaluation/plot_results.py
```

Results, settings and charts are written to `evaluation/results/`.

## Using your own documents

Add PDFs to `pdfs/`, then:

```bash
python evaluation/generate_testset.py --docs my-document
# review evaluation/testset_draft.csv and set status to approved, edited or rejected
python evaluation/finalize_testset.py       # overwrites golden.jsonl
```

`finalize_testset.py` rebuilds `golden.jsonl` from the CSV only, so back up the included file first
if you want to keep it.
