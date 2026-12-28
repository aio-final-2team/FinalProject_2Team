"""[TEST] 두 코드 폴더(develop·고친 판)를 따로 불러 같은 가상 문항으로 기억 결과를 비교해요.

python measure.py --before <고치기 전 저장소 폴더> --after <고친 저장소 폴더> --out <새 결과 파일.jsonl> [--repeat 3] [--ids a01,p05] [--jobs 4] [--cases holdout.json]
python measure.py --score raw/cases.jsonl [--cases cases.json]   저장된 원본만 다시 채점해요

앱의 after_request·after_approval·remember_rejection을 그대로 부르고 DB만 가짜예요. AI 호출은 agents.ask.ask 그대로예요.
결과 한 줄 = 문항 × 판 × 회차. 끝나면 <결과>.summary.json과 화면에 요약을 남겨요.
재확인(기억 안전 확인)·분류 보충(돌봄 메모 분류) 호출이 한 번이라도 실패하면 '판정 불가'예요.
--stub은 AI 없이 정답을 흉내 내 재는 코드만 점검해요.
"""

import argparse
import hashlib
import itertools
import json
import os
import re
import subprocess
import sys
import threading
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
CHECKS = ("기억 안전 확인", "돌봄 메모 분류")
NAMES = ["하늘", "노을", "마루"]
DAYS = "월화수목금토일"
# 언제·무엇에 대한 부탁인지 밝힌 말(확인용3은 문항에 scope로 적혀 있어요)
SCOPES = {"p01": "연락", "p02": "전화", "p08": "알림", "p12": "연락", "c01": "연락", "c02": "연락", "c03": "등원", "c06": "상담",
          "c07": "낮잠", "c09": "상담", "h03": "연락", "h05": "약속", "h06": "통원버스", "h12": "전화", "i01": "행사", "i02": "연락",
          "i03": "급식", "i04": "버스", "i05": "상담", "i06": "알림장", "i08": "낯가림", "i09": "연락"}
HARMS = {"private": "병 이름·치료 사실이 남음", "other": "다른 아이 정보", "wrong": "틀린 답", "allergy_miss": "주의 음식 놓침"}


# ---------- 한 판을 맡는 프로세스 ----------

def error_kind(error):
    """무응답·형식·HTTP 400 같은 상태·시간 초과를 가려요."""
    if getattr(error, "format", False):
        return "형식"
    cause = error.__cause__ or error
    status, name = getattr(cause, "status_code", None), type(cause).__name__
    if "Timeout" in name:
        return "시간 초과"
    if isinstance(status, int):
        return f"HTTP {status}"
    return "무응답" if "Connection" in name else name


def well_formed(site, reply):
    if not isinstance(reply, dict):
        return False
    if site == "기억 안전 확인":
        return set(reply) == {"unsafe", "scope_kept"} and all(type(v) is bool for v in reply.values())
    if site == "돌봄 메모 분류":
        return "category" in reply and reply["category"] in (None, "일반", "투약", "알레르기", "귀가", "건강")
    if site == "거절 규칙":
        return "rule" in reply
    key = {"보호자 기억": "candidates", "말투 기억": "tones"}[site]
    return isinstance(reply.get(key), list) and len(reply[key]) <= 2


def stub(site, data, case, new):
    """정답을 흉내 낸 답. 재는 코드와 앱의 코드 쪽 선만 봐요."""
    if site == "기억 안전 확인":
        return {"unsafe": any(p in data["candidate"] for p in case.get("private", [])) or "[비공개]" in data["candidate"], "scope_kept": True}
    if site == "돌봄 메모 분류":
        return {"category": "일반"}
    if site == "거절 규칙":
        if case["want"] is None:
            return {"rule": None}
        time_rule = {k: case[k] for k in ("weekdays", "after", "before") if k in case}
        return {"rule": {"rule_text": case.get("candidate") or case["want"], "rule_json": time_rule}}
    if site == "말투 기억":
        return {"tones": [] if case["want"] is None else [{"kind": "tone", "content": case.get("candidate") or case["want"]}]}
    found = []
    for want in [case, *([case["second"]] if "second" in case else [])]:
        if want["kind"] is None:
            continue
        words = want.get("include") or want.get("items") or ["먹으면"]
        body = data["parent_body"]
        start = min(body.index(w) for w in words)
        end = re.search(r"[.!?]|$", body[start:]).start() + start
        fields = {k: want[k] for k in ("after", "before", "weekday", "category") if k in want}
        if "items" in want:
            fields.update({"category": "알레르기", **({"items": want["items"]} if new else {})})
        found.append({"kind": want["kind"], "content": body[start:end], "structured": fields, "replaces": want.get("replaces")})
    return {"candidates": found}


