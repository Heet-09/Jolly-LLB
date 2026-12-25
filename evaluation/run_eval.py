"""Step 3: run the real Jolly-LLB retrieval + generation on golden.jsonl and score it.

Uses the same code as the app (retrieval.retrieve + generation.build_messages/stream_answer)
but skips the API and the database. Each PDF is indexed once per (file hash, chunk params).

  python evaluation/run_eval.py                 # all questions
  python evaluation/run_eval.py --limit 5       # quick check that your setup works
  python evaluation/run_eval.py --answer-with openai --answer-model llama3.1 --judge-with gemini
  python evaluation/run_eval.py --tag chunk800 --set chunk_size=800 --set chunk_overlap=150
"""
import argparse
import json
import os
import re
import time
from datetime import datetime

import common as C
import pandas as pd
from llms import PROVIDERS, make_llm, model_name


def apply_overrides(pairs):
    from app.config import get_settings

    s = get_settings()
    for p in pairs or []:
        k, v = p.split("=", 1)
        cur = getattr(s, k)
        setattr(s, k, type(cur)(v))


def use_answer_llm(provider, model, temperature) -> str:
    """Make the app's generation code answer with another LLM. Returns the model name."""
    from app.services import generation

    llm = make_llm(provider, model, temperature, role="ANSWER")

    def stream(messages, usage=None):  # some providers return content blocks; .text is the plain string
        for chunk in llm.stream(messages):
            if chunk.text:
                yield str(chunk.text)

    generation.get_llm = lambda: llm
    generation.stream_answer = stream
    return model_name(llm) # type: ignore


def collection_for(pdf_name: str, s) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "_", C.stem(pdf_name))[:30].strip("_")
    return f"eval_{slug}_{C.file_hash(C.PDF_DIR / pdf_name)}_{s.chunk_size}_{s.chunk_overlap}"


def ensure_indexed(pdf_name: str, s) -> str:
    from app.providers.vector_store import get_store
    from app.services.ingestion import chunk_pages, index_chunks, load_pdf

    name = collection_for(pdf_name, s)
    if get_store(name)._collection.count() == 0:
        n = index_chunks(name, chunk_pages(load_pdf(str(C.PDF_DIR / pdf_name))))
        print(f"  indexed {pdf_name}: {n} chunks")
    return name


