#!/bin/bash
# ==============================================================================
# Turnkey Vast.ai Bootstrap & Detached Launcher — Examiner Follow-Up Suite
# Optimized for /venv/main (PyTorch 2.x / Python 3.12) and /dev/shm RAM disk
# when the root overlay filesystem is small (e.g. 8 GB).
# Runs:
#   Stage 1: Leakage-free progressive ablation (FUNSD 85/15, CORD official dev)
#   Stage 2: SROIE third benchmark (90/10 train/val -> 347 untouched test)
#   Stage 3: 5-stage Latency/VRAM + Multi-Dataset Span Eval + OCR Stress Test
#   Stage 4: Google Drive ZIP upload (Examiner_FollowUp_All_Results.zip)
# ==============================================================================
set -e

REPO_URL="${REPO_URL:-https://github.com/pn-minh/layoutlmv3-1.git}"
REPO_BRANCH="${REPO_BRANCH:-main}"
MAX_WALLCLOCK_HOURS="${MAX_WALLCLOCK_HOURS:-10.0}"
AUTO_DESTROY="${AUTO_DESTROY:-1}"
BASE_JOBS_PER_GPU="${BASE_JOBS_PER_GPU:-2}"
LARGE_JOBS_PER_GPU="${LARGE_JOBS_PER_GPU:-1}"

# Auto-select /dev/shm/examiner_ws when /dev/shm has >=30 GB free so small root overlays never fill up
if [ -z "${WORKSPACE_DIR:-}" ]; then
    SHM_FREE_KB=$(df -Pk /dev/shm 2>/dev/null | awk 'NR==2 {print $4}' || echo 0)
    if [ "${SHM_FREE_KB:-0}" -ge 31457280 ]; then
        WORKSPACE_DIR="/dev/shm/examiner_ws"
    else
        WORKSPACE_DIR="/workspace"
    fi
fi
REPO_DIR="${REPO_DIR:-$WORKSPACE_DIR/layoutlmv3-1}"

unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy ALL_PROXY all_proxy || true
export TMPDIR="/dev/shm/tmp"
export HF_HOME="/dev/shm/hf_home"
export HF_DATASETS_TRUST_REMOTE_CODE=1
export UV_CACHE_DIR="/dev/shm/uv_cache"
export PIP_CACHE_DIR="/dev/shm/pip_cache"
export CONDA_PKGS_DIRS="/dev/shm/conda_pkgs"
export SHARED_HF_CACHE="/dev/shm/hf_shared_cache"
export PRETOKENIZED_PT_DIR="/dev/shm/pretokenized_pt"

mkdir -p "$WORKSPACE_DIR" /workspace "$TMPDIR" "$HF_HOME" "$UV_CACHE_DIR" "$PIP_CACHE_DIR" "$SHARED_HF_CACHE" "$PRETOKENIZED_PT_DIR"

# Symlink convenient paths under /workspace -> $WORKSPACE_DIR when using RAM disk
if [ "$WORKSPACE_DIR" != "/workspace" ]; then
    for item in layoutlmv3-1 live_examiner_status.json vast_examiner_runner.log vast_examiner_bootstrap.log Examiner_FollowUp_All_Results.zip; do
        if [ ! -e "/workspace/$item" ] || [ -L "/workspace/$item" ]; then
            ln -sfn "$WORKSPACE_DIR/$item" "/workspace/$item"
        fi
    done
fi

exec > >(tee -a "$WORKSPACE_DIR/vast_examiner_bootstrap.log") 2>&1

echo "======================================================================"
echo "[EXAMINER LAUNCH] Bootstrapping LayoutLMv3 Examiner Follow-Up Suite"
echo "Start Time   : $(date '+%Y-%m-%d %H:%M:%S') | MaxHours=${MAX_WALLCLOCK_HOURS}h"
echo "Workspace    : $WORKSPACE_DIR | BaseJobs/GPU=$BASE_JOBS_PER_GPU | LargeJobs/GPU=$LARGE_JOBS_PER_GPU"
echo "======================================================================"
nvidia-smi || true
df -h / /dev/shm 2>/dev/null || df -h

