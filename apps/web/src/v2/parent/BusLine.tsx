/* 통학버스: 운행 중일 때만 홈 본문 맨 위에 카드, 누르면 아래에서 정류장 줄이 올라온다. /parent/bus는 같은 줄을 한 화면으로(12/25).
   카드·시트·화면은 같은 자리(at)를 그린다. at은 정류장 번호로 센 자리: 1.4 = 둘째와 셋째 정류장 사이 40%.
   기다리는 보호자에게 필요한 것만: 정류장도 버스도 우리 정류장까지만 그린다 */
import { useEffect, useId, useReducer, useRef, useState, type RefObject } from "react";
import { createPortal } from "react-dom";
import { busProgressNow, type BusActive, type BusLineStop } from "@/api/bus";
import { useSheetBack } from "@/components/useSheetBack";
import { BState } from "./BState";
import { BackTop, Ic } from "./ParentV2Layout";
import { hm, ro, useBus, useChild } from "./data";
import { useDragDismiss, useSheetClose } from "./motion";

const REDRAW = 30_000;
/** 정류장 줄 한 칸 높이(px). pv2.css의 .bstops li와 같다 */
const ROW = 56;
/** 정류장을 막 지났을 때까지는 '도착'이라고 말한다 */
const JUST = 0.12;

function view(b: BusActive) {
  const me = b.stops.findIndex((s) => s.mine);
  const now = busProgressNow(b);
  const stops = b.stops.slice(0, me + 1);
  return { stops, me, at: now == null ? null : Math.min(now, me), arrived_at: stops[me]?.arrived_at, eta: hm(b.estimated_arrival_at), late: b.status === "stale" };
}
type View = ReturnType<typeof view>;

/** 받은 자리와 다음 예정 시각 사이를 이어 그리려고 30초마다 다시 그린다 */
function useBusView(b: BusActive) {
  const [, redraw] = useReducer((n: number) => n + 1, 0);
  useEffect(() => { const t = window.setInterval(redraw, REDRAW); return () => window.clearInterval(t); }, []);
  return view(b);
}

/** 버스가 지금 어디인지 한마디 */
function where({ stops }: View, at: number) {
  const last = stops.filter((s) => s.arrived_at).length - 1;
  if (last < 0) return `${stops[0].name}${ro(stops[0].name)} 가는 중`;
  return `${stops[last].name}${last === 0 ? " 출발" : at - last < JUST ? " 도착" : " 지나는 중"}`;
}

export function BusCard({ b }: { b: BusActive }) {
  const [open, setOpen] = useState(false);
  const card = useRef<HTMLButtonElement>(null);
  const v = useBusView(b);
  const { at, me, eta } = v;
  const left = Math.floor((Date.parse(b.estimated_arrival_at ?? "") - Date.now()) / 60_000);
  const title = at == null ? "버스 위치를 받고 있어요" : v.arrived_at ? "우리 정류장에 왔어요" : left > 0 ? `${left}분 뒤 도착` : "곧 도착해요";
  const time = at == null ? "" : v.arrived_at ? `${hm(v.arrived_at)} 도착` : `${eta}쯤`;
  const now = at == null || v.arrived_at ? "" : where(v, at);
  const x = (i: number) => `${me > 0 ? (i / me) * 100 : 100}%`;

  return (
    <>
      <button ref={card} type="button" className="card buscard" aria-haspopup="dialog" aria-label={`통학버스 ${[title, time, now, v.late && "위치가 잠시 늦어요"].filter(Boolean).join(", ")}. 정류장 보기`} onClick={() => setOpen(true)}>
        <span className="between"><b className="buscard-t">{title}</b>{time && <span className="buscard-e">{time}</span>}</span>
        <span className="buscard-l" aria-hidden="true">
          {at != null && <b style={{ width: x(at) }} />}
          {v.stops.map((s, i) => <i key={i} className={i === me ? "me" : s.arrived_at ? "past" : ""} style={{ left: x(i) }} />)}
          {at != null && <span className="busdot" style={{ left: x(at) }}>{Ic.bus}</span>}
        </span>
        <span className="between buscard-n"><span>{now}</span><span>우리 정류장</span></span>
        {v.late && <span className="buscard-n">위치가 잠시 늦어요</span>}
      </button>
      {open && createPortal(<BusSheet v={v} back={card} onClose={() => setOpen(false)} />, document.querySelector(".pv2") ?? document.body)}
    </>
  );
}

/** 시트와 /parent/bus가 같이 쓰는 제목 두 줄 */
function BusHead({ v, id, tail }: { v: View; id?: string; tail?: string }) {
  const next = v.stops.find((s) => !s.arrived_at)?.name ?? "";
  return (
    <div>
      <h2 className="psheet-ttl" id={id}>{v.at == null ? "버스 위치를 받고 있어요" : v.arrived_at ? "버스가 우리 정류장에 왔어요" : `${next}${ro(next)} 가고 있어요`}</h2>
      <p className="bussub">{v.at == null ? "위치가 들어오면 도착 시각을 알려 드려요" : v.arrived_at ? <><b>{hm(v.arrived_at)}</b>에 도착했어요</> : <>우리 정류장에 <b>{v.eta}쯤</b> 도착해요</>}{tail}</p>
    </div>
  );
}

