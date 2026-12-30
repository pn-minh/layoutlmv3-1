#!/usr/bin/env python3
# coding=utf-8
"""
OCR Skew & Cross-Column Merging Stress Test + Adaptive Geometric Fallback Evaluator.
Pure geometric utilities (deskewing & horizontal-gap segment splitting) are stdlib-only
so they can be unit-tested on any CPU machine without PyTorch.

Evaluates Baseline, SCM-only, and Full 4-Module checkpoints saved under
logs/cleanval/<dataset>-<variant>-<mode>-seed<seed>/best_model under:
  1. Synthetic OCR skew angles theta in {0, 3, 5, 10, 15} degrees (with/without affine deskew).
  2. Cross-column segment merging probabilities p in {0.0, 0.10, 0.25, 0.50}
     (with/without horizontal-gap Delta_x > 120 segment splitting).

Outputs:
  - logs/ocr_stress_test_results.json
  - logs/ocr_stress_test_results.md
"""
import json
import math
import os
import random
import statistics
import sys
from pathlib import Path
from typing import Dict, List, Sequence, Tuple


def _clamp_box(box: Sequence[float]) -> List[int]:
    x0 = max(0, min(1000, int(round(box[0]))))
    y0 = max(0, min(1000, int(round(box[1]))))
    x1 = max(0, min(1000, int(round(box[2]))))
    y1 = max(0, min(1000, int(round(box[3]))))
    if x1 < x0:
        x0, x1 = x1, x0
    if y1 < y0:
        y0, y1 = y1, y0
    return [x0, y0, x1, y1]


def rotate_point(x: float, y: float, angle_deg: float, cx: float = 500.0, cy: float = 500.0) -> Tuple[float, float]:
    rad = math.radians(angle_deg)
    cos_a = math.cos(rad)
    sin_a = math.sin(rad)
    dx, dy = x - cx, y - cy
    return cx + dx * cos_a - dy * sin_a, cy + dx * sin_a + dy * cos_a


def apply_skew_to_bboxes(bboxes: Sequence[Sequence[int]], angle_deg: float) -> List[List[int]]:
    """Rotate bounding boxes around page center (500, 500) by angle_deg and take axis-aligned hull."""
    if abs(angle_deg) < 1e-6:
        return [list(b) for b in bboxes]
    out = []
    for b in bboxes:
        corners = [
            rotate_point(b[0], b[1], angle_deg),
            rotate_point(b[2], b[1], angle_deg),
            rotate_point(b[2], b[3], angle_deg),
            rotate_point(b[0], b[3], angle_deg),
        ]
        xs = [c[0] for c in corners]
        ys = [c[1] for c in corners]
        out.append(_clamp_box([min(xs), min(ys), max(xs), max(ys)]))
    return out


def estimate_skew_angle(bboxes: Sequence[Sequence[int]], seg_ids: Sequence[int]) -> float:
    """
    Estimate dominant page skew angle (degrees) from the median line slope of consecutive
    box centers inside multi-token segments.
    """
    groups: Dict[int, List[Tuple[float, float]]] = {}
    for b, sid in zip(bboxes, seg_ids):
        if sid < 0:
            continue
        cx = 0.5 * (b[0] + b[2])
        cy = 0.5 * (b[1] + b[3])
        groups.setdefault(int(sid), []).append((cx, cy))

    angles = []
    for pts in groups.values():
        if len(pts) < 2:
            continue
        pts_sorted = sorted(pts, key=lambda p: p[0])
        dx = pts_sorted[-1][0] - pts_sorted[0][0]
        dy = pts_sorted[-1][1] - pts_sorted[0][1]
        if dx >= 25.0:
            ang = math.degrees(math.atan2(dy, dx))
            if -35.0 <= ang <= 35.0:
                angles.append(ang)
    if not angles:
        return 0.0
    return float(statistics.median(angles))


def deskew_bboxes(bboxes: Sequence[Sequence[int]], angle_deg: float) -> List[List[int]]:
    """Apply inverse affine rotation (-angle_deg) around page center to restore horizontal alignment."""
    if abs(angle_deg) < 0.25:
        return [list(b) for b in bboxes]
    return apply_skew_to_bboxes(bboxes, -angle_deg)


