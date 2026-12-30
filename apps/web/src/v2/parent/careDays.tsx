/* 투약·하원을 할 날. 보내기 전 카드에 늘 보이고, 보이는 그 날로 접수한다(12/30).
   글의 뜻은 AI가 읽고(POST /parent/ask chosen_type), 날 이야기가 없으면 오늘이다. 못 읽었거나 하나로 못 정했으면 비워 두고 보호자에게 묻는다. */
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { CareInput } from "@/api/requests";
import { calendarQuery, kstDate } from "@/api/staff";
import { closedName } from "@/domain/closedDay";
import { dayName, spans, type Plan } from "./BuddyFound";

/** 확인 카드의 날. date는 하루(날 이야기가 없으면 null, 아직 읽지 않았으면 undefined), dates는 여러 날, closed는 원이 쉬어서 뺀 날, unclear는 날을 못 정함 */
export type When = { date?: string | null; dates?: string[]; closed?: string[]; more?: boolean; unclear?: boolean };
export const LAST_DAY = 31; /* 서버가 받는 가장 먼 날: 오늘부터 31일 뒤 */

export const whenOf = (send: NonNullable<Plan["send"]>): When => ({ date: send.date, dates: send.dates, closed: send.closed, more: send.more, unclear: send.date_unclear });
/** 보낼 날. 못 정했거나 적은 날이 모두 쉬는 날이면 비어 있다 */
export const daysOf = (w: When): string[] => (w.dates?.length ? w.dates : w.date ? [w.date] : w.unclear || w.closed?.length ? [] : [kstDate(0)]);

/** 종류를 고른 카드의 글에서 할 날과 약·사람 칸을 읽는다. AI가 답하지 못했으면 null */
export async function readDays(childId: string, kind: "medication" | "pickup", text: string): Promise<{ when: When; care?: CareInput; meds?: CareInput[]; urgent?: boolean } | null> {
  try {
    const p = await api<Plan>("/api/v1/parent/ask", { method: "POST", signal: AbortSignal.timeout(8000), body: JSON.stringify({ child_id: childId, text, chosen_type: kind }) });
    return p.source === "ai" && p.send ? { when: whenOf(p.send), care: p.send.care ?? undefined, meds: p.send.meds, urgent: p.risk_level === "urgent" } : null;
  } catch { return null; }
}

/** 읽은 날이 카드와 달라 한 번 더 확인받는 말. 왜 다시 눌러야 하는지 알린다 */
export function changedLine(w: When) {
  const days = daysOf(w);
  if (!days.length) return null;
  return w.date || w.dates?.length ? `글을 읽고 날짜를 ${spans(days)}로 바꿨어요. 맞으면 보내 주세요.` : "글에 날짜가 없어서 오늘로 바꿨어요. 맞으면 보내 주세요.";
}

/** 고를 수 있는 날 가운데 원이 쉬는 날의 이름. 방학에도 오는 아이가 있어 막지 않고 알리기만 한다. 아직 못 읽었으면 아무 말도 하지 않는다 */
export function useClosedName(on = true) {
  const cal = useQuery({ ...calendarQuery(kstDate(0), kstDate(LAST_DAY)), enabled: on }).data;
  return (day: string) => (cal?.closed_days?.includes(day) ? closedName(day, cal.items) : null);
}
/** 고른 날이 원이 쉬는 날일 때 보내기 전에 알리는 말 */
export function ClosedNote({ days }: { days: string[] }) {
  const name = useClosedName();
  const off = days.filter((d) => name(d));
  if (!off.length) return null;
  const why = [...new Set(off.map((d) => name(d)!))].filter((n) => n !== "쉬는 날").join(", ");
  return <p role="status" style={{ margin: "6px 0 0" }}>{spans(off)}은 원이 쉬는 날이에요{why && `(${why})`}. 등원하는 날이 맞는지 봐 주세요.</p>;
}

/** [오늘] [내일] [다른 날]. 다른 날은 달력에서 고른다 */
export function DayPick({ value, onPick }: { value: string | null; onPick: (day: string) => void }) {
  const near = [kstDate(0), kstDate(1)];
  const other = !!value && !near.includes(value);
  const [open, setOpen] = useState(false);
  const [bad, setBad] = useState(false);
  return <>
    <span className="qchips" style={{ marginTop: 0 }} role="group" aria-label="날짜 고르기">
      {near.map((d) => <button key={d} type="button" className={`chip${d === value ? " on" : ""}`} aria-pressed={d === value} onClick={() => { setOpen(false); setBad(false); onPick(d); }}>{dayName(d)}</button>)}
      <button type="button" className={`chip${other ? " on" : ""}`} aria-pressed={other} aria-expanded={open} onClick={() => setOpen((x) => !x)}>{other ? dayName(value) : "다른 날"}</button>
    </span>
    {open && <DayInput value={other ? value : ""} onPick={(d) => { setBad(!d); if (d) onPick(d); }} />}
    {open && bad && <p className="small" style={{ margin: "4px 0 0" }}>오늘부터 31일 뒤까지 고를 수 있어요.</p>}
  </>;
}
/** 달력 칸. 고를 수 없는 날이면 null을 준다 */
export function DayInput({ value, onPick }: { value: string; onPick: (day: string | null) => void }) {
  const [min, max] = [kstDate(0), kstDate(LAST_DAY)];
  return <input type="date" aria-label="달력에서 날짜 고르기" min={min} max={max} defaultValue={value} onChange={(e) => { const d = e.target.value; if (d) onPick(d >= min && d <= max ? d : null); }}
    style={{ display: "block", width: "100%", maxWidth: 220, minHeight: 44, marginTop: 8, padding: "0 12px", font: "inherit", fontWeight: 600, border: "1px solid var(--line)", borderRadius: 12, background: "transparent", color: "inherit" }} />;
}
