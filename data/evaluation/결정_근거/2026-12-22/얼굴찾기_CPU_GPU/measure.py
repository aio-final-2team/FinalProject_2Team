"""얼굴 찾기만 CPU·GPU로 재요. 서비스의 detect()와 같은 순서예요(JPEG 풀기 → 얼굴 찾기 → 얼굴마다 특징값).

python measure.py --provider cpu --workers 4,8 --photos <사진 폴더> --out runs/x.json
python measure.py --provider cuda --workers 1,2,4,8 --photos <사진 폴더> --out runs/x.json [--batch]
"""
import argparse, hashlib, json, os, subprocess, threading, time
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from statistics import median
import numpy as np
from PIL import Image, ImageOps
import onnxruntime as ort

p = argparse.ArgumentParser()
p.add_argument("--provider", choices=("cpu", "cuda"), required=True)
p.add_argument("--workers", default="1"); p.add_argument("--photos", required=True); p.add_argument("--out", required=True)
p.add_argument("--rounds", type=int, default=3); p.add_argument("--passes", type=int, default=6)
p.add_argument("--batch", action="store_true"); p.add_argument("--model-dir", default=os.getenv("PHOTO_MODEL_DIR", str(Path.home() / ".insightface")))
a = p.parse_args()
cuda = a.provider == "cuda"
if cuda:
    ort.preload_dlls()
from insightface.app import FaceAnalysis
from insightface.app.common import Face
from insightface.utils import face_align

t0 = time.perf_counter()
model = FaceAnalysis(name="buffalo_l", root=a.model_dir, allowed_modules=["detection", "recognition"], providers=["CPUExecutionProvider"])
model.prepare(ctx_id=-1, det_size=(640, 640))
opt = ort.SessionOptions(); opt.intra_op_num_threads = 1
want = "CUDAExecutionProvider" if cuda else "CPUExecutionProvider"
for part in model.models.values():
    part.session = ort.InferenceSession(part.model_file, opt, providers=[want])
    assert part.session.get_providers()[0] == want, part.session.get_providers()   # 조용히 CPU로 넘어가면 멈춘다
det, rec = model.models["detection"], model.models["recognition"]
load = time.perf_counter() - t0
files = sorted(Path(a.photos).glob("*.jpg")); data = [(f.name, f.read_bytes()) for f in files]
lock = threading.Lock()

def one(item, acc=None):
    name, raw = item
    t = time.perf_counter()
    img = np.asarray(ImageOps.exif_transpose(Image.open(BytesIO(raw))).convert("RGB"))[:, :, ::-1].copy()
    t1 = time.perf_counter()
    boxes, kps = det.detect(img, max_num=0, metric="default")
    t2 = time.perf_counter()
    n = boxes.shape[0]
    if a.batch and n:
        embs = rec.get_feat([face_align.norm_crop(img, landmark=k, image_size=rec.input_size[0]) for k in kps])
    else:
        embs = np.array([rec.get(img, Face(bbox=b[:4], kps=k, det_score=b[4])) for b, k in zip(boxes, kps)])
    t3 = time.perf_counter()
    keep = boxes[:, 4] >= 0.6 if n else np.zeros(0, bool)
    if acc is not None:
        with lock:
            acc["decode"] += t1 - t; acc["detect"] += t2 - t1; acc["embed"] += t3 - t2; acc["faces"] += int(keep.sum()); acc["all_faces"] += n; acc["lat"].append(t3 - t)
    return name, boxes[keep], (embs[keep] / np.linalg.norm(embs[keep], axis=1, keepdims=True)) if n else np.zeros((0, 512))

def cpu_busy():
    v = list(map(int, open("/proc/stat").readline().split()[1:])); return sum(v[:8]) - v[3] - v[4], sum(v[:8])

class Gpu:
    def __enter__(self):
        self.rows = []; self.p = None
        if cuda:
            self.p = subprocess.Popen(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used", "--format=csv,noheader,nounits", "-lms", "200"], stdout=subprocess.PIPE, text=True)
            threading.Thread(target=lambda: [self.rows.append(tuple(map(float, l.split(",")))) for l in self.p.stdout], daemon=True).start()
        return self
    def __exit__(self, *_):
        if self.p: self.p.terminate(); self.p.wait()

for d in data[:5]: one(d)
ref = {n: (b, e) for n, b, e in map(one, data)}   # 데우기 겸 특징값 저장
np.savez(a.out.replace(".json", ".npz"), **{f"{n}|{k}": v for n, (b, e) in ref.items() for k, v in (("box", b), ("emb", e))})
result = dict(provider=a.provider, batch=a.batch, ort=ort.__version__, cores=len(os.sched_getaffinity(0)), load_s=round(load, 2), photos=a.photos, n=len(data) * a.passes,
              set_sha=hashlib.sha256(b"".join(hashlib.sha256(d).digest() for _, d in data)).hexdigest(), runs=[])
jobs = data * a.passes
for r in range(a.rounds):
    for w in map(int, a.workers.split(",")):   # 회차마다 모든 동시 수를 번갈아
        acc = dict(decode=0., detect=0., embed=0., faces=0, all_faces=0, lat=[]); b0 = cpu_busy(); u0 = os.times()
        with Gpu() as g, ThreadPoolExecutor(w) as pool:
            t = time.perf_counter(); got = list(pool.map(lambda j: one(j, acc), jobs)); s = time.perf_counter() - t
        same = [1 - np.abs(1 - (e * ref[n][1]).sum(1)).max() if len(e) else 1. for n, _, e in got if e.shape == ref[n][1].shape]
        mismatch = len(got) - len(same)
        b1 = cpu_busy(); u1 = os.times(); lat = sorted(acc.pop("lat"))
        row = dict(round=r + 1, workers=w, sec=round(s, 3), per_hour=round(len(jobs) / s * 3600), p50_ms=round(median(lat) * 1000, 1), p95_ms=round(lat[int(len(lat) * .95)] * 1000, 1),
                   **{k: round(v, 3) if isinstance(v, float) else v for k, v in acc.items()}, proc_cpu_pct=round((u1.user + u1.system - u0.user - u0.system) / s * 100),
                   mismatch=mismatch, min_cos=round(float(min(same)), 6), host_cpu_pct=round((b1[0] - b0[0]) / (b1[1] - b0[1]) * 100), gpu_util_avg=round(np.mean([x[0] for x in g.rows]), 1) if g.rows else None,
                   gpu_util_max=max((x[0] for x in g.rows), default=None), gpu_mem_mb=max((x[1] for x in g.rows), default=None))
        result["runs"].append(row); print(json.dumps(row, ensure_ascii=False), flush=True)
for w in map(int, a.workers.split(",")):
    m = median(x["sec"] for x in result["runs"] if x["workers"] == w); result.setdefault("median_sec", {})[w] = m
    print(f"{a.provider}{' batch' if a.batch else ''} 동시 {w}: 중앙값 {m}초 = 시간당 {round(len(jobs)/m*3600):,}장")
Path(a.out).write_text(json.dumps(result, ensure_ascii=False, indent=1))
