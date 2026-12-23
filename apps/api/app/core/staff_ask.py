"""[제안] 기존 문의 답변의 인용 검증·가리기를 교직원 질문에도 적용해요."""

from agents.graphs import answer as graph
from agents.guardrails.child_names import NameModel
from agents.guardrails.sensitive import mask_sensitive
from agents.llm import ModelError
from app.core.errors import ApiError
from app.modules.documents.tools import StaffToolbox


class MaskedModel:
    def __init__(self, model):
        self.model = model
        self.failed = False

    def json(self, system, user):
        try:
            return self.model.json(system, mask_sensitive(user))
        except ModelError:
            self.failed = True
            raise
        except Exception as error:
            # 답변 그래프의 근거 없음 대체 경로와 모델 장애를 구분해요.
            raise ApiError(503, "UPSTREAM_UNAVAILABLE") from error


# 답 쓰는 AI의 지시는 보호자 답에 맞춰져 있어서, 읽는 사람이 다른 것만 담임 답변 규칙 칸으로 알려 줘요.
STAFF_RULES = [{"kind": "rule", "content": rule} for rule in (
    "이 답은 교직원이 읽는다. 해요체로 쓰고, 선생님이 확인해서 알려 드린다고 쓰지 않는다. 더 확인할 것이 있으면 무엇을 확인하면 되는지 쓴다.",
    "자료에 표시나 언급이 없다고 답할 때는 표시가 없다는 것까지만 쓴다. 적히지 않았을 수도 있으니 원에 한 번 더 확인해 달라고 덧붙인다.")]
NOT_FOUND = "자료에서 못 찾았어요"
NOTE_LABEL = "(AI 메모예요. 아직 확인 전이니 원에 한 번 더 확인해 주세요.)"
UNCHECKED_NOTE = "(검사 AI가 확인을 마치지 못한 답이에요. 아래 자료와 같이 봐 주세요.)"

# 카드로 가는 답이에요. 화면(AskV2.tsx)이 버튼 이름으로 같은 문장을 만들어 견주고, 같으면 글 대신 카드를 보여 줘요.
TASK_LABELS = {"today": "오늘 일정", "left": "남은 업무", "notes": "알림장 준비", "consult": "상담 준비"}


def task_answer(tasks):
    buttons = ", ".join(f"'{TASK_LABELS[task]}'" for task in tasks)
    return f"위의 {buttons} 버튼에서 바로 볼 수 있어요."


def respond(question, search, sources, writer=None, checker=None, names=()):
    def safe_search(kind, query):
        return [{k: mask_sensitive(v) if isinstance(v, str) else v for k, v in chunk.items()}
                for chunk in search(kind, query)]

    try:
        writer = MaskedModel(writer if writer is not None else graph.OpenAIModel("DOCUMENT"))
        checker = MaskedModel(checker if checker is not None else graph.OpenAIModel("CHECKER"))
        draft = graph.draft_answer(mask_sensitive(question), safe_search, writer=NameModel(writer, names),
                                  checker=NameModel(checker, names), gather_model=NameModel(graph.OpenAIModel("GATHER"), names),
                                  gather_tools=StaffToolbox(safe_search), memories=STAFF_RULES, who={"role": "교직원"}, explain_conflict=True)
    except ApiError:
        raise
    except Exception as error:
        raise ApiError(503, "UPSTREAM_UNAVAILABLE") from error
    if draft.get("tasks"):
        return {"answer": task_answer(draft["tasks"]), "evidence": [], "conflict": False}
    evidence = [sources[e["chunk_id"]] for e in draft["evidence"] if e["chunk_id"] in sources]
    if draft["conflict"]:
        # 두 자료가 어떻게 다른지 AI가 인용과 함께 쓴 글. 글이 비었거나 검사를 통과 못 하면 고정 안내로 대신해요.
        explained = draft["check_result"]["passed"] and draft.get("conflict_text") and evidence
        return {"answer": draft["text"] if explained else "자료마다 내용이 달라요. 아래 두 자료를 확인해 주세요.",
                "evidence": evidence, "conflict": True}
    missing = draft["no_evidence"] and not draft.get("partial")  # 일부만 답한 글도 no_evidence라, 찾은 것까지 버리지 않게 갈라요
    answer = draft["text"]
    if draft.get("partial"):
        # 보호자 답의 "선생님이 확인한 뒤 알려 드릴게요"는 선생님이 읽을 말이 아니라서, 못 찾은 것을 그대로 적어요.
        gaps = ", ".join(f"‘{item}’" for item in draft["unanswered"])
        answer = "\n".join([*(fact["text"] for fact in draft["facts"]), f"{gaps}에 대해서는 자료에서 다 확인하지 못했어요. 원에 한 번 더 확인해 주세요."])
    if missing or not draft["check_result"]["passed"]:
        if writer.failed or checker.failed:
            raise ApiError(503, "UPSTREAM_UNAVAILABLE")
        if not missing and evidence and answer.strip():
            # 자료를 찾아 답까지 썼는데 검사만 못 넘었어요. "못 찾았어요"라고 하지 않고 답과 근거를 표시와 함께 보여 줘요.
            return {"answer": f"{answer}\n\n{UNCHECKED_NOTE}", "evidence": evidence, "conflict": False}
        evidence = []
    if not evidence:
        # 무엇을 찾아봤는지는 AI가 따로 적어 둔 글에만 있어요. 검사를 거치지 않은 글이라 받은함처럼 확인 전이라고 붙여요.
        note = mask_sensitive(str(draft.get("teacher_note") or "")).strip()
        answer = f"{NOT_FOUND}\n\n{note}\n\n{NOTE_LABEL}" if note else NOT_FOUND
    return {"answer": answer,
            "evidence": evidence, "conflict": False}
