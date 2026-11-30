#!/bin/bash
# ==============================================================================
# PC-Independent Overnight Vast.ai Bootstrap & Detached Launcher
# Target Hardware: 2x NVIDIA CMP 170HX (64GB HBM2e VRAM each) or any 1x/2x CUDA GPU
#
# HOW TO USE (Option A — Zero SSH, PC can turn off immediately):
#   Paste into Vast.ai "On-start Script" box when creating the instance:
#     export SUITE_PROFILE=standard   # standard (~5.5-6.0h) | fast (~3.8-4.2h) | full3 (~6.0-6.8h, 3 seeds ALL 51 cells)
#     export MAX_WALLCLOCK_HOURS=11.0
#     export AUTO_DESTROY=1
#     curl -fsSL https://raw.githubusercontent.com/pn-minh/layoutlmv3-1/main/layoutlmv3/scripts/vast_overnight_launch.sh | bash
#
# HOW TO USE (Option B — One-Shot SSH, then close terminal & turn off PC):
#   bash <(curl -fsSL https://raw.githubusercontent.com/pn-minh/layoutlmv3-1/main/layoutlmv3/scripts/vast_overnight_launch.sh)
# ==============================================================================
set -e

REPO_URL="${REPO_URL:-https://github.com/pn-minh/layoutlmv3-1.git}"
REPO_BRANCH="${REPO_BRANCH:-main}"
WORKSPACE_DIR="${WORKSPACE_DIR:-/workspace}"
REPO_DIR="${REPO_DIR:-$WORKSPACE_DIR/layoutlmv3-1}"
SUITE_PROFILE="${SUITE_PROFILE:-standard}"
MAX_WALLCLOCK_HOURS="${MAX_WALLCLOCK_HOURS:-11.0}"
AUTO_DESTROY="${AUTO_DESTROY:-1}"
BASE_JOBS_PER_GPU="${BASE_JOBS_PER_GPU:-2}"
LARGE_JOBS_PER_GPU="${LARGE_JOBS_PER_GPU:-1}"

# Ensure no dead localhost proxy inherited from shell/SSH environment
unset HTTP_PROXY HTTPS_PROXY http_proxy https_proxy ALL_PROXY all_proxy || true

mkdir -p "$WORKSPACE_DIR"
exec > >(tee -a "$WORKSPACE_DIR/vast_overnight_bootstrap.log") 2>&1

echo "======================================================================"
echo "[OVERNIGHT LAUNCH] Bootstrapping LayoutLMv3 Supervisor Follow-Up Suite"
echo "Start Time   : $(date '+%Y-%m-%d %H:%M:%S')"
echo "Suite Profile: $SUITE_PROFILE | Max Wallclock: ${MAX_WALLCLOCK_HOURS}h | AutoDestroy: $AUTO_DESTROY"
echo "======================================================================"

nvidia-smi || true

# Persist Vast.ai instance ID immediately if present in environment
for k in VAST_INSTANCE_ID CONTAINER_ID VAST_CONTAINERLABEL CONTAINER_LABEL; do
    val="${!k:-}"
    if [[ "$val" =~ ([0-9]{5,}) ]]; then
        echo "${BASH_REMATCH[1]}" > "$WORKSPACE_DIR/vast_instance_id.txt"
        echo "[INFO] Recorded Vast.ai Instance ID: ${BASH_REMATCH[1]} (from $k)"
        break
    fi
done

# 1. Install system dependencies
export DEBIAN_FRONTEND=noninteractive
if ! command -v tmux >/dev/null 2>&1 || ! dpkg -s libgl1 >/dev/null 2>&1; then
    apt-get update -y || true
    apt-get install -y git curl tmux psmisc rsync unzip wget libgl1 libglib2.0-0 || true
fi

# 2. Clone or update repository
if [ ! -d "$REPO_DIR/.git" ]; then
    git clone --branch "$REPO_BRANCH" "$REPO_URL" "$REPO_DIR"
else
    cd "$REPO_DIR"
    git fetch origin "$REPO_BRANCH"
    git checkout "$REPO_BRANCH"
    git reset --hard "origin/$REPO_BRANCH"
fi

cd "$REPO_DIR"

# 3. Install Miniconda3 (Python 3.7.16 + Torch 1.10.0+cu111 + Detectron2) using /dev/shm caches
if [ -L "$WORKSPACE_DIR/miniconda3" ] || [ ! -x "$WORKSPACE_DIR/miniconda3/bin/conda" ]; then
    rm -rf "$WORKSPACE_DIR/miniconda3" /dev/shm/miniconda3
