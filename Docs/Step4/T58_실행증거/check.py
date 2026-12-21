"""[TEST] 저장된 파일만 읽어 시간과 결과를 다시 계산한다."""
from logs import A, B, read, stamp


def audit(folder):
    data = read(folder, "run")
    rows = data["observations"]
    ids = [r["id"] for r in rows if r["step"] == "submit" and r["http"] == 202]
    log = (folder / "docker.log").read_text().splitlines()
    assert all(line.startswith("[TEST] " + data["incident"]) for line in log)
    target = ids[1]
    snapshots = [r for r in rows if r["step"] == "sql" and r["id"] == target]
    last = snapshots[-1]
    actions = [event["action"] for event in last["events"]]
    assert last["requests"] == last["messages"] == len(last["cards"]) == 1
    assert last["replies"] == last["approvals"] == 0 and actions.count("checked") == 1
    assert last["notifications"] == ["new_card"]
    assert last["cards"][0]["assigned"]
    for name in ("waiting", "recheck"):
        assert (folder / f"{name}.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        screen = read(folder, name)
        assert screen["incident"] == data["incident"]
        results = [r["result"] for r in screen["responses"]]
        assert results[0]["request_id"] == target
        if name == "waiting":
            assert results[0]["status"] == "received"
        else:
            assert [r["request_id"] for r in results] == ids[1:]
            for result in results:
                card = next(r["cards"][0] for r in reversed(rows)
                            if r["step"] == "sql" and r["id"] == result["request_id"])
                assert result["http"] == 200 and result["card_id"] == card["id"]
                assert result["status"] == "awaiting_review" and result["card_status"] == "pending"
                assert result["check_result"] == card["check"] and result["text_length"] == card["length"]
                assert result["evidence"] == card["sources"]
    if folder == A:
        start = next(r["at"] for r in rows if r["step"] == "stop_db")
        failure = next(r for r in rows if r.get("http") == 500)
        assert failure["error"]["code"] == "INTERNAL_ERROR"
        assert any("OperationalError" in line and "worker" in line for line in log)
        assert any(r.get("response") == [200, {"status": "ok"}] for r in rows)
        assert snapshots[0]["cards"] == [] and actions.count("agent_requeued") == 1
        assert any(r["step"] == "submit" and r["http"] == 200 and r["id"] == target for r in rows)
        assert snapshots[-2]["cards"] == last["cards"]
        detected = failure["at"]
    else:
        start = next(r["at"] for r in rows if r["step"] == "timeout_on")
        drops = [line.split()[3] for line in log if "client disconnected without response" in line]
        assert len(drops) == sum("writer timeout" in line for line in log) == 3
        detected = drops[0]
        assert all(r["cards"] == last["cards"] for r in snapshots)
        assert last["cards"][0]["check"]["passed"] is False and last["cards"][0]["length"] == 0
        assert "agent_requeued" not in actions
        assert any(r["step"] == "approve" and r["http"] == 409 and
                   r["error"]["code"] == "INVALID_TRANSITION" for r in rows)
    ok = next(r for r in rows if r["step"] == "sql" and r["id"] == ids[-1] and r["cards"])
    card = ok["cards"][0]
    assert card["check"]["passed"] and card["length"] > 0 and card["sources"] > 0
    elapsed = (stamp(ok["at"]) - stamp(detected)).total_seconds()
    print("[TEST]", data["incident"], "detection_s", round((stamp(detected) - stamp(start)).total_seconds(), 3),
          "recheck", ok["at"], "recovery_s", round(elapsed, 3))
    return elapsed


if __name__ == "__main__":
    print("[TEST] service_mean_s", round((audit(A) + audit(B)) / 2, 3))
