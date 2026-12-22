"""가상 사진과 고정값으로 판정 선·원별 재학습·실측 수치를 확인해요."""

from io import BytesIO
import json
import sys
from types import ModuleType, SimpleNamespace

import numpy as np
from PIL import Image, ImageOps
import pytest

from agents.photos import decide, faces, org_model, quality
from agents.photos.eval_faces import evaluate, evaluate_unknown_faces


def test_can_send_to_ai_requires_all_faces_to_be_identified_and_consented():
    from app.core.class_photos import can_send_to_ai

    faces = [{"child_id": 1}, {"child_id": 2}]
    roster = dict(classroom_children={1, 2}, gallery_children={1, 2}, face_consented={1, 2})
    assert not can_send_to_ai([], {1, 2}, **roster)
    assert can_send_to_ai([], {1, 2}, no_children_confirmed=True, **roster)
    assert can_send_to_ai(faces, {1, 2}, **roster)
    assert not can_send_to_ai(faces, {1}, **roster)
    assert not can_send_to_ai([*faces, {"child_id": None}], {1, 2}, **roster)


def image_bytes(image):
    output = BytesIO()
    image.save(output, "PNG")
    return output.getvalue()


def test_fixture_uses_image_bytes_and_off_skips_detection(monkeypatch):
    monkeypatch.delenv("PHOTO_AI_BACKEND", raising=False)
    data = (faces.FIXTURE_DIR / "faces/C4-01_front.jpg").read_bytes()
    detected = faces.detect(data)
    assert len(detected) == 1 and detected[0].det >= 0.6
    assert detected[0].emb.shape == (512,)
    assert np.linalg.norm(detected[0].emb) == pytest.approx(1, abs=0.001)
    assert faces.detect(image_bytes(Image.new("RGB", (16, 16)))) == []
    monkeypatch.setenv("PHOTO_AI_BACKEND", "off")
    monkeypatch.setattr(faces, "fixture_photos", lambda: pytest.fail("[TEST] off에서 고정값을 읽었어요."))
    assert faces.detect(data) == []


def test_insightface_is_lazy_cpu_and_filters_detection_score(tmp_path, monkeypatch):
    monkeypatch.setenv("PHOTO_AI_BACKEND", "insightface")
    monkeypatch.setenv("PHOTO_MODEL_DIR", str(tmp_path))
    data = image_bytes(Image.new("RGB", (16, 16), (10, 20, 30)))
    with pytest.raises(RuntimeError, match="모델 두 파일"):
        faces.detect(data)
    folder = tmp_path / "models/buffalo_l"
    folder.mkdir(parents=True)
    for name in ("det_10g.onnx", "w600k_r50.onnx"):
        (folder / name).touch()
    calls = {}

    class FakeAnalysis:
        def __init__(self, **kwargs):
            calls["init"] = kwargs

        def prepare(self, **kwargs):
            calls["prepare"] = kwargs

        def get(self, image):
            assert image[0, 0].tolist() == [30, 20, 10]
            return [SimpleNamespace(bbox=np.array([1, 2, 9, 10]), det_score=score,
                                    normed_embedding=np.ones(512)) for score in (0.599, 0.6)]

    module = ModuleType("insightface.app")
    module.FaceAnalysis = FakeAnalysis
    monkeypatch.setitem(sys.modules, "insightface.app", module)
    detected = faces.detect(data)
    assert len(detected) == 1 and detected[0].det == 0.6
    assert detected[0].box == [1, 2, 9, 10]
    assert calls == {"init": {"name": "buffalo_l", "root": str(tmp_path),
                              "allowed_modules": ["detection", "recognition"],
                              "providers": ["CPUExecutionProvider"]},
                     "prepare": {"ctx_id": -1, "det_size": (640, 640)}}
    faces._load_model.cache_clear()
    monkeypatch.setenv("PHOTO_AI_BACKEND", "invalid")
    with pytest.raises(ValueError, match="PHOTO_AI_BACKEND"):
        faces.detect(data)


