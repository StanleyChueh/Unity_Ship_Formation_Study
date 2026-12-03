"""Drone-only revision with separate detector and tracker result sections.

Reuses the inspected editable OOXML template because this host has no supplied
Artifact Tool runtime. Reads completed experiment results; no model is refitted.
"""
import io
import json
import posixpath
import re
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from lxml import etree as E
from openpyxl import load_workbook

from revise_matched_deck import ROOT, NS, TAG, replace_body

SOURCE=ROOT/'Documentation/PR_Course/revised/PR_Final_Presentation_Corrected.pptx'
OUT=ROOT/'Documentation/PR_Course/drone_only'


def xml_bytes(root):
    return E.tostring(root,xml_declaration=True,encoding='UTF-8',standalone=True)


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    with ZipFile(SOURCE) as z:parts={n:z.read(n) for n in z.namelist()}
    report=json.loads((ROOT/'Experiments/PR_Course/matched_training/drone/report.json').read_text())
    slides={i:E.fromstring(parts[f'ppt/slides/slide{i}.xml']) for i in range(1,17) if i!=8}
    shapes={i:r.findall('.//p:sp',NS) for i,r in slides.items()}
    def text(i,j,value,size=None):replace_body(shapes[i][j].find('p:txBody',NS),value,size)
    def regular(i,j):
        for pr in shapes[i][j].findall('.//a:rPr',NS):pr.set('b','0')
    def score(v,L,arm):return report['tracking'][f'yolo|L{L}|{v}'][arm]['success50']
    videos=['testv4','img7888','img7923']

    text(1,3,'Drone detection on individual images and tracking across video frames',12)
    text(2,2,['Drone videos only','Outdoor flights and a separate indoor Tello video provide different target views and backgrounds.'],11)
    text(2,3,'Two experiments: recognise the drone in one image, then estimate its current box when detections arrive late.',14)
    regular(2,3)
    text(2,7,'Detector accuracy',15)
    text(2,8,'Traditional detector versus YOLOv8',12)
    text(2,12,'Tracking with delayed detections',15)
    text(2,13,'YOLO output versus fitted-Q tracker',12)
    # Replace the former application thumbnail with an actual indoor drone frame.
    parts['ppt/media/image3.jpg']=(OUT/'.build/tello_intro.jpg').read_bytes()

    text(4,0,'Separate Detector and Tracker Experiments')
    text(4,11,'OUTPUT USED IN EACH EXPERIMENT',11)
    text(4,14,['Detector experiment','Same-image box, no tracker or delay'],11)
    text(4,20,['Tracking experiment','YOLO + optical flow + fitted-Q Kalman'],11)
    text(4,24,'Detector: compare traditional and YOLOv8 boxes against the same image',12)
    text(4,26,'Tracker: compare delayed YOLO output with the fitted-Q tracker output',12)
    # Remove the unused middle tracker card and bring the retained cards together.
    for j in (15,16,17):
        node=shapes[4][j];node.getparent().remove(node)
    for j in (18,19,20):
        off=shapes[4][j].find('p:spPr/a:xfrm/a:off',NS)
        off.set('y',str(int(off.get('y'))-329184))
    text(4,22,['Output','box'],14)

    text(10,0,'Tracker Method: Optical Flow and Fitted Q')
    text(10,1,'TRACKER METHOD')
    text(10,4,'Estimate the current drone box',15)
    text(10,5,['YOLO provides image detections. Optical flow follows movement between frames.',
                    'The Kalman filter predicts the box and corrects it when a measurement arrives.',
                    'Q describes motion uncertainty. R describes measurement uncertainty.',
                    'Evaluate the output on the current frame with detections arriving 1 or 3 frames late.'],12)
    text(10,8,'Fit Q using training sequences',15)
    text(10,11,'Q = α × Q₀',20)
    text(10,12,['Q₀ is a fixed diagonal reference matrix. Select α from {0.3, 1, 3, 10, 30, 100, 300, 1000}.',
                     'Use training annotations to retain correct associations. Freeze α before scoring the other video.'],12)
    text(5,2,'Detector scores: same image, no tracker or delay. Tracker scores: current frame, detections delayed by 1 or 3 frames. Ground truth covers 524, 881 and 327 frames respectively.',10.5)
    regular(5,2)
    # Keep result captions explicit about which experiment is being reported.
    text(6,0,'Detector Results: Traditional versus YOLOv8')
    text(6,1,'DETECTOR RESULTS')
    text(11,0,'Detector Check: Training and Validation Fit')
    text(11,1,'DETECTOR DIAGNOSTIC')
    text(12,0,'Detector Results on Fixed Drone Images')
    text(12,1,'DETECTOR EXAMPLES')
    text(12,12,'Same-image detections, without tracking or delay. Green: reference box. Orange: traditional detector. Blue: YOLOv8. Each image uses frame 200 of its video.',11)
    regular(12,12)
    # Tracker comparison contains two arms only, with identical YOLO inputs.
    text(13,0,'Tracker Results with One-Frame Detection Delay')
    text(13,1,'TRACKER RESULTS')
    text(13,2,'Identical YOLO detections. Compare the latest delayed box with the fitted-Q tracker on the current frame.',11)
    gains=[report['tracking'][f'yolo|L{L}|{v}']['learned_vs_only']['gain_pp'] for v in videos for L in (1,3)]
    text(13,3,f'{min(gains):+.1f} to {max(gains):+.1f}',23)
    text(13,4,'percentage points versus delayed YOLO output across the 6 video/delay cases.',12)
    text(13,5,f'{score("img7923",1,"learned"):.0f}% vs {score("img7923",1,"only"):.0f}%',27)
    ci=report['tracking']['yolo|L1|img7923']['learned_vs_only']['ci95']
    text(13,6,f'Tello: tracker versus delayed YOLO output. Gain: 95% block-bootstrap CI [{ci[0]:+.0f}, {ci[1]:+.0f}] points.',12)
    text(14,0,'Tracker Q Fitting Uses Other Video Sequences')
    text(14,1,'TRACKER TRAINING')
    text(14,4,'Fit α in Q = α Q₀. Keep the matrix structure, R and gates fixed.',12)
    text(14,2,'Selected Q multipliers for the tracker, not accuracy. Fit on the other original video, or pool both originals for Tello.',11)
    text(15,0,'Tracker Results at Two Detection Delays')
    text(15,1,'TRACKER RESULTS')
    text(15,2,'Current-frame success with IoU >= 0.5. Both methods receive the same delayed YOLO detections. The original mean averages the two outdoor videos.',11)
    regular(15,2)
    table=slides[15].find('.//a:tbl',NS)
    def cell(row,col,value,size=14):
        tc=table.findall('a:tr',NS)[row].findall('a:tc',NS)[col]
        replace_body(tc.find('a:txBody',NS),value,size)
        return tc
    cell(0,0,'Output / delay',12)
    for row,(arm,L,label) in enumerate([('only',1,'YOLO output / 1 frame'),('learned',1,'Fitted-Q tracker / 1 frame'),
                                       ('only',3,'YOLO output / 3 frames'),('learned',3,'Fitted-Q tracker / 3 frames')],1):
        tc=cell(row,0,label,12)
        for pr in tc.findall('.//a:rPr',NS):
            pr.set('b','0')
            for fill in pr.findall('a:solidFill',NS):pr.remove(fill)
            fill=E.Element(TAG('a','solidFill'))
            E.SubElement(fill,TAG('a','srgbClr'),val='1F2933')
            pr.insert(1 if len(pr) and pr[0].tag==TAG('a','ln') else 0,fill)
        values=[score('testv4',L,arm),score('img7888',L,arm),
                (score('testv4',L,arm)+score('img7888',L,arm))/2,score('img7923',L,arm)]
        for col,value in enumerate(values,1):
            tc=cell(row,col,f'{value:.1f}%',15)
            for pr in tc.findall('.//a:rPr',NS):pr.set('b','1' if arm=='learned' else '0')
            pr=tc.find('a:tcPr',NS)
            for fill in list(pr):
                if fill.tag in (TAG('a','solidFill'),TAG('a','noFill')):pr.remove(fill)
            E.SubElement(E.SubElement(pr,TAG('a','solidFill')),TAG('a','srgbClr'),val='E3F5EE' if arm=='learned' else 'FFFFFF')

    text(7,0,'Detector Findings and Tracker Findings')
    text(7,4,'Detector findings',16)
    text(7,5,['Same-image success: traditional 4.6%, YOLOv8 84.6%, averaged over the two outdoor videos.',
                   'Traditional success is also low on training images (7.8%) and validation images (1.7%).',
                   'Tracking and detection delay cannot explain these detector-only failures.',
                   'Shared training images do not match pretraining, model capacity or optimisation.'],12)
    text(7,8,'Tracker findings',16)
    text(7,9,['Fitted-Q tracking scores higher in all 6 tested video/delay cases.',
                   'IMG_7888 at one-frame delay: +0.9 points. Its 95% interval includes zero.',
                   'Three-frame fits reach the Q-grid boundary. A larger optimum remains possible.',
                   'Tracking estimates the current box using delayed detections. Image detection is a separate test.'],12)
    regular(7,5);regular(7,9)
    text(7,11,'Detector work: improve features and proposal recall. Tracker work: test more sequences and a wider Q-search range.',11)
    text(16,4,'Detector conclusion',16)
    text(16,5,'With no tracker or delay, this traditional detector trails YOLOv8. Its weak training fit needs improvement.',12)
    text(16,8,'Tracker conclusion',16)
    text(16,9,'The fitted-Q tracker improves current-frame box estimation over delayed YOLO output in the tested drone videos.',12)
    text(16,10,'Report image detection accuracy and delayed-video tracking performance as separate experiments.',14)
    text(16,12,['Detector: improve features using validation images.',
                     'Detector: add independently annotated test images.',
                     'Tracker: test more motion sequences and delay levels.',
                     'Tracker: extend the Q grid and model the frame interval.'],12)

    def chart(slide_id,keep,names,values):
        rel=E.fromstring(parts[f'ppt/slides/_rels/slide{slide_id}.xml.rels'])
        path=posixpath.normpath('ppt/slides/'+next(r.get('Target') for r in rel if r.get('Type').endswith('/chart')))
        root=E.fromstring(parts[path]);plot=root.find('.//c:barChart',NS)
        series=plot.findall('c:ser',NS)
        retained=[series[i] for i in keep]
        for ser in series:
            if ser not in retained:plot.remove(ser)
        rp=posixpath.dirname(path)+'/_rels/'+posixpath.basename(path)+'.rels'
        rel=E.fromstring(parts[rp]);target=next(r.get('Target') for r in rel if r.get('Type').endswith('/package'))
        wp=posixpath.normpath(posixpath.dirname(path)+'/'+target)
        wb=load_workbook(io.BytesIO(parts[wp]));ws=wb.active
        for row in ws.iter_rows(min_col=2):
            for c in row:c.value=None
        for index,(ser,name,vals) in enumerate(zip(retained,names,values)):
            ser.find('c:idx',NS).set('val',str(index));ser.find('c:order',NS).set('val',str(index))
            letter=chr(66+index)
            tx=ser.find('c:tx/c:strRef',NS);tx.find('c:f',NS).text=f'Sheet1!${letter}$1';tx.find('.//c:v',NS).text=name
            ws.cell(1,index+2,name)
            ref=ser.find('c:val/c:numRef',NS);ref.find('c:f',NS).text=f'Sheet1!${letter}$2:${letter}${len(vals)+1}'
            pts=ref.findall('c:numCache/c:pt/c:v',NS);assert len(pts)==len(vals)
            for row,(p,v) in enumerate(zip(pts,vals),2):
                p.text=f'{v:.1f}';ws.cell(row,index+2,float(f'{v:.1f}'))
        buf=io.BytesIO();wb.save(buf);parts[wp]=buf.getvalue();parts[path]=xml_bytes(root)
    chart(13,[0,2],['Delayed YOLO output','YOLO + fitted-Q tracker'],
          [[score(v,1,a) for v in videos] for a in ('only','learned')])
    chart(14,[1,2],['Fit: 1-frame delay','Fit: 3-frame delay'],
          [[report['q_fits'][f'yolo|L{L}|{v}']['q'] for v in videos] for L in (1,3)])

    # Remove the former application slide, then update all visible page numbers.
    pres=E.fromstring(parts['ppt/presentation.xml']);rel=E.fromstring(parts['ppt/_rels/presentation.xml.rels'])
    dropped=next(r for r in rel if r.get('Target')=='slides/slide8.xml');rid=dropped.get('Id');rel.remove(dropped)
    for s in pres.findall('.//p:sldId',NS):
        if s.get(TAG('r','id'))==rid:s.getparent().remove(s)
    targets={r.get('Id'):r.get('Target') for r in rel}
    order=[int(re.search(r'slide(\d+)\.xml',targets[s.get(TAG('r','id'))]).group(1)) for s in pres.findall('.//p:sldId',NS)]
    for page,i in enumerate(order,1):
        for t in slides[i].findall('.//a:t',NS):
            if t.text and re.fullmatch(r'\d+ / 16',t.text):t.text=f'{page} / {len(order)}'
        parts[f'ppt/slides/slide{i}.xml']=xml_bytes(slides[i])
        note_path=f'ppt/notesSlides/notesSlide{i}.xml';note=E.fromstring(parts[note_path])
        for body in note.findall('.//p:sp/p:txBody',NS):
            replace_body(body,['Drone-only experiments. Detector results compare traditional and YOLOv8 boxes with the same image, with no tracking or delay. '
                'Tracker results compare delayed YOLO output with optical flow and a Kalman tracker whose Q scale is fitted on training video. '
                'These experiments measure different conditions and their scores must not be treated as interchangeable. '
                'Data: Tingwei-0213/drone_dataset_v4, revision '+report['training']['revision']+'. '
                'Traditional training: 555 images and 553 boxes. Validation: 117 images, diagnostic only. '
                'The user confirms neither original evaluation video trained YOLO. The traditional detector also excludes those videos from image training. '
                'For Q, fit on IMG_7888 and score testv4, and vice versa. For Tello, pool both original sequences for fitting. '
                'Q fitting uses annotation-filtered innovation likelihood. Original YOLO prediction caches are reused unchanged. '
                'All three-frame Q selections reach 1000, the grid boundary. The one-frame IMG_7888 tracker-gain interval includes zero. '
                'Results: Experiments/PR_Course/matched_training/drone/report.json and sanity.json.'])
        parts[note_path]=xml_bytes(note)
    parts['ppt/presentation.xml']=xml_bytes(pres);parts['ppt/_rels/presentation.xml.rels']=xml_bytes(rel)
    removed={'ppt/slides/slide8.xml','ppt/slides/_rels/slide8.xml.rels',
             'ppt/notesSlides/notesSlide8.xml','ppt/notesSlides/_rels/notesSlide8.xml.rels'}
    for path in removed:parts.pop(path,None)
    types=E.fromstring(parts['[Content_Types].xml'])
    for child in list(types):
        if child.get('PartName','').lstrip('/') in removed:types.remove(child)
    parts['[Content_Types].xml']=xml_bytes(types)
    # Remove unreferenced media from the deleted slide as well.
    referenced=set()
    for name,data in list(parts.items()):
        if not name.endswith('.rels'):continue
        base=posixpath.dirname(posixpath.dirname(name))
        for r in E.fromstring(data):
            if r.get('TargetMode')!='External':referenced.add(posixpath.normpath(base+'/'+r.get('Target','')))
    for name in list(parts):
        if name.startswith('ppt/media/') and name not in referenced:parts.pop(name)
    path=OUT/'Drone_Detector_and_Tracker_Results.pptx'
    with ZipFile(path,'w',ZIP_DEFLATED) as z:
        for n,b in parts.items():z.writestr(n,b)
    print(path)


if __name__=='__main__':main()