fi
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
conda tos accept --override-channels --channel https://repo.anaconda.com/pkgs/main 2>/dev/null || true
conda tos accept --override-channels --channel https://repo.anaconda.com/pkgs/r 2>/dev/null || true

if ! conda info --envs | grep -q "^layoutlmv3 "; then
    conda create -n layoutlmv3 python=3.7.16 -y
fi
conda activate layoutlmv3

if ! python -c "import torch, detectron2, transformers, datasets, seqeval, layoutlmft, psutil, requests, matplotlib" 2>/dev/null; then
    python -m pip install --upgrade "pip<24.1" "setuptools<68.0" "wheel<0.43"
    python -m pip install torch==1.10.0+cu111 torchvision==0.11.1+cu111 -f https://download.pytorch.org/whl/cu111/torch_stable.html
    python -m pip install detectron2 -f https://dl.fbaipublicfiles.com/detectron2/wheels/cu111/torch1.10/index.html
    python -m pip install -r layoutlmv3/requirements.txt
    python -m pip install requests psutil vastai matplotlib scikit-learn
    python -m pip install -e layoutlmv3/
fi

# 4. Apply HuggingFace compatibility patches for transformers 4.12.5 + datasets on Python 3.7.16
python - << 'PY'
import site, pathlib
site_pkgs = pathlib.Path(site.getsitepackages()[0])

df_path = site_pkgs / "datasets" / "data_files.py"
if df_path.exists():
    txt = df_path.read_text(encoding="utf-8")
    if "import huggingface_hub.hf_api" not in txt:
        df_path.write_text(txt.replace("import huggingface_hub", "import huggingface_hub\nimport huggingface_hub.hf_api"), encoding="utf-8")

tf_fu = site_pkgs / "transformers" / "file_utils.py"
if tf_fu.exists():
    txt = tf_fu.read_text(encoding="utf-8")
    target = 'url_to_download = r.headers["Location"]'
    replacement = 'url_to_download = ("https://huggingface.co" + r.headers["Location"]) if r.headers["Location"].startswith("/") else r.headers["Location"]'
    if target in txt and replacement not in txt:
        tf_fu.write_text(txt.replace(target, replacement), encoding="utf-8")
        print("[PATCH] Patched transformers/file_utils.py for relative redirects.")

req_sess = site_pkgs / "requests" / "sessions.py"
if req_sess.exists():
    txt = req_sess.read_text(encoding="utf-8")
    target = "req = Request(\n            method=method.upper(),"
    replacement = 'if isinstance(url, str) and url.startswith("/"):\n            url = "https://huggingface.co" + url\n        req = Request(\n            method=method.upper(),'
    if target in txt and 'url.startswith("/")' not in txt:
        req_sess.write_text(txt.replace(target, replacement), encoding="utf-8")
        print("[PATCH] Patched requests/sessions.py for relative URL fallback.")
PY

# 5. Download & verify FUNSD and CORD datasets + pre-cache pretrained checkpoints locally
cd "$REPO_DIR/layoutlmv3"
python scripts/prepare_datasets.py

python - << 'PY'
import os, torch, layoutlmft
from transformers import AutoConfig, AutoTokenizer, AutoModelForTokenClassification
for name in ["microsoft/layoutlmv3-base", "microsoft/layoutlmv3-large"]:
    short = name.split("/")[-1]
    target = os.path.join("models", short)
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
PY

# 5b. Pre-warm shared RAM-disk Arrow dataset cache ONCE (with 8 CPU workers) so all 51 cells
# mmap preprocessed FUNSD & CORD datasets in < 1 second instead of re-resizing PNGs every cell!
export SHARED_HF_CACHE="/dev/shm/hf_shared_cache"
mkdir -p "$SHARED_HF_CACHE"
for DS in funsd cord; do
    if [ ! -f "$SHARED_HF_CACHE/.ready_${DS}" ]; then
        echo "[PRE-WARM] Building shared RAM-disk Arrow cache for ${DS} (seg + baseline)..."
        for SEG_FLAG in "--use_segment_head" ""; do
            HF_DATASETS_CACHE="$SHARED_HF_CACHE" \
            SKIP_SAVE_MODEL_BIN=1 \
            TOKENIZERS_PARALLELISM=false \
            WANDB_DISABLED=true \
            CUDA_VISIBLE_DEVICES=0 \
            python examples/run_funsd_cord.py \
                --dataset_name "$DS" \
                --do_train \
                --do_eval \
                --model_name_or_path "models/layoutlmv3-base" \
                --output_dir "/tmp/prewarm_${DS}" \
                --segment_level_layout 1 \
                --visual_embed 1 \
                --input_size 224 \
                --pad_to_max_length False \
                --cache_dataset_in_vram False \
                --skip_batch_debug True \
                --preprocessing_num_workers 8 \
                --max_steps 1 \
                --save_strategy no \
                --evaluation_strategy no \
                --per_device_train_batch_size 2 \
                --fp16 True \
                --report_to none \
                --overwrite_output_dir \
                $SEG_FLAG || true
            rm -rf "/tmp/prewarm_${DS}"
        done
        touch "$SHARED_HF_CACHE/.ready_${DS}"
        echo "[PRE-WARM] Shared cache ready for ${DS}."
    fi