def test_insightface_sees_phone_photo_upright(tmp_path, monkeypatch):
    # 폰 사진은 픽셀은 누운 채 Orientation=6만 달고 와요. 화면이 보는 방향(세로)으로 세워서 찾아야 상자 좌표가 화면과 같아요
    monkeypatch.setenv("PHOTO_AI_BACKEND", "insightface")
    monkeypatch.setenv("PHOTO_MODEL_DIR", str(tmp_path))
    folder = tmp_path / "models/buffalo_l"
    folder.mkdir(parents=True)
    for name in ("det_10g.onnx", "w600k_r50.onnx"):
        (folder / name).touch()
    seen = {}

    class FakeAnalysis:
        def __init__(self, **kwargs):
            pass

        def prepare(self, **kwargs):
            pass

        def get(self, image):
            seen["shape"] = image.shape
            return []

    module = ModuleType("insightface.app")
    module.FaceAnalysis = FakeAnalysis
    monkeypatch.setitem(sys.modules, "insightface.app", module)
    exif = Image.Exif()
    exif[274] = 6
    output = BytesIO()
    Image.new("RGB", (60, 40)).save(output, "JPEG", exif=exif.tobytes())
    try:
        assert faces.detect(output.getvalue()) == []
    finally:
        faces._load_model.cache_clear()
    assert seen["shape"][:2] == (60, 40)


@pytest.mark.parametrize("kind", ["phone", "gray", "transparent"])
def test_insightface_gets_same_pixels_in_reversed_colour_order(monkeypatch, kind):
    # 색 순서만 뒤집혀야 해요. 한 픽셀이라도 다르면 얼굴 벡터와 판정 선이 달라져요.
    import cv2

    pixels = np.random.default_rng(7).integers(0, 256, (300, 400, 4), np.uint8)
    output, exif = BytesIO(), Image.Exif()
    if kind == "phone":
        exif[274] = 6
        Image.fromarray(pixels[:, :, :3]).save(output, "JPEG", exif=exif.tobytes())
    else:
        Image.fromarray(pixels[:, :, 0] if kind == "gray" else pixels).save(output, "PNG")
    seen = []
    monkeypatch.setenv("PHOTO_AI_BACKEND", "insightface")
    monkeypatch.setattr(faces, "_model", lambda path: SimpleNamespace(get=lambda image: seen.append(image) or []))
    before = cv2.getNumThreads()
    try:
        cv2.setNumThreads(4)
        assert faces.detect(output.getvalue()) == []
        assert cv2.getNumThreads() == 1  # 색 순서를 바꾸는 일이 다른 코어로 번지지 않아요.
    finally:
        cv2.setNumThreads(before)
    upright = ImageOps.exif_transpose(Image.open(BytesIO(output.getvalue()))).convert("RGB")
    assert seen[0].shape == ((400, 300, 3) if kind == "phone" else (300, 400, 3))
    assert np.array_equal(seen[0], np.asarray(upright)[:, :, ::-1])


@pytest.mark.parametrize("orientation", [None, 3, 6, 8])
def test_blur_and_faces_share_one_decoded_photo(monkeypatch, orientation):
    # 큰 사진을 두 번 풀지 않되, 흐림 점수와 얼굴 모델이 받는 픽셀은 따로 풀 때와 완전히 같아야 해요.
    from app.core import class_photos

    exif = Image.Exif()
    if orientation:
        exif[274] = orientation
    pixels, output = np.random.default_rng(3).integers(0, 256, (300, 400, 3), np.uint8), BytesIO()
    Image.fromarray(pixels).save(output, "JPEG", exif=exif.tobytes())
    seen, opened, open_image = [], [], Image.open
    monkeypatch.setenv("PHOTO_AI_BACKEND", "insightface")
    monkeypatch.setattr(faces, "_model", lambda path: SimpleNamespace(get=lambda image: seen.append(image) or []))
    score = quality.blur_score(output.getvalue())
    faces.detect(output.getvalue())
    monkeypatch.setattr(Image, "open", lambda source: opened.append(source) or open_image(source))
    assert class_photos.detect(output.getvalue()) == (score, [])
    assert len(opened) == 1 and np.array_equal(seen[0], seen[1])


