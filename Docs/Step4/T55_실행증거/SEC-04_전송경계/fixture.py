"""[TEST] 로컬 Chat Completions 대역. 앱이 모델에 보낸 요청 본문을 그대로 모아 둔다. 인증 헤더는 기록하지 않는다."""
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

calls = []


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, obj):
        data = json.dumps(obj, ensure_ascii=False).encode()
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
        raw = self.rfile.read(int(self.headers["Content-Length"])).decode()
        req = json.loads(raw)
        payload = json.loads(req["messages"][-1]["content"])
        if "draft" in payload:
            role, answer = "checker", {"passed": True, "issues": []}
        elif "tools" in payload:  # 자료 찾는 AI: 도구를 부르지 않고 끝내면 앱이 고정 검색으로 이어 간다
            role, answer = "gather", {"calls": [], "done": True}
        elif "request_type" in payload:
            role, answer = "supervisor", {"topic_key": "belongings", "urgency": "normal", "risk_level": "normal",
                                          "risk_category": None, "risk_reason": None, "out_of_scope_kind": None,
                                          "intent": "ask"}
        elif any(c.get("chunk_id") for c in payload.get("chunks", [])):
            chunk = next(c for c in payload["chunks"] if c.get("chunk_id"))
            quote = chunk["content"].strip()[:60]
            role, answer = "writer", {"text": quote, "evidence": [{"chunk_id": chunk["chunk_id"], "quote": quote}],
                                      "no_evidence": False, "conflict": False}
        else:
            role, answer = "other", {}
        calls.append(dict(n=len(calls) + 1, role=role, model=req["model"], body=raw))
        print("[TEST] POST", len(calls), role, flush=True)
        self.reply({"id": f"fixture-{len(calls)}", "object": "chat.completion", "model": req["model"],
                    "created": int(time.time()), "choices": [{"index": 0, "finish_reason": "stop",
                    "message": {"role": "assistant", "content": json.dumps(answer, ensure_ascii=False)}}]})


ThreadingHTTPServer(("", 8080), Handler).serve_forever()
