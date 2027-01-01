"""찾아 둔 후보가 물음에 정말 맞는지 Jev에 하나씩 물어 확률을 받아요. 글은 만들지 않아요.

낱말과 뜻이 비슷한 것과 답이 되는 것은 달라요. "11월 오후 간식"을 물으면 "11월 오전 간식"의 답이 가장 비슷하게 나와요.
부르는 쪽이 이름과 연락처를 가려서 넘겨요. 키가 없거나 실패하면 None이라, 부른 쪽이 원래 순서를 그대로 써요.
"""

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from time import monotonic

import httpx

from agents.ask import _without_connection
from agents.llm import keep_trace, model_call
from agents.photos.jev import MODEL

BATCH, LANES, TIMEOUT, COOLDOWN = 24, 4, 4.0, 30.0
_down_until = 0.0
ANSWERS = ("A parent or teacher of a Korean kindergarten asks `question`. Does `docs.{key}` contain the information that answers it, "
           "or the rule the kindergarten would follow to answer it? Paraphrases and indirect wording count. The same topic without the "
           "answer is no. When a general rule and a notice for one past date both match, the general rule is yes and the past notice is "
           "no unless the question names that date.")
REUSABLE = ("A parent sends `question` to a Korean kindergarten. `docs.{key}` is an answer a teacher approved earlier for an earlier "
            "question. Could the approved answer be sent as is and fully and correctly answer the new `question`? If the new question "
            "asks about a different thing, day, month, class, person, price or time, or asks for something the answer does not state, no.")


def enabled():
    return bool(os.getenv("TYPESAFE_API_KEY", "").strip())


def fits(question, docs, instructions):
    """docs와 같은 순서의 확률(0~1). 한 묶음이라도 못 받으면 순서를 반만 믿지 않도록 None이에요."""
    global _down_until
    if not docs or not enabled():
        return None
    _without_connection("자료 순서")
    if monotonic() < _down_until:
        return None
    parts = [range(at, min(at + BATCH, len(docs))) for at in range(0, len(docs), BATCH)]
    started = monotonic()
    try:
        with ThreadPoolExecutor(min(LANES, len(parts)), thread_name_prefix="rerank") as pool:
            found = list(pool.map(keep_trace(lambda part: _ask(question, docs, part, instructions)), parts))
        _down_until = 0.0
        return [value for part in found for value in part]
    except Exception as error:  # noqa: BLE001 - 순서를 다시 못 세워도 찾은 자료로 계속해요
        _down_until = monotonic() + COOLDOWN
        logging.getLogger(__name__).warning("Jev rerank %s %.3fs", type(error).__name__, monotonic() - started)
        return None


def _ask(question, docs, part, instructions):
    keys = [f"d{at}" for at in part]
    payload = {"model": MODEL, "state": {"question": question, "docs": dict(zip(keys, (docs[at] for at in part)))},
               "questions": {key: {"type": "noul", "instructions": instructions.format(key=key)} for key in keys}}
    with model_call(MODEL, "DOCUMENT"):
        response = httpx.post("https://api.typesafe.ai/v1/systemone",
                              headers={"Authorization": f"Bearer {os.environ['TYPESAFE_API_KEY'].strip()}"},
                              json=payload, timeout=TIMEOUT)
        response.raise_for_status()
        values = [response.json()["answers"][key]["noul"] for key in keys]
    if any(type(value) not in (int, float) or not 0 <= value <= 1 for value in values):
        raise ValueError("확률이 아니에요")
    return values
