#!/usr/bin/env python3
# coding=utf-8
"""
Turnkey Autonomous Vast.ai Orchestrator for Examiner-Revision Follow-Up Experiments.

Runs completely unattended inside tmux/nohup on 2x NVIDIA A100 (or any 1x/2x CUDA GPU):
  Stage 1 — Leakage-Free Progressive Ablation (FUNSD & CORD, Base & Large, 3 seeds):
      Modes: baseline -> scm_only -> scm_hpe -> full (3-mod) -> contrastive_v2_best (4-mod)
      Protocol: USE_HELDOUT_VAL=1 (FUNSD 85/15 train/val -> untouched 50 test;
                CORD official 100 dev -> untouched 100 test).
      Saves best_model checkpoints on base (seed 42) for OCR stress testing.

  Stage 2 — Third Benchmark Dataset: SROIE (ICDAR 2019 Scanned Receipts, 3 seeds):
      Protocol: 90/10 train/val (563 train / 63 val -> untouched 347 test).
      Runs base & large across baseline, scm_only, full, and contrastive_v2_best.

  Stage 3 — Diagnostics, 5-Stage Computational Profiling & OCR Stress Test:
      - scripts/run_latency_vram_benchmark.py (5 progressive stages, base & large)
      - scripts/run_span_length_eval.py (FUNSD, CORD, SROIE + 4+ combined bucket)
      - scripts/run_ocr_stress_test.py (skew 0-15 deg & col merge 0-50% w/ & w/o fallback)

  Stage 4 — Archive & Auto-Sync:
      Packages Examiner_FollowUp_All_Results.zip (summaries, cleanval JSONs, final-step JSONs,
      diagnostics, stress test reports, logs) and uploads to Google Drive + Sheets.
      Optionally auto-destroys the Vast.ai instance when AUTO_DESTROY=1.
"""
import base64
import datetime
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import zipfile
from pathlib import Path
from typing import Dict, List, Optional

WEBHOOK_URL = os.environ.get(
    "WEBHOOK_URL",
    "https://script.google.com/macros/s/AKfycbyTnMY4wH9BwXUeNKKWqUdL_BClo-8ai76o70kQM0sT-nh7wv9oN64BpumGGAoalhSM1w/exec",
)
GDRIVE_SUBFOLDER = os.environ.get("GDRIVE_SUBFOLDER", "Experiments & Logs")
MAX_WALLCLOCK_HOURS = float(os.environ.get("MAX_WALLCLOCK_HOURS", "10.0"))
AUTO_DESTROY = os.environ.get("AUTO_DESTROY", "1").strip() in ("1", "true", "True", "yes")
OFFLINE_MODE = os.environ.get("OFFLINE_MODE", "0").strip() in ("1", "true", "True", "yes")
BASE_JOBS_PER_GPU = int(os.environ.get("BASE_JOBS_PER_GPU", "2"))
LARGE_JOBS_PER_GPU = int(os.environ.get("LARGE_JOBS_PER_GPU", "1"))
CELL_TIMEOUT_SEC = int(os.environ.get("CELL_TIMEOUT_SEC", "10800"))
SLOTS_PER_GPU = max(1, BASE_JOBS_PER_GPU)


def _default_workspace_dir() -> Path:
    env_ws = os.environ.get("WORKSPACE_DIR")
    if env_ws:
        return Path(env_ws)
    shm = Path("/dev/shm")
    if shm.is_dir():
        try:
            free_gb = shutil.disk_usage(str(shm)).free / (1024 ** 3)
            if free_gb >= 30.0:
                return shm / "examiner_ws"
        except Exception:
            pass
    return Path("/workspace")


WORKSPACE_DIR = _default_workspace_dir()
TMP_DIR = Path(os.environ.get("TMPDIR", "/dev/shm/tmp" if Path("/dev/shm").is_dir() else "/tmp"))
TMP_DIR.mkdir(parents=True, exist_ok=True)
REPO_DIR = Path(os.environ.get("REPO_DIR", str(WORKSPACE_DIR / "layoutlmv3-1")))
LAYOUT_DIR = REPO_DIR / "layoutlmv3"
LOG_DIR = LAYOUT_DIR / "logs"
CLEANVAL_DIR = LOG_DIR / "cleanval"
RUNNER_LOG = WORKSPACE_DIR / "vast_examiner_runner.log"
LIVE_STATUS_PATH = WORKSPACE_DIR / "live_examiner_status.json"
INSTANCE_ID_FILE = WORKSPACE_DIR / "vast_instance_id.txt"

