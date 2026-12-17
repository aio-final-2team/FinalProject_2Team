"""두 설계가 공유하는 비교용 PG 템플릿, 고정 입력과 실측 모델."""

import argparse
import hashlib
import json
import os
import random
import secrets
import subprocess
import sys
import time
from collections import deque
from contextlib import ExitStack, contextmanager
from datetime import datetime, timedelta, timezone
from functools import cache
from pathlib import Path
from threading import Lock
from unittest.mock import patch

import psycopg
from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy import URL, create_engine, text

from agents import llm
from tools.eval_compare import seed_extra

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_FOLDER = ROOT / "data/evaluation/agent_compare/2026-12-16"
API = ROOT / "apps/api"
CONTAINER = "yccmp-pg-compare"
IMAGE = "pgvector/pgvector:pg16"
LABEL = "yccmp.compare"
TEMPLATE = "yccmp_seed"
MODEL = "gpt-6-luna"
KST = timezone(timedelta(hours=9))
START = datetime(2026, 12, 9, 14, tzinfo=KST)
_MIGRATION_LOCK = Lock()  # Alembic의 context는 같은 프로세스 안에서 공유돼요.


def configure():
    """평가 프로세스 시작 때 한 번, app 및 모델을 불러오기 전에 실행한다."""
    for role in ("DEFAULT", "SUPERVISOR", "DOCUMENT", "CHECKER", "GATHER", "MEMORY"):
        os.environ[f"LLM_MODEL_{role}"] = MODEL
    os.environ.update(DATA_BACKEND="db", JWT_SECRET=secrets.token_urlsafe(32), LANGSMITH_TRACING="false",
                      EMBEDDING_MODEL="BAAI/bge-m3", HF_HUB_OFFLINE="1", HF_HUB_DISABLE_PROGRESS_BARS="1",
                      PHOTO_AI_BACKEND="fixture", OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="2")
    for path in (str(API), os.getenv("YCCMP_EMBED_SITE")):
        if path and path not in sys.path:
            sys.path.append(path)


def clock(at=START):
    """케이스별 datetime 대역. 전역 시각이나 소요 시간 측정에는 영향을 주지 않는다."""
    if at.tzinfo is None:
        raise ValueError("시간대가 필요해요")

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return at.astimezone(tz) if tz else at.astimezone(KST).replace(tzinfo=None)

        @classmethod
        def today(cls):
            return cls.now()

    return Clock


def template_name(folder):
    folder = folder.resolve()
    if folder == DEFAULT_FOLDER:
        return TEMPLATE
    if folder == DEFAULT_FOLDER.with_name("2026-12-16-150"):
        return TEMPLATE + "_150"
    return TEMPLATE + "_" + hashlib.sha256(str(folder).encode()).hexdigest()[:16]


def rules(folder):
    path = folder / "rules.json"
    return json.loads(path.read_text()) if path.exists() else {"version": 1}


def transcripts(folder=DEFAULT_FOLDER):
    path = ROOT / "data/fixtures/kg-demo-01/consult_audio/scripts.json"
    scripts = {s["id"]: "\n".join(f"{role}: {line}" for role, line in s["lines"])
               for s in json.loads(path.read_text())}
    if folder != DEFAULT_FOLDER:
        seed_extra.add_transcripts(folder, scripts)
    return scripts


def forecast(day):
    """T52 시험용 하루 예보를 사건 날짜에 맞춘다."""
    return {"date": day.isoformat(), "temp_min": 3, "temp_max": 11, "pop_max": 60,
            "precipitation": [{"time": "1500", "type": "비"}],
            "source_url": "https://apis.data.go.kr/test", "fetched_at": START.isoformat()}


def law_article(key):
    from app.modules.documents.public_sources import law_topics

    topic = law_topics().get(key)
    if topic:
        excerpt = {"infection": "학교의 장은 감염병에 걸렸거나 걸릴 우려가 있는 학생에게 등교 중지를 명할 수 있다.",
                   "child_safety": "아동의 신체에 손상을 주는 신체적 학대행위 금지"}[key]
        return {"topic": topic, "data": {"text": f"{topic['law_name']} {topic['article']} (시험용 요지)\n{excerpt}",
                                        "source_url": "https://www.law.go.kr/test", "fetched_at": START.isoformat()}}


# 실측 때 쓴 흐림 판정 저장값이에요. 시험은 작은 고정 파일을 넘겨요.
JEV = ROOT / "data/evaluation/photos/2026-12-14_흐림_Jev/jev.jsonl"


@cache
def jev_scores(path=JEV):
    return {row["id"].removeprefix("data/fixtures/virtual_photos/"): row["signal"]
            for row in map(json.loads, path.read_text().splitlines())}


