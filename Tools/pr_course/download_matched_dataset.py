"""Download the pinned public drone dataset into the project's ignored Datasets directory."""
import concurrent.futures
import hashlib
import json
import time
from pathlib import Path
from urllib.parse import quote

import requests

REPO = "Tingwei-0213/drone_dataset_v4"
ROOT = Path(__file__).resolve().parents[2]
DEST = ROOT / "Datasets/drone_dataset_v4"


def main():
    DEST.mkdir(parents=True, exist_ok=True)
    info = requests.get(f"https://huggingface.co/api/datasets/{REPO}", timeout=60)
    info.raise_for_status()
    revision = info.json()["sha"]
    url = f"https://huggingface.co/api/datasets/{REPO}/tree/{revision}?recursive=true&limit=1000"
    entries = []
    while url:
        response = requests.get(url, timeout=60)
        response.raise_for_status()
        entries.extend(response.json())
        url = response.links.get("next", {}).get("url")
    files = [e for e in entries if e["type"] == "file" and (
        e["path"].startswith(("images/train/", "images/val/", "labels/train/", "labels/val/"))
        or e["path"] == "data.yaml")]
    print(f"Pinned revision {revision}: {len(files)} files, {sum(e['size'] for e in files)/1e6:.1f} MB", flush=True)

    def download(entry):
        target = DEST / entry["path"]
        if target.exists() and target.stat().st_size == entry["size"]:
            return entry["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        for attempt in range(5):
            try:
                r = requests.get(f"https://huggingface.co/datasets/{REPO}/resolve/{revision}/{quote(entry['path'])}", timeout=120)
                r.raise_for_status()
                if len(r.content) != entry["size"]:
                    raise ValueError(f"Size mismatch: {entry['path']}")
                temp = target.with_suffix(target.suffix + ".partial")
                temp.write_bytes(r.content)
                temp.replace(target)
                return entry["path"]
            except Exception:
                if attempt == 4:
                    raise
                time.sleep(2 ** attempt)

    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        for i, name in enumerate(pool.map(download, files), 1):
            if i % 100 == 0 or i == len(files):
                print(f"Downloaded {i}/{len(files)}", flush=True)
    manifest = {"repo": REPO, "revision": revision, "files": [
        {"path": e["path"], "size": e["size"], "sha256": hashlib.sha256((DEST/e["path"]).read_bytes()).hexdigest()}
        for e in files]}
    (DEST / "download_manifest.json").write_text(json.dumps(manifest, indent=2))
    print("Dataset verified", flush=True)


if __name__ == "__main__":
    main()
