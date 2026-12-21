"""실제 notes/inbox SQL 셀을 누락 없이 준비·계측하되 성능 수치는 재측정하지 않아요."""

from datetime import date
import json

from app.core.auth import issue_token
from app.core.users import get_user
from app.mock import seed
from db.seeds.history import seed_notes
from db.seeds.performance import seed_inquiry_cards
from tools import pii_perf


def test_sql_cells_match_decrypt_calls_in_notes_and_inbox(db_client, seeded_db, monkeypatch, tmp_path):
    with seeded_db.begin() as conn:
        seed_notes(conn, [date(2026, 12, 15)])
        seed_inquiry_cards(conn, seed.TEACHER)
    headers = {'Authorization': 'Bearer ' + issue_token(get_user(seed.TEACHER))}
    endpoints = {'notes': f'/daily-notes?date=2026-12-15&classroom_id={seed.CLASS_STAR}&size=100',
                 'inbox': '/cards?size=100'}
    inventory = pii_perf.row_inventory(db_client, endpoints, headers)
    for name, item in inventory.items():
        assert item['items']
        if name == 'inbox':
            assert any(g['source'][2] == 'process_result_value' for g in item['groups'])
        assert sum(row[key] is not None for g in item['groups'] for row in g['rows']
                   for key in g['fields']) == item['calls']['decrypt_nonnull']
    # 기존 HTTP 대조 형식만 재현해요. 시간은 합성값이고 p95를 재지 않아요.
    current = {name: {key: item[key] for key in ('items', 'response_sha256')} | {'p95_ms': 1}
               for name, item in inventory.items()}
    source = tmp_path / 'synthetic_http.json'
    source.write_text(json.dumps({'rounds': [{'current': current, 'baseline': current,
                                             'change_percent': dict.fromkeys(current, 0)}] * 3}))
    monkeypatch.setattr(pii_perf, 'primitive_costs', lambda **kwargs: {})

    def verify(operation, rows, **kwargs):
        for row in rows:
            operation(row)
        return {'median_us_per_row': 0, 'rounds_us_per_row': []}

    monkeypatch.setattr(pii_perf, 'operation_cost', verify)
    result = pii_perf.screen_costs(db_client, endpoints, headers, source)
    assert result['micro_db_queries'] == 0
    for screen in result['screens'].values():
        assert screen['nonnull_cells'] == screen['calls']['decrypt_nonnull']
