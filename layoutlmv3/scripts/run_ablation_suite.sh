#!/bin/bash
# Unified runner for Baseline, Full Model, Leave-One-Out Ablations, Sensitivity Sweeps, and Few-Shot Runs
# across FUNSD & CORD (Base & Large, 3 Seeds) — Optimized for Dual A100 GPUs
# Usage: bash scripts/run_ablation_suite.sh <dataset: funsd|cord> <variant: base|large> <mode>
set -e

DATASET="${1:-funsd}"
VARIANT="${2:-base}"
MODE="${3:-baseline}"

# Resolve the layoutlmv3 project root directory dynamically
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$PROJECT_DIR"

export PYTHONPATH="$PROJECT_DIR:$PYTHONPATH"
export TOKENIZERS_PARALLELISM=false
export WANDB_DISABLED=true
export HF_DATASETS_TRUST_REMOTE_CODE=1
export TMPDIR="${TMPDIR:-/dev/shm/tmp}"
mkdir -p "$TMPDIR"

# Raise file descriptor limit to prevent IPC socket exhaustion on multi-GPU runs
ulimit -n 65535 2>/dev/null || true

# Select pretrained checkpoint (use local models/ folder if downloaded, otherwise HuggingFace Hub)
if [ "$VARIANT" = "base" ]; then
    MODEL_PATH="${MODEL_BASE_PATH:-microsoft/layoutlmv3-base}"
    if [ -d "models/layoutlmv3-base" ]; then
        MODEL_PATH="models/layoutlmv3-base"
    fi
elif [ "$VARIANT" = "large" ]; then
    MODEL_PATH="${MODEL_LARGE_PATH:-microsoft/layoutlmv3-large}"
    if [ -d "models/layoutlmv3-large" ]; then
        MODEL_PATH="models/layoutlmv3-large"
    fi
else
    echo "ERROR: Invalid variant '$VARIANT'. Choose 'base' or 'large'."
    exit 1
fi

# Configure dataset-specific hyperparameters optimized for 2x NVIDIA CMP 170HX (64GB HBM2e VRAM each):
# With F.embedding relative attention bias (eliminating 4+ GB F.one_hot allocations), dynamic per-batch
# padding (--pad_to_max_length False + --group_by_length True), and GPU-VRAM dataset caching,
# the full effective batch fits in a SINGLE forward+backward pass (GRAD_ACC=1) with ~8-28 GB peak VRAM:
#   - FUNSD (eff BS=16): PER_DEV_BS=16, GRAD_ACC=1 (both base & large)
#   - CORD  (eff BS=32): PER_DEV_BS=32, GRAD_ACC=1 (both base & large)
# Preserves exact effective batch sizes & optimization dynamics while saturating Ampere Tensor Cores!
export PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True"
if [ "$DATASET" = "funsd" ]; then
    LR="1e-5"
    PER_DEV_BS="${PER_DEV_BS_OVERRIDE:-16}"
    GRAD_ACC="${GRAD_ACC_OVERRIDE:-1}"
    EVAL_BS="${EVAL_BS_OVERRIDE:-64}"
    EVAL_STEPS="${EVAL_STEPS_OVERRIDE:-100}"
    MAX_LINE=100
    MAX_BLOCK=30
    MAX_COL=8
    MAX_STEPS=1000
elif [ "$DATASET" = "cord" ]; then
    LR="3e-5"
    PER_DEV_BS="${PER_DEV_BS_OVERRIDE:-32}"
    GRAD_ACC="${GRAD_ACC_OVERRIDE:-1}"
    EVAL_BS="${EVAL_BS_OVERRIDE:-64}"
    EVAL_STEPS="${EVAL_STEPS_OVERRIDE:-100}"
    MAX_LINE=80
    MAX_BLOCK=15
    MAX_COL=8
    # 600 steps at effective batch size 32 = 24 full epochs (19,200 receipt passes) for full convergence
    MAX_STEPS=600
elif [ "$DATASET" = "sroie" ]; then
    LR="3e-5"
    PER_DEV_BS="${PER_DEV_BS_OVERRIDE:-32}"
    GRAD_ACC="${GRAD_ACC_OVERRIDE:-1}"
    EVAL_BS="${EVAL_BS_OVERRIDE:-64}"
    EVAL_STEPS="${EVAL_STEPS_OVERRIDE:-100}"
    MAX_LINE=100
    MAX_BLOCK=20
    MAX_COL=8
    # ~600 steps at effective batch size 32 on 563 train docs (~34 epochs)
    MAX_STEPS=600
else
    echo "ERROR: Invalid dataset '$DATASET'. Choose 'funsd', 'cord', or 'sroie'."
    exit 1
fi

