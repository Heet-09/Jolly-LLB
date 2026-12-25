"""Shared helpers for the evaluation scripts.

Run every script from the repo root or from backend/; this module puts backend/ on
sys.path so `app.*` imports work, and points Chroma at evaluation/.chroma so the
app's own vector store is never touched.
"""
import hashlib
import json
import os
import re
import sys
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parent
ROOT = EVAL_DIR.parent
BACKEND = ROOT / "backend"
PDF_DIR = EVAL_DIR / "pdfs"
DRAFTS = EVAL_DIR / "drafts"
RESULTS = EVAL_DIR / "results"
GOLDEN = EVAL_DIR / "golden.jsonl"
DRAFT_CSV = EVAL_DIR / "testset_draft.csv"

os.environ.setdefault("CHROMA_DIR", str(EVAL_DIR / ".chroma"))
os.environ.setdefault("WARM_MODELS", "false")
# The app requires a database URL at startup; the evaluation never opens a database.
os.environ.setdefault("DATABASE_URL", "sqlite://")
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

def doc_kind(name: str) -> str:
    n = name.lower()
    if "unit-1-notes" in n or "study-chapter" in n or "notes" in n:
        return "notes"
    if "indian-contract-act" in n:
        return "bare_act"
    if "copyright" in n or "software-assignment" in n:
        return "ip_agreement"
    if "loan" in n:
        return "loan_agreement"
    if "lease" in n or "leave-and-license" in n:
        return "lease"
    if "deed" in n:
        return "deed"
    return "other"


def stem(name: str) -> str:
    return Path(name).stem


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().lower()


def list_pdfs() -> list[Path]:
    return sorted(PDF_DIR.glob("*.pdf"))


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:8]


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(l) for l in path.read_text(encoding="utf8").splitlines() if l.strip()]


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf8")