@pytest.mark.parametrize("backend", ["fixture", "off"])
def test_other_backends_run_without_opencv(monkeypatch, backend):
    monkeypatch.setitem(sys.modules, "cv2", None)
    monkeypatch.setenv("PHOTO_AI_BACKEND", backend)
    assert faces.detect(image_bytes(Image.new("RGB", (16, 16)))) == []


def test_org_cache_drops_face_features_by_itself(monkeypatch):
    # forget은 부른 프로세스에서만 지워요. 다른 서버·일꾼에 남은 특징값도 정해진 시간이 지나면 없어져야 해요.
    timers = []

    class FakeTimer:
        def __init__(self, seconds, function, args):
            timers.append((seconds, function, args))

        def start(self):
            pass

    monkeypatch.setattr(org_model, "Timer", FakeTimer)
    a, b = np.eye(2, 512)
    org_model.get_model("test-org-expire", {"a": [a], "b": [b]})
    changed = org_model.get_model("test-org-expire", {"a": [b], "b": [a]})
    (seconds, old, old_args), (_, new, new_args) = timers
    assert seconds == 600
    old(*old_args)  # 앞서 배운 것의 시간이 다 돼도 새로 배운 것은 지우지 않아요.
    assert org_model._cache["test-org-expire"][1] is changed
    new(*new_args)
    assert "test-org-expire" not in org_model._cache
    # 시계가 특징값을 쥐고 있으면 forget 뒤에도 메모리에 남아요. 판을 가리키는 짧은 값만 들려요.
    assert all(isinstance(value, (str, bytes)) for value in new_args)


def test_org_cache_is_separate_and_relearns_after_gallery_changes():
    a, b = np.eye(2, 512)
    gallery = {"a": [a], "b": [b]}
    first = org_model.get_model("test-org-one", gallery)
    assert first.probabilities(a)["a"] > 0.99
    assert org_model.get_model("test-org-one", {"a": [a.copy()], "b": [b.copy()]}) is first
    other = org_model.get_model("test-org-two", {"a": [b], "b": [a]})
    assert other is not first and other.probabilities(a)["b"] > 0.99
    assert org_model.get_model("test-org-one", gallery) is first
    changed = org_model.get_model("test-org-one", {"a": [b], "b": [a]})
    assert changed is not first and changed.probabilities(a)["b"] > 0.99
    empty = org_model.get_model("test-org-one", {})
    assert empty.samples.size == 0 and empty.probabilities(a) == {}
    assert decide.decide([faces.Face([], 1, a)], "test-org-one", {}, ["a"], ["a"])[0]["decision"] == "unknown"


def test_decision_probability_and_cosine_boundaries(monkeypatch):
    face = faces.Face([0, 0, 10, 10], 1, np.ones(1))
    for probability, similarity, expected in ((0.4, 0.5, "auto"), (0.4, 0.4999, "ambiguous"),
                                               (0.399, 0.25, "ambiguous"),
                                               (0.399, 0.2499, "unknown")):
        model = SimpleNamespace(samples=np.array([[similarity]]),
                                probabilities=lambda emb: {"a": probability, "b": 0.234, "c": 0.2, "d": 0.566 - probability})
        monkeypatch.setattr(decide, "get_model", lambda *args: model)
        result = decide.decide([face], "org", {"a": [[similarity]]}, "abcd", "abcd")[0]
        assert result["decision"] == expected
        assert result["child_id"] == ("a" if expected == "auto" else None)
        assert result["candidates"] == ([] if expected == "unknown" else [
            {"child_id": "a", "percent": 40}, {"child_id": "b", "percent": 23}, {"child_id": "c", "percent": 20}])