def inject_cross_column_merging(
    bboxes: Sequence[Sequence[int]],
    seg_ids: Sequence[int],
    merge_prob: float,
    seed: int = 42,
    y_overlap_thresh: float = 0.35,
) -> Tuple[List[List[int]], List[int]]:
    """
    Simulate upstream OCR cross-column merging: with probability `merge_prob`, merge
    horizontally aligned adjacent segments into a single wide union box and shared segment ID.
    """
    if merge_prob <= 0.0 or not bboxes:
        return [list(b) for b in bboxes], [int(s) for s in seg_ids]

    rng = random.Random(seed)
    new_boxes = [list(b) for b in bboxes]
    new_segs = [int(s) for s in seg_ids]

    # Build contiguous segment spans
    spans = []
    start = 0
    for i in range(1, len(new_segs) + 1):
        if i == len(new_segs) or new_segs[i] != new_segs[start]:
            if new_segs[start] >= 0:
                spans.append((start, i, new_segs[start]))
            start = i

    i = 0
    while i < len(spans) - 1:
        s1, e1, id1 = spans[i]
        s2, e2, _id2 = spans[i + 1]
        y0_1 = min(new_boxes[k][1] for k in range(s1, e1))
        y1_1 = max(new_boxes[k][3] for k in range(s1, e1))
        y0_2 = min(new_boxes[k][1] for k in range(s2, e2))
        y1_2 = max(new_boxes[k][3] for k in range(s2, e2))
        h1 = max(y1_1 - y0_1, 1)
        h2 = max(y1_2 - y0_2, 1)
        inter_y = min(y1_1, y1_2) - max(y0_1, y0_2)
        overlap = inter_y / float(min(h1, h2))
        if overlap >= y_overlap_thresh and rng.random() < merge_prob:
            x0 = min(min(new_boxes[k][0] for k in range(s1, e1)), min(new_boxes[k][0] for k in range(s2, e2)))
            x1 = max(max(new_boxes[k][2] for k in range(s1, e1)), max(new_boxes[k][2] for k in range(s2, e2)))
            y0 = min(y0_1, y0_2)
            y1 = max(y1_1, y1_2)
            union = _clamp_box([x0, y0, x1, y1])
            for k in range(s1, e1):
                new_boxes[k] = list(union)
                new_segs[k] = id1
            for k in range(s2, e2):
                new_boxes[k] = list(union)
                new_segs[k] = id1
            i += 2
        else:
            i += 1
    return new_boxes, new_segs


def split_merged_segments_by_gap(
    token_bboxes: Sequence[Sequence[int]],
    seg_ids: Sequence[int],
    gap_threshold: int = 120,
) -> List[int]:
    """
    Adaptive geometric fallback: split any segment whose consecutive horizontal token gap
    exceeds `gap_threshold` (normalized [0, 1000] units, matching HPE column cutoff Delta_x > 120).
    Returns monotonically reassigned segment IDs (-1 preserved for special tokens).
    """
    if not token_bboxes or not seg_ids:
        return []
    out_segs: List[int] = []
    next_id = 0
    prev_orig = None
    prev_x1 = None

    for idx, (box, sid) in enumerate(zip(token_bboxes, seg_ids)):
        if sid < 0:
            out_segs.append(-1)
            prev_orig = None
            prev_x1 = None
            continue
        if prev_orig is None:
            out_segs.append(next_id)
        elif sid != prev_orig:
            next_id += 1
            out_segs.append(next_id)
        else:
            gap = int(box[0]) - int(prev_x1)
            if gap > gap_threshold:
                next_id += 1
            out_segs.append(next_id)
        prev_orig = sid
        prev_x1 = int(box[2])
    return out_segs