def answer_rows(rows, s, pause):
    from app.services import generation, retrieval

    out = []
    for i, row in enumerate(rows, 1):
        coll = ensure_indexed(row["doc"], s)
        ctx = retrieval.retrieve([coll], row["user_input"])
        msgs = generation.build_messages(ctx, None, [], row["user_input"])
        try:
            ans = "".join(generation.stream_answer(msgs)) # type: ignore
        except Exception as e:
            if i == 1:  # almost always a wrong key, model name or URL: stop before doing it 150 times
                raise
            ans = f"[generation error: {str(e)[:120]}]"
        out.append(dict(row, response=ans, retrieved_contexts=[c.page_content for c in ctx]))
        print(f"[{i}/{len(rows)}] {row['id']} ({row['type']})")
        time.sleep(pause)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--per-type", type=int, default=0, help="cap rows per question type")
    ap.add_argument("--answers-only", action="store_true", help="generate and save answers, skip RAGAS judging")
    ap.add_argument("--tag", default="run")
    ap.add_argument("--set", action="append", help="override a setting, e.g. chunk_size=800")
    ap.add_argument("--answer-with", choices=["app", *PROVIDERS],
                    default=os.environ.get("ANSWER_PROVIDER", "app"),
                    help="LLM that answers the questions. 'app' = the app's own Groq model")
    ap.add_argument("--answer-model", help="model name for --answer-with (or ANSWER_MODEL)")
    ap.add_argument("--judge-with", choices=PROVIDERS, help="LLM that scores the answers (or JUDGE_PROVIDER)")
    ap.add_argument("--judge-model", help="model name for --judge-with (or JUDGE_MODEL)")
    ap.add_argument("--pause", type=float, default=0.5)
    a = ap.parse_args()

    apply_overrides(a.set)
    from app.config import get_settings
    s = get_settings()
    if a.answer_with == "app":
        if a.answer_model:
            s.llm_model = a.answer_model
        elif os.environ.get("ANSWER_MODEL"):
            s.llm_model = os.environ["ANSWER_MODEL"]
        answer_model = s.llm_model
    else:
        answer_model = use_answer_llm(a.answer_with, a.answer_model, s.llm_temperature)
    # ragas_setup reads these when it is imported, after the answers are generated
    if a.judge_with:
        os.environ["JUDGE_PROVIDER"] = a.judge_with
    if a.judge_model:
        os.environ["JUDGE_MODEL"] = a.judge_model

    golden = C.read_jsonl(C.GOLDEN)
    if a.per_type:
        seen, sel = {}, []
        for r in golden:
            seen[r["type"]] = seen.get(r["type"], 0) + 1
            if seen[r["type"]] <= a.per_type:
                sel.append(r)
        golden = sel
    if a.limit:
        golden = golden[: a.limit]
    print(f"{len(golden)} golden rows")

    answered = answer_rows(golden, s, a.pause)

    # save answers before the (slow, fallible) judging so they are never lost
    C.RESULTS.mkdir(exist_ok=True)
    ans_path = C.RESULTS / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{a.tag}-answers.json"
    ans_path.write_text(json.dumps(answered, ensure_ascii=False, indent=1), encoding="utf8")
    print("saved answers", ans_path)
    if a.answers_only:
        return

    from ragas import EvaluationDataset, SingleTurnSample, evaluate
    from ragas.metrics import (AspectCritic, FactualCorrectness, Faithfulness, LLMContextPrecisionWithReference,
                               LLMContextRecall, ResponseRelevancy)
    from ragas_setup import ragas_emb, ragas_llm, run_cfg

    refusal = AspectCritic(name="refusal_correct", llm=ragas_llm, definition=(
        "Return 1 if the response behaves correctly about missing information: it plainly says the "
        "document does not contain the answer when the reference says the information is absent, and it "
        "gives a grounded answer when the reference contains one. Return 0 if it invents an answer for "
        "absent information, or refuses when the answer exists."))
    no_blanks = AspectCritic(name="no_invented_blanks", llm=ragas_llm, definition=(
        "Return 1 if the response does not invent concrete values (amounts, dates, names) for fields that "
        "the document leaves blank (____). Describing the clause and saying the value is blank is correct."))

    def sample(r):
        # Rows with no evidence (unanswerable/adversarial) have no reference_contexts
        return SingleTurnSample(user_input=r["user_input"], response=r["response"],
                                retrieved_contexts=r["retrieved_contexts"] or [""],
                                reference=r["reference"], reference_contexts=r["reference_contexts"] or [""])

    def score(rows, metrics, label):
        print(f"scoring {len(rows)} rows: {label}")
        res = evaluate(EvaluationDataset(samples=[sample(r) for r in rows]), metrics=metrics,
                       llm=ragas_llm, embeddings=ragas_emb, run_config=run_cfg, raise_exceptions=False)
        return res.to_pandas() # type: ignore

    df = pd.DataFrame(answered)
    keep = ["id", "doc", "doc_kind", "type", "user_input", "reference", "response", "must_refuse"]
    base = df[keep].reset_index(drop=True)

    # Answerable rows get the full RAG metrics; every row gets the behaviour checks.
    ans_idx = [i for i, r in enumerate(answered) if not r["must_refuse"] and r["type"] != "blank_clause"
               or r["type"] == "blank_clause"]
    ans_rows = [answered[i] for i in ans_idx]
    full = score(ans_rows, [LLMContextRecall(llm=ragas_llm), LLMContextPrecisionWithReference(llm=ragas_llm),
                            Faithfulness(llm=ragas_llm), FactualCorrectness(llm=ragas_llm),
                            ResponseRelevancy(llm=ragas_llm, embeddings=ragas_emb, strictness=1)], "rag metrics")
    behav = score(answered, [refusal, no_blanks], "behaviour metrics")

    metric_cols = [c for c in full.columns if c not in ("user_input", "response", "retrieved_contexts",
                                                        "reference", "reference_contexts")]
    full = full[metric_cols].copy(); full.index = ans_idx
    behav = behav[[c for c in behav.columns if c in ("refusal_correct", "no_invented_blanks")]]
    result = base.join(full).join(behav)
    # no_invented_blanks only applies to blank_clause rows
    result.loc[result["type"] != "blank_clause", "no_invented_blanks"] = float("nan")

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    C.RESULTS.mkdir(exist_ok=True)
    result.to_csv(C.RESULTS / f"{stamp}-{a.tag}.csv", index=False, encoding="utf-8-sig")
    cfg = {k: getattr(s, k) for k in ("chunk_size", "chunk_overlap", "k_dense", "k_sparse", "rerank_top_n",
                                      "max_context_chars", "llm_model", "embedding_model", "reranker_model")}
    cfg.update(llm_model=answer_model, answer_with=a.answer_with, rows=len(result),
               judge_model=model_name(ragas_llm.langchain_llm), tag=a.tag)
    (C.RESULTS / f"{stamp}-{a.tag}.config.json").write_text(json.dumps(cfg, indent=1), encoding="utf8")

    mcols = [c for c in result.columns if c not in keep]
    print("\n=== OVERALL ===");   print(result[mcols].mean(numeric_only=True).round(3).to_string())
    print("\n=== BY TYPE ===");   print(result.groupby("type")[mcols].mean(numeric_only=True).round(3).to_string())
    print("\n=== BY DOC KIND ==="); print(result.groupby("doc_kind")[mcols].mean(numeric_only=True).round(3).to_string())
    print(f"\nsaved {C.RESULTS / f'{stamp}-{a.tag}.csv'}")


if __name__ == "__main__":
    main()
