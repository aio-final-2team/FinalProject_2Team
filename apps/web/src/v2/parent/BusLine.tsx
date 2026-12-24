/* 통학버스: 운행 중일 때만 홈 머리 오른쪽에 작은 칩, 누르면 아래에서 정류장 줄이 올라온다(12/24).
   칩과 시트는 같은 자리(at)를 그린다. at은 정류장 번호로 센 자리: 1.4 = 둘째와 셋째 정류장 사이 40% */
import { useEffect, useId, useReducer, useRef, useState, type RefObject } from "react";
import { createPortal } from "react-dom";
import { busProgressNow, type BusActive } from "@/api/bus";
import { useSheetBack } from "@/components/useSheetBack";
import { Ic } from "./ParentV2Layout";
import { hm, ro } from "./data";
import { useDragDismiss, useSheetClose } from "./motion";

const REDRAW = 30_000;
/** 정류장 줄 한 칸 높이(px). pv2.css의 .bstops li와 같다 */
const ROW = 56;
/** 정류장을 막 지났을 때까지는 '도착'이라고 말한다 */
const JUST = 0.12;

/** 버스가 지금 어디인지 한마디 */
function where(b: BusActive, at: number) {
  const last = b.stops.filter((s) => s.arrived_at).length - 1;
  if (last < 0) return [b.stops[0].name, `${ro(b.stops[0].name)} 가는 중`];
  return [b.stops[last].name, last === 0 ? " 출발" : at - last < JUST ? " 도착" : " 지나는 중"];
}

export function BusLine({ b }: { b: BusActive }) {
  const [open, setOpen] = useState(false);
  const [, redraw] = useReducer((n: number) => n + 1, 0);
  const chip = useRef<HTMLButtonElement>(null);
  useEffect(() => { const t = window.setInterval(redraw, REDRAW); return () => window.clearInterval(t); }, []);

  const at = busProgressNow(b);
  const me = b.stops.findIndex((s) => s.mine);
  const arrived = !!b.stops[me]?.arrived_at;
  const eta = hm(b.estimated_arrival_at);
  const [name, now] = at == null ? ["", ""] : where(b, at);
  const say = at == null ? "버스 위치를 받고 있어요" : arrived ? "우리 정류장에 왔어요" : `${eta} 도착 예정, ${name}${now}`;
  /* 칩은 우리 정류장까지만 그린다 */
  const x = (i: number) => (me > 0 ? (Math.min(i, me) / me) * 100 : 100);

  return (
    <>
      <button ref={chip} type="button" className="buschip" aria-haspopup="dialog" aria-label={`통학버스 ${say}${b.status === "stale" ? ", 위치가 잠시 늦어요" : ""}. 정류장 보기`} onClick={() => setOpen(true)}>
        {at == null ? <span className="buschip-w">버스 위치를 받고 있어요</span> : (
          <>
            <span className="buschip-t">{arrived ? "도착" : <>{eta}<small>도착</small></>}</span>
            <span className="buschip-n">{arrived ? "우리 정류장에 왔어요" : <><span>{name}</span>{now}</>}</span>
          </>
        )}
        <span className="buschip-l" aria-hidden="true">
          {at != null && <b style={{ width: `${x(at)}%` }} />}
          {b.stops.slice(0, me + 1).map((s, i) => <i key={i} className={i === me ? "me" : s.arrived_at ? "past" : ""} style={{ left: `${x(i)}%` }} />)}
          {at != null && <span className="busdot" style={{ left: `${x(at)}%` }}>{Ic.bus}</span>}
        </span>
        {b.status === "stale" && <span className="buschip-s">위치가 잠시 늦어요</span>}
      </button>
      {open && createPortal(<BusSheet b={b} at={at} arrived={arrived} eta={eta} back={chip} onClose={() => setOpen(false)} />, document.querySelector(".pv2") ?? document.body)}
    </>
  );
}

function BusSheet({ b, at, arrived, eta, back, onClose }: { b: BusActive; at: number | null; arrived: boolean; eta: string; back: RefObject<HTMLButtonElement | null>; onClose: () => void }) {
  const { closing, close } = useSheetClose(onClose);
  const { panel, grab } = useDragDismiss(close);
  const x = useRef<HTMLButtonElement>(null);
  const id = useId();
  useSheetBack(true, close);
  useEffect(() => {
    const chip = back.current;
    x.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
      if (e.key === "Tab") { e.preventDefault(); x.current?.focus(); } /* 시트에서 누를 수 있는 것은 닫기 하나 */
    };
    window.addEventListener("keydown", onKey);
    return () => { window.removeEventListener("keydown", onKey); chip?.focus(); };
  }, [back, close]);

  const next = b.stops.find((s) => !s.arrived_at)?.name ?? "";
  const mine = b.stops.find((s) => s.mine);
  return (
    <div className={`psheet${closing ? " closing" : ""}`} role="dialog" aria-modal="true" aria-labelledby={id}>
      <div className="psheet-bg" onClick={close} />
      <section className="psheet-panel" ref={panel}>
        <div className="sgrab" aria-hidden="true" {...grab}><i /></div>
        <div className="between" style={{ alignItems: "flex-start" }}>
          <div>
            <h2 className="psheet-ttl" id={id}>{at == null ? "버스 위치를 받고 있어요" : arrived ? "버스가 우리 정류장에 왔어요" : `${next}${ro(next)} 가고 있어요`}</h2>
            <p className="bussub">{at == null ? "위치가 들어오면 도착 시각을 알려 드려요" : arrived ? <><b>{hm(mine?.arrived_at)}</b>에 도착했어요</> : <>우리 정류장에 <b>{eta}쯤</b> 도착해요</>}{b.status === "stale" && " · 위치가 잠시 늦어요"}</p>
          </div>
          <button ref={x} type="button" className="busx" aria-label="닫기" onClick={close}>{Ic.close}</button>
        </div>
        <div className="bstops">
          <span className="bstops-l" aria-hidden="true">{at != null && <b style={{ height: at * ROW }} />}</span>
          <ol>
            {b.stops.map((s, i) => (
              <li key={i} className={`${s.arrived_at ? "past" : ""}${s.mine ? " me" : ""}`}>
                <i aria-hidden="true" /><span className="bstops-n">{s.name}</span>{s.mine && <span className="bstops-me">우리 정류장</span>}
                <time>{s.arrived_at ? `${hm(s.arrived_at)} ${i ? "도착" : "출발"}` : s.estimated_arrival_at ? `${hm(s.estimated_arrival_at)}쯤` : ""}</time>
              </li>
            ))}
          </ol>
          {at != null && <span className="busdot" aria-hidden="true" style={{ top: (at + 0.5) * ROW }}>{Ic.bus}</span>}
        </div>
      </section>
    </div>
  );
}
