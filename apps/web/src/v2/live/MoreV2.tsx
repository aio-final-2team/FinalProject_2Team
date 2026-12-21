import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router";
import { useSession } from "@/app/session";
import { Back, Check, Chev } from "./Icons";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useDocuments } from "@/api/documents";
import { AiLine, ALLERGY_RE, dayLong, dayShort, Face, MealImg, thisWeek, useAllergyNames, useClassId, useKids, useMealPhotos, useWeekMenu } from "./media";

/**
 * 캔버스 v2에 시안이 없던 '전체' 안 화면들(12/18 성주 "없는 내용은 만들어줘").
 * 생김새는 v2 부품(카드·목록 줄·칩·아래 버튼 막대), 기능·문구는 기존 화면(features/…) 것을 그대로 쓴다.
 * 내용은 목데이터(별빛반 20명, 캔버스와 같은 이름)이고, 누른 결과는 이 화면 안에서만 바뀐다(서버로 안 보냄).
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
function useToast() {
  const [msg, setMsg] = useState<string | null>(null);
  useEffect(() => {
    if (!msg) return;
    const t = setTimeout(() => setMsg(null), 2200);
    return () => clearTimeout(t);
  }, [msg]);
  return [msg ? <div className="toast" role="status"><Check />{msg}</div> : null, setMsg] as const;
}
const Row = ({ t, m, to, right }: { t: React.ReactNode; m?: React.ReactNode; to?: string; right?: React.ReactNode }) => {
  const inner = (<><div className="f1"><p className="t">{t}</p>{m && <p className="m num">{m}</p>}</div>{right}{to && <span className="chev"><Chev /></span>}</>);
  return to ? <Link to={to} className="li">{inner}</Link> : <div className="li">{inner}</div>;
};

/* ── 식단표 · 원 자료 (기존 ClassPage) ── */
/**
 * 식단표 · 원 자료. 12/18 성주: 식단은 항상 사진과 함께, 아이엠스쿨 급식 카드처럼 날짜를 골라 보는 모양.
 * 데이터는 팀 API 그대로: 식단 글 = 식단표 자료(API 29) 표, 사진 = 급식 참고 사진(API 76·77), 알레르기 번호 = 식단 안내 자료
 */
export function MealsV2() {
  const { today, from, to } = thisWeek();
  const menu = useWeekMenu(from, to);
  const photos = useMealPhotos(from, to);
  const allergy = useAllergyNames();
  const docs = useDocuments();
  const [pick, setPick] = useState<string | null>(null);
  const day = menu.data.find((m) => m.date === (pick ?? today)) ?? menu.data.find((m) => m.date > today) ?? menu.data[0];
  const photo = day && photos.data?.find((p) => p.meal_date === day.date);
  const dishes = day ? day.lunch.split(/,\s*/).map((d) => ({ name: d.replace(ALLERGY_RE, "").trim(), nums: d.match(ALLERGY_RE) ?? [] })) : [];
  const nums = [...new Set([...dishes.flatMap((d) => d.nums), ...(day?.snack.match(ALLERGY_RE) ?? [])])].sort();
  const menuDocs = (docs.data ?? []).filter((d) => d.doc_type === "menu").sort((a, b) => b.effective_from.localeCompare(a.effective_from)).slice(0, 4);
  return (
    <>
      <Head title="식단표 · 원 자료" sub={dayLong(today)} />
      <main className="main">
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
              <div className="row" style={{ gap: 10, paddingTop: 10, borderTop: ".5px solid var(--sep)", fontSize: 15 }}><span className="cap" style={{ width: 52 }}>오후 간식</span><span style={{ fontWeight: 600 }}>{day.snack.replace(ALLERGY_RE, "")}</span></div>
              {nums.length > 0 && (
                <div className="chips" aria-label="알레르기 표시">
                  {nums.map((n) => <span key={n} className="chip">{n} {allergy[n] ?? ""}</span>)}
                </div>
              )}
            </div>
          </section>
        ) : (
          !menu.isLoading && <p className="cap">등록된 식단표가 없어요</p>
        )}
        {menuDocs.length > 0 && (
          <Group title="원 자료">
            <section className="card flush"><div className="list">
              {menuDocs.map((d) => <Row key={d.id} t={d.title} m={`${dayLong(d.effective_from).replace(/ \S+요일$/, "")}부터`} />)}
            </div></section>
          </Group>
        )}
      </main>
    </>
  );
}

