"""[TEST] 공용 시험 DB 래퍼에서 기존 측정 입력을 다시 실행해요."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from sqlalchemy import text
from tests.conftest import db_engine

HERE=Path(__file__).resolve().parent

def test_reproduce(db_engine):
    source=(HERE/'measure.py').read_text()
    namespace={}
    if HERE.name=='기억-16':
        assert db_engine.url.host=='127.0.0.1' and db_engine.url.port!=5432
        with db_engine.connect() as conn:
            assert not conn.scalar(text("SELECT count(*) FROM pg_tables WHERE schemaname='public'"))
        assert source.count('engine = fresh()')==1
        source=source.replace('engine = fresh()',
            'engine = conftest.seeded_db.__wrapped__(WRAPPED_ENGINE, conftest.alembic_config.__wrapped__(WRAPPED_ENGINE))')
        namespace['WRAPPED_ENGINE']=db_engine
    with TemporaryDirectory() as folder:
        namespace['__file__']=str(Path(folder)/'measure.py')
        exec(compile(source,str(HERE/'measure.py'),'exec'),namespace)
        result=json.loads((Path(folder)/'results.json').read_text())
    original=json.loads((HERE/'results.json').read_text())
    assert result['summary']==original['summary']
    assert result['cases']==original['cases']
    (HERE/'remeasure_results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print('[TEST]',HERE.name,'original_matches_rerun=true')
