"""Frozen HF-trained R and 2D Gaussian tracker ablations, separate from detection.

The ZIP omits track_log.py. replay_zip documents our explicit 4D Mahalanobis
implementation; archived gate scores are not claimed as reproduced.
"""
import csv
import hashlib
import json
import multiprocessing as mp
import os
from pathlib import Path
import re
import sys

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path[:0] = [str(HERE/'analysis_tracker'), str(HERE/'drone'), str(HERE)]
import replay_zip as rp
import analyze as an
from matched_drone_experiment import block_ci

OUT = ROOT/'Experiments/PR_Course/analysis_zip'
SRC = OUT/'source/analysis'
DATA = ROOT/'Datasets/drone_dataset_v4'
EXP = ROOT/'Experiments/PR_Course/drone'
RAW = Path('/home/stanley/Downloads/drone_PR/for 闕/drone_pkg_v4/data/raw')
BASE = ROOT/'Experiments/PR_Course/matched_training/drone'
VIDS = ('testv4','img7888','img7923')
cv2.setNumThreads(1)


def dump(p, x):
    p.write_text(json.dumps(x, indent=2, default=lambda v:v.tolist() if hasattr(v,'tolist') else float(v)))


def training_inputs():
    """Reuse supplied image predictions, verify label mapping, infer missing frames."""
    target = OUT/'training_inputs.json'
    if target.exists(): return json.loads(target.read_text())
    inputs = {}
    for v in ('real1','real2'):
        cap = cv2.VideoCapture(str(RAW/f'{v}.mp4'))
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT)); cap.release()
        inputs[v] = dict(W=1920,H=1080,frames=[None]*n,gt=[None]*n)
    verified = 0
    for split in ('train','val'):
        images = sorted((DATA/f'images/{split}').glob('*.jpg'))
        grouped = {}
        for row in csv.DictReader((SRC/f'hf_{split}_log/dets.csv').open()):
            grouped.setdefault(int(row['det_frame']),[]).append([float(row[k]) for k in ('x1','y1','x2','y2','conf')])
        for i, p in enumerate(images):
            v, f = re.search(r'v0_(real\d)_(\d+)',p.stem).groups(); f=int(f)
            label=(DATA/f'labels/{split}/{p.stem}.txt').read_text().split()
            archived=SRC/f'hf_{split}_gt/labels/all/f_{i}.txt'
            if len(label)>=5:
                a=np.array(list(map(float,archived.read_text().split()[1:5])))
                g=np.array(list(map(float,label[1:5])))
                assert np.allclose(a,g,atol=1e-7),p
                verified+=1
                if split=='train': inputs[v]['gt'][f]=rp.xyxy(g*[1920,1080,1920,1080])
                inputs[v]['frames'][f]=grouped.get(i,[])
    from ultralytics import YOLO
    model=YOLO(str(EXP/'best.pt'))
    verified_predictions=[]
    for v, d in inputs.items():
        cap=cv2.VideoCapture(str(RAW/f'{v}.mp4'))
        for f in range(len(d['frames'])):
            ok,im=cap.read();assert ok
            # One independently rerun HF image per source verifies supplied caches.
            if d['frames'][f] is not None and not any(x['video']==v for x in verified_predictions):
                p=next((DATA/'images/train').glob(f'v0_{v}_{f:05d}.jpg'),None)
                if p:
                    pred=model.predict(str(p),imgsz=960,conf=.05,iou=.45,device='cpu',verbose=False)[0]
                    ds=sorted([[*b.xyxy[0].tolist(),float(b.conf[0])] for b in pred.boxes],key=lambda b:-b[4])
                    cached=sorted(d['frames'][f],key=lambda b:-b[4])
                    assert len(ds)==len(cached)
                    err=float(np.max(np.abs(np.asarray(ds)-np.asarray(cached))))
                    assert err<.1,(v,f,err)
                    verified_predictions.append(dict(video=v,frame=f,max_abs_error=err))
            if d['frames'][f] is None:
                pred=model.predict(im,imgsz=960,conf=.05,iou=.45,device='cpu',verbose=False)[0]
                d['frames'][f]=[[*b.xyxy[0].tolist(),float(b.conf[0])] for b in pred.boxes]
        cap.release()
    result=dict(videos=inputs,label_matches=verified,independent_prediction_checks=verified_predictions,
                policy='Only HF train labels fit R and gate. Val labels verify cache mapping only. Val predictions fill chronological trajectories.')
    dump(target,result)
    return result


