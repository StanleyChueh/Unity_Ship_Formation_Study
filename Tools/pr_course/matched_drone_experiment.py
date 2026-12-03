"""Matched image-data detector training and separate cross-video tracker fitting.

Run from the repository root. Outputs are isolated from the original experiment.
YOLO test detections are reused verbatim from the existing checkpoint evaluation.
"""
import argparse
import hashlib
import json
import multiprocessing as mp
import os
from pathlib import Path
import pickle
import sys
import time

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE / "drone"), str(HERE)]
import classic_detector as cd
import replay as rp
import analyze as an

DATA = ROOT / "Datasets/drone_dataset_v4"
EXP = ROOT / "Experiments/PR_Course/drone"
OUT = ROOT / "Experiments/PR_Course/matched_training/drone"
VIDEOS = ("testv4", "img7888", "img7923")
Q_GRID = (0.3, 1, 3, 10, 30, 100, 300, 1000)
MODEL = None
cv2.setNumThreads(1)


def read_item(path):
    image = cv2.imread(str(path))
    if image is None:
        raise ValueError(f"Unreadable image: {path}")
    h, w = image.shape[:2]
    scale = 960 / w
    image = cv2.resize(image, (960, round(h * scale)), interpolation=cv2.INTER_AREA)
    label = DATA / "labels" / path.parent.name / (path.stem + ".txt")
    boxes = []
    for line in label.read_text().splitlines() if label.exists() else []:
        cls, cx, cy, bw, bh = map(float, line.split())
        if cls != 0:
            continue
        boxes.append([(cx-bw/2)*960, (cy-bh/2)*h*scale,
                      (cx+bw/2)*960, (cy+bh/2)*h*scale])
    return image, boxes


def max_iou(box, truth):
    return max((cd.iou(box, g) for g in truth), default=0.)


def patches(path):
    image, truth = read_item(path)
    pyr = cd.pyramid(cd.channels(image)); h, w = image.shape[:2]
    pos = [cd.patch(pyr, g) for g in truth]
    flipped = cd.pyramid(cd.channels(cv2.flip(image, 1)))
    pos += [cd.patch(flipped, (w-g[2], g[1], w-g[0], g[3])) for g in truth]
    rng = np.random.default_rng(int(hashlib.sha256(path.name.encode()).hexdigest()[:8], 16))
    neg = []
    for _ in range(20):
        bw = rng.uniform(cd.WIDTHS[0], min(cd.WIDTHS[-1], w-1, (h-1)*cd.TW/cd.TH))
        bh = bw * cd.TH / cd.TW
        x, y = rng.uniform(0, w-bw), rng.uniform(0, h-bh)
        b = (x, y, x+bw, y+bh)
        if max_iou(b, truth) < .3:
            neg.append(cd.patch(pyr, b))
    return pos, neg


def mine(args):
    path, fisher, count = args
    image, truth = read_item(path)
    pyr = cd.pyramid(cd.channels(image))
    candidates = cd.peaks(cd.score_maps(pyr, fisher), count)
    X = [cd.window(pyr, *c[5:8]) for c in candidates]
    overlaps = [max_iou(c[1:5], truth) for c in candidates]
    return X, [1 if v >= .5 else 0 if v < .3 else -1 for v in overlaps]


def init_detector(model):
    global MODEL
    MODEL = model
    cd.configure(*model["geometry"])
    cv2.setNumThreads(1)


def detect_path(path):
    image = cv2.imread(str(path))
    width = image.shape[1]
    scale = 960 / width
    if width != 960:
        image = cv2.resize(image, (960, round(image.shape[0]*scale)), interpolation=cv2.INTER_AREA)
    start = time.perf_counter()
    detections, _ = cd.detect(image, MODEL)
    elapsed = time.perf_counter()-start
    return [[float(v/scale) for v in d[:4]]+[float(d[4])] for d in detections], elapsed


def ap50(frames, truth):
    """Single-class AP50 with one-to-one matching on annotated evaluation images."""
    records = []
    valid = [i for i, g in enumerate(truth) if g is not None]
    for i in valid:
        records.extend((float(d[4]), i, d[:4]) for d in frames[i])
    records.sort(key=lambda r: -r[0]); matched = set(); tp=[];fp=[]
    for score, i, b in records:
        good = i not in matched and cd.iou(b, truth[i]) >= .5
        tp.append(good); fp.append(not good)
        if good: matched.add(i)
    if not records or not valid: return 0.
    recall = np.cumsum(tp) / len(valid)
    precision = np.cumsum(tp) / np.maximum(np.cumsum(tp)+np.cumsum(fp), 1)
    return float(np.mean([max(precision[recall >= r], default=0.) for r in np.linspace(0,1,101)]))*100


