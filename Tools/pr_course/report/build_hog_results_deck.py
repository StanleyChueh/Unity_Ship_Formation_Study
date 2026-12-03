"""Update the drone-only deck using the completed validation-selected HOG run."""
import copy
import io
import json
import posixpath
import re
import sys
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED

from lxml import etree as E
from openpyxl import load_workbook
from revise_matched_deck import ROOT,NS,TAG,replace_body

OUT=ROOT/'Documentation/PR_Course/hog_validated'
EXP=ROOT/'Experiments/PR_Course/hog_comparison'
SOURCE=ROOT/'Documentation/PR_Course/drone_only/Drone_Detector_and_Tracker_Results.pptx'


def xml_bytes(r):return E.tostring(r,xml_declaration=True,encoding='UTF-8',standalone=True)


def main():
    OUT.mkdir(parents=True,exist_ok=True)
    draft='--draft' in sys.argv
    result=json.loads((EXP/'report.json').read_text())
    manifest=json.loads((ROOT/'Datasets/drone_dataset_v4/download_manifest.json').read_text())
    selection=result['selection'];chosen=selection['methods'][selection['selected_method']]
    assert selection['selected_method']=='HOG+PCA+Bayes', 'Revise detector explanation for a different winner'
    track=json.loads((ROOT/'Experiments/PR_Course/matched_training/drone/report.json').read_text())
    vids=['testv4','img7888','img7923']
    with ZipFile(SOURCE) as z:parts={n:z.read(n) for n in z.namelist()}
    slides={i:E.fromstring(parts[f'ppt/slides/slide{i}.xml']) for i in range(1,17) if i!=8}
    shapes={i:r.findall('.//p:sp',NS) for i,r in slides.items()}
    def text(i,j,value,size=None):replace_body(shapes[i][j].find('p:txBody',NS),value,size)
    def regular(i,j):
        for pr in shapes[i][j].findall('.//a:rPr',NS):pr.set('b','0')
    def mean(method,key='success50'):
        return sum(result['external'][v][method][key] for v in vids[:2])/2
    text(1,3,'HOG-based drone detectors versus YOLOv8, with a separate video tracking experiment',12)
    text(2,7,'Traditional detector accuracy',15)
    text(2,8,'HOG variants versus YOLOv8',12)
    text(2,3,'Two experiments: compare detector boxes on the same image, then evaluate current-frame tracking with delayed YOLO detections.',14)
    regular(2,3)
    text(4,7,['HOG-based detectors','SVM, PCA+SVM or PCA+Bayes'],12)
    text(4,24,'Detector: frozen HOG variants versus YOLOv8',12)
    text(9,0,'Traditional Detectors: HOG with SVM or Bayes')
    text(9,1,'DETECTOR METHOD')
    text(9,5,'Features',11)
    text(9,6,'HOG',15)
    text(9,7,'96x48 windows with local gradient orientations and block normalisation. Each window has 1980 HOG features.',12)
    text(9,12,'Projection',15)
    text(9,13,'Standardise features using training statistics. Keep all features, or fit PCA with 32, 64 or 128 components.',12)
    text(9,17,'Ch. 2, 3-1',11)
    text(9,18,'SVM or Bayes',14)
    text(9,19,'Train a linear SVM, or fit Gaussian class densities after PCA. Choose each family\'s settings on validation.',12)
    text(9,23,'Full-image scan',11)
    text(9,24,'Box detection',15)
    text(9,25,'Scan multiple scales and 3 box shapes. Apply NMS at IoU 0.30. Select the detection threshold on validation images.',12)
    text(9,26,['Train on the same 555 images and 553 boxes as the previous comparison, with flips, jitter and hard negatives.',
                    'Freeze each family\'s validation settings before testing. Report all three HOG families on the external videos.'],11)
    # Experimental-setup table preserves the detector/tracker separation.
    table=slides[5].find('.//a:tbl',NS)
    def cell(row,col,value,size=11):replace_body(table.findall('a:tr',NS)[row].findall('a:tc',NS)[col].find('a:txBody',NS),value,size)
    cell(1,1,'555 training and 117 validation images. External videos: testv4, IMG_7888 and Tello IMG_7923.')
    cell(3,1,'Fit HOG models on HF train. Select each family\'s settings on HF val. Freeze before external testing.')
    cell(3,2,'For tracker Q: fit on the other outdoor video. For Tello, pool both outdoor videos for fitting.')
    text(5,2,'HF validation includes neighbouring training frames, so external videos provide the generalisation test. All detector scores use the same images and evaluator, without tracking or delay.',10.5)
    regular(5,2)
    text(6,0,'Detector Results: HOG + SVM versus YOLOv8')
    text(6,2,'No tracker or delay. Same-image top-box success at IoU >= 0.5.',11)
    ext=result['external']['testv4']
    text(6,9,[f'testv4: HOG+SVM {ext["hog_svm"]["success50"]:.1f}%, earlier baseline {ext["old_classic"]["success50"]:.1f}%, YOLO {ext["yolo"]["success50"]:.1f}%.',
                   f'AP50 on the same images: HOG+SVM {ext["hog_svm"]["ap50"]:.1f}%, YOLO {ext["yolo"]["ap50"]:.1f}%.'],12)
    text(11,0,'Detector Selection on Validation Images')
    text(11,1,'DETECTOR VALIDATION')
    text(11,2,'Tune each family on 117 validation images, then freeze its settings.',11)
    text(11,3,f'{chosen["val_AP50"]:.1f}%',27)
    text(11,4,'validation AP50 for HOG + PCA + Bayes',12)
    text(11,5,'128-D',27)
    text(11,6,'PCA representation for the validation-leading Bayes model',12)
    text(11,7,'Frozen',27)
    text(11,8,'All three families retain their validation settings for external testing. No test-driven retuning.',12)
    text(12,12,'Same-image detections, without tracking or delay. Green: reference. Orange: HOG+SVM. Blue: YOLOv8. Each image uses frame 200 of its video.',11)
    regular(12,12)
    # Keep the already completed tracking experiment unchanged in its own section.
    text(13,2,'Separate tracking experiment: identical delayed YOLO detections, with and without the fitted-Q tracker.',11)
    text(15,2,'Separate tracking experiment using YOLO detections. Current-frame IoU >= 0.5 with 1- or 3-frame delay. These are not same-image detector scores.',11)
    regular(15,2)
    new=mean('hog_svm');old=mean('old_classic');yolo=mean('yolo')
    text(7,4,'Detector findings',16)
    text(7,5,[f'HOG+SVM outdoor mean success: {new:.1f}%. Earlier baseline {old:.1f}%; YOLOv8 {yolo:.1f}%.',
                   'Both SVM variants improve top-box success over the earlier baseline in all three videos.',
                   'Bayes leads on validation, SVM generalises better outdoors, and PCA+SVM is stronger on Tello.',
                   'Shared training images do not match pretraining, model capacity or optimisation.'],12)
    regular(7,5)
    text(7,11,'Detector: gains depend on the video and method. Tracker: fitted Q helps estimate current boxes from delayed YOLO detections.',11)
    text(16,4,'Detector conclusion',16)
    text(16,5,f'HOG+SVM raises outdoor same-image success from {old:.1f}% to {new:.1f}%. YOLOv8 reaches {yolo:.1f}%. A generalisation gap remains.',12)
    text(16,12,['Detector: improve generalisation on new drone views.',
                     'Detector: verify more external image annotations.',
                     'Tracker: test more motion sequences and delay levels.',
                     'Tracker: extend the Q grid and model the frame interval.'],12)

    def chart(slide_id,names,categories,values,colors):
        rel=E.fromstring(parts[f'ppt/slides/_rels/slide{slide_id}.xml.rels'])
        path=posixpath.normpath('ppt/slides/'+next(r.get('Target') for r in rel if r.get('Type').endswith('/chart')))
        root=E.fromstring(parts[path]);plot=root.find('.//c:barChart',NS);old_series=plot.findall('c:ser',NS)
        base=copy.deepcopy(old_series[0]);pos=list(plot).index(old_series[0])
        for s in old_series:plot.remove(s)
        rp=posixpath.dirname(path)+'/_rels/'+posixpath.basename(path)+'.rels'
        rel=E.fromstring(parts[rp]);target=next(r.get('Target') for r in rel if r.get('Type').endswith('/package'))
        wp=posixpath.normpath(posixpath.dirname(path)+'/'+target)
        wb=load_workbook(io.BytesIO(parts[wp]));ws=wb.active
        for row in ws:
            for c in row:c.value=None
        for row,category in enumerate(categories,2):ws.cell(row,1,category)
        for index,(name,vals,color) in enumerate(zip(names,values,colors)):
            ser=copy.deepcopy(base);letter=chr(66+index)
            ser.find('c:idx',NS).set('val',str(index));ser.find('c:order',NS).set('val',str(index))
            tx=ser.find('c:tx/c:strRef',NS);tx.find('c:f',NS).text=f'Sheet1!${letter}$1';tx.find('.//c:v',NS).text=name
            ws.cell(1,index+2,name)
            cat=ser.find('c:cat/c:strRef',NS);cat.find('c:f',NS).text=f'Sheet1!$A$2:$A${len(categories)+1}'
            cache=cat.find('c:strCache',NS)
            for ch in list(cache):cache.remove(ch)
            E.SubElement(cache,TAG('c','ptCount'),val=str(len(categories)))
            for k,value in enumerate(categories):E.SubElement(E.SubElement(cache,TAG('c','pt'),idx=str(k)),TAG('c','v')).text=value
            ref=ser.find('c:val/c:numRef',NS);ref.find('c:f',NS).text=f'Sheet1!${letter}$2:${letter}${len(vals)+1}'
            cache=ref.find('c:numCache',NS)
            for ch in list(cache):cache.remove(ch)
            E.SubElement(cache,TAG('c','formatCode')).text='0.0';E.SubElement(cache,TAG('c','ptCount'),val=str(len(vals)))
            for k,value in enumerate(vals):
                E.SubElement(E.SubElement(cache,TAG('c','pt'),idx=str(k)),TAG('c','v')).text=f'{value:.1f}'
                ws.cell(k+2,index+2,float(f'{value:.1f}'));ws.cell(k+2,index+2).number_format='0.0'
            ser.find('c:spPr/a:solidFill/a:srgbClr',NS).set('val',color)
            plot.insert(pos+index,ser)
        if len(names)==3:
            for p in root.findall('.//c:legend/c:txPr/a:p/a:pPr/a:defRPr',NS):p.set('sz','900')
        buf=io.BytesIO();wb.save(buf);parts[wp]=buf.getvalue();parts[path]=xml_bytes(root)
    chart(6,['Earlier baseline','HOG+SVM','YOLOv8'],['testv4','IMG_7888','Tello'],
          [[result['external'][v][m]['success50'] for v in vids] for m in ('old_classic','hog_svm','yolo')],
          ['929AA8','EB6834','2A78D6'])
    methods=['HOG+SVM','HOG+PCA+SVM','HOG+PCA+Bayes']
    chart(11,['Validation AP50','Validation AP75'],['HOG+SVM','PCA+SVM','PCA+Bayes'],
          [[selection['methods'][m][key] for m in methods] for key in ('val_AP50','val_AP75')],['EB6834','2A78D6'])
    # Add a separate AP50 table for all three predefined HOG families, so the
    # validation winner is not the only classical model shown on external data.
    slides[17]=copy.deepcopy(slides[15]);shapes[17]=slides[17].findall('.//p:sp',NS)
    text(17,0,'Detector Results Across the HOG Variants')
    text(17,1,'DETECTOR RESULTS: AP50')
    text(17,2,'All three HOG families use settings frozen on validation. AP50 ranks all returned boxes and differs from top-box success.',11)
    regular(17,2)
    tab=slides[17].find('.//a:tbl',NS)
    tab.append(copy.deepcopy(tab.findall('a:tr',NS)[-1]))
    allrows=tab.findall('a:tr',NS);height=sum(int(row.get('h')) for row in allrows[:-1])
    for row in allrows:row.set('h',str(height//len(allrows)))
    labels=[('old_classic','Earlier baseline'),('hog_svm','HOG + SVM'),('hog_pca_svm','HOG + PCA + SVM'),
            ('hog','HOG + PCA + Bayes'),('yolo','YOLOv8')]
    values=[]
    def metric(video,method):
        entry=result['external'][video].get(method)
        if entry is None:
            assert draft, f'Missing completed result: {video}/{method}'
            return None
        return entry['ap50']
    for method,label in labels:
        a,b=metric('testv4',method),metric('img7888',method)
        values.append([a,b,(a+b)/2 if a is not None and b is not None else None,metric('img7923',method)])
    replace_body(allrows[0].findall('a:tc',NS)[0].find('a:txBody',NS),'Detector',12)
    for row_index,((method,label),numbers) in enumerate(zip(labels,values),1):
        cells=allrows[row_index].findall('a:tc',NS)
        replace_body(cells[0].find('a:txBody',NS),label,12)
        for col in range(5):
            if col:replace_body(cells[col].find('a:txBody',NS),f'{numbers[col-1]:.1f}%' if numbers[col-1] is not None else 'Pending',14)
            best=col>0 and numbers[col-1] is not None and numbers[col-1]==max(v[col-1] for v in values if v[col-1] is not None)
            for pr in cells[col].findall('.//a:rPr',NS):pr.set('b','1' if best else '0')
            pr=cells[col].find('a:tcPr',NS)
            for ch in list(pr):
                if ch.tag in (TAG('a','solidFill'),TAG('a','noFill')):pr.remove(ch)
            E.SubElement(E.SubElement(pr,TAG('a','solidFill')),TAG('a','srgbClr'),val='E3F5EE' if best else 'FFFFFF')
    parts['ppt/notesSlides/notesSlide17.xml']=parts['ppt/notesSlides/notesSlide15.xml']
    rel=E.fromstring(parts['ppt/slides/_rels/slide15.xml.rels'])
    for child in rel:
        if child.get('Target','').endswith('notesSlide15.xml'):child.set('Target','../notesSlides/notesSlide17.xml')
    parts['ppt/slides/_rels/slide17.xml.rels']=xml_bytes(rel)
    rel=E.fromstring(parts['ppt/notesSlides/_rels/notesSlide15.xml.rels'])
    for child in rel:
        if child.get('Target','').endswith('slide15.xml'):child.set('Target','../slides/slide17.xml')
    parts['ppt/notesSlides/_rels/notesSlide17.xml.rels']=xml_bytes(rel)
    rel=E.fromstring(parts['ppt/_rels/presentation.xml.rels'])
    next_id=max(int(child.get('Id').removeprefix('rId')) for child in rel)+1
    rid=f'rId{next_id}'
    package_ns='http://schemas.openxmlformats.org/package/2006/relationships'
    E.SubElement(rel,'{'+package_ns+'}Relationship',Id=rid,
                 Type=NS['r']+'/slide',Target='slides/slide17.xml')
    pres=E.fromstring(parts['ppt/presentation.xml']);lst=pres.find('p:sldIdLst',NS)
    mapping={child.get('Id'):child.get('Target') for child in rel}
    before=next(i for i,s in enumerate(lst) if mapping[s.get(TAG('r','id'))]=='slides/slide12.xml')
    sid=E.Element(TAG('p','sldId'),id=str(max(int(s.get('id')) for s in lst)+1));sid.set(TAG('r','id'),rid);lst.insert(before,sid)
    for page,sid in enumerate(lst,1):
        physical=int(re.search(r'slide(\d+)\.xml',mapping[sid.get(TAG('r','id'))]).group(1))
        for node in slides[physical].findall('.//a:t',NS):
            if node.text and re.fullmatch(r'\d+ / 15',node.text):node.text=f'{page} / {len(lst)}'
    parts['ppt/presentation.xml']=xml_bytes(pres);parts['ppt/_rels/presentation.xml.rels']=xml_bytes(rel)
    types=E.fromstring(parts['[Content_Types].xml'])
    ct='http://schemas.openxmlformats.org/package/2006/content-types'
    for part,kind in [('ppt/slides/slide17.xml','slide'),('ppt/notesSlides/notesSlide17.xml','notesSlide')]:
        E.SubElement(types,'{'+ct+'}Override',PartName='/'+part,ContentType='application/vnd.openxmlformats-officedocument.presentationml.'+kind+'+xml')
    parts['[Content_Types].xml']=xml_bytes(types)
    replacements=json.loads((OUT/'.build/image_replacements.json').read_text())
    for dest,path in replacements.items():parts[dest]=Path(path).read_bytes()
    # Replace the existing example legend's generic classical label.
    for i in (6,12):
        for t in slides[i].findall('.//a:t',NS):
            if t.text in ('Traditional','Traditional detector'):t.text='HOG+SVM'
    for i,r in slides.items():
        parts[f'ppt/slides/slide{i}.xml']=xml_bytes(r)
        np=f'ppt/notesSlides/notesSlide{i}.xml';note=E.fromstring(parts[np])
        for body in note.findall('.//p:sp/p:txBody',NS):
            replace_body(body,['Completed HOG detector experiment: Experiments/PR_Course/hog_comparison/report.json. '
                'Dataset: https://huggingface.co/datasets/Tingwei-0213/drone_dataset_v4, revision '+manifest['revision']+'. '
                'HOG reference: Dalal and Triggs, CVPR 2005, https://lear.inrialpes.fr/people/triggs/pubs/Dalal-cvpr05.pdf. '
                'Source method: Final_Project.zip cprd features, sampling, models and detector code; source hashes saved under Tools/pr_course/zip_detector/SOURCE.json. '
                'Train on all 555 HF train images. Model/threshold/search selection uses 117 HF validation images. '
                'Sampling adaptation: all annotated training images may supply negative patches (ZIP option only_ok_frames_for_negatives=false). '
                'Candidate families: HOG+SVM, HOG+PCA+SVM, HOG+PCA+Bayes. PCA candidate dimensions 32/64/128. '
                'Bayes with PCA(128) leads on validation. All three HOG families are reported on external videos with frozen validation settings. '
                'The main top-box chart and fixed-frame examples use the predefined HOG+SVM baseline, not a test-retuned model. '
                'Traditional thresholds operate on classifier decision scores, not YOLO confidence. All detector methods use the same test frames and evaluator. '
                'HF val has adjacent training frames, so external videos are the generalisation test. '
                'Reference annotations are existing fused automatic boxes. Unannotated frames are excluded. '
                'Existing YOLO detections and completed YOLO fitted-Q tracking results are reused unchanged. '
                'Detector-only success is same-image top-box IoU>=0.5 without tracking/delay. '
                'Tracker success evaluates the current-frame estimate with 1/3-frame delayed detections. '
                'Detector and tracker scores describe separate experiments. Tracking compares delayed detections against fitted-Q output.'])
        parts[np]=xml_bytes(note)
    dest=OUT/('.build/draft.pptx' if draft else 'Drone_HOG_Detector_and_Tracker_Results.pptx')
    if 'docProps/app.xml' in parts:
        app=E.fromstring(parts['docProps/app.xml'])
        for node in app:
            if E.QName(node).localname=='Slides':node.text=str(len(slides))
        parts['docProps/app.xml']=xml_bytes(app)
    # Replace stale object descriptions inherited from the source deck.
    for name, data in list(parts.items()):
        if name.startswith('ppt/slides/slide') and name.endswith('.xml'):
            root = E.fromstring(data)
            for node in root.iter():
                if E.QName(node).localname == 'cNvPr':
                    node.set('name', 'Slide object ' + node.get('id', ''))
                    node.attrib.pop('descr', None)
            parts[name] = xml_bytes(root)
    with ZipFile(dest,'w',ZIP_DEFLATED) as z:
        for n,b in parts.items():z.writestr(n,b)
    print(dest)


if __name__=='__main__':main()
