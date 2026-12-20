"""같은 암호문을 두 번 반환한 SQL 셀·NULL·행 도우미를 중복 없이 세요."""

import asyncio
from types import SimpleNamespace

from app.core import field_crypto as crypto, pii_fields as pii
from tools import pii_perf


def test_sql_cells_count_repeated_values_and_null_alongside_read_row():
    import fastapi.routing as routing

    token = crypto.encrypt('[TEST] 본문', field='requests.body')
    codec = pii._PiiText('requests.body')
    user = pii.write_row({'display_name': '[TEST] 교사'}, 'users')

    class Client:
        def get(self, path, headers):
            def endpoint():
                pii.read_row(user, 'users')
                for value in (token, token, None):
                    codec.process_result_value(value, None)
            asyncio.run(routing.run_in_threadpool(endpoint))
            return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {'items': [1]}, content=b'[TEST]')

    result = pii_perf.row_inventory(Client(), {'sample': '/sample'}, {})['sample']
    assert result['calls'] == {'decrypt': 4, 'decrypt_nonnull': 3}
    assert sum(len(g['rows']) for g in result['groups']) == 4
    cells = [g for g in result['groups'] if g['aliases'] == {'value': 'requests.body'}]
    assert sorted(len(g['rows']) for g in cells) == [1, 2]
    assert sum(r[k] is not None for g in result['groups'] for r in g['rows'] for k in g['fields']) == 3
