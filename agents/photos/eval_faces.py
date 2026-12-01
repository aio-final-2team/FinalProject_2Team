"""가상 사진 고정값으로 확인 얼굴 0·1·2·4장의 운영점을 다시 재요."""

import json
import random

from agents.photos.decide import decide
from agents.photos.faces import FIXTURE_DIR, fixture_faces


def evaluate():
    manifest = json.loads((FIXTURE_DIR / "manifest.json").read_text())
    keys = [child["key"] for child in manifest["children"]]
    photos = {photo["file"]: photo for photo in manifest["photos"]}
    faces = {file: fixture_faces((FIXTURE_DIR / file).read_bytes()) for file in photos}
    randomizer, train = random.Random(0), {}
    for key in keys:
        solos = [file for file, photo in photos.items() if photo["kind"] == "solo"
                 and photo["children"][0]["key"] == key and len(faces[file]) == 1]
        train[key] = randomizer.sample(solos, min(4, len(solos)))
    held_out = {file for rows in train.values() for file in rows}
    test = [file for file, photo in photos.items()
            if photo["kind"] in ("solo", "small_group", "group", "blurry", "unknown_kids", "no_face")
            and file not in held_out and photo.get("from") not in held_out]
    refs = {key: [max(faces[file], key=lambda f: (f.box[2] - f.box[0]) * (f.box[3] - f.box[1])).emb
                  for file in (f"faces/{key}_front.jpg", f"faces/{key}_side.jpg") if faces[file]] for key in keys}
    results = []
    for count in (0, 1, 2, 4):
        gallery = {key: refs[key] + [faces[file][0].emb for file in train[key][:count]] for key in keys}
        totals = {name: 0 for name in ("scene_hit", "scene_total", "blur_hit", "blur_total", "wrong", "tags", "unknown_tags")}
        for file in test:
            photo = photos[file]
            truth = {child["key"] for child in photo["children"]}
            tags = {row["child_id"] for row in decide(faces[file], "evaluation", gallery, keys, keys)
                    if row["decision"] == "auto"}
            group = "scene" if photo["kind"] in ("solo", "small_group", "group") else "blur"
            if photo["kind"] in ("solo", "small_group", "group", "blurry"):
                totals[f"{group}_hit"] += len(tags & truth)
                totals[f"{group}_total"] += len(truth)
            totals["wrong"] += len(tags - truth)
            totals["tags"] += len(tags)
            totals["unknown_tags"] += len(tags) if photo["kind"] == "unknown_kids" else 0
        results.append({"confirmed_per_child": count, "test_photos": len(test), **totals,
                        "scene_recall": totals["scene_hit"] / totals["scene_total"],
                        "blur_recall": totals["blur_hit"] / totals["blur_total"],
                        "wrong_rate": totals["wrong"] / totals["tags"] if totals["tags"] else 0})
    return results


def evaluate_unknown_faces():
    """기준 얼굴만 있는 작은 원에서 명단 밖 얼굴이 자동으로 붙는지 재요."""
    manifest = json.loads((FIXTURE_DIR / "manifest.json").read_text())
    keys = [child["key"] for child in manifest["children"]]
    unknown = [fixture_faces((FIXTURE_DIR / photo["file"]).read_bytes())
               for photo in manifest["photos"] if photo["kind"] == "unknown_kids"]
    refs = {}
    for key in keys[:8]:
        detected = [fixture_faces((FIXTURE_DIR / f"faces/{key}_{side}.jpg").read_bytes())
                    for side in ("front", "side")]
        refs[key] = [max(rows, key=lambda f: (f.box[2] - f.box[0]) * (f.box[3] - f.box[1])).emb
                     for rows in detected if rows]
    results = []
    for count in (2, 3, 5, 8):
        gallery = {key: refs[key] for key in keys[:count]}
        auto = sum(row["decision"] == "auto" for photo in unknown
                   for row in decide(photo, "unknown-evaluation", gallery, keys[:count], keys[:count]))
        results.append({"org_children": count, "unknown_faces": sum(map(len, unknown)), "auto_tags": auto})
    return results


if __name__ == "__main__":
    print(json.dumps(evaluate(), ensure_ascii=False, indent=2))
