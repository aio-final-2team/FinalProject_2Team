"""[TEST] 외부 API가 응답하지 않는 동안 원래 SDK와 재시도 설정을 유지한다."""
from probe import API, B, FIX, Test, http, time


def main():
    test = Test(B)
    assert not test.rows, "새 출력 폴더 필요"
    control = test.submit("before")
    test.wait(control, 30)
    test.verify(control)
    start = len(http(FIX)[1])
    assert http(FIX + "/timeout", {}) == (200, "timeout")
    test.mark("timeout_on")
    try:
        rid = test.submit("timeout")
        previous = []
        deadline = time.monotonic() + 150
        while time.monotonic() < deadline:
            calls = http(FIX)[1][start:]
            if calls != previous:
                test.mark("calls", calls=calls)
                test.detail(rid)
                previous = calls
            if test.detail(rid, False).get("status") == "awaiting_review":
                break
            time.sleep(1)
        test.detail(rid)
        card = test.verify(rid, False)
        code, data = http(API + "/api/v1/cards/" + card["id"] + "/decisions",
                          dict(version=card["version"], decision="approve"), test.teacher, test.incident)
        test.mark("approve", http=code, card=card["id"], error=data.get("error"))
        assert code == 409 and data["error"]["code"] == "INVALID_TRANSITION"
        test.verify(rid, False)
    finally:
        assert http(FIX + "/ok", {}) == (200, "ok")
        test.mark("timeout_off")
    new = test.submit("after")
    test.wait(new, 45)
    test.verify(new)
    test.verify(rid, False)


if __name__ == "__main__":
    main()
