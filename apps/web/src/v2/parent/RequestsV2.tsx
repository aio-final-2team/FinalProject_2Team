/* 학부모 v2 · 요청 탭 = 보낸 요청의 현황 보기(P6 목록, 상세는 팀 흐름). 요청을 새로 보내는 곳은 '묻고 전하기'(12/22 성주). */
import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { Link, useParams, useSearchParams } from "react-router";
import { TYPE_LABEL, useRequest, type RequestSummary, reqTitle } from "@/api/requests";
import { useNotifications, useReadNotification } from "@/api/notifications";
import { RequestThread } from "@/features/parent/RequestDetailPage";
import { Ic, Top, useBackTo } from "./ParentV2Layout";
import { useBookedConsults, useTodayRequests, when } from "./data";
import { term } from "@/domain/wording";
import { noMd } from "@/domain/notes";
import { ConsultLine, KidName, ReqLine, statusKind, typeIcon } from "./Todo";
import { BState } from "./BState";
import { isReading, RequestReading } from "./RequestReading";
import { OrgCallCard } from "./OrgCall";
import { useWide } from "./motion";
import { TabRow } from "./TabRow";

/* 12/22 성주: 투약·귀가는 요청 탭에서 빼고 홈 '오늘 확인할 일'에서 본다(고치기·취소는 그 칸을 눌러 상세에서) */
const TYPES = ["inquiry", "consultation", "complaint"] as const;
const CARE = new Set(["medication", "pickup"]);
/* 답변이 온 문의: 읽기만 하면 된다 */
const answered = (r: Pick<RequestSummary, "type" | "status">) => r.type === "inquiry" && r.status === "sent_or_booked";

/** 답이 온 문의를 열면 그 요청의 알림을 읽음으로 바꾼다(12/24 #740). 알림을 거치지 않고 요청 탭에서 바로 열어도 '답이 왔어요'에서 내려간다 */
function useReadAnswer(r?: Pick<RequestSummary, "id" | "type" | "status">) {
  const items = useNotifications().data?.items;
  const { mutate } = useReadNotification();
  const sent = useRef(new Set<number>());
  const id = r && answered(r) ? r.id : null;
  useEffect(() => {
    if (!id) return;
    items?.filter((n) => n.request_id === id && !n.read_at && !sent.current.has(n.id)).forEach((n) => { sent.current.add(n.id); mutate(n.id); });
  }, [id, items, mutate]);
}