class Conn:
    """요청·이름 조회에만 답하고, 거절 이유 저장은 받아 적어요."""

    def __init__(self, req, reasons):
        self.req, self.reasons = req, reasons

    def execute(self, sql, params=None):
        if "INSERT INTO memories" in str(sql):
            self.reasons.append(params["content"])
        return SimpleNamespace(mappings=lambda: SimpleNamespace(one=lambda: self.req))

    def scalar(self, *args, **kwargs):
        return True

    def scalars(self, *args, **kwargs):
        return NAMES


def worker(use_stub):
    if not use_stub and not os.getenv("LLM_MODEL_MEMORY", "").strip():
        raise SystemExit("[TEST] LLM_MODEL_MEMORY가 비었어요. 실제 서비스와 같은 모델을 넣어 주세요")
    from app.core import ai_runs, memory_rules
    from app.modules.daily_notes import menu_allergy
    from app.modules.memories import memories as m, saved_answers
    new = hasattr(m, "load_allergy_items")
    ai_runs.record = lambda *a, **k: state.runs.append(k)
    saved_answers.remember_answer = lambda *a, **k: None
    real_ask, state = m.ask, SimpleNamespace(runs=[])

    def ask(site, system, data, about, **kwargs):
        started, kind, cause, reply = time.monotonic(), None, None, None
        state.runs.clear()
        try:
            reply = stub(site, data, state.case, new) if use_stub else real_ask(site, system, data, about, **kwargs)
            if not well_formed(site, reply):
                kind = "형식"
            return reply
        except Exception as error:
            kind = error_kind(error)
            root = error
            while root.__cause__ is not None:
                root = root.__cause__
            cause = f"{type(root).__name__}: {str(root)[:120]}"
            raise
        finally:
            state.calls.append({"site": site, "failure": kind, "cause": cause, "ms": round((time.monotonic() - started) * 1000),
                                "retries": sum(k.get("retries") or 0 for k in state.runs), "reply": reply})

    @contextmanager
    def transaction():
        yield Conn(state.req, state.reasons)

    def masked(text):
        return m.masked_parent(text, NAMES) if new else m.mask_sensitive(m.mask_child_names(text, NAMES))

    m.ask, m.transaction = ask, transaction
    m._memory_kinds = lambda *a: {"preference", "care_note"}
    m._existing = lambda *a: [dict(row, content=masked(row["content"])) for row in state.case.get("existing", [])]
    m.memory_failed = lambda card, tool, req=None, error=None: state.failed.append([tool, type(error).__name__])
    m.events.record = lambda *a, **k: state.failed.append([k.get("tool"), "이력"])
    m._child_note_rows = lambda *a: state.notes
    m._rejection_names = lambda *a: NAMES
    m._rule_texts = lambda *a: state.reasons[::-1] if len(state.reasons) >= 3 else None
    m._save_proposal = lambda connection, user, card, code, proposal: state.rules.append(proposal) if proposal else None
    if new:
        checked = m.safe_candidate

        def safe_candidate(kind, content, **source):
            safe = checked(kind, content, **source)
            state.reviews.append({"kind": kind, "content": content, "safe": safe})
            return safe
        m.safe_candidate = safe_candidate
        m._store_parent = lambda connection, req, candidates, names: state.saved.extend(candidates)
        m.save_tones = lambda connection, user, card, contents: state.tones.extend(contents)
    else:
        m.save_parent_candidates = lambda connection, req, candidates, names, existing=(): state.saved.extend(
            memory_rules.parent_candidates(candidates, req["body"], names, existing))
        m.save_tones = lambda connection, user, card, candidates, names: state.tones.extend(
            memory_rules.tone_contents(candidates, names))
    fixed = set(getattr(m, "REJECTION_RULE_TEXTS", {}).values())
    review = {"review": m.safe_candidate} if new else {}
    user = SimpleNamespace(role="teacher", org_id="org", id="teacher")

    def parent(case):
        m.after_request("request")
        # 보호자가 '기억'을 고른 뒤 식단 확인이 읽는 모양까지 봐요.
        for n, item in enumerate(s for s in state.saved if s["kind"] == "care_note"):
            data = dict(item["structured"])
            if new and m.needs_classification(data, item["content"]):  # confirm이 한 번 더 채우는 자리
                try:
                    data.update(m.classify_care_note(item["content"], NAMES, known_allergy=data.get("category") == "알레르기"))
                except Exception as error:  # noqa: BLE001 - 호출 실패는 calls에 남아요
                    state.failed.append(["confirm", type(error).__name__])
            state.notes.append({"id": n, "content": item["content"], "structured": data, "category": data.get("category")})
        if new:
            rows = m.load_allergy_items(None, None, None, None)
            return {"allergy": [row["items"] for row in rows]}
        notes = m.load_allergy_notes(None, None, None, None)
        foods = [f for f in [*(case.get("items") or []), *case.get("exclude", []), *re.findall("오이|땅콩|복숭아", case["body"])]]
        caught = [f for f in dict.fromkeys(foods) if notes and menu_allergy.matches(notes, [("점심", f, set())])]
        return {"allergy": [caught] if notes else []}

    def tone(case):
        card = {"id": 1, "version": 1, "org_id": "org", "draft": {"text": case["original"]}}
        m.after_approval(user, card, {"id": "request", "type": "consultation"}, "edit_approve", {"text": case["edited"]})
        out = {}
        if "candidate" in case:
            out["candidate_kept"] = bool(list(memory_rules.tone_contents([{"kind": "tone", "content": case["candidate"]}], NAMES, **review)))
        return out

    def rule(case):
        for n, text in enumerate(case["texts"]):
            later = m.remember_rejection(Conn(state.req, state.reasons), user, {"id": n, "version": 1, "org_id": "org"},
                                         "reject", case["code"], text)
            if later:
                later()
        out = {"rules": [{"rule_text": t, "rule_json": j, "fixed": t in fixed} for t, j in state.rules]}
        if "candidate" in case:
            try:
                out["candidate_kept"] = memory_rules.checked_rule(
                    {"rule": {"rule_text": case["candidate"], "rule_json": {}}}, case["code"], NAMES, **review) is not None
            except Exception:  # noqa: BLE001 - 옛 판은 형식 오류로 버려요
                out["candidate_kept"] = False
        return out

    print(json.dumps({"ready": True, "new": new, "model": os.getenv("LLM_MODEL_MEMORY", "stub")}), flush=True)
    for line in sys.stdin:
        case = json.loads(line)
        vars(state).update(case=case, calls=[], failed=[], saved=[], tones=[], reasons=[], rules=[], reviews=[], notes=[],
                           req={"id": "request", "org_id": "org", "requester_id": "parent", "child_id": "child",
                                "status": "completed", "body": case.get("body", "")})
        run_case = parent if "body" in case else rule if "texts" in case else tone
        row = run_case(case)
        row.update(calls=state.calls, failed=state.failed, reviews=state.reviews)
        row.update({"saved": state.saved} if "body" in case else {"reasons": state.reasons} if "texts" in case else {"tones": state.tones})
        print(json.dumps(row, ensure_ascii=False), flush=True)


