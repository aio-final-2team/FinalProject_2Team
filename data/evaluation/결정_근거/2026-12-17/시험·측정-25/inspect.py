"""[TEST] 사람의 작업시간 비교에 쓸 자료와 기존 기록의 확인 범위를 남겨요."""
import hashlib
import json
import subprocess
from pathlib import Path

root = Path.cwd()
pattern = "자료 읽기|발송 준비|수작업|기존 방식|시간 절감"
search = subprocess.run(["rg", "-l", pattern, "Docs", "data/evaluation", "tools/eval_compare"],
                        text=True, capture_output=True)
assert search.returncode in (0, 1), search.stderr
files = []
for name in search.stdout.splitlines():
    path = root/name
    matches = subprocess.run(["rg", "-n", pattern, name], text=True, capture_output=True, check=True)
    files.append(dict(path=name, sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                      matching_lines=matches.stdout.splitlines()))
source = Path("data/evaluation/daily_note/daily_note_trap_cases.json")
cases = json.loads(source.read_text())["cases"][:20]
assert len(cases) == 20
tasks = []
for i, case in enumerate(cases, 1):
    tasks.append(dict(task_id=f"TIME-{i:02}", virtual_child=f"가상 아이 {i:02}",
                      order=["기존 방식", "유치온"] if i%2 else ["유치온", "기존 방식"],
                      source_case_id=case["id"], note_date=case["note_date"], memo=case["memo"],
                      rule=case["rule"],
                      must_include=case["must_include"], must_not_include=case["must_not_include"]))
out = dict(commit="ad2958df", status="못 함", measured=False,
           reason="동일 참여자가 두 방식으로 자료를 읽고 수정해 발송 준비한 작업 기록이 없고 참여자도 없음",
           search=dict(paths=["Docs", "data/evaluation", "tools/eval_compare"], pattern=pattern,
                       candidates=files),
           available_evidence="자동 초안 생성·검사 시간은 사람의 전체 작업시간 비교를 대신하지 않음",
           owner="태웅", next_action="동일 참여자가 같은 가상 아이 20명의 두 방식 작업을 수행하고 지혜가 오류를 대조해요.")
protocol = dict(status="미실행", participant="태웅이 실제 작성 참여자를 배정해요.",
                purpose="자료 읽기부터 발송 준비까지의 사람 작업시간과 수정·누락 오류 비교",
                start="해당 아이의 자료를 처음 열기 직전", stop="본문·사진·대상을 검토해 발송 준비를 마친 시각",
                data_source=str(source), source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                task_count=20, workflow_count=2, tasks=tasks,
                record_fields={"participant":"익명 참여자 코드", "workflow":"기존 방식 또는 유치온",
                               "started_at":"자료 읽기 시작 시각", "ready_at":"발송 준비 완료 시각",
                               "elapsed_seconds":"두 시각의 차이", "corrected_count":"참여자가 고친 오류 수",
                               "missed_error_count":"독립 검토자가 정답과 대조한 잔여 오류 수"},
                comparison="짝별 시간 차이와 중앙값, 수정·잔여 오류 수를 함께 보고해요. 반복 학습 영향도 적어요.")
folder = Path(__file__).resolve().parent
(folder/"results.json").write_text(json.dumps(out, ensure_ascii=False, indent=2)+"\n")
(folder/"protocol.json").write_text(json.dumps(protocol, ensure_ascii=False, indent=2)+"\n")
print("[TEST] inspected candidate documents:", len(files), "; paired human timings: unmeasured; prepared tasks:", len(tasks))
