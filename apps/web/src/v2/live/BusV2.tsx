import { hourKST } from "@/domain/datetime";
/* 통학버스 운행 (12/23 성주: "선생님이 운행을 시작하면 보호자에게 운행이 보여야지").
   흐름은 팀 문서 Docs/Step2/선택기능_화면_연결_안내.md '통학버스(모의 운행)' 그대로: 노선 고르기 → 등원·하원 → 운행 시작 → 운행 중(화면이 열려 있는 동안 폰 위치를 보냄) → 끝내기.
   API: GET /bus/routes, POST /bus/routes/{id}/runs {direction}, POST /bus/runs/{id}/positions {latitude, longitude}, POST /bus/runs/{id}/end.
   지도·좌표는 그리지 않는다(서버도 보호자에게 좌표를 주지 않음). 지금 운행 중인지는 노선 목록의 running(서버)이 기준이라
   다른 폰·다른 반 선생님도 같은 운행을 보고, 시작한 선생님은 다른 기기에서도 이어서 운행한다. 이 기기 저장은 화면을 바로 띄우는 용도. */
import { useEffect, useRef, useState } from "react";
import { Link } from "react-router";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { Back, Chev } from "./Icons";
import { OnLine, OnState, LoadFail, Fail } from "./OnState";
import { hm } from "./when";
import { BUS_RUN_KEY } from "@/lib/busRun";
import { Sheet } from "./ThreadActions";

type Stop = { id: string; name: string; stop_order: number };
type Dir = "inbound" | "outbound";
type Run = { id: string; route_id: string; direction: Dir; status: "running" | "ended"; started_at: string; ended_at: string | null; stop_arrivals: Record<string, string> };
type Route = { id: string; name: string; stops: Stop[]; running?: (Run & { mine: boolean }) | null };
type Saved = Run & { route_name: string };

const KEY = BUS_RUN_KEY;
const DIR: Record<Dir, string> = { inbound: "등원", outbound: "하원" };
const SEND_EVERY = 20_000; /* 팀 문서: 15~30초마다 */
const ago = (t: number, now: number) => { const s = Math.max(0, Math.round((now - t) / 1000)); return s < 10 ? "방금" : s < 60 ? `${s}초 전` : `${Math.floor(s / 60)}분 전`; };

export const readRun = (): Saved | null => { try { const r = JSON.parse(localStorage.getItem(KEY) ?? "null"); return r?.status === "running" ? r : null; } catch { return null; } };
const saveRun = (r: Saved | null) => { if (r) localStorage.setItem(KEY, JSON.stringify(r)); else localStorage.removeItem(KEY); };
const useRoutes = () => useQuery({ queryKey: ["v2-bus-routes"], queryFn: () => api<{ items: Route[] }>("/api/v1/bus/routes"), refetchInterval: 30_000 });

/* 서버(core/bus.py ordered)와 같은 순서: 하원은 정류장을 거꾸로 돈다 */
const inOrder = (stops: Stop[], dir: Dir) => stops.slice().sort((a, b) => (dir === "outbound" ? b.stop_order - a.stop_order : a.stop_order - b.stop_order));
const BusIcon = () => <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><rect x="4" y="4" width="16" height="13" rx="3" /><path d="M4 11h16M7.5 17v2.2M16.5 17v2.2" /><path d="M7.8 14h.01M16.2 14h.01" /></svg>;

/** 정류장 줄(12/25 성주가 정한 모양, 학부모 화면과 같은 형태). 지난 곳은 파란 점, 갈 곳은 연한 점, 버스는 도착한 곳과 다음 곳 사이.
    운행 전(run 없음)에는 정류장만 보인다. 예정 시각은 선생님 API에 없어 적지 않는다 */
function StopLine({ path, run }: { path: Stop[]; run?: Run }) {
  const next = run ? path.findIndex((s) => !run.stop_arrivals[s.id]) : -1;
  const at = !run || next === 0 ? -1 : next < 0 ? path.length - 1 : next - 1; /* 버스가 마지막으로 들른 곳 */
  return (
    <ol className="busline">
      {path.map((s, k) => {
        const came = run?.stop_arrivals[s.id];
        return (
          <li key={s.id} className={came ? (k < at ? "done go" : "done") : k === next ? "next" : ""}>
            <i aria-hidden="true" />
            <b>{s.name}</b>
            {k === next && <em>다음 정류장</em>}
            {came && <time className="num" dateTime={came}>{hm(came)} 도착</time>}
            {k === at && <span className={`bus${next < 0 ? " end" : ""}`} role="img" aria-label="버스 위치"><BusIcon /></span>}
          </li>
        );
      })}
    </ol>
  );
}