def _photos(conn):
    """history의 정답표 배정을 실제 분류 결과로 교체한다. 특징값은 저장소의 가상 사진 고정값."""
    from agents.photos.quality import BLUR_THRESHOLD
    from app.core.class_photos import analyze, stored_face
    from app.mock import seed
    from app.modules.photos.class_photos import context
    from db.seeds import history

    children, consented = context(conn, seed.ORG)
    gallery = conn.execute(text("SELECT * FROM face_gallery WHERE org_id=:org ORDER BY id"),
                           {"org": seed.ORG}).mappings().all()
    for photo in conn.execute(text("SELECT * FROM class_photos WHERE org_id=:org"), {"org": seed.ORG}).mappings():
        pid = photo["id"]
        file = history.CLASS_FILES[pid]
        _, _, score, found = history.analyzed(file)
        _, faces = analyze(photo, None, gallery, children, consented, detected=(score, found))
        conn.execute(text("DELETE FROM class_photo_faces WHERE photo_id=:id"), {"id": pid})
        for i, face in enumerate(faces):
            conn.execute(text("""
                INSERT INTO class_photo_faces(id,org_id,photo_id,box,det,embedding,decision,candidates,child_id)
                VALUES (:id,:org_id,:photo_id,CAST(:box AS jsonb),:det,:embedding,:decision,CAST(:candidates AS jsonb),:child_id)
            """), {**stored_face(face), "id": history.hid("face", pid, i), "box": json.dumps(face["box"]),
                   "candidates": json.dumps(face["candidates"])})
        # Jev 미측정 사진은 기존 앱의 키 미설정 동작처럼 라플라시안만 쓴다.
        if score < BLUR_THRESHOLD or jev_scores().get(file, 0) >= 0.5:
            conn.execute(text("UPDATE class_photos SET status='blurry' WHERE id=:id AND status='ready'"), {"id": pid})


def _seed(url, folder):
    from app.core.db import get_engine
    from db.seeds import consultations, daily_records, demo, documents, history, memories

    with patch.dict(os.environ, DATABASE_URL=url.render_as_string(hide_password=False)), ExitStack() as stack:
        if get_engine.cache_info().currsize:
            raise RuntimeError("독립 프로세스에서 템플릿을 만들어 주세요")
        stack.callback(get_engine.cache_clear)
        stack.callback(get_engine().dispose)
        command.upgrade(Config(str(API / "alembic.ini")), "head")
        for module in (demo, daily_records, memories, history, consultations):
            stack.enter_context(patch.object(module, "datetime", clock()))
        with get_engine().begin() as conn:
            demo.seed_demo(conn, write_media=False)
            consultations.seed_consultations(conn)
            daily_records.seed_daily_records(conn)
            added = documents.seed_documents(conn)["added"]
            if not {"NT-2026-36", "SC-C4-2026-12"} <= set(added):
                raise RuntimeError("견학 문서 누락")
            history.seed_history(conn, write_media=False)
            _photos(conn)
            print("[TEST] bge-m3 문서 및 기억 임베딩 시작", flush=True)
            documents.seed_vectors(conn)
            if memories.seed_memories(conn) != len(memories.DATA["saved_answers"]):
                raise RuntimeError("승인 답 임베딩 누락")
            if folder != DEFAULT_FOLDER:
                seed_extra.apply(conn, folder)
                transcripts(folder)
            if conn.scalar(text("SELECT count(*) FROM document_chunks WHERE embedding IS NULL")):
                raise RuntimeError("문서 임베딩 누락")


def _docker(*args):
    return subprocess.check_output(["docker", *args], text=True).strip()


def _container():
    return _docker("ps", "-aq", "--no-trunc", "--filter", f"name=^/{CONTAINER}$", "--filter", f"label={LABEL}=1")


def _url():
    cid = _container()
    if not cid:
        raise RuntimeError("먼저 env up을 실행해 주세요")
    host, port = _docker("port", cid, "5432/tcp").rsplit(":", 1)
    if host != "127.0.0.1":
        raise RuntimeError("비교용 컨테이너의 로컬 포트가 아니에요")
    return URL.create("postgresql+psycopg", "yuchion", "yuchion_test", host, int(port), "postgres")


def _admin(url):
    return psycopg.connect(url.set(drivername="postgresql").render_as_string(hide_password=False),
                           connect_timeout=3, autocommit=True)


def template_ready(folder):
    if not _container():
        return False
    with _admin(_url()) as db:
        return bool(db.execute("SELECT 1 FROM pg_database WHERE datname=%s AND NOT datallowconn",
                               (template_name(folder),)).fetchone())


