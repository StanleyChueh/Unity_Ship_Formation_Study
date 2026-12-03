"""Train ZIP HOG candidates on shared HF images, freeze on val, test external videos.

Uses the archived HOG/sampling/model/detection implementations. It does not load
archived pickle files or reuse the archive's smoke-test metrics.
"""
import argparse
import copy
import csv
import hashlib
import json
import multiprocessing as mp
from pathlib import Path
import pickle
import sys
import time
from zipfile import ZipFile

import cv2
import numpy as np
from sklearn.decomposition import PCA
from sklearn.metrics import average_precision_score
from sklearn.preprocessing import StandardScaler
from sklearn.svm import LinearSVC
from threadpoolctl import threadpool_limits
import yaml

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
sys.path[:0]=[str(HERE/'zip_detector'),str(HERE/'drone')]
from cprd.features import HogParams, to_gray
from cprd.detector import extract_samples, dense_candidates, levels_for, postprocess, detect
from cprd.models import Pipeline, GaussianBayes
from cprd.metrics import evaluate_detections, best_f1_threshold
import analyze as an

OUT=ROOT/'Experiments/PR_Course/hog_comparison'
DATA=ROOT/'Datasets/drone_dataset_v4'
EXISTING=ROOT/'Experiments/PR_Course/matched_training/drone'
DRONE=ROOT/'Experiments/PR_Course/drone'
VIDEOS=('testv4','img7888','img7923')
STATE={}
cv2.setNumThreads(1)
threadpool_limits(1)


def init_worker(state):
    STATE.update(state)
    cv2.setNumThreads(1);threadpool_limits(1)


def sample_job(args):
    record,mode,miner=args
    return extract_samples(record,STATE['hog'],STATE['det'],STATE['sampling'],0,mode,
                           STATE.get('miner') if miner else None)


def candidate_job(record):
    gray=to_gray(cv2.imread(record['image_path']))
    c,t=dense_candidates(gray,levels_for(STATE['det'],STATE['hog'],gray.shape[1],gray.shape[0]),
                         STATE['hog'],STATE['models'],STATE['det']['pre_nms_topk'])
    return record['stem'],c


def detector_job(args):
    index,path=args
    s=STATE['selected']
    boxes,scores,t=detect(cv2.imread(str(path)),STATE['model'],STATE['hog'],STATE['det'],
                         s['stride_cells'],s['level_subsample'],s['nms_iou'],STATE['det']['max_det'])
    return index,[[*map(float,b),float(v)] for b,v in zip(boxes,scores)]


def decode_video(video):
    folder=OUT/'frames'/video;folder.mkdir(parents=True,exist_ok=True)
    cap=cv2.VideoCapture(str(DRONE/f'videos/{video}.mp4'));i=0
    while True:
        ok,image=cap.read()
        if not ok:break
        path=folder/f'{i:05d}.png'
        if not path.exists():cv2.imwrite(str(path),image,[cv2.IMWRITE_PNG_COMPRESSION,1])
        i+=1
    cap.release();return video,i


def records(split,status,only_ok=False):
    out=[]
    for path in sorted((DATA/'images'/split).glob('*.jpg')):
        label=DATA/'labels'/split/(path.stem+'.txt')
        image=cv2.imread(str(path));h,w=image.shape[:2];boxes=[]
        for line in label.read_text().splitlines():
            cls,cx,cy,bw,bh=map(float,line.split())
            if cls==0:boxes.append([(cx-bw/2)*w,(cy-bh/2)*h,(cx+bw/2)*w,(cy+bh/2)*h])
        video,frame=path.stem.rsplit('_',1)
        out.append(dict(stem=path.stem,frame=int(frame),video=video,image_path=str(path),
                        boxes=np.asarray(boxes).reshape(-1,4),
                        neg_ok=(status.get(path.stem,'ok')=='ok' or not only_ok) and bool(boxes)))
    return out


def sample_phase(train,val,state,workers):
    dest=OUT/'features.npz'
    if dest.exists():return np.load(dest)
    with mp.get_context('spawn').Pool(workers,initializer=init_worker,initargs=(state,)) as pool:
        pos=[];neg=[]
        for i,r in enumerate(pool.imap(sample_job,[(r,'train',False) for r in train]),1):
            pos.append(r['pos']);neg.append(r['neg'])
            if i%50==0:print(f'Train feature images {i}/{len(train)}',flush=True)
    xp=np.concatenate(pos);xn=np.concatenate(neg)
    x=np.concatenate([xp,xn]);y=np.r_[np.ones(len(xp)),np.zeros(len(xn))].astype(int)
    miner=Pipeline('miner','none','svm',{'C':.01},0).fit(x,y)
    allowed=[r for r in train if r['neg_ok']]
    rng=np.random.default_rng(0)
    chosen=[allowed[i] for i in sorted(rng.choice(len(allowed),min(200,len(allowed)),replace=False))]
    with mp.get_context('spawn').Pool(workers,initializer=init_worker,initargs=({**state,'miner':miner},)) as pool:
        hs=[]
        for i,r in enumerate(pool.imap(sample_job,[(r,'train',True) for r in chosen]),1):
            hs.append(r['hard'])
            if i%50==0:print(f'Hard-negative images {i}/{len(chosen)}',flush=True)
    hard=np.concatenate(hs)
    with mp.get_context('spawn').Pool(workers,initializer=init_worker,initargs=(state,)) as pool:
        rr=pool.map(sample_job,[(r,'eval',False) for r in val])
    vp=np.concatenate([r['pos'] for r in rr]);vn=np.concatenate([r['neg'] for r in rr])
    np.savez_compressed(dest,pos=xp,neg=xn,hard=hard,val_pos=vp,val_neg=vn)
    print('Feature counts',dict(pos=len(xp),neg=len(xn),hard=len(hard),val_pos=len(vp),val_neg=len(vn)),flush=True)
    return np.load(dest)