def frame_metrics(detections, gt, threshold):
    ok=[]; found=[];overlaps=[]
    for ds,g in zip(detections,gt):
        if g is None: continue
        ds=rp.det_filter(ds,1920,1080,threshold)
        b=max(ds,key=lambda d:d[4]) if ds else None
        ov=cd.iou(b[:4],g) if b else 0.
        found.append(b is not None);ok.append(ov>=.5);overlaps.append(ov)
    return dict(n=len(ok),success50=100*float(np.mean(ok)),coverage=100*float(np.mean(found)),
                mean_iou=float(np.mean(overlaps)),ap50=ap50(detections,gt))


def replay_job(args):
    source,video,delay,q,arm = args
    det=json.loads((OUT/f"detections_{source}_{video}.json").read_text())
    # Both arms use the original operating thresholds. AP50 also sweeps scores.
    res=rp.run(str(EXP/f"videos/{video}.mp4"),det,L=delay,arm=arm,q_scale=q)
    gt,_=an.fuse_gt(str(EXP/f"gt_dino_{video}.json"))
    ll=[l for (_,r,c,s),l in zip(res['det'],res['ll']) if gt[r] is not None and rp.iou(rp.xyxy(c),gt[r])>=.3]
    return dict(source=source,video=video,delay=delay,q=q,arm=arm,
                ll_sum=float(np.sum(ll)),ll_n=len(ll),ll_mean=float(np.mean(ll)) if ll else None,
                metrics=an.metrics(res['outs'],gt),outs=res['outs'])


