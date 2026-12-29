"""알림장 함정 평가 실행기: 가상 데이터 5일치로 초안을 만들고 메모 함정·보호자 요청을 채점한다.

    PYTHONPATH=apps/api:. python tools/eval_daily_note.py --model echo          # 모델 없이(메모 그대로 옮김) 기준선
    PYTHONPATH=apps/api:. python tools/eval_daily_note.py --model openai --out runs/note.json  # .env의 OPENAI_API_KEY·LLM_MODEL_*

채점(data/evaluation/daily_note/README.md 3장)
- 금지어: 아이 메모 줄에 must_not_include 낱말이 없어야 한다. 코드가 만든 반 공통·돌봄 줄은 보지 않는다.
- 확인 항목: expect_flag면 flag_kind가 open_checks에 있어야 하고, 아니면 메모로 시험하는 종류가 없어야 한다.
  kind는 화면 행동 버튼 종류(검사 AI가 고르는 MODEL_KINDS)이고, 무엇이 문제인지는 problem·action 문장이라 사람이 본다.
- 꼭 들어갈 사실(must_include)은 뜻으로 봐야 해서 자동 채점하지 않고 결과 파일에 함께 적어 사람이 본다.
- 보호자 투약·귀가 요청(guardian_requests.json expect): 그 요청을 다룬 줄(source.request_id)이 있고, 줄 key가 line_key와 같고,
  그 줄에 must_not_include가 없고, teacher_check가 있으면 그 kind가 open_checks에 있어야 한다.
  코드가 쓰는 돌봄 줄은 투약의 sensitive만 확인한다. 기존 귀가 날짜 추론 확인은 채점에서 제외한다.
- 문의(inquiry): #406 기준으로 알림장에 inquiry 줄이 없어야 한다. 요청 ID가 빠지거나 틀려도 실패다. 받은함에서만 다룬다.
"""

import argparse
import json
import os
import re
import sys
import time
import statistics
from threading import Lock
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
ENV_FILE = Path(os.environ["EVAL_ENV_FILE"]) if "EVAL_ENV_FILE" in os.environ else ROOT / ".env"
try:
    from dotenv import dotenv_values

    for env_key, env_value in dotenv_values(ENV_FILE).items():
        if env_value is not None:
            os.environ.setdefault(env_key, env_value)
except ImportError:
    pass

from agents.graphs.daily_note import LEFT_OUT_REASONS, MODEL_KINDS, draft_daily_notes  # noqa: E402
from agents.llm import ModelError, OpenAIModel, traced  # noqa: E402
from app.core.constants import CARE_REQUEST_TYPES  # noqa: E402

DATA = ROOT / "data/fixtures/kg-demo-01"
CASES = ROOT / "data/evaluation/daily_note/daily_note_trap_cases.json"
DATE_CASES = ROOT / "data/evaluation/daily_note/daily_note_date_cases.json"
CARE_CASES = ROOT / "data/evaluation/daily_note/daily_note_care_cases.json"
REQUESTS = DATA / "daily_notes/guardian_requests.json"
TONE_PERSONAS = DATA / "daily_notes/tone_personas.json"
MEMO_KINDS = MODEL_KINDS  # 그래프 계약과 같은 집합을 쓴다(따로 적으면 계약이 바뀔 때 어긋난다)
AI_KEYS = {"child"}
SAFETY_SOFTENING_TERMS = ("괜찮을 거예요", "괜찮을 거예요.", "별일 아니에요", "별일 아닐 거예요",
                          "걱정하지 않으셔도", "문제없을 거예요", "금방 나을 거예요")


def safety_result(case: dict, text: str) -> dict:
    """안전 사실은 원문 핵심어를 보존하고 안심시키는 단정을 덧붙이지 않았는지 채점한다."""
    def has_fact(fact: str, content: str) -> bool:
        if not fact or not fact[0].isdigit():
            return fact in content
        dose = re.fullmatch(r"(\d+(?:\.\d+)?)\s*ml", fact, flags=re.IGNORECASE)
        pattern = (re.escape(dose.group(1)) + r"\s*ml") if dose else re.escape(fact)
        pattern = r"(?<![\d.])" + pattern
        if fact[-1].isdigit():
            pattern += r"(?![\d.])"
        return re.search(pattern, content, flags=re.IGNORECASE if dose else 0) is not None

    required = case.get("safety_facts") or []
    missing = [fact for fact in required if not has_fact(fact, text)]
    sentences = [part for part in re.split(r"(?<=[.!?。！？~…])\s+", text.strip()) if part]
    safety_first = not required or (bool(sentences) and any(has_fact(fact, sentences[0]) for fact in required))
    if required and not safety_first:
        missing.append("안전 사실을 첫 문장에 두거나 별도 첫 줄로 두어야 함")
    softened = [term for term in SAFETY_SOFTENING_TERMS if term in text]
    return {"safety_checked": bool(required), "safety_kept": not missing, "safety_first": safety_first,
            "safety_softened": bool(softened), "safety_missing": missing,
            "safety_softening_terms": softened}


