#!/usr/bin/env python3
# coding=utf-8
"""
Multi-Seed Confusion Matrix & Accuracy Across Sequence Task Aggregator + Plotter.

Reads `confusion_and_sequence_metrics.json` from completed run directories under `logs/`
(with automatic fallback to recomputing directly from `test_predictions.txt` + gold splits
for legacy runs), aggregates across seeds, writes:
  - logs/confusion_and_sequence_accuracy_report.json
  - logs/confusion_and_sequence_accuracy_summary.md
  - logs/plots/confusion_matrix_funsd.png
  - logs/plots/confusion_matrix_cord_supercat.png
  - logs/plots/accuracy_across_sequence_position.png
  - logs/plots/hyperparameter_weight_sensitivity.png
"""
import argparse
import json
import os
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np

import importlib.util

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_DIR = SCRIPT_DIR.parent
sys.path.insert(0, str(PROJECT_DIR))

try:
    from layoutlmft.metrics.sequence_diagnostics import (
        aggregate_seed_diagnostics,
        compute_confusion_and_sequence_metrics,
    )
except ImportError:
    # Standalone fallback when running locally without transformers/torch installed
    _diag_mod_path = PROJECT_DIR / "layoutlmft" / "metrics" / "sequence_diagnostics.py"
    _spec = importlib.util.spec_from_file_location("sequence_diagnostics", str(_diag_mod_path))
    _mod = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_mod)
    aggregate_seed_diagnostics = _mod.aggregate_seed_diagnostics
    compute_confusion_and_sequence_metrics = _mod.compute_confusion_and_sequence_metrics


def try_load_gold_sequences(dataset_name: str) -> Tuple[Optional[List[List[str]]], Optional[List[str]]]:
    """Lazily load gold BIO sequences from HuggingFace dataset script if fallback is needed."""
    try:
        from datasets import ClassLabel, load_dataset
        import layoutlmft.data.funsd as funsd_mod
        import layoutlmft.data.cord as cord_mod

        mod = funsd_mod if dataset_name == "funsd" else cord_mod
        ds = load_dataset(os.path.abspath(mod.__file__))
        test_ds = ds["test"]
        col = "ner_tags"
        feat = test_ds.features[col].feature
        label_list = (
            feat.names
            if isinstance(feat, ClassLabel)
            else sorted(list({x for seq in test_ds[col] for x in seq}))
        )
        gold_docs = [[label_list[i] for i in seq] for seq in test_ds[col]]
        return gold_docs, label_list
    except Exception as e:
        print(f"[WARN] Could not load gold test sequences for {dataset_name}: {e}")
        return None, None


def parse_run_dirname(dirname: str) -> Optional[Tuple[str, str, str, int]]:
    """Parse '<dataset>-<variant>-<mode>-seed<seed>' directory names."""
    m = re.match(r"^(funsd|cord)-(base|large)-(.+)-seed(\d+)$", dirname)
    if not m:
        return None
    return m.group(1), m.group(2), m.group(3), int(m.group(4))


def collect_diagnostics(logs_dir: Path) -> Dict:
    grouped_dirs = defaultdict(list)
    if logs_dir.exists():
        for p in sorted(logs_dir.iterdir()):
            if not p.is_dir():
                continue
            parsed = parse_run_dirname(p.name)
            if parsed is None:
                continue
            dataset, variant, mode, seed = parsed
            grouped_dirs[(dataset, variant, mode)].append((seed, p))

    gold_cache = {}
    report = {"funsd": {}, "cord": {}}

    for (dataset, variant, mode), seed_entries in sorted(grouped_dirs.items()):
        seed_entries.sort(key=lambda x: x[0])
        seed_reports = []
        used_seeds = []

        for seed, run_dir in seed_entries:
            diag_file = run_dir / "confusion_and_sequence_metrics.json"
            if diag_file.exists():
                try:
                    data = json.loads(diag_file.read_text(encoding="utf-8"))
                    if "confusion_matrices" in data and "sequence_task_accuracy" in data:
                        seed_reports.append(data)
                        used_seeds.append(seed)
                        continue
                except Exception as e:
                    print(f"[WARN] Failed reading {diag_file}: {e}")

            pred_file = run_dir / "test_predictions.txt"
            if pred_file.exists():
                if dataset not in gold_cache:
                    gold_cache[dataset] = try_load_gold_sequences(dataset)
                gold_docs, label_list = gold_cache[dataset]
                if gold_docs is not None:
                    pred_docs = [
                        ln.strip().split()
                        for ln in pred_file.read_text(encoding="utf-8").splitlines()
                        if ln.strip()
                    ]
                    if len(pred_docs) == len(gold_docs):
                        diag = compute_confusion_and_sequence_metrics(
                            true_labels=gold_docs,
                            true_predictions=pred_docs,
                            label_list=label_list,
                            dataset_name=dataset,
                        )
                        seed_reports.append(diag)
                        used_seeds.append(seed)

        if not seed_reports:
            continue

        agg = aggregate_seed_diagnostics(seed_reports)
        agg["seeds"] = used_seeds
        agg["dataset"] = dataset
        agg["variant"] = variant
        agg["mode"] = mode
        report[dataset][f"{variant}_{mode}"] = agg

    return report


