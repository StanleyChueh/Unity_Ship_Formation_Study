"""MLE of the process noise Q (and label noise) from the human-checked label trajectories of the YOLO training videos.

The tracker's KF (track.py make_kf) is, per axis:
    centre  cx, cy : constant velocity   p_k = p_{k-1} + v_{k-1} + w_p ,  v_k = v_{k-1} + w_v
    size    w, h   : random walk         s_k = s_{k-1} + w_s
Velocity is never labelled, so Q has no closed form here. Instead the labels are treated as noisy
measurements of that model (label noise sigma^2) and Q, sigma^2 are found by maximising the exact
Gaussian likelihood of the label sequence (prediction-error decomposition, the KF innovations):
    ln L = -1/2 sum_k [ ln S_k + nu_k^2 / S_k ]
Frames without a label (other split, rejected, weak) are predict-only steps.

Two versions: pixels, and normalised by the drone size s = max(label w, h) (Q_k = q * s_k^2), because
the same physical motion moves a near (big) drone more pixels than a far one.

Usage: python fit_Q.py SPLITS OUT.json        (SPLITS = train | train,val)
"""
import glob, json, os, re, sys
import numpy as np
from scipy.optimize import minimize

SPLITS, OUT = sys.argv[1].split(","), sys.argv[2]
DS = str(__import__("pathlib").Path(__file__).resolve().parents[3]/"Datasets/drone_dataset_v4")
W, H = 1920, 1080

tracks = {}
for sp in SPLITS:
    for q in glob.glob(f"{DS}/labels/{sp}/*.txt"):
        v = open(q).read().split()
        if len(v) < 5:
            continue
        vid, f = re.search(r"(v0_real\d)_(\d+)\.txt$", q).groups()
        tracks.setdefault(vid, {})[int(f)] = np.array(list(map(float, v[1:5]))) * [W, H, W, H]
seqs = {}
for vid, d in tracks.items():
    n = max(d) + 1
    Z = np.full((n, 4), np.nan)
    for f, b in d.items():
        Z[f] = b
    seqs[vid] = Z
    print(f"{vid}: {len(d)} labelled frames of {n}")


def nll_cv(params, z, s):
    """Constant-velocity KF on one axis. params = log(q_p, q_v, sigma2); z, s per frame (nan = no label)."""
    qp, qv, r = np.exp(params)
    x, P = None, None
    out, nk = 0.0, 0
    for zk, sk in zip(z, s):
        if x is None:
            if np.isnan(zk):
                continue
            x, P = np.array([zk, 0.0]), np.diag([r * sk * sk, 1e4])     # first label starts the track, v diffuse
            continue
        x = np.array([x[0] + x[1], x[1]])
        P = np.array([[P[0, 0] + 2 * P[0, 1] + P[1, 1], P[0, 1] + P[1, 1]], [P[0, 1] + P[1, 1], P[1, 1]]])
        P = P + np.diag([qp, qv]) * sk * sk
        if np.isnan(zk):
            continue
        S = P[0, 0] + r * sk * sk
        nu = zk - x[0]
        if nk >= 2:                      # skip the first innovations while velocity is still diffuse
            out += 0.5 * (np.log(S) + nu * nu / S)
        nk += 1
        K = P[:, 0] / S
        x = x + K * nu
        P = P - np.outer(K, P[0, :])
    return out


def nll_rw(params, z, s):
    """Random-walk KF on one axis (box size). params = log(q_s, sigma2)."""
    qs, r = np.exp(params)
    x, P, out, nk = None, None, 0.0, 0
    for zk, sk in zip(z, s):
        if x is None:
            if np.isnan(zk):
                continue
            x, P = zk, r * sk * sk
            continue
        P = P + qs * sk * sk
        if np.isnan(zk):
            continue
        S = P + r * sk * sk
        nu = zk - x
        if nk >= 1:
            out += 0.5 * (np.log(S) + nu * nu / S)
        nk += 1
        K = P / S
        x, P = x + K * nu, (1 - K) * P
    return out


def fit(axis, norm, vids):
    cv = axis < 2
    x0 = np.log([1e-4, 1e-4, 1e-4] if cv else [1e-4, 1e-4]) if norm else np.log([1, 10, 10] if cv else [10, 10])
    data = []
    for vid in vids:
        Z = seqs[vid]
        size = np.fmax(Z[:, 2], Z[:, 3])
        size = np.where(np.isnan(size), np.interp(np.arange(len(size)), np.flatnonzero(~np.isnan(size)),
                                                  size[~np.isnan(size)]), size)
        data.append((Z[:, axis], size if norm else np.ones_like(size)))
    f = nll_cv if cv else nll_rw
    res = minimize(lambda p: sum(f(p, z, s) for z, s in data), x0, method="Nelder-Mead",
                   options=dict(xatol=1e-4, fatol=1e-4, maxiter=4000))
    return np.exp(res.x), res.fun


AX = ["cx", "cy", "w", "h"]
result = {"splits": SPLITS, "pixel": {}, "norm": {}}
for norm in (False, True):
    key = "norm" if norm else "pixel"
    unit = "(x size^2)" if norm else "px^2"
    print(f"\n== {key} {unit}")
    for a in range(4):
        per = {}  # pooled fit only; the archived per-video diagnostics do not affect pooled values
        both, nll = fit(a, norm, list(seqs))
        names = ["q_pos", "q_vel", "label_var"] if a < 2 else ["q_size", "label_var"]
        result[key][AX[a]] = dict(zip(names, map(float, both)))
        fmt = lambda v: "  ".join(f"{n}={x:.3g}" for n, x in zip(names, v))
        print(f"{AX[a]:2s} pooled: {fmt(both)}")
        for vid, v in per.items():
            print(f"     {vid}: {fmt(v)}")
json.dump(result, open(OUT, "w"), indent=1)
print("saved", OUT)
