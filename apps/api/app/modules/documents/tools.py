"""자료 찾는 AI(`agents/graphs/gather.py`)가 부르는 범위 지키는 도구예요.

도구 인자는 문서 종류·검색어·날짜·법령표 키뿐이에요. 기관·반·아이·보호자는 요청 행(학부모 문의)이나 교직원 검색 함수에서만 와서,
AI가 인자를 어떻게 적어도 다른 집 자료를 부를 수 없어요. 인자가 틀리면 ValueError를 올리고 gather는 그 호출만 건너뛰어요.
교직원 'AI에게 묻기'(mock 포함)도 이 파일을 쓰므로 DB 모듈은 학부모 도구 안에서만 불러와요.
"""

from datetime import date, datetime, timedelta

from agents.graphs import missed_reads
from agents.guardrails.injection import suspicious_chunk
from app.core.action_cards import STUCK, guide
from app.core.parent_ask import MAX_DAYS, OLDEST_DAYS
from app.core.schedule import KST

DOC_TYPES = ("notice", "schedule", "menu", "policy")
DOC_CONTENTS = {
    "notice": "가정통신문·행사 안내(행사 날짜·시간·준비물·원 소식)",
    "schedule": "월간·학사 일정표와 반 주간 활동 계획(준비물 포함)",
    "menu": "주간 점심 식단표·간식표·알레르기 대체식 안내",
    "policy": "운영 규정과 안내(운영 시간·휴원일, 원비·납부, 등·하원과 귀가 변경, 투약 의뢰, 감염병 등원 기준, 안전사고, 준비물·원복 등)",
}
MAX_QUERY = 100
MAX_SOURCES = 6  # 일정을 더할 때 본문까지 보여 줄 자료 조각 수
DAYS_BEFORE, DAYS_AFTER = 14, 1
RECORD_DAYS = OLDEST_DAYS  # 답장도 묻고 전하기와 같은 기간의 아이 기록을 연다. 어느 날인지는 AI가 고른다
CHILD_TOOLS = {
    "child_records": "담임이 이 아이에 대해 그날 남긴 관찰 기록(놀이·친구 관계·식사·낮잠·몸 상태 메모). 날마다 최근 3개",
    "daily_notes": "그날 이 아이 보호자에게 실제로 보낸 알림장(오늘 하루·식사·준비물·아이 메모 줄)",
    "care": "그날 이 아이 보호자가 낸 투약·귀가 요청 글과 처리 상태(선생님 확인 대기·확인 완료·투약 완료·인계 완료·반려·취소)",
}

INQUIRY_TOOLS = {
    **CHILD_TOOLS,
    "photo_activities": "해당 날의 발송 알림장, 없으면 담임이 확인한 아이 사진에 연결된 반 활동 글. "
                        "날짜만 지정하면 답변 시 보호자 범위에서 확인한다. 개인의 행동·식사·건강을 입증하지 않는다",
}

# 장부에서 기간으로 찾는 도구. 낱말로 찾지 않아서 이름을 몰라도 되고, 기간 안의 것을 빠짐없이 준다
SPAN_TOOLS = {
    "calendar": "원이 올린 자료에서 옮겨 둔 행사·접수 기간·방학·쉬는 날의 이름과 날짜. 기간 안의 것을 모두 준다. "
                "언제 하는지를 물었으면 이름만 비슷해도 되니 앞으로의 기간을 넓게 잡는다. 시간·장소·준비물은 documents도 함께 찾는다",
    "meals": "날마다 끼니별로 나오는 음식 이름. 어떤 음식이 언제 나오는지도 물은 기간을 통째로 찾는다. 대체식·알레르기 안내는 documents로 찾는다",
}
SPAN_DAYS = {"calendar": 366, "meals": 31}

