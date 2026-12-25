"""Step 2: filter the reviewed draft into golden.jsonl.

Automatic filters:
  * reference_contexts must appear verbatim on a page of the source PDF
  * drop near-duplicate questions
  * drop answers longer than ~80 words
Then only rows a human marked approved/edited are kept.

--auto-approve marks surviving 'draft' rows as 'auto_approved' so the pipeline can
run end to end before human review. Those scores are PROVISIONAL.

This overwrites golden.jsonl.
"""
import argparse
import difflib
import json

import common as C
import pandas as pd


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--auto-approve", action="store_true")
    a = ap.parse_args()

    from app.services.ingestion import load_pdf

    df = pd.read_csv(C.DRAFT_CSV, encoding="utf-8-sig").fillna("")
    page_text: dict[str, list[str]] = {}
    kept, seen, dropped = [], [], {"not_on_page": 0, "duplicate": 0, "long_answer": 0, "status": 0}

    for _, r in df.iterrows():
        r = r.to_dict()
        r["reference_contexts"] = json.loads(r["reference_contexts"] or "[]")
        r["pages"] = json.loads(r["pages"] or "[]")
        r["must_refuse"] = str(r["must_refuse"]).lower() == "true"

        status = r["status"]
        if status == "draft" and a.auto_approve:
            status = "auto_approved"
        if status not in ("approved", "edited", "auto_approved", "llm_drafted"):
            dropped["status"] += 1
            continue

        if r["doc"] not in page_text:
            page_text[r["doc"]] = [C.norm(p.page_content) for p in load_pdf(str(C.PDF_DIR / r["doc"]))]
        pages = page_text[r["doc"]]

        ok, found = True, set()
        for ctx in r["reference_contexts"]:
            c = C.norm(ctx)
            hits = [i + 1 for i, t in enumerate(pages) if c and c in t]
            if not hits:
                ok = False
                break
            found.update(hits)
        if not ok:
            dropped["not_on_page"] += 1
            continue
        if found:
            r["pages"] = sorted(found)

        q = C.norm(r["doc"] + " " + r["user_input"])  # duplicates only matter within one document
        if any(difflib.SequenceMatcher(None, q, s).ratio() > 0.9 for s in seen):
            dropped["duplicate"] += 1
            continue
        seen.append(q)

        if len(str(r["reference"]).split()) > 80:
            dropped["long_answer"] += 1
            continue
        r["status"] = status
        kept.append(r)

    C.write_jsonl(C.GOLDEN, kept)
    print(f"golden.jsonl: {len(kept)} rows | dropped {dropped}")
    print(pd.DataFrame(kept).groupby(["doc_kind", "type"]).size().to_string() if kept else "")


if __name__ == "__main__":
    main()
