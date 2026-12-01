#!/usr/bin/env python3
# coding=utf-8
"""
PC-Independent Autonomous Overnight Vast.ai Experiment Orchestrator
Hardware target: 2x NVIDIA CMP 170HX (64GB HBM2e VRAM each) — auto-scales to any N GPUs.

Runs completely unattended inside tmux/nohup on the Vast.ai container with ZERO local PC
dependency (direct internet egress, no localhost SSH tunnel proxy):

  Stage 1 — CORD Contrastive v2 Screening & Auto-Selection (3 seeds, parallel across GPUs):
      Evaluates `baseline`, 3-module `full`, and 5 upgraded Contrastive v2 recipes
      (2-layer MLP + Continuous IoA + 15% Warmup + dedicated LR=1e-4 + Entity SupCon)
      on CORD-base, then automatically selects the highest-F1 recipe that beats `full`.

  Stage 2 — Cross-Benchmark 3-Seed Confirmation (FUNSD & CORD, Base & Large):
      Runs `baseline`, 3-module `full`, and the winning `contrastive_v2_best` recipe across
      FUNSD-base, CORD-large, and FUNSD-large (3 seeds each), saving full confusion matrices
      and sequence-task accuracy breakdowns for every seed.

  Stage 3 — Expanded Hyperparameter Weight Sensitivity Sweeps (FUNSD-base & CORD-base):
      Sweeps dense grids of:
        - Boundary loss weight lambda_bound in {0.02, 0.05, 0.10, 0.15, 0.20, 0.30}
        - Contrastive loss weight lambda_cont in {0.002, 0.005, 0.01, 0.02, 0.03, 0.05, 0.10}
        - Contrastive temperature tau in {0.05, 0.07, 0.10, 0.15, 0.20, 0.30}

  Stage 4 — Post-Run Diagnostics, Confusion Matrix Heatmaps & Sequence Accuracy Plots:
      Executes evaluate_confusion_and_sequence_accuracy.py, run_span_length_eval.py, and
      run_latency_vram_benchmark.py, then syncs all JSONs, PNG plots, Markdown summaries,
      Google Sheet tracker tab, and a master ZIP archive to Google Drive.

  Stage 5 — Verified Self-Destruct & Max Wallclock Safety Fuse:
      Automatically destroys the Vast.ai instance after confirmed Google Drive upload
      (or cleanly checkpoints, uploads partial progress, and self-destructs if
      MAX_WALLCLOCK_HOURS is reached so credits are never burned overnight).

Environment Knobs:
  SUITE_PROFILE        : "standard" (default, ~5.5-6.0h on 2x CMP 170HX), "fast" (~3.8-4.2h), "full3" (~6.0-6.8h, 3 seeds everywhere)
  BASE_JOBS_PER_GPU    : Concurrent base jobs per 64GB GPU (default: 2 -> 4 parallel jobs on 2x CMP 170HX)
  LARGE_JOBS_PER_GPU   : Concurrent large jobs per 64GB GPU (default: 1 -> 2 parallel jobs on 2x CMP 170HX)
  MAX_WALLCLOCK_HOURS  : Hard safety budget in hours before graceful wrap-up & destroy (default: 11.0)
  CELL_TIMEOUT_SEC     : Per-cell watchdog timeout in seconds (default: 10800 = 3h)
  AUTO_DESTROY         : "1" (default) to destroy instance upon verified upload, "0" to keep alive
  WEBHOOK_URL          : Google Apps Script Drive + Sheets webhook URL
  VAST_API_KEY         : Optional account Vast.ai API key (falls back to Vast's built-in CONTAINER_API_KEY)
"""
import base64
import datetime
import json
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

WEBHOOK_URL = os.environ.get(
    "WEBHOOK_URL",
    "https://script.google.com/macros/s/AKfycbyTnMY4wH9BwXUeNKKWqUdL_BClo-8ai76o70kQM0sT-nh7wv9oN64BpumGGAoalhSM1w/exec",
)
GDRIVE_SUBFOLDER = os.environ.get("GDRIVE_SUBFOLDER", "Experiments & Logs")
SHEET_TAB_NAME = os.environ.get("SHEET_TAB_NAME", "Supervisor Follow-Up Tracker")

SUITE_PROFILE = os.environ.get("SUITE_PROFILE", "standard").strip().lower()
MAX_WALLCLOCK_HOURS = float(os.environ.get("MAX_WALLCLOCK_HOURS", "11.0"))
CELL_TIMEOUT_SEC = int(os.environ.get("CELL_TIMEOUT_SEC", "10800"))
AUTO_DESTROY = os.environ.get("AUTO_DESTROY", "1").strip() in ("1", "true", "True", "yes")
OFFLINE_MODE = os.environ.get("OFFLINE_MODE", "0").strip() in ("1", "true", "True", "yes")
BASE_JOBS_PER_GPU = int(os.environ.get("BASE_JOBS_PER_GPU", "1"))
LARGE_JOBS_PER_GPU = int(os.environ.get("LARGE_JOBS_PER_GPU", "1"))

WORKSPACE_DIR = Path(os.environ.get("WORKSPACE_DIR", "/workspace"))
REPO_DIR = Path(os.environ.get("REPO_DIR", str(WORKSPACE_DIR / "layoutlmv3-1")))
LAYOUT_DIR = REPO_DIR / "layoutlmv3"
LOG_DIR = LAYOUT_DIR / "logs"
RUNNER_LOG = WORKSPACE_DIR / "vast_overnight_runner.log"
LIVE_STATUS_PATH = WORKSPACE_DIR / "live_overnight_status.json"
RECIPE_JSON_PATH = WORKSPACE_DIR / "selected_contrastive_v2_recipe.json"
INSTANCE_ID_FILE = WORKSPACE_DIR / "vast_instance_id.txt"