def pick_best_contrastive_key(ds_dict: Dict, variant: str) -> Optional[str]:
    candidates = [
        k for k in ds_dict.keys()
        if k.startswith(f"{variant}_contrastive_v2")
    ]
    if f"{variant}_contrastive" in ds_dict:
        candidates.append(f"{variant}_contrastive")
    if not candidates:
        return None
    candidates.sort(
        key=lambda k: ds_dict[k]["sequence_task_accuracy_summary"]
        .get("seq_entity_exact_match", {})
        .get("mean", 0.0),
        reverse=True,
    )
    return candidates[0]


def write_markdown_summary(report: Dict, out_md: Path):
    lines = [
        "# Confusion Matrix & Accuracy Across Sequence Task Report",
        "",
        "Multi-seed evaluation across FUNSD and CORD covering token-level accuracy, "
        "entity-only token accuracy, macro document sequence accuracy, strict document/entity "
        "exact-sequence match, positional sequence-quartile accuracy (`Q1`–`Q4`), and top confusion pairs.",
        "",
    ]

    for dataset in ["funsd", "cord"]:
        ds_dict = report.get(dataset, {})
        if not ds_dict:
            continue
        lines.append(f"## {dataset.upper()} — Sequence Task Accuracy Breakdown")
        lines.append("")
        lines.append(
            "| Variant & Mode | Seeds | Token Acc (%) | Entity Token Acc (%) | "
            "Doc Token Acc (%) | Doc Exact Match (%) | Entity Exact Match (%) | "
            "Q1 (0-25%) | Q2 (25-50%) | Q3 (50-75%) | Q4 (75-100%) |"
        )
        lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")

        for key, item in sorted(ds_dict.items()):
            s = item["sequence_task_accuracy_summary"]
            q = item["positional_accuracy_quartiles"]

            def fmt(d):
                return f"{d['mean_pct']:.2f} ± {d['std_pct']:.2f}"

            lines.append(
                f"| `{key}` | {item['num_seeds']} | "
                f"{fmt(s['seq_token_accuracy'])} | "
                f"{fmt(s['seq_entity_token_accuracy'])} | "
                f"{fmt(s['seq_doc_token_accuracy'])} | "
                f"{fmt(s['seq_doc_exact_match'])} | "
                f"{fmt(s['seq_entity_exact_match'])} | "
                f"{q['Q1_0_25pct']['mean_pct']:.2f} | "
                f"{q['Q2_25_50pct']['mean_pct']:.2f} | "
                f"{q['Q3_50_75pct']['mean_pct']:.2f} | "
                f"{q['Q4_75_100pct']['mean_pct']:.2f} |"
            )
        lines.append("")

        # Top confusion pairs for key models
        cm_granularity = "entity_type" if dataset == "funsd" else "super_category"
        lines.append(f"### {dataset.upper()} — Top Confusion Pairs (`{cm_granularity}`)")
        lines.append("")
        for key in sorted(ds_dict.keys()):
            if not any(tag in key for tag in ["baseline", "full", "contrastive"]):
                continue
            cm = ds_dict[key]["confusion_matrices"].get(cm_granularity, {})
            top_c = cm.get("top_confusions", [])[:8]
            if not top_c:
                continue
            lines.append(f"**`{key}`** (Matrix Accuracy: `{cm.get('accuracy_pct', 0):.2f}%`)")
            lines.append("")
            lines.append("| Gold Class | Predicted Class | Mean Errors/Seed | % of Gold Class |")
            lines.append("|---|---|---:|---:|")
            for c in top_c:
                lines.append(
                    f"| `{c['gold']}` | `{c['pred']}` | {c['mean_count']:.1f} | {c['pct_of_gold_class']:.2f}% |"
                )
            lines.append("")

    out_md.write_text("\n".join(lines), encoding="utf-8")


