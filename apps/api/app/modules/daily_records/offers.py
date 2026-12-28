"""알림장 담당의 제안: 아이 관찰 기록 남기기. 카드만 만들고 저장하지 않아요."""

from app.core.action_cards import ORDER, Offers, card, day, day_text, field, word
from app.core.memory_rules import mask_child_names

MAX_BODY = 500
ONLY_TEACHER = "관찰 기록은 담임 선생님만 남길 수 있어요."
WHO = "누구 이야기인가요? 맡은 반 아이 이름으로 알려 주세요."
OTHER_CLASS = "물어보신 아이는 지금 맡은 반에 없어요. 다른 반 아이의 기록은 남길 수 없어요."
AGAIN = "기록할 말을 그대로 다시 적어 주세요."


class RecordOffers(Offers):
    """kids는 질문에 이름이 나온 맡은 반 아이({id,name,classroom_id}), other는 다른 반 아이 이름이 나왔는지예요."""

    def __init__(self, today, role, question, kids=(), other=False):
        super().__init__(today)
        self.role, self.question, self.kids, self.other = role, question, kids, other
        self.tools = {"add_record": self.add_record}

    def specs(self):
        return [{"name": "add_record",
                 "description": ORDER + "선생님이 본 아이의 모습을 그날 관찰 기록으로 남긴다. 투약·귀가 요청에는 쓰지 않는다.",
                 "args": {"child": "질문에 나온 아이 이름 하나. 아이가 둘이면 두 번 부른다. 말하지 않았으면 빈 글",
                          "body": "남길 말. 질문에 적힌 글을 한 글자도 고치지 않고 이어진 그대로 옮긴다. 기록해 달라는 부탁 말은 빼고, 맨 앞의 아이 이름도 빼도 된다. 없으면 빈 글",
                          "date": "본 날 YYYY-MM-DD. 말하지 않았으면 빈 글(오늘)"}}]

    def add_record(self, args):
        child, body, on = word(args, "child"), word(args, "body", 2000), day(args, "date") or self.today
        if self.role != "teacher":
            return self.ask(ONLY_TEACHER)
        kids = [kid for kid in self.kids if mask_child_names(child, [kid["name"]]) != child]
        if len(kids) != 1:
            return self.ask(OTHER_CLASS if child and not kids and self.other else WHO)
        kid = kids[0]
        if not body:
            return self.ask(f"{kid['name']} 기록에 어떤 말을 남길까요?")
        if len(body) > MAX_BODY:
            return self.ask(f"기록은 {MAX_BODY}자까지 남길 수 있어요. 줄여서 다시 적어 주세요.")
        if body not in self.question:
            if "body" in self.returned:
                return self.ask(AGAIN)
            self.returned.add("body")
            raise ValueError("body는 question에 있는 글을 고치지 말고 그대로 옮겨요")
        return self.add(card("record_add", f"{kid['name']} 관찰 기록 남기기", None, [
            field("child", "아이", kid["name"], kid["id"]), field("date", "날짜", day_text(on, self.today), on),
            field("body", "기록", body, body)], "POST", f"/classrooms/{kid['classroom_id']}/records",
            {"child_id": str(kid["id"]), "body": body, "note_date": str(on), "once": True}))