/** 홈 맨 위 띠: 운행 중이면 끄는 걸 잊지 않게 */
export function BusBand() {
  const routes = useRoutes();
  const on = routes.data?.items.find((r) => r.running);
  const run = on ? { ...on.running!, route_name: on.name } : routes.data ? null : readRun();
  if (!run) return null;
  return (
    <Link to="/teacher/bus" className="busband" aria-label={`통학버스 ${DIR[run.direction]} 운행 중, 운행 화면 열기`}>
      <span className="busdot" aria-hidden="true"><BusIcon /></span>
      <span className="f1"><b>통학버스 운행 중</b> · {DIR[run.direction]} {run.route_name}</span>
      <Chev />
    </Link>
  );
}

export function BusV2() {
  const qc = useQueryClient();
  const [run, setRun] = useState<Saved | null>(readRun);
  const [ended, setEnded] = useState<{ run: Saved; auto: boolean } | null>(null);
  const routes = useRoutes();
  const startedHere = useRef(0); /* 막 시작한 운행을 시작 전 목록으로 끝내지 않게 */
  const [pick, setPick] = useState<string | null>(null);
  const [dir, setDir] = useState<Dir>(() => (hourKST() < 12 ? "inbound" : "outbound"));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const items = routes.data?.items ?? [];
  const chosen = items.find((r) => r.id === (pick ?? (items.length === 1 ? items[0].id : null)));
  const shownDir = chosen?.running?.direction ?? dir;
  /* 서버가 기준: 다른 기기에서 내가 시작한 운행은 이어 받고, 서버에서 끝난 운행은 이 기기에서도 끝낸다. */
  useEffect(() => {
    if (!routes.data) return;
    const mine = routes.data.items.find((r) => r.running?.mine);
    if (run && routes.dataUpdatedAt > startedHere.current && mine?.running?.id !== run.id) {
      saveRun(null); setRun(null);
      if (!routes.data.items.some((r) => r.running?.id === run.id)) setEnded({ run, auto: true }); /* 아직 도는 운행이면 다른 선생님의 것이라 끝났다고 하지 않는다 */
    }
    else if (!run && mine) { const s = { ...mine.running!, route_name: mine.name }; saveRun(s); setRun(s); }
  }, [routes.data]); // eslint-disable-line react-hooks/exhaustive-deps

  const start = async () => {
    if (!chosen) return;
    setBusy(true); setErr("");
    try {
      const r = await api<Run>(`/api/v1/bus/routes/${chosen.id}/runs`, { method: "POST", body: JSON.stringify({ direction: dir }) });
      const s = { ...r, route_name: chosen.name };
      startedHere.current = Date.now(); saveRun(s); setRun(s); setEnded(null);
    } catch (e) {
      setErr(e instanceof ApiError && e.status === 409 ? "이 노선은 이미 운행 중이에요. 다른 선생님이 시작했는지 확인해 주세요." : "운행을 시작하지 못했어요. 다시 눌러 주세요.");
    } finally { setBusy(false); }
  };
  const finish = (r: Saved, auto: boolean) => {
    saveRun(null); setRun(null); setEnded({ run: r, auto }); setErr("");
    qc.setQueryData<{ items: Route[] }>(["v2-bus-routes"], (old) => old && ({ items: old.items.map((route) => route.running?.id === r.id ? { ...route, running: null } : route) }));
    void qc.invalidateQueries({ queryKey: ["v2-bus-routes"] });
  };

  const err403 = routes.error instanceof ApiError && routes.error.status === 403;
  return (
    <>
      <header className="hd"><div className="f1"><Link to="/teacher/all" className="back"><Back />전체</Link><h1>통학버스</h1><p className="sub">운행 중일 때만 보호자에게 남은 정류장이 보여요</p></div></header>
      {run ? <Running run={run} routes={items} onUpdate={(r) => { saveRun(r); setRun(r); }} onEnd={finish} /> : (
        <>
          <main className={items.length ? "main bb" : "main"}>
            {ended && (
              <OnState mood="done" title="운행을 마쳤어요" sub={ended.auto ? "다른 기기에서 끝냈거나 10분 동안 위치가 오지 않아 운행이 끝났어요. 위치 기록은 지워졌어요." : "위치 기록은 지웠고, 시작·끝·정류장 도착 시각만 남아요."} />
            )}
            {err403 ? <OnState mood="error" title="운행할 수 있는 권한이 없어요" sub="원에서 운행을 맡은 교직원만 시작할 수 있어요." />
            : routes.isError ? <LoadFail title="노선을 불러오지 못했어요" onRetry={() => void routes.refetch()} />
            : routes.isLoading ? <div className="card" style={{ height: 140 }} />
            : !items.length ? <OnState title="등록된 노선이 없어요" sub="원에서 노선을 등록하면 여기에 보여요." />
            : (
              <>
                <OnLine>운행을 시작하면 이 화면이 열려 있는 동안 위치를 보내요. 보호자에게는 지도 없이 남은 정류장과 도착 예정만 보여요.</OnLine>
                <p className="ihead">노선</p>
                <section className="card flush" role="radiogroup" aria-label="노선">
                  <div className="list">
                    {items.map((r) => (
                      <button key={r.id} type="button" role="radio" aria-checked={chosen?.id === r.id} className={`li bopt${chosen?.id === r.id ? " on" : ""}`} onClick={() => setPick(r.id)}>
                        <span className="rd" aria-hidden="true" />
                        <span className="f1"><b>{r.name}</b><span className="fn">{r.running ? `${DIR[r.running.direction]} 운행 중 · ${hm(r.running.started_at)} 출발` : `정류장 ${r.stops.length}곳 · ${[...new Set([inOrder(r.stops, dir)[0]?.name, inOrder(r.stops, dir).at(-1)?.name])].filter(Boolean).join(" → ")}`}</span></span>
                      </button>
                    ))}
                  </div>
                </section>
                <p className="ihead">방향</p>
                <div className="rdays two" role="radiogroup" aria-label="방향">
                  {(["inbound", "outbound"] as Dir[]).map((d) => (
                    <button key={d} type="button" role="radio" aria-checked={shownDir === d} className={shownDir === d ? "on" : ""} disabled={!!chosen?.running} onClick={() => setDir(d)}>{DIR[d]}</button>
                  ))}
                </div>
                {chosen && chosen.stops.length > 0 && (
                  <>
                    <p className="ihead">정류장</p>
                    <section className="card buscard"><StopLine path={inOrder(chosen.stops, chosen.running?.direction ?? dir)} run={chosen.running ?? undefined} /></section>
                  </>
                )}
              </>
            )}
          </main>
          {!!items.length && (
            <div className="bbar">
              <button type="button" className="b1" disabled={!chosen || !!chosen.running || busy} onClick={start}>{busy ? "시작하는 중" : chosen?.running ? "이미 운행 중이에요" : chosen ? `${DIR[dir]} 운행 시작` : "노선을 골라 주세요"}</button>
              {err && <Fail>{err}</Fail>}
            </div>
          )}
        </>
      )}
    </>
  );
}

