"""[TEST] 얼굴 찾기 점수 0.6 ↔ 0.7을 같은 가상 사진·같은 판정 코드로 견줘요. 기준은 README.md에 있어요.

    python measure.py <모델 폴더> <방향 사진 폴더>

모델 폴더에는 buffalo_l/det_10g.onnx, buffalo_l/w600k_r50.onnx가 있어야 해요.
방향 사진 폴더는 <아이>/<방향>.png 모양이에요(../../../photos/2026-12-14_얼굴_방향_생성/README.md).
시험 사진 고르기와 등록 조건은 ../../../photos/2026-12-22_얼굴모델_비교/measure.py를 그대로 따랐어요.
"""
import os
os.environ.update(OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1", MKL_NUM_THREADS="1")
import json, random, sys, time
from pathlib import Path
from types import SimpleNamespace as NS
import numpy as np, cv2, onnxruntime as ort
from PIL import Image, ImageOps
from insightface.model_zoo import get_model as zoo
from insightface.utils.face_align import norm_crop
ROOT = Path(__file__).resolve().parents[5]; sys.path[:0] = [str(ROOT)]
import agents.photos.decide as server  # 판정은 서버 코드 그대로
F = ROOT / 'data/fixtures/virtual_photos'; M, G = map(Path, sys.argv[1:3])
THRESHOLDS, SMALL_PX, SIDE_NOSE = (0.6, 0.7), 80, 0.5
so = ort.SessionOptions(); so.intra_op_num_threads = 3; so.add_session_config_entry("session.intra_op.allow_spinning", "0")
P = ['CPUExecutionProvider']
det = zoo(str(M / 'buffalo_l/det_10g.onnx'), providers=P, sess_options=so); det.prepare(ctx_id=-1, input_size=(640, 640), det_thresh=.5)
rec = zoo(str(M / 'buffalo_l/w600k_r50.onnx'), providers=P, sess_options=so); rec.prepare(ctx_id=-1)

def get(img):
    out = []
    for b, k in zip(*det.detect(img, max_num=0, metric='default')):
        v = rec.get_feat(norm_crop(img, landmark=k, image_size=112)).flatten()
        eye = np.linalg.norm(k[1] - k[0]); nose = abs(k[2][0] - (k[0][0] + k[1][0]) / 2) / eye if eye else 9
        out.append(NS(box=b[:4], det=float(b[4]), emb=v / np.linalg.norm(v), nose=float(nose)))
    return out
area = lambda b: (b[2] - b[0]) * (b[3] - b[1])
short = lambda b: min(b[2] - b[0], b[3] - b[1])
def crop(im, box):
    h, w = im.shape[:2]; s = min(max(box[2] - box[0], box[3] - box[1]) * 1.6, w, h); cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    x = int(min(max(cx - s / 2, 0), w - s)); y = int(min(max(cy - s / 2, 0), h - s)); return cv2.resize(im[y:y + int(s), x:x + int(s)], (480, 480), interpolation=cv2.INTER_AREA)

man = json.loads((F / 'manifest.json').read_text()); keys = [c['key'] for c in man['children']]; photos = {p['file']: p for p in man['photos']}
cv2.setNumThreads(1); t0 = time.time(); found = {}
for i, f in enumerate(photos):
    found[f] = [x for x in get(np.asarray(ImageOps.exif_transpose(Image.open(F / f)).convert('RGB'))[:, :, ::-1].copy()) if x.det >= .6]
    if i % 50 == 0: print('photo', i, len(photos), round(time.time() - t0), flush=True)
gen = {}
for k in keys:
    gen[k] = []
    for p in sorted((G / k).glob('*.png')):
        if p.stem.startswith('var_'): continue
        im = cv2.imread(str(p)); a = get(im)
        a = get(crop(im, max(a, key=lambda x: area(x.box)).box)) if a else []
        if a: gen[k].append(max(a, key=lambda x: area(x.box)))
visible = lambda f, thr: [x for x in found[f] if x.det >= thr]
# 확인 4장·시험 사진은 0.6 기준으로 한 번 고르고 0.7에도 그대로 써요
rng, train = random.Random(0), {}
for k in keys:
    s = [f for f, p in photos.items() if p['kind'] == 'solo' and p['children'][0]['key'] == k and len(found[f]) == 1]
    train[k] = rng.sample(s, min(4, len(s)))
held = {f for r in train.values() for f in r}
test = [f for f, p in photos.items() if p['kind'] in ('solo', 'small_group', 'group', 'blurry', 'unknown_kids', 'no_face') and f not in held and p.get('from') not in held]

def ev(thr, name, g, ref):
    server.AUTO_PROBABILITY, server.AUTO_COSINE = .4, .5
    hit = total = wrong = unknown = 0; part = {}
    for f in test:
        p = photos[f]; tr = {c['key'] for c in p['children']}; fs = visible(f, thr)
        tg = {r['child_id'] for r in server.decide([NS(emb=x.emb) for x in fs], f'{thr}{name}', g, keys, keys) if r['decision'] == 'auto'}
        wrong += len(tg - tr); unknown += len(tg) if p['kind'] == 'unknown_kids' else 0
        if p['kind'] not in ('solo', 'small_group', 'group'): continue
        hit += len(tg & tr); total += len(tr)
        for c in tr:  # 이 아이의 기준 얼굴과 가장 닮은 얼굴이 작은지·옆인지 (0.6에서 찾은 얼굴 중에서)
            cand = found[f]; w = max(cand, key=lambda x: max(float(x.emb @ r) for r in ref[c])) if cand else None
            kind = '못 찾음' if w is None else '작은 얼굴' if short(w.box) < SMALL_PX else '옆얼굴' if w.nose >= SIDE_NOSE else '그 밖'
            a = part.setdefault(kind, [0, 0]); a[1] += 1; a[0] += c in tg
    return dict(hit=hit, total=total, wrong=wrong, unknown=unknown, part=part)

ref = {k: [max(found[f], key=lambda x: area(x.box)).emb for f in (f'faces/{k}_front.jpg', f'faces/{k}_side.jpg') if found[f]] for k in keys}
con = {k: [found[f][0].emb for f in train[k]] for k in keys}
out = {'조건': {}, '얼굴 아닌 것': {}}
for thr in THRESHOLDS:
    ge = {k: [x.emb for x in gen[k] if x.det >= thr and float(x.emb @ ref[k][0]) >= .3] for k in keys}
    cg = {k: [x.emb for x in train_faces if x.det >= thr] for k in keys for train_faces in [[visible(f, thr)[0] for f in train[k] if visible(f, thr)]]}
    conds = {'기준2': ref, '기준2+확인4': {k: ref[k] + cg[k] for k in keys}, '기준2+방향10': {k: ref[k] + ge[k] for k in keys},
             '기준2+방향10+확인4': {k: ref[k] + ge[k] + cg[k] for k in keys}}
    for n, g in conds.items():
        r = out['조건'].setdefault(n, {})[thr] = ev(thr, n, {k: list(v) for k, v in g.items()}, ref)
        print(f"[TEST] 점수 {thr} {n}: 찾음 {r['hit']}/{r['total']} {r['hit'] / r['total']:.1%} 놓침 {r['total'] - r['hit']} 잘못 {r['wrong']}(명단밖 {r['unknown']}) {r['part']}", flush=True)
    fake = {f: max(0, len(visible(f, thr)) - p['faces']) for f, p in photos.items()}
    out['얼굴 아닌 것'][thr] = {'합계': sum(fake.values()), '사진별': {f: v for f, v in fake.items() if v}}
    print(f"[TEST] 점수 {thr} 얼굴 아닌 것 {sum(fake.values())}개 {out['얼굴 아닌 것'][thr]['사진별']} / 찾은 얼굴 {sum(len(visible(f, thr)) for f in photos)}", flush=True)
(Path(__file__).parent / 'results.json').write_text(json.dumps(out, ensure_ascii=False, indent=1))