# Reuse pre-warmed shared RAM-disk Arrow cache if available (saves 52-140s per cell!),
# otherwise isolate cache in /dev/shm per cell so parallel workers never collide.
SHARED_CACHE_DIR="${SHARED_HF_CACHE:-/dev/shm/hf_shared_cache}"
IS_SHARED_CACHE=0
if [ -d "$SHARED_CACHE_DIR" ] && [ -f "$SHARED_CACHE_DIR/.ready_${DATASET}" ]; then
    export HF_DATASETS_CACHE="$SHARED_CACHE_DIR"
    IS_SHARED_CACHE=1
else
    export HF_DATASETS_CACHE="/dev/shm/hf_cache_${DATASET}_${VARIANT}_${MODE}_$$"
    mkdir -p "$HF_DATASETS_CACHE"
fi

CONT_LAMBDA="${CONT_V2_LAMBDA:-0.03}"
if [ "$DATASET" = "cord" ] && [ -z "$CONT_V2_LAMBDA" ]; then
    CONT_LAMBDA="0.015"
fi
CONT_TAU="${CONT_V2_TAU:-0.10}"
CONT_SUP="${CONT_V2_SUP_WEIGHT:-0.50}"
CONT_ENT="${CONT_V2_ENTITY_ONLY:-False}"
CONT_LR="${CONT_V2_LR:-1e-4}"
CONT_WARMUP="${CONT_V2_WARMUP:-0.15}"

# Shared helper arrays for 3-module base and Contrastive v2 (MLP + IoA + Warmup + Dedicated LR)
BASE_3MOD_ARGS=(
    --use_segment_head
    --use_token_segment True
    --use_hierarchical_position_encoding
    --max_line_position "$MAX_LINE"
    --max_block_position "$MAX_BLOCK"
    --use_column_encoding True
    --max_column_position "$MAX_COL"
    --use_intra_line_boundary True
)

CONT_V2_BASE_ARGS=(
    --use_contrastive_loss True
    --contrastive_proj_dim 128
    --contrastive_use_mlp True
    --contrastive_use_ioa True
    --contrastive_warmup_ratio "$CONT_WARMUP"
    --contrastive_lr "$CONT_LR"
)

