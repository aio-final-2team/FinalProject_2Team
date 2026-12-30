import { ClosedDayChange } from "@/components/ClosedDayChange";
import { LoadFail, Fail } from "./OnState";
import { useToast } from "@/components/Toast";
import { EventRow, MonthCal, ScheduleList, useSchedule } from "../MonthCal";
import { useState } from "react";
import { Link, useSearchParams } from "react-router";
import { useSession } from "@/app/session";
import { calendarDate, calendarConflicts, canSetClosedDay } from "@/domain/calendar";
import { Chev } from "./Icons";
import { ApiError } from "@/api/client";
import { useDocuments } from "@/api/documents";
import { docTitle } from "@/domain/docTitle";
import { useConfirmEvent, type CalendarItem, type EventIn } from "@/api/staff";
import { Sheet } from "./ThreadActions";
import { AGENT } from "@/domain/agentNames";
import { AiLine, dayLong, thisWeek } from "./media";
import { Head, Group } from "./MoreParts";

/* ── 원 일정: 달력(아이엠스쿨 학사일정처럼 일정 있는 날만 점) + 고른 날 목록. 데이터는 원 일정 API(63) ── */
type CalItem = CalendarItem;
const comparisonDates = (item: CalItem) => [...new Set([item.date, ...(item.conflict_dates ?? [])])].sort();

function CalendarDateComparison({ event, items, selected, role }: { event: CalItem; items: CalItem[]; selected: string; role: string | null }) {
  return (
    <article className="card" aria-label={`${event.title} 날짜 비교`}>
      <div className="sh">
        <h3 className="hl">{event.title}</h3>
        <span className="chip ai">날짜 다름</span>
      </div>
      <p className="cap">원문에서 시작일을 확인해 주세요.</p>
      <dl className="list" style={{ margin: 0 }}>
        {comparisonDates(event).map((date) => {
          const sources = new Map(items
            .filter((item) => item.date === date)
            .flatMap((item) => item.sources?.length ? item.sources : [item])
            .map((source) => [source.document_id, source]));
          return (
            <div key={date} className="li" style={{ display: "grid", gridTemplateColumns: "auto minmax(0, 1fr)", alignItems: "start", gap: 12 }}>
              <dt className="t num" style={{ paddingTop: 9 }}>{dayLong(date).replace(/ [일월화수목금토]요일$/, "")}</dt>
              <dd style={{ margin: 0, minWidth: 0 }}>
                {[...sources.values()].map((source) => (
                  <Link key={source.document_id} to={`/${role}/class/${source.document_id}`} state={{ calendarDate: selected }}
                    className="row" style={{ justifyContent: "space-between", gap: 8, minHeight: 36, color: "var(--blue)", fontWeight: 700, fontSize: 14 }}>
                    {source.document_title}<span className="chev"><Chev /></span>
                  </Link>
                ))}
              </dd>
            </div>
          );
        })}
      </dl>
    </article>
  );
}

