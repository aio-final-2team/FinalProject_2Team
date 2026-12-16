"""확대 시험에서 가짜 모델만 보완해요. 실행 방법은 CASES_REVIEW.md에 있어요."""

import argparse
import json
import re
import sys
from pathlib import Path
from unittest.mock import patch

from agents.guardrails.sensitive import mask_sensitive
from tools.eval_compare import env, run

FOLDER = Path(__file__).resolve().parents[1]
ORIGINAL = run.Offline.json


def offline_json(self, system, user):
    """사건 입력·등록된 자료만 써요. 정답표와 모델 점수는 읽지 않아요."""
    data = json.loads(user)
    if "transcript" in data and data["transcript"] in EXTRA_SCRIPTS:
        # 기존 음성용 대역에 없는 글 대본은 첫 발언만 옮겨 카드 형식을 시험해요.
        return dict(summary=data["transcript"].splitlines()[0], parent_concerns=[],
                    agreed_actions=[], sensitive_mentions=[], follow_up_date=None)

    action = ORIGINAL(self, system, user)
    if "jobs" not in data or "tool" not in action:
        return action
    name, args = action["tool"], action["args"]
    body = data["body"]
    if name == "event_check" and not args["query"]:
        topic = next(word for word in TOPICS if word in body)
        args["query"] = topic + (" 총연습" if "총연습" in body else "")
    elif name == "documents":
        # 대역이 긴 질문 전체를 검색어로 넘기지 않게 해요.
        from app.modules.documents.tools import MAX_QUERY

        if len(args["query"]) > MAX_QUERY:
            args["query"] = max(body.split(), key=len).strip(".,?!")[:MAX_QUERY]
    elif name == "consult_slots" and not re.search(r"\d{4}-\d\d-\d\d", body):
        today = re.search(r"오늘: (\d{4}-\d\d-\d\d)", system)[1]
        date = re.search(r"(\d{1,2})월\s*(\d{1,2})일", body)
        args["date"] = f"{today[:4]}-{int(date[1]):02}-{int(date[2]):02}" if date else today
    return action


if __name__ == "__main__":
    # 행사 낱말은 새 일정표·통신문의 절 제목과 표에서 읽어요.
    words = set()
    for source in FOLDER.glob("parts/*/seed/docs/*.md"):
        if not re.match(r"B[0-9]+-(NT|SC)-", source.name):
            continue
        for line in source.read_text().splitlines():
            if line.startswith("## ") or line.startswith("| 12/"):
                words.update(re.findall(r"[가-힣]{3,}", line))
    TOPICS = sorted(words - {"별빛반", "햇님반", "총연습"}, key=lambda word: (-len(word), word))
    original = env.transcripts()
    EXTRA_SCRIPTS = {mask_sensitive(v) for k, v in env.transcripts(FOLDER).items() if k not in original}
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="새 JSONL 경로를 지정해요.")
    output = parser.parse_args().output
    argv = [__file__, "--output", str(output), "--folder", str(FOLDER), "--offline",
            "--design", "both", "--reps", "1", "--jobs", "2"]
    with patch.object(sys, "argv", argv), patch.object(run.Offline, "json", offline_json):
        raise SystemExit(run.main())