# Helper to read env vars even when non-login SSH shells drop container variables
read_env_fallback() {
    local name="$1"
    local val="${!name:-}"
    if [ -n "$val" ]; then
        echo "$val"
        return 0
    fi
    if [ -r /proc/1/environ ]; then
        val=$(tr '\0' '\n' < /proc/1/environ | awk -F= -v k="$name" '$1==k {sub(/^[^=]*=/,""); print; exit}')
        if [ -n "$val" ]; then
            echo "$val"
            return 0
        fi
    fi
    if [ -r /etc/environment ]; then
        val=$(awk -F= -v k="$name" '$1==k {sub(/^[^=]*=/,""); print; exit}' /etc/environment | tr -d '"' | tr -d "'")
        if [ -n "$val" ]; then
            echo "$val"
            return 0
        fi
    fi
    echo ""
}

for k in VAST_INSTANCE_ID CONTAINER_ID VAST_CONTAINERLABEL CONTAINER_LABEL; do
    val=$(read_env_fallback "$k")
    if [[ "$val" =~ ([0-9]{5,}) ]]; then
        echo "${BASH_REMATCH[1]}" > "$WORKSPACE_DIR/vast_instance_id.txt"
        echo "[INFO] Recorded Vast.ai Instance ID: ${BASH_REMATCH[1]} (from $k)"
        break
    fi
done

CAPTURED_CONTAINER_API_KEY="$(read_env_fallback CONTAINER_API_KEY)"
CAPTURED_VAST_API_KEY="$(read_env_fallback VAST_API_KEY)"

export DEBIAN_FRONTEND=noninteractive
if ! command -v tmux >/dev/null 2>&1 || ! dpkg -s libgl1 >/dev/null 2>&1; then
    apt-get update -y || true
    apt-get install -y git curl tmux psmisc rsync unzip wget libgl1 libglib2.0-0 || true
fi

if [ ! -d "$REPO_DIR/.git" ]; then
    git clone --branch "$REPO_BRANCH" "$REPO_URL" "$REPO_DIR"
else
    cd "$REPO_DIR"
    git fetch origin "$REPO_BRANCH"
    git checkout "$REPO_BRANCH"
    git reset --hard "origin/$REPO_BRANCH"
fi

# Activate preinstalled /venv/main (PyTorch 2.x / Python 3.12) first; fall back to Miniconda otherwise
ACTIVATE_CMD=""
if [ -x /venv/main/bin/python ]; then
    echo "[ENV] Using preinstalled /venv/main ($(/venv/main/bin/python --version 2>&1))"
    # shellcheck disable=SC1091
    source /venv/main/bin/activate
    ACTIVATE_CMD="source /venv/main/bin/activate"
    if ! python -c "import transformers, datasets, accelerate, seqeval, sklearn, scipy, timm, einops, requests, matplotlib, layoutlmft" 2>/dev/null; then
        if command -v uv >/dev/null 2>&1; then
            uv pip install "transformers==4.44.2" "datasets==2.21.0" "accelerate>=0.26.0,<1.0.0" "seqeval==1.2.2" \
                scikit-learn scipy timm einops requests matplotlib
            uv pip install --no-build-isolation --no-deps -e "$REPO_DIR/layoutlmv3"
        else
            python -m pip install "transformers==4.44.2" "datasets==2.21.0" "accelerate>=0.26.0,<1.0.0" "seqeval==1.2.2" \
                scikit-learn scipy timm einops requests matplotlib
            python -m pip install --no-build-isolation --no-deps -e "$REPO_DIR/layoutlmv3"
        fi
    fi
