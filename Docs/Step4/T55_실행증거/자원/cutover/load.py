"""[TEST] 갈아타는 동안 1초에 5건(읽기 4·쓰기 1)을 보내고, 끝난 뒤 잃거나 겹친 것이 없는지 센다. 다시 보내기는 하지 않는다.
  WEB_HOST=웹 주소 QA_PASSWORD=가상 원 비밀번호
  load.py run <이름> <공인 주소> <초>     load.py verify <이름> <공인 주소>
보내는 쪽은 둘: chrome = 진짜 크롬 한 창이 연결을 계속 쓰며 fetch, new = 매번 새 연결(파이썬). 1초마다 화면(web) 첫 장도 연다. 쓰기는 문의·사진을 번갈아."""
import asyncio, base64, json, os, random, sys, time, uuid
from datetime import datetime, timedelta
from pathlib import Path
import httpx
from playwright.async_api import async_playwright
H = Path(__file__).parent; HOST = os.environ["WEB_HOST"]; SC = H.parents[4] / "data/fixtures/virtual_photos/scenes"
mode, name, ip = sys.argv[1:4]; out = H / "runs" / f"{name}.json"; out.parent.mkdir(exist_ok=True)
DAY = (datetime.now() - timedelta(days=1)).date().isoformat()

def client(h2=True):  # 인증서는 진짜 이름으로 확인하고 접속만 시험 주소로 한다
    return httpx.AsyncClient(http2=h2, base_url=f"https://{ip}", headers={"Host": HOST}, timeout=60, limits=httpx.Limits(max_connections=20))
EXT = {"sni_hostname": HOST}
async def login(c, who):
    r = await c.post("/api/v1/auth/login", json=dict(login_id=who, password=os.environ["QA_PASSWORD"]), extensions=EXT); r.raise_for_status(); j = r.json(); return {"Authorization": "Bearer " + j["access_token"]}, j

class Reply:
    def __init__(self, d): self.status_code, self.text = d["code"], d["text"]
    def json(self): return json.loads(self.text)
class Chrome:  # httpx처럼 부르면 크롬 안에서 fetch로 보낸다
    JS = """async ([m, p, h, j, f]) => { let body; if (j) { body = JSON.stringify(j); h = {...h, 'Content-Type': 'application/json'}; }
      if (f) { body = new FormData(); body.append('files', new Blob([Uint8Array.from(atob(f), c => c.charCodeAt(0))], {type: 'image/jpeg'}), 'a.jpg'); }
      const r = await fetch(p, {method: m, headers: h || {}, body, cache: 'no-store'}); return {code: r.status, text: await r.text()}; }"""
    def __init__(self, page): self.page = page
    async def get(self, p, headers=None, extensions=None): return Reply(await self.page.evaluate(self.JS, ["GET", p, headers, None, None]))
    async def post(self, p, headers=None, extensions=None, json=None, files=None): return Reply(await self.page.evaluate(self.JS, ["POST", p, headers, json, base64.b64encode(files[0][1][1]).decode() if files else None]))

