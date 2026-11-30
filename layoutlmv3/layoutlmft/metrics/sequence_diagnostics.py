# coding=utf-8
"""
Confusion Matrix & Accuracy Across Sequence Task Diagnostics for LayoutLMv3 KIE
(FUNSD & CORD).

Computes:
  1. Multi-granularity Confusion Matrices:
       - Full BIO tag confusion matrix
       - Entity-type confusion matrix (B-X / I-X collapsed to X; 4x4 on FUNSD, 31x31 on CORD)
       - Super-category confusion matrix (6x6 on CORD: O, MENU_MAIN, MENU_SUB, VOID_MENU, SUB_TOTAL, TOTAL)
       - BIO prefix confusion matrix (3x3: O, B, I)
       - Top-20 most frequent off-diagonal error pairs
  2. Accuracy Across Sequence Task:
       - Overall micro token accuracy across all active tokens
       - Entity-only token accuracy (excluding gold O tokens)
       - Macro per-document sequence token accuracy (mean +/- std across documents)
       - Strict document-level exact sequence match accuracy
       - Entity-level exact sequence match accuracy (fraction of gold spans with 100% exact BIO tags)
       - BIO prefix (O / B / I) accuracy
       - Positional accuracy across relative sequence quartiles (Q1: 0-25%, Q2: 25-50%, Q3: 50-75%, Q4: 75-100%)
       - Positional accuracy across absolute token index bins (0-63, 64-127, 128-255, 256-511)
       - Sequence-length stratified accuracy & entity F1 (1-64, 65-192, 193-384, 385+ tokens)
"""
from collections import Counter, defaultdict
from typing import Dict, List, Optional, Tuple
import numpy as np


def strip_bio_prefix(tag: str) -> str:
    if not tag or tag == "O":
        return "O"
    if tag.startswith("B-") or tag.startswith("I-"):
        return tag[2:]
    return tag


def get_bio_prefix(tag: str) -> str:
    if not tag or tag == "O":
        return "O"
    if tag.startswith("B-"):
        return "B"
    if tag.startswith("I-"):
        return "I"
    return "B"


def get_super_category(tag: str, dataset_name: str = "") -> str:
    etype = strip_bio_prefix(tag)
    if etype == "O":
        return "O"
    ds = (dataset_name or "").lower()
    if "cord" in ds or "." in etype:
        if etype.startswith("MENU.SUB_"):
            return "MENU_SUB"
        if etype.startswith("MENU."):
            return "MENU_MAIN"
        if etype.startswith("VOID_MENU."):
            return "VOID_MENU"
        if etype.startswith("SUB_TOTAL."):
            return "SUB_TOTAL"
        if etype.startswith("TOTAL."):
            return "TOTAL"
        return etype.split(".")[0]
    return etype


def extract_spans(bio_tags: List[str]) -> List[Tuple[str, int, int]]:
    """Extract (entity_type, start_idx, end_idx_inclusive) spans from a BIO sequence."""
    spans = []
    cur_type = None
    cur_start = None
    for i, tag in enumerate(bio_tags):
        if tag == "O" or tag is None:
            if cur_type is not None:
                spans.append((cur_type, cur_start, i - 1))
                cur_type = None
                cur_start = None
        elif tag.startswith("B-"):
            if cur_type is not None:
                spans.append((cur_type, cur_start, i - 1))
            cur_type = tag[2:]
            cur_start = i
        elif tag.startswith("I-"):
            t = tag[2:]
            if cur_type == t:
                continue
            if cur_type is not None:
                spans.append((cur_type, cur_start, i - 1))
            cur_type = t
            cur_start = i
        else:
            if cur_type is not None:
                spans.append((cur_type, cur_start, i - 1))
            cur_type = tag
            cur_start = i
    if cur_type is not None:
        spans.append((cur_type, cur_start, len(bio_tags) - 1))
    return spans


