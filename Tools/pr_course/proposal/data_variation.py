"""Compare released training imagery and test clips with HOG, PCA, and nearest neighbors."""
from collections import Counter
import csv

import cv2
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from scipy.spatial.distance import cdist

from detect import DATA, INPUT, TEST_NAMES, open_video, write_json
from track import analyze
from traditional import read_item
from training_audit import DEST

FRAME_SIZE = (128, 96)
STEP = 15
DIMS = 24
K = 5
CATEGORY_NAMES = {
    "base_v5b": "Outdoor / phone",
    "pov_pos": "Drone-camera positives",
    "pov_neg": "Drone-camera backgrounds",
}
PALETTE = {"test1": "#ce4f32", "test2": "#254dd6", "test3": "#6841a5",
           "base_v5b": "#95a6b8", "pov_pos": "#55a596", "pov_neg": "#b48f52", "val": "#738698"}
PREVIEW_FRAMES = {"test1": (182, 405), "test2": (250, 630), "test3": (100, 260)}
PHONE = "p1118_IMG_8028"


def descriptor(hog, frame):
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    small = cv2.resize(gray, FRAME_SIZE, interpolation=cv2.INTER_AREA)
    return hog.compute(small).ravel()


def training_inputs(hog):
    with (DATA / "SOURCES.csv").open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    split = {key: dict(features=[], category=[], width=[]) for key in ("train", "val")}
    for row in rows:
        name, key = row["image"], row["split"]
        frame, truth = read_item(DATA / "images" / key / (name + ".jpg"))
        split[key]["features"].append(descriptor(hog, frame))
        split[key]["category"].append(row["source"])
        if truth is not None:
            split[key]["width"].append((truth[2] - truth[0]) / frame.shape[1])
    return split


def write_image(path, image, box):
    width = 640 if image.shape[1] >= image.shape[0] else 400
    ratio = width / image.shape[1]
    preview = cv2.resize(image, (width, round(ratio * image.shape[0])), interpolation=cv2.INTER_AREA)
    if box is not None:
        x1, y1, x2, y2 = np.rint(np.array(box[:4]) * ratio).astype(int)
        cv2.rectangle(preview, (x1, y1), (x2, y2), (123, 247, 199), 3, cv2.LINE_AA)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(path), preview, [cv2.IMWRITE_JPEG_QUALITY, 85]):
        raise OSError(f"Could not write {path}")


def test_inputs(hog, name, alias):
    gt, _ = analyze.fuse_gt(str(INPUT / f"gt_dino_{name}.json"))
    features, indices = [], []
    with open_video(name) as capture:
        width = capture.get(cv2.CAP_PROP_FRAME_WIDTH)
        for index in range(len(gt)):
            if not capture.grab():
                raise OSError(f"Cannot read {alias} frame {index}")
            if index % STEP == 0 or index in PREVIEW_FRAMES[alias]:
                ok, frame = capture.retrieve()
                if not ok:
                    raise OSError(f"Cannot decode {alias} frame {index}")
                if index % STEP == 0:
                    features.append(descriptor(hog, frame))
                    indices.append(index)
                if index in PREVIEW_FRAMES[alias]:
                    write_image(DEST / "test_examples" / f"{alias}-{index}.jpg", frame, gt[index])
        if capture.grab():
            raise ValueError(f"{alias} is longer than its labels")
    return dict(features=features, frames=indices,
                width=[(b[2] - b[0]) / width for b in gt if b is not None],
                preview_has_box={index: gt[index] is not None for index in PREVIEW_FRAMES[alias]})


def project(groups):
    train = np.asarray(groups["train"]["features"])
    center, components, eigenvalues = cv2.PCACompute2(train, mean=None, maxComponents=DIMS)
    actual = sum(np.var(train, axis=0, dtype=np.float64))
    for group in groups.values():
        group["pc"] = cv2.PCAProject(np.asarray(group["features"]), center, components)
    return (eigenvalues.ravel() / actual).astype(float)


def distances(groups, dims=DIMS, k=K):
    train = groups["train"]["pc"][:, :dims]
    probes = {label: cdist(group["pc"][:, :dims], train) for label, group in groups.items()
              if label != "train"}
    values = {label: np.partition(matrix, k - 1, axis=1)[:, :k].mean(axis=1)
              for label, matrix in probes.items()}
    threshold = np.quantile(values["val"], .95)
    return values, probes, threshold


