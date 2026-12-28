import { LoadFail, LoadFailLine, Fail, OnState } from "./OnState";
import { useToast } from "@/components/Toast";
import { dayWord, mdText, range } from "./when";
import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router";
import { useSession } from "@/app/session";
import { canSetClosedDay } from "@/domain/calendar";
import { Back, Chev, Pill } from "./Icons";
import { useQuery } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
import { DOC_TYPE_LABEL, useDocuments } from "@/api/documents";
import { isDeletable, KIND_LABEL, REASON_LABEL, statusOf, useDeleteMemory, useMemories, useRuleDecision, useSavedAnswerStatus, type Memory } from "@/api/memory";
import { RELATION_LABEL, useDecideJoinRequest, useJoinRequests } from "@/api/account";
import { calendarQuery, useConfirmEvent, BUSY_LABEL, kstDate, kstDay, kstHm, useBusyBlocks, useCreateBusyBlock, useDeleteBusyBlock, useNotificationSettings, useSaveNotificationSettings, type BusyKind } from "@/api/staff";
import { usePushOpen } from "@/app/usePushOpen";
import { useNotifications, useReadNotification, type Notification } from "@/api/notifications";
import { TYPE_LABEL } from "@/api/requests";
import { failedPhotoPath } from "@/features/notes/photos/photoDate";
import DocUploadSheet from "./DocUploadSheet";
import { ALLERGY_RE, dayLong, dayShort, Face, MealImg, thisWeek, useAllergyNames, useClassId, useKids, useMealPhotos, useWeekMenu } from "./media";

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
/* 주 단위 고르기(지난주·이번주·다음주). 식단표·가정통신문이 같은 모양을 쓴다(12/21 성주: 정렬이 확실히 보이게) */
const addDays = (iso: string, n: number) => new Date(Date.parse(`${iso}T00:00:00Z`) + n * 86400_000).toISOString().slice(0, 10);
function WeekTabs({ items, value, onPick }: { items: { k: string; label: string; sub?: string }[]; value: string; onPick: (k: string) => void }) {
  return (
    <div role="tablist" aria-label="기간" style={{ display: "grid", gridTemplateColumns: `repeat(${items.length}, 1fr)`, gap: 4, padding: 4, borderRadius: 14, background: "transparent", boxShadow: "inset 0 0 0 1px var(--line)" }}>
      {items.map((t) => (
        <button key={t.k} type="button" role="tab" aria-selected={value === t.k} onClick={() => onPick(t.k)}
          style={{ padding: "7px 0", borderRadius: 10, background: value === t.k ? "var(--card)" : "transparent", boxShadow: value === t.k ? "var(--shadow)" : "none", color: "var(--ink)", display: "flex", flexDirection: "column", alignItems: "center", gap: 1 }}>
          <span style={{ fontSize: 14, fontWeight: 700 }}>{t.label}</span>
          {t.sub && <span className="num" style={{ fontSize: 11, color: "var(--ink2)" }}>{t.sub}</span>}
        </button>
      ))}
    </div>
  );
}
const Row = ({ t, m, to, right }: { t: React.ReactNode; m?: React.ReactNode; to?: string; right?: React.ReactNode }) => {
  const inner = (<><div className="f1"><p className="t">{t}</p>{m && <p className="m num">{m}</p>}</div>{right}{to && <span className="chev"><Chev /></span>}</>);
  return to ? <Link to={to} className="li">{inner}</Link> : <div className="li">{inner}</div>;
};

/* ── 식단표 (기존 ClassPage). 식단표 파일 목록은 가정통신문 화면으로(12/21) ── */
/**
 * 식단표 · 원 자료. 12/18 성주: 식단은 항상 사진과 함께, 아이엠스쿨 급식 카드처럼 날짜를 골라 보는 모양.
 * 데이터는 팀 API 그대로: 식단 글 = 식단표 자료(API 29) 표, 사진 = 급식 참고 사진(API 76·77), 알레르기 번호 = 식단 안내 자료
 */