def _build_confusion_matrix(
    gold_items: List[str],
    pred_items: List[str],
    ordered_labels: List[str],
) -> Dict:
    idx_map = {lbl: i for i, lbl in enumerate(ordered_labels)}
    n = len(ordered_labels)
    mat = np.zeros((n, n), dtype=np.int64)
    for g, p in zip(gold_items, pred_items):
        gi = idx_map.get(g)
        pi = idx_map.get(p)
        if gi is not None and pi is not None:
            mat[gi, pi] += 1

    row_sums = mat.sum(axis=1, keepdims=True)
    norm_mat = np.divide(
        mat.astype(np.float64),
        np.maximum(row_sums, 1),
    )

    per_label_acc = {}
    for i, lbl in enumerate(ordered_labels):
        support = int(mat[i].sum())
        if support > 0:
            per_label_acc[lbl] = {
                "correct": int(mat[i, i]),
                "support": support,
                "recall_acc": round(float(mat[i, i]) / support, 6),
            }

    off_diag = []
    for i in range(n):
        for j in range(n):
            if i != j and mat[i, j] > 0:
                off_diag.append({
                    "gold": ordered_labels[i],
                    "pred": ordered_labels[j],
                    "count": int(mat[i, j]),
                    "pct_of_gold_class": round(float(norm_mat[i, j]) * 100.0, 2),
                })
    off_diag.sort(key=lambda x: (-x["count"], x["gold"], x["pred"]))

    return {
        "labels": ordered_labels,
        "matrix": mat.tolist(),
        "normalized_row_matrix": np.round(norm_mat, 4).tolist(),
        "total_tokens": int(mat.sum()),
        "diagonal_correct": int(np.trace(mat)),
        "accuracy": round(float(np.trace(mat)) / max(int(mat.sum()), 1), 6),
        "per_label_recall_accuracy": per_label_acc,
        "top_confusions": off_diag[:20],
    }


def _length_bucket(seq_len: int) -> str:
    if seq_len <= 64:
        return "len_1_64"
    if seq_len <= 192:
        return "len_65_192"
    if seq_len <= 384:
        return "len_193_384"
    return "len_385_plus"


def _pos_abs_bucket(pos_idx: int) -> str:
    if pos_idx < 64:
        return "pos_0_63"
    if pos_idx < 128:
        return "pos_64_127"
    if pos_idx < 256:
        return "pos_128_255"
    return "pos_256_511"


def _pos_quartile_bucket(pos_idx: int, seq_len: int) -> str:
    rel = pos_idx / max(seq_len, 1)
    if rel < 0.25:
        return "Q1_0_25pct"
    if rel < 0.50:
        return "Q2_25_50pct"
    if rel < 0.75:
        return "Q3_50_75pct"
    return "Q4_75_100pct"


