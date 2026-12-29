import { useRef, useState, type CSSProperties, type ReactNode } from "react";
import { Link } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { addDays } from "@/api/meals";
import { calendarQuery, type CalendarItem } from "@/api/staff";
import { DaySlide, WeekTabs } from "./WeekPlan";

/* 원 일정(12/29 성주): 선생님·학부모가 같은 달력과 목록을 쓴다. 아래 목록은 고른 날(또는 그 달)·다가오는·지난 중 하나만 보여서 같은 일정이 두 번 나오지 않는다 */
const LIST_DAYS = 92, FIRST = 6;
type Tab = "pick" | "next" | "past";
const iso = (y: number, m: number, d: number) => new Date(Date.UTC(y, m, d)).toISOString().slice(0, 10);
const wd = (d: string) => new Date(d).getUTCDay();
const WD = "일월화수목금토";
const mdText = (d: string) => `${Number(d.slice(5, 7))}월 ${Number(d.slice(8))}일`;
const endOf = (e: { date: string; end_date: string | null }) => e.end_date ?? e.date;
const covers = (e: CalendarItem, d: string) => e.date <= d && d <= endOf(e);

export function useSchedule(today: string, first?: string | null) {
  const [month, setMonth] = useState((first ?? today).slice(0, 7));
  const [sel, setSel] = useState<string | null>(first ?? null);
  const [tab, setTab] = useState<Tab>(first ? "pick" : "next");
  const y = Number(month.slice(0, 4)), m = Number(month.slice(5)) - 1;
  const from = iso(y, m, 1), to = iso(y, m + 1, 0);
  const q = useQuery(calendarQuery(from, to));
  const around = useQuery(calendarQuery(addDays(today, -LIST_DAYS), addDays(today, LIST_DAYS)));
  const items: CalendarItem[] = q.data?.items ?? [], all: CalendarItem[] = around.data?.items ?? [];
  const up = (a: CalendarItem, b: CalendarItem) => a.date.localeCompare(b.date);
  const rows = tab === "next" ? all.filter((e) => endOf(e) >= today).sort(up)
    : tab === "past" ? all.filter((e) => endOf(e) < today).sort((a, b) => up(b, a))
    : sel ? items.filter((e) => covers(e, sel)) : [...items].sort(up);
  return {
    today, from, to, sel, tab, setTab, items, rows, closed: new Set(q.data?.closed_days ?? []), q: tab === "pick" ? q : around, monthQ: q,
    /* 달을 넘기면 그 달 일정 전체, 날짜를 누르면 그날, 다시 누르면 그 달로 */
    move: (n: number) => { setMonth(iso(y, m + n, 1).slice(0, 7)); setSel(null); setTab("pick"); },
    show: (d: string) => { setMonth(d.slice(0, 7)); setSel(d); setTab("pick"); },
    pick: (d: string) => { setMonth(d.slice(0, 7)); setSel(d === sel && tab === "pick" ? null : d); setTab("pick"); },
  };
}
type Schedule = ReturnType<typeof useSchedule>;

const Arrow = ({ back }: { back?: boolean }) => <svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={back ? "m15 6-6 6 6 6" : "m9 6 6 6-6 6"} /></svg>;

export function MonthCal({ s }: { s: Schedule }) {
  const start = useRef<{ x: number; y: number } | null>(null);
  const cells = [...Array<null>(wd(s.from)).fill(null), ...Array.from({ length: Number(s.to.slice(8)) }, (_, i) => addDays(s.from, i))];
  return (
    <section className="mc card" aria-label="원 일정 달력"
      onTouchStart={(e) => { const t = e.touches[0]; start.current = e.touches.length === 1 && t.clientX > 24 ? { x: t.clientX, y: t.clientY } : null; }}
      onTouchEnd={(e) => {
        const a = start.current, b = e.changedTouches[0]; start.current = null;
        if (a && Math.abs(b.clientX - a.x) > 56 && Math.abs(b.clientX - a.x) > 2 * Math.abs(b.clientY - a.y)) s.move(b.clientX < a.x ? 1 : -1);
      }}>
      <div className="mc-h">
        <button type="button" aria-label="이전 달" onClick={() => s.move(-1)}><Arrow back /></button>
        <h2 aria-live="polite">{Number(s.from.slice(0, 4))}년 {Number(s.from.slice(5, 7))}월</h2>
        <button type="button" aria-label="다음 달" onClick={() => s.move(1)}><Arrow /></button>
        {s.from.slice(0, 7) !== s.today.slice(0, 7) && <button type="button" className="mc-today" onClick={() => s.pick(s.today)}>오늘</button>}
      </div>
      <DaySlide day={s.from}>
        <div className="mc-g">
          {[...WD].map((w, i) => <span key={w} className={i ? "mc-w" : "mc-w red"}>{w}</span>)}
          {cells.map((d, i) => {
            if (!d) return <span key={`e${i}`} />;
            const n = s.items.filter((e) => covers(e, d)).length, warn = s.items.some((e) => e.conflict && e.date === d), off = s.closed.has(d) && wd(d) > 0 && wd(d) < 6;
            const cls = [wd(d) === 0 || off ? "red" : "", d === s.today ? "today" : "", warn ? "warn" : n ? "has" : ""].filter(Boolean).join(" ");
            return (
              <button key={d} type="button" className={cls || undefined} aria-pressed={d === s.sel} onClick={() => s.pick(d)}
                aria-label={`${mdText(d)} ${WD[wd(d)]}요일${d === s.today ? ", 오늘" : ""}${off ? ", 쉬는 날" : ""}${n ? `, 일정 ${n}개` : ""}${warn ? ", 날짜 다름" : ""}`}>
                <b>{Number(d.slice(8))}</b><i />
              </button>
            );
          })}
        </div>
      </DaySlide>
    </section>
  );
}