async def run(seconds):
    rows, made, photos = [], [], sorted(SC.glob("*.jpg"))
    pw = await async_playwright().start(); browser = await pw.chromium.launch(args=[f"--host-resolver-rules=MAP {HOST} {ip}"]); page = await browser.new_page(); await page.route("**/api/**", lambda r: r.abort()); await page.goto(f"https://{HOST}/"); await page.unroute("**/api/**"); chrome = Chrome(page)
    async with client() as keep:
        th, tj = await login(keep, "teacher01"); ph, pj = await login(keep, "parent01"); room, kid = tj["user"]["classroom_ids"][0], pj["children"][0]["id"]
        reads = [(ph, f"classrooms/{pj['children'][0]['classroom_id']}/posts?page=1&size=20"), (ph, "requests?page=1&size=20"), (th, "cards?page=1&size=20"), (th, "notifications?page=1&size=20"), (th, f"classrooms/{room}/children")]
        async def one(kind, how, call):
            s = time.time(); code = None
            try:
                if how == "chrome": r = await call(chrome)
                else:
                    async with client(False) as c: r = await call(c)
                code = r.status_code
                if kind.startswith("w_") and code < 300: made.append(dict(kind=kind, body=r.json(), at=s))
            except Exception as e: code = f"{type(e).__name__}: {e}"[:120]
            rows.append(dict(at=round(s, 3), ms=round((time.time() - s) * 1000), kind=kind, how=how, code=code))
        def write(i):
            if i % 2: return "w_ask", lambda c: c.post("/api/v1/requests", headers=ph, extensions=EXT, json=dict(client_request_id=str(uuid.uuid4()), child_id=kid, type="inquiry", body=f"[TEST] 갈아타기 {name} {i}"))
            d = photos[i // 2 % len(photos)].read_bytes(); note = f"[TEST] {name} {i}".encode(); d = d[:2] + b"\xff\xfe" + (len(note) + 2).to_bytes(2, "big") + note + d[2:]
            return "w_photo", lambda c: c.post(f"/api/v1/classrooms/{room}/class-photos?taken_on={DAY}", headers=th, extensions=EXT, files=[("files", (f"{i}.jpg", d, "image/jpeg"))])
        tasks, t0 = [], time.time()
        for n in range(seconds * 5):
            await asyncio.sleep(max(0, t0 + n / 5 - time.time())); how = random.choice(["chrome", "new"])
            if n % 5 == 4: kind, call = write(n // 5)
            else: h, p = random.choice(reads); kind, call = "read", lambda c, h=h, p=p: c.get("/api/v1/" + p, headers=h, extensions=EXT)
            tasks.append(asyncio.create_task(one(kind, how, call)))
            if n % 5 == 0: tasks.append(asyncio.create_task(one("web", how, lambda c: c.get("/", extensions=EXT))))
        await asyncio.gather(*tasks)
    await browser.close(); await pw.stop()
    out.write_text(json.dumps(dict(rows=rows, made=made, ip=ip), ensure_ascii=False)); report(rows)

def report(rows):
    api = [r for r in rows if r["kind"] != "web"]; bad = [r for r in rows if not (isinstance(r["code"], int) and r["code"] < 300)]; ms = sorted(r["ms"] for r in rows)
    print(f"[TEST] 요청 {len(api)}건 + 화면 {len(rows) - len(api)}건 · 실패 {len(bad)}건 · 보통 {ms[len(ms) // 2]}ms · 가장 오래 {ms[-1]}ms · 1초 넘은 것 {sum(m > 1000 for m in ms)}건")
    for r in bad[:15]: print("  실패", time.strftime("%T", time.localtime(r["at"])), r)

async def verify():
    d = json.loads(out.read_text()); asks = {m["body"]["request"]["id"] for m in d["made"] if m["kind"] == "w_ask"}; pics = {x["id"] for m in d["made"] if m["kind"] == "w_photo" for x in m["body"]["items"]}
    async with client() as c:
        th, tj = await login(c, "teacher01"); ph, _ = await login(c, "parent01"); room = tj["user"]["classroom_ids"][0]
        for _ in range(60):
            day = (await c.get(f"/api/v1/classrooms/{room}/class-photos?taken_on={DAY}", headers=th, extensions=EXT)).json()["items"]; got = {x["id"]: x["status"] for x in day if x["id"] in pics}
            st = [(await c.get(f"/api/v1/requests/{i}", headers=ph, extensions=EXT)) for i in asks]; wait = sum(v == "processing" for v in got.values()) + sum(r.status_code == 200 and r.json()["request"]["status"] == "received" for r in st)
            if not wait: break
            await asyncio.sleep(2)
        print(f"[TEST] 문의 {len(asks)}건 중 남아 있음 {sum(r.status_code == 200 for r in st)} · 사진 {len(pics)}장 중 {len(got)} · 아직 처리 안 됨 {wait}")
    (H / "runs" / f"{name}.ids").write_text("\n".join(asks) + "\n--\n" + "\n".join(pics)); report(d["rows"])
asyncio.run(run(int(sys.argv[4])) if mode == "run" else verify())
