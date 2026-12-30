import { useState, type CSSProperties, type ReactNode } from "react";
import { Link } from "react-router";
import { useQuery } from "@tanstack/react-query";
import { useDocuments } from "@/api/documents";
import { allergyLine, NO_MARK, noMark, addDays, type Meal } from "@/api/meals";
import { calendarQuery } from "@/api/staff";
import { closedName } from "@/domain/closedDay";
import { docKind, docTitle } from "@/domain/docTitle";

/* 식단표·가정통신문의 고르는 칸. 선생님·학부모가 같은 부품을 쓴다(12/29 성주) */

/** 기간·종류 고르기. 고른 칸의 흰 바탕이 옆으로 미끄러진다 */
export function WeekTabs({ label = "기간", items, value, onPick }: { label?: string; items: { k: string; label: string; sub?: string }[]; value: string; onPick: (k: string) => void }) {
  const at = Math.max(0, items.findIndex((t) => t.k === value));
  return (
    <div role="tablist" aria-label={label} className="wp-tabs" style={{ "--n": items.length, "--at": at } as CSSProperties}>
      <span className="wp-thumb" aria-hidden="true" />
      {items.map((t) => (
        <button key={t.k} type="button" role="tab" aria-selected={value === t.k} onClick={() => onPick(t.k)}>
          <b>{t.label}</b>
          {t.sub && <span>{t.sub}</span>}
        </button>
      ))}
    </div>
  );
}

/** 그 주 월~금과 쉬는 날 이름. 식단 API는 쉬는 날을 빼고 주므로 칸은 여기서 다섯 개로 만든다 */
export function useWeekDays(from: string) {
  const cal = useQuery(calendarQuery(from, addDays(from, 4)));
  return [0, 1, 2, 3, 4].map((n) => {
    const date = addDays(from, n);
    return { date, closed: cal.data?.closed_days.includes(date) ? closedName(date, cal.data.items) : null };
  });
}

/** 요일 고르기. 쉬는 날은 빨간 글자와 이름으로 */
export function DayTabs({ days, value, today, onPick }: { days: { date: string; closed: string | null }[]; value: string; today: string; onPick: (date: string) => void }) {
  return (
    <div role="tablist" aria-label="요일" className="wp-days">
      {days.map((d) => (
        <button key={d.date} type="button" role="tab" aria-selected={d.date === value} className={d.closed ? "off" : undefined} onClick={() => onPick(d.date)}>
          <span>{"일월화수목금토"[new Date(d.date).getUTCDay()]}{d.date === today ? " · 오늘" : ""}</span>
          <b>{Number(d.date.slice(8))}</b>
          {d.closed && <small>{d.closed}</small>}
        </button>
      ))}
    </div>
  );
}

/** 고른 날 내용. 뒤 날짜는 오른쪽에서, 앞 날짜는 왼쪽에서 들어온다 */
export function DaySlide({ day, children }: { day: string; children: ReactNode }) {
  const [last, setLast] = useState({ day, dir: 0 });
  if (last.day !== day) setLast({ day, dir: day > last.day ? 1 : -1 });
  return <div key={day} className="wp-in" style={{ "--dir": last.dir } as CSSProperties}>{children}</div>;
}

/** 고른 날 식단. 끼니 → 음식 → 알레르기 재료 순으로 눈에 띄게(12/29 성주). 재료 이름은 서버(names)가 준 것만 쓰고, 모르는 번호는 번호와 unknown을 쓴다 */
export function MealList({ meals, unknown }: { meals: Meal[]; unknown: string }) {
  return (
    <>
      <dl className="wp-meals">
        {meals.map((m) => (
          <div key={m.meal}>
            <dt>{m.meal}</dt>
            <dd>
              {m.dishes.map((d, i) => (
                <p key={i}>{d.name}{d.numbers.length > 0 && <small> {d.numbers.map((n) => d.names[n] ?? `${n}번 ${unknown}`).join(", ")}</small>}</p>
              ))}
              {noMark(m) && <p><small>{NO_MARK}</small></p>}
              {m.allergy?.map((a) => <p key={a.item + a.answer} className="wp-allergy">{allergyLine(a)}</p>)}
            </dd>
          </div>
        ))}
      </dl>
      {meals.some((m) => m.dishes.some((d) => d.numbers.length > 0)) && <p className="wp-note">음식 옆 작은 글씨는 알레르기 재료예요.</p>}
    </>
  );
}

const Arrow = () => <svg viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d="m9 6 6 6-6 6" /></svg>;

/** 식단 아래 접어 둔 식단표 원문(12/29 성주). 자료에 끝나는 날이 없어 어느 주 것인지 고르지 않고, 우리 반이 보는 식단표를 시작일 최신순으로 */
export function MenuDocs({ classroom, to }: { classroom?: string; to: (id: string) => string }) {
  const docs = useDocuments();
  const [all, setAll] = useState(false);
  const list = (docs.data ?? [])
    .filter((d) => d.doc_type === "menu" && d.status === "active" && (!d.classroom_ids?.length || (!!classroom && d.classroom_ids.includes(classroom))))
    .sort((a, b) => b.effective_from.localeCompare(a.effective_from));
  if (docs.isError) return <button type="button" className="wp-docs wp-retry" onClick={() => void docs.refetch()}>식단표 원문 다시 불러오기</button>;
  if (!list.length) return null;
  return (
    <details className="wp-docs">
      <summary><b>식단표 원문</b><span>{list.length}개</span><Arrow /></summary>
      <ul>
        {(all ? list : list.slice(0, 5)).map((d) => (
          <li key={d.id}><Link to={to(d.id)}><span><b>{docTitle(d)}</b>{docKind(d) && <small>{docKind(d)}</small>}</span><Arrow /></Link></li>
        ))}
        {!all && list.length > 5 && <li><button type="button" onClick={() => setAll(true)}>{list.length - 5}개 더 보기</button></li>}
      </ul>
    </details>
  );
}