export function MealsV2() {
  const { today, from: mon } = thisWeek();
  const [wk, setWk] = useState("0");
  const from = addDays(mon, Number(wk) * 7), to = addDays(from, 4);
  const menu = useWeekMenu(from, to);
  const photos = useMealPhotos(from, to);
  const allergy = useAllergyNames();
  const [pick, setPick] = useState<string | null>(null);
  const weeks = [["-1", "지난주"], ["0", "이번 주"], ["1", "다음 주"]].map(([k, label]) => ({ k, label, sub: range(addDays(mon, Number(k) * 7), addDays(mon, Number(k) * 7 + 4)) }));
  const day = menu.data.find((m) => m.date === (pick ?? today)) ?? menu.data.find((m) => m.date > today) ?? menu.data[0];
  const photo = day && photos.data?.find((p) => p.meal_date === day.date);
  const dishes = day ? day.lunch.split(/,\s*/).map((d) => ({ name: d.replace(ALLERGY_RE, "").trim(), nums: d.match(ALLERGY_RE) ?? [] })) : [];
  const nums = [...new Set([...dishes.flatMap((d) => d.nums), ...(`${day?.morning ?? ""} ${day?.snack ?? ""}`.match(ALLERGY_RE) ?? [])])].sort();
  return (
    <>
      <Head title="식단표" />
      <main className="main">
        <WeekTabs items={weeks} value={wk} onPick={(k) => { setWk(k); setPick(null); }} />
        {menu.isError && <LoadFailLine text="최신 식단을 모두 불러오지 못했어요" onRetry={() => void menu.refetch()} />}
        {menu.data.length > 0 && (
          <div role="tablist" aria-label="요일" style={{ display: "grid", gridTemplateColumns: `repeat(${menu.data.length}, 1fr)`, gap: 6 }}>
            {menu.data.map((m) => {
              const on = m.date === day?.date;
              return (
                <button key={m.date} type="button" role="tab" aria-selected={on} onClick={() => setPick(m.date)}
                  style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 2, padding: "8px 0", borderRadius: 14, background: on ? "var(--ink)" : "var(--card)", color: on ? "var(--page)" : "var(--ink)", boxShadow: on ? "none" : "var(--shadow)" }}>
                  <span style={{ fontSize: 12, opacity: on ? 0.8 : 0.6 }}>{dayShort(m.date).slice(0, 1)}{m.date === today ? " · 오늘" : ""}</span>
                  <span className="num" style={{ fontSize: 17, fontWeight: 700 }}>{Number(m.date.slice(8))}</span>
                </button>
              );
            })}
          </div>
        )}
        {day ? (
          <section className="card" style={{ padding: 0, overflow: "hidden", gap: 0 }}>
            <div style={{ padding: 16, display: "flex", flexDirection: "column", gap: 12 }}>
              {photo && <div style={{ position: "relative", alignSelf: "flex-start", maxWidth: "100%" }}>
                <MealImg photo={photo} alt={`${dayShort(day.date)} 점심 참고 사진`} className="pic" style={{}} />
                <span className="chip" style={{ position: "absolute", left: 8, bottom: 8, background: "rgba(255,255,255,.92)" }}>참고 사진</span>
              </div>}
              <div className="sh"><h2>{day.date === today ? "오늘 점심" : `${dayLong(day.date).replace(/^\d+월 /, "")} 점심`}</h2></div>
              <ul style={{ display: "flex", flexDirection: "column", gap: 8, margin: 0, padding: 0, listStyle: "none" }}>
                {dishes.map((d) => (
                  <li key={d.name} style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 15 }}>
                    <span style={{ fontWeight: 600 }}>{d.name}</span>
                    {d.nums.map((n) => <span key={n} className="num" style={{ fontSize: 12, color: "var(--ink2)" }}>{n}</span>)}
                  </li>
                ))}
              </ul>
              {day.morning && <div className="row" style={{ gap: 10 }}><span className="cap" style={{ width: 52 }}>오전 간식</span><span style={{ fontWeight: 600 }}>{day.morning.replace(ALLERGY_RE, "")}</span></div>}
              <div className="row" style={{ gap: 10, paddingTop: 10, borderTop: ".5px solid var(--sep)", fontSize: 15 }}><span className="cap" style={{ width: 52 }}>오후 간식</span><span style={{ fontWeight: 600 }}>{day.snack.replace(ALLERGY_RE, "")}</span></div>
              {nums.length > 0 && (
                <div className="chips" aria-label="알레르기 표시">
                  {nums.map((n) => <span key={n} className="chip">{n} {allergy[n] ?? ""}</span>)}
                </div>
              )}
            </div>
          </section>
        ) : (
          !menu.isLoading && !menu.isError && <p className="cap">{wk === "0" ? "등록된 식단표가 없어요" : `${weeks.find((w) => w.k === wk)?.label} 식단표가 없어요`}</p>
        )}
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