export function RequestsV2() {
  const { reqs, items: mixed } = useTodayRequests();
  /* 웹(1024px 이상)은 목록+대화 두 칸: 줄을 누르면 옆 칸에 그 요청 대화가 열린다(12/23 성주). 휴대폰은 지금처럼 대화 화면으로 */
  const wide = useWide();
  const [search, setSearch] = useSearchParams();
  const reading = mixed.some(isReading);
  const all = mixed.filter((r) => !CARE.has(r.type));
  const [more, setMore] = useState({ fresh: false, mine: false, booked: false, wait: false, past: false });
  const [type, setType] = useState<string>("all");
  const kinds = TYPES.filter((t) => all.some((r) => r.type === t));
  const items = type === "all" ? all : all.filter((r) => r.type === type);
  /* 12/22 성주 A안: 내가 할 일 / 선생님이 보고 있어요 / 지난 기록(접기).
     12/24 #740: 답이 온 문의는 열어 보기 전까지 맨 위 '답이 왔어요', 열어 본 뒤에는 지난 기록. 열어 봤는지는 그 요청 알림의 read_at으로 안다.
     할 일 자체(시간 고르기 등)는 요청 대화 안에서 한다. 여기서는 그 대화로 데려가기만 한다 */
  const notis = useNotifications();
  const unread = useMemo(() => new Set((notis.data?.items ?? []).filter((n) => n.request_id && !n.read_at).map((n) => n.request_id)), [notis.data]);
  /* 웹 두 칸에서는 읽는 동안 줄이 사라지지 않게, 다른 요청을 고를 때까지 제자리에 둔다 */
  const [held, setHeld] = useState<string | null>(null);
  const isFresh = (r: RequestSummary) => statusKind(r) === "wait" && answered(r) && (unread.has(r.id) || r.id === held);
  const fresh = items.filter(isFresh);
  const mine = items.filter((r) => statusKind(r) === "me");
  /* 12/25: 확정된 상담은 선생님이 보는 중이 아니라 약속이라 따로, 끝난 상담은 지난 기록으로 */
  const consults = useBookedConsults(all);
  const booked = consults.coming.filter((r) => items.includes(r));
  const isBooked = (r: RequestSummary) => booked.includes(r);
  const line = (r: RequestSummary) => {
    const p = { r, tab: true, to: href(r), sel: sel === r.id, onPick: (e: React.MouseEvent) => pick(e, r) };
    return r.type === "consultation" ? <ConsultLine key={r.id} {...p} showWhen start={consults.start(r.id)} over={consults.isOver(r.id)} /> : <ReqLine key={r.id} {...p} />;
  };
  const wait = items.filter((r) => statusKind(r) === "wait" && !answered(r) && !isBooked(r) && !consults.isOver(r.id));
  const past = items.filter((r) => statusKind(r) === "done" || statusKind(r) === "off" || consults.isOver(r.id) || (statusKind(r) === "wait" && answered(r) && !isFresh(r)));
  const open = (k: keyof typeof more) => setMore((m) => ({ ...m, [k]: true }));
  const MINE_N = 3, WAIT_N = 5;
  const picked = search.get("id");
  const first = notis.isPending || consults.loading ? undefined : fresh[0] ?? mine[0] ?? booked[0] ?? wait[0] ?? past[0]; /* 알림·상담 시각을 받기 전에 고르면 열린 대화가 바뀐다 */
  const sel = wide ? (picked && all.some((r) => r.id === picked) ? picked : held && items.some((r) => r.id === held) ? held : first?.id ?? null) : null;
  const selFresh = !!sel && all.some((r) => r.id === sel && isFresh(r));
  useEffect(() => { setHeld(selFresh ? sel : null); }, [sel, selFresh]);
  const href = (r: RequestSummary) => (wide ? `/parent/requests?id=${r.id}` : `/parent/requests/${r.id}`);
  const pick = (e: React.MouseEvent, r: RequestSummary) => {
    if (!wide || e.metaKey || e.ctrlKey || e.shiftKey) return;
    e.preventDefault();
    setSearch({ id: r.id }, { replace: true });
  };
  const list = (
    <>
      <Top title="내 요청" sub="선생님께 보낸 요청과 진행 상황" />
      <main className="body">
        {reqs.isPending ? <div className="skel" /> : reqs.isError ? (
          <BState face="sorry"><h3>요청을 불러오지 못했어요</h3><button type="button" className="btn ghost" onClick={() => reqs.refetch()}>다시 불러오기</button></BState>
        ) : all.length === 0 ? (
          <BState face="guide"><h3>아직 보낸 요청이 없어요</h3><p className="muted">상담·문의·민원은 묻고 전하기에서 말하면 선생님께 정리해 전해요. 하원·투약은 홈에서 볼 수 있어요.</p></BState>
        ) : (
          <>
            {kinds.length > 1 && (
              <TabRow look="under" label="요청 종류" picked={type}>
                {[{ k: "all", l: "전체" }, ...kinds.map((k) => ({ k, l: TYPE_LABEL[k] }))].map(({ k, l }) => <button key={k} type="button" role="tab" className={type === k ? "on" : ""} aria-selected={type === k} onClick={() => setType(k)}>{l}</button>)}
              </TabRow>
            )}
            {/* 급한 글이 답을 기다리는 동안은 전화가 먼저다. "따로 하실 일은 없어요"라고 하지 않는다(12/30) */}
            {wait.some((r) => r.urgent) && (
              <section className="grp" aria-labelledby="rq-call">
                <h2 className="sec" id="rq-call">급한 일이면 답을 기다리지 말고 전화해 주세요</h2>
                <OrgCallCard />
              </section>
            )}
            {reading && !wait.some((r) => r.urgent) && <section className="grp"><RequestReading /></section>}
            {fresh.length > 0 && (
              <section className="grp" aria-labelledby="rq-fresh">
                <h2 className="sec" id="rq-fresh">답이 왔어요 <span className="n">{fresh.length}</span></h2>
                <div className="card rlist fresh">
                  {(more.fresh ? fresh : fresh.slice(0, MINE_N)).map((r) => <ReqLine key={r.id} tab r={r} to={href(r)} sel={sel === r.id} onPick={(e) => pick(e, r)} />)}
                  {!more.fresh && fresh.length > MINE_N && <button type="button" className="rmore" onClick={() => open("fresh")}>{fresh.length - MINE_N}건 더 보기</button>}
                </div>
              </section>
            )}
            {mine.length > 0 && (
              <section className="grp" aria-labelledby="rq-mine">
                <h2 className="sec" id="rq-mine">내가 할 일 <span className="n">{mine.length}</span></h2>
                <div className="card rlist mine">
                  {(more.mine ? mine : mine.slice(0, MINE_N)).map((r) => (
                    <Link key={r.id} className={`rrow${sel === r.id ? " picked" : ""}`} to={href(r)} onClick={(e) => pick(e, r)} aria-current={sel === r.id ? "true" : undefined}>
                      <span className="ric act" aria-hidden="true">{typeIcon(r.type)}</span>
                      <span className="rmain"><span className="rmeta"><KidName r={r} /><span className="rwhen">{when(r.updated_at)}</span><span className="sr-only">{term(r.next_action!)}</span></span><b>{noMd(reqTitle(r.title) ?? `${TYPE_LABEL[r.type] ?? ""} 요청`)}</b></span>
                      <span className="rgo">대화 열기</span>
                    </Link>
                  ))}
                  {!more.mine && mine.length > MINE_N && <button type="button" className="rmore" onClick={() => open("mine")}>{mine.length - MINE_N}건 더 보기</button>}
                </div>
              </section>
            )}
            {booked.length > 0 && (
              <section className="grp" aria-labelledby="rq-booked">
                <h2 className="sec" id="rq-booked">예정된 상담 <span className="n">{booked.length}</span></h2>
                <div className="card rlist">
                  {(more.booked ? booked : booked.slice(0, MINE_N)).map(line)}
                  {!more.booked && booked.length > MINE_N && <button type="button" className="rmore" onClick={() => open("booked")}>{booked.length - MINE_N}건 더 보기</button>}
                </div>
              </section>
            )}
            {wait.length > 0 && (
              <section className="grp" aria-labelledby="rq-wait">
                <h2 className="sec" id="rq-wait">선생님이 보고 있어요 <span className="n">{wait.length}</span>{!reading && !wait.some((r) => r.urgent) && <span className="hint">따로 하실 일은 없어요</span>}</h2>
                <div className="card rlist">
                  {(more.wait ? wait : wait.slice(0, WAIT_N)).map(line)}
                  {!more.wait && wait.length > WAIT_N && <button type="button" className="rmore" onClick={() => open("wait")}>{wait.length - WAIT_N}건 더 보기</button>}
                </div>
              </section>
            )}
            {past.length > 0 && (more.past ? (
              <section className="grp" aria-labelledby="rq-past"><h2 className="sec" id="rq-past">지난 기록</h2><div className="card rlist">{past.map(line)}</div></section>
            ) : (
              <button type="button" className="fold" onClick={() => open("past")}><span>지난 기록 {past.length}건</span>{Ic.chev}</button>
            ))}
            <Link className="fold" to="/parent/all/care-history"><span>하원·투약은 기록에서 볼 수 있어요</span>{Ic.chev}</Link>
            {items.length === 0 && <p className="small" style={{ textAlign: "center" }}>이 종류의 요청은 없어요.</p>}
          </>
        )}
      </main>
    </>
  );
  if (!wide) return list;
  /* 위·아래 화살표로 옆 요청으로 옮긴다(글 쓰는 중에는 그대로) */
  const order = [...(more.fresh ? fresh : fresh.slice(0, MINE_N)), ...(more.mine ? mine : mine.slice(0, MINE_N)), ...(more.booked ? booked : booked.slice(0, MINE_N)), ...(more.wait ? wait : wait.slice(0, WAIT_N)), ...(more.past ? past : [])];
  return (
    <SplitFrame order={order.map((r) => r.id)} sel={sel} onSel={(id) => setSearch({ id }, { replace: true })} list={list}>
      <section className="rsplit-pane" aria-label="요청 대화">
        {sel ? <div key={sel} className="pane-in"><RequestPane requestId={sel} /></div> : <BState face="guide"><h3>요청을 고르면 여기에 대화가 열려요</h3></BState>}
      </section>
    </SplitFrame>
  );
}