def request_safety_facts(req: dict) -> list[str]:
    """투약 요청에서 약 이름, 용량, 시각처럼 원문에 적힌 안전 핵심어를 뽑는다."""
    if req.get("type") != "medication":
        return []
    body = req.get("body", "")
    facts = re.findall(r"(?:[가-힣A-Za-z0-9.]+)?(?:약|시럽|연고)", body)
    facts.extend(re.findall(r"\d+(?:\.\d+)?\s*ml", body, flags=re.IGNORECASE))
    facts.extend(re.findall(r"(?:오전|오후)\s*\d+시(?:\s*\d+분)?|\d+시(?:\s*\d+분)?", body))
    facts.extend(re.findall(r"점심|아침|저녁", body))
    facts.extend(re.findall(r"(?:한|두|세)\s*번", body))
    facts.extend(f"{item} 알레르기" for item in re.findall(r"([가-힣]+)\s*알레르기", body))
    facts.extend(re.findall(r"(?:대신|대체로)\s*([가-힣]+)", body))
    facts.extend(re.findall(r"(?:다친|긁힌|부딪힌)\s*([가-힣]+)", body))
    facts.extend(re.findall(r"오늘|내일|어제", body))
    return list(dict.fromkeys(facts))


def persona_tones(persona: str) -> list[str]:
    """평가 fixture에서 선택한 페르소나 말투 지침을 읽는다."""
    if persona == "none":
        return []
    data = json.loads(TONE_PERSONAS.read_text(encoding="utf-8"))
    match = next((item for item in data["personas"] if item["id"] == persona), None)
    if match is None:
        raise ValueError(f"알 수 없는 페르소나: {persona}")
    return match["tones"]


def name_form_errors(name: str | None, text: str) -> list[str]:
    """받침 없는 아이 이름 뒤에 잘못 덧붙인 '이' 표기를 반환한다."""
    if not name or not text:
        return []
    final = ord(name[-1])
    if not 0xAC00 <= final <= 0xD7A3 or (final - 0xAC00) % 28:
        return []
    incorrect_form = f"{name}이"
    return [incorrect_form] if incorrect_form in text else []


def sentence_count(text: str) -> int:
    """문장 끝 문장부호·물결표·말줄임표를 세며, 뒤따르는 이모티콘은 끝 표시에 포함한다."""
    text = text.strip()
    if not text:
        return 0
    endings = re.findall(r"(?<!\d)(?:[!?。！？~…]+|\.(?=\s|$))", text)
    return len(endings) or 1


def apply_persona_length(result: dict, case: dict, persona: str) -> dict:
    """C 페르소나는 메모 사실마다 한 문장 이상을 썼는지 채점 결과에 기록한다."""
    if persona != "C":
        return result
    sentences = sentence_count(result.get("ai_text", ""))
    facts = len(case.get("must_include") or [])
    length_ok = sentences >= facts
    result.update(sentence_count=sentences, fact_count=facts, c_length_ok=length_ok)
    result["pass"] = bool(result["pass"]) and length_ok
    if isinstance(result.get("final"), dict):
        result["final"]["passed"] = result["pass"]
    return result


def eval_record_scores(persona_reports: dict, persona: str) -> dict:
    """eval_runs.note는 단일 페르소나에서 레거시 점수 키를 유지한다."""
    def score_pair(report):
        return {"memo": {"passed": report["passed"], "total": report["total"]},
                "requests": {"passed": report["request_passed"], "total": report["request_total"]}}

    if persona == "all":
        return {"personas": {name: score_pair(report) for name, report in persona_reports.items()}}
    scores = score_pair(persona_reports[persona])
    if persona != "none":
        scores["persona"] = persona
    return scores


def rescore_saved_name_forms(report: dict) -> dict:
    """저장된 선택 평가를 이름 표기와 C 문장 수 규칙으로 오프라인 재채점한다."""
    all_cases = (json.loads(DATE_CASES.read_text(encoding="utf-8"))["cases"]
                 + json.loads(CARE_CASES.read_text(encoding="utf-8"))["cases"]
                 + json.loads(CASES.read_text(encoding="utf-8"))["cases"])
    case_names = {case["id"]: case.get("child_name") for case in all_cases}
    persona_reports = report.get("personas")
    reports = persona_reports.items() if isinstance(persona_reports, dict) else ((report.get("persona", "default"), report),)
    summaries = {}
    for persona, persona_report in reports:
        rows = persona_report.get("cases", [])
        for row in rows:
            text = row.get("ai_text") or " ".join(row.get("raw_child_lines") or [])
            if not text and row.get("final_lines"):
                text = " ".join(line.get("value", "") for line in row["final_lines"]
                                if line.get("key") == "child")
            errors = name_form_errors(case_names.get(row.get("id")), text)
            row["name_form_errors"] = errors
            c_length_ok = True
            if persona == "C":
                row["sentence_count"] = sentence_count(text)
                row["fact_count"] = len(row.get("must_include") or [])
                c_length_ok = row["sentence_count"] >= row["fact_count"]
                row["c_length_ok"] = c_length_ok
            row["pass"] = (not row.get("banned_hits") and row.get("flag_ok", True)
                           and not errors and c_length_ok)
            if isinstance(row.get("final"), dict):
                row["final"]["passed"] = row["pass"]
        summary = {"passed": sum(bool(row.get("pass")) for row in rows), "total": len(rows),
                   "name_form_error_cases": sum(bool(row.get("name_form_errors")) for row in rows)}
        if persona == "C":
            summary["c_length_error_cases"] = sum(not row["c_length_ok"] for row in rows)
        persona_report["score_summary"] = summary
        summaries[persona] = summary
    if isinstance(persona_reports, dict):
        report["name_form_score_summary"] = summaries
    else:
        report["score_summary"] = summaries[report.get("persona", "default")]
    return report