/* ── 원 일정: 달력(아이엠스쿨 학사일정처럼 일정 있는 날만 점) + 고른 날 목록. 데이터는 원 일정 API(63) ── */
type CalItem = { date: string; end_date: string | null; title: string; document_title: string; location: string; conflict?: boolean; conflict_dates?: string[]; sources?: { document_title: string }[] };
const iso = (y: number, m: number, d: number) => new Date(Date.UTC(y, m, d)).toISOString().slice(0, 10);
export function CalendarV2() {
  const { today } = thisWeek();
  const [ym, setYm] = useState({ y: Number(today.slice(0, 4)), m: Number(today.slice(5, 7)) - 1 });
  const [sel, setSel] = useState(today);
  const from = iso(ym.y, ym.m, 1), to = iso(ym.y, ym.m + 1, 0);
  const q = useQuery({ queryKey: ["calendar", from, to], queryFn: () => api<{ items: CalItem[] }>(`/api/v1/calendar?from=${from}&to=${to}`).then((r) => r.items) });
  const items = q.data ?? [];
  const on = (d: string) => items.filter((e) => e.date === d || (e.end_date && e.date <= d && d <= e.end_date));
  const lead = new Date(`${from}T00:00:00Z`).getUTCDay();
  const days = Number(to.slice(8));
  const cells = [...Array(lead).fill(null), ...Array.from({ length: days }, (_, i) => iso(ym.y, ym.m, i + 1))];
  const move = (n: number) => { const d = new Date(Date.UTC(ym.y, ym.m + n, 1)); setYm({ y: d.getUTCFullYear(), m: d.getUTCMonth() }); setSel(d.toISOString().slice(0, 10)); };
  const picked = on(sel);
  return (
    <>
      <Head title="원 일정" sub="가정통신문과 월간 일정에서 찾은 날짜" />
      <main className="main">
        <section className="card">
          <div className="row" style={{ justifyContent: "space-between" }}>
            <button type="button" className="ib44" aria-label="이전 달" onClick={() => move(-1)} style={{ transform: "scaleX(-1)" }}><Chev /></button>
            <h2 className="num" style={{ fontFamily: "var(--disp)", fontSize: 18 }}>{ym.y}년 {ym.m + 1}월</h2>
            <button type="button" className="ib44" aria-label="다음 달" onClick={() => move(1)}><Chev /></button>
          </div>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(7, 1fr)", rowGap: 4, textAlign: "center" }}>
            {["일", "월", "화", "수", "목", "금", "토"].map((w, i) => <span key={w} className="cap" style={{ paddingBottom: 4, color: i === 0 ? "#D14343" : undefined }}>{w}</span>)}
            {cells.map((d, i) => {
              if (!d) return <span key={`e${i}`} />;
              const has = on(d).length > 0, warn = on(d).some((e) => e.conflict), isSel = d === sel, isToday = d === today;
              return (
                <button key={d} type="button" onClick={() => setSel(d)} aria-label={`${dayLong(d)}${has ? `, 일정 ${on(d).length}개` : ""}`} aria-pressed={isSel}
                  style={{ height: 44, display: "flex", flexDirection: "column", alignItems: "center", justifyContent: "center", gap: 3 }}>
                  <span className="num" style={{ width: 30, height: 30, borderRadius: 15, display: "grid", placeItems: "center", fontSize: 15, fontWeight: isSel || isToday ? 700 : 500,
                    background: isSel ? "var(--ink)" : "transparent", color: isSel ? "var(--page)" : isToday ? "var(--blue)" : i % 7 === 0 ? "#D14343" : "var(--ink)" }}>{Number(d.slice(8))}</span>
                  <span style={{ width: 5, height: 5, borderRadius: 3, background: warn ? "var(--lav)" : has ? "var(--blue)" : "transparent" }} />
                </button>
              );
            })}
          </div>
        </section>
        <Group title={dayLong(sel)}>
          <section className="card flush"><div className="list">
            {picked.length ? picked.map((e) => (
              <div key={e.date + e.title + e.document_title} style={{ display: "flex", flexDirection: "column", gap: 8, padding: "10px 0", borderTop: ".5px solid var(--sep)" }}>
                <div><p className="t" style={{ fontSize: 15, fontWeight: 600 }}>{e.title}{e.end_date && <span className="cap num"> · {Number(e.date.slice(5, 7))}/{Number(e.date.slice(8))}~{Number(e.end_date.slice(5, 7))}/{Number(e.end_date.slice(8))}</span>}</p><p className="m" style={{ fontSize: 13, color: "var(--ink2)" }}>{[e.location, ...(e.sources ?? [{ document_title: e.document_title }]).map((x) => x.document_title)].filter(Boolean).join(" · ")}</p></div>
                {e.conflict && <AiLine who="스케줄 AI" tone="warn">다른 자료에는 {(e.conflict_dates ?? []).map((x) => `${Number(x.slice(5, 7))}/${Number(x.slice(8))}`).join(", ")}로 적혀 있어요. 원에 확인해 주세요.</AiLine>}
              </div>
            )) : <div className="li"><p className="m">이 날 일정이 없어요</p></div>}
          </div></section>
        </Group>
        {items.length > 0 && (
          <Group title={`${ym.m + 1}월 일정 ${items.length}`}>
            <section className="card flush"><div className="list">
              {items.map((e) => (
                <button key={e.date + e.title} type="button" className="li" style={{ width: "100%", textAlign: "left" }} onClick={() => setSel(e.date)}>
                  <span className="num" style={{ width: 52, flex: "none", whiteSpace: "nowrap", fontWeight: 700, color: e.date === today ? "var(--blue)" : "var(--ink2)" }}>{Number(e.date.slice(5, 7))}/{Number(e.date.slice(8))}</span>
                  <div className="f1"><p className="t">{e.title}</p><p className="m">{e.document_title}</p></div>
                  {e.conflict && <span className="chip" style={{ background: "var(--lav-tint)", color: "var(--lav)" }}>날짜 다름</span>}
                </button>
              ))}
            </div></section>
          </Group>
        )}
        {q.isError && <p className="cap">일정을 불러오지 못했어요</p>}
      </main>
    </>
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
            <div style={{ height: 8, borderRadius: 4, background: "var(--fill2)", overflow: "hidden" }}><div style={{ width: `${(done / rows.length) * 100}%`, height: "100%", background: "var(--ok)", borderRadius: 4 }} /></div>
            <p className="cap">{rows.length - done > 0 ? `${rows.length - done}명은 보호자 동의가 아직 다 오지 않았어요.` : "모든 보호자가 동의했어요"}</p>
          </section>
        )}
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
        {q.isError && <p className="cap">동의 현황을 불러오지 못했어요</p>}
      </main>
    </>
  );
}

