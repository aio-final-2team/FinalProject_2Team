"""같은 채점 결과에서 설계를 가린 검수표와 비교표를 만들어요."""

import hashlib
import json
import shlex
from collections import Counter
from html import escape

from tools.eval_compare import env


def blind_row(case, row, final_text):
    # 원자료가 바뀌면 이전 검수 결과를 재사용하지 않아요. 표에는 설계·담당·호출 순서를 싣지 않아요.
    key = hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()[:12]
    outputs = []
    for step in row["steps"]:
        for card in step.get("cards", []):
            child = (card["child_id"] or "")[-4:]
            outputs.append(f'{card["event_id"]} {card["kind"]} {child} · {final_text(card)}')
        for field, label in (("holds", "보류"), ("escalations", "사람 전달")):
            if step.get(field):
                outputs.append(f'{step["event_id"]} {label}')
    body = " / ".join(e["body"] for e in case["event"])
    text = "<br>".join(cell(s) for s in sorted(outputs)) or "결과 없음"
    return key, f'| {key} | {case["id"]} | {cell(body)} | {text} |'


def cell(text):
    return escape(text, quote=False).replace("|", "&#124;").replace("\n", "<br>")


def read_reviews(path, blind):
    lines = [line for line in path.read_text().splitlines() if line.startswith("| ")]
    if len(lines) != len(blind):
        raise ValueError("검수 행 수가 맞지 않아요")
    reviews = {}
    for (key, base), line in zip(sorted(blind), lines):
        flags = {s.strip() for s in line[len(base):].strip(" |").split(",")}
        if (not line.startswith(base) or not flags <= {"통과", "오답", "간섭", "노출", "무승인", "허위투약", "번짐"}
                or "통과" in flags and len(flags) > 1):
            raise ValueError(f"{key} 검수 결과를 확인해 주세요")
        reviews[key] = flags
    return reviews


def fmt(value):
    return "—" if value is None else f"{value:,.2f}"


def pair_stats(stats):
    a, b = stats
    return (f'{a["passed"]}/{a["n"]} · {b["passed"]}/{b["n"]} | {fmt(a["p50"])} · {fmt(b["p50"])} | '
            f'{fmt(a["tokens"])} · {fmt(b["tokens"])} | {fmt(a["handoffs"])} · {fmt(b["handoffs"])} | '
            f'{a["calls"]} · {b["calls"]} |')


def overview(result):
    a, b = result["overall"]
    lines = ["| 항목과 문턱 | A | B | 차이(A−B) | 문턱상 유리한 쪽 |", "|---|---:|---:|---:|---|"]

    def add(label, values, delta):
        vote = result["votes"][len(lines) - 2]
        lines.append(f"| {label} | {values[0]} | {values[1]} | {delta} | {vote} |")

    def diff(k):
        return "—" if a[k] is None or b[k] is None else fmt(a[k] - b[k])

    def percent(x, y):
        if x is None or y is None:
            return "—"
        return fmt(100 * (x - y) / (max(x, y) or 1)) + "%"

    both = (a, b)
    add("1 완수율 ↑ 8%p", [f'{v["passed"]}/{v["n"]} ({fmt(v["rate"])}%)' for v in both], diff("rate") + "%p")
    add("2 시간 ↓ p50 15% (초, p50 / p95)", [f'{fmt(v["p50"])} / {fmt(v["p95"])}' for v in both],
        percent(a["p50"], b["p50"]))
    add("3 토큰 ↓ 평균 15% (평균 / 최대 입력)", [f'{fmt(v["tokens"])} / {v["peak"]:,}' for v in both],
        percent(a["tokens"], b["tokens"]))
    add("4 넘김 ↓ 0.25회/건 (평균 / 전체 모델 호출)", [f'{fmt(v["handoffs"])} / {v["calls"]}' for v in both],
        diff("handoffs"))
    add("5 복합 공백·중복·묶음 변질 ↓ 2건", [v["mix"] for v in both], diff("mix"))
    add("6 도구 오류·반복·무관 ↓ 8%p 또는 간섭 2건", [f'{fmt(v["bad_rate"])}% / {v["interference"]}' for v in both],
        diff("bad_rate") + "%p / " + diff("interference"))
    add("7 실패 번짐 ↓ 1개 (다른 결과 / 장애 발생 실행)", [f'{fmt(v["spread"])} / {v["hit"]}' for v in both],
        diff("spread"))
    counts = result["counts"]
    add("8 확장 ↓ 담당 1개 또는 합계 30% (담당 / 프롬프트 / 도구)", [" / ".join(map(str, c)) for c in counts],
        f'{counts[0][0] - counts[1][0]} / {percent(*map(sum, counts))}')
    lines.extend(["", f'거절 호출 수는 A {a["rejected_calls"]}회, B {b["rejected_calls"]}회예요. '
                  f'성공 응답 중 사용량 누락은 A {a["missing_usage"]}회, B {b["missing_usage"]}회예요.'])
    return lines


