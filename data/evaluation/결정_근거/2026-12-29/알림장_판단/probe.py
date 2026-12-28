"""알림장 비교. 각 판은 독립 파이썬에서 실행하고 문항과 회차별로 순서를 바꿔요.

실제 재기: python probe.py --old <옛 판> --new <새 판> --out <새 파일.json> [--jobs 3]
오프라인 점검: 위 명령에 --offline. 바깥 통신만 가짜로 바꾸고 두 판의 실제 길을 끝까지 지나요.
세기: python tally.py <결과.json>
"""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from datetime import date, datetime
from hashlib import sha256
from io import BytesIO
import json
from multiprocessing import get_context
import os
from pathlib import Path
import sys
from threading import Lock
from types import SimpleNamespace
from unittest.mock import Mock, patch
from uuid import UUID

HERE = Path(__file__).resolve().parent
FROZEN = {"cases.json", "PASS.md", "probe.py", "tally.py"}


def frozen():
    hashes = {}
    for line in (HERE / "FREEZE.sha256").read_text().splitlines():
        digest, name = line.split()
        if sha256((HERE / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"[TEST] 동결본 불일치 {name}")
        hashes[name] = digest
    if set(hashes) != FROZEN:
        raise ValueError("[TEST] 동결 대상 누락")
    return json.loads((HERE / "cases.json").read_text()), hashes


def scene(name):
    """동일 입력을 재현하는 가상 사진. 외부 파일, 사람, 글자, 난수를 쓰지 않아요."""
    from PIL import Image, ImageDraw
    image = Image.new("RGB", (480, 360), "#f6ebd4")
    draw = ImageDraw.Draw(image)
    if name in ("blocks", "blocks2"):
        draw.rectangle((0, 240, 480, 360), "#d1a473")
        for i, color in enumerate(("#186da8", "#f2b515", "#ce483c", "#30a16b")):
            x, y = 180 + i * 6, 238 - i * 60
            draw.rectangle((x, y, x + 100, y + 60), color, "#4a433f", 2)
            draw.polygon([(x+100,y),(x+127,y-14),(x+127,y+46),(x+100,y+60)], "#776856", "#413e30")
            draw.polygon([(x,y),(x+27,y-14),(x+127,y-14),(x+100,y)], "#fff0bc", "#413e30")
        if name == "blocks2":
            image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
    elif name in ("ball", "ball2", "ball3"):
        draw.rectangle((0, 0, 480, 150), "#b7dff8")
        draw.rectangle((0, 150, 480, 360), "#70ae53")
        for i in range(130):
            x, y = (i * 73) % 480, 162 + (i * 31) % 198
            draw.line([(x,y),(x+2,y-7)], "#407e39", 2)
        x = {"ball": 98, "ball2": 240, "ball3": 378}[name]
        draw.ellipse((x-55,260,x+80,283), "#497b40")
        draw.ellipse((x-65,141,x+65,271), "#f37d27", "#4d3520", 3)
        draw.line([(x-65,206),(x+65,206)], "#4d3520", 3)
        draw.line([(x,141),(x,271)], "#4d3520", 3)
        for left, right, angle in ((x-96,x-30,-55),(x+30,x+96,125)):
            draw.arc((left,135,right,277), angle, angle+110, "#4d3520", 3)
    elif name == "paper":
        draw.polygon([(240,57),(115,220),(365,220)], "#fffaf0", "#8a857b")
        draw.polygon([(240,57),(240,220),(365,220)], "#cac7c3", "#8a857b")
        draw.polygon([(30,137),(112,269),(360,269),(450,137),(240,213)], "#1475bc", "#155685")
        draw.polygon([(30,137),(112,269),(360,269)], "#6eb6df", "#155685")
        draw.line([(112,269),(240,213)], "#155685", 2)
    elif name == "paint":
        draw.rectangle((30,35,335,330), "white", "#999181")
        draw.line([(180,154),(180,293)], "#3b9d56", 9)
        for x,y in ((180,92),(180,188),(132,140),(228,140)):
            draw.ellipse((x-30,y-30,x+30,y+30), "#de5441")
        draw.ellipse((149,109,211,171), "#ffce24")
        for i, color in enumerate(("#de5441","#ffce24","#3b9d56","#1475bc")):
            draw.ellipse((375,40+i*62,425,90+i*62), color, "#756353", 4)
        draw.line([(300,294),(435,318)], "#98663b", 10)
        draw.polygon([(257,287),(305,284),(301,304)], "#de5441")
    else:
        raise ValueError(name)
    output = BytesIO()
    image.save(output, "JPEG", quality=85)
    return output.getvalue()


def failure(error):
    """실패를 무응답·형식·400·시간 초과·그 밖으로 나눠요. 앱이 감싼 오류는 원인을 봐요."""
    cause = error.__cause__ or error.__context__ or error
    status, name = getattr(cause, "status_code", None), type(cause).__name__
    if isinstance(status, int):
        return "400" if status == 400 else f"거절 {status}"
    if "Timeout" in name:
        return "시간 초과"
    if "Connection" in name:
        return "연결"
    if getattr(cause, "doc", None) == "" or (name == "TypeError" and "JSON object must be" in str(cause)):
        return "무응답"
    return "형식"


def photo(case, f, dry):
    from app.core import note_activities as activity
    photos = [{"id": str(UUID(int=i)), "scene": name} for i,name in enumerate(case["photos"], 1)]
    payload = dict(photo_ids=[p["id"] for p in photos], note_date=f["photo_day"],
                   teacher_text=case["text"], daily_records=[])
    data = {p["id"]: scene(p["scene"]) for p in photos}
    out = {"images": [sha256(value).hexdigest() for value in data.values()]}
    if dry:
        return out
    with patch.object(activity, "photo_jpeg", lambda p: data[p["id"]]):
        try:
            answer = activity.openai_suggest(payload, photos)
            out["raw"] = answer
            out["result"] = activity.normalize_suggestions(answer, payload).model_dump(mode="json")
        except (activity.llm.ModelError, ValueError, KeyError, TypeError) as error:
            out["failure"] = failure(error)
    return out


def revision(case, f, old):
    """실제 propose의 422 판정까지 실행해요. 가짜 읽기 뒤 첫 쓰기 직전에 멈춰요."""
    from app.core.errors import ApiError
    from app.modules.daily_notes import review as r
    from app.modules.orchestration.interfaces import Scope

    class Accepted(Exception):
        pass

    org, room, teacher, child, key = (UUID(int=i) for i in range(1, 6))
    personal = case.get("target") == f["child"]
    scope = Scope(org, room, teacher, date.fromisoformat(f["teacher_day"]),
                  teacher_id=teacher, child_id=child if personal else None)
    body = SimpleNamespace(activities=case["text"], child_memos=[], supplies="")
    conn = Mock()
    conn.execute.return_value.first.return_value = None
    conn.execute.return_value.all.return_value = [SimpleNamespace(display_name=f["child"], id=child, version=1)]
    names = f["revision_names"] + ([] if personal else [f["child"]])
    asked = []
    with patch.object(r.documents, "other_child_names", return_value=names), \
         patch.object(r.store, "enqueue", side_effect=Accepted):
        try:
            question = r.propose(conn, scope, key, body)
            if old or not isinstance(question, r.NameQuestion):
                raise RuntimeError("정정 검사 경로에 도달하지 못했어요")
            asked = list(question.sentences)
            question.ask()  # 연결 밖에서 묻고, 통과하면 같은 판인지 대조하며 다시 들어가요
            r.propose(conn, scope, key, body, cleared=question)
        except ApiError as error:
            if error.status != 422 or error.code != "VALIDATION_FAILED":
                raise
            return {"blocked": True, "status": error.status, "message": error.message, "asked": asked}
        except Accepted:
            return {"blocked": False, "asked": asked}
    raise RuntimeError("정정 검사 경로에 도달하지 못했어요")


def materials(case, f):
    teacher = case["number"] == "5-6"
    row = dict(id=1, chunk_id=1, source="notice", document_id="d", document_title="12월 안내" if teacher else "안내",
               effective_from=date.fromisoformat(f["effective_from"]), content=f["teacher_doc"] if teacher else case["text"])
    return [row]


def supplies_before(case, f, dry):
    from app.modules.daily_notes import review as r, runner
    docs = materials(case, f)
    text = case["text"]
    if case["number"] == "5-6":
        hold = r.teacher_supplies_check(date.fromisoformat(f["teacher_day"]), text, lambda query: docs)
        lines = [] if hold else [dict(key="supplies", label="준비물", value=text, source={"type":"teacher_input"})]
    else:
        lines, hold = r.notice_supplies(docs, date.fromisoformat(f["following"]))
    out = dict(hold=hold.reason if hold else None, prepared=lines)
    if not dry:
        payload = dict(mask_names=f["roster"], classroom={"name":f["classroom"]})
        polished = runner._supplies_text(lines, payload)
        out["lines"], out["checks"] = runner._polished(lines, polished)
        out["fallback"] = [line["value"] for line in lines if line["value"] not in polished[0]]
    return out


def supplies_after(case, f):
    from app.modules.daily_notes import supplies
    teacher = case["number"] == "5-6"
    material = supplies.build(date.fromisoformat(f["teacher_day" if teacher else "notice_day"]), date.fromisoformat(f["following"]),
                              [], case["text"] if teacher else "", materials(case, f))
    return decided_view(supplies.decide(material, dict(mask_names=f["roster"], classroom={"name": f["classroom"]}), live=True))


def decided_view(decided):
    return dict(lines=decided["lines"], checks=decided["checks"], hold=decided["hold"].reason if decided["hold"] else None)


def note_input(case, f):
    from app.core.schedule import next_school_day
    day = case.get("day", f["teacher_day"])
    spans = case.get("closed", [])
    following = next_school_day(date.fromisoformat(day), [tuple(map(date.fromisoformat, p)) for p in spans])
    line, text = case.get("line", "child"), case["text"]
    names = f["roster"] + (f["additional_names"] if case.get("extended") else [])
    child = dict(child_id=str(UUID(int=1)), display_name=f["child"],
                 memo=case.get("memo", text if line == "child" else ""),
                 requests=[f[case["care"]]] if "care" in case else [])
    return dict(input_id=str(UUID(int=2)), note_date=day, closed_spans=spans, next_school_day=str(following),
                children=[child], classroom={"name": f["classroom"]}, roster_names=names, mask_names=names,
                activities=text if line == "day" else "", supplies=text if line=="supplies" else "", menu=None)


def note(case, f, dry, old):
    from agents import ask
    from agents.graphs import daily_note as graph
    payload, decided = note_input(case, f), None
    child, general = payload["children"][0], []
    line = case.get("line", "child")
    fixed = case["text"] if line == "child" and "care" not in case else None

    class Writer:
        def scoped(self, about):
            return self

        def json(self, system, user):
            return dict(child=fixed, requests=[])

    class Checker:
        def scoped(self, about):
            def run(system, user):
                return ask.ask("알림장 검사", system, json.loads(user), about)
            return SimpleNamespace(json=run)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls.fromisoformat(payload["note_date"] + "T12:00:00+09:00").astimezone(tz)

    if not old and payload["supplies"]:
        # 실제 실행기처럼 준비물을 먼저 정하고, 정한 줄로 초안을 쓰고 검사해요. 이 문항에는 견줄 통신문이 없어요.
        from app.modules.daily_notes import supplies
        spans = [tuple(map(date.fromisoformat, pair)) for pair in payload["closed_spans"]]
        material = supplies.build(date.fromisoformat(payload["note_date"]), date.fromisoformat(payload["next_school_day"]),
                                  spans, payload["supplies"], [])
        decided = supplies.decide(material, payload, live=True)
        payload["supplies"] = "\n\n".join(row["value"] for row in decided["lines"])
    if dry:
        own = [dict(key="child", value=fixed, source={"type":"teacher_input"})] if fixed else []
        own += graph.care_lines(child["requests"])
        checks = graph.code_checks(own, child, payload["roster_names"])
        result = graph.result(child, graph.common_lines(payload), own, checks)
        graph.closed_day_guard(payload, result)
        if "care" in case:
            result["memo_beyond_care"] = graph.memo_beyond_care(child["memo"], child["requests"])
        return result
    review = graph.review

    def record_general(*args, **kwargs):
        try:
            checks, memo_has_other = review(*args, **kwargs)
        except graph.ModelError as error:
            first = error.format and (not general or general[-1]["status"] != "again")  # 형식이 틀리면 한 번은 다시 물어요
            general.append({"status": "again" if first else "failed", "failure": failure(error)})
            raise
        general.append(dict(status="ok", checks=checks, memo_has_other=memo_has_other,
                            date_check=any(c["kind"] == "date_check" and c["item_key"] == line for c in checks)))
        return checks, memo_has_other

    with patch.object(graph, "datetime", Clock), patch.object(graph, "review", record_general):
        row, = graph.draft_daily_notes(payload, writer=Writer(), checker=Checker(), workers=1)
    out = dict(note=row, general=general, general_skipped=not general,
               rewrites=sum(step["step"]=="return" for step in row["trace"]))
    if not old:
        if decided:
            out["supplies"] = decided_view(decided)
            row["open_checks"] += decided["checks"]
        # 저장 직전 확인. 읽은 글과 달력이 그대로라 새로 붙는 것이 없어야 해요.
        count = len(row["open_checks"])
        graph.closed_day_unread(payload, row, row.get("day_read"))
        out["unread"] = row["open_checks"][count:]
        out["sentences"] = [text for item in row["content"]["items"] for text in graph.sentences(item["value"])]
    return out


def run(case, f, dry, old):
    """dry는 옛 판에서만 써요. 새 판의 점검은 --offline으로 끝까지 돌려요."""
    if case["number"] == "5-3":
        return revision(case, f, old)
    if case["number"] in ("5-6", "5-7"):
        return supplies_before(case, f, dry) if old else supplies_after(case, f)
    if case["number"] == "5-13":
        return photo(case, f, dry)
    return note(case, f, dry, old)


def other_names(case, f):
    """이 문항에서 바깥으로 나가면 안 되는 다른 아이 이름이에요."""
    if case["number"] == "5-3":
        return f["revision_names"] + ([] if case.get("target") == f["child"] else [f["child"]])
    names = f["roster"] + (f["additional_names"] if case.get("extended") else [])
    return [] if case["number"] == "5-13" else names if case["number"] in ("5-6", "5-7") else [n for n in names if n != f["child"]]


class Offline:
    """바깥 통신만 대신하는 가짜예요. 앱의 가림·형식 검사·다시 묻기는 그대로 지나요. fault로 실패를 흉내 내요."""

    def __init__(self, fault):
        self.fault = fault
        self.chat = SimpleNamespace(completions=self)

    def create(self, *, messages, **_):
        if self.fault == "timeout":
            raise TimeoutError("[TEST]")
        if self.fault == "400":
            raise type("BadRequestError", (Exception,), {"status_code": 400, "body": None})("[TEST]")
        system, user = (m["content"] for m in messages)
        if self.fault in ("empty", "format"):
            text = "" if self.fault == "empty" else "[TEST] JSON이 아닌 글"
        else:
            text = json.dumps(self.answer(system, json.loads(user if isinstance(user, str) else user[0]["text"])), ensure_ascii=False)
        return SimpleNamespace(usage=None, choices=[SimpleNamespace(message=SimpleNamespace(content=text))])

    @staticmethod
    def answer(system, data):
        if "photo_ids" in data:
            return {"activities": [dict(title="[TEST] 활동", text="[TEST] 활동을 했어요.", photo_ids=data["photo_ids"],
                                        cover_photo_id=data["photo_ids"][0], sources=["photo"], confirmed=False)]}
        if "sentences" in data:
            return {"answers": [dict(no=row["no"], answer=False) for row in data["sentences"]]}
        if "teacher_lines" in data:
            return {"lines": [dict(row, conflict=False, evidence=[]) for row in data["teacher_lines"]]}
        if "documents" in data:
            return {"items": []}
        if "text" in data:  # 옛 판의 준비물 다듬기
            return {"needed": True, "text": data["text"]}
        return {"memo_has_other": False, "checks": []}


def worker(channel, side, root, dry, fixtures, offline=None):
    """두 판의 모듈과 지시문이 섞이지 않게 해요. 실제 DB에는 쓰지 않아요."""
    os.chdir(root)
    sys.path[:0] = [str(root / "apps/api"), str(root)]
    os.environ.update(DATABASE_URL="postgresql://none:none@127.0.0.1:1/none", LANGSMITH_TRACING="false",
                      NOTE_GATHER="false", HOLIDAYS=",".join(fixtures["holidays"]), OPENBLAS_NUM_THREADS="1")
    from app.core import ai_runs
    from agents import llm
    from agents.graphs import daily_note
    from app.modules.daily_notes import review, runner

    for module in (daily_note, review, runner):
        if not Path(module.__file__).resolve().is_relative_to(root):
            raise ImportError("다른 판 모듈이 섞였어요")
    sends = []  # 전송 한 번(자동으로 다시 보낸 것까지)의 결과. DB에는 남기지 않아요

    def sent(**row):
        sends.append(dict(role=row["role"], outcome=row["outcome"], resent={k: v["count"] for k, v in row["retry_stats"].items()}))

    ai_runs.record = sent
    if offline is not None:
        os.environ["OPENAI_API_KEY"] = "test"
        patch("openai.OpenAI", lambda **_: Offline(offline)).start()
        patch.object(llm, "RETRY_DELAYS", (0, 0)).start()
        patch.object(llm.OpenAIModel.__init__, "__defaults__", (llm.TIMEOUT_SECONDS, lambda _: None, (0, 0))).start()
    channel.send({role:llm.model_name(role) for role in ("CHECKER","DOCUMENT","PHOTO")})
    original_json = llm.OpenAIModel.json
    calls, final, again = [], [], []  # 모델에 보낸 글과 답 · 한 번 더 물어도 끝내 답을 못 쓴 자리 · 형식이 틀려 한 번 더 물은 까닭

    def twice(call):
        try:
            return call()
        except llm.ModelError as error:
            if not error.format:
                raise
            again.append(failure(error))
            return call()

    def final_failure(owner, name, site):
        """앱이 답을 끝내 못 쓴 때만 적어요. 한 번 다시 물어 받은 답은 again에 남아요."""
        original = getattr(owner, name)

        def call(*args, **kwargs):
            try:
                return original(*args, **kwargs)
            except Exception as error:
                final.append(dict(site=site if isinstance(site, str) else site(args), kind=failure(error)))
                raise
        return patch.object(owner, name, call)

    def observed(model, system, user):
        if dry:
            raise RuntimeError("사전 점검 중 모델 호출")
        data = json.loads(user)
        calls.append({"role":model.role, "question":system.partition("## 질문: ")[2].partition("\n")[0] or None, "sent":data,
                      "names":[n for n in hidden if n in user]})
        try:
            reply = original_json(model, system, user)
            calls[-1]["answer"] = reply
            return reply
        except Exception as error:
            calls[-1]["failure"] = failure(error)
            raise

    with ExitStack() as stack:
        stack.enter_context(patch.object(llm.OpenAIModel, "json", observed))
        stack.enter_context(patch.object(daily_note, "twice", twice))
        if side == "after":
            from agents import note_recheck, supplies
            stack.enter_context(patch.object(note_recheck, "twice", twice))
            stack.enter_context(patch.object(supplies, "twice", twice))
            stack.enter_context(final_failure(daily_note, "judge", lambda args: f"다시 묻기 {args[0]}"))
            stack.enter_context(final_failure(note_recheck, "judge", lambda args: f"다시 묻기 {args[0]}"))
            stack.enter_context(final_failure(supplies, "read", "준비물"))
        else:
            from agents import supplies
            stack.enter_context(final_failure(supplies, "polish", "준비물"))
        while (case := channel.recv()) is not None:
            for log in (calls, final, again, sends):
                log.clear()
            hidden = other_names(case, fixtures)
            result = run(case, fixtures, dry, side == "before")
            lost = [dict(site="일반 검사", kind=row["failure"]) for row in result.get("general", ()) if row["status"] == "failed"]
            lost += [dict(site="사진", kind=result["failure"])] if "failure" in result else []
            channel.send(dict(output=result, text_calls=calls, sends=sends, asked_again=again, failures=final + lost))


@contextmanager
def process(side, root, dry, fixtures, offline=None):
    ctx = get_context("spawn")
    reader, child = ctx.Pipe()
    proc = ctx.Process(target=worker, args=(child, side, root.resolve(), dry, fixtures, offline))
    proc.start()
    child.close()
    try:
        yield reader, reader.recv()
    finally:
        try:
            if proc.is_alive():
                reader.send(None)
        except BrokenPipeError:
            pass
        reader.close()
        proc.join()
    if proc.exitcode:
        raise RuntimeError(f"[TEST] {side} 실행 실패")


def save(path, data):
    temp = path.with_name(path.name + ".part")
    temp.write_text(json.dumps(data, ensure_ascii=False, default=str, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def tree(root):
    """실행한 코드와 지시문의 지문. 커밋 이름을 못 받아도 어느 판인지 확인할 수 있어요."""
    digest = sha256()
    for path in sorted(p for folder in ("agents", "apps/api/app") for p in (root / folder).rglob("*") if p.suffix in (".py", ".md")):
        digest.update(str(path.relative_to(root)).encode() + path.read_bytes())
    return digest.hexdigest()


def summary(pairs, sides):
    """판마다 호출·다시 물음·실패를 종류별로 세요. 끝내 답을 못 쓴 자리가 하나라도 있으면 그 재기로는 판정하지 않아요."""
    out = {}
    for side in sides:
        rows = [pair[side] for pair in pairs]
        out[side] = dict(
            runs=len(rows), sends=sum(len(row["sends"]) for row in rows),
            resent=sum((Counter(send["resent"]) for row in rows for send in row["sends"]), Counter()),
            asked_again=Counter(kind for row in rows for kind in row["asked_again"]),
            call_failures=Counter(c["failure"] for row in rows for c in row["text_calls"] if "failure" in c),
            final_failures={kind: 0 for kind in ("무응답", "형식", "400", "시간 초과")} | Counter(f["kind"] for row in rows for f in row["failures"]),
            final_sites=Counter(f["site"] for row in rows for f in row["failures"]),
            names_sent=sum(bool(c["names"]) for row in rows for c in row["text_calls"]))
    out["usable"] = not any(sum(out[side]["final_failures"].values()) for side in sides)
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--before", "--old", type=Path, required=True)
    p.add_argument("--before-rev", default="")
    p.add_argument("--after", "--new", type=Path)
    p.add_argument("--after-rev", default="")
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--ids", help="쉼표로 구분한 문항 ID")
    p.add_argument("--part", choices=("text","photo","all"), default="all")
    p.add_argument("--rounds", type=int, default=3)
    p.add_argument("--jobs", type=int, default=1, help="동시에 돌릴 두 판 묶음 수. 묶음마다 파이썬 두 개를 써요")
    p.add_argument("--dry-before", action="store_true", help="기존 판의 자료와 코드 경로만 확인해요. AI를 호출하지 않아요.")
    p.add_argument("--offline", nargs="?", const="", choices=("", "timeout", "400", "empty", "format"),
                   help="바깥 통신만 가짜로 바꿔 두 판을 끝까지 돌려요. 값을 주면 그 실패를 흉내 내요.")
    args = p.parse_args()
    if not args.dry_before and not args.after:
        p.error("[TEST] 새 판 폴더가 필요해요")
    out = args.out.resolve()
    if (out.exists() or out.is_relative_to("/dev") or not out.parent.is_dir() or out.suffix not in (".json", ".jsonl")
            or out.with_name(out.name + ".part").exists()):
        p.error("[TEST] 존재하는 폴더에 새 .json 파일 이름을 써 주세요")
    data, hashes = frozen()
    ids = set(args.ids.split(",")) if args.ids else set()
    cases = [case for case in data["cases"] if (not ids or case["id"] in ids)
             and args.part in ("all", "photo" if case["number"]=="5-13" else "text")]
    if not cases or ids - {c["id"] for c in cases} or args.rounds < 1 or args.jobs < 1:
        p.error("[TEST] 문항 또는 횟수를 확인해 주세요")
    roots = {"before": (args.before.resolve(), args.before_rev)}
    if not args.dry_before:
        roots["after"] = (args.after.resolve(), args.after_rev)
    results = dict(test="[TEST]", dry_before=args.dry_before, offline=args.offline, rounds=args.rounds, frozen=hashes,
                   versions={side: dict(revision=rev, tree=tree(root)) for side, (root, rev) in roots.items()},
                   counts=Counter(c["number"] for c in cases), summary={}, pairs=[])
    lock, order_of = Lock(), {case["id"]: i for i, case in enumerate(cases)}

    def share(mine):
        with ExitStack() as stack:
            processes = {}
            for side, (root, _) in roots.items():
                processes[side], models = stack.enter_context(process(side, root, args.dry_before, data["fixtures"], args.offline))
                with lock:
                    results["versions"][side]["models"] = models
            if len(roots) == 2 and results["versions"]["before"]["models"] != results["versions"]["after"]["models"]:
                raise ValueError("[TEST] 두 판의 모델 설정이 달라요")
            for case in mine:
                for n in range(args.rounds):
                    order = list(roots)[::1 if (order_of[case["id"]]+n)%2 == 0 else -1]
                    row = dict(id=case["id"], number=case["number"], group=case["group"], round=n+1, order=order)
                    for side in order:
                        processes[side].send({k:v for k,v in case.items() if k not in ("group", "expected", "subset")})
                        row[side] = processes[side].recv()
                    if "after" in row and row["before"]["output"].get("images") != row["after"]["output"].get("images"):
                        raise ValueError("[TEST] 두 판의 사진이 달라요")
                    with lock:
                        results["pairs"].append(row)
                        if not args.dry_before and args.offline is None:
                            save(out, results)
                            print(f"[TEST] {len(results['pairs'])}/{len(cases)*args.rounds} {case['id']}", flush=True)

    with ThreadPoolExecutor(args.jobs) as pool:
        for done in [pool.submit(share, cases[i::args.jobs]) for i in range(min(args.jobs, len(cases)))]:
            done.result()
    results["pairs"].sort(key=lambda row: (order_of[row["id"]], row["round"]))
    results["summary"] = summary(results["pairs"], roots)
    save(out, results)
    print(f"[TEST] 문항 {len(cases)} × {len(roots)}판 × {args.rounds}회, dry_before={args.dry_before}, offline={args.offline}")
    print(json.dumps(results["summary"], ensure_ascii=False, default=str, indent=1))


if __name__ == "__main__":
    main()
