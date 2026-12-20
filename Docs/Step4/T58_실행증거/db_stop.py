"""[TEST] 요청을 쓰는 동안 DB 중지. beat는 손대지 않는다."""
from probe import A, API, FIX, Test, dc, http, time


def main():
    test = Test(A)
    assert not test.rows, "새 출력 폴더 필요"
    control = test.submit("baseline")
    test.wait(control, 45)
    test.verify(control)
    assert http(FIX + "/hold", {}) == (200, "hold")
    rid = test.submit("db")
    for _ in range(100):
        calls = http(FIX)[1]
        if calls and calls[-1][1:] == ["writer", "hold"]:
            break
        time.sleep(.1)
    else:
        raise TimeoutError("writer")
    test.mark("in_flight", call=calls[-1])
    test.detail(rid)
    test.mark("stop_db")
    dc("stop", "db")
    test.mark("stopped")
    error = test.detail(rid)
    test.mark("health", response=http(API + "/health"))
    http(FIX + "/ok", {})
    for _ in range(30):
        logs = dc("logs", "--no-color", "--tail", "180", "worker")
        if "raised unexpected" in logs and "OperationalError" in logs:
            test.mark("worker_failed")
            break
        time.sleep(.5)
    test.mark("start_db")
    dc("start", "db")
    for _ in range(25):
        if test.detail(rid)["http"] == 200:
            break
        time.sleep(.5)
    assert error["http"] == 500
    assert not test.sql(rid)["cards"]


if __name__ == "__main__":
    main()
