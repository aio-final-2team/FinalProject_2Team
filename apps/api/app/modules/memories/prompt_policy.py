"""프롬프트에서만 접어요. 원문·최신 정정·분류된 돌봄·선호·규칙은 보존해요."""
from datetime import datetime, timedelta

from app.core.constants import MEMORY_DIALOGUE_MAX_CHARS
from app.core.schedule import KST

PRESERVE_KINDS = frozenset({'care_note', 'preference', 'rule'})
COMPACT_AFTER_DAYS = 30
SUMMARY_CHARS = 240
EXCERPT_CHARS = 60
RECENT_TURNS = 2


def summary(contents):
    # 모델 없이 원문의 앞부분을 순서대로 발췌해요. 생략 표시는 사실을 새로 만들지 않아요.
    parts = list(dict.fromkeys(' '.join(s.split())[:EXCERPT_CHARS] for s in contents))
    return '[이전 일반 대화 요약] ' + ' / '.join(parts)[:SUMMARY_CHARS] + ' …'


def dialogue(req, body):
    rows = req.get('_memory_dialogue', ())
    if (not rows or req['type'] not in ('inquiry', 'complaint') or req['risk_level'] != 'normal'
            or body != req['body']):
        return body
    cutoff = datetime.now(KST)-timedelta(days=COMPACT_AFTER_DAYS)
    old = [r for r in rows[:-RECENT_TURNS] if r['created_at'] < cutoff]
    if not old:
        return body
    ids = {r['id'] for r in old}
    recent = '\n'.join(r['body'] for r in rows if r['id'] not in ids)
    folded = summary(r['body'] for r in old)
    # M1 예산 안에서 최신 대화에 자리를 먼저 줘요.
    return folded[:max(0, MEMORY_DIALOGUE_MAX_CHARS-len(recent)-1)] + '\n' + recent


def tones(rows, enabled):
    if not enabled or any(r["kind"] in PRESERVE_KINDS for r in rows):
        return rows
    cutoff = datetime.now(KST)-timedelta(days=COMPACT_AFTER_DAYS)
    old = [r for r in rows[1:] if r['created_at'] < cutoff]
    ids = {r['id'] for r in old}
    kept = [dict(r) for r in rows if r['id'] not in ids]
    if old:
        if len(summary(r['content'] for r in old)) >= sum(len(r['content']) for r in old):
            return rows
        # ID는 원래 읽은 모든 행으로 기록하고, 접은 글은 프롬프트에만 써요.
        kept.append(dict(old[0], content=summary(r['content'] for r in old)))
    return kept
