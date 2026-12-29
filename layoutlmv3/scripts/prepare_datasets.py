#!/usr/bin/env python3
# coding=utf-8
# Helper script to download and verify FUNSD and CORD datasets into ./datasets/funsd and ./CORD
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
import zipfile
from pathlib import Path


def download_with_eta(url: str, dest_path: Path, label: str):
    """Download a file from a URL forcing IPv4 via curl -4 -L with fallback to urllib."""
    start_time = time.time()
    print(f"[{label}] Downloading {url} -> {dest_path} ...", flush=True)
    res = subprocess.run(["curl", "-4", "-L", "--retry", "3", "-sS", "-o", str(dest_path), url])
    if res.returncode == 0 and dest_path.exists() and dest_path.stat().st_size > 1000:
        elapsed = max(time.time() - start_time, 1e-3)
        mb = dest_path.stat().st_size / 1e6
        print(f"[{label}] Downloaded {mb:.1f} MB in {elapsed:.1f}s ({mb/elapsed:.1f} MB/s)", flush=True)
        return
    urllib.request.urlretrieve(url, str(dest_path))


def prepare_funsd(project_dir: Path):
    """Ensure FUNSD dataset is present at <project_dir>/datasets/funsd/dataset/{training_data,testing_data}."""
    funsd_dir = Path(os.environ.get("FUNSD_DATA_DIR", str(project_dir / "datasets" / "funsd")))
    train_dir = funsd_dir / "dataset" / "training_data" / "annotations"
    test_dir = funsd_dir / "dataset" / "testing_data" / "annotations"

    if train_dir.is_dir() and test_dir.is_dir():
        n_train = len(list(train_dir.glob("*.json")))
        n_test = len(list(test_dir.glob("*.json")))
        print(f"[FUNSD] Ready at {funsd_dir} (train={n_train}, test={n_test})", flush=True)
        return

    print(f"[FUNSD] Downloading FUNSD dataset to {funsd_dir} ...", flush=True)
    funsd_dir.mkdir(parents=True, exist_ok=True)
    zip_path = funsd_dir / "dataset.zip"
    download_with_eta("https://guillaumejaume.github.io/FUNSD/dataset.zip", zip_path, "FUNSD")
    with zipfile.ZipFile(str(zip_path), "r") as zf:
        zf.extractall(str(funsd_dir))
    zip_path.unlink()
    print(f"[FUNSD] Extracted successfully to {funsd_dir}", flush=True)


def prepare_cord(project_dir: Path):
    """Ensure CORD dataset is present at <project_dir>/CORD/{train,dev,test}/{image,json}."""
    cord_dir = Path(os.environ.get("CORD_DATA_DIR", str(project_dir / "CORD")))
    train_json = cord_dir / "train" / "json"
    dev_json = cord_dir / "dev" / "json"
    test_json = cord_dir / "test" / "json"

    if train_json.is_dir() and dev_json.is_dir() and test_json.is_dir():
        n_train = len(list(train_json.glob("*.json")))
        n_dev = len(list(dev_json.glob("*.json")))
        n_test = len(list(test_json.glob("*.json")))
        if n_train >= 800 and n_dev >= 100 and n_test >= 100:
            print(f"[CORD] Ready at {cord_dir} (train={n_train}, dev={n_dev}, test={n_test})", flush=True)
            return

    print(f"[CORD] Downloading CORD-1k archives to {cord_dir} ...", flush=True)
    tmp_dir = project_dir / "datasets" / "_cord_tmp"
    if tmp_dir.exists():
        shutil.rmtree(str(tmp_dir))
    tmp_dir.mkdir(parents=True, exist_ok=True)

    # Download official CORD-1k parts 1 & 2 directly from Google Drive usercontent
    cord_downloads = [
        (
            "https://drive.usercontent.google.com/download?id=1MqhTbcj-AHXOqYoeoh12aRUwIprzTJYI&export=download&confirm=t",
            tmp_dir / "CORD-1k-001.zip",
            "CORD Part 1 (2.1GB)"
        ),
        (
            "https://drive.usercontent.google.com/download?id=1wYdp5nC9LnHQZ2FcmOoC0eClyWvcuARU&export=download&confirm=t",
            tmp_dir / "CORD-1k-002.zip",
            "CORD Part 2 (187MB)"
        ),
    ]
    for url, zip_target, label in cord_downloads:
        # Download with real-time ETA tracking and extract immediately
        download_with_eta(url, zip_target, label)
        with zipfile.ZipFile(str(zip_target), "r") as zf:
            zf.extractall(str(tmp_dir))
        zip_target.unlink()

    extracted_cord = tmp_dir / "CORD"
    if extracted_cord.is_dir():
        real_cord_dir = cord_dir.resolve()
        if real_cord_dir.exists():
            shutil.rmtree(str(real_cord_dir))
        shutil.move(str(extracted_cord), str(real_cord_dir))
    shutil.rmtree(str(tmp_dir), ignore_errors=True)

    n_train = len(list((cord_dir / "train" / "json").glob("*.json")))
    n_dev = len(list((cord_dir / "dev" / "json").glob("*.json")))
    n_test = len(list((cord_dir / "test" / "json").glob("*.json")))
    print(f"[CORD] Extracted successfully to {cord_dir} (train={n_train}, dev={n_dev}, test={n_test})", flush=True)


def prepare_sroie(project_dir: Path):
    """Ensure SROIE dataset is present at <project_dir>/datasets/sroie/sroie/{train,test}/{images,tagged}."""
    if os.environ.get("SKIP_SROIE", "0") == "1":
        print("[SROIE] Skipped (SKIP_SROIE=1)", flush=True)
        return

    sroie_base = Path(os.environ.get("SROIE_DATA_DIR", str(project_dir / "datasets" / "sroie")))
    for cand in [sroie_base / "sroie", sroie_base]:
        tr_tag = cand / "train" / "tagged"
        te_tag = cand / "test" / "tagged"
        if tr_tag.is_dir() and te_tag.is_dir():
            n_tr = len(list(tr_tag.glob("*.json")))
            n_te = len(list(te_tag.glob("*.json")))
            if n_tr >= 600 and n_te >= 300:
                print(f"[SROIE] Ready at {cand} (train={n_tr}, test={n_te})", flush=True)
                return

    print(f"[SROIE] Downloading SROIE archive (455 MB) to {sroie_base} ...", flush=True)
    sroie_base.mkdir(parents=True, exist_ok=True)
    zip_path = sroie_base / "sroie.zip"
    sroie_url = "https://drive.usercontent.google.com/download?id=1ZyxAw1d-9UvhgNLGRvsJK4gBCMf0VpGD&export=download&confirm=t"
    download_with_eta(sroie_url, zip_path, "SROIE (455MB)")
    with zipfile.ZipFile(str(zip_path), "r") as zf:
        zf.extractall(str(sroie_base))
    zip_path.unlink()

    root = (sroie_base / "sroie") if (sroie_base / "sroie" / "train").is_dir() else sroie_base
    n_tr = len(list((root / "train" / "tagged").glob("*.json")))
    n_te = len(list((root / "test" / "tagged").glob("*.json")))
    print(f"[SROIE] Extracted successfully to {root} (train={n_tr}, test={n_te})", flush=True)


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    prepare_funsd(root)
    prepare_cord(root)
    prepare_sroie(root)