function CalendarDateComparison({ event, items, selected, canOpen }: { event: CalItem; items: CalItem[]; selected: string; canOpen: boolean }) {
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
                {/* 자료 원문 화면은 선생님 쪽에만 있다. 원장님께는 자료 이름만 보인다 */}
                {[...sources.values()].map((source) => !canOpen ? <p key={source.document_id} className="t" style={{ fontSize: 14, minHeight: 36, paddingTop: 9 }}>{source.document_title}</p> : (
                  <Link key={source.document_id} to={`/teacher/class/${source.document_id}`} state={{ calendarDate: selected }}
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
  const firstDate = suppliedDate && /^\d{4}-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])$/.test(suppliedDate) ? suppliedDate : today;
  const [ym, setYm] = useState({ y: Number(firstDate.slice(0, 4)), m: Number(firstDate.slice(5, 7)) - 1 });
  const [sel, setSel] = useState(firstDate);
  const from = iso(ym.y, ym.m, 1), to = iso(ym.y, ym.m + 1, 0);
  const q = useQuery(calendarQuery(from, to));
  const items: CalItem[] = q.data?.items ?? [];
  const closedDays = new Set(q.data?.closed_days ?? []);
  const confirm = useConfirmEvent();
  const on = (d: string) => items.filter((e) => e.date === d || (e.end_date && e.date <= d && d <= e.end_date));
  const lead = new Date(`${from}T00:00:00Z`).getUTCDay();
  const days = Number(to.slice(8));
  const cells = [...Array(lead).fill(null), ...Array.from({ length: days }, (_, i) => iso(ym.y, ym.m, i + 1))];
  const move = (n: number) => { const d = new Date(Date.UTC(ym.y, ym.m + n, 1)); setYm({ y: d.getUTCFullYear(), m: d.getUTCMonth() }); setSel(d.toISOString().slice(0, 10)); };
  const picked = on(sel);
  const comparisons = new Map(items.filter((event) => event.conflict)
    .map((event) => [JSON.stringify([calendarName(event), comparisonDates(event)]), event]));
  return (
    <>
      <Head title="원 일정" sub="확인한 일정만 보호자에게 보여요." back={role === "director" ? "현황" : "전체"} to={home} />
      <main className="main">
        {comparisons.size > 0 && (
          <Group title="먼저 확인할 일정">
            <div className="col" style={{ gap: 10 }}>
              {[...comparisons].map(([key, event]) => <CalendarDateComparison key={key} event={event} items={items} selected={sel} canOpen={role === "teacher"} />)}
            </div>
          </Group>
        )}
        <section className="card">
          <div className="row" style={{ justifyContent: "space-between" }}>
            <button type="button" className="ib44" aria-label="이전 달" onClick={() => move(-1)} style={{ transform: "scaleX(-1)" }}><Chev /></button>
            <h2 className="num" style={{ fontFamily: "var(--disp)", fontSize: 18 }}>{ym.y}년 {ym.m + 1}월</h2>
            <button type="button" className="ib44" aria-label="다음 달" onClick={() => move(1)}><Chev /></button>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(7, 1fr)", rowGap: 4, textAlign: "center" }}>
            {["일", "월", "화", "수", "목", "금", "토"].map((w, i) => <span key={w} className="cap" style={{ paddingBottom: 4, color: i === 0 ? "var(--danger)" : undefined }}>{w}</span>)}
            {cells.map((d, i) => {
              if (!d) return <span key={`e${i}`} />;
              const has = on(d).length > 0, warn = items.some((e) => e.conflict && e.date === d), isSel = d === sel, isToday = d === today;
              return (
                <button key={d} type="button" onClick={() => setSel(d)} aria-label={`${dayLong(d)}${has ? `, 일정 ${on(d).length}개` : ""}${warn ? ", 날짜 다름" : ""}`} aria-pressed={isSel}
                  style={{ height: 44, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", gap: 3 }}>
                  <span className="num" style={{ width: 30, height: 30, borderRadius: 15, display: "grid", placeItems: "center", fontSize: 15, fontWeight: isSel || isToday ? 700 : 500,
                    background: isSel ? "var(--ink)" : "transparent", color: isSel ? "var(--page)" : isToday ? "var(--blue)" : i % 7 === 0 || closedDays.has(d) ? "var(--danger)" : "var(--ink)" }}>{Number(d.slice(8))}</span>
                  <span style={{ width: 5, height: 5, borderRadius: 3, background: warn ? "var(--lav)" : has ? "var(--blue-fill)" : "transparent" }} />
                </button>
              );
            })}
          </div>
        </section>
        {/* 12/21 성주: 달 전체 목록은 빼고, 고른 날짜의 일정만 보여 준다 */}
        <Group title={`${dayLong(sel)}${sel === today ? " · 오늘" : ""}`}>
          {picked.length > 0 ? (
            <section className="card flush"><div className="list">
              {picked.map((e) => (
                <div key={e.date + e.title + e.document_title} className="li" style={{ alignItems: "flex-start" }}>
                  <div className="f1">
                    <p className="t" style={{ fontSize: 15, fontWeight: 600 }}>
                      {e.title}{e.end_date && <span className="cap num"> · {range(e.date, e.end_date)}</span>}
                    </p>
                    <p className="m" style={{ fontSize: 13, color: "var(--ink2)" }}>
                      {[e.location, ...(e.sources ?? [e]).map((source) => source.document_title)].filter(Boolean).join(" · ")}
                    </p>
                  </div>
                  {e.conflict && <span className="chip" style={{ background: "var(--lav-tint)", color: "var(--lav)" }}>날짜 다름</span>}
                  {/* 12/24 원 일정 하나로: 확인한 일정만 보호자에게 간다. 후보는 '확인'(쉬는 날이면 '쉬는 날'), 확인한 것은 '취소' */}
                  {e.confirmed ? (
                    <div className="row" style={{ gap: 6 }}>
                      <span className="chip">{e.closed ? "쉬는 날" : "확인함"}</span>
                      {/* 선생님이 방학·휴원을 보통 일정으로 확인했으면 원장님이 취소하지 않고 바로 바꿔요 */}
                      {!e.closed && canClose && (
                        <button type="button" className="btn gray sm" disabled={confirm.isPending}
                          onClick={() => confirm.mutate({ add: { document_id: e.document_id, title: e.title, date: e.date, end_date: e.end_date, closed: true } })}>쉬는 날로</button>
                      )}
                      {(!e.closed || canClose) && <button type="button" className="btn gray sm" disabled={confirm.isPending} onClick={() => e.event_id && confirm.mutate({ remove: e.event_id })}>취소</button>}
                    </div>
                  ) : (
                    <div className="row" style={{ gap: 6 }}>
                      {(canClose ? [false, true] : [false]).map((closed) => (
                        <button key={String(closed)} type="button" className="btn gray sm" disabled={confirm.isPending}
                          onClick={() => confirm.mutate({ add: { document_id: e.document_id, title: e.title, date: e.date, end_date: e.end_date, closed } })}>
                          {closed ? "쉬는 날" : "확인"}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div></section>
          ) : (
            !q.isLoading && !q.isError && <p className="cap">일정이 없어요</p>
          )}
          <EventError error={confirm.error} />
        </Group>
        <AddEvent date={sel} canClose={canClose} />
        {!canClose && <p className="cap">쉬는 날(휴원·방학)은 원장님이 정하고 취소해요.</p>}
        {!q.isLoading && !q.isError && items.length === 0 && role === "teacher" && <Link to="/teacher/notices" className="cap" style={{ color: "var(--blue)", fontWeight: 700 }}>가정통신문 올리기 ›</Link>}
        {q.isError && <LoadFail title="일정을 불러오지 못했어요" onRetry={() => void q.refetch()} />}
      </main>
    </>
  );
}

/** 자료에 날짜 줄이 없어 후보로 안 뽑힌 행사(줄글 통신문)를, 고른 날에 자료를 골라 직접 확인해 더한다 */
const EventError = ({ error }: { error: Error | null }) => error && (
  <Fail>{(error instanceof ApiError && error.message) || "일정을 저장하지 못했어요. 다시 눌러 주세요."}</Fail>
);
const FIELD = { height: 46, padding: "0 12px", borderRadius: 12, font: "inherit" } as const;
function AddEvent({ date, canClose }: { date: string; canClose: boolean }) {
  const docs = (useDocuments().data ?? []).filter((d) => d.status === "active" && d.ingest_status === "succeeded");
  const confirm = useConfirmEvent();
  const [doc, setDoc] = useState(""), [title, setTitle] = useState(""), [closed, setClosed] = useState(false);
  const ready = !!doc && !!title.trim() && !confirm.isPending;
  const add = () => ready && confirm.mutate({ add: { document_id: doc, title: title.trim(), date, end_date: null, closed: canClose && closed } }, { onSuccess: () => setTitle("") });
  return (
    <Group title={`${dayLong(date)}에 일정 더하기`}>
      <section className="card" style={{ gap: 8 }}>
        <select className="field" style={FIELD} aria-label="일정이 나온 자료" value={doc} onChange={(e) => setDoc(e.target.value)}>
          <option value="">일정이 나온 자료를 골라 주세요</option>
          {docs.map((d) => <option key={d.id} value={d.id}>{d.title}</option>)}
        </select>
        <input className="field" style={FIELD} aria-label="일정 이름" maxLength={100} placeholder="예: 눈썰매 체험" value={title} onChange={(e) => setTitle(e.target.value)} />
        {canClose && <label className="row cap" style={{ gap: 6 }}><input type="checkbox" checked={closed} onChange={(e) => setClosed(e.target.checked)} />원이 쉬는 날(휴원·방학)이에요</label>}
        <button type="button" className={`btn${ready ? "" : " gray"}`} disabled={!ready} onClick={add}>확인하고 더하기</button>
        <EventError error={confirm.error} />
      </section>
    </Group>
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
   목록 = 자료 목록 API(GET documents), 올리기 = 팀 자료 올리기 시트(POST documents, 날짜가 다르면 게시 보류) ── */
const DOC_ORDER = ["notice", "schedule", "menu", "policy"] as const;
export function NoticesV2() {
  const { user } = useSession();
  const docs = useDocuments(true);
  const [up, setUp] = useState(false);
  const toast = useToast();
  const [more, setMore] = useState<string[]>([]);
  const [kind, setKind] = useState("all");
  const { from: mon } = thisWeek();
  const SPANS = [["next", "앞으로 적용"], ["this", `이번 주 (${range(mon, addDays(mon, 6))})`], ["last", `지난주 (${range(addDays(mon, -7), addDays(mon, -1))})`], ["older", "그 전"]] as const;
  const spanOf = (d: string) => (d > addDays(mon, 6) ? "next" : d >= mon ? "this" : d >= addDays(mon, -7) ? "last" : "older");
  const list = (docs.data ?? []).filter((d) => (DOC_ORDER as readonly string[]).includes(d.doc_type) && (d.status === "active" || d.status === "conflict_pending"))
    .sort((a, b) => b.effective_from.localeCompare(a.effective_from));
  const held = list.filter((d) => d.status === "conflict_pending");
  const shown = list.filter((d) => d.status === "active" && (kind === "all" || d.doc_type === kind));
  const from = (d: { effective_from: string }) => `${dayLong(d.effective_from).replace(/ \S+요일$/, "")}부터`;
  return (
    <>
      <Head title="가정통신문" right={<button type="button" className="btn sm" onClick={() => setUp(true)}>자료 올리기</button>} />
      <main className="main">
        {held.length > 0 && (
          <Group title="게시 보류">
            <section className="card flush"><div className="list">
              {held.map((d) => <Row key={d.id} t={d.title} m={`${DOC_TYPE_LABEL[d.doc_type]} · ${from(d)}`} to={`/teacher/class/${d.id}?from=notices`} />)}
            </div></section>
          </Group>
        )}
        <WeekTabs items={[{ k: "all", label: "전체" }, ...DOC_ORDER.map((t) => ({ k: t, label: DOC_TYPE_LABEL[t] }))]} value={kind} onPick={setKind} />
        {/* 12/21 성주: 언제 자료인지 바로 보이게 적용 시작일 기준 최신순, 이번 주·지난주·그 전으로 나눔 */}
        {SPANS.map(([key, label]) => {
          const rows = shown.filter((d) => spanOf(d.effective_from) === key);
          const open = more.includes(key) || key !== "older";
          return rows.length ? (
            <Group key={key} title={label}>
              <section className="card flush"><div className="list">
                {(open ? rows : rows.slice(0, 3)).map((d) => <Row key={d.id} t={d.title} m={`${kind === "all" ? `${DOC_TYPE_LABEL[d.doc_type]} · ` : ""}${from(d)}`} to={`/teacher/class/${d.id}?from=notices`} />)}
                {!open && rows.length > 3 && <button type="button" className="li" style={{ justifyContent: "center", color: "var(--blue)", fontWeight: 700, fontSize: 14 }} onClick={() => setMore((v) => [...v, key])}>{rows.length - 3}개 더 보기</button>}
              </div></section>
            </Group>
          ) : null;
        })}
        {docs.isSuccess && list.length > 0 && shown.length === 0 && <p className="cap">{DOC_TYPE_LABEL[kind]} 자료가 없어요</p>}
        {docs.isSuccess && list.length === 0 && <p className="cap">올린 자료가 없어요</p>}
        {docs.isError && <LoadFail title="자료를 불러오지 못했어요" onRetry={() => void docs.refetch()} />}
      </main>
      {up && <DocUploadSheet classroomId={user?.classroom_ids[0]} onClose={() => setUp(false)} onDone={(m) => { setUp(false); toast({ kind: "ok", title: m }); }} />}
    </>
  );
}
