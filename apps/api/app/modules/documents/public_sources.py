"""공공 API에서 가져온 법령·예보를 자료로 저장하고 답변 근거로 돌려준다(T52, FR-27)."""

import json
import re
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import text

from agents.graphs.answer import gather_on
from app.core.db import transaction
from app.core.request_id import log_failure
from app.modules.documents.documents import store_public
from tools.public_apis.common import PublicApiError
from tools.public_apis.weather import WeatherClient

# 저장소에서는 apps/api/app/… 다섯 단계 위, 이미지에서는 /app 아래에 data/external이 있다. 위로 올라가며 찾는다.
TOPICS_FILE = next((parent / "data" / "external" / "law_topics.json" for parent in Path(__file__).resolve().parents
                    if (parent / "data" / "external" / "law_topics.json").is_file()),
                   Path("data") / "external" / "law_topics.json")
QUOTE_LENGTH = 200
EVENT_WORDS = ("날씨", "우산", "추워", "더워", "소풍", "현장체험", "체험", "행사", "운동회", "나들이")
# '비'·'눈'은 준비물·비용처럼 다른 낱말 속 글자와 섞이지 않게, 앞에 한글이 없고 뒤가 조사·끝일 때만 센다
RAIN_SNOW = re.compile(r"(?<![가-힣])[비눈](?![가-힣])|(?<![가-힣])[비눈](?=[이가은는도와올오])")
RELATIVE_DAYS = {"오늘": 0, "내일": 1, "모레": 2}
MONTH_DAY = re.compile(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일|(?<!\d)(\d{1,2})/(\d{1,2})(?!\d)")
FORECAST_DAYS = 3
SAFETY_LAW = "child_safety"  # 아동 안전으로 분류된 민원은 AI가 안 불러도 이 조문을 붙이는 선


def law_topics():
    return json.loads(TOPICS_FILE.read_text(encoding="utf-8"))


def infection_words(when):
    """요청에 이 낱말이 있어야 감염병 조문을 붙인다. 감염병 15종 파일의 이름(등교 중지 안 하는 감기군 제외)을 재사용한다."""
    names = json.loads((TOPICS_FILE.parent / when["disease_names_file"]).read_text(encoding="utf-8"))["diseases"]
    return list(when["words"]) + [item["name"] for item in names if item["name"] != "감기군"]


def law_rule_key(topic_key, risk_category, body):
    """법령 조문을 붙일 조건에 맞는 규칙 이름. 주제가 넓어 주제만으로는 붙이지 않고, 없으면 None.
    낱말 조건(when)은 대역이에요: 고정 검색·모델 없음·실패 때만 써요. 자료 찾는 AI는 law_article 도구로 스스로 불러요."""
    for key, rule in law_topics().items():
        when = rule["when"]
        if risk_category in when.get("risk_categories", ()) or (
                topic_key in when.get("topic_keys", ()) and any(word in body for word in infection_words(when))):
            return key
    return None


def _public_data(call, *args, **kwargs):
    """A 도구 한 번의 조회. 정상 미발견만 비우고 전송 장애는 감독이 구별할 수 있게 한다."""
    try:
        return call(*args, **kwargs)
    except PublicApiError as error:
        if error.code == "NOT_FOUND":
            return None
        if error.transport:
            raise error.transport(error.message) from None
        raise


def fetch_law(topic_key, client=None):
    """법령표 키에 해당하는 현행 조문만 조회한다. 장애는 호출자에게 전달한다."""
    from tools.public_apis.law import LawClient

    topic = law_topics().get(topic_key)
    if topic is None:
        return None
    data = _public_data((client or LawClient()).get_article, topic["law_name"], topic["article"])
    return {"topic": topic, "data": data} if data is not None else None


def law_evidence(connection, org_id, topic_key, client=None, fetched=None):
    """법령 조문을 저장한다. fetched(fetch_law 결과)가 있으면 다시 부르지 않는다."""
    if fetched is None:
        fetched = fetch_law(topic_key, client)
    if fetched is None or fetched.get("unchecked"):
        return fetched
    topic, data = fetched["topic"], fetched["data"]
    chunk_id = store_public(connection, org_id, "law", f"{topic['law_name']} {topic['article']}",
                            data["source_url"], data["fetched_at"], topic["article"], data["text"])
    return {"chunk_id": chunk_id, "quote": data["text"][:QUOTE_LENGTH], "score": 1.0}


def number(value):
    return str(int(value)) if float(value) == int(value) else str(value)


def forecast_line(day, forecast):
    parts = []
    if forecast.get("temp_min") is not None and forecast.get("temp_max") is not None:
        parts.append(f"최저 {number(forecast['temp_min'])}도·최고 {number(forecast['temp_max'])}도")
    if forecast.get("pop_max") is not None:
        parts.append(f"강수확률 최대 {forecast['pop_max']}%")
    rain = [f"{item['type']} {int(item['time'][:2])}시" for item in forecast.get("precipitation") or []]
    parts.append(", ".join(rain) if rain else "비·눈 예보 없음")
    return f"{day.month}월 {day.day}일 예보: " + ", ".join(parts)


def fetch_forecast(day, client=None):
    """예보가 없는 날만 None. API 오류를 빈 예보로 처리하지 않는다."""
    return _public_data((client or WeatherClient()).get_daily_forecast, day=day)


def forecast_evidence(connection, org_id, day, client=None, forecast=None):
    """그날 예보를 저장한다. forecast(fetch_forecast 결과)가 있으면 다시 부르지 않는다. 예보가 없으면 None."""
    forecast = fetch_forecast(day, client) if forecast is None else forecast
    if not forecast:
        return None
    line = forecast_line(day, forecast)
    title = f"기상청 단기예보 {day}"
    chunk_id = store_public(connection, org_id, "public_data", title, forecast["source_url"],
                            forecast["fetched_at"], str(day), line, effective_to=day)
    return {"chunk_id": chunk_id, "quote": line[:QUOTE_LENGTH], "score": 1.0,
            "document_title": title, "location": str(day), "content": line, "effective_from": None}


def stored_forecast(org_id, day):
    """그날 예보를 가져와 공공 자료 조각으로 저장한다. 외부 API는 트랜잭션 밖에서 부르고 저장만 자기 트랜잭션에서 한다.
    예보가 없으면 None."""
    fetched = fetch_forecast(day)
    if not fetched:
        return None
    with transaction() as connection:
        return forecast_evidence(connection, org_id, day, forecast=fetched)


def legacy_source(call, *args):
    """기존 질문 도구만 공공 자료 장애 시 다른 자료로 답변을 계속한다."""
    try:
        return call(*args)
    except Exception as exc:
        log_failure(exc, "public_sources")
        return None


def question_forecast(org_id, question, today):
    """고정 검색 대역: 질문 낱말·날짜(event_day)가 가리키는 날의 예보. 자료 찾는 AI는 forecast 도구로 부른다."""
    day = event_day(question, today)
    return legacy_source(stored_forecast, org_id, day) if day else None


def stored_law(org_id, key):
    """법령표 키의 조문을 가져와 저장하고 근거 조각으로 돌려준다(외부 API는 트랜잭션 밖). 일치하는 조문이 없으면 None."""
    fetched = fetch_law(key)
    if not fetched or fetched.get("unchecked"):
        return None
    with transaction() as connection:
        item = law_evidence(connection, org_id, key, fetched=fetched)
    topic = fetched["topic"]
    return {"chunk_id": item["chunk_id"], "document_title": f"{topic['law_name']} {topic['article']}",
            "location": topic["article"], "content": fetched["data"]["text"], "score": 1.0, "effective_from": None}


def prefetch_public(request_type, body, topic_key, today, with_forecast=True, risk_category=None):
    """공공 API 호출(법령은 검색→조문 두 번이라 최악 약 20초)을 DB 트랜잭션·연결을 잡기 전에 끝내 둔다. 결과는 처리 안에서 저장만 한다.
    예보는 고정 검색 경로(ANSWER_GATHER=fixed)에서만 미리 가져온다. 자료 찾는 AI 경로는 AI가 forecast 도구로 부르고,
    AI가 못 모아 고정 검색으로 돌아갈 때만 question_forecast로 가져온다(documents/answer.py)."""
    found = {}
    rule_key = law_rule_key(topic_key, risk_category, body) if request_type == "complaint" else None
    if rule_key:
        found["law"] = (rule_key, legacy_source(fetch_law, rule_key) or {"unchecked": True})
    if request_type == "inquiry" and with_forecast and not gather_on():
        day = event_day(body, today)
        if day:
            found["forecast"] = (day, legacy_source(fetch_forecast, day))
    return found


def event_day(question, today):
    """날씨·행사 문의가 오늘~3일 뒤 날짜를 말하면 그 날짜, 아니면 None."""
    if not (any(word in question for word in EVENT_WORDS) or RAIN_SNOW.search(question)):
        return None
    found = [today + timedelta(days=days) for word, days in RELATIVE_DAYS.items() if word in question]
    for match in MONTH_DAY.finditer(question):
        month, day = (int(value) for value in (match.group(1) or match.group(3), match.group(2) or match.group(4)))
        for year in (today.year, today.year + 1):
            try:
                found.append(date(year, month, day))
            except ValueError:
                pass
    for candidate in sorted(found):
        if 0 <= (candidate - today).days <= FORECAST_DAYS:
            return candidate
    return None


def attach_law_evidence(connection, card, req, prefetched=None, answer=None, *, scope=None):
    """A는 트랜잭션 밖에서 조회한 법령과 답변의 전체 근거를 함께 검사해 교체한다."""
    if scope is None:
        return _legacy_law(connection, card, req, prefetched, answer)

    from .ports import replace_evidence, save_public_source

    org_id = req["org_id"]
    if (card["org_id"] != org_id or card["request_id"] != req["id"] or req["type"] != "complaint"
            or (org_id, req["classroom_id"], req["requester_id"], req["child_id"]) !=
            (scope.org_id, scope.classroom_id, scope.guardian_id, scope.child_id)):
        raise PermissionError("민원 대상과 카드가 달라요")
    if not answer or not isinstance(answer.get("evidence"), list):
        raise ValueError("교체할 전체 근거 목록이 필요해요")
    evidence = answer["evidence"].copy()
    if prefetched is not None:
        if prefetched.get("doc_type") != "law":
            raise ValueError("법령 자료가 필요해요")
        chunk_id = save_public_source(connection, org_id, prefetched)
        evidence.append(dict(chunk_id=chunk_id, quote=prefetched["content"][:QUOTE_LENGTH], score=1.0))
    replace_evidence(connection, org_id, scope, "complaint", card["id"], evidence)


def _legacy_law(connection, card, req, prefetched, answer):
    """민원 답변 카드에 법령 근거를 붙인다. 실패해도 카드 처리는 계속한다.
    자료 찾는 AI가 모은 근거로 쓴 초안(answer["gathered"])이면 AI가 law_article로 받아 인용한 조문만 save_evidence로
    근거에 들어가고, 여기서는 아동 안전 선만 지킨다(AI가 안 불러도 아동복지법 조문을 붙임, 원장 보고와 같은 급).
    그 밖(모델 없음·고정 검색·실패)에는 law_rule_key 낱말 조건이 대역이다."""
    # shortcut: 옛 카드는 09의 교체 시 편집판이 올라간다. 19·20이 최초 저장에 법령까지 합칠 때 이 경로를 걷는다.
    gathered = bool(answer and answer.get("gathered"))
    item = {"unchecked": True} if gathered and answer.get("law_unchecked") else None
    try:
        with connection.begin_nested():  # 저장 오류가 바깥 트랜잭션을 망치지 않게 한다
            if gathered:
                rule_key = SAFETY_LAW if req.get("risk_category") == SAFETY_LAW else None
            else:
                rule_key = law_rule_key(req.get("topic_key"), req.get("risk_category"), req["body"])
            if rule_key is not None:
                prefetched_key, fetched = (prefetched or {}).get("law", (None, None))
                found = law_evidence(connection, req["org_id"], rule_key,
                                     fetched=fetched if prefetched_key == rule_key else None)
                if found and found.get("chunk_id"):
                    # AI가 같은 조문을 이미 인용했으면 그 근거 그대로 둔다
                    rank = connection.scalar(text("SELECT coalesce(max(rank),0)+1 FROM card_evidence WHERE card_id=:id"),
                                             {"id": card["id"]})
                    connection.execute(text("""
                        INSERT INTO card_evidence(card_id, org_id, chunk_id, rank, score, quote)
                        VALUES (:card, :org, :chunk, :rank, :score, :quote) ON CONFLICT (card_id, chunk_id) DO NOTHING
                    """), {"card": card["id"], "org": card["org_id"], "chunk": found["chunk_id"], "rank": rank,
                           "score": found["score"], "quote": found["quote"]})
                elif found:
                    item = found
    except Exception:
        item = {"unchecked": True}
    if item and item.get("unchecked"):
        connection.execute(text("""
            UPDATE cards SET draft = draft || CAST(:flag AS jsonb) WHERE id=:id
        """), {"id": card["id"], "flag": json.dumps({"law_unchecked": True})})