STAFF_TASKS = {
    "today": "원 달력에서 오늘 날짜에 잡힌 원의 행사·방학·쉬는 날 제목. 오늘 하루만 나온다. 선생님이 해야 할 일은 여기 안 적혀 있다",
    "left": "받은함의 보호자 글(문의·민원·상담 요청 가운데 지금 확인할 것과 보호자 답·원장 확인을 기다리거나 보류한 글). "
            "받은함 화면으로 안내한다. 약 먹이기·귀가와 알림장도 선생님의 남은 일이지만 여기 안 나온다",
    "notes": "이 반 전체 아이들의 오늘 알림장 초안 현황 카드(확인이 필요한 아이 수, 보낼 준비가 된 수, 보낸 수). "
             "반 전체의 오늘 알림장 초안을 확인할 때 연다. "
             "특정 아이 한 명의 최근 모습·관찰 기록·지난 알림장은 여기 안 나오고 child_recent로 본다",
    "consult": "이 선생님 반의 상담 요청(지금 확인할 것과 보호자 시간 선택·답변·원장 확인·보류 등 기다리는 중인 상담)과 상담 기록. "
               "원 전체 행사나 상담 주간 안내는 documents에서 찾는다",
    "care": "보호자가 이 앱으로 보낸 투약(약 먹일 아이)과 귀가(누가 몇 시에 데리러 오는지) 요청 가운데 아직 안 끝난 것. "
            "받은함과 알림장에는 안 나온다",
    "allergy": "이 선생님 반 아이 가운데 보호자가 확인한 알레르기 메모가 있는 아이. 식단표의 알레르기 번호나 대체식은 안 나온다",
    "child_notes": "이 선생님 반 아이마다 보호자가 적어 준 챙길 것(음식·잠·몸·마음·놀이·버릇에 관한 부탁)에서 질문에 맞는 아이와 그 글. "
                   "어떤 아이가 그런지, 어떤 아이를 신경 써야 하는지, 한 아이를 어떻게 챙길지 물을 때 연다. "
                   "담임이 맡은 아이들이라 보여 줘도 되고, 적어 준 것이 없으면 없다고 알려 주니 있을지 몰라도 연다. "
                   "모두에게 알린 규정·행사·준비물은 안 나온다. 알레르기를 물었으면 이것 말고 allergy를 연다. "
                   "알레르기 글도 여기 들어 있어서, 알레르기를 묻지 않았으면 allergy를 같이 열지 않는다. "
                   "특정 아이의 최근 알림장·관찰 기록(근황)은 child_recent에서 본다",
    "child_recent": "특정 아이 한 명의 최근 한 달 관찰 기록과 보낸 알림장, 오늘 알림장 초안 상태. "
                    "반 전체의 오늘 알림장 초안이 아니라 한 아이가 요즘 어떻게 지내는지·최근 활동·생활 모습·알림장을 물을 때 연다. "
                    "child 인자에 질문에서 묻는 그 아이의 이름(또는 자리표)을 그대로 적고, 반 이름이 함께 나왔으면 classroom에도 적는다. "
                    "보호자가 적어 준 챙길 것(음식·잠·버릇 부탁)은 child_notes로 본다",
    "attendance": "오늘 몇 명 오는지, 누가 왔거나 결석했는지. 앱에 기록이 없다고 알려 준다",
}
# 자료가 아니라 기록이라, 고르기만 하면 답은 코드가 써요.
RECORD_TASKS = ("care", "allergy", "child_notes", "child_recent", "attendance")
# 자료로 답을 쓰고 검사하는 AI에게, 그 답 아래에 무엇이 따로 붙는지 알려 주는 말이에요.
RECORD_PARTS = {
    "care": "약 먹일 아이와 누가 언제 데리러 오는지는 보호자가 앱으로 보낸 요청에서",
    "allergy": "알레르기가 있는 아이가 누구인지는 보호자가 적어 준 글에서",
    "child_notes": "어떤 아이가 그런지, 그 아이를 어떻게 챙길지는 보호자가 적어 준 글에서",
    "child_recent": "그 아이의 최근 알림장과 관찰 기록은 아이 기록에서",
    "attendance": "오늘 누가 왔는지는 출석 기록에서",
}


def allowed_doc_types(work_type):
    return DOC_TYPES


