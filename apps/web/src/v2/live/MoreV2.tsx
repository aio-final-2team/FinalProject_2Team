import { LoadFail, LoadFailLine, Fail, OnState } from "./OnState";
import { useToast } from "@/components/Toast";
import { EventRow, MonthCal, ScheduleList, useSchedule } from "../MonthCal";
import { DaySlide, DayTabs, MealList, MenuDocs, useWeekDays, WeekTabs } from "../WeekPlan";
import { dayWord, mdText, range } from "./when";
import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { useSession } from "@/app/session";
import { canSetClosedDay } from "@/domain/calendar";
import { Back, Chev, Pill } from "./Icons";
import { useQuery } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { DOC_TYPE_LABEL, useDocuments } from "@/api/documents";
import { BEFORE_FIRST, docSpans } from "@/domain/docSpans";
import { docKind, docTitle } from "@/domain/docTitle";
import { isDeletable, KIND_LABEL, REASON_LABEL, statusOf, useDeleteMemory, useMemories, useRuleDecision, useSavedAnswerStatus, type Memory } from "@/api/memory";
import { RELATION_LABEL, useDecideJoinRequest, useJoinRequests } from "@/api/account";
import { calendarQuery, useConfirmEvent, BUSY_LABEL, kstDate, kstDay, kstHm, useBusyBlocks, useCreateBusyBlock, useDeleteBusyBlock, useNotificationSettings, useSaveNotificationSettings, type BusyKind } from "@/api/staff";
import { usePushOpen } from "@/app/usePushOpen";
import { useNotifications, useReadNotification, type Notification } from "@/api/notifications";
import { TYPE_LABEL } from "@/api/requests";
import { failedPhotoPath } from "@/features/notes/photos/photoDate";
import DocUploadSheet from "./DocUploadSheet";
import { Sheet } from "./ThreadActions";
import { AGENT } from "@/domain/agentNames";
import { AiLine, dayLong, dayShort, Face, MealImg, thisWeek, useClassId, useKids, useMealPhotos, useWeekMenu } from "./media";

/**
 * 캔버스 v2에 시안이 없던 '전체' 안 화면들(12/18 성주 "없는 내용은 만들어줘").
 * 생김새는 v2 부품(카드·목록 줄·칩·아래 버튼 막대), 기능·문구는 기존 화면(features/…) 것을 그대로 쓴다.
 * 12/22 데이터는 모두 팀 API(목데이터·예시 값 없음).
 */

function Head({ title, sub, back = "전체", to = "/teacher/all", right }: { title: string; sub?: string; back?: string; to?: string; right?: React.ReactNode }) {
  return (
    <header className="hd">
      <div className="f1"><Link to={to} className="back"><Back />{back}</Link><h1>{title}</h1>{sub && <p className="sub num">{sub}</p>}</div>
      {right && <div className="acts" style={{ paddingTop: 32 }}>{right}</div>}
    </header>
  );
}
function Group({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      <p className="cap" style={{ fontWeight: 700, margin: "4px 2px 8px" }}>{title}</p>
      {children}
    </section>
  );
}
/* 주 단위 고르기는 학부모 화면과 같은 부품(WeekPlan) */
const addDays = (iso: string, n: number) => new Date(Date.parse(`${iso}T00:00:00Z`) + n * 86400_000).toISOString().slice(0, 10);
const Row = ({ t, m, to, right }: { t: React.ReactNode; m?: React.ReactNode; to?: string; right?: React.ReactNode }) => {
  const inner = (<><div className="f1"><p className="t">{t}</p>{m && <p className="m num">{m}</p>}</div>{right}{to && <span className="chev"><Chev /></span>}</>);
  return to ? <Link to={to} className="li">{inner}</Link> : <div className="li">{inner}</div>;
};

