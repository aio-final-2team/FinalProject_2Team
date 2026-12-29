"""알림장 '준비물' 줄을 반마다 한 번 정해요.

선생님이 썼으면 그 글을 남긴 채 통신문과 어긋나는지 보고, 비워 두었으면 통신문 전체에서 다음 등원일 것을 찾아요.
뜻은 AI가 정해요. 코드는 원문만 대조해요. 선생님 글은 글자 그대로 들어 있어야 하고, 통신문 글의 숫자는 근거 줄에 있어야 해요.
답을 못 받으면 ModelError나 ValueError를 올려요. 원문을 어떻게 남길지는 부른 쪽이 정해요.
"""

import re
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

from agents.ask import ask
from agents.dates import calendar, dated
from agents.llm import ModelError, feature, row_number, twice

PROMPT = Path(__file__).parent / "prompts" / "supplies.md"
MAX_CHARS = 60_000  # 비용 상한. 넘으면 중간을 자르지 않고 실패로 돌려 선생님이 봐요


def numbers(text):
    return Counter(int(n) for n in re.findall(r"\d+", text))


def squeeze(text):
    return re.sub(r"\s+", "", text)


def numbered(material, *, original=False):
    """두 경로가 같은 번호를 쓰고, 보호자에게는 원문 줄을 돌려줘요."""
    sources, documents = [], []  # sources[번호-1] = (문서, 원문 줄)
    for doc in material["documents"]:
        rows = ([line for line in doc["content"].splitlines() if line.strip()] if original else
                [text for line in doc["content"].splitlines() if (text := re.sub(r"\*\*|__", "", line).strip())])  # 굵은 글씨 표시는 뺀다
        first = len(sources) + 1
        sources += [(doc, text) for text in rows]
        documents.append({"title": doc["title"], "kind": "가정통신문" if doc["source"] == "notice" else "일정표",
                          "from": doc["effective_from"], **({"audience": doc["audience"]} if doc.get("audience") else {}),
                          "lines": [{"no": no, "text": text} for no, text in enumerate(rows, first)]})
    if sum(len(text) for _, text in sources) > MAX_CHARS:
        raise ValueError("통신문이 길어 한 번에 읽지 못했어요")
    return sources, documents


@feature("준비물 쓰기")
def read(material, about, *, model=None):
    """줄마다 {value, conflict, quotes, document_id, document_title}을 돌려줘요. conflict가 None이면 AI도 모른다는 뜻이에요."""
    sources, documents = numbered(material)
    teacher = [text for line in material["teacher"].splitlines() if (text := line.strip())]
    data = {"kind": "teacher_input" if teacher else "document", "note_day": dated(date.fromisoformat(material["day"])),
            "next_day": dated(date.fromisoformat(material["following"])),
            "calendar": calendar(material["day"], material["closed_spans"]), "documents": documents,
            **({"teacher_lines": [{"no": no, "text": text} for no, text in enumerate(teacher, 1)]} if teacher else {})}
    system = PROMPT.read_text(encoding="utf-8")

    def answer():
        reply = ask("준비물 쓰기", system, data, about, model=model)
        return _teacher(reply, teacher, sources) if teacher else _documents(reply, material, sources)

    return twice(answer)


def _rows(reply, key):
    rows = reply.get(key) if isinstance(reply, dict) else None
    if not isinstance(rows, list) or any(not isinstance(row, dict) or not isinstance(row.get("conflict", ""), bool | None)
                                         or not isinstance(row.get("text"), str) or not isinstance(row.get("evidence"), list)
                                         for row in rows):
        raise ModelError("준비물 답 모양이 달라요", format=True)
    return rows


def _quotes(row, sources):
    found = dict.fromkeys(row_number(no) for no in row["evidence"])
    return [sources[no - 1] for no in found if no in range(1, len(sources) + 1)]


def _teacher(reply, teacher, sources):
    rows = {row_number(row.get("no")): row for row in _rows(reply, "lines")}
    if len(rows) != len(reply["lines"]) or set(rows) != set(range(1, len(teacher) + 1)):
        raise ModelError("준비물 줄이 빠졌어요", format=True)
    result = []
    for no, written in enumerate(teacher, 1):
        row, text = rows[no], rows[no]["text"].strip()
        # 선생님 글이 그대로 들어 있고 숫자를 더하지 않았을 때만 다듬은 글을 쓴다.
        kept = squeeze(written).rstrip(".!?~") in squeeze(text) and numbers(text) == numbers(written)
        result.append(dict(value=text if kept else written, conflict=row["conflict"],
                           quotes=[line for _, line in _quotes(row, sources)]))
    return result


def _documents(reply, material, sources):
    day = date.fromisoformat(material["following"])
    result = {}
    for row in _rows(reply, "items"):
        quotes, text = _quotes(row, sources), row["text"].strip()
        doc = next((doc for doc, _ in quotes if doc["source"] == "notice"), quotes[0][0] if quotes else None)
        added = numbers(text) - numbers("\n".join(line for _, line in quotes))
        if not text or doc is None or set(added) - {day.year, day.month, day.day}:
            raise ModelError("준비물 근거가 원문과 달라요", format=True)
        line = result.setdefault(doc["document_id"], dict(value="", conflict=False, quotes=[], document_id=doc["document_id"],
                                                          document_title=doc["title"]))
        line["value"] = f"{line['value']}\n{text}".strip()
        line["quotes"] += [quote for _, quote in quotes if quote not in line["quotes"]]
        line["conflict"] = True if True in (line["conflict"], row["conflict"]) else (
            None if None in (line["conflict"], row["conflict"]) else False)
    return list(result.values())


@feature("보호자 준비물 찾기")
def lines_for(material, about, *, model=None):
    """날짜와 공개 자료만 보고, 고른 원문 줄을 문서·원문 순서로 돌려줘요."""
    sources, documents = numbered(material, original=True)
    if not sources:
        return []
    day = date.fromisoformat(material["day"])
    data = dict(day=dated(day), calendar=calendar(day - timedelta(days=1), material["closed_spans"], days=1),
                documents=documents)
    system = Path(__file__).with_name("prompts").joinpath("supplies_parent.md").read_text(encoding="utf-8")

    def answer():
        reply = ask("보호자 준비물 찾기", system, data, about, model=model)
        rows = reply.get("lines") if isinstance(reply, dict) and set(reply) == {"lines"} else None
        if not isinstance(rows, list) or any(type(no) is not int or not 1 <= no <= len(sources) for no in rows):
            raise ModelError("준비물 줄 번호를 확인하지 못했어요", format=True)
        selected, result = set(rows), {}
        for no, (doc, text) in enumerate(sources, 1):
            if no in selected:
                result.setdefault(doc["document_id"], dict(document_id=doc["document_id"],
                    document_title=doc["title"], lines=[]))["lines"].append(text)
        return list(result.values())

    return twice(answer)
