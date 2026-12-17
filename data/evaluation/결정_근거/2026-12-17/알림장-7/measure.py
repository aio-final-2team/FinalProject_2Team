import inspect, json, time
from datetime import date
from pathlib import Path
from uuid import UUID
from app.core import note_activities as a
from app.core.errors import ApiError

# 제품 함수의 장수 조건만 메모리에서 바꿔 같은 입력을 비교해요.
source = inspect.getsource(a.cover_photo_ids)
assert source.count("len(ids) > 3") == 1
space = vars(a).copy()
exec(source.replace("len(ids) > 3", "len(ids) > 6"), space)
expanded = space["cover_photo_ids"]
org, room = UUID(int=1), UUID(int=2)
day = date(2026, 12, 17)
rows, summary = [], []
for trial in (1, 2):
    for i in range(30):
        ids = [UUID(int=100 + i * 6 + j) for j in range(6)]
        photos = [dict(id=k, org_id=org, classroom_id=room, taken_on=day, status="ready") for k in ids]
        needed = ids[i % 6]
        for n in (1, 3, 6):
            items = [
                a.ActivityItem(
                    title=f"활동 {j + 1}",
                    text=f"활동 {j + 1}에 참여했어요.",
                    confirmed=True,
                    sources=["teacher"],
                    photo_ids=[k],
                    cover_photo_id=k if j < n else None,
                )
                for j, k in enumerate(ids)
            ]
            for mode, check in (
                [("current", a.cover_photo_ids), ("expanded", expanded)]
                if n == 6
                else [("current", a.cover_photo_ids)]
            ):
                start = time.perf_counter_ns()
                try:
                    candidates = check(items)
                    a.validate_covers(candidates, photos, org, room, day)
                    shown = a.note_photos([x.model_dump(mode="json") for x in items], photos, org, room, day)
                    status = "ok"
                except ApiError as error:
                    assert (
                        error.status == 422
                        and n == 6
                        and mode == "current"
                        and error.code == "VALIDATION_FAILED"
                    )
                    status, shown = "rejected", []
                ns = time.perf_counter_ns() - start
                actual = [p["photo_id"] for p in shown]
                assert actual == (ids[:n] if status == "ok" else [])
                rows.append(
                    dict(
                        trial=trial,
                        case=i + 1,
                        count=n,
                        mode=mode,
                        required=i % 6 + 1,
                        status=status,
                        shown=len(shown),
                        positions=[ids.index(k) + 1 for k in actual],
                        missing=needed not in actual if status == "ok" else None,
                        ns=ns,
                    )
                )
    for n, mode in ((1, "current"), (3, "current"), (6, "current"), (6, "expanded")):
        batch = [r for r in rows if (r["trial"], r["count"], r["mode"]) == (trial, n, mode)]
        ok = [r for r in batch if r["status"] == "ok"]
        seen = sum(r["shown"] for r in ok)
        summary.append(
            dict(
                trial=trial,
                count=n,
                mode=mode,
                rejected=len(batch) - len(ok),
                missing=sum(r["missing"] for r in ok) if ok else None,
                shown=seen,
                simulated_seconds=[seen * k for k in (2, 5)] if ok else None,
                validation_seconds=sum(r["ns"] for r in batch) / 1e9,
            )
        )
Path(__file__).with_name("results.json").write_text(
    json.dumps(dict(commit="ad2958df", seconds_per_photo=[2, 5], summary=summary, rows=rows), indent=2) + "\n"
)
print("[TEST]", summary)
