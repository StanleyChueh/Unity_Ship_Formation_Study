"""Generate same-frame detector predictions for the proposal videos."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "Datasets/yolov8s-drone-1120"
INPUT = ROOT / "Experiments/PR_Course/drone"
OUT = ROOT / "Experiments/PR_Course/final_1120"
VIDEOS = ("testv4", "img7888", "img7923")
TEST_NAMES = {video: f"test{index}" for index, video in enumerate(VIDEOS, 1)}
DATA_REV = "96dad3b4615f596f07475f31776b40e5d75434b2"
MODEL_REV = "5fb683cf2bc5947de1f412b1ac16a801c3546c36"
MODEL_SHA256 = "26a6a4f0a06705479e4654553ffe60be8c5b7082c58aa5fbd0ce18dbf6f1f55c"


def sha(path):
    with path.open("rb") as stream:
        digest = sha256()
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
        return digest.hexdigest()


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, allow_nan=False) + "\n")
    temp.replace(path)


@contextmanager
def open_video(name):
    cap = cv2.VideoCapture(str(INPUT / "videos" / f"{name}.mp4"))
    try:
        if not cap.isOpened():
            raise OSError(f"Cannot open {name}")
        yield cap
    finally:
        cap.release()


def yolo_detector(weights, threads, device):
    import torch
    from ultralytics import YOLO

    torch.set_num_threads(threads)
    model = YOLO(str(weights))

    def detect(frame):
        result = model.predict(frame, device=device, imgsz=960, conf=0.001,
                               iou=0.45, max_det=100, verbose=False)[0]
        rows = result.boxes.data.cpu().numpy()
        return rows[:, :5].tolist(), result.speed

    return detect


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("method", choices=("yolo", "traditional"))
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--device", default="cpu")
    parser.add_argument("--videos", nargs="+", choices=VIDEOS, default=VIDEOS)
    parser.add_argument("--validation", action="store_true", help="Predict the 222 release validation images")
    args = parser.parse_args()
    cv2.setNumThreads(args.threads)
    if args.method == "yolo":
        weights = DATA / "1120best.pt"
        if sha(weights) != MODEL_SHA256:
            raise ValueError("1120best.pt does not match the pinned checkpoint")
        detector = yolo_detector(weights, args.threads, args.device)
    else:
        from traditional import load_detector

        weights = OUT / "traditional.npz"
        detector = load_detector(weights)
    model_hash = sha(weights)
    if args.validation:
        from traditional import read_item

        filenames = sorted((DATA / "images/val").glob("*.jpg"))
        if len(filenames) != 222:
            raise ValueError(f"Expected 222 validation images, found {len(filenames)}")
        rows = []
        for path in filenames:
            frame, gt = read_item(path)
            rows.append(dict(image=path.name, W=frame.shape[1], H=frame.shape[0],
                             truth=None if gt is None else gt.tolist(), boxes=detector(frame)[0]))
        write_json(OUT / f"validation_{args.method}.json", dict(rows=rows, model_sha256=model_hash))
        print(f"{args.method}: saved {len(rows)} validation predictions", flush=True)
        return
    for name in args.videos:
        frames = []
        ref = INPUT / f"gt_dino_{name}.json"
        expected = len(json.loads(ref.read_text())["frames"])
        video_hash = sha(INPUT / "videos" / f"{name}.mp4")
        with open_video(name) as cap:
            fps = cap.get(cv2.CAP_PROP_FPS)
            while True:
                ok, frame = cap.read()
                if not ok:
                    break
                height, width = frame.shape[:2]
                frames.append(detector(frame)[0])
                if len(frames) % 150 == 0:
                    print(f"{args.method} {name}: {len(frames)}/{expected}", flush=True)
        if len(frames) != expected:
            raise ValueError(f"{name}: {len(frames)} decoded frames, {expected} reference frames")
        write_json(OUT / f"{args.method}_{name}.json",
                   dict(W=width, H=height, fps=fps, frames=frames, model_sha256=model_hash,
                        video_sha256=video_hash))
        print(f"{args.method} {name}: saved {len(frames)} frames", flush=True)


if __name__ == "__main__":
    main()