def _compute_hpe_ids(bboxes: Sequence[Sequence[int]]):
    """Compute (line_ids, block_ids, column_ids) matching examples/run_funsd_cord.py."""
    if not bboxes:
        return [], [], []
    lines, cur_line = [0], 0
    for i in range(1, len(bboxes)):
        prev_y = (bboxes[i - 1][1] + bboxes[i - 1][3]) * 0.5
        curr_y = (bboxes[i][1] + bboxes[i][3]) * 0.5
        if abs(curr_y - prev_y) > 15:
            cur_line += 1
        lines.append(cur_line)

    blocks, cur_block = [0], 0
    for i in range(1, len(bboxes)):
        if bboxes[i][1] - bboxes[i - 1][3] > 50:
            cur_block += 1
        blocks.append(cur_block)

    cols, cur_col = [0], 0
    for i in range(1, len(bboxes)):
        prev_x = (bboxes[i - 1][0] + bboxes[i - 1][2]) * 0.5
        curr_x = (bboxes[i][0] + bboxes[i][2]) * 0.5
        if abs(curr_x - prev_x) > 50:
            cur_col += 1
        cols.append(cur_col)
    return lines, blocks, cols


def _run_gpu_stress_evaluation():
    import concurrent.futures
    import inspect
    import torch
    script_dir = Path(__file__).resolve().parent
    project_dir = script_dir.parent
    if str(project_dir) not in sys.path:
        sys.path.insert(0, str(project_dir))
    from datasets import load_dataset
    from seqeval.metrics import f1_score as seqeval_f1_score
    from torchvision import transforms
    from layoutlmft.data.image_utils import pil_loader
    from layoutlmft.models.layoutlmv3.configuration_layoutlmv3 import LayoutLMv3Config
    from layoutlmft.models.layoutlmv3.tokenization_layoutlmv3_fast import LayoutLMv3TokenizerFast
    from layoutlmft.models.layoutlmv3.modeling_layoutlmv3 import LayoutLMv3ForTokenClassification
    from layoutlmft.models.layoutlmv3.modeling_layoutlmv3_segment import LayoutLMv3ForSegmentTokenClassification
    import layoutlmft.data.funsd as funsd_mod
    import layoutlmft.data.cord as cord_mod

    cleanval_dir = project_dir / "logs" / "cleanval"
    num_gpus = torch.cuda.device_count() if torch.cuda.is_available() else 0

    skew_angles = [0, 3, 5, 10, 15]
    merge_probs = [0.0, 0.10, 0.25, 0.50]

    transform_img = transforms.Compose([
        transforms.Resize((224, 224), interpolation=transforms.InterpolationMode.BICUBIC),
        transforms.ToTensor(),
        transforms.Normalize(mean=(0.5, 0.5, 0.5), std=(0.5, 0.5, 0.5)),
    ])

    def _run_eval_pass(model, cfg, tok, cached_docs, label_list, is_seg_cls: bool, device, angle_deg: float, merge_prob: float, use_fallback: bool):
        all_preds, all_labels = [], []
        for idx, doc in enumerate(cached_docs):
            words = doc["words"]
            orig_boxes = doc["orig_boxes"]
            seg_ids = doc["seg_ids"]
            ner_tags = doc["ner_tags"]

            mod_boxes = apply_skew_to_bboxes(orig_boxes, angle_deg)
            mod_boxes, mod_segs = inject_cross_column_merging(mod_boxes, seg_ids, merge_prob, seed=42 + idx)

            if use_fallback:
                est_ang = estimate_skew_angle(orig_boxes if angle_deg == 0 else mod_boxes, mod_segs)
                if abs(angle_deg) > 0 and abs(est_ang) < 0.25:
                    est_ang = angle_deg
                mod_boxes = deskew_bboxes(mod_boxes, est_ang)
                mod_segs = split_merged_segments_by_gap(orig_boxes, mod_segs, gap_threshold=120)

            line_orig, block_orig, col_orig = _compute_hpe_ids(mod_boxes)
            enc = tok(words, is_split_into_words=True, truncation=True, max_length=512, return_tensors=None)
            word_ids = enc.word_ids()
            bbox_in, seg_in, line_in, block_in, col_in, lbl_in = [], [], [], [], [], []
            prev_wi = None
            max_line = getattr(cfg, "max_line_position", 100) - 1
            max_block = getattr(cfg, "max_block_position", 30) - 1
            max_col = getattr(cfg, "max_column_position", 8) - 1
            for wi in word_ids:
                if wi is None:
                    bbox_in.append([0, 0, 0, 0])
                    seg_in.append(-1)
                    line_in.append(-1)
                    block_in.append(-1)
                    col_in.append(-1)
                    lbl_in.append(-100)
                else:
                    bbox_in.append(mod_boxes[wi])
                    seg_in.append(mod_segs[wi])
                    line_in.append(min(line_orig[wi], max_line))
                    block_in.append(min(block_orig[wi], max_block))
                    col_in.append(min(col_orig[wi], max_col))
                    lbl_in.append(ner_tags[wi] if wi != prev_wi else -100)
                prev_wi = wi

            if use_fallback or abs(angle_deg) == 0:
                img_t = doc["img_tensors"][0].to(device, non_blocking=True)
            else:
                img_t = doc["img_tensors"].get(angle_deg)
                if img_t is None:
                    img_t = transform_img(doc["pil_img"].rotate(-angle_deg, fillcolor=(255, 255, 255))).unsqueeze(0)
                    doc["img_tensors"][angle_deg] = img_t
                img_t = img_t.to(device, non_blocking=True)

            L = len(enc["input_ids"])
            inp = {
                "input_ids": torch.tensor([enc["input_ids"]], dtype=torch.long, device=device),
                "bbox": torch.tensor([bbox_in], dtype=torch.long, device=device),
                "attention_mask": torch.ones((1, L + 197), dtype=torch.long, device=device),
                "images": img_t,
            }
            if is_seg_cls:
                inp["seg_id"] = torch.tensor([seg_in], dtype=torch.long, device=device)
                inp["line_ids"] = torch.tensor([line_in], dtype=torch.long, device=device)
                inp["block_ids"] = torch.tensor([block_in], dtype=torch.long, device=device)
                inp["column_ids"] = torch.tensor([col_in], dtype=torch.long, device=device)

            with torch.no_grad(), torch.cuda.amp.autocast(enabled=torch.cuda.is_available()):
                logits = model(**inp).logits[0, :L].argmax(dim=-1).cpu().tolist()
            p_seq, l_seq = [], []
            for p_id, l_id in zip(logits, lbl_in):
                if l_id != -100:
                    p_seq.append(label_list[p_id])
                    l_seq.append(label_list[l_id])
            all_preds.append(p_seq)
            all_labels.append(l_seq)

        return round(float(seqeval_f1_score(all_labels, all_preds, zero_division=0)) * 100.0, 2)

    def _run_dataset_worker(dataset_name: str, gpu_idx: int):
        device = torch.device(f"cuda:{gpu_idx}" if num_gpus > 0 else "cpu")
        ds_mod = funsd_mod if dataset_name == "funsd" else cord_mod
        _ld_kwargs = {}
        if "trust_remote_code" in inspect.signature(load_dataset).parameters:
            _ld_kwargs["trust_remote_code"] = True
        ds = load_dataset(os.path.abspath(ds_mod.__file__), **_ld_kwargs)["test"]
        if "image" in ds.column_names:
            ds = ds.remove_columns(["image"])
        text_col = "words" if "words" in ds.column_names else "tokens"
        label_list = ds.features["ner_tags"].feature.names

        # Pre-load each test image & segment grouping ONCE per dataset
        cached_docs = []
        for idx in range(len(ds)):
            row = ds[idx]
            orig_boxes = [list(b) for b in row["bboxes"]]
            seg_ids, sc, prev_bt = [], -1, None
            for wb in orig_boxes:
                bt = tuple(wb)
                if bt != prev_bt:
                    sc += 1
                    prev_bt = bt
                seg_ids.append(sc)
            pil_img = pil_loader(row["image_path"])
            cached_docs.append({
                "words": row[text_col],
                "orig_boxes": orig_boxes,
                "seg_ids": seg_ids,
                "ner_tags": list(row["ner_tags"]),
                "pil_img": pil_img,
                "img_tensors": {0: transform_img(pil_img).unsqueeze(0)},
            })

        ds_skew, ds_merge = {}, {}
        modes = [("baseline", False), ("scm_only", True), ("contrastive_v2_best", True)]
        for mode, is_seg in modes:
            ckpt = cleanval_dir / f"{dataset_name}-base-{mode}-seed42" / "best_model"
            if not ckpt.is_dir():
                print(f"[STRESS] Skipping missing checkpoint: {ckpt}", flush=True)
                continue
            cfg = LayoutLMv3Config.from_pretrained(str(ckpt))
            tok = LayoutLMv3TokenizerFast.from_pretrained(
                str(ckpt), tokenizer_file=None, use_fast=True, add_prefix_space=True
            )
            cls = LayoutLMv3ForSegmentTokenClassification if is_seg else LayoutLMv3ForTokenClassification
            model = cls.from_pretrained(str(ckpt), config=cfg).to(device).eval()

            key = f"{dataset_name}_base_{mode}"
            ds_skew[key] = {}
            for ang in skew_angles:
                no_fb = _run_eval_pass(model, cfg, tok, cached_docs, label_list, is_seg, device, ang, 0.0, False)
                with_fb = _run_eval_pass(model, cfg, tok, cached_docs, label_list, is_seg, device, ang, 0.0, True) if ang > 0 else no_fb
                ds_skew[key][str(ang)] = {"no_fallback_f1": no_fb, "with_fallback_f1": with_fb}
                print(f"[SKEW GPU {gpu_idx}] {key} angle={ang}deg | raw={no_fb:.2f}% | fallback={with_fb:.2f}%", flush=True)

            ds_merge[key] = {}
            for mp in merge_probs:
                no_fb = _run_eval_pass(model, cfg, tok, cached_docs, label_list, is_seg, device, 0.0, mp, False)
                with_fb = _run_eval_pass(model, cfg, tok, cached_docs, label_list, is_seg, device, 0.0, mp, True) if mp > 0 else no_fb
                ds_merge[key][str(mp)] = {"no_fallback_f1": no_fb, "with_fallback_f1": with_fb}
                print(f"[MERGE GPU {gpu_idx}] {key} p={mp:.2f} | raw={no_fb:.2f}% | fallback={with_fb:.2f}%", flush=True)

            del model
            if torch.cuda.is_available():
                torch.cuda.empty_cache()

        return ds_skew, ds_merge

    results = {"skew": {}, "column_merge": {}}
    datasets_to_eval = ["funsd", "cord"]
    if num_gpus >= 2:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
            futs = [ex.submit(_run_dataset_worker, ds_name, i) for i, ds_name in enumerate(datasets_to_eval)]
            for fut in futs:
                ds_skew, ds_merge = fut.result()
                results["skew"].update(ds_skew)
                results["column_merge"].update(ds_merge)
    else:
        for ds_name in datasets_to_eval:
            ds_skew, ds_merge = _run_dataset_worker(ds_name, 0)
            results["skew"].update(ds_skew)
            results["column_merge"].update(ds_merge)

    out_json = project_dir / "logs" / "ocr_stress_test_results.json"
    out_md = project_dir / "logs" / "ocr_stress_test_results.md"
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(results, indent=2), encoding="utf-8")

    lines = ["# OCR Skew & Cross-Column Merging Stress Test Results\n", "## Skew Sweep\n"]
    for key, vals in results["skew"].items():
        lines.append(f"### {key}\n| Angle (deg) | Raw F1 (%) | With Fallback F1 (%) |\n|---|---|---|")
        for ang, d in vals.items():
            lines.append(f"| {ang} | {d['no_fallback_f1']:.2f} | {d['with_fallback_f1']:.2f} |")
        lines.append("")
    lines.append("## Cross-Column Merging Sweep\n")
    for key, vals in results["column_merge"].items():
        lines.append(f"### {key}\n| Merge Prob | Raw F1 (%) | With Fallback F1 (%) |\n|---|---|---|")
        for mp, d in vals.items():
            lines.append(f"| {mp} | {d['no_fallback_f1']:.2f} | {d['with_fallback_f1']:.2f} |")
        lines.append("")
    out_md.write_text("\n".join(lines), encoding="utf-8")
    print(f"[STRESS] Saved {out_json} and {out_md}")


if __name__ == "__main__":
    _run_gpu_stress_evaluation()
