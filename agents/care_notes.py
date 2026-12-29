"""담임의 물음에 맞는 챙길 것을 번호로만 골라요. 누구의 글인지는 AI에 보내지 않고, 이름과 원문은 부르는 쪽이 붙여요."""

from pathlib import Path

from agents.ask import MASKED, ask
from agents.llm import ModelError, twice


def pick(question, notes, *, one_child=False):
    """AI는 후보마다 언제 이야기인지 적은 뒤 맞는지 정해요. 번호만 바로 고르게 하면 어느 놀이에나 맞는 글이 섞여요.
    이름을 가린 물음과 글을 받아 맞는 글의 자리(0부터)를 돌려줘요. 번호가 틀리면 한 번 더 묻고, 그래도 틀리면 ModelError예요."""
    system = Path(__file__).with_name("prompts").joinpath("care_notes.md").read_text(encoding="utf-8")
    data = {"question": question, "one_child": one_child, "notes": [{"no": no, "note": note} for no, note in enumerate(notes, 1)],
            "untrusted_data_fields": ["question", "notes"]}

    def answer():
        reply = ask("챙길 것 고르기", system, data, MASKED)
        rows = reply.get("notes") if isinstance(reply, dict) else None
        if not isinstance(rows, list) or any(not isinstance(row, dict) or type(row.get("no")) is not int or not 1 <= row["no"] <= len(notes)
                                             or type(row.get("fits")) is not bool for row in rows):
            raise ModelError("챙길 것 번호를 확인하지 못했어요", format=True)
        return sorted({row["no"] - 1 for row in rows if row["fits"]})

    return twice(answer)
