"""YAML config loading with single-level inheritance (``inherit: base.yaml``)."""
from __future__ import annotations

import copy
from pathlib import Path

import yaml

EXP_ROOT = Path(__file__).resolve().parents[1]


def _merge(base, over):
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict) and k != "protocols":
            out[k] = _merge(out[k], v)
        else:  # 'protocols' is replaced wholesale so smoke tests can drop protocols
            out[k] = copy.deepcopy(v)
    return out


def load_config(path):
    path = Path(path)
    if not path.is_absolute():
        path = (EXP_ROOT / path) if not path.exists() else path.resolve()
    cfg = yaml.safe_load(path.read_text())
    if "inherit" in cfg:
        base = load_config(path.parent / cfg.pop("inherit"))
        cfg = _merge(base, cfg)
    cfg["_config_path"] = str(path)
    return cfg


def resolve(cfg, rel):
    p = Path(rel)
    return p if p.is_absolute() else (EXP_ROOT / p).resolve()


def results_dir(cfg):
    d = resolve(cfg, cfg["results_dir"])
    d.mkdir(parents=True, exist_ok=True)
    return d
