"""Plot evaluation results (hit rate, MRR, evidence coverage; RAGAS metrics if a run exists).

  python evaluation/plot_results.py                       # newest retrieval + RAGAS csv in results/
  python evaluation/plot_results.py --retrieval evaluation/results/<file>.csv --ragas evaluation/results/<file>.csv
Saves PNGs next to the csv files in results/.
"""
import argparse
from pathlib import Path

import common as C
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402

RET = ["hit", "mrr", "evidence_coverage"]
COLORS = {"hit": "#2a6f97", "mrr": "#e07a1f", "evidence_coverage": "#5a9e6f"}


def newest(kind):
    """kind 'retrieval' -> csv with an mrr column; 'ragas' -> csv with a faithfulness column."""
    col = "mrr" if kind == "retrieval" else "faithfulness"
    for f in sorted(C.RESULTS.glob("*.csv"), reverse=True):
        if col in pd.read_csv(f, nrows=0, encoding="utf-8-sig").columns:
            return f
    return None


def bars(ax, df, by, cols, title, horizontal=False):
    g = df.groupby(by)[cols].mean().sort_values(cols[0])
    (g.plot.barh if horizontal else g.plot.bar)(ax=ax, color=[COLORS.get(c) for c in cols], width=0.8)
    ax.set_title(title, loc="left", fontsize=11, fontweight="bold")
    ax.set_xlabel("") if horizontal else ax.set_ylabel("")
    (ax.set_xlim if horizontal else ax.set_ylim)(0, 1.05)
    ax.legend(frameon=False, fontsize=8)
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    for cont in ax.containers:
        ax.bar_label(cont, fmt="%.2f", fontsize=7, padding=2)
    if not horizontal:
        ax.tick_params(axis="x", rotation=20)


def plot_retrieval(path):
    df = pd.read_csv(path, encoding="utf-8-sig")
    fig, axes = plt.subplots(2, 2, figsize=(15, 10))
    m = df[RET].mean()
    axes[0, 0].bar(["hit rate (hit@k)", "MRR", "evidence coverage"], m.values,
                   color=[COLORS[c] for c in RET])
    axes[0, 0].set_ylim(0, 1.05)
    axes[0, 0].set_title(f"Overall retrieval ({len(df)} rows with evidence)", loc="left", fontweight="bold")
    for i, v in enumerate(m.values):
        axes[0, 0].text(i, v + 0.015, f"{v:.3f}", ha="center")
    bars(axes[0, 1], df, "type", RET, "By question type")
    bars(axes[1, 0], df, "doc_kind", RET, "By document kind")
    # rank distribution: where the first evidence chunk lands
    rk = df["rank"].fillna(0).astype(int).value_counts().sort_index()
    labels = ["miss" if k == 0 else f"rank {k}" for k in rk.index]
    axes[1, 1].bar(labels, rk.values, color=["#b5483a" if k == 0 else "#2a6f97" for k in rk.index])
    axes[1, 1].set_title("Rank of first chunk containing the evidence", loc="left", fontweight="bold")
    for i, v in enumerate(rk.values):
        axes[1, 1].text(i, v + 0.5, str(v), ha="center", fontsize=9)
    for ax in (axes[0, 0], axes[1, 1]):
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
    fig.suptitle(f"Retrieval evaluation - {path.name}", fontsize=13)
    fig.tight_layout()
    out = path.with_suffix(".png")
    fig.savefig(out, dpi=140)
    print("saved", out)

    fig, ax = plt.subplots(figsize=(11, 7))
    bars(ax, df, "doc", ["hit", "mrr"], "Hit rate and MRR per document (sorted by hit rate)", horizontal=True)
    fig.tight_layout()
    out = path.with_name(path.stem + "-per-doc.png")
    fig.savefig(out, dpi=140)
    print("saved", out)


def plot_ragas(path):
    df = pd.read_csv(path, encoding="utf-8-sig")
    skip = {"id", "doc", "doc_kind", "type", "user_input", "reference", "response", "must_refuse"}
    mcols = [c for c in df.columns if c not in skip and pd.api.types.is_numeric_dtype(df[c])]
    fig, axes = plt.subplots(1, 2, figsize=(16, 6))
    m = df[mcols].mean()
    axes[0].barh(m.index, m.values, color="#2a6f97")
    axes[0].set_xlim(0, 1.05)
    axes[0].set_title(f"RAGAS metrics, overall ({len(df)} rows)", loc="left", fontweight="bold")
    for i, v in enumerate(m.values):
        axes[0].text(v + 0.01, i, f"{v:.2f}", va="center", fontsize=9)
    g = df.groupby("type")[mcols].mean()
    im = axes[1].imshow(g.values, vmin=0, vmax=1, cmap="YlGnBu", aspect="auto")
    axes[1].set_xticks(range(len(mcols)), mcols, rotation=35, ha="right")
    axes[1].set_yticks(range(len(g)), g.index)
    for i in range(g.shape[0]):
        for j in range(g.shape[1]):
            v = g.values[i, j]
            if v == v:
                axes[1].text(j, i, f"{v:.2f}", ha="center", va="center", fontsize=8,
                             color="white" if v > 0.6 else "black")
    axes[1].set_title("By question type", loc="left", fontweight="bold")
    fig.colorbar(im, ax=axes[1], fraction=0.03)
    for sp in ("top", "right"):
        axes[0].spines[sp].set_visible(False)
    fig.tight_layout()
    out = path.with_suffix(".png")
    fig.savefig(out, dpi=140)
    print("saved", out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--retrieval")
    ap.add_argument("--ragas")
    a = ap.parse_args()
    r = Path(a.retrieval).resolve() if a.retrieval else newest("retrieval")
    g = Path(a.ragas).resolve() if a.ragas else newest("ragas")
    if r:
        plot_retrieval(r)
    if g:
        plot_ragas(g)


if __name__ == "__main__":
    main()