# Recipe metadata mapping Stage-1 screening mode -> env overrides for contrastive_v2_best
CONTRASTIVE_V2_RECIPES = {
    "contrastive_v2_ioa": {
        "CONT_V2_SUP_WEIGHT": "0.0",
        "CONT_V2_ENTITY_ONLY": "False",
        "CONT_V2_LR": "1e-4",
        "CONT_V2_WARMUP": "0.15",
        "description": "MLP + Continuous IoA + 15% Warmup + LR=1e-4 (No SupCon)",
    },
    "contrastive_v2_sup03": {
        "CONT_V2_SUP_WEIGHT": "0.30",
        "CONT_V2_ENTITY_ONLY": "False",
        "CONT_V2_LR": "1e-4",
        "CONT_V2_WARMUP": "0.15",
        "description": "MLP + IoA + Warmup + Entity SupCon (gamma_sup=0.30)",
    },
    "contrastive_v2_sup05": {
        "CONT_V2_SUP_WEIGHT": "0.50",
        "CONT_V2_ENTITY_ONLY": "False",
        "CONT_V2_LR": "1e-4",
        "CONT_V2_WARMUP": "0.15",
        "description": "MLP + IoA + Warmup + Entity SupCon (gamma_sup=0.50)",
    },
    "contrastive_v2_sup10": {
        "CONT_V2_SUP_WEIGHT": "1.00",
        "CONT_V2_ENTITY_ONLY": "False",
        "CONT_V2_LR": "1e-4",
        "CONT_V2_WARMUP": "0.15",
        "description": "MLP + IoA + Warmup + Entity SupCon (gamma_sup=1.00)",
    },
    "contrastive_v2_ent_sup05": {
        "CONT_V2_SUP_WEIGHT": "0.50",
        "CONT_V2_ENTITY_ONLY": "True",
        "CONT_V2_LR": "1e-4",
        "CONT_V2_WARMUP": "0.15",
        "description": "MLP + IoA + Entity-Focused + Entity SupCon (gamma_sup=0.50)",
    },
}

LOG_LOCK = threading.RLock()
SYNC_LOCK = threading.RLock()
STOP_HEARTBEAT = threading.Event()
BUDGET_EXCEEDED = threading.Event()

STATE = {
    "pipeline_status": "INITIALIZING",
    "suite_profile": SUITE_PROFILE,
    "start_time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    "start_epoch": time.time(),
    "max_wallclock_hours": MAX_WALLCLOCK_HOURS,
    "active_workers": {},
    "completed_jobs": [],
    "failed_jobs": [],
    "skipped_due_to_budget": [],
    "selected_recipe": None,
    "gdrive_uploads_ok": [],
    "gpu_telemetry": [],
}


def log(msg: str):
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    with LOG_LOCK:
        print(line, flush=True)
        try:
            RUNNER_LOG.parent.mkdir(parents=True, exist_ok=True)
            with open(RUNNER_LOG, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass


def elapsed_hours() -> float:
    return (time.time() - STATE["start_epoch"]) / 3600.0


def budget_remaining_sec() -> float:
    return max(0.0, MAX_WALLCLOCK_HOURS * 3600.0 - (time.time() - STATE["start_epoch"]))


def check_wallclock_budget() -> bool:
    """Return True if we still have budget (leaving 20 min buffer for plots + Drive upload)."""
    if budget_remaining_sec() <= 1200.0:
        if not BUDGET_EXCEEDED.is_set():
            BUDGET_EXCEEDED.set()
            log(
                f"[SAFETY FUSE] Reached wallclock safety margin ({elapsed_hours():.2f}h / "
                f"{MAX_WALLCLOCK_HOURS:.2f}h). Stopping new training jobs to finalize plots & Drive upload."
            )
        return False
    return True


def get_python_bin() -> str:
    candidates = [
        "/venv/main/bin/python",
        "/workspace/miniconda3/envs/layoutlmv3/bin/python",
        "/opt/miniforge3/envs/layoutlmv3/bin/python",
        "/venv/layoutlmv3/bin/python",
        sys.executable,
    ]
    for c in candidates:
        if Path(c).exists():
            return c
    return sys.executable


def detect_gpu_count() -> int:
    try:
        proc = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True, timeout=5)
        if proc.returncode == 0:
            lines = [ln for ln in proc.stdout.strip().splitlines() if ln.strip().startswith("GPU ")]
            if lines:
                return len(lines)
    except Exception:
        pass
    return 1


def query_gpu_telemetry() -> List[Dict]:
    try:
        proc = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=index,name,utilization.gpu,memory.used,memory.total,temperature.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode == 0:
            gpus = []
            for ln in proc.stdout.strip().splitlines():
                parts = [p.strip() for p in ln.split(",")]
                if len(parts) >= 6:
                    gpus.append({
                        "index": int(parts[0]),
                        "name": parts[1],
                        "util_pct": float(parts[2]),
                        "mem_used_mb": float(parts[3]),
                        "mem_total_mb": float(parts[4]),
                        "temp_c": float(parts[5]),
                    })
            return gpus
    except Exception:
        pass
    return []


def parse_job_log_progress(job_id: str) -> Dict:
    log_path = Path(f"/tmp/overnight_{job_id}.log")
    info = {"seed_idx": 0, "total_seeds": 3, "step": 0, "max_steps": 1000, "eta_sec": 0.0}
    if not log_path.exists():
        return info
    try:
        text = log_path.read_text(encoding="utf-8", errors="ignore")[-16000:]
        m_seed = re.findall(r"\[RUN (\d+)/(\d+)\]", text)
        if m_seed:
            info["seed_idx"] = int(m_seed[-1][0])
            info["total_seeds"] = int(m_seed[-1][1])
        m_step = re.findall(
            r"\[REALTIME\] Step (\d+)/(\d+) \([\d.]+%\) \| Elapsed: [\d.]+s \| ETA: ([\d.]+)s",
            text,
        )
        if m_step:
            info["step"] = int(m_step[-1][0])
            info["max_steps"] = int(m_step[-1][1])
            info["eta_sec"] = float(m_step[-1][2])
    except Exception:
        pass
    return info


def heartbeat_loop():
    while not STOP_HEARTBEAT.is_set():
        try:
            with SYNC_LOCK:
                STATE["gpu_telemetry"] = query_gpu_telemetry()
                STATE["elapsed_hours"] = round(elapsed_hours(), 3)
                for wk, wdata in STATE["active_workers"].items():
                    jid = wdata.get("job_id")
                    if jid:
                        wdata["progress"] = parse_job_log_progress(jid)
                LIVE_STATUS_PATH.write_text(json.dumps(STATE, indent=2), encoding="utf-8")
        except Exception:
            pass
        STOP_HEARTBEAT.wait(15.0)