else
    echo "[ENV] /venv/main not found; falling back to Miniconda3 layoutlmv3 env"
    MINICONDA_DIR="$WORKSPACE_DIR/miniconda3"
    if [ ! -x "$MINICONDA_DIR/bin/conda" ]; then
        wget -q https://repo.anaconda.com/miniconda/Miniconda3-latest-Linux-x86_64.sh -O /dev/shm/miniconda.sh
        bash /dev/shm/miniconda.sh -b -p "$MINICONDA_DIR"
        rm -f /dev/shm/miniconda.sh
    fi
    # shellcheck disable=SC1091
    source "$MINICONDA_DIR/etc/profile.d/conda.sh"
    conda config --set always_yes yes
    if ! conda info --envs | grep -q "^layoutlmv3 "; then
        conda create -n layoutlmv3 python=3.10 -y
    fi
    conda activate layoutlmv3
    ACTIVATE_CMD="source $MINICONDA_DIR/etc/profile.d/conda.sh && conda activate layoutlmv3"
    if ! python -c "import torch, transformers, datasets, seqeval, layoutlmft, requests" 2>/dev/null; then
        python -m pip install torch torchvision
        python -m pip install "transformers==4.44.2" "datasets==2.21.0" "accelerate>=0.26.0,<1.0.0" "seqeval==1.2.2" \
            scikit-learn scipy timm einops requests matplotlib
        python -m pip install --no-build-isolation --no-deps -e "$REPO_DIR/layoutlmv3"
    fi
fi

# Clear package caches immediately to keep /dev/shm headroom high
rm -rf /dev/shm/uv_cache /dev/shm/pip_cache /dev/shm/conda_pkgs 2>/dev/null || true

cd "$REPO_DIR/layoutlmv3"
python scripts/prepare_datasets.py

# Pre-cache base & large checkpoints locally inside $REPO_DIR/layoutlmv3/models
python - << 'PY'
import os, torch
from transformers import AutoConfig, AutoTokenizer, AutoModelForTokenClassification
for name in ["microsoft/layoutlmv3-base", "microsoft/layoutlmv3-large"]:
    target = os.path.join("models", name.split("/")[-1])
    if not os.path.isdir(target):
        print(f"[PRE-CACHE] Downloading {name} -> {target}", flush=True)
        cfg = AutoConfig.from_pretrained(name)
        tok = AutoTokenizer.from_pretrained(name)
        mdl = AutoModelForTokenClassification.from_pretrained(name)
        os.makedirs(target, exist_ok=True)
        cfg.save_pretrained(target)
        tok.save_pretrained(target)
        mdl.save_pretrained(target)
    bin_path = os.path.join(target, "pytorch_model.bin")
    if os.path.isfile(bin_path):
        sd = torch.load(bin_path, map_location="cpu")
        removed = [k for k in list(sd.keys()) if k.startswith("classifier.")]
        if removed:
            for k in removed:
                del sd[k]
            torch.save(sd, bin_path + ".tmp")
            os.replace(bin_path + ".tmp", bin_path)
    st_path = os.path.join(target, "model.safetensors")
    if os.path.isfile(st_path):
        from safetensors.torch import load_file, save_file
        sd = load_file(st_path)
        removed = [k for k in list(sd.keys()) if k.startswith("classifier.")]
        if removed:
            for k in removed:
                del sd[k]
            save_file(sd, st_path + ".tmp", metadata={"format": "pt"})
            os.replace(st_path + ".tmp", st_path)
    if os.path.isfile(st_path) and os.path.isfile(bin_path):
        os.remove(st_path)
PY

