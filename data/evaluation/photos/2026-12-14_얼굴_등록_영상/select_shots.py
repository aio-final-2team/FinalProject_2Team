"""고개 돌리기 영상에서 얼굴 등록 30장을 고른다(정면 6 + 12방향 × 작게·크게).

서버와 같은 buffalo_l로 프레임마다 얼굴을 찾고, 눈·코·입 다섯 점으로 고개 방향을 잰다.
처음 프레임들(정면)을 기준으로, 방향 칸(30°씩 12칸)마다 가장 크게 돌린 장면을 '크게',
그 크기의 절반에 가장 가까운 장면을 '작게'로 고른다. 정면은 가장 덜 돌린 장면 6장을 시간 간격을 두고 고른다.
고른 장면은 등록 페이지처럼 얼굴 상자 1.6배 정사각형 480px JPEG로 잘라 저장하고, 자른 사진에서 다시 얼굴을 찾아
특징값을 낸다(서버가 올라온 사진에서 하는 일과 같음). 얼굴이 없거나 둘 이상이면 뺀다.
"""
import json
import math
import sys
from pathlib import Path
import cv2
import numpy as np
from insightface.app import FaceAnalysis

# 프레임 훑기는 얼굴 찾기만 작게(얼굴이 화면 대부분이라 320으로 충분), 특징값은 고른 장면을 자른 사진에서만 뽑는다.
scan = FaceAnalysis(name="buffalo_l", root=str(Path.home() / ".insightface"), allowed_modules=["detection"], providers=["CPUExecutionProvider"])
scan.prepare(ctx_id=-1, det_size=(320, 320))
app = FaceAnalysis(name="buffalo_l", root=str(Path.home() / ".insightface"), allowed_modules=["detection", "recognition"], providers=["CPUExecutionProvider"])
app.prepare(ctx_id=-1, det_size=(640, 640))
BINS, PITCH_GAIN = 12, 1.6


def biggest(faces):
    return max(faces, key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1]))


def pose(f):
    le, re, nose, lm, rm = f.kps
    eye, mouth = (le + re) / 2, (lm + rm) / 2
    return (nose[0] - eye[0]) / np.linalg.norm(re - le), (nose[1] - eye[1]) / (mouth[1] - eye[1])


def crop(frame, box):
    h, w = frame.shape[:2]
    cx, cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
    side = min(max(box[2] - box[0], box[3] - box[1]) * 1.6, w, h)
    x = int(min(max(cx - side / 2, 0), w - side))
    y = int(min(max(cy - side / 2, 0), h - side))
    return cv2.resize(frame[y:y + int(side), x:x + int(side)], (480, 480), interpolation=cv2.INTER_AREA)


kid, video, out = sys.argv[1], sys.argv[2], Path(sys.argv[3])
out.mkdir(parents=True, exist_ok=True)
cap = cv2.VideoCapture(video)
vfps = cap.get(cv2.CAP_PROP_FPS)
step = max(1, round(vfps / 15))
i = 0
frames = []
while True:
    ok, frame = cap.read()
    if not ok:
        break
    if i % step == 0:
        faces = scan.get(frame)
        if len(faces) == 1:
            f = faces[0]
            yaw, pitch = pose(f)
            frames.append(dict(i=i, t=i / vfps, frame=frame, box=f.bbox.tolist(), yaw=float(yaw), pitch=float(pitch)))
    i += 1
base = frames[:10]
by, bp = float(np.median([f["yaw"] for f in base])), float(np.median([f["pitch"] for f in base]))
for f in frames:
    f["dx"], f["dy"] = f["yaw"] - by, (f["pitch"] - bp) * PITCH_GAIN
    f["mag"] = math.hypot(f["dx"], f["dy"])
    f["bin"] = round(((math.degrees(math.atan2(-f["dy"], f["dx"])) + 360) % 360) / (360 / BINS)) % BINS
chosen = []
# 정면 6장: 덜 돌린 순서로, 이미 고른 장면과 0.4초 이상 떨어진 것만
for f in sorted(frames, key=lambda f: f["mag"]):
    if len([c for c in chosen if c[0] == "center"]) == 6:
        break
    if all(abs(f["t"] - c[1]["t"]) >= 0.4 for c in chosen):
        chosen.append(("center", f))
centers_mag = max(c[1]["mag"] for c in chosen)
for b in range(BINS):
    pool = [f for f in frames if f["bin"] == b and f["mag"] > max(centers_mag, 0.06)]
    if not pool:
        continue
    big = max(pool, key=lambda f: f["mag"])
    chosen.append((f"{b}:1", big))
    small_pool = [f for f in pool if f is not big and f["mag"] < big["mag"] * 0.8]
    if small_pool:
        chosen.append((f"{b}:0", min(small_pool, key=lambda f: abs(f["mag"] - big["mag"] / 2))))
rows = []
for n, (slot, f) in enumerate(chosen):
    img = crop(f["frame"], f["box"])
    path = out / f"{n:02d}_{slot.replace(':', '-')}.jpg"
    cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, 90])
    again = app.get(cv2.imread(str(path)))
    row = dict(file=path.name, slot=slot, t=round(f["t"], 2), dx=round(f["dx"], 3), dy=round(f["dy"], 3), mag=round(f["mag"], 3), faces=len(again))
    if len(again) == 1:
        row["emb"] = biggest(again).normed_embedding.astype("<f2").astype(float).round(5).tolist()
    rows.append(row)
json.dump(dict(kid=kid, video=Path(video).name, frames_read=i, frames_with_one_face=len(frames), shots=rows), open(out / "shots.json", "w"))
print(json.dumps(dict(kid=kid, frames=len(frames), shots=len(rows), with_emb=sum("emb" in r for r in rows),
                      large=sum(r["slot"].endswith(":1") for r in rows), small=sum(r["slot"].endswith(":0") for r in rows),
                      max_mag=round(max(f["mag"] for f in frames), 3))))
