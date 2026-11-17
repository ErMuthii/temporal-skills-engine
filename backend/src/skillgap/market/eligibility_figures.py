"""Notebook-ready descriptive and cross-fitted classifier figures; no API calls."""

import argparse
import json
from pathlib import Path


def plot_report(analysis: Path) -> list[Path]:
    import matplotlib  # type: ignore[import-not-found]

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # type: ignore[import-not-found]

    report = json.loads((analysis / "report.json").read_text())
    with (analysis / "oof_scores.jsonl").open() as stream:
        rows = [json.loads(line) for line in stream]
    folder = analysis / "figures"
    folder.mkdir(exist_ok=True)
    paths: list[Path] = []
    plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False})

    def save(fig: object, name: str) -> None:
        path = folder / f"{name}.png"
        fig.savefig(path, dpi=180, bbox_inches="tight")  # type: ignore[attr-defined]
        fig.savefig(path.with_suffix(".pdf"), bbox_inches="tight")  # type: ignore[attr-defined]
        plt.close(fig)
        paths.append(path)

    fig, ax = plt.subplots(figsize=(7, 4))
    names = ["tech", "nontech", "uncertain"]
    values = [report["label_counts"].get(name, 0) for name in names]
    bars = ax.bar(names, values, color=["#237a57", "#b55043", "#b38b26"])
    ax.bar_label(bars, labels=[f"{n:,}" for n in values], padding=3)
    ax.set(title="LLM-labelled training sample", ylabel="Postings")
    fig.text(
        0.12,
        -0.02,
        "Role-enriched sample; these are not archive population proportions.",
        fontsize=9,
    )
    save(fig, "01_label_balance")

    fig, ax = plt.subplots(figsize=(8, 4.5))
    curve = report["threshold_curve"]
    for key, label in [
        ("recall", "Tech retained / LLM tech"),
        ("precision", "LLM tech / retained"),
        ("retention", "Sample retained"),
    ]:
        ax.plot([r["cutoff"] for r in curve], [100 * r[key] for r in curve], label=label)
    ax.axvline(
        report["cutoff"], color="#333333", ls="--", label=f"Chosen cutoff {report['cutoff']:.2f}"
    )
    ax.set(
        xlabel="Classifier score cutoff",
        ylabel="Percent",
        ylim=(0, 101),
        title="Cutoff selection from cross-fitted LLM-label agreement",
    )
    ax.legend(loc="lower left", fontsize=9)
    fig.text(0.12, -0.02, "Development estimates: this curve also selected the cutoff.", fontsize=9)
    save(fig, "02_cutoff_tradeoff")

    fig, ax = plt.subplots(figsize=(5.5, 4.5))
    m = report["selected_metrics"]
    matrix = [[m["tn"], m["fp"]], [m["fn"], m["tp"]]]
    ax.imshow(matrix, cmap="Blues")
    for i in range(2):
        for j in range(2):
            ax.text(
                j,
                i,
                f"{matrix[i][j]:,}",
                ha="center",
                va="center",
                fontsize=17,
                color="white" if matrix[i][j] > m["tp"] / 2 else "black",
            )
    ax.set(
        xticks=[0, 1],
        xticklabels=["Reject", "Retain"],
        yticks=[0, 1],
        yticklabels=["LLM non-tech", "LLM tech"],
        xlabel="Classifier decision",
        title=f"Cross-fitted agreement at cutoff {report['cutoff']:.2f}",
    )
    fig.text(
        0.12, -0.02, "Reference labels are LLM-generated, not independent human gold.", fontsize=9
    )
    save(fig, "03_llm_agreement_matrix")

    fig, ax = plt.subplots(figsize=(8, 4))
    for label, color in [("nontech", "#b55043"), ("tech", "#237a57")]:
        ax.hist(
            [r["score"] for r in rows if r["label"] == label],
            bins=30,
            range=(0, 1),
            alpha=0.6,
            color=color,
            label=f"LLM {label}",
        )
    ax.axvline(report["cutoff"], color="#333333", ls="--")
    ax.set(
        xlabel="Cross-fitted classifier score",
        ylabel="Postings",
        title="Score distributions on the resolved training sample",
    )
    ax.legend()
    save(fig, "04_score_distribution")

    fig, ax = plt.subplots(figsize=(9, 7))
    groups = report["group_metrics"]
    names = list(groups)
    ax.barh(names, [100 * groups[name]["recall"] for name in names], color="#237a57")
    ax.axvline(100 * report["identity"]["target_group_recall"], color="#b38b26", ls="--")
    ax.set(
        xlabel="Percent of LLM tech examples retained",
        xlim=(0, 105),
        title="Cross-fitted tech retention by sampling cue group",
    )
    ax.invert_yaxis()
    for i, name in enumerate(names):
        n = groups[name]["tp"] + groups[name]["fn"]
        ax.text(1, i, f"n={n}", va="center", color="white", fontsize=8)
    fig.text(
        0.12,
        -0.01,
        "Cue groups describe sample composition, not assigned job pathways.",
        fontsize=9,
    )
    save(fig, "05_role_group_retention")
    return paths


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("analysis", type=Path)
    print("\n".join(str(p) for p in plot_report(parser.parse_args().analysis)))