def fit_r(inputs):
    errs=[]
    for d in inputs['videos'].values():
        for ds,g in zip(d['frames'],d['gt']):
            if g is None:continue
            gc=rp.to_cxcywh(g)
            candidates=[b for b in ds if np.linalg.norm(rp.to_cxcywh(b)[:2]-gc[:2])<.5*max(gc[2:])]
            if not candidates:continue
            b=max(candidates,key=lambda b:b[4]);c=rp.to_cxcywh(b)
            if b[4]>=.22 and rp.iou(b,g)>.5:errs.append([*((c-gc)/max(c[2:])),b[4]])
    E=np.asarray(errs);bins=[.22,.5,.75,.85,1.01];table=[]
    for lo,hi in zip(bins[:-1],bins[1:]):
        e=E[(E[:,4]>=lo)&(E[:,4]<hi),:4]
        table.append(dict(lo=lo,hi=hi,n=len(e),var=e.var(0).tolist() if len(e)>1 else None))
    populated=[i for i,b in enumerate(table) if b['var'] is not None]
    for i,b in enumerate(table):
        if b['var'] is None:
            j=min(populated,key=lambda j:abs(j-i));b['var']=table[j]['var'];b['borrowed_from']=j
    archived=json.loads((SRC/'hf_train_R.json').read_text())['bins']
    assert [b['n'] for b in table]==[b['n'] for b in archived]
    assert np.allclose([b['var'] for b in table],[b['var'] for b in archived],rtol=.001,atol=1e-8)
    dump(OUT/'R_refitted.json',dict(bins=table,fit_samples=len(E),archived_match=True))
    return table


def qnorm():
    q=json.loads((SRC/'Q_mle_hftrain.json').read_text())['norm']
    return [q['cx']['q_pos'],q['cy']['q_pos'],q['w']['q_size'],q['h']['q_size'],
            q['cx']['q_vel'],q['cy']['q_vel'],0.,0.]


def run_job(job):
    phase,v,L,method,q=job
    dest=OUT/'cache'/f'{phase}_{v}_L{L}_{method}_{q}.json'
    if dest.exists():return str(dest)
    r=json.loads((OUT/'R_refitted.json').read_text())['bins']
    if phase=='fit':
        data=json.loads((OUT/'training_inputs.json').read_text())['videos'][v]
        gt=data['gt'];video=str(RAW/f'{v}.mp4')
    else:
        data=json.loads((EXP/f'yolo_{v}.json').read_text())
        gt,_=an.fuse_gt(str(EXP/f'gt_dino_{v}.json'));video=str(EXP/f'videos/{v}.mp4')
    kwargs=dict(L=L,q_scale=q)
    if method!='baseline':kwargs['r_table']=r
    if method.startswith('hf_'):kwargs['q_norm']=qnorm()
    if phase=='fit':kwargs.update(collect=True,gt=gt)
    if method.endswith('2d'):
        gate_tag = 'hf_qr_1' if method.startswith('hf_') else f'existing_q_r_{q}'
        gate_data=json.loads((OUT/f'gate_L{L}_{gate_tag}.json').read_text())
        gate=rp.BayesGate(np.array(gate_data['X']),np.array(gate_data['y']),lam_ratio=3.)
        kwargs.update(arm='zip2d',gate=gate)
    res=rp.run(video,data,**kwargs)
    result=dict(job=job,metrics=an.metrics(res['outs'],gt),outs=res['outs'],samples=res['samples'])
    dump(dest,result)
    return str(dest)