/* ── 내 AI 기억 = 말투 기억 (기존 MemoryPage) ── */
export function MemoryV2() {
  const [items, setItems] = useState([
    { id: 1, k: "말투", t: "보호자께는 '~해 주세요'보다 '~해 주시면 좋겠어요'로 써요.", d: "12월 9일" },
    { id: 2, k: "말투", t: "아이 이름 뒤에는 '이가/가'를 붙여 불러요. (○○이가)", d: "12월 8일" },
    { id: 3, k: "거절한 이유", t: "체육 수업 요일을 목요일로 적은 초안을 고쳤어요.", d: "12월 5일", r: "사실이 달라요" },
    { id: 4, k: "돌봄 메모", t: "○○는 견과류 알레르기가 있어요.", d: "12월 1일" },
  ]);
  const [toast, say] = useToast();
  const kinds = [...new Set(items.map((i) => i.k))];
  return (
    <>
      <Head title="내 AI 기억" sub="AI가 내 결정에서 배운 것이에요. 아이 이름은 가려서 저장돼요" />
      <main className="main">
        {items.length === 0 && <p className="cap">아직 기억한 내용이 없어요</p>}
        {kinds.map((k) => (
          <Group key={k} title={`${k} ${items.filter((i) => i.k === k).length}`}>
            <section className="card flush"><div className="list">
              {items.filter((i) => i.k === k).map((i) => (
                <div key={i.id} className="li">
                  <div className="f1">{i.r && <p className="cap" style={{ color: "var(--lav)", fontWeight: 700 }}>{i.r}</p>}<p className="t" style={{ fontWeight: 500, fontSize: 15 }}>{i.t}</p><p className="m num">{i.d}</p></div>
                  <button type="button" className="btn gray sm" onClick={() => { setItems((v) => v.filter((x) => x.id !== i.id)); say("기억을 지웠어요"); }}>지우기</button>
                </div>
              ))}
            </div></section>
          </Group>
        ))}
        <p className="cap">지우면 AI가 더 이상 이 내용을 참고하지 않아요.</p>
      </main>
      {toast}
    </>
  );
}

