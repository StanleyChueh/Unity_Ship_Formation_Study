"""Revise the existing editable deck in place at the OOXML part level.

The supplied Artifact Tool runtime is unavailable on this host. This fallback
preserves the source deck's masters, layouts, editable charts and tables without
round-tripping through an alternate presentation authoring library.
"""
import copy
import io
import json
import posixpath
import sys
import subprocess
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

from lxml import etree as E
import numpy as np
from openpyxl import load_workbook

ROOT=Path(__file__).resolve().parents[3]
DEST=ROOT/'Documentation/PR_Course/revised'
SRC=ROOT/'Documentation/PR_Course/PR_Final_Presentation.pptx'
NS={'a':'http://schemas.openxmlformats.org/drawingml/2006/main',
    'p':'http://schemas.openxmlformats.org/presentationml/2006/main',
    'c':'http://schemas.openxmlformats.org/drawingml/2006/chart',
    'r':'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
TAG=lambda p,n:'{'+NS[p]+'}'+n


def replace_body(body,lines,size=None):
    """Reuse original paragraph/run formatting while replacing complete text."""
    if isinstance(lines,str):lines=lines.split('\n')
    old=body.findall('a:p',NS)
    for p in old:body.remove(p)
    for i,line in enumerate(lines):
        p=copy.deepcopy(old[min(i,len(old)-1)]) if old else E.Element(TAG('a','p'))
        props=p.find('a:pPr',NS)
        runprops=p.find('a:r/a:rPr',NS)
        for child in list(p):
            if child.tag!=TAG('a','pPr'):p.remove(child)
        r=E.SubElement(p,TAG('a','r'))
        if runprops is not None:r.append(copy.deepcopy(runprops))
        if size:
            rp=r.find('a:rPr',NS)
            if rp is None:rp=E.SubElement(r,TAG('a','rPr'))
            rp.set('sz',str(round(size*100)))
        E.SubElement(r,TAG('a','t')).text=line
        body.append(p)


def main():
    DEST.mkdir(parents=True,exist_ok=True)
    with ZipFile(SRC) as z:parts={n:z.read(n) for n in z.namelist()}
    report=json.loads((ROOT/'Experiments/PR_Course/matched_training/drone/report.json').read_text())
    sanity=json.loads((ROOT/'Experiments/PR_Course/matched_training/drone/sanity.json').read_text())
    draft='--draft' in sys.argv
    # The corrected deliverable is drone-focused. Legacy USV values are loaded
    # only while editing the inherited objects, then replaced below in full.
    usv_path=ROOT/'Experiments/PR_Course/classic/eval.json'
    usv=json.loads(usv_path.read_text())
    legacy_usv=json.loads((ROOT/'Experiments/PR_Course/usv/usv_report.json').read_text())
    groups=usv['groups']; videos=['testv4','img7888','img7923']
    slides={i:E.fromstring(parts[f'ppt/slides/slide{i}.xml']) for i in range(1,17)}
    def text(i,j,lines,size=None):
        shape=slides[i].findall('.//p:sp',NS)[j]
        replace_body(shape.find('p:txBody',NS),lines,size)
    def cell(i,r,c,lines,size=None):
        body=slides[i].find('.//a:tbl',NS).findall('a:tr',NS)[r].findall('a:tc',NS)[c].find('a:txBody',NS)
        replace_body(body,lines,size)
    def tr(source,v,L=1,arm='learned'):return report['tracking'][f'{source}|L{L}|{v}'][arm]['success50']
    def sf(source,v):return report['same_frame'][v][source]['success50']
    def pct(v):return f'{v:.1f}%'
    def avg(source,arm):return float(np.mean([tr(source,v,arm=arm) for v in videos[:2]]))

    text(1,3,'Shared drone training images, external video tests and a USV simulator',12)
    text(2,0,'Detector Accuracy and Tracker Calibration')
    text(2,7,'How does a course-method detector compare with YOLOv8?',16)
    text(2,8,'Same drone training images, different models',13)
    text(2,12,'Can data-based tracker calibration improve YOLOv8?',16)
    text(2,13,'Manual Q versus a Q scale fitted from sequences',13)
    # Physical slide4 is displayed as page5 in the source presentation order.
    text(4,0,'Detector and Tracker Comparisons')
    text(4,7,['Traditional detector','Fisher LDA, PCA and Gaussian Bayes'],12)
    text(4,10,['YOLOv8s','Same task-specific drone training images'],12)
    text(4,14,['No tracker','Current-image box for detector evaluation'],11)
    text(4,17,['Baseline tracker','Optical flow + Kalman, manual Q'],11)
    text(4,20,['Same tracker, fitted Q','Select Q scale using training sequences'],11)
    text(4,24,'Comparison 1: detector only, same image, no tracking and no delay',13)
    text(4,26,'Comparison 2: fixed detections, manual Q versus fitted Q, with delay',13)
    geometry=report['training']['geometry'];tw,th,widths=geometry
    text(9,7,f'Drone: {tw}x{th} grayscale and gradient patches, standardised per channel ({2*tw*th} features). USV: 24x17 patches.',12)
    text(9,13,f'Learn the separating direction from positive and background patches. Shrinkage stabilises covariance. Drone: {len(widths)} scales.',12)
    text(9,25,'Keep up to 10 proposals. PCA to 30 dimensions, then fit one regularised Gaussian per class and compute a posterior.',12)
    text(9,26,[f'Drone detector training: {report["training"]["train_images"]} Hugging Face training images and {report["training"]["train_boxes"]} boxes, shared with YOLOv8.',
                  'USV: separate simulator training folds. No evaluation video trains the drone detector.'],12)
    text(10,4,'Baseline: manually selected settings',16)
    text(10,5,['Optical flow estimates movement between frames. The Kalman filter predicts and corrects the box.',
                   'Q describes uncertainty in predicted motion. R describes uncertainty in measurements.',
                   'Manual Q fixes these motion settings in code. The baseline also uses confidence and distance gates.',
                   'The same tracker structure serves both variants.'],12)
    text(10,8,'Fit a scale for Q from ordered training video',16)
    text(10,9,'Innovation = measured box minus predicted box. Select the Q scale that best explains these errors under a Gaussian model.',13)
    text(10,11,'Q = alpha Qbaseline,   alpha selected by likelihood',17)
    text(10,12,['Search alpha in {0.3, 1, 3, 10, 30, 100, 300, 1000} for drone sequences. Keep R and the gates fixed.',
                    'Training annotations retain sufficiently correct associations. Freeze alpha before scoring the other video.'],12)
    # Setup table: detector training and Q fitting have distinct roles.
    cell(5,1,0,'Data',12)
    cell(5,1,1,'555 training images, 117 validation images. External videos: testv4, IMG_7888 and Tello IMG_7923.',11)
    cell(5,2,1,'Dataset boxes for training. Existing fused Grounding DINO boxes for video evaluation, independent of YOLO.',11)
    cell(5,3,1,'Both detectors use HF train. Q: fit on one external video, test on the other. Tello: fit Q on both.',11)
    cell(5,3,2,'Traditional detector and Q use training seeds. Test seeds remain separate. YOLO checkpoint unchanged.',11)
    cell(5,4,1,'Detector: same-frame top-box IoU >= 0.5, no delay. Tracker: current-frame IoU with 1- or 3-frame delay.',11)
    cell(5,4,2,'Same-frame detector comparison. Tracking comparison retains a one-step detection delay.',11)
    text(5,2,'Drone AP50 also sweeps detection scores on annotated frames. Q fitting uses training sequences only. YOLO retains pretrained features and its existing checkpoint.',11)
    text(6,2,'Same-frame images, no tracker or delay. Share of annotated frames with top-box IoU >= 0.5.',11)
    text(6,9,[f'Shared training images do not close the gap: {sf("classic","testv4"):.1f}% versus {sf("yolo","testv4"):.1f}% on testv4.',
                  f'Traditional AP50: {report["same_frame"]["testv4"]["classic"]["ap50"]:.1f}%. YOLO AP50: {report["same_frame"]["testv4"]["yolo"]["ap50"]:.1f}%.',
                  'This tests this fixed-feature implementation. It does not establish a limit for all traditional detectors.'],13)
    text(11,2,'Same-frame detector comparison, no tracker or delay. Mean across 64 test sequences.',11)
    # Values here use an equal-sequence mean, matching top1_nodelay in eval.json.
    uall=groups['all'];night=groups['night']
    text(11,3,f'{uall["classic|top1_nodelay"]:.0f}% vs {uall["yolo|top1_nodelay"]:.0f}%',27)
    text(11,4,'same-frame images, all conditions',13)
    text(11,5,f'{night["classic|top1_nodelay"]:.0f}% vs {night["yolo|top1_nodelay"]:.0f}%',27)
    text(11,6,'night images, same-frame evaluation',13)
    seq=list(usv['per_seq'].values());a=np.array([s['classic|top1_nodelay'] for s in seq]);b=np.array([s['yolo|top1_nodelay'] for s in seq])
    stats=subprocess.run(['/home/stanley/miniconda3/envs/unity_boat/bin/python','-c',
        'import sys,json; from scipy.stats import wilcoxon; a,b=json.load(sys.stdin); print(wilcoxon(a,b).pvalue)'],
        input=json.dumps([a.tolist(),b.tolist()]),capture_output=True,text=True,check=True)
    p=float(stats.stdout.strip())
    text(11,7,f'{int((a>b).sum())} / {len(a)}',27)
    text(11,8,f'sequences favour the traditional detector (paired Wilcoxon p = {p:.1e})',12)
    text(12,2,'USV, clear: fixed frame 350',12)
    text(12,3,'USV, night: fixed frame 350',12)
    text(12,4,'Drone, IMG_7888: fixed frame 200',12)
    text(12,12,'Predictions from the corrected runs on fixed frames. Green: reference box. Orange: traditional. Blue: YOLOv8. Same frame, no tracking or delay.',12)
    gains=[report['tracking'][f'yolo|L{L}|{v}']['learned_vs_hand']['gain_pp'] for v in videos for L in (1,3)]
    wins=sum(g>0 for g in gains)
    text(13,2,'One-frame delay. Fit Q on the other video, or on both originals for Tello.',11)
    text(13,3,f'{min(gains):+.1f} to {max(gains):+.1f}',27)
    text(13,4,f'percentage points versus manual Q, across 6 tests. Improvement in {wins} of 6.',13)
    text(13,5,f'{tr("yolo","img7923"):.0f}% vs {tr("yolo","img7923",arm="only"):.0f}%',27)
    ci=report['tracking']['yolo|L1|img7923']['learned_vs_hand']['ci95']
    text(13,6,f'Tello: fitted Q versus detector only. Gain over manual Q: 95% block-bootstrap CI [{ci[0]:+.0f}, {ci[1]:+.0f}] points.',12)
    text(14,2,'64 test sequences. Training innovation likelihood selects Q = 10 x baseline. This is an empirical fit, not a frame-rate formula.',11)
    # Summary keeps delayed pipeline results, distinct from the detector pages.
    rows=[('classic','only'),('classic','learned'),('yolo','only'),('yolo','learned')]
    dark=[s for s in seq if s['group'] in ('night','night_rain','dark_storm')]
    matrix=[]
    for row,(source,arm) in enumerate(rows,1):
        key=f'{source}|'+('only' if arm=='only' else 'learnedQ')
        dark_value=100*sum(s[key]['s']*s[key]['n'] for s in dark)/sum(s[key]['n'] for s in dark)
        vals=[uall[key],dark_value,avg(source,arm),tr(source,'img7923',arm=arm)]
        matrix.append(vals)
        for col,value in enumerate(vals,1):cell(15,row,col,pct(value),15)
    # Remove old winner highlights, then highlight the actual maximum per column.
    table=slides[15].find('.//a:tbl',NS)
    for col in range(1,5):
        best=int(np.argmax(np.asarray(matrix)[:,col-1]))+1
        for row in range(1,5):
            tc=table.findall('a:tr',NS)[row].findall('a:tc',NS)[col]
            pr=tc.find('a:tcPr',NS)
            for child in list(pr):
                if child.tag in (TAG('a','solidFill'),TAG('a','noFill')):pr.remove(child)
            fill=E.SubElement(pr,TAG('a','solidFill'))
            E.SubElement(fill,TAG('a','srgbClr')).set('val','E3F5EE' if row==best else 'FFFFFF')
    text(15,2,'Pipeline scores include a one-frame detection delay. Drone columns average the two original videos equally. Detector-only image scores appear on pages 9 and 10.',11)
    text(7,4,'Limits of this traditional implementation',16)
    text(7,5,[f'Training-image success: {sanity["train"]["success50"]:.1f}%. Validation: {sanity["val"]["success50"]:.1f}%. Weak fitting is already visible before external testing.',
                   'A single grayscale-and-gradient template struggles with appearance and background variation.',
                   'Both drone detectors share task-specific images. YOLO also benefits from pretraining and a different model.',
                   'The results support this implementation comparison, not a universal claim about traditional methods.'],12)
    text(7,8,'What tracker calibration adds',16)
    text(7,9,[f'YOLO with fitted Q beats manual Q in {wins}/6 drone tests. The effect depends on the sequence and delay.',
                   'Detector training uses still images. Q fitting uses ordered sequences and training associations.',
                   'Classical and YOLO detections receive separate Q fits. Their measurement errors differ.',
                   'Sparse or incorrect detections can still cause tracking drift. A tracker cannot guarantee recovery.'],12)
    text(7,11,'Next detector improvement: stronger features and proposal recall, selected on validation data before another external test.',12)
    text(16,4,'Q1  Detector comparison with shared drone data',16)
    text(16,5,f'This traditional implementation trails YOLOv8 on external images: {np.mean([sf("classic",v) for v in videos[:2]]):.1f}% versus {np.mean([sf("yolo",v) for v in videos[:2]]):.1f}% top-box success. Its weak training fit also needs improvement.',13)
    text(16,8,'Q2  Tracker calibration from sequences',16)
    text(16,9,f'Fitting a Q scale improves YOLO tracking over manual Q in {wins}/6 drone tests. Keep the test sequence separate from every fit.',13)
    text(16,10,'Use images to compare detectors and ordered sequences to evaluate tracker calibration. Report each training source and its limitations.',14)
    text(16,12,['Improve traditional proposal recall and feature representation using validation data.',
                    'Add more independently annotated external videos.',
                    'Evaluate CPU latency and GPU latency separately.',
                    'Study Q scaling with a motion model that includes the actual frame interval.'],12)

    # Replace all inherited USV quantitative material. The shared dataset applies
    # to drone detectors, and the incomplete USV rerun must not enter this deck.
    cell(5,0,2,'Role of the data',12)
    cell(5,1,2,'Images teach appearance. Original frame order is unnecessary for detector training.',11)
    cell(5,2,2,'Training labels extract target and background patches. Video labels score boxes and filter training associations.',11)
    cell(5,3,2,'IMG_7888 and testv4 never train either detector. Each alternates between Q fitting and tracking evaluation.',11)
    cell(5,4,2,'No test sequence selects its own Q. Tello receives the Q fitted using both original sequences.',11)
    text(5,2,'555 training and 117 validation files. Val is a diagnostic set here. Ground truth is available on 524 / 594, 881 / 932 and 327 / 367 video frames. AP50 uses those annotated frames.',11)
    text(9,7,f'{tw}x{th} grayscale and gradient patches, standardised per channel. Each window contains {2*tw*th} features.',12)
    text(9,26,[f'Detector training: {report["training"]["train_images"]} Hugging Face training images and {report["training"]["train_boxes"]} boxes, shared with YOLOv8.',
                  'Window shape and search scales come from training boxes. No external evaluation video trains this detector.'],12)
    text(11,0,'Traditional Detector: Fitting and Generalisation')
    text(11,1,'DIAGNOSTIC  ·  DETECTOR')
    text(11,2,'Same-frame images, no tracker. A returned box can still be incorrect. Success requires IoU >= 0.5.',11)
    text(11,3,f'{sanity["train"]["success50"]:.1f}%',27)
    text(11,4,'success on its own training images',13)
    text(11,5,f'{sanity["val"]["success50"]:.1f}%',27)
    text(11,6,'success on validation images',13)
    text(11,7,'Weak fit',27)
    text(11,8,'The implementation struggles before external testing. Video delay cannot explain this result.',12)
    text(12,2,'testv4: fixed frame 200',12)
    text(12,3,'IMG_7888: fixed frame 200',12)
    text(12,4,'Tello IMG_7923: fixed frame 200',12)
    text(14,0,'Q Selection Uses Training Sequences')
    text(14,1,'METHOD CHECK  ·  TRACKER')
    text(14,2,'Bars show selected Q multipliers, not accuracy. The fitting videos differ from the video named on the x-axis.',11)
    text(14,3,'1 scale',27)
    text(14,4,'Fit alpha in Q = alpha Qbaseline. Keep the matrix structure, R and gates fixed.',12)
    text(14,5,'No test fit',27)
    text(14,6,'Fit on the other original video. For Tello, pool both originals.',12)
    text(14,7,'Grid limit',27)
    text(14,8,'All 3-frame fits select alpha = 1000, the upper search boundary. A larger optimum remains possible.',12)
    for col,heading in enumerate(['Pipeline','testv4','IMG_7888','Original mean','Tello'],0):cell(15,0,col,heading,12)
    matrix=[]
    for row,(source,arm) in enumerate(rows,1):
        vals=[tr(source,'testv4',arm=arm),tr(source,'img7888',arm=arm),avg(source,arm),tr(source,'img7923',arm=arm)]
        matrix.append(vals)
        for col,value in enumerate(vals,1):cell(15,row,col,pct(value),15)
    for col in range(1,5):
        best=int(np.argmax(np.asarray(matrix)[:,col-1]))+1
        for row in range(1,5):
            pr=table.findall('a:tr',NS)[row].findall('a:tc',NS)[col].find('a:tcPr',NS)
            for child in list(pr):
                if child.tag in (TAG('a','solidFill'),TAG('a','noFill')):pr.remove(child)
            E.SubElement(E.SubElement(pr,TAG('a','solidFill')),TAG('a','srgbClr')).set('val','E3F5EE' if row==best else 'FFFFFF')
    text(15,2,'All scores include one-frame detection delay. Original mean averages testv4 and IMG_7888 equally. Green identifies the best score in each column.',11)

    # Fit the revised wording to the source layout after rendering in LibreOffice.
    text(2,7,'Course-method detector versus YOLOv8',15)
    text(2,8,'Shared drone training images',12)
    text(2,12,'Does fitting Q improve tracking?',15)
    text(2,13,'Manual Q versus fitted Q',12)
    text(3,14,'Traditional',10)
    text(3,16,'YOLOv8',10)
    text(3,18,'Tracking',10)
    text(9,12,'Fisher LDA',15)
    text(10,8,'Fit Q from training sequences',15)
    text(10,9,['Innovation = measurement - prediction.','Choose alpha by Gaussian likelihood.'],12)
    text(10,11,'Q = α × Qbaseline',20)
    text(6,9,['Same training images: 3.8% versus 82.8% on testv4.',
                   'AP50: traditional 0.6%, YOLO 85.3%. These results describe this implementation.'],12)
    text(13,3,f'{min(gains):+.0f} to {max(gains):+.0f}',27)
    text(16,4,'Q1  Shared-data detection',16)
    text(16,5,'Traditional: 4.6% versus YOLOv8: 84.6%. Mean same-frame success on the two original videos. Weak training fit limits this baseline.',12)
    text(16,8,'Q2  Tracker calibration',16)
    text(16,9,'Fitted Q beats manual Q in 6/6 drone tests. Each test uses Q fitted on other sequences.',12)
    for slide_id,index in [(7,5),(7,9),(5,2),(12,12),(15,2)]:
        body=slides[slide_id].findall('.//p:sp',NS)[index].find('p:txBody',NS)
        for rp_ in body.findall('.//a:rPr',NS):rp_.set('b','0')
    for col in range(1,5):
        best=int(np.argmax(np.asarray(matrix)[:,col-1]))+1
        for row in range(1,5):
            body=table.findall('a:tr',NS)[row].findall('a:tc',NS)[col].find('a:txBody',NS)
            for rp_ in body.findall('.//a:rPr',NS):rp_.set('b','1' if row==best else '0')
    for t in table.findall('a:tr',NS)[2].findall('a:tc',NS)[0].findall('.//a:t',NS):
        if t.text and 'Traditional + learned Q' in t.text:t.text=t.text.replace('Traditional + learned Q','Traditional + Q fit')

    def update_chart(slide_id,series_values,categories=None,names=None,maximum=100):
        relpath=f'ppt/slides/_rels/slide{slide_id}.xml.rels'
        rels=E.fromstring(parts[relpath])
        chart_rel=next(r for r in rels if r.get('Type').endswith('/chart'))
        path=posixpath.normpath('ppt/slides/'+chart_rel.get('Target'))
        chart=E.fromstring(parts[path])
        series=chart.findall('.//c:barChart/c:ser',NS)
        assert len(series)==len(series_values)
        workbook_rel=E.fromstring(parts[posixpath.dirname(path)+'/_rels/'+posixpath.basename(path)+'.rels'])
        target=next(r for r in workbook_rel if r.get('Type').endswith('/package')).get('Target')
        workbook_path=posixpath.normpath(posixpath.dirname(path)+'/'+target)
        wb=load_workbook(io.BytesIO(parts[workbook_path]));ws=wb.active
        for col,(ser,vals) in enumerate(zip(series,series_values),2):
            cache=ser.find('c:val/c:numRef/c:numCache',NS)
            cache.find('c:formatCode',NS).text='0.0'
            points=cache.findall('c:pt',NS)
            for point in points:cache.remove(point)
            cache.find('c:ptCount',NS).set('val',str(len(vals)))
            points=[]
            for index in range(len(vals)):
                point=E.SubElement(cache,TAG('c','pt'),idx=str(index));E.SubElement(point,TAG('c','v'));points.append(point)
            ser.find('c:val/c:numRef/c:f',NS).text=f'Sheet1!${chr(64+col)}$2:${chr(64+col)}${len(vals)+1}'
            for row,(point,value) in enumerate(zip(points,vals),2):
                point.find('c:v',NS).text=f'{float(value):.1f}'
                ws.cell(row,col,float(f'{float(value):.1f}'));ws.cell(row,col).number_format='0.0'
            if categories:
                ref=ser.find('c:cat/c:strRef',NS);ref.find('c:f',NS).text=f'Sheet1!$A$2:$A${len(categories)+1}'
                sc=ref.find('c:strCache',NS)
                for child in list(sc):sc.remove(child)
                E.SubElement(sc,TAG('c','ptCount'),val=str(len(categories)))
                for index,label in enumerate(categories):
                    E.SubElement(E.SubElement(sc,TAG('c','pt'),idx=str(index)),TAG('c','v')).text=label
                    ws.cell(index+2,1,label)
            if names:
                ser.find('c:tx/c:strRef/c:strCache/c:pt/c:v',NS).text=names[col-2]
                ws.cell(1,col,names[col-2])
        if categories:
            for row in range(len(categories)+2,ws.max_row+1):
                for cell_ in ws[row]:cell_.value=None
        chart.find('.//c:valAx/c:scaling/c:max',NS).set('val',str(maximum))
        chart.find('.//c:valAx/c:majorUnit',NS).set('val',str(maximum/4))
        if maximum!=100:
            chart.find('.//c:valAx/c:numFmt',NS).set('formatCode','0')
        for fmt in chart.findall('.//c:dLbls/c:numFmt',NS):fmt.set('formatCode','0.0');fmt.set('sourceLinked','0')
        # Prevent renderers from falling back to long unformatted cache decimals.
        for v in chart.findall('.//c:val/c:numRef/c:numCache/c:pt/c:v',NS):v.text=f'{float(v.text):.1f}'
        parts[path]=E.tostring(chart,xml_declaration=True,encoding='UTF-8',standalone=True)
        buf=io.BytesIO();wb.save(buf);parts[workbook_path]=buf.getvalue()
    conditions=['clear','rain','night','night_rain','dark_storm','huge_waves']
    update_chart(6,[[sf(s,v) for v in videos] for s in ('classic','yolo')])
    diagnostic=[sanity['train'],sanity['val']]+[report['same_frame'][v]['classic'] for v in videos]
    update_chart(11,[[d[k] for d in diagnostic] for k in ('success50','coverage')],
                 categories=['Train','Validation','testv4','IMG_7888','Tello'],names=['Correct box','Returned box'])
    update_chart(13,[[tr('yolo',v,arm=a) for v in videos] for a in ('only','hand','learned')])
    update_chart(14,[[1]*3]+[[report['q_fits'][f'yolo|L{L}|{v}']['q'] for v in videos] for L in (1,3)],
                 categories=['Test: testv4','Test: IMG_7888','Test: Tello'],
                 names=['Manual Q','Fit: 1-frame delay','Fit: 3-frame delay'],maximum=1000)
    # Add experiment lineage and explanations to the existing speaker notes.
    common=('Corrected experiment: Experiments/PR_Course/matched_training/drone/report.json and sanity.json. '
            'Dataset: https://huggingface.co/datasets/Tingwei-0213/drone_dataset_v4, revision '+report['training']['revision']+'. '
            'Actual files: 555 training images and 117 validation images. 553 training boxes. '
            'Validation images do not train the traditional detector. Fixed operating thresholds remain 0.22/0.35. '
            'Equal numeric confidence thresholds are not necessarily equally calibrated, so AP50 is also reported. '
            'YOLO test detections reuse existing caches. User confirms testv4 and IMG_7888 were absent from YOLO training. '
            'Q fitting is Gaussian innovation-likelihood grid tuning of one multiplier, assisted by training annotations. '
            'Detector scores use no delay; pipeline scores retain delay. AP50 is limited to annotated single-target frames. '
            'YOLO pretraining, augmentation and architecture remain unmatched. '
            'The corrected deck reports the completed drone experiment. The USV slide shows application context only. '
            'All legacy USV quantitative claims have been removed. The supplementary USV rerun is incomplete and not reported.')
    for i in range(1,17):
        parts[f'ppt/slides/slide{i}.xml']=E.tostring(slides[i],xml_declaration=True,encoding='UTF-8',standalone=True)
        path=f'ppt/notesSlides/notesSlide{i}.xml'
        notes=E.fromstring(parts[path])
        bodies=notes.findall('.//p:sp/p:txBody',NS)
        if bodies:replace_body(bodies[0],[common])
        parts[path]=E.tostring(notes,xml_declaration=True,encoding='UTF-8',standalone=True)
    # Updated measured examples, generated separately from the fixed-frame detections.
    replacement=json.loads((DEST/'.build/image_replacements.json').read_text())
    for target,source in replacement.items():parts[target]=Path(source).read_bytes()
    output=DEST/('.build/draft.pptx' if draft else 'PR_Final_Presentation_Corrected.pptx')
    with ZipFile(output,'w',ZIP_DEFLATED) as z:
        for name,data in parts.items():z.writestr(name,data)
    print(output)


if __name__=='__main__':main()