/* ── 식단표 (기존 ClassPage). 식단표 파일 목록은 가정통신문 화면으로(12/21) ── */
export function MealsV2() {
  const classId = useClassId();
  const { today, from: mon } = thisWeek();
  const [wk, setWk] = useState("0");
  const from = addDays(mon, Number(wk) * 7), to = addDays(from, 4);
  const menu = useWeekMenu(from, to);
  const photos = useMealPhotos(from, to);
  const [pick, setPick] = useState<string | null>(null);
  const weeks = [["-1", "지난주"], ["0", "이번 주"], ["1", "다음 주"]].map(([k, label]) => ({ k, label, sub: range(addDays(mon, Number(k) * 7), addDays(mon, Number(k) * 7 + 4)) }));
  const days = useWeekDays(from);
  const on = pick ?? (menu.data.find((m) => m.date >= today) ?? menu.data[0])?.date ?? from;
  const day = menu.data.find((m) => m.date === on);
  const closed = days.find((d) => d.date === on)?.closed;
  const photo = day && photos.data?.find((p) => p.meal_date === day.date);
  return (
    <>
      <Head title="식단표" />
      <main className="main">
        <WeekTabs items={weeks} value={wk} onPick={(k) => { setWk(k); setPick(null); }} />
        {menu.isError && <LoadFailLine text="최신 식단을 모두 불러오지 못했어요" onRetry={() => void menu.refetch()} />}
        {!menu.isLoading && !menu.isError && <DayTabs days={days} value={on} today={today} onPick={setPick} />}
        {day ? (
          <DaySlide day={on}><section className="card" style={{ padding: 0, overflow: "hidden", gap: 0 }}>
            <div style={{ padding: 16, display: "flex", flexDirection: "column", gap: 12 }}>
              {photo && <div style={{ position: "relative", alignSelf: "flex-start", maxWidth: "100%" }}>
                <MealImg photo={photo} alt={`${dayShort(day.date)} 점심 참고 사진`} className="pic" style={{}} />
                <span className="chip" style={{ position: "absolute", left: 8, bottom: 8, background: "rgba(255,255,255,.92)" }}>참고 사진</span>
              </div>}
              <h2 className="hl dp">{day.date === today ? "오늘 식단" : dayLong(day.date)}</h2>
              <MealList meals={day.meals} unknown="풀이 확인 중" />
              {day.missing.length > 0 && <p className="m" role="status">{day.missing.join(" · ")} · 식단을 읽지 못했어요. 원 자료를 확인해 주세요.</p>}
            </div>
          </section></DaySlide>
        ) : (
          !menu.isLoading && !menu.isError && (
            <DaySlide day={on}><section className="card">
              <h2 className="hl dp">{on === today ? "오늘 식단" : dayLong(on)}</h2>
              {closed ? <><p className="wp-off">{closed}</p><p className="cap">원이 쉬는 날이라 식단이 없어요.</p></> : <p className="cap">등록된 식단표가 없어요.</p>}
            </section></DaySlide>
          )
        )}
        {/* 사람이 원문과 맞춰 보기 전인 식단만(#815). 끼니마다 붙이지 않고 한 줄로(12/29 성주) */}
        {day?.meals.some((m) => m.status === "pending") && <AiLine who={AGENT.schedule}>식단표를 읽고 옮긴 식단이에요. 아래 원문과 맞춰 볼 수 있어요.</AiLine>}
        <MenuDocs classroom={classId} to={(id) => `/teacher/class/${id}`} />
      </main>
    </>
  );
}