/* ── 초대 · 가입 승인 = 보호자 연결 요청 (기존 JoinRequestsPage) ── */
export function JoinV2() {
  const [state, setState] = useState<"wait" | "ok" | "no">("wait");
  const [toast, say] = useToast();
  return (
    <>
      <Head title="보호자 연결 요청" sub="아이 보호자가 맞는지 확인하고 연결해요." />
      <main className="main">
        {state === "wait" ? (
          <section className="card">
            <div className="row" style={{ gap: 12 }}><span className="av">채</span><div className="f1"><p className="hl">채아 아빠</p><p className="fn num">채아 보호자로 요청했어요 · 09:40</p></div></div>
            <div className="row" style={{ gap: 8 }}>
              <button type="button" className="btn gray f1" onClick={() => { setState("no"); say("연결을 거절했어요"); }}>거절</button>
              <button type="button" className="btn pri f1" onClick={() => { setState("ok"); say("보호자로 연결했어요"); }}>연결하기</button>
            </div>
          </section>
        ) : (
          <p className="cap">확인할 요청이 없어요.</p>
        )}
      </main>
      {toast}
    </>
  );
}

/* ── 바쁜 시간 (기존 BusyPage) ── */
const KINDS = ["수업", "회의", "당번", "쉬는 날", "기타"];
export function BusyV2() {
  const [list, setList] = useState([
    { id: 1, d: "12월 11일 금요일", s: "10:00", e: "11:00", k: "수업" },
    { id: 2, d: "12월 11일 금요일", s: "14:00", e: "15:00", k: "회의" },
    { id: 3, d: "12월 14일 월요일", s: "09:00", e: "10:00", k: "당번" },
  ]);
  const [s, setS] = useState("15:00");
  const [e, setE] = useState("16:00");
  const [k, setK] = useState("회의");
  const [toast, say] = useToast();
  const bad = e <= s;
  const days = [...new Set(list.map((b) => b.d))];
  return (
    <>
      <Head title="바쁜 시간" sub="수업이나 회의처럼 상담을 받을 수 없는 시간을 등록해 두세요" />
      <main className="main">
        <section className="card">
          <div className="sh"><h2>바쁜 시간 등록</h2><span className="chip num">12월 11일 금요일</span></div>
          <div className="row" style={{ gap: 8 }}>
            <label className="f1"><span className="cap">시작</span><input type="time" className="field" style={{ width: "100%", marginTop: 4 }} value={s} onChange={(x) => setS(x.target.value)} /></label>
            <label className="f1"><span className="cap">끝</span><input type="time" className="field" style={{ width: "100%", marginTop: 4 }} value={e} onChange={(x) => setE(x.target.value)} /></label>
          </div>
          <div className="chips">{KINDS.map((x) => <button key={x} type="button" className={`pill${x === k ? " on" : ""}`} onClick={() => setK(x)}>{x}</button>)}</div>
          {bad && <p className="cap" style={{ color: "var(--red, #D93A3A)" }}>끝나는 시간이 시작 시간보다 늦어야 해요</p>}
          <button type="button" className={`b1${bad ? " off" : ""}`} disabled={bad} onClick={() => { setList((v) => [...v, { id: Date.now(), d: "12월 11일 금요일", s, e, k }]); say("바쁜 시간을 등록했어요"); }}>등록</button>
        </section>
        {days.map((d) => (
          <Group key={d} title={d}>
            <section className="card flush"><div className="list">
              {list.filter((b) => b.d === d).sort((a, b) => a.s.localeCompare(b.s)).map((b) => (
                <div key={b.id} className="li"><div className="f1"><p className="t num">{b.s} ~ {b.e}</p><p className="m">{b.k}</p></div><button type="button" className="btn gray sm" aria-label={`${b.s} 바쁜 시간 지우기`} onClick={() => setList((v) => v.filter((x) => x.id !== b.id))}>지우기</button></div>
              ))}
            </div></section>
          </Group>
        ))}
      </main>
      {toast}
    </>
  );
}