def test_highest_probability_face_gets_child_once_and_keeps_face_order(monkeypatch):
    predictions = [{"a": 0.55, "b": 0.45}, {"a": 0.9, "b": 0.1}]
    model = SimpleNamespace(samples=np.eye(2), probabilities=lambda emb: predictions[int(emb[1])])
    monkeypatch.setattr(decide, "get_model", lambda *args: model)
    detected = [faces.Face([], 1, np.array([1 - i, i])) for i in (0, 1, 1)]
    result = decide.decide(detected, "org", {"a": np.eye(2), "b": np.eye(2)}, "ab", "ab")
    assert [row["face"] is face for row, face in zip(result, detected)] == [True] * 3
    assert [row["child_id"] for row in result] == ["b", "a", None]
    assert [row["decision"] for row in result] == ["auto", "auto", "ambiguous"]


def test_high_probability_requires_winning_child_gallery_cosine(monkeypatch):
    face = faces.Face([], 1, np.array([1.0, 0.0]))
    for similarity in (0.0, 0.4999):
        gallery = {"a": [[similarity, np.sqrt(1 - similarity ** 2)]], "b": [[1.0, 0.0]]}
        model = SimpleNamespace(samples=np.concatenate(list(gallery.values())),
                                probabilities=lambda emb: {"a": 0.99, "b": 0.01})
        monkeypatch.setattr(decide, "get_model", lambda *args: model)
        result = decide.decide([face], "org", gallery, "ab", "ab")[0]
        assert result["decision"] == "ambiguous" and result["child_id"] is None
        assert result["candidates"] == [{"child_id": "a", "percent": 99}, {"child_id": "b", "percent": 1}]


def test_small_org_unknown_faces_are_never_automatically_tagged():
    results = evaluate_unknown_faces()
    assert results == [{"org_children": count, "unknown_faces": 37, "auto_tags": 0} for count in (2, 3, 5, 8)]
    print("[TEST] " + json.dumps(results, ensure_ascii=False))


def test_classroom_and_consent_filter_candidates_without_raising_probability(monkeypatch):
    model = SimpleNamespace(samples=np.ones((1, 1)),
                            probabilities=lambda emb: {"other-class": 0.6, "no-consent": 0.3, "eligible": 0.1})
    monkeypatch.setattr(decide, "get_model", lambda *args: model)
    detected = [faces.Face([], 1, np.ones(1))]
    result = decide.decide(detected, "org", {}, ["no-consent", "eligible"], ["other-class", "eligible"])[0]
    assert result["decision"] == "ambiguous" and result["child_id"] is None
    assert result["candidates"] == [{"child_id": "eligible", "percent": 10}]
    assert decide.decide(detected, "org", {}, ["eligible"], [])[0]["decision"] == "unknown"



def test_classroom_share_counts_only_that_classroom_children(monkeypatch):
    """반이 둘인 원: 다른 반 아이들이 가져간 확률을 빼고 그 반 아이끼리 다시 나눠요."""
    model = SimpleNamespace(samples=np.ones((1, 1)),
                            probabilities=lambda emb: {"a": 0.35, "b": 0.1, "x": 0.3, "y": 0.25})
    monkeypatch.setattr(decide, "get_model", lambda *args: model)
    result = decide.decide([faces.Face([], 1, np.ones(1))], "org", {"a": [[1.0]], "b": [[1.0]]}, "ab", "abxy")[0]
    assert result["decision"] == "auto" and result["child_id"] == "a"
    assert result["candidates"] == [{"child_id": "a", "percent": 78}, {"child_id": "b", "percent": 22}]


def test_other_classroom_child_first_is_never_automatic(monkeypatch):
    """원 전체 1등이 다른 반 아이면(놀러 온 아이) 반 안 확률이 높아도 선생님 확인으로 남겨요."""
    model = SimpleNamespace(samples=np.ones((1, 1)),
                            probabilities=lambda emb: {"x": 0.5, "a": 0.45, "b": 0.05})
    monkeypatch.setattr(decide, "get_model", lambda *args: model)
    result = decide.decide([faces.Face([], 1, np.ones(1))], "org", {"a": [[1.0]], "b": [[1.0]]}, "ab", "abx")[0]
    assert result["decision"] == "ambiguous" and result["child_id"] is None
    assert result["candidates"] == [{"child_id": "a", "percent": 45}, {"child_id": "b", "percent": 5}]

