import { ClosedDayChange } from "@/components/ClosedDayChange";
import { notificationPath as targetPath } from "@/domain/notificationTarget";
import { inUse, isHoursRule, splitMemories, whyIdle } from "@/domain/memoryUse";
import { LoadFail, LoadFailLine, Fail, OnState } from "./OnState";
import { useToast } from "@/components/Toast";
import { EventRow, MonthCal, ScheduleList, useSchedule } from "../MonthCal";
import { DaySlide, DayTabs, MealList, MenuDocs, useWeekDays, WeekTabs } from "../WeekPlan";
import { dayWord, mdText, range } from "./when";
import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { useSession } from "@/app/session";
import { calendarDate, calendarConflicts, canSetClosedDay } from "@/domain/calendar";
import { Back, Chev, Pill } from "./Icons";
import { useQuery } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { DOC_TYPE_LABEL, useDocuments } from "@/api/documents";
import { BEFORE_FIRST, docSpans } from "@/domain/docSpans";
import { docKind, docTitle } from "@/domain/docTitle";
import { isDeletable, KIND_LABEL, REASON_LABEL, statusOf, useDeleteMemory, useMemories, useSavedAnswerStatus, type Memory } from "@/api/memory";
import { RELATION_LABEL, useDecideJoinRequest, useJoinRequests } from "@/api/account";
import { useConfirmEvent, kstDay, kstHm, useNotificationSettings, useSaveNotificationSettings, type CalendarItem, type EventIn } from "@/api/staff";
import { usePushOpen } from "@/app/usePushOpen";
import { useNotifications, useReadNotification, type Notification } from "@/api/notifications";
import { TYPE_LABEL } from "@/api/requests";
import { failedPhotoPath } from "@/features/notes/photos/photoDate";
import DocUploadSheet from "./DocUploadSheet";
import { RuleSwitch, Switch } from "./Switch";
import { Sheet } from "./ThreadActions";
import { AGENT } from "@/domain/agentNames";
import { AiLine, dayLong, dayShort, Face, MealImg, thisWeek, useClassId, useKids, useMealPhotos, useWeekMenu } from "./media";

/**
 * 캔버스 v2에 시안이 없던 '전체' 안 화면들(12/18 성주 "없는 내용은 만들어줘").
 * 생김새는 v2 부품(카드·목록 줄·칩·아래 버튼 막대), 기능·문구는 기존 화면(features/…) 것을 그대로 쓴다.
 * 12/22 데이터는 모두 팀 API(목데이터·예시 값 없음).
 */