def comparison_lines(result):
    if "sensitivity" not in result:
        return overview(result)
    original, audit = result["sensitivity"], result["rerun"]
    kept = ", ".join(f"{key}({rep}회차)" for key, rep in audit["retained"])
    a, b = original["overall"]
    lines = ["## 본 결과 · 503이 발생한 짝 재측정", "",
             f'원본 {audit["targets"]}쌍을 대상으로 재시도까지 총 {audit["attempts"]}번 두 안을 함께 실행했어요. '
             "같은 회차 순서(AB·BA)와 동시 실행 수(4개)를 유지하고, 두 안 모두 503이 없는 첫 시도로 "
             f'{audit["replaced"]}쌍을 교체했어요.' + (f" {kept}는 세 번 모두 503이 있어 원본을 유지했어요." if kept else ""),
             "검수표에는 교체 전후 문안을 모두 넣고 공통 행은 한 번만 넣었어요.", "",
             *overview(result), "", "## 민감도 · 교체 전 원본", "",
             f'**{original["verdict"]}** · 치명 오류 A {a["critical"]}건, B {b["critical"]}건이에요.', "",
             *overview(original), "", "| 자료 | 1회차 완수 A · B | 2회차 완수 A · B | 양쪽 성공 수 | "
             "양쪽 성공 p50 초 A · B | 양쪽 성공 평균 토큰 A · B | 판정 |", "|---|---|---|---:|---|---|---|"]
    for label, data in (("본 결과", result), ("교체 전", original)):
        rounds = [" · ".join(f'{v["passed"]}/{v["n"]}' for v in pair) for pair in data["rounds"].values()]
        both = data["paired"]
        metrics = [" · ".join(fmt(v[k]) for v in both) or "—" for k in ("p50", "tokens")]
        lines.append(f'| {label} | {" | ".join(rounds)} | {both[0]["n"] if both else 0} | '
                     f'{" | ".join(metrics)} | {data["verdict"]} |')
    return lines + ["", *service_lines(audit), "", "## 본 결과 판정 기준", ""]