def upload_to_gdrive(
    file_path: Path,
    remote_filename: Optional[str] = None,
    subfolder: str = GDRIVE_SUBFOLDER,
    max_retries: int = 5,
) -> bool:
    if OFFLINE_MODE:
        return True
    if not file_path.exists():
        log(f"[WARN] File does not exist for upload: {file_path}")
        return False
    fname = remote_filename or file_path.name
    raw_bytes = file_path.read_bytes()
    b64_str = base64.b64encode(raw_bytes).decode("utf-8")
    payload = {
        "action": "upload_pdf",
        "filename": fname,
        "subfolder": subfolder,
        "pdfBase64": b64_str,
    }
    import requests

    for attempt in range(1, max_retries + 1):
        try:
            r = requests.post(WEBHOOK_URL, json=payload, timeout=180)
            if r.status_code == 200 and "OK" in r.text:
                log(f"[GDRIVE] Uploaded {fname} -> '{subfolder}' ({len(raw_bytes)/1024:.1f} KB) [attempt {attempt}]")
                with SYNC_LOCK:
                    if fname not in STATE["gdrive_uploads_ok"]:
                        STATE["gdrive_uploads_ok"].append(fname)
                return True
            log(f"[WARN] Upload {fname} attempt {attempt} returned: {r.status_code} {r.text[:200]}")
        except Exception as e:
            log(f"[WARN] Upload {fname} attempt {attempt} error: {e}")
        time.sleep(5 * attempt)
    log(f"[ERROR] Failed to upload {fname} after {max_retries} attempts.")
    return False


def _read_summary_metric(sum_path: Path, metric_key: str) -> Tuple[Optional[float], Optional[float]]:
    if not sum_path.exists():
        return None, None
    try:
        data = json.loads(sum_path.read_text(encoding="utf-8"))
        m = data.get("metrics", {}).get(metric_key) or data.get("mean_std", {}).get(metric_key)
        if m and "mean" in m:
            return float(m["mean"]), float(m.get("std", 0.0))
    except Exception:
        pass
    return None, None


def _fmt_pct(mean_val: Optional[float], std_val: Optional[float]) -> str:
    if mean_val is None:
        return "--"
    return f"{mean_val * 100.0:.2f} ± {(std_val or 0.0) * 100.0:.2f}"


def sync_supervisor_sheet() -> bool:
    """Push a clean multi-table tracker tab ('Supervisor Follow-Up Tracker') via Apps Script webhook."""
    if OFFLINE_MODE:
        return True
    rows = []
    rows.append([
        "Section", "Dataset", "Variant", "Mode", "Seeds",
        "Entity F1 (%)", "Precision (%)", "Recall (%)",
        "Seq Token Acc (%)", "Entity Token Acc (%)", "Doc Exact Match (%)",
        "Entity Exact Match (%)", "Q1 (0-25%)", "Q4 (75-100%)",
    ])

    def append_summary_row(section: str, ds: str, var: str, mode: str):
        p = LOG_DIR / f"{ds}-{var}-{mode}_3seed_summary.json"
        if not p.exists():
            return
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            seeds = ",".join(str(s) for s in d.get("seeds", []))
            m = d.get("metrics", {})

            def g(k):
                obj = m.get(k)
                if not obj or "mean" not in obj:
                    return "--"
                return f"{float(obj['mean'])*100:.2f} ± {float(obj.get('std', 0.0))*100:.2f}"

            rows.append([
                section, ds.upper(), var, mode, seeds,
                g("eval_f1"), g("eval_precision"), g("eval_recall"),
                g("eval_seq_token_accuracy"), g("eval_seq_entity_token_accuracy"),
                g("eval_seq_doc_exact_match"), g("eval_seq_entity_exact_match"),
                g("eval_seq_pos_q1_acc"), g("eval_seq_pos_q4_acc"),
            ])
        except Exception:
            pass

    for mode in [
        "baseline", "full", "contrastive",
        "contrastive_v2_ioa", "contrastive_v2_sup03", "contrastive_v2_sup05",
        "contrastive_v2_sup10", "contrastive_v2_ent_sup05",
    ]:
        append_summary_row("Stage 1: CORD-base Screening", "cord", "base", mode)

    for ds in ["funsd", "cord"]:
        for var in ["base", "large"]:
            for mode in ["baseline", "full", "contrastive_v2_best"]:
                append_summary_row("Stage 2: Core Confirmation", ds, var, mode)

    sens_modes = [
        "sens_bound_002", "sens_bound_005", "sens_bound_010", "sens_bound_015", "sens_bound_020", "sens_bound_030",
        "sens_cont_0002", "sens_cont_0005", "sens_cont_001", "sens_cont_002", "sens_cont_003", "sens_cont_005", "sens_cont_010",
        "sens_tau_005", "sens_tau_007", "sens_tau_010", "sens_tau_015", "sens_tau_020", "sens_tau_030",
    ]
    for ds in ["funsd", "cord"]:
        for mode in sens_modes:
            append_summary_row("Stage 3: Sensitivity Sweep", ds, "base", mode)

    payload = {
        "action": "sync",
        "sheetName": SHEET_TAB_NAME,
        "title": "LayoutLMv3 Supervisor Follow-Up: Contrastive v2, Confusion/Sequence Accuracy & Weight Sensitivity",
        "lastUpdated": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "rows": rows,
    }
    import requests

    for attempt in range(1, 4):
        try:
            r = requests.post(WEBHOOK_URL, json=payload, timeout=45)
            log(f"[SHEET] Sync '{SHEET_TAB_NAME}' (attempt {attempt}): {r.status_code} -> {r.text[:160]}")
            if r.status_code == 200:
                return True
        except Exception as e:
            log(f"[WARN] Sheet sync attempt {attempt} error: {e}")
        time.sleep(4 * attempt)
    return False


def write_and_upload_snapshot() -> bool:
    snapshot = {
        "updated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "live_state": STATE,
        "summaries": {},
    }
    if LOG_DIR.exists():
        for p in sorted(LOG_DIR.glob("*_3seed_summary.json")):
            try:
                snapshot["summaries"][p.name] = json.loads(p.read_text(encoding="utf-8"))
            except Exception:
                pass
    snap_path = WORKSPACE_DIR / "LayoutLMv3_Supervisor_Followup_Snapshot.json"
    snap_path.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
    return upload_to_gdrive(snap_path, snap_path.name, subfolder=GDRIVE_SUBFOLDER)


def detect_min_gpu_vram_gb() -> float:
    gpus = query_gpu_telemetry()
    if gpus:
        return min(g["mem_total_mb"] for g in gpus) / 1024.0
    return 0.0