/* ── 원 일정: 달력(아이엠스쿨 학사일정처럼 일정 있는 날만 점) + 고른 날 목록. 데이터는 원 일정 API(63) ── */
type CalSource = { document_id: string; document_title: string; location: string };
type CalItem = CalSource & { date: string; end_date: string | null; title: string; conflict?: boolean; conflict_dates?: string[]; sources?: CalSource[]; confirmed?: boolean; event_id?: string | null; closed?: boolean };
const iso = (y: number, m: number, d: number) => new Date(Date.UTC(y, m, d)).toISOString().slice(0, 10);
const calendarName = (item: CalItem) => item.title.replace(/\s+/g, "");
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
            .filter((item) => item.date === date && calendarName(item) === calendarName(event))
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
  const s = useSchedule(today, suppliedDate && /^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/.test(suppliedDate) ? suppliedDate : null);
  const sel = s.sel ?? today;
  const q = s.monthQ;
  const items: CalItem[] = s.items;
  const confirm = useConfirmEvent();
  const toast = useToast();
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<CalItem | null>(null);
  const docs = useDocuments();
  /* 원 전체 일정은 원장님이, 우리 반 자료의 일정은 선생님도 날짜를 고친다. 서버는 쉬는 날만 막아서 화면에서 가린다 */
  const canEdit = (e: CalItem) => !!e.event_id && (canClose || (!e.closed && !!docs.data?.find((d) => d.id === e.document_id)?.classroom_ids?.length));
  const comparisons = new Map(items.filter((event) => event.conflict)
    .map((event) => [JSON.stringify([calendarName(event), comparisonDates(event)]), event]));
  return (
    <>
      <Head title="원 일정" sub="올린 자료의 날짜를 모았어요. 확정한 일정만 학부모님께 보여요." back={role === "director" ? "현황" : "전체"} to={home} right={<button type="button" className="btn sm" onClick={() => setAdding(true)}>일정 더하기</button>} />
      <main className="main">
        {comparisons.size > 0 && (
          <Group title="먼저 확인할 일정">
            <div className="col" style={{ gap: 10 }}>
              {[...comparisons].map(([key, event]) => <CalendarDateComparison key={key} event={event} items={items} selected={sel} role={role} />)}
            </div>
          </Group>
        )}
        <MonthCal s={s} />
        <ScheduleList s={s} fail={<LoadFail title="일정을 불러오지 못했어요" onRetry={() => void s.q.refetch()} />}
          rows={s.rows.map((e) => ({ e, node: (
                <EventRow key={e.date + e.title + e.document_id} e={e} today={today} note={[...new Set([e.location, ...(e.sources ?? [e]).map((source) => source.document_title)])].filter(Boolean).join(", ")} warn={e.conflict ? "자료마다 날짜가 달라요." : undefined}>
                  {/* 12/24 원 일정 하나로: 확정한 일정만 보호자에게 간다. 후보는 '확정하기'(쉬는 날이면 '쉬는 날로 확정'), 확정한 것은 '수정하기'(12/29 성주: 학부모 화면에서 내리는 것은 원장님만). 날짜는 AI가 아니라 서버 규칙(extract_facts)이 찾아서 에이전트 이름을 쓰지 않는다 */}
                  {e.confirmed ? (
                    <div className="row" style={{ gap: 6 }}>
                      <span className="chip">{e.closed ? "쉬는 날" : "확정"}</span>
                      {/* 선생님이 방학·휴원을 보통 일정으로 확인했으면 원장님이 취소하지 않고 바로 바꿔요 */}
                      {!e.closed && canClose && (
                        <button type="button" className="btn gray sm" disabled={confirm.isPending}
                          onClick={() => confirm.mutate({ add: { document_id: e.document_id, title: e.title, date: e.date, end_date: e.end_date, closed: true } })}>쉬는 날로</button>
                      )}
                      {canEdit(e) && <button type="button" className="btn gray sm" onClick={() => setEditing(e)}>수정하기</button>}
                    </div>
                  ) : (
                    <div className="row" style={{ gap: 6 }}>
                      {(canClose ? [false, true] : [false]).map((closed) => (
                        <button key={String(closed)} type="button" className="btn gray sm" disabled={confirm.isPending}
                          onClick={() => confirm.mutate({ add: { document_id: e.document_id, title: e.title, date: e.date, end_date: e.end_date, closed } })}>
                          {closed ? "쉬는 날로 확정" : "확정하기"}
                        </button>
                      ))}
                    </div>
                  )}
                </EventRow>
          ) }))} />
        <EventError error={confirm.error} />
        {!canClose && <p className="cap">원 전체 일정을 고치거나 내리는 일과 쉬는 날(휴원·방학)은 원장님이 정해요.</p>}
        {editing && <EditEvent event={editing} canRemove={canClose} onClose={() => setEditing(null)} onDone={(m, d) => { setEditing(null); if (d) s.show(d); toast({ kind: "ok", title: m }); }} />}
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
function EditEvent({ event: e, canRemove, onClose, onDone }: { event: CalItem; canRemove: boolean; onClose: () => void; onDone: (message: string, day?: string) => void }) {
  const confirm = useConfirmEvent();
  const [day, setDay] = useState(e.date), [until, setUntil] = useState(e.end_date ?? ""), [ask, setAsk] = useState(false);
  const end = until && until !== day ? until : null;
  const wrong = !!until && until < day, same = day === e.date && end === (e.end_date ?? null);
  const before = { event_id: e.event_id!, date: e.date, end_date: e.end_date, closed: !!e.closed };
  const save = () => confirm.mutate({ add: { document_id: e.document_id, title: e.title, date: day, end_date: end, closed: !!e.closed, replaces: before } }, { onSuccess: () => onDone("일정을 고쳤어요", day) });
  return (
    <Sheet label="일정 수정하기" onClose={onClose} dirty={!same}>
      <div style={{ flex: "none" }}><p className="hl" style={{ fontSize: 19 }}>{e.title}</p><p className="cap" style={{ marginTop: 4 }}>날짜를 고치면 학부모님 화면에도 바로 바뀌어요.</p></div>
      <EventDays day={day} until={until} setDay={setDay} setUntil={setUntil} />
      <button type="button" className="b1" style={{ flex: "none" }} disabled={!day || wrong || same || confirm.isPending} onClick={save}>저장</button>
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
  const add = () => ready && confirm.mutate({ add: { document_id: doc, title: title.trim(), date: day, end_date: until && until !== day ? until : null, closed } }, { onSuccess: () => onAdded(day) });
  return (
    <Sheet label="일정 더하기" onClose={onClose} dirty={!!title.trim()}>
      <div style={{ flex: "none" }}><p className="hl" style={{ fontSize: 19 }}>일정 더하기</p><p className="cap" style={{ marginTop: 4 }}>{hidden ? "선생님만 보는 자료라 이 일정은 학부모님께 보이지 않아요." : "더하면 바로 확정돼서 학부모님께도 보여요."}</p></div>
      <input className="field" style={FIELD} aria-label="일정 이름" maxLength={100} placeholder="일정 이름 (예: 눈썰매 체험)" value={title} onChange={(e) => setTitle(e.target.value)} />
      <EventDays day={day} until={until} setDay={setDay} setUntil={setUntil} />
      <select className="field" style={{ ...FIELD, flex: "none", width: "100%" }} aria-label="일정이 나온 자료" value={doc} onChange={(e) => setDoc(e.target.value)}>
        <option value="">일정이 나온 자료를 골라 주세요</option>
        {docs.map((d) => <option key={d.id} value={d.id}>{docTitle(d)}</option>)}
      </select>
      <p className="cap">{list.isSuccess && !docs.length ? "올린 자료가 없어요. 가정통신문을 먼저 올려 주세요." : hidden ? "학부모님께도 알리려면 학부모님이 볼 수 있는 자료를 골라 주세요." : "학부모님이 일정을 누르면 이 자료가 열려요."}</p>
      {canClose && <label className="row cap" style={{ gap: 6 }}><input type="checkbox" checked={closed} onChange={(e) => setClosed(e.target.checked)} />원이 쉬는 날(휴원·방학)이에요</label>}
      <button type="button" className="b1" style={{ flex: "none" }} disabled={!ready} onClick={add}>{confirm.isPending ? "더하는 중" : "일정 더하기"}</button>
      <EventError error={confirm.error} />
    </Sheet>
  );
}

/* ── 보호자 동의 현황 (API: 반 동의 현황). 하이클래스 응답 현황처럼 맨 위 막대 하나 + 미동의 먼저 ── */
type ChildConsent = { child_id: string; display_name: string; guardians_total: number; guardians_complete: number; complete: boolean };
export function ConsentsV2() {
  const cls = useClassId();
  const q = useQuery({ queryKey: ["class-consents", cls], queryFn: () => api<{ items: ChildConsent[] }>(`/api/v1/classrooms/${cls}/consents`).then((r) => r.items) });
  const kids = useKids();
  const [only, setOnly] = useState(false);
  const rows = [...(q.data ?? [])].sort((a, b) => Number(a.complete) - Number(b.complete));
  const done = rows.filter((r) => r.complete).length;
  const shown = only ? rows.filter((r) => !r.complete) : rows;
  const photo = (id: string) => kids.data?.find((k) => k.id === id)?.profile_photo;
  return (
    <>
      <Head title="보호자 동의 현황" sub="우리 반" />
      <main className="main">
        {rows.length > 0 && (
          <section className="card">
            <div className="row" style={{ alignItems: "baseline", gap: 6 }}><b className="num" style={{ fontSize: 26, letterSpacing: "-.02em" }}>{done}</b><span className="cap" style={{ fontSize: 14 }}>/ {rows.length}명 동의 완료</span></div>
            <div style={{ height: 8, borderRadius: 4, background: "var(--tint)", overflow: "hidden" }}><div style={{ width: `${(done / rows.length) * 100}%`, height: "100%", background: "var(--ok)", borderRadius: 4 }} /></div>
            <p className="cap">{rows.length - done > 0 ? `${rows.length - done}명은 보호자 동의가 아직 다 오지 않았어요.` : "모든 보호자가 동의했어요"}</p>
          </section>
        )}
        {q.isSuccess && !rows.length && <OnState title="반에 등록된 아이가 없어요" />}
        {rows.length > 0 && <>
        <div className="chips"><button type="button" className={`pill${only ? "" : " on"}`} onClick={() => setOnly(false)}>전체 {rows.length}</button><button type="button" className={`pill${only ? " on" : ""}`} onClick={() => setOnly(true)}>미동의 {rows.length - done}</button></div>
        <section className="card flush"><div className="list">
          {shown.map((r) => (
            <div key={r.child_id} className="li">
              <Face name={r.display_name} photo={photo(r.child_id)} />
              <div className="f1"><p className="t">{r.display_name}</p><p className="m num">보호자 {r.guardians_total}명 중 {r.guardians_complete}명 동의</p></div>
              <span className={`chip${r.complete ? " ok" : ""}`}>{r.complete ? "동의 완료" : "동의 전"}</span>
            </div>
          ))}
        </div></section>
        </>}
        {q.isError && <LoadFail title="동의 현황을 불러오지 못했어요" onRetry={() => void q.refetch()} />}
      </main>
    </>
  );
}

/* ── 내 AI 기억 = 말투 기억 (기존 MemoryPage). GET /memories, 지우기 DELETE /memories/{id} ── */
/* 서버의 title은 승인한 답만 질문이고 나머지는 묶음 이름("말투"·"선호")이라, 기억한 말은 content예요.
   보호자 이유 글이 없는 거절은 content가 코드 글이라 위의 이유 이름만 보여요 */
const memoryText = (i: Memory) => (i.kind === "saved_answer" ? i.title ?? i.content : i.content === `거절 이유: ${i.reason_code}` ? "" : i.content);
export function MemoryV2() {
  const q = useMemories();
  const del = useDeleteMemory();
  const savedAnswer = useSavedAnswerStatus();
  const rule = useRuleDecision();
  const toast = useToast();
  const [fail, setFail] = useState({ at: "", text: "" }); /* 어느 단추에서 안 됐는지 */
  const no = (at: string, text: string) => () => setFail({ at, text: `${text} 다시 눌러 주세요.` });
  const ok = (title: string) => () => { setFail({ at: "", text: "" }); toast({ kind: "ok", title }); };
  const items = (q.data ?? []).filter((m) => m.confirm_status !== "discarded"); /* 기억하지 않기로 한 것은 보이지 않는다 */
  const kinds = [...new Set(items.map((i) => KIND_LABEL[i.kind] ?? "기억"))];
  return (
    <>
      <Head title="내 AI 기억" sub="아이 이름은 가려서 저장돼요" />
      <main className="main">
        {q.isError && <LoadFail title="기억을 불러오지 못했어요" onRetry={() => void q.refetch()} />}
        {q.isSuccess && items.length === 0 && <p className="cap">아직 기억한 내용이 없어요</p>}
        {kinds.map((k) => (
          <Group key={k} title={`${k} ${items.filter((i) => (KIND_LABEL[i.kind] ?? "기억") === k).length}`}>
            <section className="card flush"><div className="list">
              {items.filter((i) => (KIND_LABEL[i.kind] ?? "기억") === k).map((i) => (
                <div key={String(i.id)} className="li" style={{ flexWrap: "wrap" }}>
                  <div className="f1">{i.reason_code && <p className="cap" style={{ color: "var(--lav)", fontWeight: 700 }}>{REASON_LABEL[i.reason_code] ?? ""}</p>}{memoryText(i) && <p className="t" style={{ fontWeight: 500, fontSize: 15 }}>{memoryText(i)}</p>}<p className="m num">{mdText(i.created_at)}{i.kind === "saved_answer" && statusOf(i) ? ` · ${statusOf(i) === "off" ? "꺼짐" : "쓰는 중"}` : i.kind === "rule" && statusOf(i) ? ` · ${statusOf(i) === "active" ? "켜짐" : "꺼짐"}` : ""}</p></div>
                  {i.kind === "saved_answer" && (
                    <button type="button" className="btn gray sm" disabled={savedAnswer.isPending} onClick={() => { const next = statusOf(i) === "off" ? "active" : "off"; savedAnswer.mutate({ id: String(i.id), status: next }, { onSuccess: ok(next === "off" ? "껐어요" : "켰어요"), onError: no(String(i.id), "바꾸지 못했어요.") }); }}>{statusOf(i) === "off" ? "켜기" : "끄기"}</button>
                  )}
                  {i.kind === "rule" && statusOf(i) === "active" && (
                    <button type="button" className="btn gray sm" disabled={rule.isPending} onClick={() => rule.mutate({ ruleId: String(i.id), decision: "off" }, { onSuccess: ok("규칙을 껐어요"), onError: no(String(i.id), "규칙을 끄지 못했어요.") })}>끄기</button>
                  )}
                  {isDeletable(i) && <button type="button" className="btn gray sm" disabled={del.isPending} onClick={() => del.mutate(i.id as number, { onSuccess: ok("기억을 지웠어요"), onError: no(String(i.id), "지우지 못했어요.") })}>지우기</button>}
                  {fail.at === String(i.id) && <Fail>{fail.text}</Fail>}
                </div>
              ))}
            </div></section>
          </Group>
        ))}
        {items.length > 0 && <p className="cap">지우면 AI가 참고하지 않아요.</p>}
      </main>
    </>
  );
}

/* ── 초대 · 가입 승인 = 보호자 연결 요청 (기존 JoinRequestsPage). GET /join-requests, approve·reject ── */
export function JoinV2() {
  const q = useJoinRequests();
  const decide = useDecideJoinRequest();
  const toast = useToast();
  const [fail, setFail] = useState({ at: "", text: "" }); /* 어느 단추에서 안 됐는지 */
  const no = (at: string, text: string) => () => setFail({ at, text: `${text} 다시 눌러 주세요.` });
  const ok = (title: string) => () => { setFail({ at: "", text: "" }); toast({ kind: "ok", title }); };
  const list = (q.data ?? []).filter((r) => r.status === "pending");
  return (
    <>
      <Head title="보호자 연결 요청" sub="아이 보호자가 맞는지 확인하고 연결해요." />
      <main className="main">
        {q.isError && <LoadFail title="요청을 불러오지 못했어요" onRetry={() => void q.refetch()} />}
        {q.isSuccess && !list.length && <p className="cap">확인할 요청이 없어요.</p>}
        {list.map((r) => (
          <section key={r.id} className="card">
            <div className="row" style={{ gap: 12 }}><span className="av">{r.child_name[0]}</span><div className="f1"><p className="hl">{r.child_name} {RELATION_LABEL[r.relation]} · {r.display_name}</p><p className="fn num">{r.child_name} 보호자로 요청했어요 · {dayWord(r.created_at)} {kstHm(r.created_at)}</p></div></div>
            <div className="row" style={{ gap: 8 }}>
              <button type="button" className="btn gray f1" disabled={decide.isPending} onClick={() => decide.mutate({ id: r.id, approve: false }, { onSuccess: ok("연결을 거절했어요"), onError: no(r.id, "처리하지 못했어요.") })}>거절</button>
              <button type="button" className="btn pri f1" disabled={decide.isPending} onClick={() => decide.mutate({ id: r.id, approve: true }, { onSuccess: ok("보호자로 연결했어요"), onError: no(r.id, "처리하지 못했어요.") })}>연결하기</button>
            </div>
            {fail.at === r.id && <Fail>{fail.text}</Fail>}
          </section>
        ))}
      </main>
    </>
  );
}

/* ── 바쁜 시간 (기존 BusyPage). GET·POST·DELETE /staff/busy-blocks, 오늘부터 2주 ── */
const BUSY_KINDS = Object.keys(BUSY_LABEL) as BusyKind[];
export function BusyV2() {
  const today = kstDate();
  const q = useBusyBlocks(today, kstDate(13));
  const add = useCreateBusyBlock();
  const del = useDeleteBusyBlock();
  const [d, setD] = useState(today);
  const [s, setS] = useState("15:00");
  const [e, setE] = useState("16:00");
  const [k, setK] = useState<BusyKind>("meeting");
  const toast = useToast();
  const [fail, setFail] = useState({ at: "", text: "" }); /* 어느 단추에서 안 됐는지 */
  const no = (at: string, text: string) => () => setFail({ at, text: `${text} 다시 눌러 주세요.` });
  const ok = (title: string) => () => { setFail({ at: "", text: "" }); toast({ kind: "ok", title }); };
  const bad = e <= s || !d;
  const list = q.data ?? [];
  const days = [...new Set(list.map((b) => kstDay(b.start_at)))].sort();
  return (
    <>
      <Head title="바쁜 시간" sub="상담을 받을 수 없는 시간" />
      <main className="main">
        <section className="card">
          <div className="sh"><h2>바쁜 시간 등록</h2></div>
          <label><span className="cap">날짜</span><input type="date" className="field" style={{ width: "100%", marginTop: 4 }} min={today} value={d} onChange={(x) => setD(x.target.value)} /></label>
          <div className="row" style={{ gap: 8 }}>
            <label className="f1"><span className="cap">시작</span><input type="time" className="field" style={{ width: "100%", marginTop: 4 }} value={s} onChange={(x) => setS(x.target.value)} /></label>
            <label className="f1"><span className="cap">끝</span><input type="time" className="field" style={{ width: "100%", marginTop: 4 }} value={e} onChange={(x) => setE(x.target.value)} /></label>
          </div>
          <div className="chips">{BUSY_KINDS.map((x) => <button key={x} type="button" className={`pill${x === k ? " on" : ""}`} onClick={() => setK(x)}>{BUSY_LABEL[x]}</button>)}</div>
          {e <= s && <p className="cap" style={{ color: "var(--danger)" }}>끝나는 시간이 시작 시간보다 늦어야 해요</p>}
          <button type="button" className={`b1${bad || add.isPending ? " off" : ""}`} disabled={bad || add.isPending} onClick={() => add.mutate({ date: d, start: s, end: e, kind: k }, { onSuccess: ok("바쁜 시간을 등록했어요"), onError: no("add", "등록하지 못했어요.") })}>등록</button>
          {fail.at === "add" && <Fail>{fail.text}</Fail>}
        </section>
        {q.isError && <LoadFail title="바쁜 시간을 불러오지 못했어요" onRetry={() => void q.refetch()} />}
        {days.map((day) => (
          <Group key={day} title={dayLong(day)}>
            <section className="card flush"><div className="list">
              {list.filter((b) => kstDay(b.start_at) === day).sort((a, b) => a.start_at.localeCompare(b.start_at)).map((b) => (
                <div key={b.id} className="li" style={{ flexWrap: "wrap" }}><div className="f1"><p className="t num">{kstHm(b.start_at)} ~ {kstHm(b.end_at)}</p><p className="m">{BUSY_LABEL[b.kind]}</p></div><button type="button" className="btn gray sm" disabled={del.isPending} aria-label={`${kstHm(b.start_at)} 바쁜 시간 지우기`} onClick={() => del.mutate(b.id, { onSuccess: ok("바쁜 시간을 지웠어요"), onError: no(String(b.id), "지우지 못했어요.") })}>지우기</button>{fail.at === String(b.id) && <Fail>{fail.text}</Fail>}</div>
              ))}
            </div></section>
          </Group>
        ))}
      </main>
    </>
  );
}

/* ── 알림 (기존 NotificationList). GET /notifications, 열면 읽음 POST /notifications/{id}/read. 가는 곳은 팀 알림 화면과 같은 규칙 ── */
export function notificationPath(n: Notification) {
  if (n.kind === "class_photo_failed") return failedPhotoPath(n);
  if (n.kind === "care_requested" || n.kind === "cancelled" || n.kind === "care_handled") return "/teacher/care"; /* care_handled: 원장님이 처리한 요청도 돌봄 화면에서 본다 */
  /* 상담 취소는 받은함이 아니라 그 상담 화면으로(서버가 취소 사유와 다시 잡기 상태를 거기서 준다) */
  if (n.kind === "consultation_cancelled" && n.request_id) return `/teacher/consults/${n.request_id}`;
  /* 12/22 성주: 상담 종료 임박·늦어짐은 받은함이 아니라 상담 화면으로 */
  if ((n.kind === "consultation_ending" || n.kind === "consultation_delayed" || n.kind === "consultation_starting") && n.request_id) return `/teacher/consults/${n.request_id}`;
  if (n.subject_type === "daily_note") return "/teacher/notes/past";
  if (n.subject_type === "card" && n.subject_id) return `/teacher/inbox/${n.subject_id}`;
  return "/teacher/inbox";
}
/** 알림 아이콘은 눌러서 갈 화면에 맞춘다 */
const nic = (d: React.ReactNode) => <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{d}</svg>;
const noteIcon = (to: string) => to.startsWith("/teacher/care") ? <Pill />
  : to.startsWith("/teacher/consults") ? nic(<><rect width="18" height="18" x="3" y="4" rx="2" /><path d="M16 2v4M8 2v4M3 10h18" /></>)
  : to.startsWith("/teacher/photos") ? nic(<><rect width="18" height="18" x="3" y="3" rx="2" /><circle cx="9" cy="9" r="2" /><path d="m21 15-3.09-3.09a2 2 0 0 0-2.82 0L6 21" /></>)
  : to.startsWith("/teacher/notes") ? nic(<><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><path d="M14 2v6h6M8 13h8M8 17h5" /></>)
  : nic(<path d="M7.9 20A9 9 0 1 0 4 16.1L2 22Z" />);
/* 12/24 QA: "새 카드가 왔어요"만 줄줄이 떠서 무슨 일인지 몰랐다. 어느 아이·무슨 종류·보호자 글 첫 줄을 같이 보인다(폰 푸시 글은 그대로 고정) */
const about = (n: Notification) => {
  const shown = `${n.title} ${n.body ?? ""}`;
  return [n.child_name && !shown.includes(n.child_name) && n.child_name, n.request_type && TYPE_LABEL[n.request_type], n.request_title && `“${n.request_title}”`].filter(Boolean).join(" · ");
};
export function NotificationsV2() {
  const q = useNotifications();
  const read = useReadNotification();
  const nav = useNavigate();
  const items = q.data?.items ?? [];
  const unread = items.filter((i) => !i.read_at).length;
  const days = [...new Set(items.map((i) => kstDay(i.deliver_after)))].sort().reverse();
  const open = (n: Notification) => {
    if (!n.read_at) read.mutate(n.id);
    nav(notificationPath(n));
  };
  usePushOpen(q, open);
  return (
    <>
      <Head title="알림" sub={q.isSuccess ? (unread ? `${unread}개 안 읽음` : items.length ? "모두 읽었어요" : undefined) : undefined} back="홈" to="/teacher/home" right={<Link to="/teacher/notify-settings" className="txtbtn" style={{ color: "var(--blue)", fontWeight: 600, fontSize: 14 }}>알림 미루는 시간</Link>} />
      <main className="main">
        {q.isError && <LoadFail title="알림을 불러오지 못했어요" onRetry={() => void q.refetch()} />}
        {q.isSuccess && !items.length && <OnState title="아직 받은 알림이 없어요" />}
        {/* 날짜별로 묶고, 안 읽은 것은 굵은 제목과 오른쪽 파란 점으로(12/25 두 화면 통일) */}
        {days.map((d) => (
          <Group key={d} title={dayWord(`${d}T00:00:00+09:00`)}>
            <section className="card rlist">
              {items.filter((i) => kstDay(i.deliver_after) === d).map((i) => (
                  <button key={i.id} type="button" className="rrow" onClick={() => open(i)}>
                    <span className="nic">{noteIcon(notificationPath(i))}</span>
                    <span className="rmain"><b className={`wrap${i.read_at ? " light" : ""}`}>{i.title}</b><span className="rst wrap num">{[about(i), kstHm(i.deliver_after), i.body].filter(Boolean).join(" · ")}</span></span>
                    {!i.read_at && <span className="ndot" role="img" aria-label="안 읽음" />}
                  </button>
              ))}
            </section>
          </Group>
        ))}
        <p className="cap">퇴근 뒤에는 아이 안전 알림만 바로 와요.</p>
      </main>
    </>
  );
}

/* ── 알림 미루는 시간 (기존 NotifySettingsPage). GET·PATCH /me/notification-settings ── */
export function NotifySettingsV2() {
  const q = useNotificationSettings();
  const save = useSaveNotificationSettings();
  const [s, setS] = useState("");
  const [e, setE] = useState("");
  useEffect(() => { if (q.data) { setS(q.data.quiet_start ?? ""); setE(q.data.quiet_end ?? ""); } }, [q.data]);
  const toast = useToast();
  const [fail, setFail] = useState({ at: "", text: "" }); /* 어느 단추에서 안 됐는지 */
  const no = (at: string, text: string) => () => setFail({ at, text: `${text} 다시 눌러 주세요.` });
  const ok = (title: string) => () => { setFail({ at: "", text: "" }); toast({ kind: "ok", title }); };
  const same = s !== "" && s === e;
  const half = (s === "") !== (e === "");
  return (
    <>
      <Head title="알림 미루는 시간" back="알림" to="/teacher/notifications" />
      <main className="main">
        <section className="card">
          <div className="sh"><h2>이 시간에는 알림을 미뤄요</h2></div>
          <div className="row" style={{ gap: 8 }}>
            <label className="f1"><span className="cap">시작</span><input type="time" className="field" style={{ width: "100%", marginTop: 4 }} value={s} onChange={(x) => setS(x.target.value)} /></label>
            <label className="f1"><span className="cap">끝</span><input type="time" className="field" style={{ width: "100%", marginTop: 4 }} value={e} onChange={(x) => setE(x.target.value)} /></label>
          </div>
          <p className="cap">{same ? "시작과 끝이 같을 수 없어요" : half ? "시작과 끝을 모두 정해 주세요" : "이 시간 알림은 끝날 때 한 번에 와요. 아이 안전 알림은 바로 와요."}</p>
          <div className="row" style={{ gap: 8 }}>
            <button type="button" className="btn gray f1" onClick={() => { setS(""); setE(""); }}>비우기</button>
            <button type="button" className="btn pri f1" disabled={same || half || save.isPending} onClick={() => save.mutate({ quiet_start: s || null, quiet_end: e || null }, { onSuccess: ok("저장했어요"), onError: no("save", "저장하지 못했어요.") })}>저장</button>
          </div>
          {fail.at === "save" && <Fail>{fail.text}</Fail>}
        </section>
      </main>
    </>
  );
}

/* ── 알림 설정 · 내 정보 (기존 AccountPage 중 선생님에게 필요한 것) ── */
export function MeV2() {
  const { user } = useSession();
  const quiet = useNotificationSettings().data;
  return (
    <>
      <Head title="내 정보" />
      <main className="main">
        <section className="card">
          <div className="row" style={{ gap: 12 }}><span className="av" style={{ width: 48, height: 48, fontSize: 18 }}>{(user?.display_name ?? "선생님")[0]}</span><div className="f1"><p className="hl">{user?.display_name ?? "선생님"}</p><p className="fn">선생님</p></div></div>
        </section>
        <section className="card flush"><div className="list">
          <Row t="알림 미루는 시간" m={quiet?.quiet_start && quiet.quiet_end ? `${quiet.quiet_start} ~ ${quiet.quiet_end} · 아이 안전 알림은 바로 와요` : "정한 시간이 없어요"} to="/teacher/notify-settings" />
          <Row t="계정 관리" m="소속 · 카카오 연결 · 탈퇴" to="/account" />
        </div></section>
      </main>
    </>
  );
}

/* ── 가정통신문: 원 자료를 올리는 단 한 곳(12/21 성주). 원 일정·식단표는 여기 올린 자료에서 채워지고 보기만 한다.
   목록 = 자료 목록 API(GET documents), 올리기 = 팀 자료 올리기 시트(POST documents, 다른 자료와 다르게 적힌 곳은 올린 뒤 고른다) ── */
const DOC_ORDER = ["notice", "schedule", "menu", "policy"] as const;
export function NoticesV2() {
  const { user, role } = useSession();
  const director = role === "director"; /* 원장님은 현황의 '올린 자료'에서 온다. 목록과 원문은 선생님과 같은 화면 */
  const docs = useDocuments(true);
  const [up, setUp] = useState(false);
  const toast = useToast();
  const [more, setMore] = useState(false);
  const [kind, setKind] = useState("all");
  /* 선생님은 식단표 파일을 식단표 화면의 '식단표 원문'에서 본다(12/29 성주: 두 곳에 나오지 않게). 원장님은 식단표 화면이 없어 여기 그대로 */
  const kinds = DOC_ORDER.filter((t) => director || t !== "menu");
  const active = (docs.data ?? []).filter((d) => (DOC_ORDER as readonly string[]).includes(d.doc_type) && d.status === "active");
  /* 다르게 적힌 자료는 식단표라도 맨 위에서 알리고, 아래 묶음에는 다시 넣지 않는다 */
  const asking = active.filter((d) => d.open_conflicts);
  const list = active.filter((d) => !d.open_conflicts && (kinds as readonly string[]).includes(d.doc_type));
  const shown = list.filter((d) => kind === "all" || d.doc_type === kind);
  return (
    <>
      <Head title={director ? "올린 자료" : "가정통신문"} {...(director && { back: "현황", to: "/director/overview" })} right={<button type="button" className="btn sm" onClick={() => setUp(true)}>자료 올리기</button>} />
      <main className="main">
        {asking.length > 0 && (
          <Group title="다른 자료와 다르게 적힌 자료">
            <section className="card flush"><div className="list">
              {asking.map((d) => <Row key={d.id} t={docTitle(d)} m={docKind(d)} to={`/${role}/class/${d.id}?from=notices`} />)}
            </div></section>
          </Group>
        )}
        <WeekTabs items={[{ k: "all", label: "전체" }, ...kinds.map((t) => ({ k: t, label: DOC_TYPE_LABEL[t] }))]} value={kind} onPick={setKind} />
        {/* 12/29 성주: 이번 주 → 다음 주 → 이전. 학부모 화면과 같은 묶음 */}
        {docSpans(shown, thisWeek().today).map(({ key, label, rows }) => {
          const open = more || key !== "before" || rows.length <= BEFORE_FIRST;
          return (
            <Group key={key} title={label}>
              <section className="card flush"><div className="list">
                {(open ? rows : rows.slice(0, BEFORE_FIRST)).map((d) => <Row key={d.id} t={docTitle(d)} m={docKind(d)} to={`/${role}/class/${d.id}?from=notices`} />)}
                {!open && <button type="button" className="li" style={{ justifyContent: "center", color: "var(--blue)", fontWeight: 700, fontSize: 14 }} onClick={() => setMore(true)}>{rows.length - BEFORE_FIRST}개 더 보기</button>}
              </div></section>
            </Group>
          );
        })}
        {docs.isSuccess && active.length > 0 && shown.length === 0 && (kind !== "all" || !asking.length) && <p className="cap">{DOC_TYPE_LABEL[kind]} 자료가 없어요</p>}
        {docs.isSuccess && active.length === 0 && <p className="cap">올린 자료가 없어요</p>}
        {docs.isError && <LoadFail title="자료를 불러오지 못했어요" onRetry={() => void docs.refetch()} />}
      </main>
      {up && <DocUploadSheet classroomId={user?.classroom_ids[0]} onClose={() => setUp(false)} onDone={(m) => { setUp(false); toast({ kind: "ok", title: !director && m.startsWith(DOC_TYPE_LABEL.menu) ? `${m}. 식단표 화면에서 볼 수 있어요.` : m }); }} />}
    </>
  );
}
