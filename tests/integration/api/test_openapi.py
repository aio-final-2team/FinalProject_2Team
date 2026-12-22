"""계약 생성물과 문서의 API를 대조한다."""

import json
from pathlib import Path
import re

import yaml

from app.main import app

ROOT = Path(__file__).resolve().parents[3]


def test_contract_matches_application():
    assert yaml.safe_load((ROOT / "contracts/openapi.yaml").read_text()) == app.openapi()
    assert set(app.openapi()["components"]["schemas"]["NoteLine"]["properties"]["key"]["enum"]) == {
        "day", "meal", "medication", "pickup", "supplies", "child", "inquiry"}
    # 투약·귀가는 별도 교직원 목록이지만, 긴급하면 원장 보고 카드가 받은함에 올라요.
    assert app.openapi()["components"]["schemas"]["CardItem"]["properties"]["request_type"]["anyOf"][0]["enum"] == [
        "inquiry", "consultation", "complaint", "medication", "pickup"]
    for target in ("classrooms/{classroom_id}", "organizations/{org_id}"):
        schema = app.openapi()["paths"][f"/api/v1/{target}/posts"]["post"]["requestBody"]["content"][
            "multipart/form-data"]["schema"]
        assert schema["properties"]["files"]["maxItems"] == 10


def test_all_documented_endpoints_exist(client):
    doc = (ROOT / "Docs/Step2/API_설계_문서.md").read_text().split("## 2. API 목록")[1].split("## 3.")[0]
    endpoints = re.findall(r"\|\s*\d+\s*\|\s*(GET|POST|PUT|PATCH|DELETE)\s*\|\s*`([^`]+)`", doc)
    assert len(endpoints) >= 55
    contract = client.get("/openapi.json").json()
    assert contract == json.loads(json.dumps(app.openapi()))
    for method, path in endpoints:
        assert method.lower() in contract["paths"][path]
    for path in contract["paths"]:
        if path.endswith("/stream"):
            assert "text/event-stream" in contract["paths"][path]["get"]["responses"]["200"]["content"]


def test_request_and_card_contract_for_existing_clients():
    schemas = app.openapi()["components"]["schemas"]
    for name in ("RequestCreateIn", "RequestItem", "StaffRequestItem", "RequestView"):
        assert schemas[name]["properties"]["type"]["enum"] == [
            "inquiry", "consultation", "complaint", "medication", "pickup"]
    for name in ("CardItem", "CardView"):
        assert schemas[name]["properties"]["kind"]["enum"] == [
            "reply_draft", "consult_slots", "director_report", "needs_info", "daily_note", "rule_proposal"]

    required = {
        "RequestCreateIn": {"client_request_id", "type", "body", "child_id"},
        "RequestAcceptedOut": {"request"},
        "RequestAccepted": {"id", "status", "stream_url"},
        "RequestList": {"total", "page", "size", "items"},
        "RequestItem": {"id", "type", "title", "status", "status_label", "updated_at", "next_action"},
        "RequestDetailOut": {"request", "messages", "timeline"},
        "RequestView": {"id", "type", "title", "status", "status_label", "missing_fields", "created_at", "updated_at"},
        "CardList": {"total", "page", "size", "items", "counts", "type_counts"},
        "CardDetail": {"card", "request", "messages", "evidence", "warnings", "parent_choices", "rule",
                       "director_instruction", "timeline"},
        "CardItem": {"id", "kind", "status", "status_label", "version", "request_id", "child_id", "child_name",
                     "requester_name", "request_type", "title", "urgency", "risk_level", "risk_category", "is_urgent",
                     "repeat_count", "check", "parent_choice_count", "classroom", "assignee", "due_at", "is_delayed",
                     "hold_until"},
        "CardView": {"id", "status", "version", "kind", "summary", "draft", "check_result", "check_attempts"},
    }
    required["StaffRequestList"] = required["RequestList"]
    required["StaffRequestItem"] = required["RequestItem"] | {
        "classroom_id", "child_id", "child_name", "requester_name", "answered_by"}
    for name, fields in required.items():
        assert set(schemas[name]["required"]) == fields, name


def test_staff_reviews_use_separate_schemas():
    paths = app.openapi()["paths"]
    schemas = app.openapi()["components"]["schemas"]
    listing = paths["/api/v1/staff/reviews"]["get"]
    decision = paths["/api/v1/staff/reviews/{id}/decisions"]["post"]
    assert set(listing["responses"]) == {"200", "401", "403", "422"}
    assert set(decision["responses"]) == {"200", "401", "403", "404", "409", "422"}
    for body, name in ((listing["responses"]["200"], "ReviewList"), (decision["requestBody"], "ReviewDecision"),
                       (decision["responses"]["200"], "ReviewResult")):
        assert body["content"]["application/json"]["schema"] == {"$ref": f"#/components/schemas/{name}"}
    assert schemas["ReviewList"]["properties"]["items"]["items"] == {"$ref": "#/components/schemas/StaffReview"}
    assert set(schemas["StaffReview"]["required"]) == {"id", "version", "kind", "reason", "target", "allowed_actions"}
    assert {"child_name", "request_preview", "event_check"} <= set(schemas["StaffReview"]["properties"])
    assert schemas["StaffReview"]["properties"]["event_check"]["anyOf"][0] == {"$ref": "#/components/schemas/EventReview"}
    assert set(schemas["EventReview"]["required"]) == {"document_id", "document_title", "conflicts"}
    assert set(schemas["ReviewDecision"]["required"]) == {"version", "action"}
    assert schemas["ReviewDecision"]["properties"]["action"]["enum"] == ["confirm", "recheck", "create_followup"]
    assert set(schemas["ReviewResult"]["required"]) == {"id", "version", "action", "followup_request_id"}