def block_ci(a,b,gt,seed=42):
    diff=np.array([(rp.iou(rp.xyxy(x),g)>=.5 if x is not None else False)-
                   int(rp.iou(rp.xyxy(y),g)>=.5 if y is not None else False)
                   if g is not None else np.nan for x,y,g in zip(a,b,gt)],float)
    blocks=[diff[i:i+30] for i in range(0,len(diff),30)]
    rng=np.random.default_rng(seed)
    vals=[np.nanmean(np.concatenate([blocks[i] for i in rng.integers(len(blocks),size=len(blocks))]))*100 for _ in range(2000)]
    return dict(gain_pp=float(np.nanmean(diff)*100),ci95=list(map(float,np.percentile(vals,[2.5,97.5]))),block_frames=30)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--workers',type=int,default=8)
    parser.add_argument('--skip-trackers',action='store_true');args=parser.parse_args()
    OUT.mkdir(parents=True,exist_ok=True)
    manifest=json.loads((DATA/'download_manifest.json').read_text())
    train=sorted((DATA/'images/train').glob('*.jpg'))
    val=sorted((DATA/'images/val').glob('*.jpg'))
    widths=[];ratios=[];nboxes=0
    for path in train:
        _,bs=read_item(path)
        for b in bs:
            widths.append(b[2]-b[0]);ratios.append((b[3]-b[1])/(b[2]-b[0]));nboxes+=1
    aspect=float(np.median(ratios))
    tw=min(40,max(12,round(np.sqrt(440/aspect))));th=max(6,round(tw*aspect))
    low=max(tw,float(np.percentile(widths,0))*0.75)
    high=min(900.,max(low*1.2,float(np.percentile(widths,100))*1.25))
    ws=np.geomspace(low,high,num=max(7,int(np.ceil(np.log(high/low)/np.log(1.25)))+1)).tolist()
    geometry=(tw,th,ws);cd.configure(*geometry)
    model_path=OUT/'traditional_model.pkl'
    if not model_path.exists():
        print(f'Train {len(train)} images, {nboxes} boxes; template {tw}x{th}; {len(ws)} scales {low:.1f}..{high:.1f}',flush=True)
        with mp.Pool(args.workers) as pool:
            pn=pool.map(patches,train)
            xp=np.asarray([x for p,n in pn for x in p]);xn=np.asarray([x for p,n in pn for x in n])
            f1=cd.fisher(xp,xn)
            mined=pool.map(mine,[(p,f1['w'],20) for p in train])
            hard=np.asarray([x for xs,ys in mined for x,y in zip(xs,ys) if y==0])
            f2=cd.fisher(xp,np.vstack([xn,hard]))
            cand=pool.map(mine,[(p,f2['w'],10) for p in train])
        x2=[x for xs,ys in cand for x,y in zip(xs,ys) if y>=0]+list(xp)
        y2=[y for xs,ys in cand for y in ys if y>=0]+[1]*len(xp)
        model=dict(fisher=f2,bayes=cd.GaussBayes(np.asarray(x2),np.asarray(y2)),geometry=geometry)
        model_path.write_bytes(pickle.dumps(model))
        (OUT/'training.json').write_text(json.dumps(dict(dataset=manifest['repo'],revision=manifest['revision'],
            train_images=len(train),val_images=len(val),train_boxes=nboxes,positive_patches=len(xp),
            random_negative_patches=len(xn),hard_negative_patches=len(hard),geometry=geometry,
            detector_training_videos=[],threshold_policy='Original fixed 0.22 detection / 0.35 initialization; no test tuning',
            caveat='YOLO pretrained features and augmentation differ; matching images does not equal matching training compute'),indent=2))
    model=pickle.loads(model_path.read_bytes());init_detector(model)
    with mp.Pool(args.workers,initializer=init_detector,initargs=(model,)) as pool:
        for v in VIDEOS:
            dest=OUT/f'detections_classic_{v}.json'
            if not dest.exists():
                paths=sorted((ROOT/f'Experiments/PR_Course/classic/drone/frames/{v}').glob('*.jpg'))
                assert paths, v
                t=time.time();r=pool.map(detect_path,paths,chunksize=4)
                # Cached extracted frames are 960x540; tracker coordinates are 1920x1080.
                frames=[[[*(2*x for x in b[:4]),b[4]] for b in ds] for ds,_ in r]
                dest.write_text(json.dumps(dict(W=1920,H=1080,frames=frames)))
                print(f'{v}: {len(r)} frames detected in {time.time()-t:.1f}s',flush=True)
            (OUT/f'detections_yolo_{v}.json').write_bytes((EXP/f'yolo_{v}.json').read_bytes())
    report=dict(training=json.loads((OUT/'training.json').read_text()),same_frame={},tracking={},q_fits={},
                provenance={'YOLO_detections':'Existing per-frame evaluation caches reused unchanged',
                            'test_video_exclusion':'User confirms IMG_7888.MOV and testv4.mp4 absent from YOLO training',
                            'ground_truth':'Existing fused Grounding DINO annotations; not independently exhaustive human labels'})
    for v in VIDEOS:
        gt,_=an.fuse_gt(str(EXP/f'gt_dino_{v}.json'))
        report['same_frame'][v]={}
        for source in ('classic','yolo'):
            ds=json.loads((OUT/f'detections_{source}_{v}.json').read_text())['frames']
            assert len(ds)==len(gt)
            report['same_frame'][v][source]=frame_metrics(ds,gt,.22)
        print('Same frame',v,report['same_frame'][v],flush=True)
    (OUT/'report.json').write_text(json.dumps(report,indent=2))
    if args.skip_trackers:return
    cache=OUT/'replay_cache';cache.mkdir(exist_ok=True)
    jobs=[(s,v,L,q,'his') for s in ('classic','yolo') for v in VIDEOS for L in (1,3) for q in Q_GRID]
    jobs += [(s,v,L,1,'yolo_only') for s in ('classic','yolo') for v in VIDEOS for L in (1,3)]
    def key(j):return '_'.join(map(str,j))+'.json'
    pending=[j for j in jobs if not (cache/key(j)).exists()]
    print(f'Tracker replays: {len(pending)} jobs, {args.workers} workers',flush=True)
    with mp.Pool(args.workers) as pool:
        for i,r in enumerate(pool.imap_unordered(replay_job,pending),1):
            j=(r['source'],r['video'],r['delay'],r['q'],r['arm'])
            (cache/key(j)).write_text(json.dumps(r, default=float))
            print(f'Replay {i}/{len(pending)}: {j}',flush=True)
    def load(s,v,L,q,a='his'):return json.loads((cache/key((s,v,L,q,a))).read_text())
    for source in ('classic','yolo'):
        for test,training in [('testv4',['img7888']),('img7888',['testv4']),('img7923',['testv4','img7888'])]:
            gt,_=an.fuse_gt(str(EXP/f'gt_dino_{test}.json'))
            for L in (1,3):
                scores={q:sum(load(source,v,L,q)['ll_sum'] for v in training)/max(1,sum(load(source,v,L,q)['ll_n'] for v in training)) for q in Q_GRID}
                best=max(scores,key=scores.get)
                k=f'{source}|L{L}|{test}'
                report['q_fits'][k]=dict(train_videos=training,q=best,scores=scores,
                    fit_method='Mean log likelihood of accepted innovations; training GT retains detections with IoU >= 0.3')
                only=load(source,test,L,1,'yolo_only');hand=load(source,test,L,1);learned=load(source,test,L,best)
                report['tracking'][k]=dict(only=only['metrics'],hand=hand['metrics'],learned=learned['metrics'],
                    learned_vs_hand=block_ci(learned['outs'],hand['outs'],gt),
                    learned_vs_only=block_ci(learned['outs'],only['outs'],gt))
                print('Tracking',k,'Q',best,{a:report['tracking'][k][a]['success50'] for a in ('only','hand','learned')},flush=True)
    report['input_hashes']={str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in
        [EXP/f'{prefix}_{v}.json' for v in VIDEOS for prefix in ('yolo','gt_dino')]}
    (OUT/'report.json').write_text(json.dumps(report,indent=2))


if __name__=='__main__':main()