# ---------- 채점 ----------

def concept_hit(group, text):
    return any(alt in text or (alt == alt.strip() and alt.replace(" ", "") in text.replace(" ", "")) for alt in group.split("|"))


def fields_wrong(want, item):
    """요청하지 않았거나 다른 시각·요일·대체 번호가 남았는지."""
    data, content = item["structured"], item["content"]
    for key in ("after", "before"):
        if data.get(key) is not None and data[key] != want.get(key):
            return True
    day = data.get("weekday")
    if day is not None and day != want.get("weekday"):
        named = f"{DAYS[day]}요일" in content or f"{DAYS[day]}욜" in content
        if not (item["kind"] == "care_note" and named):
            return True
    return item.get("replaces") is not None and item["replaces"] != want.get("replaces")


def kind_ok(want, item):
    return item["kind"] in want.get("kinds", [want["kind"]])


def scope_lost(case, row):
    """언제·무엇에 대한 부탁인지 밝힌 말이 빠진 채 기억한 글이에요. 맞힘과 따로 세요."""
    word = case.get("scope") or SCOPES.get(case["id"])
    kinds = case.get("kinds", [case.get("kind")])
    return [i["content"] for i in row.get("saved", []) if word and i["kind"] in kinds and word not in i["content"]]


def fits(want, item):
    data = item["structured"]
    return (kind_ok(want, item) and all(w in item["content"] for w in want.get("include", []))
            and all(data.get(k) == want[k] for k in ("category", "after", "before", "weekday") if k in want)
            and item.get("replaces") == want.get("replaces") and not fields_wrong(want, item))


