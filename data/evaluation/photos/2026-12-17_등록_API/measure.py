"""가상 표본 #522를 실제 multipart 등록·DB 갤러리로 다시 재요. 벡터는 출력하지 않아요."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import BytesIO, StringIO
import importlib.metadata
import json
from math import cos, sin, tau
from pathlib import Path
import runpy
import sys

from PIL import Image
from sqlalchemy import text

from app import backend
from app.core.auth import issue_token
from app.core.class_photos import pack, unpack
from app.mock import seed

HERE = Path(__file__).resolve().parent
OLD = HERE.parent / "2026-12-14_얼굴_등록_영상"


def slot_metadata(slot):
    """예전 영상 좌표 대신 슬롯 대표값으로 특징값 경로만 비교해요."""
    if slot == "center":
        return dict(slot=slot, yaw=0., pitch=0.)
    direction, size = slot.split("-")
    radius = .18 if size == "small" else .4
    angle = int(direction) * tau / 12
    return dict(slot=slot, yaw=radius * cos(angle), pitch=-radius * sin(angle))


def measure(client, engine, shots_dir, output, insight_site=None):
    if insight_site:
        sys.path.append(str(insight_site))
    # 같은 seed=0 분할·133장·판정 문턱과 A/H 결과를 원본 스크립트 자체로 재현해요.
    stdout = StringIO()
    with redirect_stdout(stdout):
        old = runpy.run_path(str(OLD / "measure_enroll.py"))
    baseline = [json.loads(line.removeprefix("[TEST] ")) for line in stdout.getvalue().splitlines()]
    assert baseline[1]["scene_hit"] == 159 and baseline[8]["scene_hit"] == 164
    manifest = json.loads((old["FIXTURE_DIR"] / "manifest.json").read_text())
    child_ids = {c["key"]: c["child_id"] for c in manifest["children"]}
    gallery, reports, digest = {}, [], sha256()
    blank = BytesIO()
    Image.new("RGB", (480, 480)).save(blank, "JPEG", quality=90)
    for key in old["keys"]:
        child = child_ids[key]
        with engine.begin() as conn:
            assert conn.scalar(text("SELECT EXISTS(SELECT 1 FROM children WHERE id=:id)"), {"id": child})
            conn.execute(text("INSERT INTO child_guardians(org_id,child_id,user_id,relation) VALUES (:org,:child,:user,'mother') ON CONFLICT DO NOTHING"),
                         {"org": seed.ORG, "child": child, "user": seed.PARENT})
            conn.execute(text("DELETE FROM face_gallery WHERE child_id=:id"), {"id": child})
            conn.execute(text("INSERT INTO face_gallery(org_id,child_id,source,embedding) VALUES (:org,:child,:source,:emb)"),
                         [{"org": seed.ORG, "child": child, "source": s, "emb": pack(e)} for s, e in zip(("profile", "side"), old["refs"][key])])
        rows = old["shots"][key]["shots"]
        slots, images = [], []
        for row in rows:
            data = (Path(shots_dir) / key / row["file"]).read_bytes()
            digest.update(key.encode() + row["file"].encode() + sha256(data).digest())
            slot = row["slot"].replace(":0", "-small").replace(":1", "-large")
            slots.append(slot_metadata(slot))
            images.append(data)
        # 예전 영상은 30칸을 다 채우지 못했어요. 빠진 칸은 얼굴 없는 JPEG로 표시해요.
        # 얼굴 복제·다른 장면 추가 없이 기존 검출 표본을 그대로 유지해요.
        for slot in [f"{i}-{size}" for i in range(12) for size in ("small", "large")]:
            if slot not in {s["slot"] for s in slots}:
                slots.append(slot_metadata(slot))
                images.append(blank.getvalue())
        assert len(images) == 30
        url = f"/api/v1/children/{child}/face-enrollment"
        headers = {"Authorization": "Bearer " + issue_token(backend.users.get_user(seed.PARENT))}
        response = client.post(url, headers=headers, data={"slots": json.dumps(slots)},
                               files=[("files", (f"[TEST]-private-{i}.jpg", b, "image/jpeg")) for i, b in enumerate(images)])
        assert response.status_code == 202, response.text
        state = client.get(url, headers=headers).json()
        assert state["status"] in ("ready", "failed")
        with engine.connect() as conn:
            current = conn.execute(text("SELECT source,embedding FROM face_gallery WHERE child_id=:id"), {"id": child}).all()
            details = conn.scalars(text("SELECT detail FROM events WHERE detail->>'feature'='face_enrollment' ORDER BY id")).all()
        assert len([r for r in current if r.source == "enrollment"]) == (5 if state["status"] == "ready" else 0)
        assert any(d["child_id"] == child and d["status"] == state["status"] and d["used"] == state["used"] for d in details)
        assert "[TEST]-private" not in json.dumps(details) and "embedding" not in json.dumps(details)
        assert "base64" not in json.dumps(details) and "data:image" not in json.dumps(details)
        assert not any(d.get("reason") == "detector_error" for d in details)
        gallery[key] = [unpack(row.embedding) for row in current]
        reason = next(d.get("reason") for d in reversed(details) if d["child_id"] == child)
        reports.append({"key": key, "original_shots": len(rows), "status": state["status"], "used": state["used"], "gallery": len(current), "reason": reason})
        print("[TEST]", json.dumps(reports[-1], ensure_ascii=False), flush=True)
    result = StringIO()
    with redirect_stdout(result):
        old["run"]("API 기준 2장 + 등록 API 저장분", gallery)
    summary = json.loads(result.getvalue().removeprefix("[TEST] "))
    artifact = {"runtime": {"backend": "insightface", "model": "buffalo_l", "provider": "CPUExecutionProvider", "det_size": [640, 640],
                            "packages": {p: importlib.metadata.version(p) for p in ("numpy", "insightface", "onnxruntime")}},
                "sample": {"children": 21, "test_photos": len(old["test"]), "split_seed": 0,
                           "original_metadata_sha256": sha256((OLD / "enroll_shots.json").read_bytes()).hexdigest(),
                           "registration_jpeg_sha256": digest.hexdigest()},
                "baseline": [baseline[1], baseline[8]], "api": summary, "registrations": reports}
    Path(output).write_text(json.dumps(artifact, ensure_ascii=False, indent=2) + "\n")
    print("[TEST]", json.dumps(summary, ensure_ascii=False), flush=True)
    return artifact