def train_phase(features):
    dest=OUT/'models.pkl'
    if dest.exists():return pickle.loads(dest.read_bytes())
    x=np.concatenate([features[k] for k in ('pos','neg','hard')])
    y=np.r_[np.ones(len(features['pos'])),np.zeros(len(x)-len(features['pos']))].astype(int)
    vx=np.concatenate([features[k] for k in ('val_pos','val_neg')])
    vy=np.r_[np.ones(len(features['val_pos'])),np.zeros(len(features['val_neg']))].astype(int)
    scaler=StandardScaler().fit(x);z=scaler.transform(x);vz=scaler.transform(vx)
    winners={};tuning=[]
    for dim in (None,32,64,128):
        proj=PCA(n_components=dim,svd_solver='randomized',random_state=0).fit(z) if dim else None
        yy=proj.transform(z) if proj else z
        for kind in ('svm','bayes') if dim else ('svm',):
            name='HOG+SVM' if dim is None else 'HOG+PCA+'+('SVM' if kind=='svm' else 'Bayes')
            params=[{'C':c} for c in (.001,.01,.1,1.)] if kind=='svm' else [dict(cov=c,shrinkage=a) for c in ('shared','class') for a in (.01,.1,.5)]
            for par in params:
                pipe=Pipeline(name,'pca' if dim else 'none',kind,{**par,**({'pca_dim':dim} if dim else {})},0)
                pipe.scaler=scaler;pipe.proj=proj
                pipe.clf=(LinearSVC(C=par['C'],class_weight='balanced',dual='auto',max_iter=20000,random_state=0).fit(yy,y)
                          if kind=='svm' else GaussianBayes(par['cov'],par['shrinkage']).fit(yy,y))
                pipe._compile()
                score=average_precision_score(vy,pipe.score(vx))
                tuning.append(dict(method=name,params=pipe.params,val_patch_AP=float(score)))
                if name not in winners or score>winners[name][0]:winners[name]=(score,pipe)
            print(f'Model tuning {name}, PCA {dim}: best val patch AP {winners[name][0]:.4f}',flush=True)
    models={n:p for n,(s,p) in winners.items()}
    (OUT/'classifier_tuning.json').write_text(json.dumps(tuning,indent=2))
    dest.write_bytes(pickle.dumps(models))
    return models


def val_phase(val,models,state,workers):
    path=OUT/'validation_candidates.pkl'
    if path.exists():candidates=pickle.loads(path.read_bytes())
    else:
        candidates={}
        with mp.get_context('spawn').Pool(workers,initializer=init_worker,initargs=({**state,'models':models},)) as pool:
            for i,(stem,c) in enumerate(pool.imap(candidate_job,val),1):
                candidates[stem]=c
                if i%20==0:print(f'Validation detection {i}/{len(val)}',flush=True)
        path.write_bytes(pickle.dumps(candidates))
    truth={r['stem']:r['boxes'] for r in val};selected={};summary=[]
    for name in models:
        best=None
        for stride in (1,2):
            for sub in (1,2):
                for ni in (.3,.45,.6):
                    preds={s:postprocess(c[name],stride,sub,ni,100) for s,c in candidates.items()}
                    score=evaluate_detections(preds,truth,(.5,.75))
                    key=(score['ap50'],score['per_iou'][.75],stride,sub)
                    if best is None or key>best[0]:best=(key,dict(stride_cells=stride,level_subsample=sub,nms_iou=ni),preds)
        threshold,f1=best_f1_threshold(best[2],truth)
        selected[name]={**best[1],'threshold':threshold,'val_AP50':best[0][0]*100,'val_AP75':best[0][1]*100,'val_F1':f1*100,
                        'classifier':models[name].params}
        print('VALIDATION',name,selected[name],flush=True)
    winner=max(selected,key=lambda n:(selected[n]['val_AP50'],selected[n]['val_AP75']))
    result=dict(selected_method=winner,methods=selected,selection='Validation full-image AP50, tie-break AP75. No external-video scores used.')
    (OUT/'selection.json').write_text(json.dumps(result,indent=2))
    return result