const LW_KEY = "pv2-req-list-w", LW_MIN = 320, LW_MAX = 600, LW_DEF = 400;
const clampW = (w: number) => Math.min(LW_MAX, Math.max(LW_MIN, Math.round(w)));

/** 웹 두 칸 틀: 가운데 경계를 끌어 목록 폭을 바꾼다(320~600px, 두 번 누르면 처음 폭). 폭은 다음에도 기억한다 */
function SplitFrame({ list, children, order, sel, onSel }: { list: React.ReactNode; children: React.ReactNode; order: string[]; sel: string | null; onSel: (id: string) => void }) {
  const [w, setW] = useState(() => clampW(Number(localStorage.getItem(LW_KEY)) || LW_DEF));
  const [drag, setDrag] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const save = (v: number) => { setW(v); localStorage.setItem(LW_KEY, String(v)); };
  const at = (x: number) => clampW(x - (root.current?.getBoundingClientRect().left ?? 0));
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return;
      const t = e.target as HTMLElement;
      if (t.closest("input,textarea,select,[contenteditable],[role=separator]")) return;
      const i = sel ? order.indexOf(sel) : -1;
      const next = order[e.key === "ArrowDown" ? Math.min(order.length - 1, i + 1) : Math.max(0, i - 1)];
      if (next && next !== sel) { e.preventDefault(); onSel(next); document.querySelector(".rrow.picked")?.scrollIntoView({ block: "nearest" }); }
    };
    addEventListener("keydown", key);
    return () => removeEventListener("keydown", key);
  }, [order, sel, onSel]);
  return (
    <div ref={root} className={`rsplit${drag ? " dragging" : ""}`} style={{ "--lw": `${w}px` } as CSSProperties}>
      <div className="rsplit-list">{list}</div>
      <div className="rsplit-div" role="separator" aria-orientation="vertical" aria-label="목록 폭 조절" aria-valuemin={LW_MIN} aria-valuemax={LW_MAX} aria-valuenow={w} tabIndex={0}
        onPointerDown={(e) => { e.currentTarget.setPointerCapture(e.pointerId); setDrag(true); }}
        onPointerMove={(e) => { if (drag) setW(at(e.clientX)); }}
        onPointerUp={(e) => { if (!drag) return; setDrag(false); save(at(e.clientX)); }}
        onPointerCancel={() => { setDrag(false); save(w); }}
        onDoubleClick={() => save(LW_DEF)}
        onKeyDown={(e) => { if (e.key === "ArrowLeft" || e.key === "ArrowRight") { e.preventDefault(); save(clampW(w + (e.key === "ArrowRight" ? 24 : -24))); } }}
      ><i /></div>
      {children}
    </div>
  );
}