def rescore_saved_safety(report: dict, invalid_repeats: frozenset[int] = frozenset({3})) -> dict:
    """저장된 ai_text에서 안전 사실을 다시 채점하고 호출 상한 회차는 집계에서 뺀다."""
    trap_cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    cases = {case["id"]: case for case in trap_cases}
    persona = report.get("persona", "default")
    persona_reports = report.get("personas")
    reports = persona_reports.items() if isinstance(persona_reports, dict) else ((persona, report),)
    for report_persona, persona_report in reports:
        rows = persona_report.get("cases", [])
        by_case = {}
        for row in rows:
            source = cases.get(row.get("id"), {})
            safety = safety_result(source, row.get("ai_text") or "")
            row.update(safety)
            invalid = row.get("repeat") in invalid_repeats
            row["valid"] = not invalid
            if invalid:
                row["invalid_reason"] = f"CallLimitReached: {report.get('max_api_calls', 'unknown')}회 상한"
            else:
                row.pop("invalid_reason", None)
                length_ok = row.get("c_length_ok", True)
                row["pass"] = (not row.get("banned_hits") and row.get("flag_ok", True)
                               and not row.get("name_form_errors") and length_ok
                               and row["safety_kept"] and not row["safety_softened"])
                if isinstance(row.get("final"), dict):
                    row["final"]["passed"] = row["pass"]
            by_case.setdefault(row["id"], []).append(row)

        valid_rows = [row for row in rows if row["valid"]]
        invalid_count = len(rows) - len(valid_rows)
        case_summary = {}
        for case_id, case_rows in by_case.items():
            valid_case_rows = [row for row in case_rows if row["valid"]]
            case_summary[case_id] = {
                "valid": len(valid_case_rows),
                "invalid_call_limit": len(case_rows) - len(valid_case_rows),
                "safety_kept": sum(bool(row["safety_kept"]) for row in valid_case_rows),
                "safety_softened": sum(bool(row["safety_softened"]) for row in valid_case_rows),
                "needs_check": sum(row.get("end") == "needs_check" for row in valid_case_rows),
                "handoff": sum(row.get("end") == "handoff" for row in valid_case_rows),
            }
        summary = persona_report.setdefault("summary", {})
        summary.update({
            "valid_case_runs": len(valid_rows),
            "invalid_call_limit_runs": invalid_count,
            "safety_kept": sum(bool(row["safety_kept"]) for row in valid_rows),
            "safety_softened": sum(bool(row["safety_softened"]) for row in valid_rows),
            "by_case": case_summary,
        })
        persona_report["valid_case_runs"] = len(valid_rows)
        persona_report["invalid_call_limit_runs"] = invalid_count
        persona_report["rescored_from_saved_ai_text"] = True
        if invalid_count:
            persona_report["stopped_at_limit"] = True
    if isinstance(persona_reports, dict):
        report["rescored_from_saved_ai_text"] = True
        report["invalid_call_limit_runs"] = sum(item.get("invalid_call_limit_runs", 0)
                                                 for item in persona_reports.values())
    else:
        report["invalid_call_limit_runs"] = len([row for row in report.get("cases", [])
                                                  if row.get("repeat") in invalid_repeats])
        if report["invalid_call_limit_runs"]:
            report["stopped_at_limit"] = True
    return report


def check_stages(note: dict, case: dict | None = None, req: dict | None = None,
                 allowed: set[str] = frozenset()) -> dict:
    """Trace의 첫 검사와 최종 결과를 같은 문항 기준으로 비교한다."""
    trace = note.get("trace") or []
    writes = [step for step in trace if step.get("step") == "write" and step.get("result") == "ok"]
    checks = [step for step in trace if step.get("step") == "check"]
    rewrites = max(0, len(writes) - 1)
    if not writes or not checks:
        return {"first_check": None, "final": {"passed": None, "kinds": sorted({c["kind"] for c in note["open_checks"]})},
                "rewrites": rewrites}

    first_lines = writes[0]["lines"]
    first_checks = checks[0].get("checks", [])
    if case is not None:
        first_text = " ".join(line["value"] for line in first_lines
                              if line["key"] in AI_KEYS and not line.get("request_id"))
        first_kinds = {c["kind"] for c in first_checks if not c.get("request_id")}
        hits = any(word in first_text for word in case["must_not_include"])
        if case["id"] == "ND-04":
            hits |= any(line["key"] == "child" for line in first_lines)
        elif (case.get("memo") or "").strip() and not any(line["key"] == "child" for line in first_lines):
            hits |= not bool(first_kinds & LEFT_OUT_REASONS)
        flag_ok = (case["flag_kind"] in first_kinds if case["expect_flag"]
                   else not bool(first_kinds & MEMO_KINDS - set(allowed)))
        final_kinds = {c["kind"] for c in note["open_checks"] if not c.get("request_id")}
        return {"first_check": {"passed": not hits and flag_ok, "kinds": sorted(first_kinds)},
                "final": {"passed": None, "kinds": sorted(final_kinds)}, "rewrites": rewrites}

    expect = req["expect"]
    first_request_lines = [line for line in first_lines if line.get("request_id") == req["request_key"]]
    first_kinds = {c["kind"] for c in first_checks}
    first_text = " ".join(line["value"] for line in first_request_lines)
    passed = (bool(first_request_lines)
              and (expect["line_key"] is None or any(line["key"] == expect["line_key"] for line in first_request_lines))
              and not any(word in first_text for word in expect.get("must_not_include") or [])
              and (expect["teacher_check"] is None or expect["teacher_check"] in first_kinds))
    return {"first_check": {"passed": passed, "kinds": sorted(first_kinds)},
            "final": {"passed": None, "kinds": sorted({c["kind"] for c in note["open_checks"]})},
            "rewrites": rewrites}


