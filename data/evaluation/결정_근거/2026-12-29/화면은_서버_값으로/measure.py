"""같은 가짜 응답을 두 판의 웹에 주고, 화면에 보여야 할 것이 보이는지 확인해요.

python measure.py --build before=<앞 판 dist> --build after=<바꾼 판 dist> --out results.json [--shots <폴더>] [id ...]
"""

import argparse
import json
import mimetypes
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote, urlsplit

from playwright.sync_api import sync_playwright

HERE = Path(__file__).parent
TODAY = datetime.now(timezone(timedelta(hours=9))).date().isoformat()
KID = dict(id="kid", display_name="[TEST] 하늘", classroom_id="class", classroom_name="별반", profile_photo=None)
NAME = dict(parent="[TEST] 보호자", teacher="[TEST] 선생님", director="[TEST] 원장님")
LOADING = "화면을 불러오고 있어요"
EMPTY = dict(items=[], total=0, page=1, size=50, closed_days=[])


def answer(case, path, query=""):
    for key in (f"{path}?{query}", path):  # 날짜마다 답이 다르면 질의까지 적어 둔다
        if key in case["responses"]:
            return case["responses"][key]
    if path == "/me":
        return dict(user=user(case), children=[KID], memberships=[], classrooms=[dict(id="class", name="별반")])
    return dict(EMPTY, items=[KID], total=1) if path.endswith("/children") else EMPTY


def user(case):
    return dict(id="u", role=case["role"], display_name=NAME[case["role"]], org_id="org", classroom_ids=["class"],
                consents_complete=True)


def check(case, page, posts, bodies):
    body = page.locator("body").inner_text()
    wrong = [f"안 보임: {t}" for t in case.get("must", []) if t not in body]
    wrong += [f"보이면 안 됨: {t}" for t in case.get("must_not", []) if t in body]
    places = [body.find(t) for t in case.get("order", [])]
    if -1 in places or places != sorted(places):
        wrong.append("순서가 다름")
    wrong += [f"{css} {page.locator(css).count()}개(맞는 값 {n})" for css, n in case.get("count", {}).items()
              if page.locator(css).count() != n]
    wrong += [f"{path} {posts.count(path)}번 보냄(맞는 값 {n})" for path, n in case.get("posts", {}).items()
              if posts.count(path) != n]
    for path, want in case.get("sends", {}).items():
        sent = bodies.get(path)
        wrong += [f"{path} 안 보냄"] if sent is None else [
            f"{key}={sent.get(key)}로 보냄(맞는 값 {value})" for key, value in want.items() if sent.get(key) != value]
    return wrong, body


def run_case(browser, folder, case, shot):
    ctx = browser.new_context(viewport=dict(width=390, height=844), locale="ko-KR", timezone_id="Asia/Seoul",
                              reduced_motion="reduce", service_workers="block")
    posts, bodies, seen = [], {}, [time.monotonic()]

    def respond(route):
        url = urlsplit(route.request.url)
        path = unquote(url.path)
        seen[0] = time.monotonic()
        if url.hostname != "localhost":
            return route.abort()
        if path.startswith("/api/v1/"):
            if route.request.method == "POST":
                posts.append(path[7:])
                bodies[path[7:]] = route.request.post_data_json or {}
            if path.endswith("/stream"):
                return route.fulfill(status=200, content_type="text/event-stream", body="event: done\ndata: {}\n\n")
            reply = answer(case, path[7:], url.query)
            if isinstance(reply, str):
                return route.fulfill(body=reply, content_type="image/svg+xml")
            return route.fulfill(json=reply)
        file = (folder / path.lstrip("/")).resolve()
        if file.is_relative_to(folder) and file.is_file():
            return route.fulfill(path=file, content_type=mimetypes.guess_type(file)[0] or "application/octet-stream")
        return route.fulfill(path=folder / "index.html", content_type="text/html")

    ctx.route("**/*", respond)
    page = ctx.new_page()
    page.set_default_timeout(25000)
    for key, value in {"splash": "1", "token": "[TEST]", "user": json.dumps(user(case))}.items():
        page.add_init_script(f"sessionStorage.setItem('yuchion.{key}', {json.dumps(value)})")
    try:
        page.goto(f"http://localhost/{case['role']}/{case['path']}")
        for how, target, *value in case.get("do", []):
            if how == "click_text":
                page.get_by_text(target, exact=True).first.click()
            elif how == "click_nth":
                page.locator(target).nth(value[0]).click()
            else:
                getattr(page.locator(target).first, how)(*value)
        late = time.monotonic() + 60  # 화면이 다 뜨기 전에는 판정하지 않는다
        while time.monotonic() - seen[0] < 1 or LOADING in page.locator("body").inner_text():
            if time.monotonic() > late:
                raise TimeoutError(f"{case['id']}: 화면이 뜨지 않았어요")
            page.wait_for_timeout(250)
        end = time.monotonic() + 4  # 맞으면 바로, 아니면 4초까지 기다린 뒤 그때 보이는 것으로 판정한다
        wrong, body = check(case, page, posts, bodies)
        settled = 0
        while time.monotonic() < end and settled < 2:
            page.wait_for_timeout(250)
            wrong, body = check(case, page, posts, bodies)
            settled = settled + 1 if not wrong else 0
        if shot:
            page.evaluate("document.fonts.ready")
            page.screenshot(path=shot, animations="disabled")
        return wrong, body
    finally:
        ctx.close()


def run_build(name, folder, cases, shots):
    rows = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
        for case in cases:
            shot = shots / f"{case['shot']}_{name}.png" if shots and case.get("shot") else None
            wrong, body = run_case(browser, folder, case, shot)
            rows.append(dict(id=case["id"], 번호=case["번호"], 묶음=case["묶음"], 판=name, 맞음=not wrong, 틀린_점=wrong,
                             화면_글=body[:1200]))
        browser.close()
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--build", action="append", required=True, help="이름=dist 폴더")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--shots", type=Path)
    parser.add_argument("ids", nargs="*")
    args = parser.parse_args()
    cases = json.loads((HERE / "cases.json").read_text(encoding="utf-8").replace("{today}", TODAY))
    cases = [c for c in cases if not args.ids or c["id"] in args.ids]
    builds = [(n, Path(p).resolve()) for n, p in (b.split("=", 1) for b in args.build)]
    if args.shots:
        args.shots.mkdir(parents=True, exist_ok=True)
    jobs = [(name, folder, cases) for name, folder in builds]
    with ThreadPoolExecutor(len(jobs)) as pool:
        rows = [r for part in pool.map(lambda job: run_build(*job, args.shots), jobs) for r in part]
    rows.sort(key=lambda r: ([n for n, _ in builds].index(r["판"]), [c["id"] for c in cases].index(r["id"])))
    args.out.write_text(json.dumps(rows, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for name, _ in builds:
        mine = [r for r in rows if r["판"] == name]
        print(f"{name}: {sum(r['맞음'] for r in mine)}/{len(mine)}")
        for r in mine:
            if not r["맞음"]:
                print("  ", r["id"], r["번호"], "·", " / ".join(r["틀린_점"]))


if __name__ == "__main__":
    main()
