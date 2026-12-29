import { useState } from "react";
import { useMeals, addDays } from "@/api/meals";
import { kstDate } from "@/api/staff";
import { useChild, md } from "./data";
import { mealLegend } from "./allergy";

const WEEKS = ["지난주", "이번 주", "다음 주"];

export function WeekMeals() {
  const { child } = useChild();
  const today = kstDate();
  const [offset, setOffset] = useState(0);
  const from = addDays(today, offset * 7 - (new Date(today).getUTCDay() + 6) % 7);
  const week = useMeals(from, addDays(from, 4), child?.id);
  const legend = mealLegend(week.data);
  if (!child) return null;
  return (
    <section className="card" aria-label="우리 아이 식단">
      <h2 className="t">{child.display_name} · {md(from)} 주간 식단</h2>
      <div className="row" style={{ gap: 8 }}>
        {WEEKS.map((label, i) =>
          <button type="button" className="btn ghost" key={label} aria-pressed={offset === i - 1}
            style={{ flex: 1, fontWeight: offset === i - 1 ? 800 : 400 }} onClick={() => setOffset(i - 1)}>{label}</button>)}
      </div>
      {week.isLoading ? <div className="skel" /> : week.isError ?
        <button type="button" className="btn ghost" onClick={() => void week.refetch()}>식단 다시 불러오기</button> :
        week.data.length === 0 ? <p className="d">{WEEKS[offset + 1]}는 등원일이 {offset < 0 ? "없었어요" : "없어요"}</p> :
        week.data.map(day => (
          <div key={day.date} style={{ paddingBlock: 10 }}>
            <b className="t">{md(day.date)} {day.date === today && " · 오늘"}</b>
            {day.meals.map(m => <p className="d" key={m.meal}>{m.meal} · {m.dishes.map(d => d.name + d.marks).join(", ")}</p>)}
            {day.missing.length > 0 && <p className="d">{day.missing.join(" · ")} · 원에 확인 중</p>}
          </div>
        ))}
      {legend && <p className="small" style={{ margin: 0 }}>{legend}</p>}
    </section>
  );
}
