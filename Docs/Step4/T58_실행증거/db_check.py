"""[TEST] 주기 점검으로 카드가 생긴 뒤에만 같은 접수 번호로 중복 방지를 확인한다."""
from probe import A, B, Test, dc, time


def main():
    test = Test(A)
    rid = next(r["id"] for r in test.rows if r.get("client_request_id") == "T58-INC-01-db")
    if not (A / "first_sweep.json").exists():
        deadline = time.monotonic() + 330
        while time.monotonic() < deadline:
            if "yuchion.sweep[" in dc("logs", "--no-color", "worker"):
                sample = Test(A)
                sample.path = A / "first_sweep.json"
                sample.rows = []
                sample.detail(rid)
                sample.sql(rid)
                break
            time.sleep(5)
    test.wait(rid, 660, interval=2)
    test.verify(rid)
    assert test.submit("db", expected=200) == rid
    test.verify(rid)
    row = test.rows[-1]
    assert [e["action"] for e in row["events"]].count("agent_requeued") == 1
    external = Test(B)
    original = next(r["id"] for r in external.rows if r.get("client_request_id") == "T58-INC-02-timeout")
    external.verify(original, False)


if __name__ == "__main__":
    main()
