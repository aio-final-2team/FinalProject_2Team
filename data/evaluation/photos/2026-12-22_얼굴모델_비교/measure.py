"""[TEST] 같은 얼굴 찾기(det_10g)·같은 시험 사진에서 특징값 모델만 r50 ↔ r100으로 바꿔 비교해요.

    python measure.py <모델 폴더> <방향 사진 폴더>

모델 폴더에는 buffalo_l/det_10g.onnx, buffalo_l/w600k_r50.onnx, antelopev2/glintr100.onnx가 있어야 해요.
방향 사진 폴더는 <아이>/<방향>.png 모양이에요(../2026-12-14_얼굴_방향_생성/README.md).
"""
import os
os.environ.update(OPENBLAS_NUM_THREADS="1",OMP_NUM_THREADS="1",MKL_NUM_THREADS="1")
import json, random, sys, time
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace as NS
import numpy as np, cv2, onnxruntime as ort
from PIL import Image, ImageOps
from insightface.model_zoo import get_model as zoo
from insightface.utils.face_align import norm_crop
ROOT=Path(__file__).resolve().parents[4]; sys.path[:0]=[str(ROOT)]
import agents.photos.decide as server
F=ROOT/'data/fixtures/virtual_photos'; M,G=map(Path,sys.argv[1:3])
so=ort.SessionOptions(); so.intra_op_num_threads=3; so.add_session_config_entry("session.intra_op.allow_spinning","0")
P=['CPUExecutionProvider']
det=zoo(str(M/'buffalo_l/det_10g.onnx'),providers=P,sess_options=so); det.prepare(ctx_id=-1,input_size=(640,640),det_thresh=.5)
rec={'r50':zoo(str(M/'buffalo_l/w600k_r50.onnx'),providers=P,sess_options=so),'r100':zoo(str(M/'antelopev2/glintr100.onnx'),providers=P,sess_options=so)}
for r in rec.values(): r.prepare(ctx_id=-1)
T=defaultdict(float); N=[0]
def get(img):
    bb,kp=det.detect(img,max_num=0,metric='default'); out=[]
    for b,k in zip(bb,kp):
        f=NS(box=b[:4],det=float(b[4]),kps=k,e={})
        for n,r in rec.items():
            t=time.time(); v=r.get_feat(norm_crop(img,landmark=k,image_size=r.input_size[0])).flatten()
            T[n]+=time.time()-t; f.e[n]=v/np.linalg.norm(v)
        N[0]+=1; out.append(f)
    return out
area=lambda b:(b[2]-b[0])*(b[3]-b[1])
def crop(im,box):
    h,w=im.shape[:2]; s=min(max(box[2]-box[0],box[3]-box[1])*1.6,w,h); cx,cy=(box[0]+box[2])/2,(box[1]+box[3])/2
    x=int(min(max(cx-s/2,0),w-s)); y=int(min(max(cy-s/2,0),h-s)); return cv2.resize(im[y:y+int(s),x:x+int(s)],(480,480),interpolation=cv2.INTER_AREA)
man=json.loads((F/'manifest.json').read_text()); keys=[c['key'] for c in man['children']]; photos={p['file']:p for p in man['photos']}
cv2.setNumThreads(1); t0=time.time()
faces={}
for i,f in enumerate(photos):
    im=np.asarray(ImageOps.exif_transpose(Image.open(F/f)).convert('RGB'))[:,:,::-1].copy()
    faces[f]=[x for x in get(im) if x.det>=.6]
    print("photo",i,len(photos),len(faces[f]),round(time.time()-t0),flush=True)
gen=defaultdict(list)
for k in keys:
    for p in sorted((G/k).glob('*.png')):
        if p.stem.startswith('var_'): continue
        im=cv2.imread(str(p)); a=get(im)
        if not a: continue
        a=get(crop(im,max(a,key=lambda x:area(x.box)).box))
        if a: gen[k].append(max(a,key=lambda x:area(x.box)))
print('얼굴당 초(3줄)',{n:round(T[n]/N[0],3) for n in rec},'얼굴',N[0],flush=True)
rng,train=random.Random(0),{}
for k in keys:
    s=[f for f,p in photos.items() if p['kind']=='solo' and p['children'][0]['key']==k and len(faces[f])==1]
    train[k]=rng.sample(s,min(4,len(s)))
held={f for r in train.values() for f in r}
test=[f for f,p in photos.items() if p['kind'] in('solo','small_group','group','blurry','unknown_kids','no_face') and f not in held and p.get('from') not in held]
def ev(m,g,name,pr,co):
    server.AUTO_PROBABILITY,server.AUTO_COSINE=pr,co; h=t=w=u=0
    for f in test:
        p=photos[f]; tr={c['key'] for c in p['children']}
        tg={r['child_id'] for r in server.decide([NS(emb=x.e[m]) for x in faces[f]],m+name,g,keys,keys) if r['decision']=='auto'}
        w+=len(tg-tr); u+=len(tg) if p['kind']=='unknown_kids' else 0
        if p['kind'] in('solo','small_group','group'): h+=len(tg&tr); t+=len(tr)
    return h,t,w,u
print('시험',len(test))
for m in rec:
    ref={k:[max(faces[f],key=lambda x:area(x.box)).e[m] for f in(f'faces/{k}_front.jpg',f'faces/{k}_side.jpg') if faces[f]] for k in keys}
    con={k:[faces[f][0].e[m] for f in train[k]] for k in keys}
    ge={k:[x.e[m] for x in gen.get(k,[]) if float(x.e[m]@ref[k][0])>=.3] for k in keys}
    G_={'기준2':{k:ref[k] for k in keys},'기준2+확인4':{k:ref[k]+con[k] for k in keys},'기준2+방향10':{k:ref[k]+ge[k] for k in keys},'기준2+방향10+확인4':{k:ref[k]+ge[k]+con[k] for k in keys}}
    for n,g in G_.items():
        h,t,w,u=ev(m,g,n,.4,.5); res=[]
        for pr in(.2,.25,.3,.35,.4,.45,.5):
            for co in(.3,.35,.4,.45,.5,.55):
                a=ev(m,g,n,pr,co); res.append((a[2],a[0],pr,co))
        best={lim:max(((r[1],r[2],r[3],r[0]) for r in res if r[0]<=lim),default=None) for lim in(0,1)}
        print(f'[TEST] {m} {n}: 지금 기준 {h}/{t} {h/t:.1%} 잘못 {w}(명단밖 {u}) | '+' | '.join(f'잘못≤{l} 최고 {b[0]/t:.1%} (확률 {b[1]} 코사인 {b[2]})' if b else f'잘못≤{l} 없음' for l,b in best.items()),flush=True)