function Running({ run, routes, onUpdate, onEnd }: { run: Saved; routes: Route[]; onUpdate: (r: Saved) => void; onEnd: (r: Saved, auto: boolean) => void }) {
  const path = inOrder(routes.find((r) => r.id === run.route_id)?.stops ?? [], run.direction);
  const [sentAt, setSentAt] = useState(0);
  const [geo, setGeo] = useState<"wait" | "ok" | "denied" | "none">("wait");
  const [now, setNow] = useState(Date.now());
  const [ask, setAsk] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const last = useRef(0);
  const ref = useRef(run); ref.current = run;
  const cb = useRef({ onUpdate, onEnd }); cb.current = { onUpdate, onEnd };

  useEffect(() => { const t = setInterval(() => setNow(Date.now()), 5000); return () => clearInterval(t); }, []);
  useEffect(() => {
    if (!("geolocation" in navigator)) { setGeo("none"); return; }
    const id = navigator.geolocation.watchPosition(async (p) => {
      setGeo("ok");
      if (Date.now() - last.current < SEND_EVERY) return;
      last.current = Date.now();
      try {
        const r = await api<Run>(`/api/v1/bus/runs/${ref.current.id}/positions`, { method: "POST", body: JSON.stringify({ latitude: p.coords.latitude, longitude: p.coords.longitude }) });
        setSentAt(Date.now());
        const next = { ...ref.current, ...r };
        if (r.status === "ended") cb.current.onEnd(next, false); else cb.current.onUpdate(next);
      } catch (e) {
        if (e instanceof ApiError && (e.status === 409 || e.status === 404)) cb.current.onEnd(ref.current, true);
        else if (!(e instanceof ApiError && e.status === 403)) last.current = 0; /* 네트워크가 끊기면 다음 위치에서 다시 보낸다. 권한이 없으면 서두르지 않는다 */
      }
    }, (e) => setGeo(e.code === e.PERMISSION_DENIED ? "denied" : "wait"), { enableHighAccuracy: true, maximumAge: 10_000 });
    return () => navigator.geolocation.clearWatch(id);
  }, []);

  const end = async () => {
    setBusy(true); setErr("");
    try { await api(`/api/v1/bus/runs/${run.id}/end`, { method: "POST" }); onEnd(run, false); }
    catch (e) {
      if (e instanceof ApiError && (e.status === 409 || e.status === 404)) onEnd(run, true);
      else setErr("운행을 끝내지 못했어요. 다시 눌러 주세요. 10분 동안 위치가 오지 않으면 자동으로 끝나요.");
    } finally { setBusy(false); }
  };
  const next = path.find((s) => !run.stop_arrivals[s.id]);
  const status = geo === "denied" ? "위치 권한이 꺼져 있어요"
    : geo === "none" ? "이 기기는 위치를 보낼 수 없어요"
    : sentAt ? `${ago(sentAt, now)} 위치 보냄` : "위치를 찾는 중";
  return (
    <>
      <main className="main bb" data-noswipe="">{/* 운행 중에 화면을 나가면 위치를 보내지 못한다. 실수로 밀려 나가지 않게 뒤로 단추로만 나간다 */}
        {geo === "denied" && <p role="alert" className="fn" style={{ color: "var(--danger)", fontWeight: 700 }}>설정에서 이 앱의 위치 권한을 켜 주세요. 위치가 오지 않으면 보호자에게 도착 예정이 보이지 않고, 10분 뒤 운행이 끝나요.</p>}
        <OnLine motion="scan">화면을 켜 둔 채로 두세요. 다른 화면으로 가면 위치를 보내지 않아요.</OnLine>
        <section className="card buscard">
          <div aria-live="polite">
            <p className="s">{DIR[run.direction]} · {run.route_name} 운행 중</p>
            <p className="big">{next ? `다음은 ${next.name}` : path.length ? "모든 정류장에 도착했어요" : run.route_name}</p>
            <p className="s num">{hm(run.started_at)} 출발 · {status}</p>
          </div>
          {path.length > 0 && <StopLine path={path} run={run} />}
        </section>
      </main>
      <div className="bbar">
        <button type="button" className="b1" style={{ background: "var(--navy)" }} onClick={() => setAsk(true)}>운행 끝내기</button>
      </div>
      {ask && (
        <Sheet label="운행 끝내기" onClose={() => setAsk(false)}>
          <p className="hl" style={{ fontSize: 19 }}>운행을 끝낼까요?</p>
          <p className="fn">위치 기록은 지워지고 시작·끝·정류장 도착 시각만 남아요. 보호자 화면에서도 운행이 사라져요.</p>
          <button type="button" className="b1" style={{ background: "var(--navy)", marginTop: 8 }} disabled={busy} onClick={end}>{busy ? "끝내는 중" : "운행 끝내기"}</button>
          {err && <Fail>{err}</Fail>}
          <button type="button" className="txtbtn" style={{ minHeight: 44 }} onClick={() => setAsk(false)}>닫기</button>
        </Sheet>
      )}
    </>
  );
}
