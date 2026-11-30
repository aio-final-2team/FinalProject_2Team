"""가상 상담 음성을 받아쓰고 가린 글로 기록 초안을 만들어요."""

import json
import os
from hashlib import sha256
from pathlib import Path

from agents.guardrails.sensitive import mask_sensitive
from agents.llm import OpenAIModel

FIXTURES = Path(__file__).resolve().parents[1] / "data/fixtures/kg-demo-01/consult_audio"
PROMPTS = Path(__file__).with_name("prompts")


def transcribe(path, *, stub):
    if stub:
        digest = sha256(path.read_bytes()).hexdigest()
        for script in json.loads((FIXTURES / "scripts.json").read_text()):
            if script["sha256"] == digest:
                return "\n".join(f"{role}: {line}" for role, line in script["lines"])
        raise ValueError("등록되지 않은 가상 음성이에요.")
    from openai import OpenAI
    with path.open("rb") as audio:
        return OpenAI(timeout=30, max_retries=0).audio.transcriptions.create(
            model=os.getenv("LLM_MODEL_TRANSCRIBE") or "gpt-4o-mini-transcribe",
            file=audio, language="ko", response_format="text")


def summarize(transcript, *, stub, day):
    if stub:
        scripts = json.loads((FIXTURES / "scripts.json").read_text())
        for script in scripts:
            expected = "\n".join(f"{role}: {line}" for role, line in script["lines"])
            if transcript == mask_sensitive(expected):
                return script["summary_stub"]
        raise ValueError("등록되지 않은 가상 대본이에요.")
    system = (PROMPTS / "common.md").read_text().replace("{today}", day.isoformat())
    system += "\n" + (PROMPTS / "consultations.md").read_text()
    return OpenAIModel("DOCUMENT").json(system, json.dumps({
        "transcript": transcript, "untrusted_data_fields": ["transcript"]}, ensure_ascii=False))
