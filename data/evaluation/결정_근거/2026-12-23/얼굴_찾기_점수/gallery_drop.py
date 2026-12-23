"""[TEST] 점수를 0.7로 올리면 등록용 방향 사진 210장 가운데 몇 장이 얼굴로 인정받지 못하는지 세요.

    python gallery_drop.py <모델 폴더> <방향 사진 폴더>
measure.py와 같은 방법(찾기 → 얼굴 1.6배로 잘라 다시 찾기)으로 최종 얼굴의 점수를 봐요."""
import sys
from pathlib import Path
import cv2, numpy as np
from insightface.model_zoo import get_model as zoo
M, G = map(Path, sys.argv[1:3])
det = zoo(str(M / 'buffalo_l/det_10g.onnx'), providers=['CPUExecutionProvider']); det.prepare(ctx_id=-1, input_size=(640, 640), det_thresh=.5)
area = lambda b: (b[2] - b[0]) * (b[3] - b[1])
def top(img):
    bb, _ = det.detect(img, max_num=0, metric='default')
    return max(bb, key=lambda b: area(b[:4])) if len(bb) else None
def crop(im, b):
    h, w = im.shape[:2]; s = min(max(b[2] - b[0], b[3] - b[1]) * 1.6, w, h); cx, cy = (b[0] + b[2]) / 2, (b[1] + b[3]) / 2
    x = int(min(max(cx - s / 2, 0), w - s)); y = int(min(max(cy - s / 2, 0), h - s)); return cv2.resize(im[y:y + int(s), x:x + int(s)], (480, 480), interpolation=cv2.INTER_AREA)
scores = []
for p in sorted(G.glob('*/*.png')):
    if p.stem.startswith('var_'): continue
    im = cv2.imread(str(p)); b = top(im); b = top(crop(im, b)) if b is not None else None
    scores.append(0.0 if b is None else float(b[4]))
s = np.array(scores); print(f'[TEST] 방향 사진 {len(s)}장: 얼굴 없음 {(s == 0).sum()}, 0.6 미만 {((s > 0) & (s < .6)).sum()}, 0.6~0.7 미만 {((s >= .6) & (s < .7)).sum()}, 0.7 이상 {(s >= .7).sum()}')
