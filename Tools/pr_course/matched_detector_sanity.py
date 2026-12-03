"""Check in-distribution detection without changing any trained settings."""
import json
import multiprocessing as mp
import pickle
from pathlib import Path

import matched_drone_experiment as ex


def main():
    model=pickle.loads((ex.OUT/'traditional_model.pkl').read_bytes())
    report={}
    with mp.Pool(4,initializer=ex.init_detector,initargs=(model,)) as pool:
        for split in ('train','val'):
            paths=sorted((ex.DATA/'images'/split).glob('*.jpg'))
            results=pool.map(ex.detect_path,paths,chunksize=4)
            gt=[];frames=[]
            for p,(ds,t) in zip(paths,results):
                image,boxes=ex.read_item(p)
                # Source files in this dataset are 1920x1080.
                assert image.shape[:2]==(540,960)
                gt.append([x*2 for x in boxes[0]] if boxes else None)
                assert len(boxes)<=1
                frames.append(ds)
            report[split]=ex.frame_metrics(frames,gt,.22)
            print(split,report[split],flush=True)
    (ex.OUT/'sanity.json').write_text(json.dumps(report,indent=2))


if __name__=='__main__':main()