def top_metrics(frames,gt,threshold):
    vals=[];cov=[]
    for ds,g in zip(frames,gt):
        if g is None:continue
        ds=[d for d in ds if d[4]>=threshold and (d[2]-d[0])*(d[3]-d[1])<=.3*1920*1080]
        top=max(ds,key=lambda d:d[4]) if ds else None
        from cprd.boxes import iou_matrix
        vals.append(float(iou_matrix([top[:4]],[g])[0,0]) if top else 0.);cov.append(top is not None)
    return dict(n=len(vals),success50=100*float(np.mean(np.asarray(vals)>=.5)),coverage=100*float(np.mean(cov)),mean_iou=float(np.mean(vals)))


def evaluate(frames,gt,threshold):
    truth={str(i):np.asarray([g]) for i,g in enumerate(gt) if g is not None}
    pred={str(i):(np.asarray(ds)[:,:4],np.asarray(ds)[:,4]) if ds else (np.empty((0,4)),np.empty(0)) for i,ds in enumerate(frames) if gt[i] is not None}
    ev=evaluate_detections(pred,truth,tuple(np.round(np.arange(.5,1.,.05),2)),op_threshold=threshold)
    return {**top_metrics(frames,gt,threshold),'ap50':ev['ap50']*100,'map50_95':ev['map50_95']*100,
            'precision':ev['precision']*100,'recall':ev['recall']*100,'threshold':threshold}


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--workers',type=int,default=6);args=ap.parse_args()
    OUT.mkdir(parents=True,exist_ok=True)
    cfg=yaml.safe_load((HERE/'zip_detector/configs/default.yaml').read_text())
    # Match the existing shared-image baseline: all annotated training frames
    # may supply background patches. This is a supported ZIP sampling option.
    cfg['sampling']['only_ok_frames_for_negatives']=False
    state={'hog':HogParams.from_cfg(cfg['hog']),'det':cfg['detector'],'sampling':cfg['sampling']}
    status={}
    with ZipFile('/home/stanley/Downloads/Final_Project.zip') as z:
        data=z.read('Final_Project/data/hf_drone_v4/labels_summary.csv').decode('utf-8-sig')
        for row in csv.DictReader(data.splitlines()):
            stem=f"{row['video']}_{int(row['frame']):05d}"
            if stem:status[stem]=row['status']
    train=records('train',status);val=records('val',status)
    print(f'Shared data: {len(train)} train, {len(val)} val; HOG {state["hog"].dim} dimensions',flush=True)
    features=sample_phase(train,val,state,args.workers)
    models=train_phase(features)
    selection=val_phase(val,models,state,args.workers)
    name=selection['selected_method'];selected=selection['methods'][name]
    print('FROZEN METHOD',name,flush=True)
    with mp.get_context('spawn').Pool(3) as pool:
        for v,n in pool.map(decode_video,VIDEOS):print(f'Original decoded images: {v}, {n} frames',flush=True)
    results={}
    with mp.get_context('spawn').Pool(args.workers,initializer=init_worker,
              initargs=({**state,'model':models[name],'selected':selected},)) as pool:
        for video in VIDEOS:
            path=OUT/f'detections_{video}.json'
            paths=sorted((OUT/'frames'/video).glob('*.png'))
            if path.exists():frames=json.loads(path.read_text())['frames']
            else:
                frames=[None]*len(paths)
                for done,(i,ds) in enumerate(pool.imap_unordered(detector_job,list(enumerate(paths))),1):
                    frames[i]=ds
                    if done%100==0:print(f'External detection {video}: {done}/{len(paths)}',flush=True)
                path.write_text(json.dumps(dict(W=1920,H=1080,frames=frames),default=float))
            gt,_=an.fuse_gt(str(DRONE/f'gt_dino_{video}.json'));assert len(gt)==len(frames)
            classic=json.loads((EXISTING/f'detections_classic_{video}.json').read_text())['frames']
            yolo=json.loads((EXISTING/f'detections_yolo_{video}.json').read_text())['frames']
            results[video]={'hog':evaluate(frames,gt,selected['threshold']),
                            'old_classic':evaluate(classic,gt,.22),'yolo':evaluate(yolo,gt,.22)}
            print('EXTERNAL RESULT',video,results[video],flush=True)
            (OUT/'partial_results.json').write_text(json.dumps(results,indent=2))
    result=dict(selection=selection,external=results,training=dict(train_images=len(train),val_images=len(val),
                source='Final_Project.zip cprd implementation',hog=cfg['hog'],sampling=cfg['sampling']),
                protocol='Shared HF train images; val-only selection; original external video frames; same-frame detection, no tracker or delay',
                limitations=['HF val has adjacent training frames; external recordings remain excluded from detector fitting.',
                             'The ZIP sampling option only_ok_frames_for_negatives is disabled: all annotated training frames may supply negatives, matching the shared-image baseline.',
                             'Existing YOLO detections reused; pretraining and optimisation differ.',
                             'Reference boxes are fused automatic annotations, not independently exhaustive human labels.',
                             'The same evaluator is used for HOG, old classic and YOLO; AP50 and top-box success are different metrics.'])
    (OUT/'report.json').write_text(json.dumps(result,indent=2))
    print('DONE',OUT/'report.json',flush=True)


if __name__=='__main__':main()
