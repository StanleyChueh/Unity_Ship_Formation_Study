"""Measured HOG/YOLO boxes on the same fixed frames used by the previous deck."""
import json
from pathlib import Path
import sys

import cv2

ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT/'Tools/pr_course/drone')]
import analyze as an
import replay as rp


def main():
    exp=ROOT/'Experiments/PR_Course/hog_comparison'
    out=ROOT/'Documentation/PR_Course/hog_validated/.build';out.mkdir(parents=True,exist_ok=True)
    selected=json.loads((exp/'selection.json').read_text())
    threshold=selected['methods']['HOG+SVM']['threshold']
    replacements={}
    for video,index,part in [('testv4',350,'image5.png'),('testv4',200,'image6.png'),
                              ('img7888',200,'image7.png'),('img7923',200,'image8.png')]:
        ds=json.loads((exp/f'detections_hog_svm_{video}.json').read_text())['frames'][index]
        ds=[d for d in ds if d[4]>=threshold and (d[2]-d[0])*(d[3]-d[1])<=.3*1920*1080]
        hog=max(ds,key=lambda d:d[4])[:4] if ds else None
        yolo=json.loads((ROOT/f'Experiments/PR_Course/drone/yolo_{video}.json').read_text())['frames'][index]
        yolo=rp.det_filter(yolo,1920,1080,.22)
        yolo=max(yolo,key=lambda d:d[4])[:4] if yolo else None
        gt,_=an.fuse_gt(str(ROOT/f'Experiments/PR_Course/drone/gt_dino_{video}.json'))
        image=cv2.imread(str(exp/f'frames/{video}/{index:05d}.png'));assert image is not None
        for b,color in [(gt[index],(80,200,60)),(hog,(52,104,235)),(yolo,(214,120,42))]:
            if b is not None:cv2.rectangle(image,tuple(round(x) for x in b[:2]),tuple(round(x) for x in b[2:4]),color,3)
        path=out/f'{video}_{index}.png';cv2.imwrite(str(path),image)
        replacements['ppt/media/'+part]=str(path)
    (out/'image_replacements.json').write_text(json.dumps(replacements,indent=2))


if __name__=='__main__':main()
