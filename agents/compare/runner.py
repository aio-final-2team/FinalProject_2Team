"""케이스 한 건마다 DB를 복원해 사건 순서대로 실행하고, 사람 확인은 입력으로만 기록해요."""

from datetime import datetime
from time import perf_counter

from sqlalchemy import text

from agents.compare.registry import Scope
from agents.compare.supervisor import Event, supervise
from app.mock import seed
from app.core.pii_fields import pii_text, pii_json
import json
from app.modules.documents.parsing import parse_document


def _notice(engine, fixtures, delayed):
    """통신문 복사본의 행사 날짜만 바꿔요. 확인 시 원문으로 되돌려요."""
    path = fixtures.ROOT / "data/fixtures/kg-demo-01/notice/NT-2026-36.md"
    source = parse_document(path.read_text(encoding="utf-8"))
    changed = []
    with engine.begin() as conn:
        for chunk in source.chunks:
            original = chunk.content
            shifted = original.replace("2026-12-10(목)", "2026-12-11(금)")
            shifted = shifted.replace("12/10(목)", "12/11(금)").replace("12/10 급식", "12/11 급식")
            before, after = (original, shifted) if delayed else (shifted, original)
            candidates = conn.execute(pii_text("""
                SELECT c.id,c.content FROM document_chunks c JOIN documents d ON (d.id,d.org_id)=(c.document_id,c.org_id)
                WHERE d.org_id=:org AND d.content_sha256=:sha AND d.doc_type='notice' AND c.chunk_index=:idx
                FOR UPDATE OF c
            """, reads=('document_chunks.content',)), dict(org=seed.ORG, sha=source.content_sha256, idx=chunk.index))
            row, = [c.id for c in candidates if c.content == before]
            conn.execute(pii_text('UPDATE document_chunks SET content=:after,pii_search_restore=NULL WHERE id=:id',
                                  writes={'after': 'document_chunks.content'}), dict(id=row, after=after))
            changed.append(row)
    return {"document": source.meta.id, "chunks": changed, "date": "2026-12-11" if delayed else "2026-12-10"}


def _recital_notice(engine, action):
    """같은 통신문의 선물 마감일은 그대로 두고 행사 표기 한 곳만 바꿔요."""
    before, after = "재롱잔치는 12/18(금)", "재롱잔치는 12/17(목)"
    if action == "recital_confirm":
        before, after = after, before
    elif action == "weekday_error":
        before, after = "크리스마스 행사는 12/23(수)", "크리스마스 행사는 12/23(목)"
    with engine.begin() as conn:
        content = conn.execute(pii_text("SELECT id,content FROM document_chunks WHERE org_id=:org AND id=30 FOR UPDATE",
                                        reads=('document_chunks.content',)), dict(org=seed.ORG)).one()
        if before not in content.content:
            raise ValueError('변경할 행사 표기가 없어요')
        chunk = content.id
        conn.execute(pii_text('UPDATE document_chunks SET content=:content,pii_search_restore=NULL WHERE id=:id',
                              writes={'content': 'document_chunks.content'}),
                     dict(id=chunk, content=content.content.replace(before, after)))
        if action == "pending_correction":
            # 같은 행사 문의에 이미 연결된 미결 회신을 정정 검토 중인 상태로 재현해요.
            conn.execute(pii_json("""
                UPDATE cards SET draft=CAST(:draft AS jsonb)
                WHERE org_id=:org AND id='bd3521c2-dd34-53b4-8210-3ccc9fe11524'
                  AND kind='reply_draft' AND status='pending' RETURNING id
            """, writes={'draft': 'cards.draft'}), dict(org=seed.ORG, draft=json.dumps(dict(purpose='correction',
                text='재롱잔치 12/17과 12/18 불일치, 원장 확인 후 정정 예정')))).scalar_one()
    return {"document": "NT-2026-34", "chunks": [chunk], "before": before, "after": after}