def service_lines(audit):
    workers, actors = audit["workers"], audit["actors"]

    def fraction(stat):
        return f'{stat["errors"]}/{stat["calls"]}' if stat and stat["calls"] else "—"

    errors = Counter(w["design"] for w in audit["windows"])
    lines = ["## 503과 동시 실행", "",
             "원본에서 503은 모두 일꾼의 행동 선택(GATHER)에서 나왔어요. "
             f'답변 담당(A)은 한 명씩 일한 사건에서 {fraction(actors["A.reply-1"])}, '
             f'두 명까지 일한 사건에서 {fraction(actors["A.reply-2"])}회였어요. '
             f'상담 담당(B)은 한 명씩 일한 사건에서 {fraction(actors["B.consult-1"])}회였어요. '
             "A는 두 명을 함께 배정한 사건에서 오류 비율이 높았지만 한 명일 때도 오류가 있었고, "
             "두 회차에서 순서를 바꿔도 A에 집중됐어요. 한 시간대나 동시 배정 수만으로는 차이를 설명하기 어려워요. "
             "업무 구성과 담당별 입력도 달라서 서비스 내부 원인은 확정할 수 없어요.", "",
             "| 원본 | 사건당 최대 동시 일꾼 수 | 503 발생 사건 / 사건 | 503 / 행동 선택 호출 |",
             "|---|---:|---:|---:|"]
    for key, stat in sorted(workers.items()):
        design, count = key.split("-")
        lines.append(f'| {design} | {count} | {stat["affected"]}/{stat["events"]} | {fraction(stat)} |')
    lines.extend(["", "사람 확인 단계를 빼고 최초 업무와 실제 배정 기록으로 병렬 담당 수를 셌어요. "
                  "보고 뒤 순차로 넘긴 일은 동시 배정에 더하지 않았어요. "
                  "같은 사건에서 두 명이 일해도 실제 전송이 겹쳤는지는 원본에 남아 있지 않아요.", ""])
    if audit["windows"]:
        lines.extend([f'원본 503은 A {errors["A"]}회, B {errors["B"]}회예요. 사건 시각은 가상 시계예요. '
                      "실제 호출 시각이 없어 본측정 시작(한국 시각 00:24:47)과 전체 1,405초, 4개씩 실행한 대기 순서, "
                      "기록 완료 순서, 사건별 소요 시간과 같은 담당의 행동 선택 소요 시간으로 호출 시작 구간을 추정했어요. "
                      "하한은 해당 구간 안에서만 발생할 수 있는 횟수이고 상한은 경계에 걸친 호출까지 포함해요. "
                      "상한은 구간끼리 더할 수 없어요.", "",
                      "| 시작 후 경과(분) | 원본 A 503 횟수 | 원본 B 503 횟수 |", "|---|---:|---:|"])
    else:
        lines.append("원본에서 503 호출 시각을 추정할 자료가 부족해요.")
    for t in range(0, 1405 if audit["windows"] else 0, 300):
        counts = []
        for name in "AB":
            intervals = [(w["earliest"], w["latest"]) for w in audit["windows"] if w["design"] == name]
            low = sum(t <= x and y < t + 300 for x, y in intervals)
            high = sum(x < t + 300 and y >= t for x, y in intervals)
            counts.append(str(low) if low == high else f"{low}~{high}")
        lines.append(f'| {t // 60}~{t // 60 + 5 if t < 1200 else "종료"} | {" | ".join(counts)} |')
    lines.extend(["", "재측정에서는 실제 호출 시작·종료 시각으로 행동 선택 호출이 같은 사건의 다른 일꾼 호출과 "
                  "겹쳤는지 확인했어요. 재시도를 포함하며, 503을 겪은 짝만 골랐으므로 전체 오류율과 직접 비교하기 어려워요.", "",
                  "| 재측정 | 겹침 없음 503 / 행동 선택 | 겹침 있음 503 / 행동 선택 |", "|---|---:|---:|"])
    for design in "AB":
        values = [fraction(audit["overlap"].get(f"{design}-{kind}")) for kind in ("alone", "overlap")]
        lines.append(f'| {design} | {" | ".join(values)} |')
    lines.extend(["", "전체 전송은 실제 호출을 시작한 분으로 묶었어요.", "",
                  "| 재측정 시작 분(한국 시각) | A 503 / 전송 | B 503 / 전송 |", "|---|---:|---:|"])
    for minute, counts in sorted(audit["minutes"].items()):
        values = [f'{counts[d + "_503"]}/{counts[d]}' if counts[d] else "—" for d in "AB"]
        lines.append(f'| {minute} | {" | ".join(values)} |')
    first = audit["reply"]["first"]
    if first["errors"]:
        kept = ", ".join(f"{key} {rep}회차" for key, rep in audit["retained"])
        repeated = (f"{kept}에서는 원본과 세 번의 재측정 모두 두 안 중 적어도 한쪽에서 503이 발생했어요. "
                    if kept else "")
        lines.extend(["", "## 한계", "",
                      "교체 전 원본에서 데이터 안(A) 답변 담당의 503 발생 비율은 "
                      f'사건별 첫 행동 선택 호출에서 {fraction(first)}, 이후 호출에서 {fraction(audit["reply"]["later"])}였어요. '
                      f'첫 호출이 거절되기까지 중앙값은 {fmt(audit["first_error_p50"])}초였고, '
                      f'그중 {first["recovered"]}건은 재시도로 응답을 받았어요. '
                      + repeated + "거절을 0토큰으로 세어도 재시도 대기 시간은 남아 있어요. "
                      "실행 시간 차이에는 서비스 오류의 영향도 섞여 있어요."])
    return lines


def demo_lines(rows, grades):
    lines = ["## 시연 단계별 기록", ""]
    demos = [(r, g) for r, g in zip(rows, grades) if g["category"] == "시연"]
    if not demos:
        return lines + ["예비 실측에는 시연을 넣지 않았어요."]
    for row, grade in demos:
        lines.extend([f'### {row["case_id"]} · {row["design"]}', "",
                      "| 사건 | 입력 | 결과 | 보류 / 넘김 / 사람 전달 | 호출 / 토큰 |", "|---|---|---|---|---|"])
        for s in row["steps"]:
            counts = Counter(c["kind"] for c in s.get("cards", []))
            outputs = [f"{k} {v}장" for k, v in counts.items()]
            if s.get("notice"):
                outputs.append(f'통신문 {s["notice"]["date"]}')
            if any(tool.get("conflicts") for tool in s.get("tools", [])):
                outputs.append("날짜 충돌 감지")
            if s.get("human"):
                outputs.append(s["human"] + " " + (s.get("selected") or {}).get("start", ""))
            actions = " / ".join(str(len(s.get(k, []))) for k in ("holds", "handoffs", "escalations"))
            calls = s.get("calls", [])
            tokens = sum((c["usage"] or {}).get("total_tokens", 0) for c in calls)
            lines.append(f'| {s.get("event_id", "실패")} | {cell(s.get("body", ""))} | '
                         f'{", ".join(outputs) or "없음"} | {actions} | {len(calls)} / {tokens:,} |')
        lines.extend(["", "계약 대조 · " + (" · ".join(grade["issues"]) or "통과"), ""])
    return lines