/* ── 알림 (기존 NotificationList) ── */
export function NotificationsV2() {
  const [read, setRead] = useState<number[]>([1]);
  const items = [
    { id: 3, t: "건우 · 무릎 다친 일 문의", m: "원장님께도 함께 전달됐어요.", at: "11:42", to: "/teacher/inbox/thread" },
    { id: 2, t: "하윤 · 내일 준비물 문의", m: "AI 초안이 준비됐어요.", at: "10:12", to: "/teacher/inbox/thread" },
    { id: 1, t: "서준 · 상담 신청 (오늘 16:00)", m: "보호자가 시간을 골랐어요.", at: "08:50", to: "/teacher/inbox" },
  ];
  const unread = items.filter((i) => !read.includes(i.id)).length;
  return (
    <>
      <Head title="알림" sub={unread ? `${unread}개 안 읽음` : "새 알림이 없어요"} back="홈" to="/teacher/home" right={<Link to="/teacher/notify-settings" className="txtbtn" style={{ color: "var(--blue)", fontWeight: 600, fontSize: 14 }}>알림 받는 시간</Link>} />
      <main className="main">
        <section className="card flush"><div className="list">
          {items.map((i) => (
            <Link key={i.id} to={i.to} className="li" onClick={() => setRead((v) => [...v, i.id])}>
              <span style={{ width: 8, height: 8, borderRadius: 4, background: read.includes(i.id) ? "transparent" : "var(--blue)", flex: "none" }} />
              <div className="f1"><p className="t" style={{ fontWeight: read.includes(i.id) ? 500 : 700 }}>{i.t}</p><p className="m">{i.m}</p></div>
              <span className="cap num">{i.at}</span>
            </Link>
          ))}
        </div></section>
        <p className="cap">퇴근 뒤에는 아이 안전 알림만 바로 와요.</p>
      </main>
    </>
  );
}

/* ── 알림 받는 시간 (기존 NotifySettingsPage) ── */
export function NotifySettingsV2() {
  const [s, setS] = useState("21:00");
  const [e, setE] = useState("07:00");
  const [toast, say] = useToast();
  const same = s !== "" && s === e;
  return (
    <>
      <Head title="알림 받는 시간" sub="정한 시간에 온 알림은 끝나는 시간에 한 번에 알려 드려요" back="알림" to="/teacher/notifications" />
      <main className="main">
        <section className="card">
          <div className="sh"><h2>알림을 미룰 시간</h2></div>
          <div className="row" style={{ gap: 8 }}>
            <label className="f1"><span className="cap">시작</span><input type="time" className="field" style={{ width: "100%", marginTop: 4 }} value={s} onChange={(x) => setS(x.target.value)} /></label>
            <label className="f1"><span className="cap">끝</span><input type="time" className="field" style={{ width: "100%", marginTop: 4 }} value={e} onChange={(x) => setE(x.target.value)} /></label>
          </div>
          <p className="cap">{same ? "시작과 끝이 같을 수 없어요" : "밤을 넘겨도 돼요. 예를 들어 22:00부터 07:00까지로 정할 수 있어요. 아이 안전 알림은 시간과 관계없이 바로 와요."}</p>
          <div className="row" style={{ gap: 8 }}>
            <button type="button" className="btn gray f1" onClick={() => { setS(""); setE(""); }}>비우기</button>
            <button type="button" className="btn pri f1" disabled={same} onClick={() => say("저장했어요")}>저장</button>
          </div>
        </section>
      </main>
      {toast}
    </>
  );
}

/* ── 알림 설정 · 내 정보 (기존 AccountPage 중 선생님에게 필요한 것) ── */
export function MeV2() {
  const { user, signOut } = useSession();
  const nav = useNavigate();
  return (
    <>
      <Head title="내 정보" sub="별빛반" />
      <main className="main">
        <section className="card">
          <div className="row" style={{ gap: 12 }}><span className="av" style={{ width: 48, height: 48, fontSize: 18 }}>{(user?.display_name ?? "선생님")[0]}</span><div className="f1"><p className="hl">{user?.display_name ?? "선생님"}</p><p className="fn">선생님 · 별빛반</p></div></div>
        </section>
        <section className="card flush"><div className="list">
          <Row t="알림 받는 시간" m="21:00 ~ 07:00 · 아이 안전 알림은 바로 와요" to="/teacher/notify-settings" />
          <Row t="계정 관리" m="소속 · 카카오 연결 · 탈퇴" to="/account" />
        </div></section>
        <button type="button" className="btn gray" style={{ height: 52 }} onClick={() => { signOut(); nav("/login"); }}>로그아웃</button>
      </main>
    </>
  );
}
