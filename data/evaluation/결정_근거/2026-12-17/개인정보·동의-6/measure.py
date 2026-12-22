import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from app.core import signup

start = datetime(2026, 12, 17, tzinfo=timezone.utc)
delays = (15, 60, 120, 179, 180, 240, 299, 300, 420, 599, 600, 720)
inputs = [(delay, typos) for delay in delays for typos in (0, 1, 2, 3, 5)]

def scenario(delay, typos, minutes, limit):
    with patch.object(signup, "now", return_value=start), patch.object(signup, "SIGNUP_PHONE_MAX_ATTEMPTS", limit):
        row, code = signup.phone_challenge("[TEST]", 0)
        assert row.expires_at == start + timedelta(minutes=5)
        row.expires_at = start + timedelta(minutes=minutes)
        signup.now.return_value = start + timedelta(seconds=delay)
        for i in range(typos+1):
            error = signup.check_phone_code(row, "typo" if i < typos else code)
            if error is None:
                assert row.verified_at is not None
                reason = "verified"
                break
            if error.code in ("CODE_EXPIRED", "LOCKED"):
                reason = error.code
                replacement, _ = signup.phone_challenge("[TEST]", 1)
                assert replacement.created_at == signup.now()
                break
            assert error.code == "CODE_INVALID"
        return dict(delay=delay, typos=typos, attempts=row.attempts, reason=reason,
                    requested_again=reason != "verified")

runs = []
for minutes in (3, 5, 10):
    for limit in (3, 5):
        for repeat in (1, 2):
            cases = [scenario(d, t, minutes, limit) for d, t in inputs]
            n = sum(c["requested_again"] for c in cases)
            summary = dict(minutes=minutes, limit=limit, repeat=repeat,
                           expired=sum(c["reason"] == "CODE_EXPIRED" for c in cases),
                           locked=sum(c["reason"] == "LOCKED" for c in cases),
                           reissued=n, total=len(cases), percent=round(100*n/len(cases), 1))
            assert len(cases) == 60 and n == summary["expired"] + summary["locked"]
            if repeat == 2:
                assert runs[-1]["cases"] == cases
            runs.append(dict(summary=summary, cases=cases))
Path(__file__).with_name("results.json").write_text(json.dumps(runs, indent=1)+"\n")
print("[TEST]", [r["summary"] for r in runs[::2]])