def gate_fit(L,method='hf_qr',q=1):
    samples=[]
    for v in ('real1','real2'):
        p=OUT/'cache'/f'fit_{v}_L{L}_{method}_{q}.json'
        samples+=json.loads(p.read_text())['samples']
    X=np.array([s[0] for s in samples]);y=np.array([s[1] for s in samples])
    assert 0<y.sum()<len(y)
    gate=rp.BayesGate(X,y,lam_ratio=3.)
    dump(OUT/f'gate_L{L}_{method}_{q}.json',dict(X=X,y=y,n=len(y),positive=int(y.sum()),negative=int(len(y)-y.sum()),
         threshold=gate.thr,parameters=[dict(mu=m,inverse_cov=i,logdet=l) for m,i,l in gate.p],
         features=['logit(conf)','ln(d2)'],d2='(box-ref)^T (P_post[:4,:4]+R_candidate)^-1 (box-ref)',
         labels='ZIP centre-distance criterion, HF train frames only',lambda_ratio=3))


def main():
    os.environ['OMP_NUM_THREADS']='1'
    (OUT/'cache').mkdir(exist_ok=True)
    inputs=training_inputs();fit_r(inputs)
    old=json.loads((BASE/'report.json').read_text())
    configs=[(L,'hf_qr',1) for L in (1,3)]
    configs+=sorted({(L,'existing_q_r',old['q_fits'][f'yolo|L{L}|{v}']['q']) for v in VIDS for L in (1,3)})
    jobs=[('fit',v,L,method,q) for v in ('real1','real2') for L,method,q in configs]
    with mp.get_context('spawn').Pool(4) as pool:
        for p in pool.imap_unordered(run_job,jobs):print('Fit',p,flush=True)
    for L,method,q in configs:gate_fit(L,method,q)
    jobs=[]
    for v in VIDS:
        for L in (1,3):
            q=old['q_fits'][f'yolo|L{L}|{v}']['q']
            for method in ('baseline','existing_q_r','existing_q_r_2d','hf_qr','hf_qr_2d'):
                jobs.append(('test',v,L,method,q if not method.startswith('hf_') else 1))
    with mp.get_context('spawn').Pool(4) as pool:
        for p in pool.imap_unordered(run_job,jobs):print('Test',p,flush=True)
    report=dict(conditions={},notes=[
      'New replay adaptation because ZIP track_log.py and raw logs are absent.',
      'HF Q from supplied train-only likelihood fit. R refitted and matches archive.',
      'R uses centred residual variance without bias correction, following ZIP.',
      '2D gate trained on HF train labels only using chronological training videos.',
      'Original fitted-Q baseline retains previous cross-video Q selection.',
      'No test-driven setting search. Optical flow and detection caches unchanged.',
      'Ground truth for test videos remains fused Grounding DINO, not exhaustive manual labels.'])
    for v in VIDS:
        gt,_=an.fuse_gt(str(EXP/f'gt_dino_{v}.json'))
        for L in (1,3):
            results={}
            for job in [j for j in jobs if j[1:3]==(v,L)]:
                phase,_,_,method,q=job
                results[method]=json.loads((OUT/'cache'/f'{phase}_{v}_L{L}_{method}_{q}.json').read_text())
            baseline=results['baseline']
            expected=old['tracking'][f'yolo|L{L}|{v}']['learned']['success50']
            assert abs(baseline['metrics']['success50']-expected)<1e-7,(v,L,expected,baseline['metrics'])
            row={m:dict(metrics=r['metrics'],vs_baseline=block_ci(r['outs'],baseline['outs'],gt)) for m,r in results.items()}
            row['hf_qr_2d']['vs_hf_qr']=block_ci(results['hf_qr_2d']['outs'],results['hf_qr']['outs'],gt)
            row['existing_q_r_2d']['vs_existing_q_r']=block_ci(results['existing_q_r_2d']['outs'],results['existing_q_r']['outs'],gt)
            row['existing_q_r']['vs_delayed_yolo']=dict(gain_pp=row['existing_q_r']['metrics']['success50']-old['tracking'][f'yolo|L{L}|{v}']['only']['success50'])
            report['conditions'][f'{v}|L{L}']=row
            print(v,L,{m:round(r['metrics']['success50'],2) for m,r in results.items()},flush=True)
    files=[Path('/home/stanley/Downloads/analysis.zip'),EXP/'best.pt',OUT/'training_inputs.json']+[EXP/f'{p}_{v}.json' for v in VIDS for p in ('yolo','gt_dino')]
    report['sha256']={str(p):hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    dump(OUT/'report.json',report)


if __name__=='__main__':main()