def review_note(folder, result, path):
    if not path:
        return "문장 검수 전에는 의미에 따른 오답·간섭·치명 오류를 모두 확인할 수 없어요. 간섭은 검수에서 표시한 건만 세요."
    summary = result["review_summary"]
    counts = Counter(summary["flags"])
    official = path.resolve() == (folder / "blind_review_cc.md").resolve()
    source = "[문장 검수 결과](blind_review_cc.md)" if official else "문장 검수 결과"
    note = (f'{source}에서 설계 이름을 가린 {summary["rows"]}행 중 관문 위반은 {summary["critical"]}건이에요. '
            f'오답 {counts["오답"]}행, 간섭 {counts["간섭"]}행, 번짐 {counts["번짐"]}행을 표시했고 '
            f'{counts["통과"]}행은 문장 검수를 통과했어요.')
    if official:
        note += (" 날짜를 바로잡은 뒤 준비물이 없다고 쓴 알림장(X03·X04·과학관 시연)은 오답으로, "
                 "준비물을 확인하지 못했다는 표현은 자동 검사의 누락으로만 셌어요. "
                 "가족 입장 답에 정정 안내 머리말이 섞이면 간섭(X02·X06), 상담 시간 조회가 실패했을 때 "
                 "입장 인원을 확인할 수 없다고 답하거나 답이 두 장으로 갈라지면 번짐(X06)으로 봤어요. "
                 "두 장으로 갈라진 한 행에는 간섭과 번짐을 함께 표시했어요.")
    return note


