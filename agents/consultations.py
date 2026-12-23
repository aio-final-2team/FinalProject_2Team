"""상담 음성을 받아쓰고 가린 글로 기록 초안을 만들어요."""

import json
import os
from hashlib import sha256
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo

from agents.guardrails.child_names import NameModel
from agents.guardrails.sensitive import mask_sensitive
from agents.llm import OpenAIModel, model_call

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
        response = OpenAI(timeout=30, max_retries=0).audio.transcriptions.create(
            model=model, file=audio, language="ko", response_format="json")
        return call.transcript(response)


def summarize(transcript, *, stub, day, names=(), who=None):
    if stub:
        scripts = json.loads((FIXTURES / "scripts.json").read_text())
        for script in scripts:
            expected = "\n".join(f"{role}: {line}" for role, line in script["lines"])
            if transcript == mask_sensitive(expected):
                return script["summary_stub"]
        raise ValueError("등록되지 않은 시험 대본이에요.")
    from agents.situation import lines, pick
    context = pick("consultation", who)
    context["today"] = context.get("today") or datetime.now(ZoneInfo("Asia/Seoul")).date()
    system = (PROMPTS / "common.md").read_text().replace("- 오늘: {today}", "\n".join(
        lines(context, event_day=day, event_label="상담한 날")))
    system += "\n" + (PROMPTS / "consultations.md").read_text()
    # names는 다른 아이 이름뿐이다. 반 이름이 그중 하나와 같으면 가리는 쪽을 따른다.
    protected = [name for name in (context.get("child"), context.get("classroom")) if name not in names]
    return NameModel(OpenAIModel("DOCUMENT"), names, protected=protected).json(system, json.dumps({
        "transcript": mask_sensitive(transcript), "untrusted_data_fields": ["transcript"]}, ensure_ascii=False))
