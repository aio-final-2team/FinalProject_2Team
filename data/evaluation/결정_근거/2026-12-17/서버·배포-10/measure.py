"""[TEST] 공용 시험 DB에서 실제 알림 발송 함수에 복구 시각을 주입해요."""
import inspect
import json
import os
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median

from sqlalchemy import text

from app.core.schedule import KST, deliver_after
from app.mock import seed
from app.modules.notifications import delivery


def test_notification_retry_comparison(seeded_db, monkeypatch):
    start = datetime(2026, 12, 17, 10, tzinfo=KST)
    actual = delivery._deliver
    source = inspect.getsource(delivery.deliver_pending)
    old = "RETRY_SECONDS * 2 ** (attempts-1)"
    assert source.count(old) == 1
    namespace = dict(vars(delivery))
    exec(source.replace(old, "RETRY_SECONDS"), namespace)
    fixed = namespace["deliver_pending"]
    runs = []
    for mode, run in (("fixed", fixed), ("increasing", delivery.deliver_pending)):
        for outage in (30, 90, 180):
            for repeat in range(1, 11):
                with seeded_db.begin() as connection:
                    nid = connection.scalar(text("""
                        INSERT INTO notifications(org_id,recipient_id,kind,title,dedupe_key,
                          deliver_after,next_attempt_at,status)
                        VALUES (:org,:user,'new_card','[TEST] 가상 장애',:key,:now,:now,'pending')
                        RETURNING id
                    """), dict(org=seed.ORG, user=seed.PARENT, now=start,
                               key=f"[TEST] {mode}-{outage}-{repeat}"))

                def injected(connection, row, now):
                    if now < start + timedelta(seconds=outage):
                        raise RuntimeError("[TEST] simulated outage")
                    actual(connection, row, now)

                trajectory = []
                now = start
                with monkeypatch.context() as patch:
                    patch.setattr(delivery, "_deliver", injected)
                    if mode == "fixed":
                        patch.setitem(namespace, "_deliver", injected)
                    for _ in range(delivery.MAX_ATTEMPTS):
                        run(now)
                        with seeded_db.connect() as connection:
                            row = dict(connection.execute(text(
                                "SELECT status,attempts,sent_at,next_attempt_at,last_error "
                                "FROM notifications WHERE id=:id"), {"id": nid}).mappings().one())
                        trajectory.append(dict(elapsed_seconds=int((now-start).total_seconds()), **row))
                        if row["status"] != "pending":
                            break
                        now = row["next_attempt_at"]
                assert row["status"] in ("sent", "failed")
                assert row["attempts"] == len(trajectory) <= 3
                runs.append(dict(mode=mode, outage_seconds=outage, repeat=repeat,
                                 success=row["status"] == "sent", attempts=row["attempts"],
                                 terminal_seconds=int((now-start).total_seconds()), trajectory=trajectory))
    summaries = []
    for mode in ("fixed", "increasing"):
        for outage in (30, 90, 180):
            part = [r for r in runs if r["mode"] == mode and r["outage_seconds"] == outage]
            successes = [r["terminal_seconds"] for r in part if r["success"]]
            summaries.append(dict(mode=mode, outage_seconds=outage, runs=len(part),
                                  success=sum(r["success"] for r in part),
                                  failed=sum(not r["success"] for r in part),
                                  median_success_seconds=median(successes) if successes else "해당 없음",
                                  median_terminal_seconds=median(r["terminal_seconds"] for r in part)))
    assert [r["success"] for r in summaries] == [10, 10, 0, 10, 10, 10]

    boundary = []
    thursday = datetime(2026, 12, 17, tzinfo=KST)
    friday = thursday + timedelta(days=1)
    monday = thursday + timedelta(days=4)
    trials = [
        ("근무 전", thursday.replace(hour=8, minute=59), {}, thursday.replace(hour=9)),
        ("출근 시각", thursday.replace(hour=9), {}, thursday.replace(hour=9)),
        ("퇴근 직전", thursday.replace(hour=17, minute=59), {}, thursday.replace(hour=17, minute=59)),
        ("퇴근 시각", thursday.replace(hour=18), {}, (thursday+timedelta(days=1)).replace(hour=9)),
        ("금요일 퇴근", friday.replace(hour=18), {}, monday.replace(hour=9)),
        ("보호자", friday.replace(hour=23), {"role": "parent"}, friday.replace(hour=23)),
        ("귀가", friday.replace(hour=23), {"request_type": "pickup"}, friday.replace(hour=23)),
        ("긴급 아이 안전", friday.replace(hour=23), {"risk_level": "urgent", "risk_category": "child_safety"}, friday.replace(hour=23)),
        ("그 밖의 긴급 분류", friday.replace(hour=23), {"risk_level": "urgent", "risk_category": "staff_attack"}, monday.replace(hour=9)),
        ("개인 방해금지 해제", friday.replace(hour=23), {"user_id": seed.TEACHER,
          "lookup": lambda *args, **kw: {"quiet_start": "22:00", "quiet_end": "07:00"}}, monday.replace(hour=7)),
    ]
    for label, when, kwargs, expected in trials:
        got = deliver_after(when, **dict({"role": "teacher"}, **kwargs))
        assert got == expected, label
        boundary.append(dict(case=label, created_at=when, deliver_after=got))
    result = dict(commit="ad2958df", max_attempts=delivery.MAX_ATTEMPTS,
                  retry_base_seconds=delivery.RETRY_SECONDS, polling="정확한 재시도 시각",
                  summary=summaries, runs=runs, boundaries=boundary,
                  limits=["가상 장애와 동일 조건 10회 반복", "앱 내부 발송 상태만 확인",
                          "외부 전송·실제 장애 분포·대기열 지연은 측정하지 않음"])
    target = Path(os.environ["P2_5_EVIDENCE"])
    (target/"results.json").write_text(json.dumps(result, ensure_ascii=False, indent=2, default=str)+"\n")
    print("[TEST] retry scenarios:", len(runs), "boundary cases:", len(boundary), summaries)
