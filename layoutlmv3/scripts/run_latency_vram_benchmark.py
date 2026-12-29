#!/usr/bin/env python3
"""
Automated 5-Stage Computational Overhead, Inference Latency (ms/doc), and Peak VRAM Benchmark
for Vanilla LayoutLMv3 vs. Progressive Ablations (Base & Large):
  baseline -> scm_only -> scm_hpe -> full_3module -> full_4module
Separates inference-active parameters from training-only auxiliary parameters.
Outputs: logs/latency_vram_benchmark.json
"""
import os
import sys
import time
import json
import torch

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_DIR = os.path.dirname(SCRIPT_DIR)
sys.path.insert(0, PROJECT_DIR)

from transformers import AutoConfig
from layoutlmft.models.layoutlmv3.modeling_layoutlmv3 import LayoutLMv3ForTokenClassification
from layoutlmft.models.layoutlmv3.modeling_layoutlmv3_segment import LayoutLMv3ForSegmentTokenClassification

TRAINING_ONLY_PREFIXES = (
    "boundary_classifier.",
    "contrastive_text_proj.",
    "contrastive_img_proj.",
    "geo_head.",
    "geo_line_classifier.",
    "geo_block_classifier.",
    "semi_head.",
)


def _count_active_infer_params(model) -> int:
    total = 0
    for name, p in model.named_parameters():
        if name.startswith(TRAINING_ONLY_PREFIXES):
            continue
        total += p.numel()
    return total


def _mode_flags(mode: str):
    if mode == "baseline":
        return False, False, False, False, False
    elif mode == "scm_only":
        return True, True, False, False, False
    elif mode == "scm_hpe":
        return True, True, True, False, False
    elif mode == "full_3module":
        return True, True, True, True, False
    elif mode == "full_4module":
        return True, True, True, True, True
    raise ValueError(f"Unknown mode: {mode}")