export function Head({ title, sub, back = "전체", to = "/teacher/all", right }: { title: string; sub?: string; back?: string; to?: string; right?: React.ReactNode }) {
  return (
    <header className="hd">
      <div className="f1"><Link to={to} className="back"><Back />{back}</Link><h1>{title}</h1>{sub && <p className="sub num">{sub}</p>}</div>
      {right && <div className="acts" style={{ paddingTop: 32 }}>{right}</div>}
    </header>
  );
}
export function Group({ title, children }: { title: string; children: React.ReactNode }) {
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
  const canEdit = (e: CalItem) => !!e.event_id && (canClose || (!e.closed && !!docs.data?.find((d) => d.id === e.document_id)?.classroom_ids?.length));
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
                      {!e.closed && canClose && docs.data?.some((d) => d.id === e.document_id && !d.classroom_ids?.length) && (
                        <button type="button" className="btn gray sm" disabled={confirm.isPending}
                          onClick={() => apply({ document_id: e.document_id, title: e.title, date: e.date, end_date: e.end_date, closed: true })}>쉬는 날로</button>
                      )}
                      {canEdit(e) && <button type="button" className="btn gray sm" onClick={() => setEditing(e)}>수정하기</button>}
                    </div>
                  ) : e.closed && !canClose ? <span className="cap">쉬는 날은 원장님이 정해요.</span> : (
                    <div className="row" style={{ gap: 6 }}>
                      {(canClose && docs.data?.some((d) => d.id === e.document_id && !d.classroom_ids?.length) ? [false, true] : [false]).map((closed) => (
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
        {editing && <EditEvent event={editing} canClose={canClose && !!docs.data?.some((d) => d.id === editing.document_id && !d.classroom_ids?.length)} canRemove={canClose} onClose={() => setEditing(null)} onDone={(m, d) => { setEditing(null); if (d) s.show(d); toast({ kind: "ok", title: m }); }} />}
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
            <p className="cap">{rows.length - done > 0 ? `${rows.length - done}명은 보호자 동의가 아직 다 오지 않았어요.` : "모든 아이가 보호자 동의를 받았어요. 보호자가 두 분이면 한 분만 동의해도 돼요."}</p>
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

/* ── 내 AI 기억. GET /memories, 지우기 DELETE /memories/{id}. 12/29 성주: AI가 알아서 배우고 쓰는 것이라 선생님이 할 일은 없다.
   그래서 '지금 쓰는 기억'만 먼저 어디에 쓰는지와 함께 보이고, 아직 쓰지 않는 것은 접어 둔다. 틀린 것을 지우거나 끄는 곳 ── */
/* 서버의 title은 승인한 답만 질문이고 나머지는 묶음 이름("말투"·"선호")이라, 기억한 말은 content예요.
   보호자 이유 글이 없는 거절은 content가 코드 글이라 위의 이유 이름만 보여요 */
const memoryText = (i: Memory) => (i.kind === "saved_answer" ? i.title ?? i.content : i.structured.reason_generated === true ? "" : i.content);
const MEMORY_FIRST = 5;
function MemoryRows({ items, idle }: { items: Memory[]; idle?: boolean }) {
  const del = useDeleteMemory();
  const savedAnswer = useSavedAnswerStatus();
  const toast = useToast();
  const [all, setAll] = useState(false);
  const [fail, setFail] = useState({ at: "", text: "" }); /* 어느 단추에서 안 됐는지 */
  const no = (at: string, text: string) => () => setFail({ at, text: `${text} 다시 눌러 주세요.` });
  const ok = (title: string) => () => { setFail({ at: "", text: "" }); toast({ kind: "ok", title }); };
  return (
    <section className="card flush"><div className="list">
      {(all ? items : items.slice(0, MEMORY_FIRST)).map((i) => (
        <div key={String(i.id)} className="li" style={{ flexWrap: "wrap" }}>
          <div className="f1">
            {(idle || i.reason_code) && <p className="cap" style={{ fontWeight: 700 }}>{[idle && (KIND_LABEL[i.kind] ?? "기억"), i.reason_code && REASON_LABEL[i.reason_code]].filter(Boolean).join(": ")}</p>}
            {memoryText(i) && <p className="t" style={{ fontWeight: 500, fontSize: 15 }}>{memoryText(i)}</p>}
            {i.kind === "saved_answer" && i.title && <p className="cap" style={{ marginTop: 2, whiteSpace: "pre-line" }}>{i.content}</p>}
            <p className="m num">{mdText(i.created_at)}{idle && whyIdle(i) ? `, ${whyIdle(i)}` : ""}</p>
          </div>
          {i.kind === "saved_answer" && statusOf(i) !== "invalidated" && (
            <Switch on={inUse(i)} label={`${memoryText(i)} 답 쓰기`} disabled={savedAnswer.isPending} onChange={() => { const next = inUse(i) ? "off" : "active"; savedAnswer.mutate({ id: String(i.id), status: next }, { onSuccess: ok(next === "off" ? "껐어요" : "켰어요"), onError: no(String(i.id), "바꾸지 못했어요.") }); }} />
          )}
          {i.kind === "rule" && (inUse(i) || statusOf(i) === "off") && (
            isHoursRule(i) ? <Link to="/teacher/busy" className="btn gray sm">설정</Link> : <RuleSwitch m={i} label={`${memoryText(i)} 규칙 쓰기`} />
          )}
          {isDeletable(i) && <button type="button" className="btn gray sm" disabled={del.isPending} onClick={() => del.mutate(i.id as number, { onSuccess: ok("기억을 지웠어요"), onError: no(String(i.id), "지우지 못했어요.") })}>지우기</button>}
          {fail.at === String(i.id) && <Fail>{fail.text}</Fail>}
        </div>
      ))}
      {!all && items.length > MEMORY_FIRST && <button type="button" className="li" style={{ width: "100%", justifyContent: "center", color: "var(--blue-ink)", fontWeight: 700, fontSize: 14 }} onClick={() => setAll(true)}>{items.length - MEMORY_FIRST}개 더 보기</button>}
    </div></section>
  );
}
export function MemoryV2() {
  const q = useMemories();
  const [open, setOpen] = useState(false);
  const { used, idle } = splitMemories(q.data ?? []);
  return (
    <>
      <Head title="내 AI 기억" sub="아이 이름은 가려서 저장돼요" />
      <main className="main">
        {q.isError && <LoadFail title="기억을 불러오지 못했어요" onRetry={() => void q.refetch()} />}
        {q.isSuccess && <AiLine>답장을 고치거나 거절하면 AI가 알아서 배워요. 따로 하실 일은 없고, 맞지 않는 기억만 끄거나 지워 주세요.</AiLine>}
        {q.isSuccess && !used.length && <p className="cap">지금 초안에 쓰는 기억이 아직 없어요</p>}
        {used.map((u) => (
          <section key={u.kind} aria-label={KIND_LABEL[u.kind]}>
            <div style={{ margin: "4px 2px 8px" }}>
              <h2 style={{ fontSize: 17, lineHeight: "22px" }}>{KIND_LABEL[u.kind]} <span className="num">{u.items.length}</span></h2>
              <p className="cap" style={{ marginTop: 2, fontSize: 13 }}>{u.line}</p>
            </div>
            <MemoryRows items={u.items} />
          </section>
        ))}
        {idle.length > 0 && (
          <section aria-label="아직 쓰지 않는 기억">
            <button type="button" className="btn gray" style={{ width: "100%" }} aria-expanded={open} onClick={() => setOpen((v) => !v)}>아직 쓰지 않는 기억 {idle.length}개 {open ? "접기" : "보기"}</button>
            {open && <>
              <p className="cap" style={{ margin: "10px 2px 8px", fontSize: 13 }}>초안에 바로 반영하지 않아요. 같은 이유의 거절이 쌓이면 규칙으로 만들지 받은함에서 여쭤봐요.</p>
              <MemoryRows items={idle} idle />
            </>}
          </section>
        )}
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

/* ── 알림 (기존 NotificationList). GET /notifications, 열면 읽음 POST /notifications/{id}/read. 가는 곳은 팀 알림 화면과 같은 규칙 ── */
export function notificationPath(n: Notification) {
  if (n.target) return targetPath(n, "teacher");
  if (n.kind === "class_photo_failed") return failedPhotoPath(n);
  if (n.kind === "care_requested" || n.kind === "cancelled" || n.kind === "care_handled") return "/teacher/care"; /* care_handled: 원장님이 처리한 요청도 돌봄 화면에서 본다 */
  /* 상담 취소는 받은함이 아니라 그 상담 화면으로(서버가 취소 사유와 다시 잡기 상태를 거기서 준다) */
  if (n.kind === "consultation_cancelled" && n.request_id) return `/teacher/consults/${n.request_id}`;
  /* 12/22 성주: 상담 종료 임박·늦어짐은 받은함이 아니라 상담 화면으로 */
  if ((n.kind === "consultation_ending" || n.kind === "consultation_delayed" || n.kind === "consultation_starting") && n.request_id) return `/teacher/consults/${n.request_id}`;
  if (n.kind === "feed_comment" && n.subject_id) return `/teacher/feed?post=${n.subject_id}`;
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
  const [unavailable, setUnavailable] = useState(false);
  const read = useReadNotification();
  const nav = useNavigate();
  const items = q.data?.items ?? [];
  const unread = items.filter((i) => !i.read_at).length;
  const days = [...new Set(items.map((i) => kstDay(i.deliver_after)))].sort().reverse();
  const open = (n: Notification) => {
    if (!n.read_at) read.mutate(n.id);
    const to = notificationPath(n);
    setUnavailable(!to);
    if (to) nav(to);
  };
  usePushOpen(q, open);
  return (
    <>
      <Head title="알림" sub={q.isSuccess ? (unread ? `${unread}개 안 읽음` : items.length ? "모두 읽었어요" : undefined) : undefined} back="홈" to="/teacher/home" right={<Link to="/teacher/notify-settings" className="txtbtn" style={{ color: "var(--blue)", fontWeight: 600, fontSize: 14 }}>알림 미루는 시간</Link>} />
      <main className="main">
        {unavailable && <p role="alert">지워졌거나 지금은 볼 수 없는 내용이에요.</p>}
        {q.isError && <LoadFail title="알림을 불러오지 못했어요" onRetry={() => void q.refetch()} />}
        {q.isSuccess && !items.length && <OnState title="아직 받은 알림이 없어요" />}
        {/* 날짜별로 묶고, 안 읽은 것은 굵은 제목과 오른쪽 파란 점으로(12/25 두 화면 통일) */}
        {days.map((d) => (
          <Group key={d} title={dayWord(`${d}T00:00:00+09:00`)}>
            <section className="card rlist">
              {items.filter((i) => kstDay(i.deliver_after) === d).map((i) => (
                  <button key={i.id} type="button" className="rrow" onClick={() => open(i)}>
                    <span className="nic">{noteIcon(notificationPath(i) ?? "")}</span>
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
        {q.isError && !q.data ? <LoadFail title="정해 둔 시간을 불러오지 못했어요" onRetry={() => void q.refetch()} /> : <section className="card">
          <div className="sh"><h2>이 시간에는 알림을 미뤄요</h2></div>
          <div className="row" style={{ gap: 8 }}>
            <label className="f1"><span className="cap">시작</span><input type="time" className="field" style={{ width: "100%", marginTop: 4 }} value={s} onChange={(x) => setS(x.target.value)} /></label>
            <label className="f1"><span className="cap">끝</span><input type="time" className="field" style={{ width: "100%", marginTop: 4 }} value={e} onChange={(x) => setE(x.target.value)} /></label>
          </div>
          <p className="cap">{same ? "시작과 끝이 같을 수 없어요" : half ? "시작과 끝을 모두 정해 주세요" : "이 시간 알림은 끝날 때 한 번에 와요. 아이 안전 알림은 바로 와요."}</p>
          <div className="row" style={{ gap: 8 }}>
            <button type="button" className="btn gray f1" onClick={() => { setS(""); setE(""); }}>비우기</button>
            <button type="button" className="btn pri f1" disabled={!q.data || same || half || save.isPending} onClick={() => save.mutate({ quiet_start: s || null, quiet_end: e || null }, { onSuccess: ok("저장했어요"), onError: no("save", "저장하지 못했어요.") })}>저장</button>
          </div>
          {fail.at === "save" && <Fail>{fail.text}</Fail>}
        </section>}
      </main>
    </>
  );
}

/* ── 내 정보 (기존 AccountPage 중 선생님에게 필요한 것). 알림 미루는 시간은 홈의 알림에서만 연다(12/29 성주) ── */
export function MeV2() {
  const { user } = useSession();
  return (
    <>
      <Head title="내 정보" />
      <main className="main">
        <section className="card">
          <div className="row" style={{ gap: 12 }}><span className="av" style={{ width: 48, height: 48, fontSize: 18 }}>{(user?.display_name ?? "선생님")[0]}</span><div className="f1"><p className="hl">{user?.display_name ?? "선생님"}</p><p className="fn">선생님</p></div></div>
        </section>
        <section className="card flush"><div className="list">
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
      {up && <DocUploadSheet classroomId={user?.classroom_ids[0]} noClass={!director && !user?.classroom_ids[0]} onClose={() => setUp(false)} onDone={(m) => { setUp(false); toast({ kind: "ok", title: !director && m.startsWith(DOC_TYPE_LABEL.menu) ? `${m}. 식단표 화면에서 볼 수 있어요.` : m }); }} />}
    </>
  );
}