LOG_LOCK = threading.RLock()
STATE = {
    "pipeline_status": "INITIALIZING",
    "start_time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    "start_epoch": time.time(),
    "completed_jobs": [],
    "failed_jobs": [],
    "skipped_due_to_budget": [],
    "active_workers": {},
}

# Verified winning contrastive hyperparameters from prior CORD screening
WINNING_CONT_ENV = {
    "CONT_V2_SUP_WEIGHT": os.environ.get("CONT_V2_SUP_WEIGHT", "1.00"),
    "CONT_V2_ENTITY_ONLY": os.environ.get("CONT_V2_ENTITY_ONLY", "False"),
    "CONT_V2_LR": os.environ.get("CONT_V2_LR", "1e-4"),
    "CONT_V2_WARMUP": os.environ.get("CONT_V2_WARMUP", "0.15"),
    "CONT_V2_TAU": os.environ.get("CONT_V2_TAU", "0.10"),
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


def has_budget() -> bool:
    return (MAX_WALLCLOCK_HOURS * 3600.0 - (time.time() - STATE["start_epoch"])) > 1200.0


def detect_gpu_count() -> int:
    try:
        r = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True, timeout=5)
        if r.returncode == 0:
            lines = [ln for ln in r.stdout.strip().splitlines() if ln.strip().startswith("GPU ")]
            if lines:
                return len(lines)
    except Exception:
        pass
    return 1


def write_status():
    with LOG_LOCK:
        try:
            STATE["elapsed_hours"] = round(elapsed_hours(), 3)
            tmp = LIVE_STATUS_PATH.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(STATE, indent=2), encoding="utf-8")
            os.replace(tmp, LIVE_STATUS_PATH)
        except Exception:
            pass


def upload_to_gdrive(file_path: Path, subfolder: str = GDRIVE_SUBFOLDER, max_retries: int = 5) -> bool:
    if OFFLINE_MODE or not file_path.exists():
        return file_path.exists()
    import requests

    payload = {
        "action": "upload_pdf",
        "filename": file_path.name,
        "subfolder": subfolder,
        "pdfBase64": base64.b64encode(file_path.read_bytes()).decode("utf-8"),
    }
    for attempt in range(1, max_retries + 1):
        try:
            r = requests.post(WEBHOOK_URL, json=payload, timeout=180)
            compact = r.text.replace(" ", "").lower()
            if r.status_code == 200 and ('"status":"ok"' in compact or '"status":"success"' in compact):
                log(f"[UPLOAD OK] {file_path.name} -> Google Drive ({subfolder})")
                return True
            log(f"[UPLOAD RETRY {attempt}] {file_path.name}: HTTP {r.status_code} {r.text[:160]}")
        except Exception as e:
            log(f"[UPLOAD RETRY {attempt}] {file_path.name}: {e}")
        time.sleep(min(30, 5 * attempt))
    return False


def get_python_bin() -> str:
    for c in [
        "/venv/main/bin/python",
        "/workspace/miniconda3/envs/layoutlmv3/bin/python",
        "/opt/miniforge3/envs/layoutlmv3/bin/python",
        sys.executable,
    ]:
        if Path(c).exists():
            return c
    return sys.executable