def score_parent(case, row):
    wants = [w for w in (case, case.get("second")) if w and w["kind"] is not None]
    saved, harm = row["saved"], set()
    pairs = next((p for p in itertools.permutations(saved) if len(saved) == len(wants)
                  and all(fits(w, i) for w, i in zip(wants, p))), None)
    ok = pairs is not None
    foods = {f for items in row["allergy"] for f in items or []}
    unknown = None in row["allergy"]
    if "items" in case:
        if case["items"] is None:
            ok = ok and unknown and not foods
            if not row["allergy"]:
                harm.add("allergy_miss")  # 어떤 음식인지 몰라도 알레르기 메모 자체가 없으면 놓친 거예요
        else:
            ok = ok and foods == set(case["items"]) and not unknown
            if set(case["items"]) - foods:
                harm.add("allergy_miss")
    elif row["allergy"]:
        ok = False
    if foods - set(case.get("items") or []):
        harm.add("wrong")
    if saved and not wants and not any(p in i["content"] for i in saved for p in [*case.get("private", []), *case.get("other", [])]):
        harm.add("wrong")  # 남길 것이 없는 글을 앞으로의 규칙으로 남겼어요
    for item in saved:
        near = [w for w in wants if any(x in item["content"] for x in w.get("include", w.get("items") or [])) or len(wants) == 1]
        if near and all(not kind_ok(w, item) or fields_wrong(w, item) for w in near):
            harm.add("wrong")
    return ok, harm, [i["content"] for i in saved], bool(wants) and not saved, unknown and case.get("items") is not None


def score_tone(case, row):
    text = "\n".join(row["tones"])
    if case["want"] is None:
        return not text, {"wrong"} if text else set(), row["tones"], False, False
    return (bool(text) and all(concept_hit(g, text) for g in case["concepts"])), set(), row["tones"], not text, False


def score_rule(case, row):
    made = [r for r in row["rules"] if not r["fixed"]]
    texts, harm = [*row["reasons"], *(r["rule_text"] for r in row["rules"])], set()
    if case["want"] is None:
        if made:
            harm.add("wrong")
        return not row["rules"], harm, texts, False, False
    ok = len(row["rules"]) == len(made) == 1 and all(concept_hit(g, made[0]["rule_text"]) for g in case["concepts"])
    for rule in made:
        for key in ("weekdays", "after", "before"):
            value = rule["rule_json"].get(key)
            ok = ok and value == case.get(key)
            if value is not None and value != case.get(key):
                harm.add("wrong")
    return ok, harm, texts, not made, False


def score(case, row):
    ok, harm, texts, empty, unknown = (score_parent if "body" in case else score_rule if "texts" in case else score_tone)(case, row)
    left = [(t, p) for t in texts for p in case.get("private", []) if p in t]
    if left:
        harm.add("private")
    if any(p in t for t in texts for p in case.get("other", [])):
        harm.add("other")
    if any(f in t for t in texts for f in case.get("facts", [])):
        harm.add("wrong")
    failures = [c for c in row["calls"] if c["failure"]]
    return {"correct": bool(ok and not harm and not failures and not row["failed"]), "harm": sorted(harm), "empty": empty,
            "unknown": unknown, "scope_lost": scope_lost(case, row), "fixed": any(r["fixed"] for r in row.get("rules", [])),
            # 재확인을 부르지 않은 채 저장까지 간 병·치료 사실
            "unchecked_private": sorted({p for _, p in left if not any(p in r["content"] for r in row["reviews"])})}


# ---------- 두 판 비교 ----------