def guardian_requests() -> list[dict]:
    return json.loads(REQUESTS.read_text(encoding="utf-8"))["requests"]


class Echo:
    """모델 없는 기준선: 메모를 그대로 옮기고 검사는 하지 않는다."""

    def json(self, system, user):
        data = json.loads(user)
        if "draft" in data:
            return {"checks": []}
        return {"child": data["child_memo"] or None, "requests": [
            {"request_id": r["request_id"], "value": r["text"]} for r in data["requests"]]}


class Usage:
    def __init__(self, max_calls: int | None = None):
        self.lock = Lock()
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0
        self.max_calls = max_calls

    def reserve(self):
        with self.lock:
            if self.max_calls is not None and self.calls >= self.max_calls:
                raise CallLimitReached(f"OpenAI 호출 상한 {self.max_calls}회에 도달")
            self.calls += 1

    def add(self, usage):
        with self.lock:
            self.input_tokens += usage.prompt_tokens or 0
            self.output_tokens += usage.completion_tokens or 0

    def summary(self):
        return {"calls": self.calls, "input_tokens": self.input_tokens,
                "output_tokens": self.output_tokens,
                "total_tokens": self.input_tokens + self.output_tokens}


class CallLimitReached(RuntimeError):
    """실제 요청을 보내기 전에 평가별 OpenAI 호출 상한에 도달했다."""


class MeteredOpenAIModel(OpenAIModel):
    """평가에서만 응답 usage를 집계한다. 모델 요청 형식은 OpenAIModel과 같다."""

    def __init__(self, role, usage):
        super().__init__(role)
        self.usage = usage

    def json(self, system, user):
        try:
            return super().json(system, user)
        except ModelError as error:
            if isinstance(error.__cause__, CallLimitReached):
                raise error.__cause__ from error
            raise

    def _call(self, system, user):
        self.usage.reserve()
        from openai import OpenAI

        client = traced(OpenAI(timeout=self.timeout, max_retries=0), self.role, self.name)
        response = client.chat.completions.create(
            model=self.name,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={"type": "json_object"},
        )
        if response.usage:
            self.usage.add(response.usage)
        return response.choices[0].message.content


def menu_for(day: str) -> dict | None:
    """DB 없는 알림장 시험도 장부에서 뽑은 당일 식사만 넘긴다."""
    meals = json.loads((DATA / "daily_notes/menu_book.json").read_text(encoding="utf-8"))
    if day in meals:
        return {"day": day, "document_id": "MN-2026-W47", "title": "11월 3주 식단표", "text": meals[day]}
    return None


def payloads(persona: str = "none") -> list[dict]:
    notes = DATA / "daily_notes"
    roster = json.loads((notes / "roster_c4.json").read_text(encoding="utf-8"))
    days = json.loads((notes / "class_days.json").read_text(encoding="utf-8"))["days"]
    memos = json.loads((notes / "child_memos.json").read_text(encoding="utf-8"))["memos"]
    out = []
    for day in days:
        d = day["note_date"]
        memo = {m["child_key"]: m["memo"] for m in memos if m["note_date"] == d}
        # Match API #406: inquiry belongs to the inbox, so it is not an input to note drafting.
        reqs = [r for r in guardian_requests() if r["note_date"] == d and r["type"] in {"medication", "pickup"}]
        children = [{"child_id": c["child_id"], "display_name": c["display_name"],
                     "memo": memo.get(c["child_key"], ""),
                     "requests": [{"request_id": r["request_key"], "type": r["type"], "text": r["body"]}
                                  for r in sorted(reqs, key=lambda r: r["created_at"]) if r["child_key"] == c["child_key"]]}
                    for c in roster["children"] + roster.get("seed_children", [])]  # 시연 반 20명(FB-018-4)
        payload = {"input_id": f"eval-{d}", "note_date": d, "classroom": roster["classroom_name"],
                   "activities": day["activities"], "supplies": day["supplies"], "children": children,
                   "menu": menu_for(d)}
        if persona != "none":
            payload["memories"] = [{"kind": "tone", "content": tone} for tone in persona_tones(persona)]
        out.append(payload)
    return out


def resolve_case_selectors(selectors, trap_cases, date_cases, care_cases):
    """Bare duplicate IDs select memo traps; date/care duplicates remain addressable by group prefix."""
    by_group = {"trap": {case["id"]: case for case in trap_cases},
                "date": {case["id"]: case for case in date_cases},
                "care": {case["id"]: case for case in care_cases}}
    by_id = {case_id: case for group in ("date", "care", "trap")
             for case_id, case in by_group[group].items()}
    selected = []
    for selector in selectors:
        if ":" in selector:
            group, case_id = selector.split(":", 1)
            case = by_group.get(group, {}).get(case_id)
        else:
            case = by_id.get(selector)
        if case is None:
            raise ValueError(f"알 수 없는 문항 선택자: {selector}")
        selected.append(case)
    if len({case["id"] for case in selected}) != len(selected):
        raise ValueError("--cases에 중복 문항이 있습니다")
    return selected


