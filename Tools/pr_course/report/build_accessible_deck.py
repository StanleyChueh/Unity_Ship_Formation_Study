"""Create a short audience-facing deck and a separate technical appendix.

Direct OOXML fallback preserves source theme/media and native editable evidence.
The host has no Artifact Tool runtime or workspace dependency loader.
"""
import copy
import json
from pathlib import Path
import re
from zipfile import ZipFile, ZIP_DEFLATED
from lxml import etree as E

ROOT=Path(__file__).resolve().parents[3]
SOURCE=ROOT/'Documentation/PR_Course/analysis_validated/Drone_Detector_Tracker_R_Gaussian.pptx'
OUT=ROOT/'Documentation/PR_Course/presentation_clean'
NS={'a':'http://schemas.openxmlformats.org/drawingml/2006/main','p':'http://schemas.openxmlformats.org/presentationml/2006/main','r':'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}
T=lambda p,n:'{'+NS[p]+'}'+n
PKG='http://schemas.openxmlformats.org/package/2006/relationships'
CT='http://schemas.openxmlformats.org/package/2006/content-types'
NAVY='112B45';TEAL='087C93';GRAY='526174';WHITE='FFFFFF';PALE='EAF5F6';ORANGE='ED6B35'
EMU=914400


def xml(r):return E.tostring(r,xml_declaration=True,encoding='UTF-8',standalone=True)


def add(parent,p,n,**attrs):return E.SubElement(parent,T(p,n),**{k:str(v) for k,v in attrs.items()})


def txbody(lines,size=17,color=NAVY,bold=False,align='l',padding=0):
    if isinstance(lines,str):lines=lines.split('\n')
    body=E.Element(T('a','txBody'))
    add(body,'a','bodyPr',wrap='square',lIns=padding,rIns=padding,tIns=padding,bIns=padding,anchor='t')
    add(body,'a','lstStyle')
    for text in lines:
        p=add(body,'a','p');pr=add(p,'a','pPr',algn=align)
        add(pr,'a','buNone')
        spacing=add(pr,'a','lnSpc');add(spacing,'a','spcPct',val=112000)
        run=add(p,'a','r');rp=add(run,'a','rPr',lang='en-US',sz=round(size*100),b=int(bold))
        fill=add(rp,'a','solidFill');add(fill,'a','srgbClr',val=color)
        add(rp,'a','latin',typeface='Calibri');add(rp,'a','ea',typeface='Calibri')
        add(run,'a','t').text=text
    return body


class Deck:
    def __init__(self,count,appendix=False):
        with ZipFile(SOURCE) as z:self.source={n:z.read(n) for n in z.namelist()}
        self.count=count;self.appendix=appendix;self.slides=[];self.rels=[];self.notes=[]
        self.shapeid=2
        self.table_template=E.fromstring(self.source['ppt/slides/slide17.xml']).find('.//a:tbl',NS)
        self.rows_template=self.table_template.findall('a:tr',NS)
        self.frame_template=E.fromstring(self.source['ppt/slides/slide17.xml']).find('.//p:graphicFrame',NS)
        self.pic_template=E.fromstring(self.source['ppt/slides/slide12.xml']).find('.//p:pic',NS)
        self.cover_template=E.fromstring(self.source['ppt/slides/slide1.xml']).find('.//p:pic',NS)
        self.evidence=[]

    def slide(self,title,section=None,dark=False):
        root=E.fromstring(self.source['ppt/slides/slide17.xml'])
        root.set('showMasterSp','0')
        common=root.find('p:cSld',NS);tree=common.find('p:spTree',NS)
        for ch in list(tree)[2:]:tree.remove(ch)
        bg=common.find('p:bg',NS)
        if bg is not None:common.remove(bg)
        bg=E.Element(T('p','bg'));pr=add(bg,'p','bgPr');fill=add(pr,'a','solidFill');add(fill,'a','srgbClr',val=NAVY if dark else WHITE)
        add(pr,'a','effectLst');common.insert(0,bg)
        self.slides.append(root);self.tree=tree;self.shapeid=2
        self.rels.append([dict(Id='rId1',Type=NS['r']+'/slideLayout',Target='../slideLayouts/slideLayout3.xml'),
                          dict(Id='rId2',Type=NS['r']+'/notesSlide',Target=f'../notesSlides/notesSlide{len(self.slides)}.xml')])
        self.notes.append('')
        if section:self.text(section.upper(),.5,.27,9,.24,10.5,TEAL if not dark else '7DD6CC',True)
        if title:self.text(title,.5,.65,9,.65,27,WHITE if dark else NAVY,True)
        page=f'{len(self.slides)} / {self.count}'
        self.text(page,8.8,5.3,.7,.2,9,'B9C7D5' if dark else GRAY,False,'r')
        return self

    def text(self,lines,x,y,w,h,size=17,color=NAVY,bold=False,align='l'):
        sp=add(self.tree,'p','sp');nv=add(sp,'p','nvSpPr');add(nv,'p','cNvPr',id=self.shapeid,name=f'Text {self.shapeid}');self.shapeid+=1
        add(nv,'p','cNvSpPr',txBox='1');add(nv,'p','nvPr')
        pr=add(sp,'p','spPr');xf=add(pr,'a','xfrm');add(xf,'a','off',x=round(x*EMU),y=round(y*EMU));add(xf,'a','ext',cx=round(w*EMU),cy=round(h*EMU))
        geo=add(pr,'a','prstGeom',prst='rect');add(geo,'a','avLst');add(pr,'a','noFill');ln=add(pr,'a','ln');add(ln,'a','noFill')
        body=txbody(lines,size,color,bold,align);body.tag=T('p','txBody');sp.append(body)
        return sp

    def photo(self,media,x,y,w,h,cover=False):
        pic=copy.deepcopy(self.cover_template if cover else self.pic_template)
        nv=pic.find('p:nvPicPr/p:cNvPr',NS);nv.set('id',str(self.shapeid));nv.set('name','Actual drone footage');nv.attrib.pop('descr',None);self.shapeid+=1
        rid=f'rId{len(self.rels[-1])+1}'
        self.rels[-1].append(dict(Id=rid,Type=NS['r']+'/image',Target='../media/'+media))
        pic.find('.//a:blip',NS).set(T('r','embed'),rid)
        if not cover:
            crop=pic.find('p:blipFill/a:srcRect',NS)
            if crop is not None:pic.find('p:blipFill',NS).remove(crop)
        xf=pic.find('p:spPr/a:xfrm',NS)
        xf.find('a:off',NS).set('x',str(round(x*EMU)));xf.find('a:off',NS).set('y',str(round(y*EMU)))
        xf.find('a:ext',NS).set('cx',str(round(w*EMU)));xf.find('a:ext',NS).set('cy',str(round(h*EMU)))
        self.tree.append(pic)

    def table(self,headers,rows,widths,y=1.55,rowheight=.54,font=15,highlight=None):
        frame=copy.deepcopy(self.frame_template);nv=frame.find('p:nvGraphicFramePr/p:cNvPr',NS)
        nv.set('id',str(self.shapeid));nv.set('name','Editable comparison table');self.shapeid+=1
        xf=frame.find('p:xfrm',NS);xf.find('a:off',NS).set('x',str(round(.5*EMU)));xf.find('a:off',NS).set('y',str(round(y*EMU)))
        xf.find('a:ext',NS).set('cx',str(round(sum(widths)*EMU)));xf.find('a:ext',NS).set('cy',str(round((len(rows)+1)*rowheight*EMU)))
        table=frame.find('.//a:tbl',NS)
        for c in list(table):table.remove(c)
        pr=add(table,'a','tblPr',firstRow='0',bandRow='0');add(pr,'a','tableStyleId').text='{5C22544A-7EE6-4342-B048-85BDC9FD1C3A}'
        grid=add(table,'a','tblGrid')
        for w in widths:add(grid,'a','gridCol',w=round(w*EMU))
        for ri,values in enumerate([headers]+rows):
            tr=add(table,'a','tr',h=round(rowheight*EMU))
            for ci,value in enumerate(values):
                tc=add(tr,'a','tc');selected=bool(highlight and highlight(ri,ci))
                tc.append(txbody(str(value),font if ri else font-.5,WHITE if ri==0 else NAVY,ri==0 or selected,'l' if ci==0 else 'ctr',padding=round(.10*EMU)))
                pr=add(tc,'a','tcPr',marL=round(.10*EMU),marR=round(.10*EMU),marT=round(.10*EMU),marB=round(.06*EMU),anchor='ctr')
                for edge in ('lnL','lnR','lnT','lnB'):
                    ln=add(pr,'a',edge,w=0);add(ln,'a','noFill')
                fill=add(pr,'a','solidFill');add(fill,'a','srgbClr',val=NAVY if ri==0 else PALE if selected else WHITE)
        self.tree.append(frame)
        self.evidence.append(dict(slide=len(self.slides),headers=headers,rows=rows))

    def note(self,text):
        self.notes[-1]=text

    def save(self,name):
        assert len(self.slides)==self.count
        parts={n:b for n,b in self.source.items() if not n.startswith(('ppt/slides/','ppt/notesSlides/','ppt/charts/','ppt/embeddings/'))}
        for i,(slide,rels,note) in enumerate(zip(self.slides,self.rels,self.notes),1):
            parts[f'ppt/slides/slide{i}.xml']=xml(slide)
            r=E.Element('{'+PKG+'}Relationships')
            for item in rels:E.SubElement(r,'{'+PKG+'}Relationship',**item)
            parts[f'ppt/slides/_rels/slide{i}.xml.rels']=xml(r)
            nt=E.fromstring(self.source['ppt/notesSlides/notesSlide17.xml'])
            for sp in nt.findall('.//p:sp',NS):
                ph=sp.find('p:nvSpPr/p:nvPr/p:ph',NS)
                if ph is not None and ph.get('type')=='body':
                    old=sp.find('p:txBody',NS);sp.remove(old);b=txbody(note,10);b.tag=T('p','txBody');sp.append(b)
            parts[f'ppt/notesSlides/notesSlide{i}.xml']=xml(nt)
            nr=E.fromstring(self.source['ppt/notesSlides/_rels/notesSlide17.xml.rels'])
            for c in nr:
                if c.get('Type').endswith('/slide'):c.set('Target',f'../slides/slide{i}.xml')
            parts[f'ppt/notesSlides/_rels/notesSlide{i}.xml.rels']=xml(nr)
        pres=E.fromstring(parts['ppt/presentation.xml']);lst=pres.find('p:sldIdLst',NS)
        for child in list(lst):lst.remove(child)
        rel=E.fromstring(parts['ppt/_rels/presentation.xml.rels'])
        for c in list(rel):
            if c.get('Type').endswith('/slide'):rel.remove(c)
        for i in range(1,self.count+1):
            rid=f'rId{100+i}';s=add(lst,'p','sldId',id=500+i);s.set(T('r','id'),rid)
            E.SubElement(rel,'{'+PKG+'}Relationship',Id=rid,Type=NS['r']+'/slide',Target=f'slides/slide{i}.xml')
        parts['ppt/presentation.xml']=xml(pres);parts['ppt/_rels/presentation.xml.rels']=xml(rel)
        types=E.fromstring(parts['[Content_Types].xml'])
        for c in list(types):
            if c.get('PartName','').startswith(('/ppt/slides/','/ppt/notesSlides/','/ppt/charts/','/ppt/embeddings/')):types.remove(c)
        for i in range(1,self.count+1):
            for folder,kind in (('slides','slide'),('notesSlides','notesSlide')):
                E.SubElement(types,'{'+CT+'}Override',PartName=f'/ppt/{folder}/{kind}{i}.xml',ContentType='application/vnd.openxmlformats-officedocument.presentationml.'+kind+'+xml')
        parts['[Content_Types].xml']=xml(types)
        dest=OUT/'.build'/f'{name}_draft.pptx'
        with ZipFile(dest,'w',ZIP_DEFLATED) as z:
            for n,b in parts.items():z.writestr(n,b)
        (OUT/'.build'/f'{name}_table_data.json').write_text(json.dumps(self.evidence,indent=2))
        print(dest)


def main():
    (OUT/'.build').mkdir(parents=True,exist_ok=True)
    det=json.loads((ROOT/'Experiments/PR_Course/hog_comparison/report.json').read_text())
    tr=json.loads((ROOT/'Experiments/PR_Course/analysis_zip/report.json').read_text())
    old=json.loads((ROOT/'Experiments/PR_Course/matched_training/drone/report.json').read_text())
    vids=['testv4','img7888','img7923']
    methods=[('old_classic','Pixel model','Fisher + PCA + Gaussian Bayes'),('hog_svm','Edge model','HOG + SVM'),
             ('hog_pca_svm','Compressed edge model','HOG + PCA + SVM'),('hog','Edge probability model','HOG + PCA + Gaussian Bayes'),('yolo','YOLOv8','YOLOv8s')]
    def dv(v,m,k='success50'):return det['external'][v][m][k]
    def mean(m,k):return (dv('testv4',m,k)+dv('img7888',m,k))/2
    def tv(v,L,m):return tr['conditions'][f'{v}|L{L}'][m]['metrics']['success50']
    def delayed(v,L):return old['tracking'][f'yolo|L{L}|{v}']['only']['success50']
    fmt=lambda v:f'{v:.1f}%'
    sources=('Sources: Experiments/PR_Course/hog_comparison/report.json, '
             'Experiments/PR_Course/analysis_zip/report.json, Experiments/PR_Course/matched_training/drone/report.json. '
             'Dataset: https://huggingface.co/datasets/Tingwei-0213/drone_dataset_v4, revision 582c9d081d4e26aa95d0bb9e8b80100668be50bb. '
             'Outdoor A=testv4; Outdoor B=IMG_7888; Indoor=Tello IMG_7923. '
             'Test references are fused Grounding DINO annotations, not independently exhaustive manual labels. '
             'Detector success scores the highest-scoring accepted box, IoU>=0.5, with no tracker/delay. '
             'Tracker success scores current-frame estimates from delayed YOLO detections, with missing outputs counted as failure. '
             'All percentages use annotated frames only (524,881,327). ')
    limitations=('The existing YOLO checkpoint and detection caches are unchanged. Traditional methods use the same task-specific 555 train images; '
                 'YOLO pretraining, augmentation and model capacity differ. HF validation has neighbouring training frames. '
                 'No common-hardware runtime, power or memory benchmark was performed. '
                 'The ZIP omits track_log.py, so R/gate results use an explicit deterministic replay adaptation, not an exact reproduction of its saved risk/AUC scores. '
                 'The risk/AUC scores in the ZIP assess candidate-box rejection and are not standalone traditional detector results. ')
    fitting=('Previous Q is the earlier innovation-likelihood scale fit on the other outdoor video (both originals for Tello). '
             'Learned R and Gaussian gates use only HF train labels, with chronological real1/real2 frames. '
             'HF-motion variants use the size-normalised trajectory-likelihood Q fit from HF train labels. '
             'R fits centred normalised residual variance from 553 matched training boxes; confidence-bin counts are 0,0,16,537. '
             'The empty bins borrow variances from a populated bin. No mean-bias correction is applied. '
             'Q and R reproduce the supplied fits. The gate features are logit(confidence) and ln(d2), class Gaussian MLE means/full covariances, '
             'count priors and false-accept/miss cost ratio 3. '
             'Our d2=(candidate-ref)^T(P_post[:4,:4]+R_candidate)^-1(candidate-ref), with reference at the detection frame. '
             'All new parameters freeze before external evaluation. Optical flow is unchanged. ')
    d=Deck(10)
    d.slide('',section='Pattern recognition final project')
    d.photo('image2.jpg',6.0,0,4.0,5.625,cover=True)
    d.text('Finding small drones',.5,1.35,5.15,.7,30,NAVY,True)
    d.text('Traditional methods\nand YOLOv8',.5,2.15,5.1,1.4,26,NAVY)
    d.text('Detector accuracy and a separate\nvideo tracking study',.5,4.1,5.15,.65,16,GRAY)
    d.text('Lab412',.5,5.15,2,.3,12,GRAY)
    d.note(sources+'Cover photo is the project drone image from the source deck. '+limitations)

    d.slide('Detection and tracking',section='The task')
    d.photo('image8.png',.5,1.65,5.2,2.925)
    d.text('Detection',6.1,1.7,3.3,.4,20,TEAL,True)
    d.text('Where is the drone\nin this image?',6.1,2.2,3.3,.8,18)
    d.text('Tracking',6.1,3.25,3.3,.4,20,TEAL,True)
    d.text('Where is it now, using\nrecent movement and\narriving detections?',6.1,3.75,3.35,1.2,18)
    d.text('A detector draws a box around the drone.',.5,4.75,5.4,.4,15,GRAY)
    d.note(sources+'Actual indoor Tello frame from source media/image8.png, with reference/YOLO boxes. '
           'Detection is a same-image task. Tracking estimates the present location when a detector result arrives late. '
           'Only the YOLO detector supplies the tracking experiment, so tracking gains do not change the traditional detector scores.')

    d.slide('Five ways to find a drone',section='Detector methods')
    rows=[['Pixel model','Brightness and edges','Compare probabilities'],
          ['Edge model','Patterns of edge directions','Learn a separating rule'],
          ['Compressed edge model','Compressed edges','Learn a separating rule'],
          ['Edge probability model','Compressed edges','Compare probabilities'],
          ['YOLOv8','Learned image features','Predict boxes directly']]
    d.table(['Method','Visual information','Decision'],rows,[2.9,3.1,3],y=1.5,rowheight=.55,font=14)
    d.text('Every detector needs labelled training images.',.5,5.0,9,.35,16,TEAL,True)
    d.note(sources+'Plain labels map to technical models as follows: '+str(methods)+'. '
           'HOG describes local edge directions. PCA compresses features. SVM learns a separating boundary. Gaussian Bayes compares class probability densities. '
           'The pixel model includes Fisher linear-discriminant proposals, PCA and Gaussian Bayes. '+limitations)

    d.slide('Shared data and a clear success rule',section='Experiment')
    for y,number,label in [(1.55,'555','labelled images for detector training'),(2.45,'117','images to choose settings before testing'),(3.35,'3','separate drone videos for testing')]:
        d.text(number,.55,y,1.25,.65,32,TEAL,True)
        d.text(label,2.1,y+.1,7.3,.6,19)
    d.text('Success: the top predicted box agrees with the reference\nby at least 50% of their combined area (IoU ≥ 0.5).',.55,4.35,8.9,.65,15)
    d.text('YOLO uses pretrained features. Test reference boxes are automatic annotations.',.55,5.08,8.2,.25,10.5,GRAY)
    d.note(sources+'The overlap is intersection over union: shared box area divided by the union of both boxes, with threshold 0.5. '
           'It is not centre-distance accuracy. All detector methods score the same frames, without tracking or delay. '
           'User confirms IMG_7888.MOV and testv4.mp4 were not YOLO training data. '+limitations+fitting)

    d.slide('YOLOv8 finds the drone more often',section='Detector results')
    rows=[[label,*[fmt(dv(v,m)) for v in vids]] for m,label,formal in methods]
    d.table(['Detector','Outdoor A','Outdoor B','Indoor'],rows,[3.6,1.8,1.8,1.8],y=1.55,rowheight=.53,font=15,highlight=lambda r,c:r==5 and c>0)
    d.text('Same-image success. Every detector scores lower indoors.',.5,4.95,9,.4,15,GRAY)
    d.note(sources+'All five predefined detector families use frozen settings. This table reports every family, including the validation-leading Bayes model. '
           'No external video chooses a model or threshold. The indoor result uses a different drone and setting. '
           'This experiment establishes an accuracy gap in these clips, not a causal attribution to a particular architectural factor.')

    d.slide('False alarms and missed drones',section='Important comparison factors')
    rows=[['Correct boxes among all predictions',fmt(mean('hog_svm','precision')),fmt(mean('yolo','precision'))],
          ['Labelled drones found',fmt(mean('hog_svm','recall')),fmt(mean('yolo','recall'))]]
    d.table(['Outdoor result','Edge model','YOLOv8'],rows,[4.8,2.1,2.1],y=1.65,rowheight=.7,font=16)
    d.text('YOLO returns more correct boxes\nand misses fewer drones in these tests.',.55,4.0,8.8,.8,20,NAVY,True)
    d.text('All predicted boxes count here. Speed and hardware cost were not benchmarked.',.55,5.0,8.5,.32,11.5,GRAY)
    d.note(sources+'First row is detection precision, second is recall at IoU>=0.5, using all returned detections at each model’s frozen threshold. '
           'They differ from the previous slide’s single top-box success rate. Values are equal-video means across the two outdoor clips. '
           'These are not false-positive rates per negative image: the labelled drone frames do not constitute an exhaustive negative-scene benchmark. '
           'Edge model is the predefined HOG+SVM reference, not an externally retuned winner. '+limitations)

    d.slide('How the tracker uses detector boxes',section='Tracker method')
    d.text('A late detection describes an earlier frame.\nThe tracker estimates the drone’s current box.',.55,1.4,8.8,.8,19)
    d.table(['Part','Plain meaning'],[
        ['Motion uncertainty (Q)','How much can the movement change?'],
        ['Measurement uncertainty (R)','How much error can a detector box contain?'],
        ['Probability check (gate)','Does the box fit its confidence and recent motion?']],[3.7,5.3],y=2.5,rowheight=.56,font=15)
    d.text('Training data estimate the uncertainty and the acceptance rule.',.55,5.0,8.8,.35,15,TEAL,True)
    d.note(sources+fitting+'The Kalman filter combines prediction and measurement. Optical flow follows image movement between frames. '
           'Learned R changes measurement trust. The two-dimensional Gaussian gate can accept or reject candidate YOLO boxes based on confidence and motion consistency. '
           'These are classical statistical tracking components used with YOLO detections. '+limitations)

    tracklabels=[('only','Delayed YOLO boxes'),('baseline','Motion tracker'),('existing_q_r_2d','Tracker + learned R + gate'),('hf_qr_2d','Learned motion + R + gate')]
    for L,title,caption in [(1,'Tracking with a short detection delay','All three trackers improve over delayed YOLO boxes.'),
                            (3,'Longer delays change the outcome','The best tracker depends on the scene and delay.')]:
        d.slide(title,section='Tracker results')
        rows=[]
        for m,label in tracklabels:
            vals=[delayed(v,L) if m=='only' else tv(v,L,m) for v in vids]
            rows.append([label,*map(fmt,vals)])
        d.table(['Current-frame success','Outdoor A','Outdoor B','Indoor'],rows,[3.6,1.8,1.8,1.8],y=1.6,rowheight=.59,font=14.5)
        d.text(caption,.55,4.75,8.8,.4,16,TEAL,True)
        d.text(f'{L}-frame delay. Explicit replay adaptation. Tracking scores are separate from detection.',.55,5.19,8.0,.25,10.5,GRAY)
        d.note(sources+fitting+limitations+'Displayed aliases: Motion tracker=previous fitted Q. Tracker + learned R + gate retains that Q. '
               'Learned motion + R + gate also learns the Q structure parameters from ordered HF train labels. '
               'HF means the shared Hugging Face training dataset. Full ablations, including learned R alone, appear in the separate appendix. '
               'All variants retain their frozen settings; the table does not select a universal best tracker.')

    d.slide('What the project shows',section='Conclusion',dark=True)
    d.text('Detection',.55,1.55,2,.4,18,'7DD6CC',True)
    d.text('YOLOv8 gives the strongest detection\naccuracy across all three test videos.',.55,2.05,8.9,.8,24,WHITE,True)
    d.text('Tracking',.55,3.15,2,.4,18,'7DD6CC',True)
    d.text('Learning uncertainty and rejecting unlikely boxes\ncan help. The gains depend on scene and delay.',.55,3.65,8.9,.8,21,WHITE)
    d.text('Next: verify labels by hand, test more flights and benchmark runtime.',.55,4.9,8.6,.35,14,'C9D8E6')
    d.note(sources+limitations+fitting+'The statistical tracker can complement the strongest image detector. '
           'These experiments do not show that a traditional standalone detector matches YOLO, or that one learned tracker variant dominates all conditions. '
           'Claims remain conditional on automatic references and the small set of test videos.')
    d.save('Drone_Project_Main_10_Slides')

    a=Deck(6,True)
    a.slide('Exact method names',section='Technical appendix 1')
    a.table(['Main presentation label','Exact implementation'],[[label,formal] for m,label,formal in methods],[3.7,5.3],y=1.5,rowheight=.55,font=14.5)
    a.text('HOG: edge patterns. PCA: feature compression.\nSVM: separating classifier. Bayes: probability model.\nHF: shared Hugging Face training dataset.',.55,4.85,8.9,.65,12,GRAY)
    a.note(sources+'Model source: Final_Project.zip and Tools/pr_course/zip_detector/. Earlier baseline: Tools/pr_course/classic_detector.py. '
           'The YOLO checkpoint is the existing YOLOv8s drone model. '+limitations)

    a.slide('Detector comparison using AP50',section='Technical appendix 2')
    vals=[[formal,*[fmt(dv(v,m,'ap50')) for v in vids]] for m,label,formal in methods]
    a.table(['AP50','Outdoor A','Outdoor B','Indoor'],vals,[3.6,1.8,1.8,1.8],y=1.5,rowheight=.55,font=14)
    a.text('AP50 combines precision and recall across confidence thresholds.\nIt differs from the main presentation’s top-box success rate.',.55,4.95,8.9,.55,13,GRAY)
    a.note(sources+'AP50 uses one-to-one matching of all detections to reference boxes at IoU>=0.5. '
           'Validation selects HOG+SVM C=.001, HOG+PCA+SVM PCA128 C=.001, and HOG+PCA+Bayes PCA128 class covariance shrinkage .01. '
           'Validation AP50: 20.63%,8.09%,65.84%, respectively. The validation-leading Bayes model generalises poorly; every family remains in the external tables. '
           'This appendix preserves all five detector families and all three video results. '+limitations)

    alltrack=[('baseline','Previous fitted Q'),('existing_q_r','Previous Q + learned R'),('existing_q_r_2d','Previous Q + R + 2D gate'),('hf_qr','HF learned Q + R'),('hf_qr_2d','HF Q + R + 2D gate')]
    for L in (1,3):
        a.slide(f'All tracker variants at {L}-frame delay',section=f'Technical appendix {2+L if L==1 else 4}')
        rows=[[label,*[fmt(tv(v,L,m)) for v in vids]] for m,label in alltrack]
        a.table(['Tracker success','Outdoor A','Outdoor B','Indoor'],rows,[3.6,1.8,1.8,1.8],y=1.5,rowheight=.55,font=14)
        a.text('Current-frame IoU ≥ 0.5 on every annotated test frame.\nLearned R alone is inconsistent. No external test score retunes these variants.',.55,4.95,8.9,.55,12.5,GRAY)
        a.note(sources+fitting+limitations+'All five predefined variants remain visible, including regressions. Delayed YOLO baselines appear in the main presentation.')

    a.slide('Fitting protocol and limits of the evidence',section='Technical appendix 5')
    rows=[['Image detectors','555 train images, 117 validation images'],['Previous fitted Q','Other outdoor video, both originals for Tello'],
          ['New HF Q, R and gates','HF training labels only, chronological source videos'],['Test references','Fused Grounding DINO boxes, not manual ground truth']]
    a.table(['Component','Data and protocol'],rows,[3.2,5.8],y=1.5,rowheight=.6,font=14)
    a.text('The ZIP omits its tracker logger. New results use a documented replay adaptation.\nYOLO pretraining differs. Runtime, power and memory remain unbenchmarked.',.55,4.65,8.9,.75,13,GRAY)
    a.note(sources+fitting+limitations+'Detailed numerical reports: Documentation/PR_Course/analysis_validated/EXPERIMENT_REPORT.md and Documentation/PR_Course/hog_validated/EXPERIMENT_REPORT.md. '
           'Training caches verify archived labels; independent prediction spot checks agree to <.008 absolute coordinate/confidence error. '
           'All previous baseline success values reproduce. Q refits match supplied values exactly and R variances agree within numerical tolerance.')

    a.slide('Uncertainty in the R + gate improvement',section='Technical appendix 6')
    rows=[]
    for v,label in zip(vids,['Outdoor A','Outdoor B','Indoor']):
        for L in (1,3):
            ci=tr['conditions'][f'{v}|L{L}']['existing_q_r_2d']['vs_baseline'];lo,hi=ci['ci95']
            rows.append([label,str(L),f'{ci["gain_pp"]:+.1f}',f'[{lo:+.1f}, {hi:+.1f}]'])
    a.table(['Scene','Delay (frames)','Gain (points)','95% interval'],rows,[2.7,1.8,1.9,2.6],y=1.45,rowheight=.48,font=14)
    a.text('Versus the previous fitted-Q tracker. Paired 30-frame block bootstrap,\n2,000 samples. Exploratory intervals, without multiple-comparison correction.',.55,4.98,8.9,.55,12,GRAY)
    a.note(sources+fitting+'Paired block bootstrap uses 30-frame blocks,2000 repetitions,seed42. '
           'Intervals describe temporal sampling within these clips and do not establish generalisation to future flights. '
           'Outdoor B gains exclude zero at both delays. Other intervals touch or include zero. '
           'HF-motion Q/R/gate on Tello at one frame improves by18.04 points, interval[3.38,36.34]. '
           'Full intervals for all variants are in Experiments/PR_Course/analysis_zip/report.json. '+limitations)
    a.save('Drone_Project_Technical_Appendix')


if __name__=='__main__':main()