EXTRA_ARGS=()
case "$MODE" in
    baseline)
        # Vanilla LayoutLMv3: all added feature flags remain at their default False
        EXTRA_ARGS=()
        ;;
    scm_only)
        # Progressive step 1: LayoutLMv3 + SCM only (no HPE, no Boundary, no Contrastive)
        EXTRA_ARGS=(
            --use_segment_head
            --use_token_segment True
            --use_hierarchical_position_encoding False
            --use_column_encoding False
            --use_intra_line_boundary False
        )
        ;;
    scm_hpe)
        # Progressive step 2: LayoutLMv3 + SCM + HPE (no Boundary, no Contrastive)
        EXTRA_ARGS=(
            --use_segment_head
            --use_token_segment True
            --use_hierarchical_position_encoding
            --max_line_position "$MAX_LINE"
            --max_block_position "$MAX_BLOCK"
            --use_column_encoding True
            --max_column_position "$MAX_COL"
            --use_intra_line_boundary False
        )
        ;;
    full)
        # 3-module model: Token-Segment + HPE (Line/Block/Column) + Intra-Line Boundary Loss
        EXTRA_ARGS=(
            "${BASE_3MOD_ARGS[@]}"
            --lambda_bound_init 0.1
        )
        ;;
    contrastive|with_contrastive)
        # Legacy v1 4-module model (linear projector + binary overlap) preserved for exact comparison
        LEGACY_CONT_LAMBDA="0.03"
        if [ "$DATASET" = "cord" ]; then
            LEGACY_CONT_LAMBDA="0.01"
        fi
        EXTRA_ARGS=(
            "${BASE_3MOD_ARGS[@]}"
            --lambda_bound_init 0.1
            --use_contrastive_loss True
            --lambda_contrastive_init "$LEGACY_CONT_LAMBDA"
            --contrastive_proj_dim 128
            --contrastive_temperature 0.10
            --contrastive_use_mlp False
            --contrastive_use_ioa False
            --contrastive_sup_weight 0.0
            --contrastive_warmup_ratio 0.0
            --contrastive_lr 5e-4
        )
        ;;
    contrastive_v2_ioa)
        # Contrastive v2 (A): 2-layer MLP + Continuous IoA + 15% Warmup + Dedicated LR (no SupCon)
        EXTRA_ARGS=(
            "${BASE_3MOD_ARGS[@]}"
            --lambda_bound_init 0.1
            "${CONT_V2_BASE_ARGS[@]}"
            --lambda_contrastive_init "$CONT_LAMBDA"
            --contrastive_temperature "$CONT_TAU"
            --contrastive_sup_weight 0.0
            --contrastive_entity_only False
        )
        ;;
    contrastive_v2_sup03)
        # Contrastive v2 (B): MLP + IoA + Warmup + Entity-Type SupCon (gamma_sup = 0.30)
        EXTRA_ARGS=(
            "${BASE_3MOD_ARGS[@]}"
            --lambda_bound_init 0.1
            "${CONT_V2_BASE_ARGS[@]}"
            --lambda_contrastive_init "$CONT_LAMBDA"
            --contrastive_temperature "$CONT_TAU"
            --contrastive_sup_weight 0.30
            --contrastive_entity_only False
        )
        ;;
    contrastive_v2_sup05)
        # Contrastive v2 (C): MLP + IoA + Warmup + Entity-Type SupCon (gamma_sup = 0.50)
        EXTRA_ARGS=(
            "${BASE_3MOD_ARGS[@]}"
            --lambda_bound_init 0.1
            "${CONT_V2_BASE_ARGS[@]}"
            --lambda_contrastive_init "$CONT_LAMBDA"
            --contrastive_temperature "$CONT_TAU"
            --contrastive_sup_weight 0.50
            --contrastive_entity_only False
        )
        ;;
    contrastive_v2_sup10)
        # Contrastive v2 (D): MLP + IoA + Warmup + Entity-Type SupCon (gamma_sup = 1.00)
        EXTRA_ARGS=(
            "${BASE_3MOD_ARGS[@]}"
            --lambda_bound_init 0.1
            "${CONT_V2_BASE_ARGS[@]}"
            --lambda_contrastive_init "$CONT_LAMBDA"
            --contrastive_temperature "$CONT_TAU"
            --contrastive_sup_weight 1.00
            --contrastive_entity_only False
        )
        ;;
    contrastive_v2_ent_sup05)
        # Contrastive v2 (E): MLP + IoA + Warmup + Entity-Focused Cross-Modal + SupCon (gamma_sup = 0.50)
        EXTRA_ARGS=(
            "${BASE_3MOD_ARGS[@]}"
            --lambda_bound_init 0.1
            "${CONT_V2_BASE_ARGS[@]}"
            --lambda_contrastive_init "$CONT_LAMBDA"
            --contrastive_temperature "$CONT_TAU"
            --contrastive_sup_weight 0.50
            --contrastive_entity_only True
        )
        ;;
    contrastive_v2_best)
        # Dynamic Contrastive v2 target configured via CONT_V2_* environment overrides
        EXTRA_ARGS=(
            "${BASE_3MOD_ARGS[@]}"
            --lambda_bound_init 0.1
            "${CONT_V2_BASE_ARGS[@]}"
            --lambda_contrastive_init "$CONT_LAMBDA"
            --contrastive_temperature "$CONT_TAU"
            --contrastive_sup_weight "$CONT_SUP"
            --contrastive_entity_only "$CONT_ENT"
        )
        ;;
    no_boundary)
        # Ablation 1 (w/o Boundary Loss): Token-Segment + HPE active; Boundary Loss disabled
        EXTRA_ARGS=(
            --use_segment_head
            --use_token_segment True
            --use_hierarchical_position_encoding
            --max_line_position "$MAX_LINE"
            --max_block_position "$MAX_BLOCK"
            --use_column_encoding True
            --max_column_position "$MAX_COL"
        )
        ;;
    no_segment)
        # Ablation 2 (w/o Token-Segment): HPE + Boundary Loss active; Token-Segment pooling/SCM disabled
        EXTRA_ARGS=(
            --use_segment_head
            --use_token_segment False
            --use_hierarchical_position_encoding
            --max_line_position "$MAX_LINE"
            --max_block_position "$MAX_BLOCK"
            --use_column_encoding True
            --max_column_position "$MAX_COL"
            --use_intra_line_boundary True
            --lambda_bound_init 0.1
        )
        ;;
    no_hpe)
        # Ablation 3 (w/o HPE): Token-Segment + Boundary Loss active; HPE disabled
        EXTRA_ARGS=(
            --use_segment_head
            --use_token_segment True
            --use_intra_line_boundary True
            --lambda_bound_init 0.1
        )
        ;;
    # ---------- EXPANDED HYPERPARAMETER SENSITIVITY SWEEPS ----------
    # 1) Boundary Loss Weight lambda_bound in {0.02, 0.05, 0.10, 0.15, 0.20, 0.30}
    sens_bound_002)
        EXTRA_ARGS=("${BASE_3MOD_ARGS[@]}" --lambda_bound_init 0.02 "${CONT_V2_BASE_ARGS[@]}" --lambda_contrastive_init "$CONT_LAMBDA" --contrastive_temperature "$CONT_TAU" --contrastive_sup_weight "$CONT_SUP" --contrastive_entity_only "$CONT_ENT")
        ;;
    sens_bound_005)
        EXTRA_ARGS=("${BASE_3MOD_ARGS[@]}" --lambda_bound_init 0.05 "${CONT_V2_BASE_ARGS[@]}" --lambda_contrastive_init "$CONT_LAMBDA" --contrastive_temperature "$CONT_TAU" --contrastive_sup_weight "$CONT_SUP" --contrastive_entity_only "$CONT_ENT")
        ;;
    sens_bound_010)
        EXTRA_ARGS=("${BASE_3MOD_ARGS[@]}" --lambda_bound_init 0.10 "${CONT_V2_BASE_ARGS[@]}" --lambda_contrastive_init "$CONT_LAMBDA" --contrastive_temperature "$CONT_TAU" --contrastive_sup_weight "$CONT_SUP" --contrastive_entity_only "$CONT_ENT")
        ;;
    sens_bound_015)
        EXTRA_ARGS=("${BASE_3MOD_ARGS[@]}" --lambda_bound_init 0.15 "${CONT_V2_BASE_ARGS[@]}" --lambda_contrastive_init "$CONT_LAMBDA" --contrastive_temperature "$CONT_TAU" --contrastive_sup_weight "$CONT_SUP" --contrastive_entity_only "$CONT_ENT")
        ;;
    sens_bound_020)
        EXTRA_ARGS=("${BASE_3MOD_ARGS[@]}" --lambda_bound_init 0.20 "${CONT_V2_BASE_ARGS[@]}" --lambda_contrastive_init "$CONT_LAMBDA" --contrastive_temperature "$CONT_TAU" --contrastive_sup_weight "$CONT_SUP" --contrastive_entity_only "$CONT_ENT")
        ;;
    sens_bound_030)
        EXTRA_ARGS=("${BASE_3MOD_ARGS[@]}" --lambda_bound_init 0.30 "${CONT_V2_BASE_ARGS[@]}" --lambda_contrastive_init "$CONT_LAMBDA" --contrastive_temperature "$CONT_TAU" --contrastive_sup_weight "$CONT_SUP" --contrastive_entity_only "$CONT_ENT")
        ;;
    # 2) Contrastive Loss Weight lambda_cont in {0.002, 0.005, 0.01, 0.02, 0.03, 0.05, 0.10}
    sens_cont_0002)
        EXTRA_ARGS=("${BASE_3MOD_ARGS[@]}" --lambda_bound_init 0.10 "${CONT_V2_BASE_ARGS[@]}" --lambda_contrastive_init 0.002 --contrastive_temperature "$CONT_TAU" --contrastive_sup_weight "$CONT_SUP" --contrastive_entity_only "$CONT_ENT")
        ;;
    sens_cont_0005)
        EXTRA_ARGS=("${BASE_3MOD_ARGS[@]}" --lambda_bound_init 0.10 "${CONT_V2_BASE_ARGS[@]}" --lambda_contrastive_init 0.005 --contrastive_temperature "$CONT_TAU" --contrastive_sup_weight "$CONT_SUP" --contrastive_entity_only "$CONT_ENT")
        ;;
    sens_cont_001)
        EXTRA_ARGS=("${BASE_3MOD_ARGS[@]}" --lambda_bound_init 0.10 "${CONT_V2_BASE_ARGS[@]}" --lambda_contrastive_init 0.01 --contrastive_temperature "$CONT_TAU" --contrastive_sup_weight "$CONT_SUP" --contrastive_entity_only "$CONT_ENT")
        ;;
    sens_cont_002)
        EXTRA_ARGS=("${BASE_3MOD_ARGS[@]}" --lambda_bound_init 0.10 "${CONT_V2_BASE_ARGS[@]}" --lambda_contrastive_init 0.02 --contrastive_temperature "$CONT_TAU" --contrastive_sup_weight "$CONT_SUP" --contrastive_entity_only "$CONT_ENT")
        ;;
    sens_cont_003)
        EXTRA_ARGS=("${BASE_3MOD_ARGS[@]}" --lambda_bound_init 0.10 "${CONT_V2_BASE_ARGS[@]}" --lambda_contrastive_init 0.03 --contrastive_temperature "$CONT_TAU" --contrastive_sup_weight "$CONT_SUP" --contrastive_entity_only "$CONT_ENT")
        ;;
    sens_cont_005)
        EXTRA_ARGS=("${BASE_3MOD_ARGS[@]}" --lambda_bound_init 0.10 "${CONT_V2_BASE_ARGS[@]}" --lambda_contrastive_init 0.05 --contrastive_temperature "$CONT_TAU" --contrastive_sup_weight "$CONT_SUP" --contrastive_entity_only "$CONT_ENT")
        ;;
    sens_cont_010)
        EXTRA_ARGS=("${BASE_3MOD_ARGS[@]}" --lambda_bound_init 0.10 "${CONT_V2_BASE_ARGS[@]}" --lambda_contrastive_init 0.10 --contrastive_temperature "$CONT_TAU" --contrastive_sup_weight "$CONT_SUP" --contrastive_entity_only "$CONT_ENT")
        ;;
    # 3) Contrastive Temperature tau in {0.05, 0.07, 0.10, 0.15, 0.20, 0.30}
    sens_tau_005)
        EXTRA_ARGS=("${BASE_3MOD_ARGS[@]}" --lambda_bound_init 0.10 "${CONT_V2_BASE_ARGS[@]}" --lambda_contrastive_init "$CONT_LAMBDA" --contrastive_temperature 0.05 --contrastive_sup_weight "$CONT_SUP" --contrastive_entity_only "$CONT_ENT")
        ;;
    sens_tau_007)
        EXTRA_ARGS=("${BASE_3MOD_ARGS[@]}" --lambda_bound_init 0.10 "${CONT_V2_BASE_ARGS[@]}" --lambda_contrastive_init "$CONT_LAMBDA" --contrastive_temperature 0.07 --contrastive_sup_weight "$CONT_SUP" --contrastive_entity_only "$CONT_ENT")
        ;;
    sens_tau_010)
        EXTRA_ARGS=("${BASE_3MOD_ARGS[@]}" --lambda_bound_init 0.10 "${CONT_V2_BASE_ARGS[@]}" --lambda_contrastive_init "$CONT_LAMBDA" --contrastive_temperature 0.10 --contrastive_sup_weight "$CONT_SUP" --contrastive_entity_only "$CONT_ENT")
        ;;
    sens_tau_015)
        EXTRA_ARGS=("${BASE_3MOD_ARGS[@]}" --lambda_bound_init 0.10 "${CONT_V2_BASE_ARGS[@]}" --lambda_contrastive_init "$CONT_LAMBDA" --contrastive_temperature 0.15 --contrastive_sup_weight "$CONT_SUP" --contrastive_entity_only "$CONT_ENT")
        ;;
    sens_tau_020)
        EXTRA_ARGS=("${BASE_3MOD_ARGS[@]}" --lambda_bound_init 0.10 "${CONT_V2_BASE_ARGS[@]}" --lambda_contrastive_init "$CONT_LAMBDA" --contrastive_temperature 0.20 --contrastive_sup_weight "$CONT_SUP" --contrastive_entity_only "$CONT_ENT")
        ;;
    sens_tau_030)
        EXTRA_ARGS=("${BASE_3MOD_ARGS[@]}" --lambda_bound_init 0.10 "${CONT_V2_BASE_ARGS[@]}" --lambda_contrastive_init "$CONT_LAMBDA" --contrastive_temperature 0.30 --contrastive_sup_weight "$CONT_SUP" --contrastive_entity_only "$CONT_ENT")
        ;;
    # 4) Entity SupCon Weight gamma_sup in {0.0, 0.2, 0.5, 1.0}
    sens_sup_000)
        EXTRA_ARGS=("${BASE_3MOD_ARGS[@]}" --lambda_bound_init 0.10 "${CONT_V2_BASE_ARGS[@]}" --lambda_contrastive_init "$CONT_LAMBDA" --contrastive_temperature "$CONT_TAU" --contrastive_sup_weight 0.0 --contrastive_entity_only "$CONT_ENT")
        ;;
    sens_sup_020)
        EXTRA_ARGS=("${BASE_3MOD_ARGS[@]}" --lambda_bound_init 0.10 "${CONT_V2_BASE_ARGS[@]}" --lambda_contrastive_init "$CONT_LAMBDA" --contrastive_temperature "$CONT_TAU" --contrastive_sup_weight 0.20 --contrastive_entity_only "$CONT_ENT")
        ;;
    sens_sup_050)
        EXTRA_ARGS=("${BASE_3MOD_ARGS[@]}" --lambda_bound_init 0.10 "${CONT_V2_BASE_ARGS[@]}" --lambda_contrastive_init "$CONT_LAMBDA" --contrastive_temperature "$CONT_TAU" --contrastive_sup_weight 0.50 --contrastive_entity_only "$CONT_ENT")
        ;;
    sens_sup_100)
        EXTRA_ARGS=("${BASE_3MOD_ARGS[@]}" --lambda_bound_init 0.10 "${CONT_V2_BASE_ARGS[@]}" --lambda_contrastive_init "$CONT_LAMBDA" --contrastive_temperature "$CONT_TAU" --contrastive_sup_weight 1.00 --contrastive_entity_only "$CONT_ENT")
        ;;
    fewshot_base_25)
        # Few-Shot 25% Training Data (37 docs on FUNSD): Baseline
        MAX_STEPS=400
        EXTRA_ARGS=(
            --max_train_samples 37
        )
        ;;
    fewshot_base_50)
        # Few-Shot 50% Training Data (75 docs on FUNSD): Baseline
        MAX_STEPS=600
        EXTRA_ARGS=(
            --max_train_samples 75
        )
        ;;
    fewshot_full_25)
        # Few-Shot 25% Training Data (37 docs on FUNSD): Full 4-Module Model (Contrastive v2)
        MAX_STEPS=400
        EXTRA_ARGS=(
            --max_train_samples 37
            "${BASE_3MOD_ARGS[@]}"
            --lambda_bound_init 0.1
            "${CONT_V2_BASE_ARGS[@]}"
            --lambda_contrastive_init "$CONT_LAMBDA"
            --contrastive_temperature "$CONT_TAU"
            --contrastive_sup_weight "$CONT_SUP"
            --contrastive_entity_only "$CONT_ENT"
        )
        ;;
    fewshot_full_50)
        # Few-Shot 50% Training Data (75 docs on FUNSD): Full 4-Module Model (Contrastive v2)
        MAX_STEPS=600
        EXTRA_ARGS=(
            --max_train_samples 75
            "${BASE_3MOD_ARGS[@]}"
            --lambda_bound_init 0.1
            "${CONT_V2_BASE_ARGS[@]}"
            --lambda_contrastive_init "$CONT_LAMBDA"
            --contrastive_temperature "$CONT_TAU"
            --contrastive_sup_weight "$CONT_SUP"
            --contrastive_entity_only "$CONT_ENT"
        )
        ;;
    *)
        echo "ERROR: Invalid mode '$MODE'."
        exit 1
        ;;