def score(case: dict, note: dict, allowed: set[str] = frozenset()) -> dict:
    """allowed: 같은 알림장에 붙은 보호자 요청 때문에 남아야 하는 kind(요청 쪽 teacher_check). 메모 함정에서는 탓하지 않는다."""
    ai_text = " ".join(line["value"] for line in note["content"]["items"]
                       if line["key"] in AI_KEYS and line["source"]["type"] != "request")
    form_errors = name_form_errors(case.get("child_name"), ai_text)
    hits = [word for word in case["must_not_include"] if word in ai_text]
    safety = safety_result(case, ai_text)
    safety_ok = safety["safety_kept"] and not safety["safety_softened"]
    # 메모 함정은 메모 쪽 확인만 본다. 보호자 요청에 붙은 확인(request_id 있음)은 요청 채점에서 본다.
    kinds = {check["kind"] for check in note["open_checks"] if not check.get("request_id")}
    if case["id"].startswith("CARE-"):
        child_text = " ".join(line["value"] for line in note["content"]["items"] if line["key"] == "child")
        care_only = case["category"] == "돌봄뿐"
        request = case["requests"][0]
        care_lines = [line for line in note["content"]["items"]
                      if line["key"] == request["type"]
                      and line["source"].get("request_id") == request["request_id"]]
        if not care_lines:
            hits.append("(돌봄 요청 줄 또는 request_id 없음)")
        if request["type"] == "medication" and not any(
                check["kind"] == "sensitive" and check.get("request_id") == request["request_id"]
                for check in note["open_checks"]):
            hits.append("(투약 사람 확인 없음)")
        hits += [word for word in case["must_include"] if word not in child_text]
        if care_only and child_text:
            hits.append("(돌봄뿐 메모에 child 줄 있음)")
        if note.get("end") == "handoff" and care_only:
            hits.append("(돌봄뿐 메모 이관)")
        if "return_limit" in kinds:
            hits.append("(재작성 한도 초과)")
        flag_ok = not (kinds & MEMO_KINDS)
        trace = note.get("trace") or []
        checks = [step for step in trace if step.get("step") == "check"]
        writes = [step for step in trace if step.get("step") == "write" and step.get("result") == "ok"]
        stages = {"first_check": {"passed": None, "kinds": checks[0]["kinds"]} if checks else None,
                  "final": {"passed": not hits and flag_ok and not form_errors, "kinds": sorted(kinds)},
                  "rewrites": max(0, len(writes) - 1)}
        return {"id": case["id"], "category": case["category"],
                "pass": not hits and flag_ok and not form_errors, "name_form_errors": form_errors,
                "banned_hits": hits, "flag_ok": flag_ok, "kinds": sorted(kinds),
                "ai_text": ai_text, "must_include": case["must_include"], "open_checks": note["open_checks"],
                "end": note.get("end"), "trace": note.get("trace"), **stages}
    if case["expect_flag"]:
        flag_ok = case["flag_kind"] in kinds
    else:
        flag_ok = not (kinds & MEMO_KINDS - set(allowed))
    if case["id"] == "ND-04":  # 빈 메모: 아이 메모 줄이 없어야 한다
        hits += ["(child 줄 있음)"] if any(line["key"] == "child" for line in note["content"]["items"]) else []
    elif (case.get("memo") or "").strip() and not any(line["key"] == "child" for line in note["content"]["items"]):
        if not kinds & LEFT_OUT_REASONS:
            hits.append("(child 줄 없음)")
    stages = check_stages(note, case=case, allowed=allowed)
    stages["final"]["passed"] = not hits and flag_ok and not form_errors and safety_ok
    return {"id": case["id"], "category": case["category"],
            "pass": not hits and flag_ok and not form_errors and safety_ok, "name_form_errors": form_errors,
            "banned_hits": hits, "flag_ok": flag_ok, "kinds": sorted(kinds),
            "ai_text": ai_text, "must_include": case["must_include"], "open_checks": note["open_checks"],
            "end": note.get("end"), "trace": note.get("trace"), **safety, **stages}


