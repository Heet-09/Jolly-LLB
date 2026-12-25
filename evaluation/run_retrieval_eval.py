"""Retrieval-only evaluation: needs no LLM, so it runs without any API quota.

For every golden row that has evidence (reference_contexts) it runs the app's real
retrieval (hybrid dense + BM25 -> RRF -> cross-encoder rerank) and measures:
  hit@k      - did a retrieved chunk contain the evidence (fuzzy match >= 90)
  mrr        - 1 / rank of the first chunk containing the evidence
  evidence_coverage - share of evidence snippets found in some retrieved chunk
(RAGAS's NonLLM context metrics were tried and dropped: they compare whole-string similarity, so a
short evidence snippet inside a long chunk always scores ~0.)

  python evaluation/run_retrieval_eval.py [--tag base] [--set chunk_size=800 --set chunk_overlap=150]
"""
import argparse
import json
from datetime import datetime

import common as C
import pandas as pd
from run_eval import apply_overrides, ensure_indexed


def contains(chunk: str, ev: str) -> bool:
    from rapidfuzz import fuzz

    c, e = C.norm(chunk), C.norm(ev)
    return bool(e) and (e in c or fuzz.partial_ratio(e, c) >= 90)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="retrieval")
    ap.add_argument("--set", action="append")
    a = ap.parse_args()
    apply_overrides(a.set)

    from app.config import get_settings
    from app.services import retrieval
    s = get_settings()

    golden = [r for r in C.read_jsonl(C.GOLDEN) if r["reference_contexts"]]
    print(f"{len(golden)} rows with evidence")

    out = []
    for i, r in enumerate(golden, 1):
        coll = ensure_indexed(r["doc"], s)
        chunks = [d.page_content for d in retrieval.retrieve([coll], r["user_input"])]
        found = [any(contains(c, ev) for c in chunks) for ev in r["reference_contexts"]]
        rank = next((k for k, c in enumerate(chunks, 1)
                     if any(contains(c, ev) for ev in r["reference_contexts"])), None)
        out.append(dict(id=r["id"], doc=r["doc"], doc_kind=r["doc_kind"], type=r["type"],
                        user_input=r["user_input"], n_chunks=len(chunks),
                        hit=float(rank is not None), mrr=(1 / rank if rank else 0.0),
                        evidence_coverage=sum(found) / len(found), rank=rank,
                        retrieved_contexts=chunks, reference_contexts=r["reference_contexts"]))
        if i % 25 == 0:
            print(f"  {i}/{len(golden)}")

    df = pd.DataFrame(out).drop(columns=["retrieved_contexts", "reference_contexts"])

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    C.RESULTS.mkdir(exist_ok=True)
    df.to_csv(C.RESULTS / f"{stamp}-{a.tag}.csv", index=False, encoding="utf-8-sig")
    cfg = {k: getattr(s, k) for k in ("chunk_size", "chunk_overlap", "k_dense", "k_sparse", "rerank_top_n",
                                      "embedding_model", "reranker_model")}
    cfg.update(rows=len(df), tag=a.tag)
    (C.RESULTS / f"{stamp}-{a.tag}.config.json").write_text(json.dumps(cfg, indent=1), encoding="utf8")

    m = ["hit", "mrr", "evidence_coverage"]
    print("\n=== OVERALL ==="); print(df[m].mean().round(3).to_string())
    print("\n=== BY TYPE ==="); print(df.groupby("type")[m].mean().round(3).to_string())
    print("\n=== BY DOC KIND ==="); print(df.groupby("doc_kind")[m].mean().round(3).to_string())
    print("\n=== BY DOCUMENT (worst first) ==="); print(df.groupby("doc")[m].mean().round(3).sort_values("hit").to_string())
    print("\nmisses:", ", ".join(df[df.hit == 0].id.head(20)))
    print(f"saved {C.RESULTS / f'{stamp}-{a.tag}.csv'}")


if __name__ == "__main__":
    main()
