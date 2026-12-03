"""Render measured boxes on fixed image indices for the corrected slides."""
import json
from pathlib import Path
import sys
import cv2

ROOT=Path(__file__).resolve().parents[3]
sys.path[:0]=[str(ROOT/'Tools/pr_course'),str(ROOT/'Tools/pr_course/drone')]
import usv_replay as u
import analyze as an
import replay as rp

OUT=ROOT/'Documentation/PR_Course/revised/.build'
OUT.mkdir(parents=True,exist_ok=True)
draft='--draft' in sys.argv


def draw(image,gt,classic,yolo):
    for box,color in ((gt,(80,200,60)),(classic,(52,104,235)),(yolo,(214,120,42))):
        if box is not None:
            cv2.rectangle(image,tuple(round(x) for x in box[:2]),tuple(round(x) for x in box[2:4]),color,3)
    return image


def top(ds,width,height):
    ds=rp.det_filter(ds,width,height,rp.DET_THR)
    return max(ds,key=lambda d:d[4])[:4] if ds else None


def main():
    base=ROOT/'Experiments/PR_Course/matched_training'
    examples={}
    for video,index,target in [('testv4',350,'ppt/media/image5.png'),
                               ('testv4',200,'ppt/media/image6.png'),
                               ('img7888',200,'ppt/media/image7.png'),
                               ('img7923',200,'ppt/media/image8.png')]:
        dets=json.loads((base/f'drone/detections_classic_{video}.json').read_text())['frames']
        yolo=json.loads((base/f'drone/detections_yolo_{video}.json').read_text())['frames']
        gt,_=an.fuse_gt(str(ROOT/f'Experiments/PR_Course/drone/gt_dino_{video}.json'))
        cap=cv2.VideoCapture(str(ROOT/f'Experiments/PR_Course/drone/videos/{video}.mp4'))
        cap.set(cv2.CAP_PROP_POS_FRAMES,index);ok,im=cap.read();cap.release();assert ok
        draw(im,gt[index],top(dets[index],1920,1080),top(yolo[index],1920,1080))
        path=OUT/f'example_{video}_{index}.png';cv2.imwrite(str(path),im);examples[target]=str(path)
    (OUT/'image_replacements.json').write_text(json.dumps(examples,indent=2))


if __name__=='__main__':main()