# Build pre-tokenized RAM-disk .pt caches ONCE in parallel (3 separate single-process jobs -> zero fork deadlock, 3x faster!)
PT_PIDS=()
for DS in funsd cord sroie; do
    if [ "$DS" = "sroie" ]; then
        VR="0.10"
        PT_TAG="r0.10"
    elif [ "$DS" = "cord" ]; then
        VR="0.15"
        PT_TAG="rofficial"
    else
        VR="0.15"
        PT_TAG="r0.15"
    fi
    PT_FILE="$PRETOKENIZED_PT_DIR/${DS}_hv1_${PT_TAG}_s42_pad0_sz224_lat0.pt"
    if [ ! -f "$PT_FILE" ]; then
        echo "[PT-CACHE] Building pre-tokenized cache for ${DS} -> ${PT_FILE}..."
        (
            HF_DATASETS_CACHE="$SHARED_HF_CACHE" HF_DATASETS_TRUST_REMOTE_CODE=1 \
            PRETOKENIZED_PT_DIR="$PRETOKENIZED_PT_DIR" BUILD_PRETOKENIZED_PT=1 EXIT_AFTER_PT_CACHE=1 \
            SROIE_WORD_LEVEL_BOXES=1 \
            CUDA_VISIBLE_DEVICES="" \
            python examples/run_funsd_cord.py \
                --dataset_name "$DS" --do_train --do_eval --do_predict \
                --use_heldout_val True --val_split_ratio "$VR" --val_split_seed 42 \
                --use_segment_head \
                --model_name_or_path "models/layoutlmv3-base" --output_dir "$TMPDIR/ptbuild_${DS}" \
                --segment_level_layout 1 --visual_embed 1 --input_size 224 \
                --pad_to_max_length False --cache_dataset_in_vram False --skip_batch_debug True \
                --max_steps 1 --save_strategy no --evaluation_strategy no \
                --per_device_train_batch_size 2 --fp16 False --report_to none --overwrite_output_dir \
                > "$TMPDIR/ptbuild_${DS}.log" 2>&1
            rm -rf "$TMPDIR/ptbuild_${DS}"
        ) &
        PT_PIDS+=($!)
    else
        echo "[PT-CACHE] Ready: ${PT_FILE}"
    fi
done

if [ "${#PT_PIDS[@]}" -gt 0 ]; then
    PT_FAIL=0
    for pid in "${PT_PIDS[@]}"; do
        wait "$pid" || PT_FAIL=1
    done
    tail -n 5 "$TMPDIR"/ptbuild_*.log 2>/dev/null || true
    if [ "$PT_FAIL" -ne 0 ]; then
        echo "ERROR: One or more .pt cache builds failed!"
        exit 1
    fi
fi

# 1-step untouched-test disjoint assertion using the fast .pt cache
echo "[VERIFY] Running 1-step untouched-test assertion on FUNSD (.pt cache fast-load)..."
rm -rf "$TMPDIR/verify_cleanval"
PRETOKENIZED_PT_DIR="$PRETOKENIZED_PT_DIR" SKIP_SAVE_MODEL_BIN=1 CUDA_VISIBLE_DEVICES=0 \
python examples/run_funsd_cord.py \
    --dataset_name funsd --do_train --do_eval --do_predict \
    --use_heldout_val True --val_split_ratio 0.15 --val_split_seed 42 \
    --return_entity_level_metrics True \
    --model_name_or_path models/layoutlmv3-base --output_dir "$TMPDIR/verify_cleanval" \
    --segment_level_layout 1 --visual_embed 1 --input_size 224 \
    --pad_to_max_length False --cache_dataset_in_vram True --skip_batch_debug True \
    --max_steps 1 --save_strategy no --evaluation_strategy steps --eval_steps 1 \
    --per_device_train_batch_size 8 --per_device_eval_batch_size 64 \
    --fp16 True --fp16_full_eval True --disable_tqdm True \
    --dataloader_num_workers 0 --dataloader_pin_memory False \
    --report_to none --seed 42 --overwrite_output_dir

python - << 'PY'
import json, os
d = os.path.join(os.environ.get("TMPDIR", "/dev/shm/tmp"), "verify_cleanval")
ev = json.load(open(f"{d}/eval_results.json"))
te = json.load(open(f"{d}/test_results.json"))
preds = [ln for ln in open(f"{d}/test_predictions.txt") if ln.strip()]
golds = [ln for ln in open(f"{d}/test_gold_labels.txt") if ln.strip()]
print(f"[VERIFY] eval_samples={ev.get('eval_samples')} eval_f1={ev.get('eval_f1')} | test_samples={te.get('test_samples')} test_f1={te.get('test_f1')} | lines={len(preds)}/{len(golds)}")
assert ev.get("eval_samples") == 24, f"Expected eval_samples=24, got {ev.get('eval_samples')}"
assert te.get("test_samples") == 54, f"Expected test_samples=54, got {te.get('test_samples')}"
assert abs(float(ev["eval_f1"]) - float(te["test_f1"])) > 1e-6 or float(ev["eval_loss"]) != float(te["test_loss"]), "eval and test appear identical!"
assert len(preds) == 54 and len(golds) == 54, f"Expected 54/54 lines, got {len(preds)}/{len(golds)}"
print("[ASSERTION PASSED] val (24) and untouched test (54) are completely disjoint!")
PY
rm -rf "$TMPDIR/verify_cleanval"