def compute_confusion_and_sequence_metrics(
    true_labels: List[List[str]],
    true_predictions: List[List[str]],
    label_list: Optional[List[str]] = None,
    dataset_name: str = "",
) -> Dict:
    """
    Compute full confusion matrices and sequence-task accuracy breakdown
    for a dataset split (aligned sequences of BIO tag strings).
    """
    flat_gold_bio = []
    flat_pred_bio = []
    flat_gold_etype = []
    flat_pred_etype = []
    flat_gold_super = []
    flat_pred_super = []
    flat_gold_prefix = []
    flat_pred_prefix = []

    doc_token_accs = []
    doc_exact_matches = 0
    total_docs = 0

    entity_tokens_total = 0
    entity_tokens_correct = 0

    gold_spans_total = 0
    gold_spans_exact_bio = 0

    quartile_keys = ["Q1_0_25pct", "Q2_25_50pct", "Q3_50_75pct", "Q4_75_100pct"]
    pos_quartile_stats = {k: {"correct": 0, "total": 0} for k in quartile_keys}

    abs_bin_keys = ["pos_0_63", "pos_64_127", "pos_128_255", "pos_256_511"]
    pos_abs_stats = {k: {"correct": 0, "total": 0} for k in abs_bin_keys}

    len_bucket_keys = ["len_1_64", "len_65_192", "len_193_384", "len_385_plus"]
    len_bucket_stats = {
        k: {"docs": 0, "tok_correct": 0, "tok_total": 0, "span_tp": 0, "span_fp": 0, "span_fn": 0}
        for k in len_bucket_keys
    }

    for g_seq, p_seq in zip(true_labels, true_predictions):
        L = min(len(g_seq), len(p_seq))
        if L == 0:
            continue
        g_seq = g_seq[:L]
        p_seq = p_seq[:L]
        total_docs += 1

        doc_correct = 0
        for idx, (g, p) in enumerate(zip(g_seq, p_seq)):
            is_ok = int(g == p)
            doc_correct += is_ok

            flat_gold_bio.append(g)
            flat_pred_bio.append(p)
            flat_gold_etype.append(strip_bio_prefix(g))
            flat_pred_etype.append(strip_bio_prefix(p))
            flat_gold_super.append(get_super_category(g, dataset_name))
            flat_pred_super.append(get_super_category(p, dataset_name))
            flat_gold_prefix.append(get_bio_prefix(g))
            flat_pred_prefix.append(get_bio_prefix(p))

            if g != "O":
                entity_tokens_total += 1
                entity_tokens_correct += is_ok

            qb = _pos_quartile_bucket(idx, L)
            pos_quartile_stats[qb]["correct"] += is_ok
            pos_quartile_stats[qb]["total"] += 1

            ab = _pos_abs_bucket(idx)
            pos_abs_stats[ab]["correct"] += is_ok
            pos_abs_stats[ab]["total"] += 1

        doc_token_accs.append(doc_correct / L)
        if doc_correct == L:
            doc_exact_matches += 1

        g_spans = extract_spans(g_seq)
        p_spans = extract_spans(p_seq)
        g_set = set(g_spans)
        p_set = set(p_spans)

        for (etype, s, e) in g_spans:
            gold_spans_total += 1
            if g_seq[s:e + 1] == p_seq[s:e + 1]:
                gold_spans_exact_bio += 1

        lb = _length_bucket(L)
        len_bucket_stats[lb]["docs"] += 1
        len_bucket_stats[lb]["tok_correct"] += doc_correct
        len_bucket_stats[lb]["tok_total"] += L
        len_bucket_stats[lb]["span_tp"] += len(g_set & p_set)
        len_bucket_stats[lb]["span_fp"] += len(p_set - g_set)
        len_bucket_stats[lb]["span_fn"] += len(g_set - p_set)

    # Determine ordered label vocabularies
    if label_list:
        bio_labels = list(label_list)
    else:
        bio_labels = sorted(set(flat_gold_bio) | set(flat_pred_bio))

    etype_labels = []
    for lbl in bio_labels:
        et = strip_bio_prefix(lbl)
        if et not in etype_labels:
            etype_labels.append(et)

    ds = (dataset_name or "").lower()
    if "cord" in ds or any("." in x for x in etype_labels):
        super_labels = ["O", "MENU_MAIN", "MENU_SUB", "VOID_MENU", "SUB_TOTAL", "TOTAL"]
        for s in sorted(set(flat_gold_super) | set(flat_pred_super)):
            if s not in super_labels:
                super_labels.append(s)
    else:
        super_labels = list(etype_labels)

    prefix_labels = ["O", "B", "I"]

    # Build confusion matrices
    cm_bio = _build_confusion_matrix(flat_gold_bio, flat_pred_bio, bio_labels)
    cm_etype = _build_confusion_matrix(flat_gold_etype, flat_pred_etype, etype_labels)
    cm_super = _build_confusion_matrix(flat_gold_super, flat_pred_super, super_labels)
    cm_prefix = _build_confusion_matrix(flat_gold_prefix, flat_pred_prefix, prefix_labels)

    # Finalize positional & length-stratified sequence task accuracies
    pos_quartile_out = {}
    for k in quartile_keys:
        st = pos_quartile_stats[k]
        pos_quartile_out[k] = {
            "accuracy": round(st["correct"] / max(st["total"], 1), 6),
            "accuracy_pct": round(100.0 * st["correct"] / max(st["total"], 1), 2),
            "tokens": st["total"],
        }

    pos_abs_out = {}
    for k in abs_bin_keys:
        st = pos_abs_stats[k]
        pos_abs_out[k] = {
            "accuracy": round(st["correct"] / max(st["total"], 1), 6),
            "accuracy_pct": round(100.0 * st["correct"] / max(st["total"], 1), 2),
            "tokens": st["total"],
        }

    len_bucket_out = {}
    for k in len_bucket_keys:
        st = len_bucket_stats[k]
        tp, fp, fn = st["span_tp"], st["span_fp"], st["span_fn"]
        prec = tp / max(tp + fp, 1)
        rec = tp / max(tp + fn, 1)
        f1 = (2.0 * prec * rec) / max(prec + rec, 1e-9)
        tok_acc = st["tok_correct"] / max(st["tok_total"], 1)
        len_bucket_out[k] = {
            "docs": st["docs"],
            "tokens": st["tok_total"],
            "token_accuracy": round(tok_acc, 6),
            "token_accuracy_pct": round(100.0 * tok_acc, 2),
            "entity_f1": round(f1, 6),
            "entity_f1_pct": round(100.0 * f1, 2),
        }

    overall_tok_acc = cm_bio["accuracy"]
    entity_tok_acc = entity_tokens_correct / max(entity_tokens_total, 1)
    doc_tok_acc_mean = float(np.mean(doc_token_accs)) if doc_token_accs else 0.0
    doc_tok_acc_std = float(np.std(doc_token_accs, ddof=1)) if len(doc_token_accs) > 1 else 0.0
    doc_exact_acc = doc_exact_matches / max(total_docs, 1)
    entity_exact_acc = gold_spans_exact_bio / max(gold_spans_total, 1)

    seq_accuracy = {
        "token_accuracy_overall": round(overall_tok_acc, 6),
        "token_accuracy_entity_only": round(entity_tok_acc, 6),
        "doc_token_accuracy_mean": round(doc_tok_acc_mean, 6),
        "doc_token_accuracy_std": round(doc_tok_acc_std, 6),
        "doc_exact_sequence_accuracy": round(doc_exact_acc, 6),
        "doc_exact_matches": doc_exact_matches,
        "total_docs": total_docs,
        "entity_exact_sequence_accuracy": round(entity_exact_acc, 6),
        "entity_exact_matches": gold_spans_exact_bio,
        "total_gold_entities": gold_spans_total,
        "bio_prefix_accuracy": cm_prefix["accuracy"],
        "positional_accuracy_quartiles": pos_quartile_out,
        "positional_accuracy_abs_bins": pos_abs_out,
        "sequence_length_bucket_accuracy": len_bucket_out,
    }

    # Compact scalar dictionary safe to merge into HF Trainer eval_results.json
    flat_scalars = {
        "seq_token_accuracy": seq_accuracy["token_accuracy_overall"],
        "seq_entity_token_accuracy": seq_accuracy["token_accuracy_entity_only"],
        "seq_doc_token_accuracy": seq_accuracy["doc_token_accuracy_mean"],
        "seq_doc_exact_match": seq_accuracy["doc_exact_sequence_accuracy"],
        "seq_entity_exact_match": seq_accuracy["entity_exact_sequence_accuracy"],
        "seq_bio_prefix_accuracy": seq_accuracy["bio_prefix_accuracy"],
        "seq_pos_q1_acc": pos_quartile_out["Q1_0_25pct"]["accuracy"],
        "seq_pos_q2_acc": pos_quartile_out["Q2_25_50pct"]["accuracy"],
        "seq_pos_q3_acc": pos_quartile_out["Q3_50_75pct"]["accuracy"],
        "seq_pos_q4_acc": pos_quartile_out["Q4_75_100pct"]["accuracy"],
    }

    return {
        "dataset": dataset_name,
        "sequence_task_accuracy": seq_accuracy,
        "confusion_matrices": {
            "bio_tag": cm_bio,
            "entity_type": cm_etype,
            "super_category": cm_super,
            "bio_prefix": cm_prefix,
        },
        "flat_scalars": flat_scalars,
    }