def documents_spec(doc_types):
    kinds = "; ".join(f"{kind}={DOC_CONTENTS[kind]}" for kind in doc_types)
    return {"name": "documents",
            "description": "원이 올린 자료에서 낱말로 근거 조각(문서 제목·위치·본문)을 찾아요. 질문 문장 그대로보다 "
                           "핵심 낱말(행사 이름·준비물·음식·날짜 같은)을 넣어야 잘 찾고, 한 번에 8개까지 나와요.",
            "args": {"doc_type": f"자료 종류 하나. {kinds}", "query": f"검색 낱말({MAX_QUERY}자 이내)"}}


def law_spec():
    """법령표(law_topics.json)의 키마다 법 이름·조문·why를 그대로 보여 줘요. 언제 부르라는 낱말 조건(when)은 대역용이라 주지 않아요."""
    from app.modules.documents.public_sources import law_topics
    keys = "; ".join(f"{key}={topic['law_name']} {topic['article']}({topic['why']})" for key, topic in law_topics().items())
    return {"name": "law_article",
            "description": f"국가법령정보센터에서 법령 조문 원문을 한 조각으로 가져와요. {keys}",
            "args": {"key": f"법령표 키 하나. {'|'.join(law_topics())}"}}


def span_specs(today):
    since, until = today - timedelta(days=366), today + timedelta(days=366)
    return [{"name": name, "description": description,
             "args": {"date": f"첫날 YYYY-MM-DD, {since}~{until} 사이", "until": f"끝날 YYYY-MM-DD. 하루면 생략, 한 번에 {SPAN_DAYS[name]}일까지"}}
            for name, description in SPAN_TOOLS.items()]