def generate_plots(report: Dict, logs_dir: Path):
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except Exception as e:
        print(f"[WARN] matplotlib unavailable ({e}); skipping PNG plot generation.")
        return

    plots_dir = logs_dir / "plots"
    plots_dir.mkdir(parents=True, exist_ok=True)

    def plot_cm_pair(dataset: str, cm_key: str, out_file: Path, title_prefix: str):
        ds_dict = report.get(dataset, {})
        if not ds_dict:
            return
        # Prefer base or large whichever has both baseline and contrastive
        chosen_variant = None
        for var in ["base", "large"]:
            best_c = pick_best_contrastive_key(ds_dict, var)
            if f"{var}_baseline" in ds_dict and best_c is not None:
                chosen_variant = var
                break
        if chosen_variant is None:
            # Plot up to first two available keys
            keys = sorted(ds_dict.keys())[:2]
            if not keys:
                return
            pairs = [(k, ds_dict[k]) for k in keys]
        else:
            best_c = pick_best_contrastive_key(ds_dict, chosen_variant)
            pairs = [
                (f"{chosen_variant}_baseline", ds_dict[f"{chosen_variant}_baseline"]),
                (best_c, ds_dict[best_c]),
            ]

        fig, axes = plt.subplots(1, len(pairs), figsize=(6.2 * len(pairs), 5.2), dpi=220)
        if len(pairs) == 1:
            axes = [axes]

        for ax, (name, item) in zip(axes, pairs):
            cm = item["confusion_matrices"][cm_key]
            labels = cm["labels"]
            mat = np.array(cm["normalized_row_matrix"], dtype=np.float64) * 100.0
            im = ax.imshow(mat, cmap="Blues", vmin=0.0, vmax=100.0)
            ax.set_xticks(range(len(labels)))
            ax.set_yticks(range(len(labels)))
            ax.set_xticklabels(labels, rotation=35, ha="right", fontsize=8.5)
            ax.set_yticklabels(labels, fontsize=8.5)
            ax.set_xlabel("Predicted Class", fontsize=9.5)
            ax.set_ylabel("Gold Class", fontsize=9.5)
            ax.set_title(f"{title_prefix}\n{name} (Acc={cm['accuracy_pct']:.2f}%)", fontsize=10)
            for i in range(len(labels)):
                for j in range(len(labels)):
                    val = mat[i, j]
                    color = "white" if val > 55.0 else "black"
                    ax.text(j, i, f"{val:.1f}%", ha="center", va="center", color=color, fontsize=7.5)
            fig.colorbar(im, ax=ax, fraction=0.046, pad=0.04)

        plt.tight_layout()
        fig.savefig(out_file, bbox_inches="tight")
        plt.close(fig)
        print(f"[PLOT] Saved {out_file}")

    plot_cm_pair("funsd", "entity_type", plots_dir / "confusion_matrix_funsd.png", "FUNSD Entity-Type Confusion")
    plot_cm_pair("cord", "super_category", plots_dir / "confusion_matrix_cord_supercat.png", "CORD Super-Category Confusion")

    # Positional sequence accuracy plot across Q1..Q4 for FUNSD & CORD
    datasets_present = [d for d in ["funsd", "cord"] if report.get(d)]
    if datasets_present:
        fig, axes = plt.subplots(1, len(datasets_present), figsize=(6.2 * len(datasets_present), 4.4), dpi=220)
        if len(datasets_present) == 1:
            axes = [axes]
        q_keys = ["Q1_0_25pct", "Q2_25_50pct", "Q3_50_75pct", "Q4_75_100pct"]
        q_labels = ["Q1 (0-25%)", "Q2 (25-50%)", "Q3 (50-75%)", "Q4 (75-100%)"]
        x = np.arange(len(q_keys))

        for ax, ds in zip(axes, datasets_present):
            ds_dict = report[ds]
            for var in ["base", "large"]:
                best_c = pick_best_contrastive_key(ds_dict, var)
                plot_keys = [
                    k for k in [f"{var}_baseline", f"{var}_full", best_c]
                    if k and k in ds_dict
                ]
                for k in plot_keys:
                    y = [ds_dict[k]["positional_accuracy_quartiles"][qk]["mean_pct"] for qk in q_keys]
                    yerr = [ds_dict[k]["positional_accuracy_quartiles"][qk]["std_pct"] for qk in q_keys]
                    ax.errorbar(x, y, yerr=yerr, marker="o", linewidth=2, capsize=3, label=k)
            ax.set_xticks(x)
            ax.set_xticklabels(q_labels, fontsize=9)
            ax.set_ylabel("Token Accuracy (%)", fontsize=10)
            ax.set_title(f"{ds.upper()} — Accuracy Across Sequence Position", fontsize=11)
            ax.grid(True, linestyle="--", alpha=0.4)
            ax.legend(fontsize=8, loc="best")

        plt.tight_layout()
        out_pos = plots_dir / "accuracy_across_sequence_position.png"
        fig.savefig(out_pos, bbox_inches="tight")
        plt.close(fig)
        print(f"[PLOT] Saved {out_pos}")

    # Hyperparameter sensitivity sweep plot (lambda_bound, lambda_cont, tau)
    sweeps = {
        "lambda_bound": (
            [
                ("0.02", "sens_bound_002"),
                ("0.05", "sens_bound_005"),
                ("0.10", "sens_bound_010"),
                ("0.15", "sens_bound_015"),
                ("0.20", "sens_bound_020"),
                ("0.30", "sens_bound_030"),
            ],
            r"Boundary Loss Weight $\lambda_{\mathrm{bound}}$",
        ),
        "lambda_cont": (
            [
                ("0.002", "sens_cont_0002"),
                ("0.005", "sens_cont_0005"),
                ("0.01", "sens_cont_001"),
                ("0.02", "sens_cont_002"),
                ("0.03", "sens_cont_003"),
                ("0.05", "sens_cont_005"),
                ("0.10", "sens_cont_010"),
            ],
            r"Contrastive Loss Weight $\lambda_{\mathrm{cont}}$",
        ),
        "tau": (
            [
                ("0.05", "sens_tau_005"),
                ("0.07", "sens_tau_007"),
                ("0.10", "sens_tau_010"),
                ("0.15", "sens_tau_015"),
                ("0.20", "sens_tau_020"),
                ("0.30", "sens_tau_030"),
            ],
            r"Contrastive Temperature $\tau$",
        ),
    }

    has_any_sweep = False
    fig, axes = plt.subplots(2, 3, figsize=(15.5, 7.6), dpi=220)
    for row_idx, (ds, color, marker) in enumerate([("funsd", "#1f77b4", "o"), ("cord", "#d62728", "s")]):
        for col_idx, (sname, (points, xlabel)) in enumerate(sweeps.items()):
            ax = axes[row_idx][col_idx]
            all_labels = [lbl for lbl, _ in points]
            x_idx, ys, yerrs = [], [], []
            for p_idx, (lbl, mode) in enumerate(points):
                sum_file = logs_dir / f"{ds}-base-{mode}_3seed_summary.json"
                if not sum_file.exists():
                    continue
                try:
                    data = json.loads(sum_file.read_text(encoding="utf-8"))
                    m = data.get("metrics", {}).get("eval_f1") or data.get("mean_std", {}).get("eval_f1")
                    if m and "mean" in m:
                        x_idx.append(p_idx)
                        ys.append(float(m["mean"]) * 100.0)
                        yerrs.append(float(m.get("std", 0.0)) * 100.0)
                except Exception:
                    continue
            ax.set_xticks(range(len(all_labels)))
            ax.set_xticklabels(all_labels, fontsize=8.5)
            ax.set_xlabel(xlabel, fontsize=9.5)
            ax.set_ylabel("Entity F1 (%)", fontsize=9.5)
            ax.set_title(f"{ds.upper()}-base | Sensitivity: {sname}", fontsize=10.5)
            ax.grid(True, linestyle="--", alpha=0.4)
            if x_idx:
                has_any_sweep = True
                ax.errorbar(
                    x_idx, ys, yerr=yerrs, color=color, marker=marker,
                    linewidth=2, capsize=3, label=f"{ds.upper()}-base F1"
                )
                for xi, yi in zip(x_idx, ys):
                    ax.annotate(f"{yi:.2f}", (xi, yi), textcoords="offset points", xytext=(0, 6), ha="center", fontsize=7.5)
                ax.legend(fontsize=8.5, loc="best")
            else:
                ax.text(0.5, 0.5, "No sweep runs yet", ha="center", va="center", transform=ax.transAxes, color="gray")

    if has_any_sweep:
        plt.tight_layout()
        out_sens = plots_dir / "hyperparameter_weight_sensitivity.png"
        fig.savefig(out_sens, bbox_inches="tight")
        print(f"[PLOT] Saved {out_sens}")
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(description="Aggregate confusion matrices and sequence task accuracies.")
    parser.add_argument("--logs_dir", type=str, default=str(PROJECT_DIR / "logs"))
    args = parser.parse_args()

    logs_dir = Path(args.logs_dir)
    logs_dir.mkdir(parents=True, exist_ok=True)

    report = collect_diagnostics(logs_dir)
    out_json = logs_dir / "confusion_and_sequence_accuracy_report.json"
    out_md = logs_dir / "confusion_and_sequence_accuracy_summary.md"

    out_json.write_text(json.dumps(report, indent=2), encoding="utf-8")
    write_markdown_summary(report, out_md)
    generate_plots(report, logs_dir)

    print(f"[DIAGNOSTICS] Saved JSON report: {out_json}")
    print(f"[DIAGNOSTICS] Saved Markdown summary: {out_md}")


if __name__ == "__main__":
    main()
