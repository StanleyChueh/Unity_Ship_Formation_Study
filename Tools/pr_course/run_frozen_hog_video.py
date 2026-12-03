"""Evaluate an independently scheduled video using the already frozen HOG model."""
import argparse
import json
import multiprocessing as mp
import pickle

import yaml
import evaluate_zip_hog as ex


def main():
    parser=argparse.ArgumentParser();parser.add_argument('video',choices=ex.VIDEOS)
    parser.add_argument('--workers',type=int,default=6)
    parser.add_argument('--svm-variants',action='store_true');args=parser.parse_args()
    if args.svm_variants:
        from evaluate_hog_svm_variants import METHODS,worker
        cfg=yaml.safe_load((ex.HERE/'zip_detector/configs/default.yaml').read_text())
        selection=json.loads((ex.OUT/'selection.json').read_text())
        models=pickle.loads((ex.OUT/'models.pkl').read_bytes())
        payload=dict(hog=ex.HogParams.from_cfg(cfg['hog']),det=cfg['detector'],selection=selection,
                     models={n:models[n] for n in METHODS.values()})
        paths=sorted((ex.OUT/'frames'/args.video).glob('*.png'))
        checkpoint=ex.OUT/f'svm_frames_{args.video}.jsonl'
        assert not checkpoint.exists(), 'This independent worker requires an unstarted video'
        with mp.get_context('spawn').Pool(args.workers,initializer=ex.init_worker,initargs=(payload,)) as pool:
            with checkpoint.open('w',buffering=1) as f:
                for count,(i,d) in enumerate(pool.imap_unordered(worker,list(enumerate(paths))),1):
                    f.write(json.dumps([i,d])+'\n')
                    if count%50==0:print(f'SVM {args.video}: {count}/{len(paths)}',flush=True)
        print('DONE independent SVM video',args.video,flush=True)
        return
    target=ex.OUT/f'detections_{args.video}.json'
    if target.exists():return
    cfg=yaml.safe_load((ex.HERE/'zip_detector/configs/default.yaml').read_text())
    selection=json.loads((ex.OUT/'selection.json').read_text());name=selection['selected_method']
    model=pickle.loads((ex.OUT/'models.pkl').read_bytes())[name]
    state=dict(hog=ex.HogParams.from_cfg(cfg['hog']),det=cfg['detector'],model=model,selected=selection['methods'][name])
    paths=sorted((ex.OUT/'frames'/args.video).glob('*.png'));assert paths
    frames=[None]*len(paths)
    with mp.get_context('spawn').Pool(args.workers,initializer=ex.init_worker,initargs=(state,)) as pool:
        for done,(i,ds) in enumerate(pool.imap_unordered(ex.detector_job,list(enumerate(paths))),1):
            frames[i]=ds
            if done%50==0:print(f'{args.video}: {done}/{len(paths)}',flush=True)
    temp=target.with_suffix('.json.partial')
    temp.write_text(json.dumps(dict(W=1920,H=1080,frames=frames),default=float));temp.replace(target)
    print('DONE',target,flush=True)


if __name__=='__main__':main()