export function CalendarV2() {
  const { today } = thisWeek();
  const { role } = useSession();
  const canClose = canSetClosedDay(role); /* 쉬는 날(휴원·방학)은 원장님만 정하고 취소해요. 서버도 선생님은 403 */
  const home = role === "director" ? "/director/overview" : "/teacher/all";
  const [params] = useSearchParams();
  const suppliedDate = params.get("date");
  const s = useSchedule(today, calendarDate(suppliedDate));
  const sel = s.sel ?? today;
  const q = s.monthQ;
  const items: CalItem[] = s.items;
  const confirm = useConfirmEvent();
  const toast = useToast();
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<CalItem | null>(null);
  const [closing, setClosing] = useState<EventIn | null>(null);
  const apply = (event: EventIn) => event.closed ? setClosing(event) : confirm.mutate({ add: event });
  const docs = useDocuments();
  /* 원 전체 일정은 원장님이, 우리 반 자료의 일정은 선생님도 날짜를 고친다. 서버와 화면이 같은 권한으로 막는다 */
  /* 반 자료로 확인된 것만 쉬는 날을 못 정하게 한다. 목록은 최근 100개라 없다고 반 자료는 아니다 */
  const ofClass = (e: CalItem) => !!docs.data?.find((d) => d.id === e.document_id)?.classroom_ids?.length;
  const canEdit = (e: CalItem) => !!e.event_id && (canClose || (!e.closed && ofClass(e)));
  const comparisons = calendarConflicts(items);
  return (
    <>
      <Head title="원 일정" sub="올린 자료의 날짜를 모았어요. 확정한 일정만 학부모님께 보여요." back={role === "director" ? "현황" : "전체"} to={home} right={<button type="button" className="btn sm" onClick={() => setAdding(true)}>일정 더하기</button>} />
      <main className="main">
        {comparisons.length > 0 && (
          <Group title="먼저 확인할 일정">
            <div className="col" style={{ gap: 10 }}>
              {comparisons.map(({ key, event, items }) => <CalendarDateComparison key={key} event={event} items={items} selected={sel} role={role} />)}
            </div>
          </Group>
        )}
        <MonthCal s={s} />
        {(role === "teacher" || canClose) && [...s.items, ...(s.q.data?.items ?? [])].some((e) => !e.confirmed) && <AiLine who={AGENT.schedule}>가정통신문에서 읽은 일정이에요. 원문과 맞춰 보고 확정해 주세요.</AiLine>}
        <ScheduleList s={s} fail={<LoadFail title="일정을 불러오지 못했어요" onRetry={() => void s.q.refetch()} />}
          rows={s.rows.map((e) => ({ e, node: (
                <EventRow key={`${e.occasion ?? e.candidate_id ?? e.event_id ?? e.document_id}:${e.date}`} e={e} today={today} note={[...new Set([e.location, ...(e.sources ?? [e]).map((source) => source.document_title)])].filter(Boolean).join(", ")} warn={e.conflict ? "자료마다 날짜가 달라요." : undefined}>
                  {/* 스케줄 에이전트가 원문에서 읽은 후보를 서버 장부로 받아요. 확정한 일정만 학부모에게 보이고, 쉬는 날의 확정·수정은 원장님만 해요. */}
                  {e.confirmed ? (
                    <div className="row" style={{ gap: 6 }}>
                      <span className="chip">{e.closed ? "쉬는 날" : "확정"}</span>
                      {/* 선생님이 방학·휴원을 보통 일정으로 확인했으면 원장님이 취소하지 않고 바로 바꿔요 */}
                      {!e.closed && canClose && !ofClass(e) && (
                        <button type="button" className="btn gray sm" disabled={confirm.isPending}
                          onClick={() => apply({ document_id: e.document_id, title: e.title, date: e.date, end_date: e.end_date, closed: true })}>쉬는 날로</button>
                      )}
                      {canEdit(e) && <button type="button" className="btn gray sm" onClick={() => setEditing(e)}>수정하기</button>}
                    </div>
                  ) : e.closed && !canClose ? <span className="cap">쉬는 날은 원장님이 정해요.</span> : (
                    <div className="row" style={{ gap: 6 }}>
                      {(canClose && !ofClass(e) ? [false, true] : [false]).map((closed) => (
                        <button key={String(closed)} type="button" className="btn gray sm" disabled={confirm.isPending}
                          onClick={() => apply({ document_id: e.document_id, title: e.title, date: e.date, end_date: e.end_date, closed })}>
                          {closed ? "쉬는 날로 확정" : "확정하기"}
                        </button>
                      ))}
                    </div>
                  )}
                </EventRow>
          ) }))} />
        {closing && <ClosedDayChange closed busy={confirm.isPending} onCancel={() => setClosing(null)} onConfirm={() => confirm.mutate({ add: closing }, { onSuccess: () => setClosing(null) })} />}
        <EventError error={confirm.error} />
        {!canClose && <p className="cap">원 전체 일정을 고치거나 내리는 일과 쉬는 날(휴원·방학)은 원장님이 정해요.</p>}
        {editing && <EditEvent event={editing} canClose={canClose && !ofClass(editing)} canRemove={canClose} onClose={() => setEditing(null)} onDone={(m, d) => { setEditing(null); if (d) s.show(d); toast({ kind: "ok", title: m }); }} />}
        {adding && <AddEvent date={sel} canClose={canClose} onClose={() => setAdding(false)} onAdded={(d) => { setAdding(false); s.show(d); toast({ kind: "ok", title: "일정을 더했어요" }); }} />}
        {!q.isLoading && !q.isError && items.length === 0 && role === "teacher" && <Link to="/teacher/notices" className="cap" style={{ color: "var(--blue)", fontWeight: 700 }}>가정통신문 올리기 ›</Link>}
      </main>
    </>
  );
}