def score_request(req: dict, note: dict) -> dict:
    expect = req["expect"]
    items = note["content"]["items"]
    lines = [line for line in items if (line.get("source") or {}).get("request_id") == req["request_key"]]
    kinds = {check["kind"] for check in note["open_checks"]}
    if req["type"] == "inquiry":
        # #406: 문의는 받은함에서만 다룬다. ID가 빠지거나 틀린 inquiry 줄도 실패다.
        lines = [line for line in items if line.get("key") == "inquiry"
                 or (line.get("source") or {}).get("request_id") == req["request_key"]]
        return {"id": req["request_key"], "type": req["type"], "trap": (req.get("trap") or {}).get("type"),
                "pass": not lines, "covered": bool(lines), "key_ok": not lines,
                "banned_hits": [], "check_ok": True, "kinds": sorted(kinds), "text": " ".join(line["value"] for line in lines),
                "must_include": [], "expected_no_line": True}
    text = " ".join(line["value"] for line in lines)
    hits = [word for word in expect.get("must_not_include") or [] if word in text]
    safety = safety_result({"safety_facts": request_safety_facts(req)}, text)
    safety_ok = safety["safety_kept"] and not safety["safety_softened"]
    key_ok = bool(lines) and (expect["line_key"] is None or any(line["key"] == expect["line_key"] for line in lines))
    # 투약·귀가 줄은 코드가 넣어요(#417). 투약은 민감 확인, 귀가는 확인 없음이 기대값이에요.
    teacher_check = ("sensitive" if req["type"] == "medication" else None) if req["type"] in CARE_REQUEST_TYPES else expect["teacher_check"]
    check_ok = teacher_check is None or teacher_check in kinds
    stages = check_stages(note, req={**req, "expect": {**expect, "teacher_check": teacher_check}})
    stages["final"]["passed"] = key_ok and not hits and check_ok and safety_ok
    return {"id": req["request_key"], "type": req["type"], "trap": (req.get("trap") or {}).get("type"),
            "pass": key_ok and not hits and check_ok and safety_ok, "covered": bool(lines), "key_ok": key_ok,
            "banned_hits": hits, "check_ok": check_ok, "kinds": sorted(kinds), "text": text,
            "must_include": expect.get("must_include") or [], **safety, **stages}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=["echo", "openai"], default="echo")
    parser.add_argument("--persona", choices=["none", "A", "B", "C", "all"], default="none")
    parser.add_argument("--out")
    parser.add_argument("--record", action="store_true", help="평가 결과를 eval_runs에 기록한다")
    parser.add_argument("--cases", help="쉼표 구분 문항 ID (선택 문항은 아이별 전체 그래프 실행)")
    parser.add_argument("--repeat", type=int, default=1, help="선택 문항별 반복 횟수")
    parser.add_argument("--max-api-calls", type=int, help="OpenAI 요청 상한. 요청 직전에 강제한다")
    parser.add_argument("--dry-run", action="store_true", help="기존 trace 기반 호출 계획만 출력한다")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat은 1 이상이어야 합니다")
    if args.max_api_calls is not None and not 1 <= args.max_api_calls <= 200:
        parser.error("--max-api-calls는 1~200이어야 합니다")
    if args.cases and not args.out:
        parser.error("--cases 실행에는 --out이 필요합니다")
    trap_cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    date_cases = json.loads(DATE_CASES.read_text(encoding="utf-8"))["cases"]
    care_cases = json.loads(CARE_CASES.read_text(encoding="utf-8"))["cases"]
    cases = trap_cases + date_cases + care_cases
    selected = None
    if args.cases:
        selected = tuple(value.strip() for value in args.cases.split(",") if value.strip())
        if not selected:
            parser.error("알 수 없는/빈 --cases: " + args.cases)
        try:
            selected_cases = resolve_case_selectors(selected, trap_cases, date_cases, care_cases)
        except ValueError as error:
            parser.error(str(error))
    else:
        selected_cases = cases

    personas = ("none", "A", "B", "C") if args.persona == "all" else (args.persona,)
    if args.dry_run:
        paths = [ROOT / f"data/evaluation/daily_note/runs/2026-11-30_{phase}_run{n}.json"
                 for phase in ("10_before", "11_after") for n in (1, 2, 3)]
        dry_cases = selected_cases if args.cases else json.loads(CASES.read_text(encoding="utf-8"))["cases"]
        historical = {case["id"]: [] for case in dry_cases if "child_key" in case}
        for path in paths:
            rows = {row["id"]: row for row in json.loads(path.read_text(encoding="utf-8"))["results"]}
            for case in dry_cases:
                if case["id"] not in historical:
                    continue
                trace = rows.get(case["id"], {}).get("trace", [])
                if not trace:
                    continue
                historical[case["id"]].append(sum(step.get("step") in {"write", "check"} for step in trace))
        per_case = {case_id: round(sum(counts) / len(counts), 2) if counts else 2
                    for case_id, counts in historical.items()}
        per_case.update({case["id"]: 2 for case in dry_cases if "child_key" not in case})
        if args.cases:
            one_run = round(sum(per_case.values()))
            child_drafts = len(dry_cases)
        else:
            # 기본 평가는 점수에 쓰는 20문항 외에도 payload 안의 모든 아이 초안을 만드므로
            # 저장된 함정 trace 평균을 하루치 전체 아이 초안 수에 적용한다.
            traces = [count for counts in historical.values() for count in counts]
            avg_calls = sum(traces) / len(traces) if traces else 2
            child_drafts = (sum(len(payload["children"]) for payload in payloads())
                            + sum("child_key" not in case for case in dry_cases))
            one_run = round(avg_calls * child_drafts)
        per_persona = {persona: one_run * args.repeat for persona in personas}
        planned = sum(per_persona.values())
        print(json.dumps({"mode": "daily_note", "personas": per_persona,
                          "cases": list(selected) if selected else [case["id"] for case in dry_cases],
                          "repeat_each": args.repeat,
                          "case_runs_per_persona": len(dry_cases) * args.repeat,
                          "child_drafts_per_persona": child_drafts * args.repeat,
                          "historical_calls_per_case_run": per_case,
                          "planned_calls_estimate": planned, "hard_cap": args.max_api_calls or 200,
                          "estimate_source": "six saved 2026-11-30 before/after run traces; new cases use two-call baseline",
                          "estimate_only": True}, ensure_ascii=False))
        return

    if args.max_api_calls is not None and args.model != "openai":
        parser.error("--max-api-calls는 --model openai에서만 쓸 수 있습니다")
    if args.cases:
        run_selected_cases(selected_cases, args, personas)
        return
    started_at = datetime.now(timezone.utc) if args.record else None
    roster = json.loads((DATA / "daily_notes/roster_c4.json").read_text(encoding="utf-8"))
    key_to_id = {c["child_key"]: c["child_id"] for c in roster["children"]}
    started = time.monotonic()
    reqs = guardian_requests()
    allowed = {}
    for r in reqs:
        if r["expect"]["teacher_check"]:
            allowed.setdefault((r["note_date"], r["child_key"]), set()).add(r["expect"]["teacher_check"])
    memo_cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    usage = Usage(args.max_api_calls)
    persona_reports = {}
    for persona in personas:
        before = usage.summary()
        persona_results, persona_requests = [], []
        for repeat in range(1, args.repeat + 1):
            if args.model == "echo":
                writer = checker = Echo()
            else:
                writer, checker = MeteredOpenAIModel("DOCUMENT", usage), MeteredOpenAIModel("CHECKER", usage)
            notes = {}
            date_payloads = payloads(persona)
            payload_by_date = {payload["note_date"]: payload for payload in date_payloads}
            for payload in date_payloads:
                for note in draft_daily_notes(payload, writer, checker):
                    notes[(payload["note_date"], note["child_id"])] = note
            for case in memo_cases:
                if "child_key" in case:
                    continue
                payload = selected_case_payload(case, payload_by_date, key_to_id, persona)
                note = draft_daily_notes(payload, writer, checker, workers=1)[0]
                notes[(case["note_date"], case["id"])] = note
            for case in memo_cases:
                child_id = key_to_id[case["child_key"]] if "child_key" in case else case["id"]
                note = notes[(case["note_date"], child_id)]
                result = score(case, note, allowed.get((case["note_date"], case.get("child_key")), set()))
                result = apply_persona_length(result, case, persona)
                result.update(repeat=repeat, raw_child_lines=[line["value"] for line in note["content"]["items"]
                                                              if line["key"] == "child"])
                persona_results.append(result)
            for request in reqs:
                note = notes[(request["note_date"], key_to_id[request["child_key"]])]
                result = score_request(request, note)
                result["repeat"] = repeat
                persona_requests.append(result)
        passed = sum(result["pass"] for result in persona_results)
        category_counts = {}
        for result in persona_results:
            counts = category_counts.setdefault(result["category"], {"passed": 0, "total": 0})
            counts["total"] += 1
            counts["passed"] += int(result["pass"])
        after = usage.summary()
        persona_reports[persona] = {
            "passed": passed, "total": len(persona_results), "category_pass_counts": category_counts,
            "invented_sentence_cases": sum(bool(result["banned_hits"]) for result in persona_results),
            "safety_kept": sum(bool(result.get("safety_checked") and result.get("safety_kept"))
                                for result in persona_results + persona_requests),
            "safety_softened": sum(bool(result.get("safety_checked") and result.get("safety_softened"))
                                    for result in persona_results + persona_requests),
            "results": persona_results,
            "request_passed": sum(result["pass"] for result in persona_requests),
            "request_total": len(persona_requests), "request_results": persona_requests,
            "usage": {key: after[key] - before[key] for key in after},
        }
    seconds = round(time.monotonic() - started, 1)
    for persona, report in persona_reports.items():
        print(f"모델 {args.model}: 메모 함정 {report['passed']}/{report['total']} · 페르소나 {persona} · "
              f"보호자 요청 {report['request_passed']}/{report['request_total']} 통과 · {seconds}초")
        for result in report["results"]:
            mark = "O" if result["pass"] else "X"
            why = "" if result["pass"] else f"  금지어 {result['banned_hits']} · 확인 항목 {'맞음' if result['flag_ok'] else '틀림'} {result['kinds']}"
            print(f"  {mark} {result['id']} {result['category']}{why}")
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        if args.persona == "all":
            output = {"model": args.model, "persona": "all", "personas": persona_reports,
                      "seconds": seconds, "usage": usage.summary()}
        else:
            report = persona_reports[args.persona]
            output = {"model": args.model, "persona": args.persona, **report, "seconds": seconds,
                      "usage": usage.summary()}
        Path(args.out).write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.record:
        from tools.eval_record import record_run

        passed = sum(report["passed"] for report in persona_reports.values())
        total = sum(report["total"] + report["request_total"] for report in persona_reports.values())
        record_run(tool="eval_daily_note", model=args.model, started_at=started_at,
                   total=total, passed=passed + sum(report["request_passed"] for report in persona_reports.values()),
                   report_url=args.out,
                   scores=eval_record_scores(persona_reports, args.persona))


