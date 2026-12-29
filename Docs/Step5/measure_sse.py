#!/usr/bin/env python3
"""[TEST] QA 원에 문의 20건을 순차 접수해 요청 SSE 시간을 CSV로 남겨요.

실행은 총괄 담당자만 해요. 표준 라이브러리만 사용해요.
  QA_PASSWORD 환경 변수를 별도로 설정한 뒤:
  python3 measure_sse.py https://배포주소 accounts.json --output sse.csv

accounts.json (비밀번호/토큰을 넣지 마세요):
  {"login_id":"QA보호자계정", "child_id":"아이 UUID", "org_id":"시험 원 UUID"}
POST 시작부터 첫 완전한 SSE 이벤트/종료 이벤트 수신까지를 재요.
브라우저 렌더링 시간이나 AI 토큰 첫 생성 시간은 재지 않아요.
접수/스트림 실패도 한 행으로 남겨 분모 20을 유지해요. 자동 재접수는 없어요.
"""

import argparse
import csv
import http.client
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

QUESTIONS = (
    "내일 준비물은 무엇인가요?", "이번 주 원 일정이 궁금해요.",
    "체험 활동에 필요한 준비물을 알려 주세요.", "원비 납부일은 언제인가요?",
    "등원 시간은 몇 시인가요?", "내일 점심 식단을 알려 주세요.",
    "이번 주 간식은 무엇인가요?", "다음 주에 쉬는 날이 있나요?",
    "야외 활동은 언제 하나요?", "준비물에 이름을 적어야 하나요?",
    "실내화는 언제 가져오면 되나요?", "행사 시작 시간은 언제인가요?",
    "가정통신문에 나온 행사 장소를 알려 주세요.", "견학에 도시락이 필요한가요?",
    "수건은 언제 교체하면 되나요?", "여벌옷은 몇 벌 준비하면 되나요?",
    "우천 시 원 일정이 달라지나요?", "이번 달 생일 행사는 언제인가요?",
    "미술 활동 준비물이 있나요?", "다음 주 준비물 안내를 어디서 볼 수 있나요?",
)
FIELDS = (
    "run_id", "case", "sent_at_utc", "server", "commit", "data_backend",
    "request_agent", "answer_writer", "daily_note_writer", "llm_models",
    "request_id", "trace_id", "post_status", "stream_status", "first_event",
    "first_event_s", "last_event", "last_event_s", "event_count",
    "request_status", "outcome", "error_code",
)


class ProbeError(Exception):
    """오류 응답 전문이나 인증값을 로그에 남기지 않아요."""