def run_job_on_gpu(
    gpu_id: int,
    job: Dict,
    extra_env: Optional[Dict[str, str]] = None,
    slot_idx: int = 0,
):
    job_id = job["id"]
    dataset = job["dataset"]
    variant = job["variant"]
    mode = job["mode"]
    seeds = job["seeds"]
    label = job["label"]
    worker_key = f"GPU_{gpu_id}_slot{slot_idx}"

    if not check_wallclock_budget():
        with SYNC_LOCK:
            STATE["skipped_due_to_budget"].append(job_id)
        log(f"[{worker_key}] [SKIP-BUDGET] Skipping {job_id} ({label}) to preserve upload & destroy buffer.")
        return

    sum_path = LOG_DIR / f"{dataset}-{variant}-{mode}_3seed_summary.json"
    diag_sum_path = LOG_DIR / f"{dataset}-{variant}-{mode}_confusion_seq_summary.json"
    log_path = Path(f"/tmp/overnight_{job_id}.log")

    # Skip only if BOTH summary and confusion_seq summary already exist with required seed count
    if sum_path.exists() and diag_sum_path.exists() and os.environ.get("FORCE_RERUN", "0") != "1":
        try:
            existing = json.loads(sum_path.read_text(encoding="utf-8"))
            if len(existing.get("seeds", [])) >= len(seeds.split()):
                log(f"[{worker_key}] [SKIP] {job_id} already complete with {len(existing['seeds'])} seeds.")
                with SYNC_LOCK:
                    if job_id not in STATE["completed_jobs"]:
                        STATE["completed_jobs"].append(job_id)
                return
        except Exception:
            pass

    with SYNC_LOCK:
        STATE["active_workers"][worker_key] = {
            "job_id": job_id,
            "label": label,
            "dataset": dataset,
            "variant": variant,
            "mode": mode,
            "seeds": seeds,
            "started_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    log("======================================================================")
    log(f"[{worker_key}] STARTING {job_id}: {label} ({dataset.upper()} | {variant} | {mode} | seeds='{seeds}')")
    log("======================================================================")

    if Path("/workspace/miniconda3/envs/layoutlmv3/bin/python").exists():
        conda_activate = "source /workspace/miniconda3/etc/profile.d/conda.sh && conda activate layoutlmv3"
    elif Path("/venv/main/bin/activate").exists():
        conda_activate = "source /venv/main/bin/activate"
    else:
        conda_activate = "true"

    base_env = {
        "CUDA_VISIBLE_DEVICES": str(gpu_id),
        "SEEDS_OVERRIDE": str(seeds),
        "REQUIRE_CONFUSION_JSON": "1",
        "HF_HOME": "/workspace/.hf_home",
        "PYTHONUNBUFFERED": "1",
    }
    if OFFLINE_MODE:
        base_env["HF_HUB_OFFLINE"] = "1"
        base_env["HF_DATASETS_OFFLINE"] = "1"
    if extra_env:
        base_env.update(extra_env)
    if job.get("env"):
        base_env.update(job["env"])

    max_attempts = 2
    retcode = -1
    for attempt in range(1, max_attempts + 1):
        run_env = dict(base_env)
        if attempt == 2 and log_path.exists():
            # Automatic OOM-safe fallback: halve micro-batch & double grad_acc (exact same effective BS!)
            prev_txt = log_path.read_text(encoding="utf-8", errors="ignore")[-8000:]
            if "CUDA out of memory" in prev_txt or "CUBLAS_STATUS_ALLOC_FAILED" in prev_txt:
                fallback_bs = 8 if dataset == "funsd" else 16
                fallback_ga = 2
                run_env["PER_DEV_BS_OVERRIDE"] = str(fallback_bs)
                run_env["GRAD_ACC_OVERRIDE"] = str(fallback_ga)
                log(
                    f"[{worker_key}] [OOM-FALLBACK] Retrying {job_id} with "
                    f"PER_DEV_BS={fallback_bs}, GRAD_ACC={fallback_ga} (same effective BS)."
                )

        env_exports = [f"export {ek}='{ev}'" for ek, ev in run_env.items()]
        cmd = (
            f"{conda_activate} && "
            + " && ".join(env_exports)
            + f" && cd {LAYOUT_DIR} && "
            + f"bash scripts/run_ablation_suite.sh {dataset} {variant} {mode} > {log_path} 2>&1; "
            + f"EC=$?; echo '===EXIT_CODE:'$EC'===' >> {log_path}; exit $EC"
        )

        t0 = time.time()
        timeout_budget = int(min(CELL_TIMEOUT_SEC, max(600.0, budget_remaining_sec())))
        proc = subprocess.Popen(
            ["bash", "-c", cmd],
            preexec_fn=os.setsid if hasattr(os, "setsid") else None,
        )
        try:
            retcode = proc.wait(timeout=timeout_budget)
        except subprocess.TimeoutExpired:
            log(f"[{worker_key}] [WATCHDOG TIMEOUT] {job_id} exceeded {timeout_budget}s on attempt {attempt}. Killing process group...")
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:
                proc.kill()
            retcode = -9

        elapsed = time.time() - t0
        log(f"[{worker_key}] {job_id} (attempt {attempt}) finished in {elapsed:.1f}s ({elapsed/60.0:.2f} min) rc={retcode}")
        if retcode == 0 and sum_path.exists():
            break
        if attempt < max_attempts and check_wallclock_budget():
            log(f"[{worker_key}] Retrying {job_id} after 5s cooldown...")
            time.sleep(5)

    with SYNC_LOCK:
        STATE["active_workers"].pop(worker_key, None)
        if retcode == 0 and sum_path.exists():
            f1_m, f1_s = _read_summary_metric(sum_path, "eval_f1")
            seq_m, seq_s = _read_summary_metric(sum_path, "eval_seq_token_accuracy")
            log(
                f"[{worker_key}] DONE {job_id} | F1={_fmt_pct(f1_m, f1_s)}% | "
                f"SeqTokAcc={_fmt_pct(seq_m, seq_s)}%"
            )
            upload_to_gdrive(sum_path, subfolder=GDRIVE_SUBFOLDER)
            if diag_sum_path.exists():
                upload_to_gdrive(diag_sum_path, subfolder=GDRIVE_SUBFOLDER)
            write_and_upload_snapshot()
            sync_supervisor_sheet()
            if job_id not in STATE["completed_jobs"]:
                STATE["completed_jobs"].append(job_id)
        else:
            log(f"[{worker_key}] [ERROR] Job {job_id} failed (rc={retcode}, summary_exists={sum_path.exists()})")
            if log_path.exists():
                upload_to_gdrive(log_path, f"failed_{job_id}.log", subfolder=GDRIVE_SUBFOLDER, max_retries=2)
            if job_id not in STATE["failed_jobs"]:
                STATE["failed_jobs"].append(job_id)


def run_stage_parallel(
    stage_name: str,
    jobs: List[Dict],
    num_gpus: int,
    extra_env: Optional[Dict[str, str]] = None,
    jobs_per_gpu: int = 1,
):
    total_slots = min(max(num_gpus, 1) * max(jobs_per_gpu, 1), max(len(jobs), 1))
    STATE["pipeline_status"] = stage_name
    log("**********************************************************************")
    log(
        f"ENTERING {stage_name} | Jobs={len(jobs)} | GPUs={num_gpus} | "
        f"Jobs/GPU={jobs_per_gpu} (Total Parallel Workers={total_slots})"
    )
    log("**********************************************************************")

    work_q = queue.Queue()
    for j in jobs:
        work_q.put(j)

    def worker(gid: int, sidx: int):
        while True:
            try:
                job = work_q.get_nowait()
            except queue.Empty:
                break
            try:
                run_job_on_gpu(gid, job, extra_env=extra_env, slot_idx=sidx)
            except Exception as e:
                log(f"[GPU_{gid}_slot{sidx} EXCEPTION] {job['id']}: {e}")
                with SYNC_LOCK:
                    STATE["failed_jobs"].append(job["id"])
            finally:
                work_q.task_done()

    threads = []
    spawned = 0
    for sidx in range(max(jobs_per_gpu, 1)):
        for gid in range(max(num_gpus, 1)):
            if spawned >= total_slots:
                break
            t = threading.Thread(target=worker, args=(gid, sidx), daemon=False)
            t.start()
            threads.append(t)
            spawned += 1
            time.sleep(2.5)  # Stagger startup so VRAM allocation & cache mmap never spike simultaneously

    for t in threads:
        t.join()


def select_best_cord_contrastive_recipe() -> Tuple[str, Dict[str, str]]:
    """
    Compare all Stage-1 CORD-base Contrastive v2 candidates against 3-module `full`
    and choose the best recipe (highest mean F1, tie-break on lower std & higher entity exact match).
    """
    full_path = LOG_DIR / "cord-base-full_3seed_summary.json"
    full_f1, full_std = _read_summary_metric(full_path, "eval_f1")
    log("======================================================================")
    log(f"[AUTO-SELECT] CORD-base 3-Module Reference (full): F1 = {_fmt_pct(full_f1, full_std)}%")

    scored = []
    for mode, cfg in CONTRASTIVE_V2_RECIPES.items():
        p = LOG_DIR / f"cord-base-{mode}_3seed_summary.json"
        f1_m, f1_s = _read_summary_metric(p, "eval_f1")
        ent_m, _ = _read_summary_metric(p, "eval_seq_entity_exact_match")
        if f1_m is not None:
            delta_str = f"{(f1_m - full_f1)*100:+.2f}%" if full_f1 is not None else "N/A"
            log(
                f"  Candidate {mode:<26s}: F1 = {_fmt_pct(f1_m, f1_s)}% (Δ vs full: {delta_str}) | "
                f"EntityExact = {_fmt_pct(ent_m, 0.0)}%"
            )
            scored.append((f1_m, -(f1_s or 0.0), ent_m or 0.0, mode))

    if scored:
        scored.sort(reverse=True)
        best_mode = scored[0][3]
        best_f1 = scored[0][0]
    else:
        best_mode = "contrastive_v2_sup05"
        best_f1 = None
        log("[WARN] No Stage-1 candidate summaries found; falling back to default contrastive_v2_sup05.")

    recipe_env = {k: v for k, v in CONTRASTIVE_V2_RECIPES[best_mode].items() if k.startswith("CONT_V2_")}
    selection_record = {
        "selected_mode": best_mode,
        "cord_base_full_f1": full_f1,
        "selected_cord_base_f1": best_f1,
        "beats_full": (best_f1 is not None and full_f1 is not None and best_f1 > full_f1),
        "description": CONTRASTIVE_V2_RECIPES[best_mode]["description"],
        "env_overrides": recipe_env,
    }
    RECIPE_JSON_PATH.write_text(json.dumps(selection_record, indent=2), encoding="utf-8")
    STATE["selected_recipe"] = selection_record
    upload_to_gdrive(RECIPE_JSON_PATH, RECIPE_JSON_PATH.name, subfolder=GDRIVE_SUBFOLDER)

    log(f"[AUTO-SELECT] WINNER: {best_mode} -> {recipe_env} (beats_full={selection_record['beats_full']})")
    log("======================================================================")
    return best_mode, recipe_env


def build_stage3_sensitivity_jobs() -> List[Dict]:
    if SUITE_PROFILE == "fast":
        funsd_seeds = "42"
        cord_seeds = "42"
    elif SUITE_PROFILE == "full3":
        funsd_seeds = "42 123 1993"
        cord_seeds = "42 123 1993"
    else:
        # "standard" profile: 3 seeds on FUNSD-base + 2 seeds on CORD-base (~7.4h total overnight on 2x CMP 170HX)
        funsd_seeds = "42 123 1993"
        cord_seeds = "42 123"

    funsd_modes = [
        ("sens_bound_002", "FUNSD-base λ_bound=0.02"),
        ("sens_bound_005", "FUNSD-base λ_bound=0.05"),
        ("sens_bound_010", "FUNSD-base λ_bound=0.10"),
        ("sens_bound_015", "FUNSD-base λ_bound=0.15"),
        ("sens_bound_020", "FUNSD-base λ_bound=0.20"),
        ("sens_bound_030", "FUNSD-base λ_bound=0.30"),
        ("sens_cont_0002", "FUNSD-base λ_cont=0.002"),
        ("sens_cont_0005", "FUNSD-base λ_cont=0.005"),
        ("sens_cont_001",  "FUNSD-base λ_cont=0.01"),
        ("sens_cont_002",  "FUNSD-base λ_cont=0.02"),
        ("sens_cont_003",  "FUNSD-base λ_cont=0.03"),
        ("sens_cont_005",  "FUNSD-base λ_cont=0.05"),
        ("sens_cont_010",  "FUNSD-base λ_cont=0.10"),
        ("sens_tau_005",   "FUNSD-base τ=0.05"),
        ("sens_tau_007",   "FUNSD-base τ=0.07"),
        ("sens_tau_010",   "FUNSD-base τ=0.10"),
        ("sens_tau_015",   "FUNSD-base τ=0.15"),
        ("sens_tau_020",   "FUNSD-base τ=0.20"),
        ("sens_tau_030",   "FUNSD-base τ=0.30"),
    ]

    cord_modes = [
        ("sens_bound_002", "CORD-base λ_bound=0.02"),
        ("sens_bound_005", "CORD-base λ_bound=0.05"),
        ("sens_bound_010", "CORD-base λ_bound=0.10"),
        ("sens_bound_020", "CORD-base λ_bound=0.20"),
        ("sens_bound_030", "CORD-base λ_bound=0.30"),
        ("sens_cont_0002", "CORD-base λ_cont=0.002"),
        ("sens_cont_0005", "CORD-base λ_cont=0.005"),
        ("sens_cont_001",  "CORD-base λ_cont=0.01"),
        ("sens_cont_002",  "CORD-base λ_cont=0.02"),
        ("sens_cont_003",  "CORD-base λ_cont=0.03"),
        ("sens_cont_005",  "CORD-base λ_cont=0.05"),
        ("sens_tau_005",   "CORD-base τ=0.05"),
        ("sens_tau_007",   "CORD-base τ=0.07"),
        ("sens_tau_010",   "CORD-base τ=0.10"),
        ("sens_tau_015",   "CORD-base τ=0.15"),
        ("sens_tau_020",   "CORD-base τ=0.20"),
    ]

    jobs = []
    # Interleave CORD & FUNSD sensitivity points; use eval_steps=150 (CORD) / 200 (FUNSD) to trim eval overhead
    max_len = max(len(funsd_modes), len(cord_modes))
    for i in range(max_len):
        if i < len(cord_modes):
            m, lbl = cord_modes[i]
            jobs.append({
                "id": f"s3_cord_{m}", "dataset": "cord", "variant": "base", "mode": m,
                "seeds": cord_seeds, "label": lbl, "env": {"EVAL_STEPS_OVERRIDE": "150"},
            })
        if i < len(funsd_modes):
            m, lbl = funsd_modes[i]
            jobs.append({
                "id": f"s3_funsd_{m}", "dataset": "funsd", "variant": "base", "mode": m,
                "seeds": funsd_seeds, "label": lbl, "env": {"EVAL_STEPS_OVERRIDE": "200"},
            })
    return jobs


def run_stage4_diagnostics_and_upload() -> bool:
    STATE["pipeline_status"] = "STAGE_4_DIAGNOSTICS_AND_UPLOAD"
    log("**********************************************************************")
    log("ENTERING STAGE 4: CONFUSION MATRICES, SEQUENCE ACCURACY, PLOTS & DRIVE SYNC")
    log("**********************************************************************")

    py_bin = get_python_bin()

    # 1. Confusion Matrix & Accuracy Across Sequence Task Aggregator + Plots
    diag_script = LAYOUT_DIR / "scripts" / "evaluate_confusion_and_sequence_accuracy.py"
    if diag_script.exists():
        try:
            res = subprocess.run(
                [py_bin, str(diag_script), "--logs_dir", str(LOG_DIR)],
                cwd=str(LAYOUT_DIR),
                capture_output=True,
                text=True,
                timeout=600,
            )
            log(f"[DIAGNOSTICS] exit={res.returncode}\n{res.stdout.strip()}\n{res.stderr.strip()}")
        except Exception as e:
            log(f"[WARN] Diagnostics script error: {e}")

    # 2. Span-length bucketed F1 & error breakdown
    span_script = LAYOUT_DIR / "scripts" / "run_span_length_eval.py"
    if span_script.exists():
        try:
            res = subprocess.run([py_bin, str(span_script)], cwd=str(LAYOUT_DIR), capture_output=True, text=True, timeout=600)
            log(f"[SPAN EVAL] exit={res.returncode}\n{res.stdout.strip()}")
        except Exception as e:
            log(f"[WARN] Span length eval error: {e}")

    # 3. Latency & Peak VRAM benchmark (verifies 0 inference overhead of Contrastive v2)
    bench_script = LAYOUT_DIR / "scripts" / "run_latency_vram_benchmark.py"
    if bench_script.exists():
        try:
            res = subprocess.run([py_bin, str(bench_script)], cwd=str(LAYOUT_DIR), capture_output=True, text=True, timeout=600)
            log(f"[BENCHMARK] exit={res.returncode}\n{res.stdout.strip()}")
        except Exception as e:
            log(f"[WARN] Latency benchmark error: {e}")

    # Upload individual diagnostic reports & PNG plots
    for rel in [
        "confusion_and_sequence_accuracy_report.json",
        "confusion_and_sequence_accuracy_summary.md",
        "span_length_and_error_analysis.json",
        "latency_vram_benchmark.json",
    ]:
        p = LOG_DIR / rel
        if p.exists():
            upload_to_gdrive(p, subfolder=GDRIVE_SUBFOLDER)

    plots_dir = LOG_DIR / "plots"
    if plots_dir.exists():
        for png in sorted(plots_dir.glob("*.png")):
            upload_to_gdrive(png, subfolder=GDRIVE_SUBFOLDER)

    # Package full master ZIP archive
    zip_path = WORKSPACE_DIR / "LayoutLMv3_Supervisor_Followup_Results.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for jf in sorted(LOG_DIR.glob("*.json")):
            zf.write(jf, arcname=f"summaries/{jf.name}")
        for md in sorted(LOG_DIR.glob("*.md")):
            zf.write(md, arcname=f"reports/{md.name}")
        if plots_dir.exists():
            for png in sorted(plots_dir.glob("*.png")):
                zf.write(png, arcname=f"plots/{png.name}")
        for cm in sorted(LOG_DIR.glob("*/confusion_and_sequence_metrics.json")):
            zf.write(cm, arcname=f"per_seed_diagnostics/{cm.parent.name}_confusion_seq.json")
        for pred in sorted(LOG_DIR.glob("*/test_predictions.txt")):
            zf.write(pred, arcname=f"predictions/{pred.parent.name}_test_predictions.txt")
        for st in sorted(LOG_DIR.glob("*/trainer_state.json")):
            zf.write(st, arcname=f"trainer_states/{st.parent.name}_trainer_state.json")
        for lf in sorted(Path("/tmp").glob("overnight_*.log")):
            zf.write(lf, arcname=f"logs/{lf.name}")
        if RECIPE_JSON_PATH.exists():
            zf.write(RECIPE_JSON_PATH, arcname=RECIPE_JSON_PATH.name)
        if RUNNER_LOG.exists():
            zf.write(RUNNER_LOG, arcname=RUNNER_LOG.name)

    log(f"[ARCHIVE] Created {zip_path} ({zip_path.stat().st_size / (1024*1024):.2f} MB)")
    zip_ok = upload_to_gdrive(zip_path, zip_path.name, subfolder=GDRIVE_SUBFOLDER)
    snap_ok = write_and_upload_snapshot()
    sheet_ok = sync_supervisor_sheet()

    done_file = WORKSPACE_DIR / "OVERNIGHT_SUPERVISOR_EXPERIMENTS_COMPLETE.txt"
    done_file.write_text(
        "\n".join([
            "======================================================================",
            "LAYOUTLMV3 SUPERVISOR FOLLOW-UP OVERNIGHT SUITE COMPLETE",
            "======================================================================",
            f"Finished at     : {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            f"Elapsed hours   : {elapsed_hours():.2f}h",
            f"Suite profile   : {SUITE_PROFILE}",
            f"Completed jobs  : {len(STATE['completed_jobs'])}",
            f"Failed jobs     : {STATE['failed_jobs']}",
            f"Budget skipped  : {STATE['skipped_due_to_budget']}",
            f"Selected recipe : {json.dumps(STATE.get('selected_recipe'))}",
            f"Master archive  : {zip_path.name} (uploaded={zip_ok})",
            f"Google Sheet    : '{SHEET_TAB_NAME}' (synced={sheet_ok})",
            "======================================================================",
        ]) + "\n",
        encoding="utf-8",
    )
    upload_to_gdrive(done_file, done_file.name, subfolder=GDRIVE_SUBFOLDER)
    return zip_ok and snap_ok


def detect_vast_instance_id() -> Optional[str]:
    if INSTANCE_ID_FILE.exists():
        val = INSTANCE_ID_FILE.read_text(encoding="utf-8").strip()
        if val.isdigit():
            return val
    for env_key in ["VAST_INSTANCE_ID", "CONTAINER_ID", "VAST_CONTAINERLABEL", "CONTAINER_LABEL"]:
        val = os.environ.get(env_key, "").strip()
        if val:
            m = re.search(r"(\d{5,})", val)
            if m:
                return m.group(1)
    return None


def self_destruct_instance():
    STATE["pipeline_status"] = "SELF_DESTRUCTING"
    inst_id = detect_vast_instance_id()
    upload_to_gdrive(RUNNER_LOG, "vast_overnight_runner_final.log", subfolder=GDRIVE_SUBFOLDER, max_retries=2)

    if not AUTO_DESTROY:
        log("[SELF-DESTRUCT] AUTO_DESTROY=0; leaving instance running as requested.")
        return
    if not inst_id:
        log("[WARN] Could not determine Vast.ai instance ID automatically. Set VAST_INSTANCE_ID or destroy manually.")
        return

    api_keys = [
        k.strip()
        for k in [os.environ.get("CONTAINER_API_KEY", ""), os.environ.get("VAST_API_KEY", "")]
        if k.strip()
    ]
    if not api_keys:
        log(f"[WARN] No CONTAINER_API_KEY or VAST_API_KEY found in environment; cannot auto-destroy instance {inst_id}.")
        return

    log(f"[SELF-DESTRUCT] All verified deliverables saved to Google Drive. Destroying Vast.ai instance {inst_id}...")

    # Method 1: vastai CLI (try destroy then stop)
    for key in api_keys:
        for vast_bin in [
            "/opt/instance-tools/bin/vastai",
            "/workspace/miniconda3/envs/layoutlmv3/bin/vastai",
            "vastai",
            "/usr/local/bin/vastai",
        ]:
            for action in ["destroy", "stop"]:
                try:
                    res = subprocess.run(
                        [vast_bin, action, "instance", str(inst_id), "--api-key", key],
                        capture_output=True,
                        text=True,
                        timeout=25,
                    )
                    log(f"[SELF-DESTRUCT CLI] {vast_bin} {action} {inst_id} -> rc={res.returncode} {res.stdout.strip()} {res.stderr.strip()}")
                    if res.returncode == 0:
                        return
                except Exception:
                    pass

    # Method 2: Vast.ai REST API DELETE
    import requests

    for key in api_keys:
        try:
            url = f"https://console.vast.ai/api/v0/instances/{inst_id}/?api_key={key}"
            r = requests.delete(url, timeout=25)
            log(f"[SELF-DESTRUCT REST] DELETE {inst_id} -> {r.status_code} {r.text[:200]}")
            if 200 <= r.status_code < 300:
                return
        except Exception as e:
            log(f"[WARN] REST self-destruct error: {e}")


def main():
    num_gpus = detect_gpu_count()
    min_vram_gb = detect_min_gpu_vram_gb()
    # Automatically use 2 concurrent base jobs per GPU on >=30GB GPUs (e.g. 64GB CMP 170HX -> 4 parallel jobs!)
    eff_base_per_gpu = BASE_JOBS_PER_GPU if (min_vram_gb == 0.0 or min_vram_gb >= 30.0) else 1
    eff_large_per_gpu = LARGE_JOBS_PER_GPU
    inst_id = detect_vast_instance_id()
    log("**********************************************************************")
    log("PC-INDEPENDENT OVERNIGHT VAST.AI RUNNER STARTED (64GB CMP 170HX OPTIMIZED)")
    log(
        f"Profile={SUITE_PROFILE} | GPUs={num_gpus} (min VRAM={min_vram_gb:.1f}GB) | "
        f"BaseJobs/GPU={eff_base_per_gpu} | LargeJobs/GPU={eff_large_per_gpu} | "
        f"InstanceID={inst_id} | MaxWallclock={MAX_WALLCLOCK_HOURS}h | AutoDestroy={AUTO_DESTROY}"
    )
    log("**********************************************************************")

    hb_thread = threading.Thread(target=heartbeat_loop, daemon=True)
    hb_thread.start()

    try:
        # -------- STAGE 1: CORD-base Contrastive v2 Screening (3 seeds, 2 jobs/GPU = 4 parallel!) --------
        stage1_jobs = [
            {"id": "s1_cord_base_baseline",   "dataset": "cord", "variant": "base", "mode": "baseline",                 "seeds": "42 123 1993", "label": "CORD-base Vanilla Baseline (Confusion + SeqAcc)"},
            {"id": "s1_cord_base_full",       "dataset": "cord", "variant": "base", "mode": "full",                     "seeds": "42 123 1993", "label": "CORD-base 3-Module Reference (w/o Contrastive)"},
            {"id": "s1_cord_base_v2_ioa",     "dataset": "cord", "variant": "base", "mode": "contrastive_v2_ioa",       "seeds": "42 123 1993", "label": "CORD-base Contrastive v2 (MLP + IoA + Warmup)"},
            {"id": "s1_cord_base_v2_sup03",   "dataset": "cord", "variant": "base", "mode": "contrastive_v2_sup03",     "seeds": "42 123 1993", "label": "CORD-base Contrastive v2 (SupCon 0.30)"},
            {"id": "s1_cord_base_v2_sup05",   "dataset": "cord", "variant": "base", "mode": "contrastive_v2_sup05",     "seeds": "42 123 1993", "label": "CORD-base Contrastive v2 (SupCon 0.50)"},
            {"id": "s1_cord_base_v2_sup10",   "dataset": "cord", "variant": "base", "mode": "contrastive_v2_sup10",     "seeds": "42 123 1993", "label": "CORD-base Contrastive v2 (SupCon 1.00)"},
            {"id": "s1_cord_base_v2_ent05",   "dataset": "cord", "variant": "base", "mode": "contrastive_v2_ent_sup05", "seeds": "42 123 1993", "label": "CORD-base Contrastive v2 (Entity-Focused + SupCon 0.50)"},
        ]
        run_stage_parallel(
            "STAGE_1_CORD_CONTRASTIVE_V2_SCREENING",
            stage1_jobs,
            num_gpus,
            jobs_per_gpu=eff_base_per_gpu,
        )
        best_mode, winning_env = select_best_cord_contrastive_recipe()

        # Copy winning cord-base summary & confusion JSON as cord-base-contrastive_v2_best for unified reporting
        for suffix in ["_3seed_summary.json", "_confusion_seq_summary.json"]:
            src = LOG_DIR / f"cord-base-{best_mode}{suffix}"
            dst = LOG_DIR / f"cord-base-contrastive_v2_best{suffix}"
            if src.exists():
                shutil.copy2(src, dst)
        for seed in [42, 123, 1993]:
            src_d = LOG_DIR / f"cord-base-{best_mode}-seed{seed}"
            dst_d = LOG_DIR / f"cord-base-contrastive_v2_best-seed{seed}"
            if src_d.exists() and not dst_d.exists():
                shutil.copytree(src_d, dst_d)

        # -------- STAGE 2A: FUNSD-base Core Confirmation (3 seeds, 2 jobs/GPU) --------
        stage2_base_jobs = [
            {"id": "s2_funsd_base_baseline", "dataset": "funsd", "variant": "base", "mode": "baseline",            "seeds": "42 123 1993", "label": "FUNSD-base Baseline (Confusion + SeqAcc)"},
            {"id": "s2_funsd_base_full",     "dataset": "funsd", "variant": "base", "mode": "full",                "seeds": "42 123 1993", "label": "FUNSD-base 3-Module (w/o Contrastive)"},
            {"id": "s2_funsd_base_v2_best",  "dataset": "funsd", "variant": "base", "mode": "contrastive_v2_best", "seeds": "42 123 1993", "label": f"FUNSD-base Winning Contrastive v2 ({best_mode})"},
        ]
        run_stage_parallel(
            "STAGE_2A_FUNSD_BASE_CONFIRMATION",
            stage2_base_jobs,
            num_gpus,
            extra_env=winning_env,
            jobs_per_gpu=eff_base_per_gpu,
        )

        # -------- STAGE 2B: CORD-large & FUNSD-large Core Confirmation (3 seeds, 1 dedicated 64GB GPU/job) --------
        stage2_large_jobs = [
            {"id": "s2_cord_large_full",     "dataset": "cord",  "variant": "large", "mode": "full",                "seeds": "42 123 1993", "label": "CORD-large 3-Module Reference (w/o Contrastive)"},
            {"id": "s2_cord_large_v2_best",  "dataset": "cord",  "variant": "large", "mode": "contrastive_v2_best", "seeds": "42 123 1993", "label": f"CORD-large Winning Contrastive v2 ({best_mode})"},
            {"id": "s2_cord_large_baseline", "dataset": "cord",  "variant": "large", "mode": "baseline",            "seeds": "42 123 1993", "label": "CORD-large Baseline (Confusion + SeqAcc)"},
            {"id": "s2_funsd_large_full",    "dataset": "funsd", "variant": "large", "mode": "full",                "seeds": "42 123 1993", "label": "FUNSD-large 3-Module Reference (w/o Contrastive)"},
            {"id": "s2_funsd_large_v2_best", "dataset": "funsd", "variant": "large", "mode": "contrastive_v2_best", "seeds": "42 123 1993", "label": f"FUNSD-large Winning Contrastive v2 ({best_mode})"},
            {"id": "s2_funsd_large_baseline","dataset": "funsd", "variant": "large", "mode": "baseline",            "seeds": "42 123 1993", "label": "FUNSD-large Baseline (Confusion + SeqAcc)"},
        ]
        run_stage_parallel(
            "STAGE_2B_LARGE_MODELS_CONFIRMATION",
            stage2_large_jobs,
            num_gpus,
            extra_env=winning_env,
            jobs_per_gpu=eff_large_per_gpu,
        )

        # -------- STAGE 3: Expanded Hyperparameter Weight Sensitivity Sweeps (2 jobs/GPU = 4 parallel!) --------
        stage3_jobs = build_stage3_sensitivity_jobs()
        run_stage_parallel(
            "STAGE_3_HYPERPARAMETER_SENSITIVITY",
            stage3_jobs,
            num_gpus,
            extra_env=winning_env,
            jobs_per_gpu=eff_base_per_gpu,
        )

    finally:
        # -------- STAGE 4 & 5: Always generate diagnostics, upload to Drive, and self-destruct cleanly --------
        upload_ok = run_stage4_diagnostics_and_upload()
        STOP_HEARTBEAT.set()
        if upload_ok:
            log("[VERIFIED] Master archive & snapshot confirmed on Google Drive!")
            self_destruct_instance()
        else:
            log("[WARN] Master upload failed verification; retrying snapshot upload before exit (instance preserved).")
            write_and_upload_snapshot()


if __name__ == "__main__":
    main()