def test_blur_matches_virtual_photo_calibration():
    manifest = json.loads((faces.FIXTURE_DIR / "manifest.json").read_text())
    sharp, blurry = [], []
    for photo in manifest["photos"]:
        if photo["kind"] in ("solo", "small_group", "group", "no_face", "unknown_kids", "class_wide", "blurry"):
            result = quality.is_blurry((faces.FIXTURE_DIR / photo["file"]).read_bytes())
            (blurry if photo["kind"] == "blurry" else sharp).append(result)
    assert (len(sharp), sum(sharp), len(blurry), blurry.count(False)) == (203, 1, 50, 7)


def test_similar_groups_use_64_bits_distance_six_and_transitive_grouping(monkeypatch):
    pixels = np.tile(np.arange(9, dtype=np.uint8) * 28, (8, 1))
    ascending, descending = [image_bytes(Image.fromarray(p)) for p in (pixels, pixels[:, ::-1])]
    assert quality.dhash(ascending) == (1 << 64) - 1 and quality.dhash(descending) == 0
    assert quality.similar_groups([ascending, ascending, descending]) == [[0, 1], [2]]
    monkeypatch.setattr(quality, "dhash", lambda value: value)
    assert quality.similar_groups([0, 127]) == [[0], [1]]  # 7비트 차이
    assert quality.similar_groups([0, 127, 63]) == [[0, 1, 2]]  # 6비트 이내인 사진이 이어 줘요.
    assert quality.similar_groups([]) == []


def test_evaluation_reproduces_all_four_measured_rows():
    results = evaluate()
    assert [row["confirmed_per_child"] for row in results] == [0, 1, 2, 4]
    for row, (scene, blur, wrong, tags) in zip(results, [(0.719, 0.151, 1, 168), (0.747, 0.208, 4, 180),
                                                       (0.774, 0.226, 1, 184), (0.855, 0.226, 1, 202)]):
        assert row["test_photos"] == 133
        assert abs(row["scene_recall"] - scene) <= 0.005
        assert abs(row["blur_recall"] - blur) <= 0.005
        assert row["wrong"] <= wrong and row["tags"] == tags
        assert row["unknown_tags"] == 0
    print("[TEST] " + json.dumps(results, ensure_ascii=False))


def test_fast_decode_gives_the_same_pixels_as_pillow():
    cv2 = pytest.importorskip("cv2")
    noise = np.random.default_rng(3).integers(0, 255, (31, 47, 3), dtype=np.uint8)
    picture = Image.fromarray(noise).resize((470, 310))
    for turn in range(1, 9):
        exif, output = Image.Exif(), BytesIO()
        exif[274] = turn
        picture.save(output, "JPEG", quality=88, exif=exif.tobytes())
        upright = ImageOps.exif_transpose(Image.open(BytesIO(output.getvalue()))).convert("RGB")
        photo = quality.Photo(output.getvalue())
        faces.decode(photo)
        assert (photo.pixels is not None) == (turn in (1, 3, 6, 8))
        if photo.pixels is not None:
            assert np.array_equal(photo.pixels, cv2.cvtColor(np.asarray(upright), cv2.COLOR_RGB2BGR))
        assert quality.blur_score(photo) == quality.blur_score(output.getvalue())
    # 끝이 잘린 사진은 반쯤 풀린 그림으로 정리하지 않고 전처럼 오류로 남겨요
    cut = quality.Photo(output.getvalue()[:-2000])
    faces.decode(cut)
    assert cut.pixels is None
    with pytest.raises(OSError):
        quality.blur_score(cut)



@pytest.mark.parametrize("size,turn,seen_shape,times", [
    ((2801, 1500), 1, (750, 1401, 3), 2), ((2801, 1500), 6, (1401, 750, 3), 2), ((1500, 2800), 8, (750, 1400, 3), 2),
    ((2560, 1500), 1, (1500, 2560, 3), 1)])
