"""사진 담당의 사진별 검토안과 사건별 점검 요약이에요."""

from sqlalchemy import text


def _review_line(number, photo, ambiguous):
    reasons = []
    if photo["status"] == "blurry":
        reasons.append("흐림")
    if photo["consent_missing"]:
        reasons.append("공개 동의 없음")
    if ambiguous:
        reasons.append("얼굴 인식 불확실")
    if not photo["faces"]:
        reasons.append("얼굴 감지 안 됨")
    elif any(face["decision"] == "unknown" for face in photo["faces"]):
        reasons.append("확인되지 않은 얼굴")
    if photo["status"] == "published":
        reasons.append("게시 중")
        if photo["consent_missing"]:
            verdict = "즉시 공개 중단을 검토해 주세요"
        else:
            verdict = "얼굴·공개 동의 확인됨" if photo["publishable"] else "공개 유지 여부를 확인해 주세요"
    elif photo["consent_missing"]:
        verdict = "동의 확인까지 공개 보류"
    elif photo["publishable"]:
        verdict = "얼굴·공개 동의 확인됨, 공개 가능 후보"
    else:
        verdict = "공개 전 교사 확인 필요"
    return f"사진 {number} — " + ", ".join([*reasons, verdict])


def review(box, results, *, photo_consent):
    """Toolbox의 photo_results에서 공통 holds.photo_consent를 받아요. 알림장 조회는 읽기만 해요."""
    if box.job != "photo":
        return results

    stop = photo_consent(results)
    # 한 장에 불확실한 얼굴이 여럿이어도 사진 한 장으로 세요. 흐림과 공개 동의 없음은 함께 표시할 수 있어요.
    ambiguous = [any(f["decision"] == "ambiguous" for f in p["faces"]) for p in results]
    results = [dict(p, needs_info=_review_line(i, p, flag))
               for i, (p, flag) in enumerate(zip(results, ambiguous), 1)]
    summary = dict(org=box.s.org_id, room=box.s.classroom_id, status="held" if stop and stop.hold else "done",
                   missing=sum(p["consent_missing"] for p in results),
                   blurry=sum(p["status"] == "blurry" for p in results), ambiguous=sum(ambiguous),
                   publishable=sum(p["publishable"] for p in results))
    bus = box.dispatch
    with box.engine.begin() as conn:
        # photo_status도 같은 결과를 읽으므로 사건·회차마다 보류와 보고를 한 번만 남겨요.
        inserted = conn.scalar(text("""
            INSERT INTO design_a.photo_jobs
                (event_id, version, org_id, classroom_id, consent_missing, blurry, ambiguous, publishable, status)
            VALUES (:event, :version, :org, :room, :missing, :blurry, :ambiguous, :publishable, :status)
            ON CONFLICT (event_id, version) DO NOTHING RETURNING true
        """), bus.key | summary)
    if not inserted:
        return results

    if stop and stop.hold:
        bus.hold(box.job, box.trace, stop.reason, [str(pid) for pid in stop.evidence])
    if stop and stop.escalate:
        bus.report(box.job, box.trace, stop.reason, "human")

    draft = {"text": "\n".join(p["needs_info"] for p in results) or "검토할 사진이 없어요. 등록 내역을 확인해 주세요.",
             "evidence_ids": [str(p["id"]) for p in results]}
    bus.card(box.job, box.trace, box.s, "needs_info", draft)
    return results