def spans(name, args, today):
    """{"date":첫날,"until":끝날}을 한 번에 읽을 길이로 나눈 (첫날, 끝날) 목록. 앞뒤 1년 밖은 자른다."""
    if not isinstance(args, dict) or not {"date"} <= set(args) <= {"date", "until"}:
        raise ValueError("인자는 date, until만 받아요")
    try:
        first = date.fromisoformat(args["date"])
        last = date.fromisoformat(args["until"]) if args.get("until") else first
    except (TypeError, ValueError):
        raise ValueError("date와 until은 YYYY-MM-DD예요") from None
    first, last = max(first, today - timedelta(days=366)), min(last, today + timedelta(days=366))
    if last < first:
        raise ValueError("until은 date보다 뒤이고 앞뒤 1년 안이어야 해요")
    step = timedelta(days=SPAN_DAYS[name])
    return [(first + step * n, min(first + step * (n + 1) - timedelta(days=1), last)) for n in range((last - first) // step + 1)]


def open_days(args, first, last):
    """{"date":첫날,"until":끝날}을 달력대로 하루씩 편다. until이 없으면 하루다. 열 수 있는 날과 first보다 앞이라 못 연 구간을 준다."""
    start = date.fromisoformat(args["date"])
    end = date.fromisoformat(args["until"]) if args.get("until") else start
    if end < start:
        raise ValueError("until은 date보다 뒤예요")
    left = (start, min(end, first - timedelta(days=1))) if start < first else ()
    start, end = max(start, first), min(end, last)
    return [start + timedelta(days=i) for i in range((end - start).days + 1)], left


def _check_keys(args, keys):
    if not isinstance(args, dict) or set(args) != set(keys):
        raise ValueError(f"인자는 {', '.join(keys)}만 받아요")


def _doc_args(args, doc_types):
    _check_keys(args, ("doc_type", "query"))
    doc_type, query = args["doc_type"], args["query"]
    if doc_type not in doc_types:
        raise ValueError(f"doc_type은 {'|'.join(doc_types)} 중 하나예요")
    return doc_type, checked_query(query)


def checked_query(query):
    if not isinstance(query, str) or not query.strip() or len(query) > MAX_QUERY:
        raise ValueError(f"query는 1~{MAX_QUERY}자 글이에요")
    return query.strip()


class StaffToolbox:
    """선생님 'AI에게 묻기'. search는 staff_ask가 담당 범위로 묶고 민감정보를 가린 검색 함수예요.
    offers는 말로 시킨 일의 확인 카드를 만드는 담당별 도구예요(core/action_cards.py). 여기서는 고른 도구를 넘기기만 해요."""

    def __init__(self, search, offers=(), cards=tuple(STAFF_TASKS)):
        self.search, self.offers, self.cards = search, offers, cards
        self.searched, self.opened, self.child_picks = False, set(), {}
        self.idle = False  # AI가 아무 데도 찾아보지 않고 끝냈는지
        self.unfinished, self.stuck = False, ""  # 목록만 봤거나 값이 틀려 한 번 더 골라야 하는지, 시킨 일을 끝내 카드로 못 만들면 할 말
        self.guide = guide(offers[0].today) if offers else ""
        self.found = {}  # 자료 조각 ref → 조각. 제안 도구가 있을 때만 붙여요
        for offer in offers:
            offer.found, offer.find = self.found, self.find

    @property
    def actions(self):
        return [card for offer in self.offers for card in offer.cards]

    @property
    def asks(self):
        return [sentence for offer in self.offers for sentence in offer.asks]

    def prepare(self, calls):
        """이번 차례를 시작해요. 제안 도구는 AI가 앞 차례에 이미 본 것만 받아요."""
        self.unfinished = False
        self.idle = not (calls or self.searched or self.opened)
        if any(call["tool"] in offer.tools for call in calls for offer in self.offers):
            self.stuck = ""
        for offer in self.offers:
            offer.seen = {*self.found, *getattr(offer, "listed", ()), *(["documents"] if self.searched else []),
                          *getattr(offer, "looked", ())}

    def find(self, query):
        """자료 네 종류를 모두 찾아 가까운 조각부터 줘요. AI가 한 종류만 찾고 엉뚱한 자료를 고른 때에 써요."""
        chunks = [chunk for kind in DOC_TYPES for chunk in self.search(kind, query) if not suspicious_chunk(chunk["content"])]
        return self._with_refs(sorted(chunks, key=lambda chunk: -chunk["score"])[:MAX_SOURCES])

    def _with_refs(self, chunks):
        if not self.offers:
            return chunks
        known = {chunk["chunk_id"]: ref for ref, chunk in self.found.items()}
        result = []
        for chunk in chunks:
            ref = known.setdefault(chunk["chunk_id"], f"d{len(known) + 1}")
            self.found[ref] = {**chunk, "ref": ref}
            result.append(self.found[ref])
        return result

    @property
    def tasks(self):
        """AI가 업무 카드만 골랐을 때 열 카드예요. 자료도 찾았으면 비워서 자료로 답하게 해요.
        확인 카드나 되물을 말이 있으면 더 찾거나 답을 쓰지 않아요."""
        if self.actions or self.asks:
            return ["offer"]
        return [] if self.searched else [task for task in STAFF_TASKS if task in self.opened]

    @property
    def records(self):
        """개인 기록은 자료와 같이 찾았어도 코드가 답하도록 골라 둬요."""
        return [task for task in STAFF_TASKS if task in self.opened and task in RECORD_TASKS]

    @property
    def handled(self):
        """답 쓰는 AI와 검사 AI에게 알려 줄, 코드가 따로 답하는 부분이에요."""
        return " ".join(f"{RECORD_PARTS[task]} 서버가 따로 찾아 이 답 바로 아래에 붙인다." for task in self.records)

    def specs(self):
        cards = "; ".join(f"{task}={STAFF_TASKS[task]}" for task in self.cards)
        return [documents_spec(DOC_TYPES),
                {"name": "open_task",
                 "description": "이 앱에 지금 쌓여 있는 선생님 업무 카드나 반·아이 기록을 열어요. 원이 올린 자료의 내용은 나오지 않아요.",
                 "args": {
                     "task": f"열 항목 하나. {cards}",
                     "child": "특정 아이를 물을 때(특히 child_recent) 그 아이의 이름 하나(질문에 적힌 이름이나 자리표 그대로). 반 전체를 묻거나 아이 이름이 없으면 생략하거나 빈 글. 아이가 둘이면 도구를 두 번 부른다",
                     "classroom": "질문에 아이의 반 이름이 함께 나왔을 때 그 반 이름(없으면 생략하거나 빈 글)",
                 }},
                *(spec for offer in self.offers for spec in offer.specs())]

    def call(self, name, args):
        for offer in self.offers:
            if name in offer.tools:
                try:
                    result = offer.call(name, args)
                except ValueError:
                    self.unfinished, self.stuck = True, STUCK
                    raise
                if isinstance(result, dict):
                    self.unfinished, self.stuck = True, result.get("otherwise", self.stuck)
                    return result
                return {"listing": [{"result": "처리했어요. 이 일로는 다시 부르지 않아요."}]}
        if name == "open_task":
            if not isinstance(args, dict) or "task" not in args or set(args) - {"task", "child", "classroom"}:
                raise ValueError("인자는 task와 선택 인자 child, classroom만 받아요")
            task = args["task"]
            if not isinstance(task, str) or task not in list(self.cards):
                raise ValueError(f"task는 {'|'.join(self.cards)} 중 하나예요")
            child = args.get("child")
            classroom = args.get("classroom")
            if child is not None and (not isinstance(child, str) or len(child.strip()) > 100):
                raise ValueError("child는 100자 이내 글이에요")
            if classroom is not None and (not isinstance(classroom, str) or len(classroom.strip()) > 100):
                raise ValueError("classroom은 100자 이내 글이에요")
            self.opened.add(task)
            child_text = (child or "").strip()
            room_text = (classroom or "").strip()
            if child_text or room_text:
                self.child_picks.setdefault(task, []).append({"child": child_text, "classroom": room_text})
            return []
        if name != "documents":
            raise ValueError("없는 도구예요")
        self.searched = True
        return self._with_refs(self.search(*_doc_args(args, DOC_TYPES)))


class RequestToolbox:
    """학부모 요청 하나의 범위(기관·반·아이·요청한 보호자·질문 받은 날)에 묶인 도구예요.
    민원과 문의 모두 원 자료 네 종류를 읽는다. 법령은 민원, 예보는 문의에서 찾고, 아이 도구는 아이를 정한 문의에만 열어요.
    예보·법령은 외부 API를 트랜잭션 밖에서 부르고 저장만 자기 트랜잭션에서 해요(public_sources.stored_*)."""

    def __init__(self, req, *, photo=False):
        from app.modules.documents.answer import asked_on
        self.req = req
        self.today = asked_on(req) or datetime.now(KST).date()
        self.doc_types = allowed_doc_types(req["type"])
        self.child = req["type"] == "inquiry" and bool(req.get("child_id"))
        self.photo_days = set() if self.child and photo else None
        self.law_failed = set()
        self.care_days = set()  # 투약·귀가를 물은 날. 요청이 없어도 코드가 없다고 답한다

    @property
    def law_unchecked(self):
        """AI가 부른 법령 조문을 끝내 못 가져왔으면 참. 카드에 law_unchecked로 남겨요."""
        return bool(self.law_failed)

    def _forecast_days(self):
        from app.modules.documents.public_sources import FORECAST_DAYS
        return self.today, self.today + timedelta(days=FORECAST_DAYS)

    def specs(self):
        specs = [documents_spec(self.doc_types), *span_specs(self.today)]
        if self.child:
            since, until = self.today - timedelta(days=RECORD_DAYS), self.today + timedelta(days=DAYS_AFTER)
            specs += [{"name": name, "description": description,
                       "args": {"date": f"YYYY-MM-DD, {since}~{until} 사이", "until": f"이어진 여러 날일 때만 끝날({MAX_DAYS}일까지)"}}
                      for name, description in (INQUIRY_TOOLS if self.photo_days is not None else CHILD_TOOLS).items()]
        if self.req["type"] == "inquiry":
            since, until = self._forecast_days()
            specs.append({"name": "forecast",
                          "description": "기상청 단기예보로 그날 최저·최고 기온, 강수확률, 비·눈이 올 시각을 한 줄로 돌려줘요.",
                          "args": {"date": f"YYYY-MM-DD, {since}~{until} 사이 하루"}})
        if self.req["type"] == "complaint":
            specs.append(law_spec())
        return specs

    def _day(self, args, since, until):
        _check_keys(args, ("date",))
        try:
            day = date.fromisoformat(args["date"]) if isinstance(args["date"], str) else None
        except ValueError:
            day = None
        if day is None or not since <= day <= until:
            raise ValueError(f"date는 {since}~{until} 사이 YYYY-MM-DD예요")
        return day

    def _days(self, args, last):
        """아이 도구는 하루나 이어진 여러 날을 받는다. 상한을 넘으면 AI가 기간을 나눠 다시 부르게 한다."""
        first = self.today - timedelta(days=RECORD_DAYS)
        if not isinstance(args, dict) or not {"date"} <= set(args) <= {"date", "until"}:
            raise ValueError("인자는 date, until만 받아요")
        try:
            days, early = open_days(args, first, last)
        except (TypeError, ValueError):
            days, early = [], ()
        if not days or early or len(days) > MAX_DAYS:
            raise ValueError(f"date와 until은 {first}~{last} 사이 YYYY-MM-DD이고 한 번에 {MAX_DAYS}일까지예요")
        return days

    def prepare(self, calls):
        """이번 차례의 검색어를 한 번에 벡터로 바꿔 둬요. 하나씩 바꾸면 문의가 몰릴 때 검색마다 차례를 기다려요."""
        from app.modules.documents import embedding
        queries = []
        for call in calls:
            try:
                if call["tool"] == "documents":
                    queries.append(_doc_args(call.get("args", {}), self.doc_types)[1])
            except ValueError:
                pass  # 틀린 인자는 call에서 이유를 알려 줘요
        if len(queries) > 1:
            embedding.embed(queries)

    def call(self, name, args):
        from types import SimpleNamespace

        from app.modules.documents import answer as source, public_sources
        if name == "documents":
            doc_type, query = _doc_args(args, self.doc_types)
            user = SimpleNamespace(id=self.req["requester_id"], org_id=self.req["org_id"], role="parent")
            return source.search_documents(user, str(self.req["org_id"]), doc_type, query,
                                           classroom_id=self.req["classroom_id"], top_k=8)["chunks"]
        if name in SPAN_TOOLS:
            from app.core.db import transaction
            from app.modules.documents import ports
            from app.modules.orchestration.interfaces import Scope

            (first, last), *rest = spans(name, args, self.today)
            if rest:
                raise ValueError(f"한 번에 {SPAN_DAYS[name]}일까지예요. 기간을 나눠 불러요")
            scope = Scope(self.req["org_id"], self.req["classroom_id"], self.req["requester_id"], self.today,
                          child_id=self.req.get("child_id"), guardian_id=self.req["requester_id"])
            with transaction() as conn:
                return getattr(ports, name)(conn, scope.org_id, scope, self.req["type"], first, last)
        if name == "forecast" and self.req["type"] == "inquiry":
            day = self._day(args, *self._forecast_days())
            chunk = public_sources.legacy_source(public_sources.stored_forecast, self.req["org_id"], day,
                                                 name=missed_reads.FORECAST)
            return [{k: v for k, v in chunk.items() if k != "quote"}] if chunk else []
        if name == "law_article" and self.req["type"] == "complaint":
            _check_keys(args, ("key",))
            key, keys = args["key"], public_sources.law_topics()
            if not isinstance(key, str) or key not in keys:
                raise ValueError(f"key는 {'|'.join(keys)} 중 하나예요")
            chunk = public_sources.legacy_source(public_sources.stored_law, self.req["org_id"], key,
                                                 name=missed_reads.LAW)
            if chunk is None:
                self.law_failed.add(key)
                return []
            self.law_failed.discard(key)
            return [chunk]
        if name == "photo_activities" and self.photo_days is not None:
            self.photo_days.update(self._days(args, self.today))
            return []  # 실제 자료는 회신 창구가 다른 요청과 함께 한 번만 읽는다.
        if not self.child or name not in CHILD_TOOLS:
            raise ValueError("없는 도구예요")
        days = self._days(args, self.today + timedelta(days=DAYS_AFTER))
        if name == "child_records":
            return source.record_chunks(self.req, days)
        if name == "daily_notes":
            return [chunk for day in days for chunk in source.sent_note_chunks(self.req, day, day)]
        self.care_days.update(days)
        return [chunk for day in days for chunk in source.care_request_chunks(self.req, day)]