done

# 6. FP16 GPU Smoke Test: verify Vectorized SCM + F.embedding Relative Bias + Contrastive v2 + Diagnostics
python - << 'PY'
import torch
import torch.nn.functional as F
from layoutlmft.models.layoutlmv3.configuration_layoutlmv3 import LayoutLMv3Config
from layoutlmft.models.layoutlmv3.modeling_layoutlmv3_segment import LayoutLMv3ForSegmentTokenClassification
from layoutlmft.metrics.sequence_diagnostics import compute_confusion_and_sequence_metrics

device = "cuda" if torch.cuda.is_available() else "cpu"
id2label = {0: "O", 1: "B-MENU.NM", 2: "I-MENU.NM", 3: "B-MENU.PRICE", 4: "B-TOTAL.TOTAL_PRICE"}
cfg = LayoutLMv3Config(
    vocab_size=100, hidden_size=192, num_hidden_layers=2, num_attention_heads=4,
    intermediate_size=256, coordinate_size=32, shape_size=32, num_labels=len(id2label),
    id2label=id2label, label2id={v: k for k, v in id2label.items()},
    visual_embed=True, input_size=224,
    has_relative_attention_bias=True, has_spatial_attention_bias=True,
    use_token_segment=True, use_hierarchical_position_encoding=True,
    use_column_encoding=True, use_intra_line_boundary=True,
    use_contrastive_loss=True, lambda_contrastive_init=0.02, contrastive_proj_dim=128,
    contrastive_temperature=0.10, contrastive_use_mlp=True, contrastive_use_ioa=True,
    contrastive_sup_weight=0.50, contrastive_warmup_ratio=0.15, contrastive_entity_only=True,
)
model = LayoutLMv3ForSegmentTokenClassification(cfg).to(device)
model.eval()

# Verify vectorized _segment_pool_and_contextualize matches reference per-doc loop exactly
torch.manual_seed(0)
B, L, H = 3, 20, 192
h_test = torch.randn(B, L, H, device=device)
seg_test = torch.tensor([
    [-1, 0, 0, 1, 1, 1, 2, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1],
    [-1, 5, 5, 6, 7, 7, 8,  8,  9,  9, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1],
    [-1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1, -1],
], dtype=torch.long, device=device)
model.segment_context_gate.data.fill_(0.35)
with torch.no_grad():
    out_vec = model._segment_pool_and_contextualize(h_test, seg_test)
    out_ref = h_test.clone()
    for b in range(B):
        ids = seg_test[b]
        valid = ids >= 0
        if valid.sum() == 0:
            continue
        uniq = torch.unique(ids[valid], sorted=True)
        sv = torch.stack([h_test[b, ids == s].mean(dim=0) for s in uniq], dim=0)
        ctx = model.segment_context(sv.unsqueeze(0)).squeeze(0)
        sv_ctx = sv + model.segment_context_gate * (ctx - sv)
        for i, s in enumerate(uniq):
            out_ref[b, ids == s] = sv_ctx[i]
assert torch.allclose(out_vec, out_ref, atol=1e-4), f"Max diff={(out_vec - out_ref).abs().max().item()}"

# Verify F.embedding relative bias matches F.one_hot + nn.Linear exactly
enc = model.layoutlmv3.encoder
idx_1d = torch.randint(0, enc.rel_pos_bins, (2, 16, 16), device=device)
ref_1d = enc.rel_pos_bias(F.one_hot(idx_1d, num_classes=enc.rel_pos_onehot_size).float()).permute(0, 3, 1, 2)
opt_1d = F.embedding(idx_1d, enc.rel_pos_bias.weight.t()).permute(0, 3, 1, 2)
assert torch.allclose(ref_1d, opt_1d, atol=1e-6), "1D relative bias mismatch!"

