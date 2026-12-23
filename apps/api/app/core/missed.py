"""반 보호자가 못 본 글을 열면 세 줄 요약과 원 일정에 겹치는 모임을 받아요."""

import json
from datetime import timedelta
from pathlib import Path

import agents
from agents.guardrails.child_names import NameModel
from agents.guardrails.sensitive import mask_sensitive
from agents.llm import OpenAIModel
from app.core.schedule import KST

# 저장소와 api 이미지에서 폴더 깊이가 달라서 agents 패키지 위치로 찾아요.
PROMPT = Path(agents.__file__).resolve().parent / "prompts" / "documents.md"
POST_LIMIT = 50


def summary(posts, saved, names=()):
    key = ":".join(str(p["id"]) for p in posts)
    if not posts:
        return key, [], "empty"
    if saved.get("cache_key") == key and saved.get("summary") is not None:
        return key, saved["summary"], "ok"
    try:
        prompt = PROMPT.read_text(encoding="utf-8").split("## 놓친 얘기\n", 1)[1].split("\n## 입력", 1)[0]
        payload = [{"id": str(p["id"]), "body": mask_sensitive(p["body"])} for p in posts]
        answer = NameModel(OpenAIModel("DOCUMENT", retry_delays=()), names).json(prompt, json.dumps({"posts": payload}, ensure_ascii=False))
        lines = answer["summary"]
        if not isinstance(lines, list) or len(lines) != 3 or any(
                not isinstance(line, str) or not line.strip() or "\n" in line or "\r" in line for line in lines):
            raise ValueError("요약은 세 줄이어야 해요")
        return key, [mask_sensitive(line.strip()) for line in lines], "ok"
    except Exception:  # 요약 실패 때도 글 개수와 모임 겹침은 보여 줘요.
        return key, [], "summary_failed"


def conflicts(user, meetups, read_at, calendar):
    slots = [(m, s) for m in meetups if m["status"] != "cancelled" and (read_at is None or m["created_at"] > read_at)
             for s in m["slots"] if m["status"] == "open" or s["id"] == m["fixed_slot_id"]]
    if not slots:
        return []
    events = calendar.listing(user, min(s["start_at"].astimezone(KST).date() for _, s in slots),
                              max(s["end_at"].astimezone(KST).date() for _, s in slots))["items"]
    # 원 일정에 시각 근거가 없어서 반 모임 후보와 같이 행사 날짜 전체를 비교해요.
    return [{"meetup_id": m["id"], "title": m["title"], "slot_id": s["id"], "start_at": s["start_at"],
             "end_at": s["end_at"], "events": hits} for m, s in slots if (hits := [e for e in events
             if e["date"] <= (s["end_at"].astimezone(KST) - timedelta(microseconds=1)).date()
             and (e["end_date"] or e["date"]) >= s["start_at"].astimezone(KST).date()])]