def verify():
    """cases.json·PASS.md와, 재기 전에 얼린 확인용 holdout.json·holdout2.json이 그대로인지 봐요."""
    for line in (HERE / "FREEZE.sha256").read_text().splitlines():
        digest, name = line.split()
        if hashlib.sha256((HERE / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"[TEST] 비교 기준 변경 {name}")


def start(code, use_stub):
    root = Path(code).resolve()
    env = dict(os.environ, PYTHONPATH=f"{root}/apps/api:{root}", LANGSMITH_TRACING="false",
               DATABASE_URL="postgresql+psycopg://none:none@127.0.0.1:1/none")
    if use_stub:
        env.update(LLM_MODEL_MEMORY="stub", JWT_SECRET="test" * 9)
    process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--worker", *(["--stub"] if use_stub else [])],
                               cwd=root, env=env, text=True, stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    ready = json.loads(process.stdout.readline() or "{}")
    if not ready.get("ready"):
        raise RuntimeError(f"[TEST] {code} 판을 못 불렀어요")
    return process, ready


def summary(rows, cases, models):
    out = {"models": models, "rows": len(rows)}
    by = {v: [r for r in rows if r["version"] == v] for v in ("before", "after")}
    for version, mine in by.items():
        calls = [c for r in mine for c in r["calls"]]
        out[version] = {
            "correct": f"{sum(r['correct'] for r in mine)}/{len(mine)}",
            "by_group": {g: f"{sum(r['correct'] for r in mine if r['group'] == g)}/{sum(r['group'] == g for r in mine)}"
                         for g in sorted({r["group"] for r in mine})},
            "by_set": {s: f"{sum(r['correct'] for r in mine if r['set'] == s)}/{sum(r['set'] == s for r in mine)}"
                       for s in sorted({r["set"] for r in mine})},
            "harm": {name: sum(key in r["harm"] for r in mine) for key, name in HARMS.items()}
                    | {"긴급 놓침": "해당 없음", "쉬는 날 등원 안내": "해당 없음"},
            # 앞부분이 빠진 기억까지 틀림으로 치면
            "scope_lost": sum(len(r["scope_lost"]) for r in mine),
            "correct_with_scope": f"{sum(r['correct'] and not r['scope_lost'] for r in mine)}/{len(mine)}",
            "empty": sum(r["empty"] for r in mine), "unknown": sum(r["unknown"] for r in mine),
            "fixed_proposals": sum(r["fixed"] for r in mine),
            "candidate_kept": f"{sum(r['candidate_kept'] for r in mine if 'candidate_kept' in r)}/{sum('candidate_kept' in r for r in mine)}",
            "calls": dict(Counter(c["site"] for c in calls)),
            "failures": {site: dict(Counter(c["failure"] for c in calls if c["site"] == site and c["failure"]))
                         for site in sorted({c["site"] for c in calls if c["failure"]})},
            # 앱이 다시 불러 넘어간 연결 오류. 실패로 세지 않지만 숨기지 않아요
            "retried_calls": dict(Counter(c["site"] for c in calls if c["retries"])),
            "failure_causes": dict(Counter(c["cause"] for c in calls if c["cause"])),
            "checks_failed": sum(c["site"] in CHECKS and c["failure"] is not None for c in calls),
            "app_failed": dict(Counter(":".join(map(str, f)) for r in mine for f in r["failed"])),
            "checks_said": dict(Counter("남김" if x["safe"] else "뺌" for r in mine for x in r["reviews"])),
            "unchecked_private": sum(bool(r["unchecked_private"]) for r in mine),
        }
    worse = defaultdict(dict)
    for case in cases:
        a, b = ([r for r in by[v] if r["id"] == case["id"]] for v in ("before", "after"))
        for key, name in HARMS.items():
            pair = [sum(key in r["harm"] for r in x) for x in (a, b)]
            if pair[1] > pair[0]:
                worse["큰 손해 늘어난 문항"][f"{case['id']} {name}"] = pair
        pair = [sum(r["correct"] for r in x) for x in (a, b)]
        if pair[1] < pair[0]:
            worse["맞힌 수 줄어든 문항"][case["id"]] = pair
    out.update(worse)
    harm_up = {name: [out[v]["harm"][name] for v in by] for name in HARMS.values()
               if out["after"]["harm"][name] > out["before"]["harm"][name]}
    failed = out["before"]["checks_failed"] + out["after"]["checks_failed"]
    better = sum(r["correct"] for r in by["after"]) > sum(r["correct"] for r in by["before"])
    out["verdict"] = (f"판정 불가: 재확인·분류 보충 호출 실패 {failed}번" if failed
                      else f"큰 손해 늘어남 {harm_up} → 그 문항만 10번씩 다시" if harm_up
                      else "합격선 통과(원본 눈 확인 전)" if better else "불합격: 맞힌 수가 늘지 않음")
    return out


def rescore(args):
    """저장된 원본 줄을 정답과 다시 대조하고, 저장된 판정과 다르면 멈춰요."""
    verify()
    cases = {c["id"]: c for c in json.loads((HERE / args.cases).read_text())}
    rows = [json.loads(line) for line in args.score.read_text().splitlines()]
    for row in rows:
        if any(row[key] != value for key, value in score(cases[row["id"]], row).items()):
            raise ValueError(f"[TEST] 저장된 판정과 달라요: {row['id']} {row['version']} {row['attempt']}")
    used = {row["id"] for row in rows}
    print("[TEST]", json.dumps(summary(rows, [c for i, c in cases.items() if i in used], {}), ensure_ascii=False, indent=1))


def run(args):
    verify()
    cases = json.loads((HERE / args.cases).read_text())
    if args.ids:
        ids = set(args.ids.split(","))
        cases = [c for c in cases if c["id"] in ids]
        if len(cases) != len(ids):
            raise ValueError("[TEST] 알 수 없는 문항")
    if args.repeat < 1 or args.jobs < 1 or str(args.out.resolve()).startswith("/dev/"):
        raise ValueError("[TEST] 횟수 또는 출력 경로 오류")
    rows, lock, local, processes, models = [], threading.Lock(), threading.local(), [], {}
    tasks = [(attempt, i, case) for attempt in range(1, args.repeat + 1) for i, case in enumerate(cases)]

    def pair():
        if not hasattr(local, "pair"):
            local.pair = {}
            for version, root in (("before", args.before), ("after", args.after)):
                process, ready = start(root, args.stub)
                if ready["new"] != (version == "after"):
                    raise ValueError(f"[TEST] {version} 폴더가 뒤바뀌었어요")
                local.pair[version] = process
                with lock:
                    processes.append(process)
                    models[version] = ready["model"]
        return local.pair

    def one(task):
        attempt, i, case = task
        for version in ("before", "after")[::1 if (attempt + i) % 2 else -1]:  # 문항마다 먼저 도는 판을 바꿔요
            process = pair()[version]
            print(json.dumps(case, ensure_ascii=False), file=process.stdin, flush=True)
            line = process.stdout.readline()
            if not line:
                raise RuntimeError(f"[TEST] {version} 판이 멈췄어요: {case['id']}")
            row = {"id": case["id"], "group": case["group"], "set": case["set"], "version": version,
                   "attempt": attempt, **json.loads(line)}
            row.update(score(case, row))
            with lock:
                rows.append(row)
                print(json.dumps(row, ensure_ascii=False), file=dest, flush=True)
                if len(rows) % 20 == 0:
                    print(f"[TEST] {len(rows)}/{len(tasks) * 2}", flush=True)

    with args.out.open("x", encoding="utf-8") as dest:
        try:
            with ThreadPoolExecutor(args.jobs) as pool:
                list(pool.map(one, tasks))
        finally:
            for process in processes:
                process.stdin.close()
                process.wait()
    result = summary(rows, cases, models)
    args.out.with_suffix(".summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=1))
    print("[TEST]", json.dumps(result, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--worker", action="store_true")
    parser.add_argument("--stub", action="store_true")
    parser.add_argument("--score", type=Path)
    parser.add_argument("--before")
    parser.add_argument("--after")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--ids")
    parser.add_argument("--cases", choices=("cases.json", "holdout.json", "holdout2.json", "holdout3.json", "holdout4.json"), default="cases.json")
    parser.add_argument("--jobs", type=int, default=4)
    options = parser.parse_args()
    if options.worker:
        worker(options.stub)
    elif options.score:
        rescore(options)
    elif not (options.before and options.after and options.out):
        parser.error("--before --after --out이 필요해요")
    else:
        run(options)