def summarize(groups, scores, probes, threshold):
    summary = {}
    for label, group in groups.items():
        summary[label] = dict(hog_samples=len(group["pc"]), annotated_boxes=len(group["width"]),
                              width_q25_q50_q75=np.quantile(group["width"], [.25, .5, .75]).tolist())
        if label in scores:
            nearest = [groups["train"]["category"][i] for i in probes[label].argmin(axis=1)]
            summary[label].update(distance_q25_q50_q75=np.quantile(scores[label], [.25, .5, .75]).tolist(),
                                  count_above_validation_p95=int(np.sum(scores[label] > threshold)),
                                  nearest_training_categories=dict(Counter(nearest)))
        if "frames" in group:
            summary[label].update(frames=group["frames"], preview_has_box=group["preview_has_box"])
    return summary


def plot(groups, explained, scores, threshold):
    fig, (scatter, distance) = plt.subplots(1, 2, figsize=(11.1, 5.05), layout="constrained",
                                            gridspec_kw={"width_ratios": [1.16, 1]})
    fig.suptitle("Visual variation between detector training and test clips", size=15, weight="bold")
    train = groups["train"]
    for key, label in CATEGORY_NAMES.items():
        points = train["pc"][np.asarray(train["category"]) == key]
        scatter.scatter(*points[:, :2].T, s=12, alpha=.32, c=PALETTE[key], linewidths=0,
                        label=label)
    for (label, marker) in zip(TEST_NAMES.values(), ("o", "s", "^")):
        scatter.scatter(*groups[label]["pc"][:, :2].T, marker=marker, c=PALETTE[label],
                        s=24, edgecolors="white", alpha=.78, linewidths=.3, label=label)
    scatter.set(title="First two training-fitted components",
                xlabel=f"PC1 ({explained[0]:.1%} of training variance)",
                ylabel=f"PC2 ({explained[1]:.1%} of training variance)")
    labels = list(scores)
    boxplot = distance.boxplot([scores[label] for label in labels], orientation="horizontal", widths=.53,
                               patch_artist=True, showfliers=False, tick_labels=["Release validation", *labels[1:]],
                               medianprops={"color": "#142134", "linewidth": 1.6})
    for patch, label in zip(boxplot["boxes"], labels):
        patch.set(facecolor=PALETTE[label], alpha=.7, edgecolor=PALETTE[label])
    distance.axvline(threshold, color="#506778", ls="--", lw=1.2, label="Validation 95th percentile")
    distance.invert_yaxis()
    distance.set(title="Distance to the five nearest training images", xlabel="Mean Euclidean distance in 24-PC space")
    training_handles, training_labels = scatter.get_legend_handles_labels()
    distance_handles, distance_labels = distance.get_legend_handles_labels()
    fig.legend(training_handles + distance_handles, training_labels + distance_labels,
               loc="outside lower center", ncol=4, frameon=False, fontsize=8.8, labelspacing=.55)
    for axis in (scatter, distance):
        axis.spines[["top", "right"]].set_visible(False)
        axis.grid(alpha=.18)
        axis.set_axisbelow(True)
    fig.savefig(DEST / "data_variation.png", dpi=185, facecolor="white")
    plt.close(fig)


def run():
    cv2.setNumThreads(1)
    hog = cv2.HOGDescriptor(FRAME_SIZE, (16, 16), (8, 8), (8, 8), 9)
    groups = training_inputs(hog)
    for name, alias in TEST_NAMES.items():
        groups[alias] = test_inputs(hog, name, alias)
        print(f"{alias}: compared {len(groups[alias]['features'])} visual samples", flush=True)
    phone, box = read_item(DATA / "images" / "train" / f"{PHONE}.jpg")
    write_image(DEST / "training_examples" / "phone.jpg", phone, box)
    explained = project(groups)
    scores, probes, threshold = distances(groups)
    summary = summarize(groups, scores, probes, threshold)
    sensitivity = {}
    for dims, k in ((12, 5), (24, 1), (24, 10)):
        alternatives, _, _ = distances(groups, dims=dims, k=k)
        sensitivity[f"{dims}_pcs_{k}_neighbors"] = {
            key: float(np.median(value)) for key, value in alternatives.items()
        }
    write_json(DEST / "data_variation.json", dict(
        protocol=dict(grayscale_size=FRAME_SIZE, hog_length=hog.getDescriptorSize(), train_pca_dims=DIMS,
                      neighbors=K, sample_every_video_frames=STEP, projection="unwhitened",
                      metric="mean Euclidean distance to five training images"),
        training_explained_variance=explained.tolist(), validation_p95_distance=float(threshold),
        summary=summary, sensitivity_median_distances=sensitivity, sample_training_phone=PHONE))
    plot(groups, explained, scores, threshold)


if __name__ == "__main__":
    run()