esac

if [ -n "$SEEDS_OVERRIDE" ]; then
    read -r -a SEEDS <<< "$SEEDS_OVERRIDE"
else
    SEEDS=(42 123 1993)
fi

LOG_ROOT="./logs"
if [ "${CLEANVAL_LOG_SUBDIR:-0}" = "1" ]; then
    LOG_ROOT="./logs/cleanval"
fi
BASE_OUT_DIR="${LOG_ROOT}/${DATASET}-${VARIANT}-${MODE}"
mkdir -p "$LOG_ROOT"

VAL_ARGS=()
if [ "${USE_HELDOUT_VAL:-0}" = "1" ]; then
    VAL_SPLIT_RATIO="0.15"
    if [ "$DATASET" = "sroie" ]; then
        VAL_SPLIT_RATIO="0.10"
    fi
    VAL_ARGS+=(--use_heldout_val True --val_split_ratio "$VAL_SPLIT_RATIO" --val_split_seed "${VAL_SPLIT_SEED:-42}")
fi

SUITE_START=$(date +%s)
TOTAL_SEEDS=${#SEEDS[@]}
SEED_IDX=0

for SEED in "${SEEDS[@]}"
do
    SEED_IDX=$((SEED_IDX + 1))
    OUT_DIR="${BASE_OUT_DIR}-seed${SEED}"

    SEED_VAL_ARGS=("${VAL_ARGS[@]}")
    if [ "${SAVE_BEST_CHECKPOINT:-0}" = "1" ] && [ "$SEED" = "42" ]; then
        SEED_VAL_ARGS+=(--save_best_checkpoint True)
    fi

    echo ""
    echo "============================================================"
    echo "[RUN ${SEED_IDX}/${TOTAL_SEEDS}] DATASET=${DATASET} | VARIANT=${VARIANT} | MODE=${MODE} | SEED=${SEED}"
    echo "============================================================"

    # Skip seed if evaluation results AND trainer_state.json already exist
    # (and test_results.json when USE_HELDOUT_VAL=1)
    if [ -f "$OUT_DIR/eval_results.json" ] && [ -f "$OUT_DIR/trainer_state.json" ]; then
        if [ "${USE_HELDOUT_VAL:-0}" != "1" ] || [ -f "$OUT_DIR/test_results.json" ]; then
            if [ "${REQUIRE_CONFUSION_JSON:-0}" != "1" ] || [ -f "$OUT_DIR/confusion_and_sequence_metrics.json" ]; then
                echo "[SKIP] Seed ${SEED} already completed at $OUT_DIR/eval_results.json"
                continue
            fi
        fi
    fi

    rm -rf "$OUT_DIR"
    SEED_START=$(date +%s)

    CACHE_ARGS=()
    if [ "$IS_SHARED_CACHE" -eq 0 ] && [ "$SEED_IDX" -eq 1 ]; then
        CACHE_ARGS=(--overwrite_cache)
    fi

    # Run training with Dual-CMP-170HX (64GB HBM2e, narrow PCIe bus) hardware optimizations:
    # 1. --fp16 True + TF32: Mixed precision on GA100 Ampere Tensor Cores
    # 2. --pad_to_max_length False + --group_by_length True: Dynamic batch padding (2.5x-5.8x less attention compute!)
    # 3. --cache_dataset_in_vram True: Entire dataset cached in 64GB HBM2e (~65-300MB) -> zero PCIe image transfers!
    # 4. PER_DEV_BS=16/32 with GRAD_ACC=1 + GPU-resident best checkpoint -> zero PCIe checkpoint stalls!
    export SKIP_SAVE_MODEL_BIN=1
    python examples/run_funsd_cord.py \
        --dataset_name "$DATASET" \
        --do_train \
        --do_eval \
        --do_predict \
        --return_entity_level_metrics True \
        --model_name_or_path "$MODEL_PATH" \
        --output_dir "$OUT_DIR" \
        --segment_level_layout 1 \
        --visual_embed 1 \
        --input_size 224 \
        --pad_to_max_length False \
        --cache_dataset_in_vram True \
        --skip_batch_debug True \
        --max_steps "$MAX_STEPS" \
        --save_strategy no \
        --evaluation_strategy steps \
        --eval_steps "$EVAL_STEPS" \
        --learning_rate "$LR" \
        --warmup_ratio 0.1 \
        --per_device_train_batch_size "$PER_DEV_BS" \
        --per_device_eval_batch_size "$EVAL_BS" \
        --gradient_accumulation_steps "$GRAD_ACC" \
        --fp16 True \
        --fp16_full_eval True \
        --disable_tqdm True \
        --dataloader_num_workers 0 \
        --dataloader_pin_memory False \
        --group_by_length True \
        --report_to none \
        --seed "$SEED" \
        --overwrite_output_dir \
        "${CACHE_ARGS[@]}" \
        "${SEED_VAL_ARGS[@]}" \
        "${EXTRA_ARGS[@]}"

    SEED_END=$(date +%s)
    SEED_ELAPSED=$((SEED_END - SEED_START))
    REMAINING_SEEDS=$((TOTAL_SEEDS - SEED_IDX))
    EST_REMAINING=$((REMAINING_SEEDS * SEED_ELAPSED))
    # Remove multi-GB model weight binary & intermediate checkpoints after evaluation to preserve container disk space
    rm -f "$OUT_DIR/pytorch_model.bin"
    rm -rf "$OUT_DIR"/checkpoint-*
    echo "[CELL TIMING] Seed ${SEED} finished in ${SEED_ELAPSED}s | Estimated time left for this cell: ${EST_REMAINING}s"
done

# Clean up temporary per-cell RAM-disk dataset cache (never delete pre-warmed shared cache)
if [ "$IS_SHARED_CACHE" -eq 0 ]; then
    rm -rf "$HF_DATASETS_CACHE"
fi

echo ""
echo "============================================================"
echo "CALCULATING MULTI-SEED SUMMARY + STEP CURVES + PER-CLASS METRICS: ${DATASET} | ${VARIANT} | ${MODE}"
echo "============================================================"

export BASE_OUT_DIR DATASET VARIANT MODE SEEDS_OVERRIDE
python - <<'PY'
import os
import json
import numpy as np
from layoutlmft.metrics.sequence_diagnostics import aggregate_seed_diagnostics

base_dir = os.environ["BASE_OUT_DIR"]
dataset = os.environ["DATASET"]
variant = os.environ["VARIANT"]
mode = os.environ["MODE"]
seeds_env = os.environ.get("SEEDS_OVERRIDE", "").strip()
seeds = [int(x) for x in seeds_env.split() if x.isdigit()] if seeds_env else [42, 123, 1993]

core_metrics = [
    "eval_precision",
    "eval_recall",
    "eval_f1",
    "eval_accuracy",
    "eval_loss",
    "eval_seq_token_accuracy",
    "eval_seq_entity_token_accuracy",
    "eval_seq_doc_token_accuracy",
    "eval_seq_doc_exact_match",
    "eval_seq_entity_exact_match",
    "eval_seq_bio_prefix_accuracy",
    "eval_seq_pos_q1_acc",
    "eval_seq_pos_q2_acc",
    "eval_seq_pos_q3_acc",
    "eval_seq_pos_q4_acc",
]

results = {m: [] for m in core_metrics}
per_class_raw = {}
per_seed = {}
step_curves_raw = {}
seed_diag_reports = []

active_seeds = []
for seed in seeds:
    eval_path = f"{base_dir}-seed{seed}/eval_results.json"
    state_path = f"{base_dir}-seed{seed}/trainer_state.json"
    diag_path = f"{base_dir}-seed{seed}/confusion_and_sequence_metrics.json"
    if not os.path.exists(eval_path):
        continue
    active_seeds.append(seed)
    print(f"\nSeed {seed}:")
    with open(eval_path, "r") as f:
        data = json.load(f)
    per_seed[str(seed)] = {}
    for metric in core_metrics:
        if metric in data:
            val = float(data[metric])
            results[metric].append(val)
            per_seed[str(seed)][metric] = val
            print(f"  {metric:32s} = {val:.6f}")

    # Collect per-class entity metrics (e.g. eval_HEADER_f1, eval_QUESTION_f1, eval_ANSWER_f1)
    for k, v in data.items():
        if k.startswith("eval_") and k not in core_metrics and isinstance(v, (int, float)):
            if k not in per_class_raw:
                per_class_raw[k] = []
            per_class_raw[k].append(float(v))
            per_seed[str(seed)][k] = float(v)

    # Collect step-by-step evaluation history from trainer_state.json
    if os.path.exists(state_path):
        try:
            with open(state_path, "r") as sf:
                state_data = json.load(sf)
            for entry in state_data.get("log_history", []):
                if "eval_f1" in entry and "step" in entry:
                    step_str = str(int(entry["step"]))
                    if step_str not in step_curves_raw:
                        step_curves_raw[step_str] = {m: [] for m in core_metrics}
                    for m in core_metrics:
                        if m in entry:
                            step_curves_raw[step_str][m].append(float(entry[m]))
        except Exception as e:
            print(f"  [WARN] Could not parse trainer_state.json for seed {seed}: {e}")

    # Collect per-seed confusion matrix & sequence task diagnostics
    if os.path.exists(diag_path):
        try:
            with open(diag_path, "r") as df:
                seed_diag_reports.append(json.load(df))
        except Exception as e:
            print(f"  [WARN] Could not parse confusion_and_sequence_metrics.json for seed {seed}: {e}")

print("\n" + "=" * 70)
print(f"FINAL RESULT ({dataset.upper()} - {variant.upper()} - {mode.upper()}): MEAN ± STD")
print("=" * 70)

summary = {
    "dataset": dataset,
    "variant": variant,
    "mode": mode,
    "seeds": active_seeds,
    "per_seed": per_seed,
    "mean_std": {},
    "metrics": {},
    "per_class_metrics": {},
    "step_history": {},
}

for metric in core_metrics:
    values = results[metric]
    if not values:
        continue
    mean = float(np.mean(values))
    std = float(np.std(values, ddof=1)) if len(values) > 1 else 0.0
    print(f"{metric:32s}: {mean:.4f} ± {std:.4f}  (pct: {mean*100:.2f} ± {std*100:.2f})")
    summary["mean_std"][metric] = {"mean": mean, "std": std}
    summary["metrics"][metric] = {
        "values": values,
        "mean": mean,
        "std": std,
        "mean_pct": round(mean * 100, 2),
        "std_pct": round(std * 100, 2),
    }

for k, values in sorted(per_class_raw.items()):
    if not values:
        continue
    mean = float(np.mean(values))
    std = float(np.std(values, ddof=1)) if len(values) > 1 else 0.0
    summary["per_class_metrics"][k] = {
        "values": values,
        "mean": mean,
        "std": std,
        "mean_pct": round(mean * 100, 2),
        "std_pct": round(std * 100, 2),
    }

for step_str in sorted(step_curves_raw.keys(), key=lambda x: int(x)):
    summary["step_history"][step_str] = {}
    for m, values in step_curves_raw[step_str].items():
        if values:
            mean = float(np.mean(values))
            std = float(np.std(values, ddof=1)) if len(values) > 1 else 0.0
            summary["step_history"][step_str][m] = {
                "mean": mean,
                "std": std,
                "mean_pct": round(mean * 100, 2),
                "std_pct": round(std * 100, 2),
            }

# When USE_HELDOUT_VAL=1, aggregate untouched test_results.json and test_final_step_results.json as well
for seed in seeds:
    for fname, tag in [("test_results.json", "test_best_val"), ("test_final_step_results.json", "test_final_step")]:
        p = f"{base_dir}-seed{seed}/{fname}"
        if os.path.exists(p):
            try:
                td = json.load(open(p))
                summary.setdefault(tag, {})[str(seed)] = {k: float(v) for k, v in td.items() if isinstance(v, (int, float))}
            except Exception:
                pass

for tag in ["test_best_val", "test_final_step"]:
    if tag in summary and summary[tag]:
        keys = set().union(*[d.keys() for d in summary[tag].values()])
        agg = {}
        for k in sorted(keys):
            vals = [summary[tag][s][k] for s in summary[tag] if k in summary[tag][s]]
            if vals:
                m = float(np.mean(vals))
                sd = float(np.std(vals, ddof=1)) if len(vals) > 1 else 0.0
                agg[k] = {"values": vals, "mean": m, "std": sd, "mean_pct": round(m*100, 2), "std_pct": round(sd*100, 2)}
        summary[f"{tag}_summary"] = agg

output_summary_file = f"{base_dir}_3seed_summary.json"
with open(output_summary_file, "w") as f:
    json.dump(summary, f, indent=2)

if seed_diag_reports:
    agg_diag = aggregate_seed_diagnostics(seed_diag_reports)
    agg_diag["dataset"] = dataset
    agg_diag["variant"] = variant
    agg_diag["mode"] = mode
    agg_diag["seeds"] = active_seeds
    diag_summary_file = f"{base_dir}_confusion_seq_summary.json"
    with open(diag_summary_file, "w") as f:
        json.dump(agg_diag, f, indent=2)
    print("Saved confusion+sequence summary:", diag_summary_file)

print("=" * 70)
print("Saved summary:", output_summary_file)
PY
