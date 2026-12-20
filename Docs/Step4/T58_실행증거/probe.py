"""[TEST] 가상 사용자로 요청하고 해당 요청에 한해 읽기 전용으로 대조한다."""
from datetime import datetime, timedelta, timezone
import json
import os
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from uuid import UUID

from stack import HERE, dc

API = "http://127.0.0.1:25801"
FIX = "http://127.0.0.1:25802"
OUT = HERE / "repeat" if os.getenv("T58_REPEAT") == "1" else HERE
A, B = OUT / "INC-01_db", OUT / "INC-02_openai"


def now():
    return datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="milliseconds")


def http(url, body=None, token=None, label="probe"):
    headers = {"Content-Type": "application/json", "X-Request-ID": "TEST-" + label}
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        response = urlopen(Request(url, None if body is None else json.dumps(body).encode(), headers), timeout=15)
    except HTTPError as error:
        response = error
    with response:
        return response.status, json.load(response)


def login():
    raw = dc("exec", "-T", "api", "python", "-c", """
from app.mock import seed
import json
import os
print(json.dumps([str(seed.CHILD), *[dict(login_id=next(u['login_id'] for u in seed.USERS if u['id']==uid),
    password=seed.DEMO_PASSWORD) for uid in (seed.PARENT,seed.TEACHER)]]))
""")
    child, *users = json.loads(raw)
    return child, *[http(API + "/api/v1/auth/login", u)[1]["access_token"] for u in users]


class Test:
    def __init__(self, folder):
        folder.mkdir(parents=True, exist_ok=True)
        self.folder = folder
        self.incident = "T58-" + folder.name.split("_")[0]
        self.path = folder / "run.json"
        self.rows = json.loads(self.path.read_text())["observations"] if self.path.exists() else []
        self.child, self.parent, self.teacher = login()

    def mark(self, name, **fields):
        row = dict(at=now(), step=name, **fields)
        self.rows.append(row)
        data = dict(tag="[TEST]", incident=self.incident, observations=self.rows)
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        print("[TEST]", row, flush=True)
        return row

    def submit(self, label, expected=202):
        key = self.incident + "-" + label
        body = dict(client_request_id=key, type="inquiry", child_id=self.child,
                    body="[TEST] " + key + " 현장학습 준비물은 무엇인가요?")
        status, data = http(API + "/api/v1/requests", body, self.parent, key)
        assert status == expected, (status, data.get("error"))
        req = data["request"]
        self.mark("submit", http=status, client_request_id=key, id=req["id"], status=req["status"])
        return req["id"]

    def detail(self, rid, save=True):
        status, data = http(API + "/api/v1/requests/" + rid, None, self.parent, self.incident)
        result = dict(http=status, id=rid)
        if status == 200:
            result.update(status=data["request"]["status"], messages=len(data["messages"]))
        else:
            result.update(error=data["error"])
        return self.mark("detail", **result) if save else result

    def wait(self, rid, limit, interval=1):
        deadline = time.monotonic() + limit
        while time.monotonic() < deadline:
            result = self.detail(rid, False)
            if result.get("status") == "awaiting_review":
                return self.mark("detail", **result)
            time.sleep(interval)
        raise TimeoutError(rid)

    def sql(self, rid):
        rid = str(UUID(rid))
        query = f"""
        SELECT json_build_object('id', r.id, 'status', r.status, 'created', r.created_at,
        'requests',(SELECT count(*) FROM requests WHERE client_request_id=r.client_request_id),
        'messages',(SELECT count(*) FROM request_messages WHERE request_id=r.id),
        'replies',(SELECT count(*) FROM request_messages WHERE request_id=r.id AND sender_id IS DISTINCT FROM r.requester_id),
        'approvals',(SELECT count(*) FROM approvals a JOIN cards c ON a.card_id=c.id WHERE c.request_id=r.id),
        'notifications', ARRAY(SELECT kind FROM notifications WHERE request_id=r.id ORDER BY kind),
        'events', ARRAY(SELECT json_build_object('at',created_at,'action',action,'reason',detail->>'handoff_reason')
                        FROM events WHERE request_id=r.id ORDER BY created_at,id),
        'cards', ARRAY(SELECT json_build_object('id',c.id,'kind',kind,'status',status,'assigned',assignee_id IS NOT NULL,
                        'version',version,'length',length(draft->>'text'),'check',check_result,
                        'sources',(SELECT count(*) FROM card_evidence WHERE card_id=c.id))
                        FROM cards c WHERE c.request_id=r.id))
        FROM requests r WHERE r.id='{rid}'"""
        raw = dc("exec", "-T", "db", "psql", "-XAt", "-U", "yuchion", "-d", "yuchion", "-c", query)
        return self.mark("sql", **json.loads(raw))

    def verify(self, rid, passed=True):
        row = self.sql(rid)
        assert row["requests"] == row["messages"] == len(row["cards"]) == 1
        assert row["status"] == "awaiting_review" and row["replies"] == row["approvals"] == 0
        card = row["cards"][0]
        assert card["assigned"] and card["kind"] == "reply_draft" and card["status"] == "pending"
        assert card["check"]["passed"] is passed
        assert (card["length"] > 0 and card["sources"] > 0) if passed else card["length"] == card["sources"] == 0
        return card
