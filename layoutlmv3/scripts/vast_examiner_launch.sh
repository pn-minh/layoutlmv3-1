#!/bin/bash
# ==============================================================================
# Turnkey Vast.ai Bootstrap & Detached Launcher — Examiner Follow-Up Suite
# Runs:
#   Stage 1: Leakage-free progressive ablation (FUNSD 85/15, CORD official dev)
#   Stage 2: SROIE third benchmark (90/10 train/val -> 347 untouched test)
#   Stage 3: 5-stage Latency/VRAM + Multi-Dataset Span Eval + OCR Stress Test
#   Stage 4: Google Drive ZIP upload (Examiner_FollowUp_All_Results.zip)
# ==============================================================================
set -e

REPO_URL="${REPO_URL:-https://github.com/pn-minh/layoutlmv3-1.git}"
REPO_BRANCH="${REPO_BRANCH:-main}"
WORKSPACE_DIR="${WORKSPACE_DIR:-/workspace}"
REPO_DIR="${REPO_DIR:-$WORKSPACE_DIR/layoutlmv3-1}"
MAX_WALLCLOCK_HOURS="${MAX_WALLCLOCK_HOURS:-10.0}"
AUTO_DESTROY="${AUTO_DESTROY:-1}"
BASE_JOBS_PER_GPU="${BASE_JOBS_PER_GPU:-2}"
LARGE_JOBS_PER_GPU="${LARGE_JOBS_PER_GPU:-1}"

unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy ALL_PROXY all_proxy || true
mkdir -p "$WORKSPACE_DIR"
exec > >(tee -a "$WORKSPACE_DIR/vast_examiner_bootstrap.log") 2>&1

echo "======================================================================"
echo "[EXAMINER LAUNCH] Bootstrapping LayoutLMv3 Examiner Follow-Up Suite"
echo "Start Time: $(date '+%Y-%m-%d %H:%M:%S') | MaxHours=${MAX_WALLCLOCK_HOURS}h"
echo "======================================================================"
nvidia-smi || true

for k in VAST_INSTANCE_ID CONTAINER_ID VAST_CONTAINERLABEL CONTAINER_LABEL; do
    val="${!k:-}"
    if [[ "$val" =~ ([0-9]{5,}) ]]; then
        echo "${BASH_REMATCH[1]}" > "$WORKSPACE_DIR/vast_instance_id.txt"
        break
    fi
done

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

cd "$REPO_DIR"
mkdir -p /dev/shm/hf_home /dev/shm/conda_pkgs /dev/shm/pip_cache
ln -sfn /dev/shm/hf_home "$WORKSPACE_DIR/.hf_home"
export CONDA_PKGS_DIRS="/dev/shm/conda_pkgs"
export PIP_CACHE_DIR="/dev/shm/pip_cache"
export HF_HOME="$WORKSPACE_DIR/.hf_home"

if [ ! -x "$WORKSPACE_DIR/miniconda3/bin/conda" ]; then
    wget -q https://repo.anaconda.com/miniconda/Miniconda3-latest-Linux-x86_64.sh -O /dev/shm/miniconda.sh
    bash /dev/shm/miniconda.sh -b -p "$WORKSPACE_DIR/miniconda3"
    rm -f /dev/shm/miniconda.sh
fi

source "$WORKSPACE_DIR/miniconda3/etc/profile.d/conda.sh"
conda config --set always_yes yes
if ! conda info --envs | grep -q "^layoutlmv3 "; then
    conda create -n layoutlmv3 python=3.7.16 -y
fi
conda activate layoutlmv3

if ! python -c "import torch, detectron2, transformers, datasets, seqeval, layoutlmft, requests" 2>/dev/null; then
    python -m pip install --upgrade "pip<24.1" "setuptools<68.0" "wheel<0.43"
    python -m pip install torch==1.10.0+cu111 torchvision==0.11.1+cu111 -f https://download.pytorch.org/whl/cu111/torch_stable.html
    python -m pip install detectron2 -f https://dl.fbaipublicfiles.com/detectron2/wheels/cu111/torch1.10/index.html
    python -m pip install -r layoutlmv3/requirements.txt
    python -m pip install requests psutil matplotlib scikit-learn
    python -m pip install -e layoutlmv3/
fi

cd "$REPO_DIR/layoutlmv3"
python scripts/prepare_datasets.py

# Pre-cache base & large checkpoints locally
python - << 'PY'
import os, torch
from transformers import AutoConfig, AutoTokenizer, AutoModelForTokenClassification
for name in ["microsoft/layoutlmv3-base", "microsoft/layoutlmv3-large"]:
    target = os.path.join("models", name.split("/")[-1])
    if not os.path.isdir(target):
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
PY

# Pre-warm FUNSD, CORD, and SROIE in shared RAM-disk Arrow cache
export SHARED_HF_CACHE="/dev/shm/hf_shared_cache"
mkdir -p "$SHARED_HF_CACHE"
for DS in funsd cord sroie; do
    if [ ! -f "$SHARED_HF_CACHE/.ready_${DS}" ]; then
        echo "[PRE-WARM] Building shared cache for ${DS}..."
        for SEG_FLAG in "--use_segment_head" ""; do
            HF_DATASETS_CACHE="$SHARED_HF_CACHE" SKIP_SAVE_MODEL_BIN=1 CUDA_VISIBLE_DEVICES=0 \
            python examples/run_funsd_cord.py \
                --dataset_name "$DS" --do_train --do_eval --use_heldout_val True \
                --model_name_or_path "models/layoutlmv3-base" --output_dir "/tmp/prewarm_${DS}" \
                --segment_level_layout 1 --visual_embed 1 --input_size 224 \
                --pad_to_max_length False --cache_dataset_in_vram False --skip_batch_debug True \
                --max_steps 1 --save_strategy no --evaluation_strategy no \
                --per_device_train_batch_size 2 --fp16 True --report_to none --overwrite_output_dir \
                $SEG_FLAG || true
            rm -rf "/tmp/prewarm_${DS}"
        done
        touch "$SHARED_HF_CACHE/.ready_${DS}"
    fi
done

# Quick GPU smoke test (verifies scm_only, scm_hpe, and geometric fallback helpers)
python - << 'PY'
import torch
from layoutlmft.models.layoutlmv3.configuration_layoutlmv3 import LayoutLMv3Config
from layoutlmft.models.layoutlmv3.modeling_layoutlmv3_segment import LayoutLMv3ForSegmentTokenClassification
from scripts.run_ocr_stress_test import apply_skew_to_bboxes, estimate_skew_angle, deskew_bboxes, split_merged_segments_by_gap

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

rm -rf /dev/shm/conda_pkgs /dev/shm/pip_cache 2>/dev/null || true

RUN_CMD="source $WORKSPACE_DIR/miniconda3/etc/profile.d/conda.sh && conda activate layoutlmv3 && \
export MAX_WALLCLOCK_HOURS='$MAX_WALLCLOCK_HOURS' AUTO_DESTROY='$AUTO_DESTROY' \
BASE_JOBS_PER_GPU='$BASE_JOBS_PER_GPU' LARGE_JOBS_PER_GPU='$LARGE_JOBS_PER_GPU' \
SHARED_HF_CACHE='/dev/shm/hf_shared_cache' WORKSPACE_DIR='$WORKSPACE_DIR' REPO_DIR='$REPO_DIR' \
CONTAINER_API_KEY='${CONTAINER_API_KEY:-}' VAST_API_KEY='${VAST_API_KEY:-}' && \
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
