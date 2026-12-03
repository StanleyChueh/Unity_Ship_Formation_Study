"""Document the published detector data and compare it against the benchmark videos."""
from collections import Counter
import csv
import json
import re

import cv2
import numpy as np

from detect import DATA, DATA_REV, INPUT, OUT, ROOT, TEST_NAMES, open_video, sha, write_json

DEST = ROOT / "Documentation/PR_Course/final_1120"
SIZE = (64, 36)
REVIEW_AT = .96
EXAMPLES = {
    "outdoor": "v0_real1_00180",
    "pov": "v0_20261119_162922_raw_02808",
    "background": "negpov_v1_20261119_164704_raw_00232",
}


def source_group(image):
    name = image.removeprefix("negpov_")
    if name.startswith("p1118_IMG_"):
        return "p1118_IMG_*"
    return re.sub(r"_\d+$", "", name)


def signature(image):
    gray = cv2.resize(image, SIZE, interpolation=cv2.INTER_AREA)
    vector = gray.ravel().astype(np.float32)
    vector -= vector.mean()
    vector /= max(float(np.linalg.norm(vector)), 1.)
    return gray.tobytes(), vector


def dataset(manifest):
    with manifest.open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    seen = set()
    label_counts = Counter()
    groups, categories = Counter(), Counter()
    by_split = {"train": [], "val": []}
    for row in rows:
        name, split = row["image"], row["split"]
        if name in seen:
            raise ValueError(f"Repeated dataset image {name}")
        seen.add(name)
        image = cv2.imread(str(DATA / "images" / split / f"{name}.jpg"), cv2.IMREAD_GRAYSCALE)
        if image is None:
            raise OSError(f"Missing release image {name}")
        label = (DATA / "labels" / split / f"{name}.txt").read_text().strip()
        label_counts[split, "positive" if label else "background"] += 1
        groups[source_group(name), split] += 1
        categories[row["source"], split] += 1
        by_split[split].append((name, *signature(image)))
    return by_split, groups, categories, label_counts


def video_signatures(name):
    rasters, vectors = [], []
    with open_video(name) as cap:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            base = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            raster, vector = signature(base)
            rasters.append(raster)
            vectors.append(vector)
    return rasters, np.asarray(vectors)


def compare(rasters, vectors, release):
    names, release_rasters, release_vectors = zip(*release)
    scores = vectors @ np.asarray(release_vectors).T
    row, column = np.unravel_index(scores.argmax(), scores.shape)
    reference_rasters = set(release_rasters)
    return dict(exact_normalized_frames=sum(raster in reference_rasters for raster in rasters),
                near_match_candidate_frames=int(np.count_nonzero(scores.max(axis=1) >= REVIEW_AT)),
                max_similarity=float(scores[row, column]), nearest_frame=int(row),
                nearest_release_image=names[column])


def as_rows(counts, key):
    return [dict({key: name}, train=counts[name, "train"], val=counts[name, "val"])
            for name in dict.fromkeys(name for name, _ in counts)]


def export_examples():
    folder = DEST / "training_examples"
    folder.mkdir(parents=True, exist_ok=True)
    for category, name in EXAMPLES.items():
        image = cv2.imread(str(DATA / "images" / "train" / f"{name}.jpg"))
        h, w = image.shape[:2]
        image = cv2.resize(image, (640, round(h * 640 / w)), interpolation=cv2.INTER_AREA)
        h, w = image.shape[:2]
        label = DATA / "labels" / "train" / f"{name}.txt"
        for line in label.read_text().splitlines():
            _, cx, cy, bw, bh = map(float, line.split())
            p1 = round((cx-bw/2)*w), round((cy-bh/2)*h)
            p2 = round((cx+bw/2)*w), round((cy+bh/2)*h)
            cv2.rectangle(image, p1, p2, (123, 247, 199), 3, cv2.LINE_AA)
        path = folder / f"{category}.jpg"
        if not cv2.imwrite(str(path), image, [cv2.IMWRITE_JPEG_QUALITY, 87]):
            raise OSError(f"Could not write {path}")


def run():
    manifest = DATA / "SOURCES.csv"
    report = json.loads((OUT / "report.json").read_text())
    manifest_hash = sha(manifest)
    if manifest_hash != report["training"]["source_manifest_sha256"]:
        raise ValueError("Release manifest differs from the one recorded for the detector fit")
    release, groups, categories, labels = dataset(manifest)
    videos = {}
    for source, alias in TEST_NAMES.items():
        video = INPUT / "videos" / f"{source}.mp4"
        expected = report["videos"][source]
        if sha(video) != expected["video_sha256"]:
            raise ValueError(f"{alias} is not the video used to compute the metrics")
        rasters, vectors = video_signatures(source)
        if len(rasters) != expected["frames"]:
            raise ValueError(f"Unexpected frame count for {alias}")
        manifest_hits = [name for split in release.values() for name, _, _ in split
                         if re.search(rf"(?:^|[^a-z0-9]){re.escape(source.casefold())}(?:$|[^a-z0-9])",
                                      name.casefold())]
        videos[alias] = dict(original=video.name, frames=len(rasters), filename_matches=manifest_hits,
                             sha256=expected["video_sha256"],
                             matches={split: compare(rasters, vectors, items)
                                      for split, items in release.items()})
        print(alias, videos[alias]["matches"], flush=True)
    write_json(DEST / "training_data.json", dict(
        dataset_revision=DATA_REV, manifest_sha256=manifest_hash,
        source_groups=as_rows(groups, "group"), source_categories=as_rows(categories, "category"),
        label_counts={split: {label: labels[split, label] for label in ("positive", "background")}
                      for split in release},
        comparison=dict(size=SIZE, similarity="Pearson correlation of resized grayscale pixels",
                        candidate_threshold=REVIEW_AT),
        test_videos=videos,
    ))
    export_examples()


if __name__ == "__main__":
    cv2.setNumThreads(1)
    run()
