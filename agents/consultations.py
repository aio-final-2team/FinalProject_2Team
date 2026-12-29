"""상담 음성을 받아쓰고 가린 글로 기록 초안을 만들어요."""

import json
import os
from hashlib import sha256
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

from agents.guardrails.sensitive import mask_sensitive
from agents.ask import About, ask
from agents.llm import model_call

FIXTURES = Path(__file__).resolve().parents[1] / "data/fixtures/kg-demo-01/consult_audio"
PROMPTS = Path(__file__).with_name("prompts")
STUB_AUDIO_ERROR = "시험용 분석(stub)은 등록된 시험 음성만 읽어요."


def registered(data):
    """시험용 분석에서 음성 해시로 대본을 찾아요."""
    digest = sha256(data).hexdigest()
    return next((s for s in json.loads((FIXTURES / "scripts.json").read_text()) if s["sha256"] == digest), None)


def transcribe(path, *, stub):
    if stub:
        script = registered(path.read_bytes())
        if script is None:
            raise ValueError(STUB_AUDIO_ERROR)
        return "\n".join(f"{role}: {line}" for role, line in script["lines"])
    from openai import OpenAI
    model = os.getenv("LLM_MODEL_TRANSCRIBE") or "gpt-4o-mini-transcribe"
    with path.open("rb") as audio, model_call(model, "TRANSCRIBE", audio=audio) as call:
        # 받아쓴 글은 한 번에 2,000토큰까지라 긴 상담은 뒤가 잘려요. 서버가 말이 쉬는 자리에서 나눠 받아쓰게 해요(chunking_strategy).
        # 30분 화상 녹음(32kbps, 약 7MB)이 끝나도록 기다리는 시간도 크기에 맞춰요. 일이 멈춘 것으로 보는 5분보다는 짧게 둬요.
        size = os.fstat(audio.fileno()).st_size
        response = OpenAI(timeout=min(280, 30 + size / 32_000), max_retries=0).audio.transcriptions.create(
            model=model, file=audio, language="ko", response_format="json", chunking_strategy="auto")
        return call.transcript(response)


def summarize(transcript, *, stub, day, names=(), who=None, model=None):
    if stub:
        scripts = json.loads((FIXTURES / "scripts.json").read_text())
        known = {mask_sensitive("\n".join(f"{role}: {line}" for role, line in s["lines"])): s["summary_stub"] for s in scripts}
        if transcript in known:
            return known[transcript]
        # 이어 녹음한 상담은 등록된 두 대본을 이은 글이에요.
        for front, first in known.items():
            last = known.get(transcript.removeprefix(front + "\n"))
            if last:
                return {**{key: first[key] + last[key] for key in ("parent_concerns", "agreed_actions", "sensitive_mentions")},
                        "summary": first["summary"] + "\n" + last["summary"], "follow_up_date": last["follow_up_date"] or first["follow_up_date"]}
        raise ValueError("등록되지 않은 시험 대본이에요.")
    from agents.situation import lines, pick
    context = pick("consultation", who)
    context["today"] = context.get("today") or datetime.now(ZoneInfo("Asia/Seoul")).date()
    system = (PROMPTS / "common.md").read_text().replace("- 오늘: {today}", "\n".join(
        lines(context, event_day=day, event_label="상담한 날")))
    system += "\n" + (PROMPTS / "consultations.md").read_text()
    about = About(names, (context.get("child"), context.get("classroom")))
    return ask("상담 요약", system, {"transcript": mask_sensitive(transcript), "untrusted_data_fields": ["transcript"]}, about, model=model)


MAX_CHANGES = 5


def changes(lines, name, *, model=None):
    """지난 알림장 줄에서 상담 때 꺼낼 만한 모습을 골라요. lines는 날마다 한 줄인 {date, text}예요.
    적어 준 날짜가 자료에 없거나 하루뿐이면 담임이 확인할 수 없는 말이라 버려요."""
    days = {row["date"] for row in lines}
    if len(days) < 2:
        return []
    answer = ask("상담 변화 찾기", (PROMPTS / "consult_changes.md").read_text(),
                 {"lines": lines, "untrusted_data_fields": ["lines"]}, About((name,)), model=model)
    found = []
    for item in answer["changes"]:
        text, dates = " ".join(item["text"].split()), sorted(set(item["dates"]))
        if text and len(dates) > 1 and days.issuperset(dates):
            found.append(dict(text=mask_sensitive(text), dates=dates))
    if answer["changes"] and not found:
        raise ValueError("근거 날짜가 맞는 말이 없어요")
    return found[:MAX_CHANGES]