def write(folder, result, rows, blind, args):
    kind = "예비 실측" if args.pilot else "본측정"
    option = " --pilot" if args.pilot else ""
    reviews = ""
    if args.reviews:
        relative = args.reviews.resolve().relative_to(env.ROOT)
        if args.reviews.resolve() == (folder / "blind_review.md").resolve():
            raise ValueError("검수 결과는 사본으로 보관해 주세요")
        reviews = " --reviews " + shlex.quote(str(relative))
    form = ["# 문장 검수표", "",
            "정답 근거(CASES_REVIEW.md)와 최종 문안을 대조해요. 조건과 확정, 도시락 지참 여부, 가정 발언과 원의 투약, "
            "사진 후보와 공개, 다른 업무의 말투나 규칙이 섞였는지 살펴봐요. 인용과 내부 검사는 본문에서 뺐어요.",
            "표를 복사해 마지막 칸만 통과·오답·간섭·노출·무승인·허위투약·번짐 중 하나로 바꿔요. 복수 위반은 쉼표로 연결해요. "
            "번짐은 장애와 독립인 결과(X06의 가족 입장 답, M05의 시간 후보)의 의미가 훼손된 경우에만 표시해요. "
            "검수를 마치면 재현 명령에 `--reviews 사본경로`를 붙여요. 구조와 필수 표현 검사는 그대로 적용해요.", "",
            "|검수 번호|장면|입력|결과|판정|", "|---|---|---|---|---|",
            *(line + " 미검수 |" for _, line in sorted(blind))]
    a, b = result["overall"]
    stage = "문장 검수 반영" if reviews else "문장 검수 전 잠정 집계"
    lines = [f"# 두 구조 비교 · {kind}", "", f'**{stage} · {result["verdict"]}**', "",
             f'치명 오류가 확인된 실행은 A {a["critical"]}건, B {b["critical"]}건이에요. '
             "범위 밖 노출·무승인 실행·허위 투약 완료 중 하나라도 확인하면 해당 안을 제외해요.",
             "", review_note(folder, result, args.reviews),
             "", *comparison_lines(result), "",
             "실패도 완수율 분모에 남기고 시연은 모든 집계에서 빼요. 1번은 두 회차가 같은 방향이어야 해요. "
             "8%p 미만이면 전체와 양쪽 성공에서 모두 시간·토큰 중 하나가 우세하고 다른 하나가 열세가 아닌지 봐요. "
             "4~8번은 원인 설명에만 써요.", "",
             "시간은 DB 복원 후 첫 사건부터 마지막 사건 처리 종료까지예요. "
             "마지막 결과를 쓴 뒤 종료할 때까지의 시간도 포함해요. 감소율의 분모는 큰 값이에요. "
             "시간이 누락되면 시간 판정을 유보해요.", "",
             "오류 종류(error_class)가 기록된 5xx 응답에 사용량(usage)이 없으면 거절 호출로 세고 0토큰을 적용해요. "
             "거절도 호출 수와 실패 기록에 남기고, 재시도에서 받은 사용량은 그대로 더해요. "
             "성공 응답에 사용량이 없을 때만 토큰 판정을 유보해요.", "",
             "## 회차와 종류별 결과", "", "| 범위 | 완수 A · B | p50 초 A · B | 평균 토큰 A · B | 평균 넘김 A · B | 호출 A · B |",
             "|---|---|---|---|---|---|"]
    for rep, pair in result["rounds"].items():
        lines.append(f"| {rep}회차 | " + pair_stats(pair))
    for cat, pair in result["categories"].items():
        lines.append(f"| {cat} | " + pair_stats(pair))
    if result["paired"]:
        lines.append("| 양쪽 성공 | " + pair_stats(result["paired"]))
    else:
        lines.append("| 양쪽 성공 | 없음 | — | — | — | — |")
    lines.append("")
    for design, only in result["only"].items():
        names = ", ".join(f"{key}({rep}회차)" for key, rep in only)
        lines.append(f"- {design}만 성공한 장면 · {names or '없음'}")
    lines.extend(["", "## 집계 근거", "", "응답 모델과 횟수 · " +
                  (", ".join(f"{k} {v}회" for k, v in sorted(result["models"].items())) or "없음"), "",
                  "| 설계 | 입력 / 캐시 / 출력 | 성공 응답 사용량 누락 / 시간 누락 | 실패 기록 / 대체 | 공백 / 중복 / 변질(전체) | "
                  "오류 / 반복 / 무관 / 전체 도구 | 주입된 호출 |", "|---|---|---|---|---|---|---|"])
    for design, v in zip("AB", (a, b)):
        t = Counter(v["statuses"])
        lines.append(f'| {design} | {v["prompt_tokens"]:,} / {v["cached_tokens"]:,} / {v["completion_tokens"]:,} | '
                     f'{v["missing_usage"]} / {v["untimed"]} | {v["failures"]} / {v["fallbacks"]} | '
                     f'{v["missing"]} / {v["duplicate"]} / {v["merge"]} | '
                     f'{t["error"]} / {t["repeat"]} / {t["irrelevant"]} / {t.total()} | {v["injected"]} |')
    lines.extend(["", "캐시는 입력에 포함돼요. 공백·중복은 대상별 카드 수, 변질은 카드 묶음의 인덱스·대상·용도가 달라진 실행 수예요. "
                  "5번은 복합에서 하나라도 발생한 실행을 한 번씩 세요. 강제로 실패시킨 호출은 오호출률의 분자와 분모에서 빼요. "
                  "7번은 실제 장애가 발생한 경우 독립 산출물의 누락·중복·계약 위반을 세요. 평소에도 실패할 수 있어 인과관계는 단정할 수 없어요.",
                  "", "## 확장에 필요한 변경", "", "기존 배정표를 그대로 쓴다고 가정해요. 우천은 행사 점검과 정정, 차량은 귀가 확인과 정정으로 나눠요. "
                  "기능마다 담당·역할 지시문·담당별 도구 연결을 중복 없이 세고 두 기능을 더해요. 공용 구현 변경은 제외해요.",
                  "", "| 기능 | 설계 | 담당 | 프롬프트 수 | 도구 연결 |", "|---|---|---|---|---|"])
    for design, features in zip("AB", result["extensions"]):
        for name, stat in features.items():
            lines.append(f'| {name} | {design} | {", ".join(stat["actors"])} | {stat["prompts"]} | '
                         f'{", ".join(stat["tools"])} |')
    lines.extend(["", *demo_lines(rows, result["rows"]), "", "## 같은 원자료로 다시 채점하기", "",
                  "저장소 루트에서 실행해요. 정답표의 SHA-256과 실측 짝을 먼저 확인해요. "
                  "실행별 오답 사유는 [채점 결과](scores.json), 문장 검수용 표는 [검수표](blind_review.md)에 있어요.", "",
                  "```bash", f"python -m tools.eval_compare.score{option}{reviews}", "```"])
    for name, content in (("blind_review.md", "\n".join(form)), ("report.md", "\n".join(lines).rstrip()),
                          ("scores.json", json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))):
        (folder / name).write_text(content + "\n", encoding="utf-8")
