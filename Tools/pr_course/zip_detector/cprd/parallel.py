"""Process-pool helpers: each worker is single-threaded (BLAS/OpenCV) for predictable timing."""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor

_G = {}


def _init(payload):
    import cv2
    from threadpoolctl import threadpool_limits
    cv2.setNumThreads(1)
    threadpool_limits(1)
    _G.update(payload)


def get(key):
    return _G[key]


def pmap(fn, items, workers, payload, start_method=None):
    """start_method='spawn' avoids fork-after-threads deadlocks when the parent has used OpenCV/CUDA."""
    if workers <= 1:
        _G.update(payload)
        return [fn(x) for x in items]
    import multiprocessing as mp
    ctx = mp.get_context(start_method) if start_method else None
    with ProcessPoolExecutor(workers, mp_context=ctx, initializer=_init, initargs=(payload,)) as ex:
        return list(ex.map(fn, items, chunksize=1))