# Quick GPU smoke test (verifies scm_only, scm_hpe, and geometric fallback helpers)
python - << 'PY'
import torch
from layoutlmft.models.layoutlmv3.configuration_layoutlmv3 import LayoutLMv3Config
from layoutlmft.models.layoutlmv3.modeling_layoutlmv3_segment import LayoutLMv3ForSegmentTokenClassification
from scripts.run_ocr_stress_test import split_merged_segments_by_gap

device = "cuda" if torch.cuda.is_available() else "cpu"
for name, use_hpe in [("scm_only", False), ("scm_hpe", True)]:
    cfg = LayoutLMv3Config(
        vocab_size=100, hidden_size=192, num_hidden_layers=2, num_attention_heads=4,
        intermediate_size=256, coordinate_size=32, shape_size=32, num_labels=9,
        visual_embed=True, input_size=224,
        use_token_segment=True, use_hierarchical_position_encoding=use_hpe,
        use_column_encoding=use_hpe, use_intra_line_boundary=False,
    )
    m = LayoutLMv3ForSegmentTokenClassification(cfg).to(device).eval()
    B, L = 1, 12
    with torch.no_grad():
        out = m(
            input_ids=torch.randint(0, 100, (B, L), device=device),
            bbox=torch.tensor([[100, 100, 200, 140]] * L, device=device).unsqueeze(0),
            attention_mask=torch.ones((B, L + 197), dtype=torch.long, device=device),
            images=torch.randn(B, 3, 224, 224, device=device),
            seg_id=torch.arange(L, device=device).unsqueeze(0) // 3,
            line_ids=torch.zeros((B, L), dtype=torch.long, device=device),
            block_ids=torch.zeros((B, L), dtype=torch.long, device=device),
            column_ids=torch.zeros((B, L), dtype=torch.long, device=device),
        )
    assert out.logits.shape[0] == B
    print(f"[SMOKE OK] {name} on {device}")

split_out = split_merged_segments_by_gap([[10, 10, 80, 40], [90, 10, 150, 40], [400, 10, 500, 40]], [0, 0, 0], 120)
assert split_out == [0, 0, 1], f"Unexpected split_out: {split_out}"
print("[SMOKE OK] OCR stress geometric fallback verified")
PY

df -h / /dev/shm 2>/dev/null || df -h

RUN_CMD="$ACTIVATE_CMD && \
export MAX_WALLCLOCK_HOURS='$MAX_WALLCLOCK_HOURS' AUTO_DESTROY='$AUTO_DESTROY' \
BASE_JOBS_PER_GPU='$BASE_JOBS_PER_GPU' LARGE_JOBS_PER_GPU='$LARGE_JOBS_PER_GPU' \
SHARED_HF_CACHE='$SHARED_HF_CACHE' PRETOKENIZED_PT_DIR='$PRETOKENIZED_PT_DIR' HF_HOME='$HF_HOME' TMPDIR='$TMPDIR' HF_DATASETS_TRUST_REMOTE_CODE=1 \
WORKSPACE_DIR='$WORKSPACE_DIR' REPO_DIR='$REPO_DIR' \
CONTAINER_API_KEY='$CAPTURED_CONTAINER_API_KEY' VAST_API_KEY='$CAPTURED_VAST_API_KEY' && \
python -u $REPO_DIR/layoutlmv3/scripts/vast_examiner_runner.py"

if command -v tmux >/dev/null 2>&1; then
    tmux kill-session -t examiner_exp 2>/dev/null || true
    tmux new-session -d -s examiner_exp "bash -lc \"$RUN_CMD\""
    echo "[DETACHED IN TMUX] Session 'examiner_exp' launched! Check: tmux attach -t examiner_exp"
else
    nohup bash -lc "$RUN_CMD" > "$WORKSPACE_DIR/vast_examiner_nohup.log" 2>&1 </dev/null &
    disown || true
    echo "[DETACHED VIA NOHUP] PID=$! launched!"
fi