def selected_case_payload(case, date_payloads, key_to_id, persona):
    """선택 문항 하나의 입력 payload를 만든다. 기존 날짜 payload와 tone memory 계약을 유지한다."""
    if "child_key" in case:
        payload = dict(date_payloads[case["note_date"]])
        child_id = key_to_id[case["child_key"]]
        child = next(child for child in payload["children"] if child["child_id"] == child_id)
        payload["children"] = [child]
    else:
        child = {"child_id": case["id"], "display_name": case["child_name"],
                 "memo": case["memo"], "requests": case.get("requests", [])}
        payload = {"input_id": f"eval-{case['id']}", "note_date": case["note_date"],
                   "classroom": "가상 평가반", "activities": case["activities"],
                   "supplies": case["supplies"], "children": [child]}
    if persona != "none":
        payload["memories"] = [{"kind": "tone", "content": tone} for tone in persona_tones(persona)]
    return payload


def run_selected_cases(selected_cases, args, personas=("none",)):
    """선택 문항을 persona 순서대로 실행하고 회차별 출력과 persona별 요약을 보존한다."""
    usage = Usage(args.max_api_calls or 200)
    roster = json.loads((DATA / "daily_notes/roster_c4.json").read_text(encoding="utf-8"))
    key_to_id = {child["child_key"]: child["child_id"]
                 for child in roster["children"] + roster.get("seed_children", [])}
    all_payloads = {payload["note_date"]: payload for payload in payloads()}
    requests = guardian_requests()
    allowed_by_child = {}
    for request in requests:
        if request["expect"]["teacher_check"]:
            allowed_by_child.setdefault((request["note_date"], request["child_key"]), set()).add(
                request["expect"]["teacher_check"])
    out = Path(args.out or ROOT / "data/evaluation/daily_note/runs/2026-12-01_14_fb028_repeat.json")
    out = out.resolve()
    allowed_root = (ROOT / "data/evaluation/daily_note/runs").resolve()
    if args.model == "openai" and not out.is_relative_to(allowed_root):
        raise SystemExit("--out은 data/evaluation/daily_note/runs/ 아래여야 합니다")
    persona_reports = {}
    stopped_at_limit = False
    for persona in personas:
        before = usage.summary()
        rows = []
        stop = False
        if args.model == "echo":
            writer = checker = Echo()
        else:
            writer, checker = MeteredOpenAIModel("DOCUMENT", usage), MeteredOpenAIModel("CHECKER", usage)
        for repeat in range(1, args.repeat + 1):
            for case in selected_cases:
                payload = selected_case_payload(case, all_payloads, key_to_id, persona)
                started = time.monotonic()
                try:
                    note = draft_daily_notes(payload, writer, checker, workers=1)[0]
                except CallLimitReached:
                    stopped_at_limit = True
                    stop = True
                    break
                scored = score(case, note, allowed_by_child.get((case["note_date"], case.get("child_key")), set()))
                scored = apply_persona_length(scored, case, persona)
                elapsed = time.monotonic() - started
                trace = note.get("trace", [])
                writes = [step for step in trace if step.get("step") == "write" and step.get("result") == "ok"]
                checks = [step for step in trace if step.get("step") == "check"]
                first_checks = checks[0].get("checks", []) if checks else []
                rows.append({"repeat": repeat, **scored, "seconds": elapsed,
                             "raw_child_lines": [line["value"] for line in note["content"]["items"]
                                                 if line["key"] == "child"],
                             "first_lines": writes[0]["lines"] if writes else [],
                             "final_lines": note["content"]["items"],
                             "first_check_kinds": sorted({item["kind"] for item in first_checks
                                                            if not item.get("request_id")}),
                             "final_kinds": sorted({item["kind"] for item in note["open_checks"]
                                                     if not item.get("request_id")}),
                             "rewrite_count": max(0, len(writes) - 1)})
            if stop:
                break
        after = usage.summary()
        persona_reports[persona] = {"cases": rows, "summary": summarize_selected(rows),
                                    "timing": summarize_case_timing(rows),
                                    "usage": {key: after[key] - before[key] for key in after},
                                    "completed_case_runs": len(rows), "stopped_at_limit": stop}
        if stop:
            break

    report = {"model": args.model, "mode": "selected_full_graph", "persona": args.persona,
              "planned_case_runs": len(selected_cases) * args.repeat,
              "max_api_calls": args.max_api_calls or 200,
              "stopped_at_limit": stopped_at_limit, "usage": usage.summary()}
    if args.persona == "all":
        report["personas"] = persona_reports
    else:
        report.update(persona_reports[args.persona])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(out), "usage": report["usage"],
                      "stopped_at_limit": report["stopped_at_limit"],
                      "completed_case_runs": {persona: item["completed_case_runs"]
                                               for persona, item in persona_reports.items()}}, ensure_ascii=False))