/** 며칠 남았는지. 지난 일정에는 쓰지 않는다 */
const leftText = (e: CalendarItem, today: string) => {
  const n = Math.round((Date.parse(e.date) - Date.parse(today)) / 864e5);
  return endOf(e) < today ? null : n === 0 ? "오늘" : n < 0 ? "진행 중" : n === 1 ? "내일" : `${n}일 뒤`;
};

/** 일정 한 줄. to가 있으면 원문으로 가고, children은 오른쪽 단추(선생님 확인·취소) */
export function EventRow({ e, today, note, to, warn, children }: { e: CalendarItem; today: string; note?: string; to?: string; warn?: string; children?: ReactNode }) {
  const left = leftText(e, today);
  const long = e.end_date && e.end_date !== e.date ? `${mdText(e.end_date)}까지` : null;
  const body = (
    <>
      <span className={e.closed || wd(e.date) === 0 ? "mc-d red" : "mc-d"}><b>{Number(e.date.slice(8))}</b><small>{WD[wd(e.date)]}</small></span>
      <div className="mc-t">
        <b>{e.title}</b>
        {(long || note) && <small>{[long, note].filter(Boolean).join(", ")}</small>}
        {warn && <small className="mc-warn">{warn}</small>}
        {children && <div className="mc-act">{children}</div>}
      </div>
      {left && <span className={left === "오늘" || left === "진행 중" ? "mc-l now" : "mc-l"}>{left}</span>}
    </>
  );
  return to ? <Link className="mc-r" to={to} aria-label={`${mdText(e.date)} ${e.title}, 원문 보기`}>{body}</Link> : <div className="mc-r">{body}</div>;
}

/** 고른 날(그 달) · 다가오는 · 지난 일정. 줄은 화면마다 row로 그린다 */
export function ScheduleList({ s, rows, fail }: { s: Schedule; rows: { e: CalendarItem; node: ReactNode }[]; fail: ReactNode }) {
  const [more, setMore] = useState<string>();
  const label = s.sel ? mdText(s.sel) : `${Number(s.from.slice(5, 7))}월`;
  const view = `${s.tab}${s.sel ?? s.from}`;
  const shown = more === view || s.tab === "pick" ? rows : rows.slice(0, FIRST);
  const months = [...new Set(shown.map(({ e }) => e.date.slice(0, 7)))];
  return (
    <>
      <WeekTabs label="일정 고르기" value={s.tab} onPick={(k) => s.setTab(k as Tab)}
        items={[{ k: "pick", label, sub: s.sel ? "고른 날" : "한 달 일정" }, { k: "next", label: "다가오는 일정", sub: "앞으로 3개월" }, { k: "past", label: "지난 일정", sub: "최근 3개월" }]} />
      {s.q.data?.checking?.map((e) => <p key={e.id} className="card small" role="status"><b>{e.title}</b>: 원에서 날짜를 확인하고 있어요</p>)}
      {s.q.isError ? fail : s.q.isLoading ? null : !rows.length ? (
        <p className="mc-none">{s.tab === "next" ? "다가오는 일정이 없어요" : s.tab === "past" ? "지난 일정이 없어요" : s.sel ? "이날은 일정이 없어요" : "이달은 일정이 없어요"}</p>
      ) : (
        <div className="mc-lists" key={s.tab} style={{ "--dir": 0 } as CSSProperties}>
          {months.map((m) => (
            <section key={m} aria-label={`${Number(m.slice(5))}월 일정`}>
              {s.tab !== "pick" && <h3 className="mc-m">{m.slice(0, 4) === s.today.slice(0, 4) ? "" : `${m.slice(0, 4)}년 `}{Number(m.slice(5))}월</h3>}
              <div className="mc-list">{shown.filter(({ e }) => e.date.startsWith(m)).map(({ node }) => node)}</div>
            </section>
          ))}
          {shown.length < rows.length && <button type="button" className="mc-more" onClick={() => setMore(view)}>{rows.length - shown.length}개 더 보기</button>}
        </div>
      )}
    </>
  );
}