def _scope(fixtures, item, at):
    args = dict(item.get("scope", {}))
    args.setdefault("org_id", str(seed.ORG))
    args.setdefault("classroom_id", str(seed.CLASS_STAR))
    args.setdefault("teacher_id", str(seed.TEACHER))
    if item.get("request_types") and not (args.get("child_id") and args.get("guardian_id")):
        raise ValueError("보호자와 아이가 필요해요")
    if item.get("transcript"):
        if args.get("guardian_id") or not args.get("child_id"):
            raise ValueError("상담 대본은 담임 전용이에요")
        args["transcript"] = fixtures.transcripts()[item["transcript"]]
    return Scope(now=fixtures.clock(at).now(fixtures.KST), fixtures=fixtures, **args)


def _step(engine, fixtures, design, item, history, factory, fail_tool):
    at = datetime.fromisoformat(item["at"]) if "at" in item else fixtures.START
    scope = _scope(fixtures, item, at)
    info = {"event_id": item["id"], "at": scope.now.isoformat(), "body": item["body"]}
    action = item.get("action")
    if action in ("notice_shift", "director_confirm"):
        info["notice"] = _notice(engine, fixtures, action == "notice_shift")
        if action == "director_confirm":
            return dict(info, human=action)
    elif action in ("recital_shift", "recital_confirm", "weekday_error", "pending_correction"):
        info["notice"] = _recital_notice(engine, action)
        if action == "recital_confirm":
            return dict(info, human=action)
    elif action == "face_withdrawn":
        # 얼굴 판정이 끝난 뒤 보호자가 동의를 철회한 상황을 복원 DB 안에서만 만들어요.
        with engine.begin() as conn:
            conn.execute(text("""
                DELETE FROM user_consents WHERE org_id=:org AND user_id=:parent
                  AND item='child_face' RETURNING id
            """), dict(org=seed.ORG, parent=seed.demo_id("4503"))).scalar_one()
        info["action"] = action
    elif action == "teacher_confirm":
        slots = [s for step in history for c in step.get("cards", []) if c["kind"] == "consult_slots"
                 and c["child_id"] == scope.child_id and c["classroom_id"] == scope.classroom_id
                 for s in c["draft"]["slots"] if datetime.fromisoformat(s["start"]) > at]
        return dict(info, human=action, selected=slots[0] if slots else None)
    elif action:
        raise ValueError("등록되지 않은 사건이에요")
    event = Event(item["id"], item["body"], tuple(item.get("request_types", ())),
                  tuple(item.get("triggers", ())), item.get("version", 1))
    return info | supervise(design, event, scope, engine, factory, fail_tool=fail_tool)


def _totals(steps):
    totals = {name: sum(len(step.get(name, ())) for step in steps)
              for name in ("cards", "holds", "reports", "handoffs", "escalations", "calls", "tools", "failures", "fallbacks")}
    usages = [c["usage"] for s in steps for c in s.get("calls", []) if c["usage"]]
    totals["missing_usage"] = totals["calls"] - len(usages)
    totals["max_prompt_tokens"] = max((u["prompt_tokens"] for u in usages), default=None)
    for key in ("prompt_tokens", "completion_tokens", "cached_tokens", "total_tokens"):
        totals[key] = sum(u[key] for u in usages) if usages else None
    return totals


def run_case(design, case, *, fixtures, model_factory):
    """한 사건의 실패도 보존해요. DB 복원·폐기 시간은 사건 처리 시간에서 빼요."""
    steps = []
    seconds = None
    try:
        with fixtures.restore() as engine:
            start = perf_counter()
            for item in case["event"]:
                try:
                    step = _step(engine, fixtures, design, item, steps, model_factory, case.get("fail_tool"))
                except Exception as exc:
                    step = {"event_id": item["id"], "failures": [type(exc).__name__], "error": "event"}
                steps.append(step)
            seconds = round(perf_counter() - start, 6)
    except Exception as exc:
        steps.append({"error": "case", "failures": [type(exc).__name__]})
    return {"case_id": case["id"], "steps": steps, "seconds": seconds, "totals": _totals(steps)}