def test_big_photo_is_read_at_half_size_and_boxes_return_to_the_original(monkeypatch, size, turn, seen_shape, times):
    pytest.importorskip("cv2")
    from app.core import class_photos

    exif, output = Image.Exif(), BytesIO()
    exif[274] = turn
    Image.new("RGB", size, (90, 120, 150)).save(output, "JPEG", exif=exif.tobytes())
    seen = []
    found = [SimpleNamespace(bbox=np.array([10., 20., 110., 140.]), det_score=0.9, normed_embedding=np.zeros(512))]
    monkeypatch.setenv("PHOTO_AI_BACKEND", "insightface")
    monkeypatch.setattr(faces, "_model", lambda path: SimpleNamespace(get=lambda image: seen.append(image.shape) or found))
    _, [face] = class_photos.detect(output.getvalue())
    assert seen == [seen_shape] and face.box == [10 * times, 20 * times, 110 * times, 140 * times]
    # 기준 얼굴을 등록할 때와 값을 0으로 껐을 때는 원래 크기 그대로 읽어요
    enrolled = faces.detect(output.getvalue())
    monkeypatch.setattr(faces, "HALF_OVER", 0)
    for face in enrolled + class_photos.detect(output.getvalue())[1]:
        assert max(seen.pop()) == max(size) and face.box == [10, 20, 110, 140]


@pytest.mark.parametrize("half_over", [2560, 0])
def test_face_found_at_either_size_can_be_read_again(monkeypatch, half_over):
    # [TEST] 절반 크기에서만 찾힌 얼굴과 원래 크기에서만 찾힌 얼굴을 둘 다 나중에 아이로 정할 수 있어요.
    # PHOTO_HALF_OVER를 0으로 되돌린 뒤에도, 절반 크기로 정리해 둔 사진의 얼굴을 정할 수 있어요.
    pytest.importorskip("cv2")
    from app.core import class_photos

    output = BytesIO()
    Image.new("RGB", (2800, 1500), (90, 120, 150)).save(output, "JPEG")
    at = {1400: np.array([10., 10., 60., 60.]), 2800: np.array([900., 900., 1000., 1000.])}
    seen = []

    def get(image):
        seen.append(image.shape[1])
        return [SimpleNamespace(bbox=at[image.shape[1]], det_score=0.9, normed_embedding=np.full(512, image.shape[1]))]

    monkeypatch.setenv("PHOTO_AI_BACKEND", "insightface")
    monkeypatch.setattr(faces, "HALF_OVER", half_over)
    monkeypatch.setattr(faces, "_model", lambda path: SimpleNamespace(get=get))
    first, second = (1400, 2800) if half_over else (2800, 1400)
    boxes = {1400: [20, 20, 120, 120], 2800: [900, 900, 1000, 1000]}
    assert class_photos.face_embedding(output.getvalue(), boxes[first]) == class_photos.pack(np.full(512, first))
    assert seen == [first]  # 바로 찾으면 한 번만 봐요
    assert class_photos.face_embedding(output.getvalue(), boxes[second]) == class_photos.pack(np.full(512, second))
    assert class_photos.face_embedding(output.getvalue(), [2000, 100, 2100, 200]) is None
    assert seen == [first] + [first, second] * 2


def test_photos_sorted_together_learn_the_org_model_once(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from agents.photos import org_model

    learned, learn = [], org_model._learn
    monkeypatch.setattr(org_model, "_learn", lambda *args: learned.append(args[0]) or learn(*args))
    gallery = {"a": [np.eye(512)[0]], "b": [np.eye(512)[1]]}
    try:
        with ThreadPoolExecutor(4) as pool:
            models = list(pool.map(lambda _: org_model.get_model("한 번만", gallery), range(8)))
    finally:
        org_model.forget("한 번만")
    assert learned == ["한 번만"] and all(model is models[0] for model in models)
