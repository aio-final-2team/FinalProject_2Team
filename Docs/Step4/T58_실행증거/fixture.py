"""[TEST] 로컬 Chat Completions 대역. 요청 내용과 인증 헤더는 기록하지 않는다."""
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

mode = "ok"
calls = []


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
        global mode
        raw = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path in ("/ok", "/hold", "/timeout"):
            mode = self.path[1:]
            print("[TEST] mode", mode)
            return self.reply(mode)
        if self.path != "/v1/chat/completions":
            return self.send_error(404)
        req = json.loads(raw)
        payload = json.loads(req["messages"][-1]["content"])
        role = "checker" if "draft" in payload else "writer"
        state = mode
        n = len(calls) + 1
        calls.append([n, role, state])
        print("[TEST] POST", self.path, n, role, state)
        if state == "timeout":
            self.connection.settimeout(45)
            if not self.connection.recv(1):
                print("[TEST] client disconnected without response", n)
            return
        deadline = time.monotonic() + 25
        while mode == "hold" and time.monotonic() < deadline:
            time.sleep(.05)
        if role == "checker":
            answer = {"passed": True, "issues": []}
        else:
            chunk = next(c for c in payload["chunks"] if c.get("chunk_id") is not None)
            quote = chunk["content"].strip()[:60]
            answer = {"text": quote, "evidence": [{"chunk_id": chunk["chunk_id"], "quote": quote}],
                      "no_evidence": False, "conflict": False}
        print("[TEST] HTTP 200", n, role)
        self.reply({"id": f"fixture-{n}", "object": "chat.completion", "model": req["model"],
                    "created": int(time.time()), "choices": [{"index": 0, "finish_reason": "stop",
                    "message": {"role": "assistant", "content": json.dumps(answer)}}]})


ThreadingHTTPServer(("", 8080), Handler).serve_forever()