/** 자료에 날짜 줄이 없어 후보로 안 뽑힌 행사(줄글 통신문)를, 고른 날에 자료를 골라 직접 확인해 더한다 */
const EventError = ({ error }: { error: Error | null }) => error && (
  <Fail>{(error instanceof ApiError && error.message) || "일정을 저장하지 못했어요. 다시 눌러 주세요."}</Fail>
);
const FIELD = { height: 46, padding: "0 12px", borderRadius: 12, font: "inherit" } as const;
/** 확정한 일정 고치기(12/29 성주). 서버가 이름·자료는 그대로 두고 날짜만 옮긴다. 내리기는 원장님만, 한 번 더 물어본다 */
function EditEvent({ event: e, canClose, canRemove, onClose, onDone }: { event: CalItem; canClose: boolean; canRemove: boolean; onClose: () => void; onDone: (message: string, day?: string) => void }) {
  const confirm = useConfirmEvent();
  const [day, setDay] = useState(e.date), [until, setUntil] = useState(e.end_date ?? ""), [ask, setAsk] = useState(false);
  const [closed, setClosed] = useState(!!e.closed), [impact, setImpact] = useState(false);
  const end = until && until !== day ? until : null;
  const wrong = !!until && until < day, same = day === e.date && end === (e.end_date ?? null) && closed === !!e.closed;
  const before = { event_id: e.event_id!, date: e.date, end_date: e.end_date, closed: !!e.closed };
  const save = () => confirm.mutate({ add: { document_id: e.document_id, title: e.title, date: day, end_date: end, closed, replaces: before } }, { onSuccess: () => onDone("일정을 고쳤어요", day) });
  return (
    <Sheet label="일정 수정하기" onClose={onClose} dirty={!same}>
      <div style={{ flex: "none" }}><p className="hl" style={{ fontSize: 19 }}>{e.title}</p><p className="cap" style={{ marginTop: 4 }}>날짜를 고치면 학부모님 화면에도 바로 바뀌어요.</p></div>
      <EventDays day={day} until={until} setDay={setDay} setUntil={setUntil} />
      {canClose && <label className="row cap"><input type="checkbox" checked={closed} onChange={(v) => { setClosed(v.target.checked); setImpact(false); }} />원이 쉬는 날이에요</label>}
      {impact ? <ClosedDayChange closed={closed} busy={confirm.isPending || wrong || !day || same} onCancel={() => setImpact(false)} onConfirm={save} />
        : <button type="button" className="b1" style={{ flex: "none" }} disabled={!day || wrong || same || confirm.isPending} onClick={() => closed !== !!e.closed || closed ? setImpact(true) : save()}>저장</button>}
      {canRemove && (ask ? (
        <div className="row" style={{ flex: "none", gap: 8 }}>
          <p className="cap f1">학부모님 화면에서 이 일정이 사라져요. 내릴까요?</p>
          <button type="button" className="btn gray sm" onClick={() => setAsk(false)}>아니요</button>
          <button type="button" className="btn sm" style={{ background: "var(--danger-fill)", color: "#fff" }} disabled={confirm.isPending} onClick={() => confirm.mutate({ remove: before.event_id }, { onSuccess: () => onDone("일정을 내렸어요") })}>내리기</button>
        </div>
      ) : <button type="button" className="btn gray" style={{ flex: "none" }} onClick={() => setAsk(true)}>학부모 화면에서 내리기</button>)}
      <EventError error={confirm.error} />
    </Sheet>
  );
}
const DAY_FIELD = { ...FIELD, width: "100%", minWidth: 0 };
function EventDays({ day, until, setDay, setUntil }: { day: string; until: string; setDay: (v: string) => void; setUntil: (v: string) => void }) {
  return (
    <>
      <div className="row" style={{ flex: "none", gap: 8 }}>
        <label className="cap f1" style={{ display: "grid", gap: 4, minWidth: 0 }}>날짜<input type="date" className="field" style={DAY_FIELD} value={day} onChange={(e) => setDay(e.target.value)} /></label>
        <label className="cap f1" style={{ display: "grid", gap: 4, minWidth: 0 }}>끝나는 날 (여러 날이면)<input type="date" className="field" style={DAY_FIELD} min={day} value={until} onChange={(e) => setUntil(e.target.value)} /></label>
      </div>
      {!!until && until < day && <p className="cap" role="alert">끝나는 날이 시작하는 날보다 빨라요.</p>}
    </>
  );
}
/** 일정 더하기(12/29 성주: 선생님·원장님 둘 다). 서버가 일정마다 근거 자료를 받아서 학부모가 누르면 그 원문이 열린다. 쉬는 날은 원장님만 */
function AddEvent({ date, canClose, onClose, onAdded }: { date: string; canClose: boolean; onClose: () => void; onAdded: (day: string) => void }) {
  const list = useDocuments();
  const docs = (list.data ?? []).filter((d) => d.status === "active" && d.ingest_status === "succeeded" && d.doc_type !== "menu");
  const confirm = useConfirmEvent();
  const [doc, setDoc] = useState(""), [title, setTitle] = useState(""), [closed, setClosed] = useState(false);
  const [day, setDay] = useState(date), [until, setUntil] = useState("");
  const wrong = !!until && until < day;
  const hidden = docs.some((d) => d.id === doc && d.visibility === "staff"); /* 학부모는 볼 수 있는 자료의 일정만 받는다(core/calendar._sees) */
  const ready = !!doc && !!title.trim() && !!day && !wrong && !confirm.isPending;
  const [impact, setImpact] = useState(false);
  const add = () => ready && confirm.mutate({ add: { document_id: doc, title: title.trim(), date: day, end_date: until && until !== day ? until : null, closed } }, { onSuccess: () => onAdded(day) });
  return (
    <Sheet label="일정 더하기" onClose={onClose} dirty={!!title.trim()}>
      <div style={{ flex: "none" }}><p className="hl" style={{ fontSize: 19 }}>일정 더하기</p><p className="cap" style={{ marginTop: 4 }}>{hidden ? "선생님만 보는 자료라 이 일정은 학부모님께 보이지 않아요." : "더하면 바로 확정돼서 학부모님께도 보여요."}</p></div>
      <input className="field" style={FIELD} aria-label="일정 이름" maxLength={100} placeholder="일정 이름 (예: 눈썰매 체험)" value={title} onChange={(e) => setTitle(e.target.value)} />
      <EventDays day={day} until={until} setDay={setDay} setUntil={setUntil} />
      <select className="field" style={{ ...FIELD, flex: "none", width: "100%" }} aria-label="일정이 나온 자료" value={doc} onChange={(e) => { setDoc(e.target.value); setClosed(false); }}>
        <option value="">일정이 나온 자료를 골라 주세요</option>
        {docs.map((d) => <option key={d.id} value={d.id}>{docTitle(d)}</option>)}
      </select>
      <p className="cap">{list.isSuccess && !docs.length ? "올린 자료가 없어요. 가정통신문을 먼저 올려 주세요." : hidden ? "학부모님께도 알리려면 학부모님이 볼 수 있는 자료를 골라 주세요." : "학부모님이 일정을 누르면 이 자료가 열려요."}</p>
      {canClose && docs.some((d) => d.id === doc && !d.classroom_ids?.length) && <label className="row cap" style={{ gap: 6 }}><input type="checkbox" checked={closed} onChange={(e) => setClosed(e.target.checked)} />원이 쉬는 날(휴원·방학)이에요</label>}
      <button type="button" className="b1" style={{ flex: "none" }} disabled={!ready} onClick={() => closed ? setImpact(true) : add()}>{confirm.isPending ? "더하는 중" : "일정 더하기"}</button>
      {impact && <ClosedDayChange closed={closed} busy={!ready} onCancel={() => setImpact(false)} onConfirm={add} />}
      <EventError error={confirm.error} />
    </Sheet>
  );
}
