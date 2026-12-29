"""자료 찾는 AI. 범위가 정해진 도구를 골라 불러서 답변 근거 후보를 모은다. 답은 쓰지 않는다.

toolbox는 specs()(도구 이름·설명·인자)와 call(name, args)(근거 조각 목록)를 가진다. prepare(calls)가 있으면 부르기 전에 한 번에 준비한다. 기관·아이·보호자 범위와
인자 검사는 toolbox가 맡고, 잘못된 인자면 ValueError를 올린다. 여기서는 부르는 횟수 상한과 중복·주입 거르기만 한다.
found 요약에는 조각마다 제목과 앞부분(head)을 줘서, 모은 자료로 답할 수 있는지 AI가 스스로 보고 끝내게 한다.
같은 (도구, 인자) 호출은 다시 실행하지 않고 이미 불렀다고만 알린다(판단이 아니라 중복 제거).
후보 상한(문서 MAX_CANDIDATES, 아이 기록 MAX_PERSONAL)은 호출마다 번갈아 채운다. 검색어가 다른 점수끼리 비교해 AI가 고른 호출을 버리지 않는다.
toolbox.tasks(교직원 질문에서 AI가 고른 업무 카드)가 차면 더 찾지 않고 끝낸다.
모델이나 도구가 실패하면 None을 돌려주고, 부른 쪽은 지금의 고정 검색으로 돌아간다.
"""

import json
import logging

from agents.graphs.answer import HANDLED, PERSONAL, _common, _evidence_key, _prompt, day_label, with_related
from agents.guardrails.injection import suspicious_chunk
from agents.guardrails.sensitive import mask_nested, mask_sensitive
from agents.graphs.missed_reads import missed
from agents.graphs.search_audit import gathered
from agents.ask import Door
from agents.llm import ModelError

MAX_ROUNDS = 3
MAX_CALLS = 4
MAX_CANDIDATES = 12
MAX_PERSONAL = 62  # 한 번에 여는 31일마다 알림장과 관찰 기록 하나씩
HEAD = 80  # found 요약에 보여 줄 조각 앞부분 글자 수
log = logging.getLogger(__name__)


def _title(chunk):
    return chunk.get("title") or chunk.get("document_title") or ""


def _items(chunks):
    """요약에 실을 조각: 제목과 앞부분. 주입 의심 조각은 결과에서도 빠지니 요약에도 싣지 않는다."""
    return [{**({"ref": chunk["ref"]} if chunk.get("ref") else {}), "title": mask_sensitive(_title(chunk)) if chunk.get("source") in PERSONAL else _title(chunk),
             "head": (mask_sensitive(" ".join(chunk["content"].split()))
                      if chunk.get("source") in PERSONAL else " ".join(chunk["content"].split()))[:HEAD],
             **({"day_lines": chunk["day_lines"]} if chunk.get("day_lines") else {})}
            for chunk in chunks if not suspicious_chunk(chunk["content"])]


def with_days(chunk, other):
    """같은 조각을 두 번 찾았으면 날짜로 찾은 사실을 합치고, 본문은 더 많이 담은 쪽을 쓴다."""
    facts = list(dict.fromkeys([*chunk.get("day_lines", ()), *other.get("day_lines", ())]))
    longer = max(chunk, other, key=lambda one: len(one["content"]))
    return {**chunk, "content": longer["content"], **({"day_lines": facts} if facts else {})}


def pick_candidates(results):
    """호출마다 받은 조각을 1등부터 한 개씩 번갈아 담아요. 점수는 같은 호출(같은 검색어) 안에서만 비교해요.
    검색어가 다르면 점수 기준도 달라서, 한 줄로 세우면 넓게 찾은 호출이 자리를 다 차지하고
    AI가 다음 차례에 좁혀 찾은 근거(예: "토요일 휴원")가 잘려요. 개인 근거는 지금처럼 앞에 둬요."""
    lists = [sorted((c for c in chunks if not suspicious_chunk(c["content"])), key=lambda c: c["score"], reverse=True)
             for chunks in results]
    seen = {}
    for rank in range(max(map(len, lists), default=0)):
        for chunks in lists:
            if rank < len(chunks):
                key = _evidence_key(chunks[rank])
                seen[key] = with_days(seen[key], chunks[rank]) if key in seen else chunks[rank]
    picked = list(seen.values())
    personal = [c for c in picked if c.get("source") in PERSONAL]
    if len(personal) > MAX_PERSONAL:
        missed("같은 날 여러 건인 아이 기록 일부")
    # 기간으로 찾은 일정과 식단은 도구가 이미 줄 수를 정해 줘서 자르지 않아요. 자르면 물은 기간의 가운데가 말없이 빠져요.
    documents = [c for c in picked if c.get("source") not in PERSONAL]
    kept = {id(c) for c in [c for c in documents if not c.get("day_lines")][:MAX_CANDIDATES]}
    return personal[:MAX_PERSONAL] + [c for c in documents if c.get("day_lines") or id(c) in kept]