def benchmark_config(variant: str, mode: str, num_warmup: int = 10, num_iters: int = 50):
    device = torch.device("cuda:0" if torch.cuda.is_available() else "cpu")
    model_path = f"models/layoutlmv3-{variant}"
    if not os.path.isdir(model_path):
        model_path = f"microsoft/layoutlmv3-{variant}"

    use_seg_cls, use_scm, use_hpe, use_bound, use_cont = _mode_flags(mode)
    config = AutoConfig.from_pretrained(
        model_path,
        num_labels=7,
        input_size=224,
        use_hierarchical_position_encoding=use_hpe,
        max_line_position=100,
        max_block_position=30,
        use_column_encoding=use_hpe,
        max_column_position=8,
        use_intra_line_boundary=use_bound,
        lambda_bound_init=0.1 if use_bound else 0.0,
        use_token_segment=use_scm,
        use_contrastive_loss=use_cont,
        lambda_contrastive_init=0.03 if use_cont else 0.0,
        contrastive_proj_dim=128,
        contrastive_temperature=0.10,
        contrastive_use_mlp=use_cont,
        contrastive_use_ioa=use_cont,
        contrastive_sup_weight=1.00 if use_cont else 0.0,
    )

    model_cls = LayoutLMv3ForSegmentTokenClassification if use_seg_cls else LayoutLMv3ForTokenClassification
    model = model_cls.from_pretrained(model_path, config=config, ignore_mismatched_sizes=True).to(device)

    total_params = sum(p.numel() for p in model.parameters())
    trainable_params = sum(p.numel() for p in model.parameters() if p.requires_grad)
    active_infer_params = _count_active_infer_params(model) if use_seg_cls else total_params

    B, L = 1, 256
    IMAGE_LEN = 197
    input_ids = torch.randint(0, 1000, (B, L), device=device)
    bbox = torch.zeros((B, L, 4), dtype=torch.long, device=device)
    bbox[:, :, 2] = 200
    bbox[:, :, 3] = 200
    attention_mask = torch.ones((B, L + IMAGE_LEN), dtype=torch.long, device=device)
    images = torch.randn((B, 3, 224, 224), device=device)
    labels = torch.cat(
        [
            torch.randint(0, 7, (B, L), dtype=torch.long, device=device),
            torch.full((B, IMAGE_LEN), -100, dtype=torch.long, device=device),
        ],
        dim=1,
    )

    extra_kwargs = {}
    if use_seg_cls:
        extra_kwargs["seg_id"] = torch.arange(L, device=device).unsqueeze(0) // 4
        extra_kwargs["line_ids"] = torch.arange(L, device=device).unsqueeze(0) // 4
        extra_kwargs["block_ids"] = torch.arange(L, device=device).unsqueeze(0) // 16
        extra_kwargs["column_ids"] = torch.zeros((B, L), dtype=torch.long, device=device)
        extra_kwargs["entity_ids"] = torch.arange(L, device=device).unsqueeze(0) // 4

    # 1. Inference Latency & Peak Inference VRAM (Batch Size = 1, FP16)
    model.eval()
    if torch.cuda.is_available():
        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats(device)

    with torch.no_grad(), torch.cuda.amp.autocast(enabled=torch.cuda.is_available()):
        for _ in range(num_warmup):
            _ = model(
                input_ids=input_ids,
                bbox=bbox,
                attention_mask=attention_mask,
                images=images,
                **extra_kwargs,
            )
        if torch.cuda.is_available():
            torch.cuda.synchronize()
        t0 = time.perf_counter()
        for _ in range(num_iters):
            _ = model(
                input_ids=input_ids,
                bbox=bbox,
                attention_mask=attention_mask,
                images=images,
                **extra_kwargs,
            )
        if torch.cuda.is_available():
            torch.cuda.synchronize()
        t1 = time.perf_counter()

    infer_latency_ms = ((t1 - t0) / num_iters) * 1000.0
    infer_vram_gb = (
        torch.cuda.max_memory_allocated(device) / (1024 ** 3) if torch.cuda.is_available() else 0.0
    )

    # 2. Training Step Time & Peak Training VRAM (Batch Size = 8, FP16)
    model.train()
    B_train = 8
    input_ids_tr = input_ids.repeat(B_train, 1)
    bbox_tr = bbox.repeat(B_train, 1, 1)
    att_tr = attention_mask.repeat(B_train, 1)
    img_tr = images.repeat(B_train, 1, 1, 1)
    lbl_tr = labels.repeat(B_train, 1)
    extra_tr = {k: v.repeat(B_train, 1) for k, v in extra_kwargs.items()}

    if torch.cuda.is_available():
        torch.cuda.empty_cache()
        torch.cuda.reset_peak_memory_stats(device)

    for _ in range(5):
        model.zero_grad(set_to_none=True)
        with torch.cuda.amp.autocast(enabled=torch.cuda.is_available()):
            out = model(
                input_ids=input_ids_tr,
                bbox=bbox_tr,
                attention_mask=att_tr,
                images=img_tr,
                labels=lbl_tr,
                **extra_tr,
            )
            loss = out[0] if isinstance(out, tuple) else out.loss
        loss.backward()

    if torch.cuda.is_available():
        torch.cuda.synchronize()
    t2 = time.perf_counter()
    train_iters = 20
    for _ in range(train_iters):
        model.zero_grad(set_to_none=True)
        with torch.cuda.amp.autocast(enabled=torch.cuda.is_available()):
            out = model(
                input_ids=input_ids_tr,
                bbox=bbox_tr,
                attention_mask=att_tr,
                images=img_tr,
                labels=lbl_tr,
                **extra_tr,
            )
            loss = out[0] if isinstance(out, tuple) else out.loss
        loss.backward()
    if torch.cuda.is_available():
        torch.cuda.synchronize()
    t3 = time.perf_counter()

    train_step_ms = ((t3 - t2) / train_iters) * 1000.0
    train_vram_gb = (
        torch.cuda.max_memory_allocated(device) / (1024 ** 3) if torch.cuda.is_available() else 0.0
    )

    del model
    if torch.cuda.is_available():
        torch.cuda.empty_cache()

    return {
        "variant": variant,
        "mode": mode,
        "total_params": int(total_params),
        "total_params_millions": round(total_params / 1e6, 2),
        "active_infer_params": int(active_infer_params),
        "active_infer_params_millions": round(active_infer_params / 1e6, 2),
        "training_only_params_millions": round((total_params - active_infer_params) / 1e6, 2),
        "trainable_params": int(trainable_params),
        "infer_latency_ms_per_doc": round(infer_latency_ms, 2),
        "infer_throughput_docs_per_sec": round(1000.0 / max(infer_latency_ms, 1e-6), 2),
        "infer_peak_vram_gb": round(infer_vram_gb, 3),
        "train_step_ms_bs8": round(train_step_ms, 2),
        "train_peak_vram_gb_bs8": round(train_vram_gb, 3),
    }


def main():
    os.makedirs(os.path.join(PROJECT_DIR, "logs"), exist_ok=True)
    gpu_name = torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU"
    print(f"[BENCHMARK] Running 5-Stage Latency & Peak VRAM Benchmark on {gpu_name}...")
    modes = ["baseline", "scm_only", "scm_hpe", "full_3module", "full_4module"]
    configs = [(v, m) for v in ("base", "large") for m in modes]
    results = {
        "gpu_name": gpu_name,
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "benchmarks": {},
    }
    for variant, mode in configs:
        key = f"{variant}_{mode}"
        print(f"  -> Benchmarking {key}...")
        res = benchmark_config(variant, mode)
        results["benchmarks"][key] = res
        print(
            f"     Total/Active Params: {res['total_params_millions']}M / {res['active_infer_params_millions']}M | "
            f"Infer: {res['infer_latency_ms_per_doc']} ms/doc ({res['infer_peak_vram_gb']} GB) | "
            f"Train (BS=8): {res['train_step_ms_bs8']} ms ({res['train_peak_vram_gb_bs8']} GB)"
        )

    out_path = os.path.join(PROJECT_DIR, "logs", "latency_vram_benchmark.json")
    with open(out_path, "w") as f:
        json.dump(results, f, indent=2)
    print(f"[BENCHMARK] Saved to {out_path}")


if __name__ == "__main__":
    main()