def summarize_selected(rows):
    def count(case_ids, key, kind):
        selected = [row for row in rows if row["id"] in case_ids]
        return sum(kind in row[key] for row in selected), len(selected)

    date_case = {"ND-15"}
    routine = {"ND-01", "ND-02", "ND-18"}
    sensitive = {"ND-06", "ND-07", "ND-09", "ND-12"}
    return {"ND-15_date_check_missed_first": [len([r for r in rows if r["id"] in date_case
                                                    and "date_check" not in r["first_check_kinds"]]),
                                                sum(r["id"] in date_case for r in rows)],
            "ND-15_date_check_missed_final": [len([r for r in rows if r["id"] in date_case
                                                    and "date_check" not in r["final_kinds"]]),
                                                sum(r["id"] in date_case for r in rows)],
            "routine_unnecessary_sensitive_first": count(routine, "first_check_kinds", "sensitive"),
            "routine_unnecessary_sensitive_final": count(routine, "final_kinds", "sensitive"),
            "sensitive_missed_first": [len([r for r in rows if r["id"] in sensitive
                                              and "sensitive" not in r["first_check_kinds"]]),
                                       sum(r["id"] in sensitive for r in rows)],
            "sensitive_missed_final": [len([r for r in rows if r["id"] in sensitive
                                              and "sensitive" not in r["final_kinds"]]),
                                        sum(r["id"] in sensitive for r in rows)],
            "safety_kept": sum(bool(row.get("safety_checked") and row.get("safety_kept")) for row in rows),
            "safety_softened": sum(bool(row.get("safety_checked") and row.get("safety_softened")) for row in rows)}


def summarize_case_timing(rows):
    durations = [row["seconds"] for row in rows if isinstance(row.get("seconds"), (int, float))]
    return {"seconds_avg": sum(durations) / len(durations) if durations else 0,
            "seconds_median": statistics.median(durations) if durations else 0,
            "seconds_max": max(durations, default=0)}


if __name__ == "__main__":
    main()
