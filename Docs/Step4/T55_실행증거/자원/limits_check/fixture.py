"""[TEST] 본문·헤더를 남기지 않는 로컬 모델. 일정표 검색 한 번과 근거 인용을 수행한다."""
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import time

calls = Counter()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, obj):
        data = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.reply(calls)

    def do_POST(self):
        if self.path != "/v1/chat/completions":
            return self.send_error(404)
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        p = json.loads(req["messages"][-1]["content"])
        if "draft" in p:
            role, answer = "checker", {"passed": True, "issues": []}
        elif "tools" in p:
            args = dict(doc_type="schedule", query="12월 재롱잔치 준비물 흰 양말")
            role, answer = "gather", dict(calls=[dict(tool="documents", args=args)], done=True)
        elif "request_type" in p:
            role, answer = "supervisor", dict(topic_key="belongings", urgency="normal", risk_level="normal",
                                              risk_category=None, risk_reason=None, out_of_scope_kind=None, intent="ask")
        else:
            chunks = [c for c in p["chunks"] if c.get("chunk_id")]
            c = next((c for c in chunks if "흰 양말" in c["content"]), chunks[0])
            quote = c["content"].strip()[:60]
            role, answer = "writer", dict(text=quote, evidence=[dict(chunk_id=c["chunk_id"], quote=quote)],
                                          no_evidence=False, conflict=False)
        calls[role] += 1
        self.reply(dict(id=f"fixture-{sum(calls.values())}", object="chat.completion", model=req["model"],
                        created=int(time.time()), choices=[dict(index=0, finish_reason="stop",
                        message=dict(role="assistant", content=json.dumps(answer)))]))


ThreadingHTTPServer(("", 8080), Handler).serve_forever()
