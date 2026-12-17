import os
import json
from dataclasses import replace
from itertools import product
from pathlib import Path
import httpx
from app.core import kakao
from app.core.errors import ApiError

uri = "https://example.invalid/return"
kakao.settings = replace(kakao.settings, kakao_provider="kakao", kakao_redirect_uris=(uri,))
state = kakao.authorize_url(uri)["state"]

class Delay:
    def __init__(self, limit, first, second):
        self.limit, self.first, self.second = limit, first, second
        self.calls = []

    def reply(self, step, delay, timeout, body):
        assert timeout == 10
        self.calls.append(step)
        if delay > self.limit:
            raise httpx.ReadTimeout("simulated")
        return httpx.Response(200, json=body, request=httpx.Request("GET", uri))

    def post(self, url, *, timeout, data):
        return self.reply("token", self.first, timeout, {"access_token": "dummy"})

    def get(self, url, *, timeout, headers):
        return self.reply("profile", self.second, timeout, {"id": 1, "kakao_account":{"profile":{"nickname":"가상"}}})

rows = []
for limit, first, second in product([5, 10], [1, 4, 6, 9, 11], [1, 4, 6, 9, 11]):
    http = Delay(limit, first, second)
    try:
        kakao.identity("dummy", uri, state, http=http)
        result = "complete"
    except ApiError as e:
        assert e.status == 503
        result = http.calls[-1]
    rows.append(dict(limit_s=limit, token_s=first, profile_s=second, result=result))
summary = {n: {r: sum(t["limit_s"] == n and t["result"] == r for t in rows)
               for r in ("complete","token","profile")} for n in (5,10)}
(Path(os.environ.get("EVIDENCE_OUTPUT_DIR", Path(__file__).parent)) / "results.json").write_text(json.dumps(dict(summary=summary,rows=rows), indent=2)+"\n")
print("[TEST]", summary)