def _prepare_template(db, url, folder, *, new_container):
    template = template_name(folder)
    ident = sql.Identifier(template)
    if not new_container:
        if db.execute("SELECT 1 FROM pg_database WHERE datname=%s", (template,)).fetchone():
            return
        db.execute(sql.SQL("CREATE DATABASE {}").format(ident))
    try:
        _seed(url.set(database=template), folder)
        db.execute(sql.SQL("ALTER DATABASE {} ALLOW_CONNECTIONS false").format(ident))
    except BaseException:
        if not new_container:
            db.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(ident))
        raise


def up(folder=DEFAULT_FOLDER):
    if not folder.is_dir():
        raise ValueError(f"비교 폴더를 확인해 주세요 {folder.name}")
    cid = None
    if not _container():
        cid = _docker("run", "-d", "--name", CONTAINER, "--label", f"{LABEL}=1", "-p", "127.0.0.1::5432",
                      "-e", "POSTGRES_USER=yuchion", "-e", "POSTGRES_PASSWORD=yuchion_test",
                      "-e", f"POSTGRES_DB={template_name(folder)}", IMAGE)
    try:
        url = _url()
        for _ in range(60):
            try:
                admin = _admin(url)
                break
            except psycopg.OperationalError:
                time.sleep(1)
        else:
            raise RuntimeError("시험 DB 준비 시간 초과")
        with admin as db:
            _prepare_template(db, url, folder, new_container=bool(cid))
    except BaseException:
        if cid:
            _docker("rm", "-fv", cid)
        raise
    if not template_ready(folder):
        raise RuntimeError("템플릿이 아직 준비되지 않았어요")
    print(f"[TEST] {CONTAINER} 템플릿 준비 완료")


def down():
    if cid := _container():
        _docker("rm", "-fv", cid)
        print(f"[TEST] {CONTAINER} 삭제 완료")


@contextmanager
def restore(folder=DEFAULT_FOLDER):
    """케이스마다 전용 엔진을 빌린다. 병렬 케이스 사이에 DATABASE_URL을 공유하지 않는다."""
    url = _url()
    name = "yccmp_case_" + secrets.token_hex(8)
    ident = sql.Identifier(name)
    with _admin(url) as db:
        db.execute(sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(ident, sql.Identifier(template_name(folder))))
        try:
            engine = create_engine(url.set(database=name), hide_parameters=True, connect_args={"options": "-c timezone=Asia/Seoul"})
            try:
                # 보관된 옛 템플릿도 복제본에서만 현재 저장 형식으로 올려요.
                config = Config(str(API / "alembic.ini"))
                with _MIGRATION_LOCK, engine.begin() as connection:
                    config.attributes["connection"] = connection
                    command.upgrade(config, "head")
                yield engine
            finally:
                engine.dispose()
        finally:
            db.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(ident))


class RetryWindow:
    """한 명령의 모든 사건·담당이 같은 창과 재개 시각을 써요."""

    def __init__(self, retry):
        self.lock = Lock()
        self.random = random.Random(retry["seed"])
        self.delays = retry["delays"][:retry["max_retries"]]
        self.jitter, self.cap = retry["jitter"], retry["cap"]
        self.recent = deque(maxlen=retry["window"])
        self.threshold, self.cooldown = retry["threshold"], retry["cooldown"]
        self.resume = 0

    def delay(self, base):
        with self.lock:
            return min(self.cap, base * (1 + self.random.uniform(-self.jitter, self.jitter)))

    def record(self, status):
        with self.lock:
            self.recent.append(status == 503)
            if len(self.recent) == self.recent.maxlen and sum(self.recent) > self.threshold * len(self.recent):
                self.resume = time.perf_counter() + self.cooldown
                self.recent.clear()

    def remaining(self):
        with self.lock:
            return max(0, self.resume - time.perf_counter())


def rejected(exc):
    status = getattr(exc, "status_code", None)
    return (isinstance(exc, TimeoutError) or type(exc).__name__ == "APITimeoutError"
            or isinstance(status, int) and (status == 429 or 500 <= status < 600))