function BookedBanner({ requestId, booking }: { requestId: string; booking: NonNullable<NonNullable<ReturnType<typeof useRequest>["data"]>["consultation"]>["booking"] }) {
  if (!booking) return null;
  const video = booking.mode === "video";
  const sub = video
    ? "화상 상담 · 여기서 들어가요"
    : booking.room ? `대면 상담 · ${booking.room}에서 만나요` : "대면 상담 · 시간·장소 보기";
  return (
    <Link className="croom" to={`/parent/consultations/${requestId}/room`}>
      {video ? Ic.video : Ic.tConsult}
      <span><b>확정된 상담</b>{sub}</span>
      {Ic.chev}
    </Link>
  );
}

/** 웹 두 칸의 오른쪽: 상세 화면과 같은 대화(뒤로 대신 목록이 옆에 있다) */
function RequestPane({ requestId }: { requestId: string }) {
  const rd = useRequest(requestId).data;
  useReadAnswer(rd?.request);
  const booking = rd?.request.type === "consultation" ? rd?.consultation?.booking : null;
  return (
    <div className="teamfit thread detail">
      <RequestThread requestId={requestId} back={{ to: "/parent/requests", label: "요청" }} top={booking ? <BookedBanner requestId={requestId} booking={booking} /> : undefined} />
    </div>
  );
}



/** 요청 상세 = 현황 보기(12/22 성주: 팀 서버 흐름). 위에 단계 막대(접수 → 선생님 확인 → 답변 → 완료), 아래는 그 요청의 대화.
 *  팀 RequestThread를 그대로 쓴다. 요청을 새로 보내는 곳은 가운데 '묻고 전하기' 하나뿐이다. */
export function RequestDetailV2() {
  const { requestId = "" } = useParams();
  const [search] = useSearchParams();
  const from = useBackTo({ to: "", label: "" });
  const fromCareHistory = search.get("from") === "care-history";
  const rd = useRequest(requestId).data;
  const r = rd?.request;
  useReadAnswer(r);
  const care = !!r && CARE.has(r.type);
  const back = from.to ? from : care ? (fromCareHistory ? { to: "/parent/all/care-history", label: "하원·투약 기록" } : { to: "/parent/home", label: "홈" }) : { to: "/parent/requests", label: "요청" };
  const booking = r?.type === "consultation" ? rd?.consultation?.booking : null;
  return (
    <div className="teamfit thread detail">
      <RequestThread requestId={requestId} back={back} top={booking ? <BookedBanner requestId={requestId} booking={booking} /> : undefined} />
    </div>
  );
}