def aggregate_seed_diagnostics(seed_reports: List[Dict]) -> Dict:
    """Aggregate confusion matrices (summed counts + mean normalized) and sequence accuracies across seeds."""
    if not seed_reports:
        return {}

    ref = seed_reports[0]
    agg_scalars = {}
    for k in ref["flat_scalars"].keys():
        vals = [r["flat_scalars"][k] for r in seed_reports if k in r["flat_scalars"]]
        mean_v = float(np.mean(vals))
        std_v = float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0
        agg_scalars[k] = {
            "mean": round(mean_v, 6),
            "std": round(std_v, 6),
            "mean_pct": round(mean_v * 100.0, 2),
            "std_pct": round(std_v * 100.0, 2),
            "values": vals,
        }

    # Sum confusion matrices across seeds and recompute normalized rows + top confusions
    agg_cms = {}
    for cm_key in ["super_category", "entity_type", "bio_prefix"]:
        labels = ref["confusion_matrices"][cm_key]["labels"]
        sum_mat = np.zeros((len(labels), len(labels)), dtype=np.int64)
        for r in seed_reports:
            m = np.array(r["confusion_matrices"][cm_key]["matrix"], dtype=np.int64)
            if m.shape == sum_mat.shape:
                sum_mat += m
        row_sums = sum_mat.sum(axis=1, keepdims=True)
        norm_mat = np.divide(sum_mat.astype(np.float64), np.maximum(row_sums, 1))
        off_diag = []
        for i in range(len(labels)):
            for j in range(len(labels)):
                if i != j and sum_mat[i, j] > 0:
                    off_diag.append({
                        "gold": labels[i],
                        "pred": labels[j],
                        "mean_count": round(float(sum_mat[i, j]) / len(seed_reports), 2),
                        "total_count": int(sum_mat[i, j]),
                        "pct_of_gold_class": round(float(norm_mat[i, j]) * 100.0, 2),
                    })
        off_diag.sort(key=lambda x: (-x["total_count"], x["gold"], x["pred"]))
        agg_cms[cm_key] = {
            "labels": labels,
            "summed_matrix": sum_mat.tolist(),
            "mean_matrix": np.round(sum_mat.astype(np.float64) / len(seed_reports), 2).tolist(),
            "normalized_row_matrix": np.round(norm_mat, 4).tolist(),
            "accuracy_pct": round(100.0 * float(np.trace(sum_mat)) / max(int(sum_mat.sum()), 1), 2),
            "top_confusions": off_diag[:20],
        }

    # Aggregate positional & length-bucket accuracy across seeds
    agg_pos_q = {}
    for qk in ["Q1_0_25pct", "Q2_25_50pct", "Q3_50_75pct", "Q4_75_100pct"]:
        vals = [r["sequence_task_accuracy"]["positional_accuracy_quartiles"][qk]["accuracy"] for r in seed_reports]
        agg_pos_q[qk] = {
            "mean_pct": round(float(np.mean(vals)) * 100.0, 2),
            "std_pct": round((float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0) * 100.0, 2),
        }

    agg_pos_abs = {}
    for ak in ["pos_0_63", "pos_64_127", "pos_128_255", "pos_256_511"]:
        vals = [r["sequence_task_accuracy"]["positional_accuracy_abs_bins"][ak]["accuracy"] for r in seed_reports]
        tokens = ref["sequence_task_accuracy"]["positional_accuracy_abs_bins"][ak]["tokens"]
        agg_pos_abs[ak] = {
            "mean_pct": round(float(np.mean(vals)) * 100.0, 2),
            "std_pct": round((float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0) * 100.0, 2),
            "tokens_per_seed": tokens,
        }

    agg_len = {}
    for lk in ["len_1_64", "len_65_192", "len_193_384", "len_385_plus"]:
        tok_vals = [r["sequence_task_accuracy"]["sequence_length_bucket_accuracy"][lk]["token_accuracy"] for r in seed_reports]
        f1_vals = [r["sequence_task_accuracy"]["sequence_length_bucket_accuracy"][lk]["entity_f1"] for r in seed_reports]
        docs = ref["sequence_task_accuracy"]["sequence_length_bucket_accuracy"][lk]["docs"]
        agg_len[lk] = {
            "docs": docs,
            "token_acc_mean_pct": round(float(np.mean(tok_vals)) * 100.0, 2),
            "token_acc_std_pct": round((float(np.std(tok_vals, ddof=1)) if len(tok_vals) > 1 else 0.0) * 100.0, 2),
            "entity_f1_mean_pct": round(float(np.mean(f1_vals)) * 100.0, 2),
            "entity_f1_std_pct": round((float(np.std(f1_vals, ddof=1)) if len(f1_vals) > 1 else 0.0) * 100.0, 2),
        }

    return {
        "num_seeds": len(seed_reports),
        "sequence_task_accuracy_summary": agg_scalars,
        "positional_accuracy_quartiles": agg_pos_q,
        "positional_accuracy_abs_bins": agg_pos_abs,
        "sequence_length_bucket_accuracy": agg_len,
        "confusion_matrices": agg_cms,
    }
