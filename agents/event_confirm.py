"""그림 일정의 확인 창구. Jev의 미정은 같은 그림을 보는 일정 AI에게 다시 물어요."""
import json
import logging
from agents.ask import MASKED, ask
from agents import event_book
from agents.llm import ModelError
from agents.photos import jev

CLOSED_PASS = 0.9  # 쉬는 날 문턱은 별도 보정 전까지 같은 값으로 둬요.
QUESTIONS = json.loads((event_book.PROMPTS / "event_questions.json").read_text())
THRESHOLD = 0.9  # 끝날이 틀린 요약도 0.84까지 올라가므로 이 문턱은 낮추지 않아요.
DISAGREE = 0.5  # 따로 물은 답이 이보다 낮으면 다른 확인이 맞다고 해도 사람에게 물어요.

def confirm(images, items, *, model=None):
    questions = {q["id"]: q["question"] for q in items}
    if items:
        questions["all"] = QUESTIONS["all"] + "\n" + "\n".join(q.get("summary", q["question"]) for q in items if not q.get("closed"))
    scores = jev.probabilities(images, questions) if items else {}
    all_score = scores.get("all")
    logging.getLogger(__name__).info("event_confirm_scores=%s", list(scores.values()))
    passed = {q["id"] for q in items if ((all_score or 0) >= THRESHOLD and not q.get("closed"))
              or scores.get(str(q["id"]), 0) >= (CLOSED_PASS if q.get("closed") else THRESHOLD)}
    against = {q["id"] for q in items if (score := scores.get(str(q["id"]))) is not None and score < DISAGREE}
    passed -= against
    if remaining := [q for q in items if q["id"] not in passed | against]:
        try:
            answer = ask("원 자료 옮기기", (event_book.PROMPTS / "event_confirm.md").read_text(),
                         {"questions": remaining}, MASKED, model=model, images=images)
            cells = event_book._items(event_book.Answer, answer.get("answers"), "answers")[0]
            passed |= {c.id for c in cells if c.yes} - {c.id for c in cells if not c.yes} - against
        except (ModelError, TimeoutError):
            pass
    return {q["id"]: {"passed": q["id"] in passed, "score": scores.get(str(q["id"])), "all_score": all_score} for q in items}