/** 세로 정류장 줄. 운행 전에는 이름과 우리 정류장만 온다 */
function StopLine({ stops, at = null }: { stops: (Pick<BusLineStop, "name" | "mine"> & Partial<BusLineStop>)[]; at?: number | null }) {
  return (
    <div className="bstops">
      <span className="bstops-l" aria-hidden="true">{at != null && <b style={{ height: at * ROW }} />}</span>
      <ol>
        {stops.map((s, i) => (
          <li key={i} className={`${s.arrived_at ? "past" : ""}${s.mine ? " me" : ""}`}>
            <i aria-hidden="true" /><span className="bstops-n">{s.name}</span>{s.mine && <span className="bstops-me">우리 정류장</span>}
            {s.estimated_arrival_at && <time>{s.arrived_at ? `${hm(s.arrived_at)} ${i ? "도착" : "출발"}` : `${hm(s.estimated_arrival_at)}쯤`}</time>}
          </li>
        ))}
      </ol>
      {at != null && <span className="busdot" aria-hidden="true" style={{ top: (at + 0.5) * ROW }}>{Ic.bus}</span>}
    </div>
  );
}

function BusSheet({ v, back, onClose }: { v: View; back: RefObject<HTMLButtonElement | null>; onClose: () => void }) {
  const { closing, close } = useSheetClose(onClose);
  const { panel, grab } = useDragDismiss(close);
  const x = useRef<HTMLButtonElement>(null);
  const id = useId();
  useSheetBack(true, close);
  useEffect(() => {
    const card = back.current;
    x.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
      if (e.key === "Tab") { e.preventDefault(); x.current?.focus(); } /* 시트에서 누를 수 있는 것은 닫기 하나 */
    };
    window.addEventListener("keydown", onKey);
    return () => { window.removeEventListener("keydown", onKey); card?.focus(); };
  }, [back, close]);

  return (
    <div className={`psheet${closing ? " closing" : ""}`} role="dialog" aria-modal="true" aria-labelledby={id}>
      <div className="psheet-bg" onClick={close} />
      <section className="psheet-panel" ref={panel}>
        <div className="sgrab" aria-hidden="true" {...grab}><i /></div>
        <div className="between" style={{ alignItems: "flex-start" }}>
          <BusHead v={v} id={id} tail={v.late ? " · 위치가 잠시 늦어요" : ""} />
          <button ref={x} type="button" className="busx" aria-label="닫기" onClick={close}>{Ic.close}</button>
        </div>
        <StopLine stops={v.stops} at={v.at} />
      </section>
    </div>
  );
}

/** 전체 › 통학버스(/parent/bus) */
export function BusPage() {
  const { me, kids, child, pick } = useChild();
  const bus = useBus(child?.id);
  const failed = me.isError ? me : bus.isError && !bus.data ? bus : null;
  return (
    <>
      <BackTop to="/parent/all" label="전체" title="통학버스" />
      <main className="body">
        {kids.length > 1 && (
          <div className="chips" role="group" aria-label="아이 고르기">
            {kids.map((k) => <button key={k.id} type="button" className={`chip${k.id === child?.id ? " on" : ""}`} aria-pressed={k.id === child?.id} onClick={() => pick(k.id)}>{k.display_name}</button>)}
          </div>
        )}
        {failed ? (
          <BState face="sorry"><h3>버스 운행 정보를 불러오지 못했어요</h3><p className="muted">연결을 확인하고 다시 불러와 주세요.</p><button type="button" className="btn ghost" onClick={() => failed.refetch()}>다시 불러오기</button></BState>
        ) : bus.data?.running ? <Running key={child?.id} b={bus.data} /> : bus.data ? <Waiting stops={bus.data.stops} /> : me.data && !child ? <Waiting stops={[]} /> : <div className="skel" />}
      </main>
    </>
  );
}

function Running({ b }: { b: BusActive }) {
  const v = useBusView(b);
  return (
    <section className="card" aria-label="버스 자리">
      <BusHead v={v} />
      {v.late && <p className="rounded-xl bg-[#FFF3E5] p-3 text-footnote text-[#8B541D]">최근 위치가 늦게 들어오고 있어요. 잠시 후 다시 확인해 주세요.</p>}
      <StopLine stops={v.stops} at={v.at} />
    </section>
  );
}

function Waiting({ stops }: { stops: Pick<BusLineStop, "name" | "mine">[] }) {
  if (!stops.length) return <BState><h3>타는 통학버스가 없어요</h3></BState>;
  return (
    <section className="card" aria-label="정류장">
      <div><h2 className="psheet-ttl">지금은 운행 중이 아니에요</h2><p className="bussub">운행이 시작되면 버스 자리를 보여 드려요</p></div>
      <StopLine stops={stops.slice(0, stops.findIndex((s) => s.mine) + 1)} />
    </section>
  );
}