# 시험판에서도 쓰는 기존 이름을 유지한다.
_pick = pick_candidates


def gather(question, toolbox, model=None, *, today=None, trace=None, who=None, empty=(), found=()) -> list[dict] | None:
    """empty는 부르기 전에 이미 조회했지만 비어 있던 (도구, 날짜)이고 found는 이미 찾은 원 자료 조각이다. 둘 다 처음부터 알려 준다."""
    trace = trace if trace is not None else []
    model = model if model is not None else Door("자료 찾기")
    prompt = _common(today, who) + "\n" + _prompt("gather.md", "# 자료 찾기") + getattr(toolbox, "guide", "")
    specs = toolbox.specs()
    names = {spec["name"] for spec in specs}
    results, called = [], set()
    summary = [{"tool": row["tool"], "args": {"date": row["date"]},
                **({"handled": HANDLED} if row["tool"] == "care" else {"count": 0, "items": []})} for row in empty]
    if found:
        summary.append({"tool": "documents", "count": len(found), "items": _items(found)})
    for round_no in range(1, MAX_ROUNDS + 1):
        payload = {"question": mask_sensitive(question), "asked_on": day_label(today), "tools": specs,
                   "found": [{key: mask_nested(value) if key in {"args", "error"} else value
                              for key, value in entry.items()} for entry in summary],
                   "round": round_no, "untrusted_data_fields": ["question", "found"]}
        try:
            asking = with_related(prompt, payload, "그 일의 자료를 찾고, related_questions에 답할 자료를 따로 찾지 않는다.")
            answer = model.json(asking, json.dumps(payload, ensure_ascii=False, default=str))
        except ModelError:
            trace.append("gather:failed")
            return gathered(toolbox, "reply", round_no, called, summary)
        calls = answer.get("calls") if isinstance(answer, dict) else None
        if (not isinstance(calls, list) or any(
                not isinstance(call, dict) or not isinstance(call.get("tool"), str)
                or not isinstance(call.get("args", {}), dict) for call in calls)
                or ("done" in answer and not isinstance(answer["done"], bool))):
            trace.append("gather:failed")
            return gathered(toolbox, "reply", round_no, called, summary)
        if hasattr(toolbox, "prepare"):
            toolbox.prepare(calls[:MAX_CALLS])
        for call in calls[:MAX_CALLS]:
            name = call["tool"]
            args = call.get("args", {})
            if name not in names:
                trace.append(f"gather:bad:{str(name)[:40]}")
                summary.append({"tool": str(name)[:40], "count": 0, "items": [], "error": "없는 도구예요"})
                continue
            signature = (name, json.dumps(args, ensure_ascii=False, sort_keys=True, default=str))
            if signature in called:
                trace.append(f"gather:repeat:{name}")
                summary.append({"tool": name, "args": args, "repeat": "이미 부른 호출이에요. 결과는 앞의 found에 있어요"})
                continue
            called.add(signature)
            try:
                chunks = toolbox.call(name, args)
            except ValueError as error:  # 인자가 틀린 호출만 건너뛰고, 고칠 수 있게 이유를 다음 차례에 알려 줘요
                trace.append(f"gather:bad:{name}")
                summary.append({"tool": name, "args": args, "count": 0, "items": [], "error": str(error)})
                if getattr(toolbox, "unfinished", False):
                    called.discard(signature)
                continue
            except Exception as error:  # noqa: BLE001 - 자료 조회가 깨지면 고정 검색이 다시 시도해요
                log.warning("자료 찾기 도구 실패 tool=%s error_type=%s", name, type(error).__name__)
                trace.append("gather:failed")
                return gathered(toolbox, "reply", round_no, called, summary)
            trace.append(f"gather:{name}")
            if isinstance(chunks, dict):  # 바꿀 대상을 고르는 목록이에요. AI에게만 보여 주고 답의 근거로는 쓰지 않아요
                summary.append({"tool": name, "args": args, "count": len(chunks["listing"]), "items": chunks["listing"]})
                if getattr(toolbox, "unfinished", False):  # 목록을 본 뒤에는 같은 인자도 맞을 수 있어요
                    called.discard(signature)
                continue
            results.append([{key: value for key, value in chunk.items() if key != "ref"} for chunk in chunks])  # ref는 찾는 AI만 써요
            if name == "care":  # 요청 글과 처리 상태는 있는지조차 AI에게 알리지 않는다
                summary.append({"tool": name, "args": args, "handled": HANDLED})
                continue
            summary.append({"tool": name, "args": args, "count": len(chunks), "items": _items(chunks)})
        if not getattr(toolbox, "unfinished", False) and (
                not calls or answer.get("done") is True or getattr(toolbox, "tasks", None)):
            break
    return gathered(toolbox, "reply", round_no, called, summary, pick_candidates(results))
