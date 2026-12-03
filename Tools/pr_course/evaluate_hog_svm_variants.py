"""External tests for the other two predefined, validation-frozen HOG families."""
import json
import multiprocessing as mp
import pickle

import cv2
import yaml
import evaluate_zip_hog as ex

METHODS={'hog_svm':'HOG+SVM','hog_pca_svm':'HOG+PCA+SVM'}


def worker(args):
    index,path=args
    state=ex.STATE;gray=ex.to_gray(cv2.imread(str(path)))
    candidates,_=ex.dense_candidates(gray,ex.levels_for(state['det'],state['hog'],gray.shape[1],gray.shape[0]),
                                    state['hog'],state['models'],state['det']['pre_nms_topk'])
    result={}
    for key,name in METHODS.items():
        s=state['selection']['methods'][name]
        b,v=ex.postprocess(candidates[name],s['stride_cells'],s['level_subsample'],s['nms_iou'],100)
        result[key]=[[*map(float,bb),float(vv)] for bb,vv in zip(b,v)]
    return index,result


def main():
    cfg=yaml.safe_load((ex.HERE/'zip_detector/configs/default.yaml').read_text())
    selection=json.loads((ex.OUT/'selection.json').read_text())
    models=pickle.loads((ex.OUT/'models.pkl').read_bytes())
    models={name:models[name] for name in METHODS.values()}
    payload=dict(hog=ex.HogParams.from_cfg(cfg['hog']),det=cfg['detector'],models=models,selection=selection)
    report=json.loads((ex.OUT/'report.json').read_text())
    # Correct the report's sampling metadata to the actual cached training run.
    report['training']['sampling']['only_ok_frames_for_negatives']=False
    note='All annotated training frames may supply negatives (supported ZIP option only_ok_frames_for_negatives=false), matching the previous shared-image baseline.'
    if note not in report['limitations']:report['limitations'].append(note)
    with mp.get_context('spawn').Pool(8,initializer=ex.init_worker,initargs=(payload,)) as pool:
        for video in ex.VIDEOS:
            paths=sorted((ex.OUT/'frames'/video).glob('*.png'))
            checkpoint=ex.OUT/f'svm_frames_{video}.jsonl';done={}
            if checkpoint.exists():
                for line in checkpoint.read_text().splitlines():
                    try:
                        i,d=json.loads(line);done[int(i)]=d
                    except json.JSONDecodeError:pass
            pending=[(i,path) for i,path in enumerate(paths) if i not in done]
            with checkpoint.open('a',buffering=1) as f:
                for count,(i,d) in enumerate(pool.imap_unordered(worker,pending),1):
                    done[i]=d;f.write(json.dumps([i,d])+'\n')
                    if count%100==0:print(f'SVM variants {video}: {len(done)}/{len(paths)}',flush=True)
            gt,_=ex.an.fuse_gt(str(ex.DRONE/f'gt_dino_{video}.json'))
            for key,name in METHODS.items():
                frames=[done[i][key] for i in range(len(paths))]
                threshold=selection['methods'][name]['threshold']
                (ex.OUT/f'detections_{key}_{video}.json').write_text(json.dumps(dict(W=1920,H=1080,frames=frames)))
                report['external'][video][key]=ex.evaluate(frames,gt,threshold)
                print('RESULT',video,key,report['external'][video][key],flush=True)
            (ex.OUT/'report.json').write_text(json.dumps(report,indent=2))
    report['protocol']+='; all three predefined HOG families evaluated with settings frozen on validation'
    (ex.OUT/'report.json').write_text(json.dumps(report,indent=2))
    print('DONE all three HOG family evaluations',flush=True)


if __name__=='__main__':main()