# Verify Contrastive v2 FP16 forward + backward pass
model.train()
model.set_training_progress(0.5)
B, L = 2, 16
input_ids = torch.randint(0, 100, (B, L), device=device)
bbox = torch.tensor([[100, 100, 300, 150]] * L, device=device).unsqueeze(0).expand(B, L, 4).contiguous()
attention_mask = torch.ones((B, L + 197), dtype=torch.long, device=device)
labels = torch.cat([torch.randint(0, len(id2label), (B, L), device=device), torch.full((B, 197), -100, dtype=torch.long, device=device)], dim=1)
seg_id = torch.arange(L, device=device).unsqueeze(0).expand(B, L)
zeros = torch.zeros((B, L), dtype=torch.long, device=device)
images = torch.randn(B, 3, 224, 224, device=device)

with torch.cuda.amp.autocast(enabled=(device == "cuda")):
    out = model(
        input_ids=input_ids, bbox=bbox, attention_mask=attention_mask, labels=labels,
        seg_id=seg_id, line_ids=zeros, block_ids=zeros, column_ids=zeros, entity_ids=seg_id, images=images,
    )
    loss = out.loss
loss.backward()
assert not torch.isnan(loss) and not torch.isinf(loss), "NaN/Inf loss!"
assert any(p.grad is not None for p in model.contrastive_text_proj.parameters()), "Missing text proj grad!"
assert any(p.grad is not None for p in model.contrastive_img_proj.parameters()), "Missing img proj grad!"

diag = compute_confusion_and_sequence_metrics(
    [["B-MENU.NM", "I-MENU.NM", "B-MENU.PRICE", "O"]],
    [["B-MENU.NM", "I-MENU.NM", "B-TOTAL.TOTAL_PRICE", "O"]],
    label_list=[id2label[i] for i in range(len(id2label))],
    dataset_name="cord",
)
assert diag["confusion_matrices"]["super_category"]["total_tokens"] == 4
print(f"[GPU SMOKE TEST PASSED] Vectorized SCM + F.embedding Bias + Contrastive v2 Loss={loss.item():.4f} on {device}!")
PY

# Clean install caches from /dev/shm so DataLoader & shared dataset cache have maximum shared memory
rm -rf /dev/shm/conda_pkgs /dev/shm/pip_cache 2>/dev/null || true

# 7. Launch autonomous overnight runner completely detached (tmux + nohup fallback)
RUN_CMD="source $WORKSPACE_DIR/miniconda3/etc/profile.d/conda.sh && conda activate layoutlmv3 && \
export SUITE_PROFILE='$SUITE_PROFILE' && \
export MAX_WALLCLOCK_HOURS='$MAX_WALLCLOCK_HOURS' && \
export AUTO_DESTROY='$AUTO_DESTROY' && \
export BASE_JOBS_PER_GPU='$BASE_JOBS_PER_GPU' && \
export LARGE_JOBS_PER_GPU='$LARGE_JOBS_PER_GPU' && \
export SHARED_HF_CACHE='/dev/shm/hf_shared_cache' && \
export WORKSPACE_DIR='$WORKSPACE_DIR' && \
export REPO_DIR='$REPO_DIR' && \
export HF_HOME='$WORKSPACE_DIR/.hf_home' && \
export CONTAINER_API_KEY='${CONTAINER_API_KEY:-}' && \
export VAST_API_KEY='${VAST_API_KEY:-}' && \
python -u $REPO_DIR/layoutlmv3/scripts/vast_overnight_runner.py"

if command -v tmux >/dev/null 2>&1; then
    tmux kill-session -t overnight_exp 2>/dev/null || true
    tmux new-session -d -s overnight_exp "bash -lc \"$RUN_CMD\""
    echo ""
    echo "======================================================================"
    echo "[DETACHED IN TMUX] Session 'overnight_exp' is now running on Vast.ai!"
    echo "  -> You can safely close SSH and TURN OFF YOUR PC right now."
    echo "  -> To check live logs later:  tmux attach -t overnight_exp"
    echo "  -> Or inspect progress file:  cat $WORKSPACE_DIR/live_overnight_status.json"
    echo "  -> All results auto-sync to Google Drive ('Experiments & Logs') & Sheets."
    echo "  -> Instance will auto-destroy once final ZIP upload is verified."
    echo "======================================================================"
else
    nohup bash -lc "$RUN_CMD" > "$WORKSPACE_DIR/vast_overnight_nohup.log" 2>&1 </dev/null &
    disown || true
    echo ""
    echo "======================================================================"
    echo "[DETACHED VIA NOHUP] Runner PID=$! is now running independently!"
    echo "  -> You can safely close SSH and TURN OFF YOUR PC right now."
    echo "  -> Log file: $WORKSPACE_DIR/vast_overnight_runner.log"
    echo "======================================================================"
fi