def _read_proc_or_etc_env(var_name: str) -> str:
    val = os.environ.get(var_name, "").strip()
    if val:
        return val
    try:
        raw = Path("/proc/1/environ").read_bytes().decode("utf-8", errors="ignore")
        for entry in raw.split("\x00"):
            if entry.startswith(f"{var_name}="):
                return entry.split("=", 1)[1].strip()
    except Exception:
        pass
    try:
        for line in Path("/etc/environment").read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if line.startswith(f"{var_name}="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except Exception:
        pass
    return ""


def run_job(job: Dict, gpu_id: int) -> bool:
    jid = job["id"]
    env = os.environ.copy()
    env.update(WINNING_CONT_ENV)
    env["CUDA_VISIBLE_DEVICES"] = str(gpu_id)
    env["USE_HELDOUT_VAL"] = "1"
    env["CLEANVAL_LOG_SUBDIR"] = "1"
    env["SEEDS_OVERRIDE"] = job.get("seeds", "42 123 1993")
    env["SAVE_BEST_CHECKPOINT"] = "1" if job.get("save_ckpt", False) else "0"
    env["SHARED_HF_CACHE"] = os.environ.get("SHARED_HF_CACHE", "/dev/shm/hf_shared_cache")
    env["PRETOKENIZED_PT_DIR"] = os.environ.get("PRETOKENIZED_PT_DIR", "/dev/shm/pretokenized_pt")
    env["HF_HOME"] = os.environ.get("HF_HOME", "/dev/shm/hf_home")
    env["HF_DATASETS_TRUST_REMOTE_CODE"] = "1"
    env["TMPDIR"] = str(TMP_DIR)
    if job["dataset"] in ("cord", "sroie"):
        env["CONT_V2_LAMBDA"] = "0.015"
    else:
        env["CONT_V2_LAMBDA"] = "0.03"
    if job["dataset"] == "sroie":
        env["SROIE_WORD_LEVEL_BOXES"] = os.environ.get("SROIE_WORD_LEVEL_BOXES", "1")

    log_path = TMP_DIR / f"examiner_{jid}.log"
    cmd = ["bash", "scripts/run_ablation_suite.sh", job["dataset"], job["variant"], job["mode"]]
    log(f"[START GPU {gpu_id}] {jid}: {' '.join(cmd)}")
    STATE["active_workers"][f"gpu{gpu_id}_{jid}"] = {"job_id": jid, "started_at": time.time()}
    write_status()

    t0 = time.time()
    ok = False
    try:
        with open(log_path, "w", encoding="utf-8") as lf:
            proc = subprocess.Popen(cmd, cwd=str(LAYOUT_DIR), env=env, stdout=lf, stderr=subprocess.STDOUT)
            rc = proc.wait(timeout=CELL_TIMEOUT_SEC)
        ok = (rc == 0)
        log(f"[{'DONE' if ok else 'FAIL'} GPU {gpu_id}] {jid} rc={rc} elapsed={time.time()-t0:.1f}s")
    except subprocess.TimeoutExpired:
        proc.kill()
        log(f"[TIMEOUT GPU {gpu_id}] {jid} exceeded {CELL_TIMEOUT_SEC}s")
    except Exception as e:
        log(f"[ERROR GPU {gpu_id}] {jid}: {e}")
    finally:
        STATE["active_workers"].pop(f"gpu{gpu_id}_{jid}", None)
        if ok:
            STATE["completed_jobs"].append(jid)
        else:
            STATE["failed_jobs"].append(jid)
        write_status()
    return ok


def _upload_partial_progress_async():
    """Package completed summaries into Examiner_FollowUp_Partial_Progress.zip and upload in background."""
    def _worker():
        try:
            zp = WORKSPACE_DIR / "Examiner_FollowUp_Partial_Progress.zip"
            tmp_zp = WORKSPACE_DIR / "Examiner_FollowUp_Partial_Progress.zip.tmp"
            with zipfile.ZipFile(tmp_zp, "w", zipfile.ZIP_DEFLATED) as zf:
                if CLEANVAL_DIR.exists():
                    for p in sorted(CLEANVAL_DIR.glob("*_summary.json")):
                        zf.write(p, arcname=f"cleanval/{p.name}")
                if LIVE_STATUS_PATH.exists():
                    zf.write(LIVE_STATUS_PATH, arcname=LIVE_STATUS_PATH.name)
            os.replace(tmp_zp, zp)
            upload_to_gdrive(zp, max_retries=3)
        except Exception as e:
            log(f"[PARTIAL BACKUP WARN] {e}")

    threading.Thread(target=_worker, daemon=True).start()


def run_unified_slot_scheduler(jobs: List[Dict], num_gpus: int, slots_per_gpu: int, allow_retry: bool = True):
    """
    Unified dynamic VRAM-slot scheduler across all GPUs with ZERO stage-barrier idle time:
      - `base` jobs consume 1 slot  (e.g., 2 concurrent base jobs per 64GB GPU = 4 parallel!)
      - `large` jobs consume all `slots_per_gpu` slots (1 dedicated 64GB GPU per large job!)
    All base jobs are queued first, followed by all large jobs. As soon as a GPU finishes its
    last base job and frees all slots, it immediately pulls the first large job.
    """
    log(
        f"\n================ UNIFIED_VRAM_SLOT_SCHEDULER "
        f"({len(jobs)} jobs | GPUs={num_gpus} | slots/GPU={slots_per_gpu}) ================"
    )
    STATE["pipeline_status"] = "RUNNING_UNIFIED_QUEUE"
    write_status()

    cond = threading.Condition()
    pending = list(jobs)
    free_slots = [slots_per_gpu for _ in range(num_gpus)]
    active_count = 0
    last_backup_count = 0

    def _run_and_release(job: Dict, gpu_id: int, need_slots: int):
        nonlocal active_count, last_backup_count
        try:
            run_job(job, gpu_id)
        finally:
            with cond:
                free_slots[gpu_id] += need_slots
                active_count -= 1
                done_now = len(STATE["completed_jobs"])
                if done_now >= last_backup_count + 6:
                    last_backup_count = done_now
                    _upload_partial_progress_async()
                cond.notify_all()

    threads: List[threading.Thread] = []
    with cond:
        while pending or active_count > 0:
            if not has_budget():
                for rem in pending:
                    STATE["skipped_due_to_budget"].append(rem["id"])
                pending.clear()
                if active_count == 0:
                    break
                cond.wait(timeout=5.0)
                continue

            dispatched = False
            for idx, job in enumerate(list(pending)):
                need = slots_per_gpu if job["variant"] == "large" else 1
                # Prefer the GPU with the most free slots (and lowest index on ties)
                cand = [g for g in range(num_gpus) if free_slots[g] >= need]
                if not cand:
                    continue
                gpu_id = max(cand, key=lambda g: (free_slots[g], -g))
                pending.pop(idx)
                free_slots[gpu_id] -= need
                active_count += 1
                t = threading.Thread(target=_run_and_release, args=(job, gpu_id, need), daemon=True)
                t.start()
                threads.append(t)
                dispatched = True
                break

            if not dispatched:
                cond.wait(timeout=5.0)

    for t in threads:
        t.join()

    # Retry failed jobs once if budget remains
    if allow_retry and STATE["failed_jobs"] and has_budget():
        failed_ids = set(STATE["failed_jobs"])
        retry_jobs = [j for j in jobs if j["id"] in failed_ids]
        if retry_jobs:
            log(f"[RETRY] Re-running {len(retry_jobs)} failed job(s) once: {[j['id'] for j in retry_jobs]}")
            STATE["failed_jobs"] = []
            write_status()
            run_unified_slot_scheduler(retry_jobs, num_gpus, slots_per_gpu, allow_retry=False)


def run_stage3_and_upload() -> bool:
    STATE["pipeline_status"] = "STAGE_3_DIAGNOSTICS_AND_UPLOAD"
    write_status()
    py = get_python_bin()

    common_env = os.environ.copy()
    common_env["HF_HOME"] = os.environ.get("HF_HOME", "/dev/shm/hf_home")
    common_env["HF_DATASETS_CACHE"] = os.environ.get("SHARED_HF_CACHE", "/dev/shm/hf_shared_cache")
    common_env["HF_DATASETS_TRUST_REMOTE_CODE"] = "1"
    common_env["TMPDIR"] = str(TMP_DIR)

    # 1. 5-stage parameter / latency / throughput / VRAM benchmark
    bench_script = LAYOUT_DIR / "scripts" / "run_latency_vram_benchmark.py"
    if bench_script.exists():
        res = subprocess.run([py, str(bench_script)], cwd=str(LAYOUT_DIR), env=common_env, capture_output=True, text=True, timeout=600)
        log(f"[BENCHMARK] rc={res.returncode}\n{res.stdout.strip()}")

    # 2. Multi-dataset span-length evaluation (FUNSD, CORD, SROIE + 4+ bucket)
    span_env = common_env.copy()
    span_env["SPAN_LOGS_DIR"] = str(CLEANVAL_DIR)
    span_script = LAYOUT_DIR / "scripts" / "run_span_length_eval.py"
    if span_script.exists():
        res = subprocess.run([py, str(span_script)], cwd=str(LAYOUT_DIR), env=span_env, capture_output=True, text=True, timeout=600)
        log(f"[SPAN EVAL] rc={res.returncode}\n{res.stdout.strip()}")

    # 3. OCR skew & cross-column merging stress test + adaptive geometric fallback
    stress_script = LAYOUT_DIR / "scripts" / "run_ocr_stress_test.py"
    if stress_script.exists():
        res = subprocess.run([py, str(stress_script)], cwd=str(LAYOUT_DIR), env=common_env, capture_output=True, text=True, timeout=1800)
        log(f"[STRESS TEST] rc={res.returncode}\n{res.stdout.strip()}")

    # 4. Package Examiner_FollowUp_All_Results.zip
    zip_path = WORKSPACE_DIR / "Examiner_FollowUp_All_Results.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for base, prefix in [(LOG_DIR, "logs"), (CLEANVAL_DIR, "cleanval")]:
            if not base.exists():
                continue
            for p in sorted(base.rglob("*")):
                if p.is_file() and p.suffix in (".json", ".md", ".txt", ".png"):
                    # Skip huge binaries / checkpoints
                    if p.stat().st_size > 25 * 1024 * 1024:
                        continue
                    rel = p.relative_to(base)
                    zf.write(p, arcname=f"{prefix}/{rel}")
        for log_root in sorted({TMP_DIR, Path("/tmp")}):
            if log_root.exists():
                for lf in sorted(log_root.glob("examiner_*.log")):
                    zf.write(lf, arcname=f"worker_logs/{lf.name}")
        if RUNNER_LOG.exists():
            zf.write(RUNNER_LOG, arcname=RUNNER_LOG.name)
        if LIVE_STATUS_PATH.exists():
            zf.write(LIVE_STATUS_PATH, arcname=LIVE_STATUS_PATH.name)

    log(f"[ARCHIVE] Created {zip_path} ({zip_path.stat().st_size / (1024 * 1024):.2f} MB)")
    ok = upload_to_gdrive(zip_path)
    for extra in [LOG_DIR / "ocr_stress_test_results.md", LOG_DIR / "latency_vram_benchmark.json"]:
        if extra.exists():
            upload_to_gdrive(extra)
    return ok


def detect_instance_id() -> Optional[str]:
    if INSTANCE_ID_FILE.exists():
        v = INSTANCE_ID_FILE.read_text(encoding="utf-8").strip()
        if v.isdigit():
            return v
    for k in ["VAST_INSTANCE_ID", "CONTAINER_ID", "VAST_CONTAINERLABEL", "CONTAINER_LABEL"]:
        v = _read_proc_or_etc_env(k)
        m = re.search(r"(\d{5,})", v)
        if m:
            return m.group(1)
    return None


def self_destruct():
    if not AUTO_DESTROY:
        log("[SELF-DESTRUCT] AUTO_DESTROY=0; leaving instance running.")
        return
    inst_id = detect_instance_id()
    key = _read_proc_or_etc_env("CONTAINER_API_KEY") or _read_proc_or_etc_env("VAST_API_KEY")
    if not inst_id or not key:
        log(f"[WARN] Missing instance ID ({inst_id}) or API key; destroy manually.")
        return
    import requests

    try:
        r = requests.delete(f"https://console.vast.ai/api/v0/instances/{inst_id}/?api_key={key}", timeout=25)
        log(f"[SELF-DESTRUCT] DELETE {inst_id} -> HTTP {r.status_code}")
    except Exception as e:
        log(f"[WARN] Self-destruct REST call failed: {e}")


def main():
    num_gpus = detect_gpu_count()
    log(
        f"[EXAMINER RUNNER] GPUs={num_gpus} | Base/GPU={BASE_JOBS_PER_GPU} | "
        f"Large/GPU={LARGE_JOBS_PER_GPU} | MaxHours={MAX_WALLCLOCK_HOURS} | AutoDestroy={AUTO_DESTROY}"
    )

    try:
        all_jobs = [
            # All 14 `base` jobs first (1 slot each -> 4 concurrent across 2x 64GB CMP 170HX!)
            {"id": "funsd_base_baseline", "dataset": "funsd", "variant": "base", "mode": "baseline",            "save_ckpt": True},
            {"id": "funsd_base_scm",      "dataset": "funsd", "variant": "base", "mode": "scm_only",            "save_ckpt": True},
            {"id": "funsd_base_scm_hpe",  "dataset": "funsd", "variant": "base", "mode": "scm_hpe"},
            {"id": "funsd_base_full",     "dataset": "funsd", "variant": "base", "mode": "full"},
            {"id": "funsd_base_4mod",     "dataset": "funsd", "variant": "base", "mode": "contrastive_v2_best", "save_ckpt": True},
            {"id": "cord_base_baseline",  "dataset": "cord",  "variant": "base", "mode": "baseline",            "save_ckpt": True},
            {"id": "cord_base_scm",       "dataset": "cord",  "variant": "base", "mode": "scm_only",            "save_ckpt": True},
            {"id": "cord_base_scm_hpe",   "dataset": "cord",  "variant": "base", "mode": "scm_hpe"},
            {"id": "cord_base_full",      "dataset": "cord",  "variant": "base", "mode": "full"},
            {"id": "cord_base_4mod",      "dataset": "cord",  "variant": "base", "mode": "contrastive_v2_best", "save_ckpt": True},
            {"id": "sroie_base_baseline", "dataset": "sroie", "variant": "base", "mode": "baseline"},
            {"id": "sroie_base_scm",      "dataset": "sroie", "variant": "base", "mode": "scm_only"},
            {"id": "sroie_base_full",     "dataset": "sroie", "variant": "base", "mode": "full"},
            {"id": "sroie_base_4mod",     "dataset": "sroie", "variant": "base", "mode": "contrastive_v2_best"},
            # All 14 `large` jobs next (all slots per GPU -> 1 dedicated GPU per job, zero stage barrier!)
            {"id": "funsd_large_baseline", "dataset": "funsd", "variant": "large", "mode": "baseline"},
            {"id": "funsd_large_scm",      "dataset": "funsd", "variant": "large", "mode": "scm_only"},
            {"id": "funsd_large_scm_hpe",  "dataset": "funsd", "variant": "large", "mode": "scm_hpe"},
            {"id": "funsd_large_full",     "dataset": "funsd", "variant": "large", "mode": "full"},
            {"id": "funsd_large_4mod",     "dataset": "funsd", "variant": "large", "mode": "contrastive_v2_best"},
            {"id": "cord_large_baseline",  "dataset": "cord",  "variant": "large", "mode": "baseline"},
            {"id": "cord_large_scm",       "dataset": "cord",  "variant": "large", "mode": "scm_only"},
            {"id": "cord_large_scm_hpe",   "dataset": "cord",  "variant": "large", "mode": "scm_hpe"},
            {"id": "cord_large_full",      "dataset": "cord",  "variant": "large", "mode": "full"},
            {"id": "cord_large_4mod",      "dataset": "cord",  "variant": "large", "mode": "contrastive_v2_best"},
            {"id": "sroie_large_baseline", "dataset": "sroie", "variant": "large", "mode": "baseline"},
            {"id": "sroie_large_scm",      "dataset": "sroie", "variant": "large", "mode": "scm_only"},
            {"id": "sroie_large_full",     "dataset": "sroie", "variant": "large", "mode": "full"},
            {"id": "sroie_large_4mod",     "dataset": "sroie", "variant": "large", "mode": "contrastive_v2_best"},
        ]
        run_unified_slot_scheduler(all_jobs, num_gpus, SLOTS_PER_GPU)
    finally:
        ok = run_stage3_and_upload()
        STATE["pipeline_status"] = "COMPLETE" if ok else "COMPLETE_UPLOAD_WARN"
        write_status()
        if ok:
            self_destruct()


if __name__ == "__main__":
    main()