class Client:
    def __init__(self, base):
        self.url = urlsplit(base)
        if (self.url.scheme not in ("http", "https") or not self.url.hostname
                or self.url.username or self.url.password or self.url.query
                or self.url.fragment or self.url.path not in ("", "/")):
            raise ProbeError("서버 주소는 인증정보·경로 없는 http(s) 원점이어야 해요")
        self.origin = base.rstrip("/")
        self.token = None

    def open(self, method, path, body=None, stream=False):
        if not path.startswith("/api/v1/") or path.startswith("//"):
            raise ProbeError("예상하지 않은 API 경로예요")
        conn_cls = http.client.HTTPSConnection if self.url.scheme == "https" else http.client.HTTPConnection
        conn = conn_cls(self.url.hostname, self.url.port, timeout=310 if stream else 60)
        headers = {"Accept": "text/event-stream" if stream else "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        payload = None
        if body is not None:
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            conn.request(method, path, body=payload, headers=headers)
            return conn, conn.getresponse()
        except Exception:
            conn.close()
            raise

    def json(self, method, path, body=None):
        conn, response = self.open(method, path, body)
        try:
            if not 200 <= response.status < 300:
                raise ProbeError(f"HTTP_{response.status}")
            return json.loads(response.read())
        finally:
            conn.close()


def events(response, deadline, connection):
    """LF/CRLF, 여러 data 행, heartbeat를 구분해 완성된 이벤트만 내보내요."""
    name, data = "message", []
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError()
        if connection.sock:
            connection.sock.settimeout(remaining)
        raw = response.readline(1024 * 1024)
        if not raw:
            return  # 빈 줄로 완성되지 않은 마지막 조각은 이벤트로 세지 않아요.
        line = raw.decode("utf-8").rstrip("\r\n")
        if not line:
            if data:
                yield name, json.loads("\n".join(data))
            name, data = "message", []
        elif not line.startswith(":"):
            field, sep, value = line.partition(":")
            if sep and value.startswith(" "):
                value = value[1:]
            if field == "event":
                name = value
            elif field == "data":
                data.append(value)


def measure(client, child_id, index, run_id, metadata):
    row = dict.fromkeys(FIELDS, "")
    row.update(metadata, run_id=run_id, case=index, server=client.origin,
               event_count=0, outcome="failed", sent_at_utc=datetime.now(timezone.utc).isoformat())
    start = time.monotonic()
    conn = None
    try:
        conn, response = client.open("POST", "/api/v1/requests", {
            "client_request_id": str(uuid.uuid4()), "type": "inquiry",
            "body": f"[TEST] {QUESTIONS[index - 1]}", "child_id": child_id,
            "previous_request_id": None,
        })
        row["post_status"] = response.status
        row["trace_id"] = response.getheader("X-Request-ID", "")
        if response.status not in (200, 202):
            raise ProbeError(f"POST_HTTP_{response.status}")
        accepted = json.loads(response.read())["request"]
        row["request_id"] = str(uuid.UUID(accepted["id"]))
        path = accepted["stream_url"]
        if path != f"/api/v1/requests/{row['request_id']}/stream":
            raise ProbeError("UNEXPECTED_STREAM_URL")
        conn.close()
        conn = None
        conn, response = client.open("GET", path, stream=True)
        row["stream_status"] = response.status
        if response.status != 200:
            raise ProbeError(f"STREAM_HTTP_{response.status}")
        if "text/event-stream" not in response.getheader("Content-Type", ""):
            raise ProbeError("INVALID_CONTENT_TYPE")
        for name, data in events(response, time.monotonic() + 310, conn):
            elapsed = round(time.monotonic() - start, 6)
            row["event_count"] += 1
            if not row["first_event"]:
                row.update(first_event=name, first_event_s=elapsed)
            row.update(last_event=name, last_event_s=elapsed)
            if name == "done":
                row.update(request_status=data.get("request_status", ""), outcome="done")
                break
            if name == "error":
                row["error_code"] = data.get("error", {}).get("code", "SSE_ERROR")
                break
        else:
            row["error_code"] = "EOF_WITHOUT_TERMINAL"
    except ProbeError as exc:
        row["error_code"] = str(exc)
    except Exception as exc:
        row["error_code"] = type(exc).__name__
    finally:
        if conn:
            conn.close()
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", help="배포 서버의 http(s) 원점")
    parser.add_argument("accounts", type=Path, help="시험 원 보호자 계정 JSON")
    parser.add_argument("--output", type=Path, default=Path("sse.csv"))
    args = parser.parse_args()
    password = os.environ.get("QA_PASSWORD")
    if not password:
        raise ProbeError("QA_PASSWORD 환경 변수가 필요해요")
    config = json.loads(args.accounts.read_text(encoding="utf-8"))
    if not isinstance(config, dict) or set(config) != {"login_id", "child_id", "org_id"}:
        raise ProbeError("계정 파일에는 login_id·child_id·org_id 세 칸만 넣어요")
    child_id, org_id = str(uuid.UUID(config["child_id"])), str(uuid.UUID(config["org_id"]))
    client = Client(args.server)
    # 파일 생성 가능 여부를 첫 접수 전에 확인하고, 기존 결과를 덮어쓰지 않아요.
    with args.output.open("x", encoding="utf-8-sig", newline="") as out:
        writer = csv.DictWriter(out, FIELDS)
        writer.writeheader()
        out.flush()
        login = client.json("POST", "/api/v1/auth/login", {"login_id": config["login_id"], "password": password})
        password = None
        client.token = login.get("access_token")
        if not client.token:
            raise ProbeError("보호자 소속을 선택한 시연 계정을 써 주세요")
        user = login.get("user") or {}
        if user.get("role") != "parent" or user.get("org_id") != org_id:
            raise ProbeError("시험 원의 보호자 계정이 아니에요")
        if not user.get("consents_complete") or child_id not in {c["id"] for c in login.get("children", [])}:
            raise ProbeError("시험 아이 연결과 필수 동의를 확인해 주세요")
        info = client.json("GET", "/api/v1/qa/info")
        qa_org = next((o for o in info["qa_orgs"] if config["login_id"].startswith(o["login_prefix"])), None)
        if not qa_org or qa_org["tag"] == "film":
            raise ProbeError("촬영 원이 아닌 사람별 QA 원 계정을 써 주세요")
        if info["data_backend"] == "db" and (info.get("me") or {}).get("org_name") != qa_org["name"]:
            raise ProbeError("실제 소속이 사람별 QA 원과 달라요")
        switches = info["switches"]
        metadata = {"commit": info.get("commit") or "unknown", "data_backend": info["data_backend"],
                    **{k: switches.get(k, "unknown") for k in ("request_agent", "answer_writer", "daily_note_writer")},
                    "llm_models": json.dumps(switches.get("llm_models", {}), ensure_ascii=False, sort_keys=True)}
        run_id = uuid.uuid4().hex
        failed = 0
        for index in range(1, 21):
            row = measure(client, child_id, index, run_id, metadata)
            writer.writerow(row)
            out.flush()
            failed += row["outcome"] != "done"
            print(f"[TEST] {index}/20 outcome={row['outcome']} events={row['event_count']}", file=sys.stderr)
        print(f"[TEST] 완료: 20건, 실패 {failed}건. done은 AI 처리 구간 종료이며 사람 승인·발송 완료가 아니에요.", file=sys.stderr)
        return 1 if failed else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        # HTTP 응답·계정·비밀번호·토큰을 출력하지 않아요.
        message = str(exc) if isinstance(exc, ProbeError) else type(exc).__name__
        print(f"[TEST] 준비 실패: {message}", file=sys.stderr)
        sys.exit(2)
