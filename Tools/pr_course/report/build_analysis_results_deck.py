"""Extend the verified drone deck with editable R/2D-gate ablation tables.

Artifact Tool is unavailable on this host. Preserve the source package directly,
including existing native charts, tables, layouts and notes. No python-pptx.
"""
import copy
import json
from pathlib import Path
import re
from zipfile import ZipFile, ZIP_DEFLATED
from lxml import etree as E

ROOT=Path(__file__).resolve().parents[3]
SOURCE=ROOT/'Documentation/PR_Course/hog_validated/Drone_HOG_Detector_and_Tracker_Results.pptx'
OUT=ROOT/'Documentation/PR_Course/analysis_validated'
EXP=ROOT/'Experiments/PR_Course/analysis_zip'
NS={'a':'http://schemas.openxmlformats.org/drawingml/2006/main',
    'p':'http://schemas.openxmlformats.org/presentationml/2006/main',
    'r':'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
TAG=lambda p,n:'{'+NS[p]+'}'+n


def xml(r):return E.tostring(r,xml_declaration=True,encoding='UTF-8',standalone=True)


def body(root,lines,size=None):
    if isinstance(lines,str):lines=lines.split('\n')
    old=root.findall('a:p',NS)
    for p in old:root.remove(p)
    for i,line in enumerate(lines):
        p=copy.deepcopy(old[min(i,len(old)-1)])
        rp=p.find('a:r/a:rPr',NS)
        rp=copy.deepcopy(rp) if rp is not None else E.Element(TAG('a','rPr'))
        if size is not None:rp.set('sz',str(round(size*100)))
        for c in list(p):
            if c.tag!=TAG('a','pPr'):p.remove(c)
        run=E.SubElement(p,TAG('a','r'));run.append(rp)
        E.SubElement(run,TAG('a','t')).text=line
        root.append(p)


def main():
    result=json.loads((EXP/'report.json').read_text())
    OUT.mkdir(exist_ok=True);(OUT/'.build').mkdir(exist_ok=True)
    with ZipFile(SOURCE) as z:parts={n:z.read(n) for n in z.namelist()}
    slides={int(re.search(r'slide(\d+)',n).group(1)):E.fromstring(b) for n,b in parts.items()
            if re.fullmatch(r'ppt/slides/slide\d+\.xml',n)}
    def text(i,j,value,size=None):body(slides[i].findall('.//p:sp',NS)[j].find('p:txBody',NS),value,size)
    def regular(i,j):
        for pr in slides[i].findall('.//p:sp',NS)[j].findall('.//a:rPr',NS):pr.set('b','0')
    def clone(src,new):
        slides[new]=copy.deepcopy(slides[src])
        for a,b in [(f'ppt/slides/_rels/slide{src}.xml.rels',f'ppt/slides/_rels/slide{new}.xml.rels'),
                    (f'ppt/notesSlides/notesSlide{src}.xml',f'ppt/notesSlides/notesSlide{new}.xml'),
                    (f'ppt/notesSlides/_rels/notesSlide{src}.xml.rels',f'ppt/notesSlides/_rels/notesSlide{new}.xml.rels')]:
            parts[b]=parts[a].replace(f'notesSlide{src}.xml'.encode(),f'notesSlide{new}.xml'.encode()).replace(f'/slide{src}.xml'.encode(),f'/slide{new}.xml'.encode())
    clone(10,18);clone(17,19);clone(17,20)
    text(18,0,'Learned R and a 2D Gaussian Gate')
    text(18,1,'TRACKER EXTENSIONS')
    text(18,4,'Learn R from training images',15)
    text(18,5,['Residual e = (YOLO box - label) / box size.',
               'Fit the centred variance of e per axis and confidence bin.',
               'At runtime, multiply by the detected box size squared.',
               '553 matched boxes. Low-confidence bins have no samples and borrow estimates.'],12)
    regular(18,5)
    text(18,8,'Accept or reject YOLO boxes',15)
    text(18,9,['x = [logit(confidence), ln(d²)]',
               'Fit true/false Gaussians on train boxes.'],12)
    text(18,11,'g₁(x) − g₀(x) > ln 3',20)
    text(18,12,['d² measures mismatch to the predicted box. Each g combines a class Gaussian with its prior.',
                'Accept when posterior odds exceed 3. HF-Q variants also learn motion noise from ordered HF training labels.'],12)
    regular(18,12)
    methods=[('baseline','Previous fitted Q'),('existing_q_r','+ learned R'),
             ('existing_q_r_2d','+ R + 2D gate'),('hf_qr','HF learned Q + R'),('hf_qr_2d','HF Q + R + 2D')]
    for slide,L in ((19,1),(20,3)):
        text(slide,0,f'Tracker Ablation at {L}-Frame Delay')
        text(slide,1,'TRACKER RESULTS: LEARNED R AND 2D GATE')
        text(slide,2,'Current-frame IoU >= 0.5 on all annotated frames. HF Q/R/gate fits use training data only. Explicit replay adaptation because the ZIP tracker logger is absent.',10.5)
        regular(slide,2)
        table=slides[slide].find('.//a:tbl',NS);rows=table.findall('a:tr',NS)
        headers=['Tracker variant','testv4','IMG_7888','Outdoor mean','Tello']
        for c,value in zip(rows[0].findall('a:tc',NS),headers):body(c.find('a:txBody',NS),value,12)
        vals=[]
        for method,label in methods:
            a=result['conditions'][f'testv4|L{L}'][method]['metrics']['success50']
            b=result['conditions'][f'img7888|L{L}'][method]['metrics']['success50']
            c=result['conditions'][f'img7923|L{L}'][method]['metrics']['success50']
            vals.append([a,b,(a+b)/2,c])
        for row_index,((method,label),numbers) in enumerate(zip(methods,vals),1):
            cells=rows[row_index].findall('a:tc',NS)
            body(cells[0].find('a:txBody',NS),label,12)
            for col in range(5):
                if col:body(cells[col].find('a:txBody',NS),f'{numbers[col-1]:.1f}%',14)
                best=col>0 and abs(numbers[col-1]-max(v[col-1] for v in vals))<1e-8
                for pr in cells[col].findall('.//a:rPr',NS):pr.set('b','1' if best else '0')
                pr=cells[col].find('a:tcPr',NS)
                for ch in list(pr):
                    if ch.tag in (TAG('a','solidFill'),TAG('a','noFill')):pr.remove(ch)
                E.SubElement(E.SubElement(pr,TAG('a','solidFill')),TAG('a','srgbClr'),val='E3F5EE' if best else 'FFFFFF')
    text(2,13,'Fitted Q, learned R and Gaussian gating',12)
    setup=slides[5].find('.//a:tbl',NS).findall('a:tr',NS)
    body(setup[3].findall('a:tc',NS)[2].find('a:txBody',NS),
         'Previous Q: cross-video fitting. New HF Q, R and gate: train split only. Test videos never fit R or the gate.',11)
    body(setup[4].findall('a:tc',NS)[2].find('a:txBody',NS),
         'Previous Q excludes its test video. HF Q/R/gate fits exclude all three external videos.',11)
    # Specific findings are filled from the complete report, not copied from ZIP risk scores.
    case=result['conditions']['img7888|L1']['hf_qr_2d']
    baseline=result['conditions']['img7888|L1']['baseline']['metrics']['success50']
    new=case['metrics']['success50'];gain=case['vs_baseline']['gain_pp'];lo,hi=case['vs_baseline']['ci95']
    tello=result['conditions']['img7923|L1']['hf_qr_2d']
    tb=result['conditions']['img7923|L1']['baseline']['metrics']['success50']
    tn=tello['metrics']['success50'];tl,th=tello['vs_baseline']['ci95']
    long_old=result['conditions']['img7888|L3']['baseline']['metrics']['success50']
    long_new=result['conditions']['img7888|L3']['hf_qr_2d']['metrics']['success50']
    qr1=result['conditions']['img7888|L1']['existing_q_r_2d']
    qr3=result['conditions']['img7888|L3']['existing_q_r_2d']
    q1=qr1['metrics']['success50'];q3=qr3['metrics']['success50']
    l1,h1=qr1['vs_baseline']['ci95'];l3,h3=qr3['vs_baseline']['ci95']
    text(7,9,[f'Previous Q + R + 2D on IMG_7888: {baseline:.1f}% to {q1:.1f}% at 1 frame. {long_old:.1f}% to {q3:.1f}% at 3 frames.',
               f'95% gain intervals: [{l1:+.1f}, {h1:+.1f}] and [{l3:+.1f}, {h3:+.1f}] points, respectively.',
               f'HF Q + R + 2D: Tello {tb:.1f}% to {tn:.1f}% at 1 frame. It regresses outdoors at 3 frames.',
               'No variant wins every condition. Learned R alone does not consistently help.'],11.5)
    regular(7,9)
    text(7,11,'Detector: YOLOv8 retains the accuracy lead. Tracker: gains depend on video and delay.',11)
    text(16,9,f'R + 2D gating raises IMG_7888 tracking from {baseline:.1f}% to {q1:.1f}% at one-frame delay. HF Q/R/gating reaches {tn:.1f}% on Tello. Gains vary by condition.',12)
    text(16,12,['Detector: improve generalisation on new drone views.',
                'Detector: verify more external image annotations.',
                'Tracker: calibrate R for delayed measurements.',
                'Tracker: validate the gate on more independent flights.'],12)
    notes=('New tracker experiments: Experiments/PR_Course/analysis_zip/report.json. '
           'Source: /home/stanley/Downloads/analysis.zip, fit_hf.py, fit_R_table.py, fit_Q.py and fit_bayes2d.py. '
           'The ZIP omits track_log.py and the underlying chronological tracker logs. These are explicit replay adaptations, not an exact reproduction of its saved numbers. '
           'The ZIP box risk uses (3 FP + FN)/candidate count and a centre-distance label. That is distinct from detector AP50 and current-frame tracking success. '
           'Our d2=(candidate-ref)^T(P_post[0:4,0:4]+R_candidate)^-1(candidate-ref). Ref is the stored box at the detection frame. '
           'Two features are logit(confidence) and ln(d2). Gaussian MLE covariance divides by N and adds 1e-6 diagonal numerical regularisation. Priors use class counts and lambda=3. '
           'Gate training labels follow the ZIP centre-distance criterion and use only HF train labels in real1/real2 trajectories. '
           'R fit uses raw YOLO residuals normalised by detected box size, correct best box and IoU>0.5, 553 matched training boxes. Residuals are centred without runtime bias correction, as in the ZIP. '
           'Confidence bins [.22,.5,.75,.85,1.01] contain 0,0,16,537 samples. Both empty bins borrow the nearest populated bin. R and Q fits reproduce the supplied numerical results. '
           'HF-Q uses the size-normalised Q from exact Gaussian trajectory likelihood with constant-velocity centres and random-walk sizes. Q is rescaled using the runtime predicted box size squared. '
           'Previous fitted-Q baseline keeps the existing cross-video likelihood grid selection. +R changes only measurement noise. +R+2D also changes association. HF Q+R changes process noise; HF Q+R+2D adds the gate. '
           'All test detection caches, optical flow, delays, annotation masks and success metrics match the earlier experiment. Baseline success values independently reproduce. '
           'The raw training videos supply chronological frames. Archived HF train/val predictions fill frames without using validation labels for fitting. Missing frames are inferred with the same YOLO checkpoint. '
           'Two independent CPU prediction spot checks match archived predictions to <0.008 maximum coordinate/confidence absolute error. '
           'No test-driven retuning. All five tracker variants are reported. Improvements are conditional exploratory results across multiple comparisons. '
           'Confidence intervals use paired 30-frame block bootstrap, 2000 repetitions, seed 42. They describe temporal sampling within these clips and do not establish generalisation to new flights. '
           'Test reference annotations remain existing fused Grounding DINO boxes, not independently exhaustive human ground truth. '
           'Traditional detector results are unchanged, since this archive adds YOLO-dependent tracking calibration and rejection.')
    for i in (18,19,20,7,16):
        path=f'ppt/notesSlides/notesSlide{i}.xml';note=E.fromstring(parts[path])
        for shape in note.findall('.//p:sp',NS):
            if shape.find('p:nvSpPr/p:nvPr/p:ph',NS) is not None and shape.find('p:nvSpPr/p:nvPr/p:ph',NS).get('type')=='body':
                body(shape.find('p:txBody',NS),notes,10)
        parts[path]=xml(note)
    pres=E.fromstring(parts['ppt/presentation.xml']);lst=pres.find('p:sldIdLst',NS)
    rel=E.fromstring(parts['ppt/_rels/presentation.xml.rels'])
    package_ns='http://schemas.openxmlformats.org/package/2006/relationships'
    nextid=max(int(c.get('Id').replace('rId','')) for c in rel)+1
    mapping={c.get('Id'):c.get('Target') for c in rel}
    before=next(i for i,s in enumerate(lst) if mapping[s.get(TAG('r','id'))]=='slides/slide7.xml')
    lastslide=max(int(s.get('id')) for s in lst)
    for k,new in enumerate((18,19,20)):
        rid=f'rId{nextid+k}'
        E.SubElement(rel,'{'+package_ns+'}Relationship',Id=rid,Type=NS['r']+'/slide',Target=f'slides/slide{new}.xml')
        sid=E.Element(TAG('p','sldId'),id=str(lastslide+k+1));sid.set(TAG('r','id'),rid);lst.insert(before+k,sid)
        mapping[rid]=f'slides/slide{new}.xml'
    for page,sid in enumerate(lst,1):
        n=int(re.search(r'slide(\d+)\.xml',mapping[sid.get(TAG('r','id'))]).group(1))
        for t in slides[n].findall('.//a:t',NS):
            if re.fullmatch(r'\d+ / 16',t.text or ''):t.text=f'{page} / {len(lst)}'
    for n,slide in slides.items():parts[f'ppt/slides/slide{n}.xml']=xml(slide)
    parts['ppt/presentation.xml']=xml(pres);parts['ppt/_rels/presentation.xml.rels']=xml(rel)
    types=E.fromstring(parts['[Content_Types].xml']);ct='http://schemas.openxmlformats.org/package/2006/content-types'
    for n in (18,19,20):
        for category,kind in (('slides','slide'),('notesSlides','notesSlide')):
            E.SubElement(types,'{'+ct+'}Override',PartName=f'/ppt/{category}/{kind}{n}.xml',ContentType='application/vnd.openxmlformats-officedocument.presentationml.'+kind+'+xml')
    parts['[Content_Types].xml']=xml(types)
    if 'docProps/app.xml' in parts:
        app=E.fromstring(parts['docProps/app.xml'])
        for node in app:
            if E.QName(node).localname=='Slides':node.text=str(len(lst))
        parts['docProps/app.xml']=xml(app)
    draft=OUT/'.build/Drone_Detector_Tracker_R_Gaussian_draft.pptx'
    with ZipFile(draft,'w',ZIP_DEFLATED) as z:
        for n,b in parts.items():z.writestr(n,b)
    print(draft)


if __name__=='__main__':main()