class Metered(llm.OpenAIModel):
    """기본 JSON 검사와 재시도는 유지하고 실제 전송 시도마다 한 줄을 기록한다."""

    def __init__(self, role, calls, reserve=None, window=None, **kwargs):
        self.window = window
        if window:
            # 2차 전송 재시도만 아래에서 처리하고 JSON 검사는 기본 모델에 맡겨요.
            kwargs["retry_delays"] = ()
        super().__init__(role, **kwargs)
        self.name = MODEL
        self.calls, self.reserve = calls, reserve

    def _call(self, system, user):
        if not self.window:
            return self._send(system, user, {})
        for attempt in range(len(self.window.delays) + 1):
            event = dict(rejected=False, retry_wait=0, cooldown=0)
            if self.reserve:
                self.reserve()
            if attempt:
                self._wait(event, "retry_wait", self.window.delay(self.window.delays[attempt - 1]))
            if pause := self.window.remaining():
                self._wait(event, "cooldown", pause)
            try:
                return self._send(system, user, event)
            except Exception as exc:
                event["rejected"] = rejected(exc)
                if not event["rejected"] or attempt == len(self.window.delays):
                    raise
            finally:
                self.window.record(event.get("status_code"))

    def _wait(self, event, key, delay):
        start = time.perf_counter()
        self.sleep(delay)
        end = time.perf_counter()
        event[key] = round(end - start, 6)
        event.setdefault("wait_spans", []).append((start, end))

    def _send(self, system, user, event):
        from openai import OpenAI

        if self.reserve and not self.window:
            self.reserve()
        event.update(role=self.role, requested_model=self.name)
        self.calls.append(event)
        start = time.perf_counter()
        if self.window:
            event.update(started_at=datetime.now(KST).isoformat(timespec="microseconds"), started_mono=start)
        try:
            with OpenAI(timeout=self.timeout, max_retries=0) as client:
                response = client.chat.completions.create(
                    model=self.name, response_format={"type": "json_object"},
                    messages=[{"role": "system", "content": system}, {"role": "user", "content": user}])
            event["returned_model"] = response.model
            usage = response.usage
            event["usage"] = None if not usage else {
                "prompt_tokens": usage.prompt_tokens, "completion_tokens": usage.completion_tokens,
                "total_tokens": usage.total_tokens,
                "cached_tokens": getattr(usage.prompt_tokens_details, "cached_tokens", 0) or 0}
            return response.choices[0].message.content
        except Exception as exc:
            event.update(error_class=type(exc).__name__, status_code=getattr(exc, "status_code", None))
            raise
        finally:
            end = time.perf_counter()
            event["seconds"] = round(end - start, 6)
            if self.window:
                event.update(ended_at=datetime.now(KST).isoformat(timespec="microseconds"), ended_mono=end)


def smoke():
    from app.core.pii_fields import pii_json
    import json
    up()
    for index in (1, 2):
        with restore() as engine, engine.begin() as conn:
            counts = conn.execute(text("""
                SELECT i.classroom_id, count(DISTINCT n.note_date), count(*)
                FROM daily_notes n JOIN daily_note_inputs i ON i.id=n.input_id
                GROUP BY i.classroom_id ORDER BY 1
            """)).all()
            if [(days, n) for _, days, n in counts] != [(10, 200), (10, 200)]:
                raise RuntimeError(f"두 반 알림장 수 불일치 {counts}")
            stats = {table: conn.scalar(text(f"SELECT count(*) FROM {table}")) for table in
                     ("documents", "document_chunks", "memories", "saved_answers", "class_photos", "class_photo_faces")}
            if not all(stats.values()) or len(transcripts()) != 2:
                raise RuntimeError("시드 누락")
            if any(value == {} for value in conn.scalars(pii_json("SELECT content FROM daily_notes", reads=("daily_notes.content",)))):
                raise RuntimeError("직전 케이스 변경이 남아 있어요")
            conn.execute(pii_json("UPDATE daily_notes SET content=CAST(:content AS jsonb)", writes={"content": "daily_notes.content"}), {"content": json.dumps({})})
        print(f"[TEST] 복원 왕복 {index}/2 성공 별빛·햇님 각 10일 200건, 대본 2건 {stats}", flush=True)
    calls = []
    result = Metered("DEFAULT", calls, retry_delays=()).json("Return only JSON.", '[TEST] Return {"ok":true}')
    if result.get("ok") is not True or not calls[0]["usage"] or not calls[0]["returned_model"]:
        raise RuntimeError("JSON 또는 usage 누락")
    print("[TEST] JSON 호출 1회 성공", json.dumps(calls[0]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--folder", type=Path, default=DEFAULT_FOLDER)
    parser.add_argument("action", choices=("up", "down", "smoke"))
    configure()
    try:
        args = parser.parse_args()
        if args.action == "up":
            up(args.folder.resolve())
        elif args.folder != DEFAULT_FOLDER:
            parser.error("[TEST] --folder는 up에서 사용해 주세요")
        else:
            {"down": down, "smoke": smoke}[args.action]()
    except llm.ModelError as error:
        sys.exit(f"[TEST] 모델 호출 실패 {error}")
