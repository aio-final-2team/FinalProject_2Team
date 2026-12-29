import { useState } from "react";
import { addDays, mondayOf, useMeals } from "@/api/meals";
import { kstDate } from "@/api/staff";
import { dateLabel } from "@/domain/notes";
import { useChild, md } from "./data";
import { MealPhotoOf } from "./NoteV2";
import { BackTop } from "./ParentV2Layout";
import { DaySlide, DayTabs, useWeekDays, WeekTabs } from "../WeekPlan";

const WEEKS = ["지난주", "이번 주", "다음 주"];

/** 식단표. 선생님 식단표(MealsV2)와 같은 순서: 주 → 요일 → 고른 날 한 장(12/21 성주, 학부모도 12/29에 맞춤). 쉬는 날도 칸은 남긴다.
    번호 이름은 서버(names)가 준 것만 음식 옆에 쓰고, 없으면 확인 중이라고 쓴다 */
export default function WeekMeals() {
  const { child } = useChild();
  const today = kstDate();
  const monday = mondayOf(today);
  const [week, setWeek] = useState(1);
  const [pick, setPick] = useState<string | null>(null);
  const start = (i: number) => addDays(monday, (i - 1) * 7);
  const from = start(week);
  const q = useMeals(from, addDays(from, 4), child?.id);
  const days = useWeekDays(from);
  const on = pick ?? (q.data.find((d) => d.date >= today) ?? q.data[0])?.date ?? from;
  const day = q.data.find((d) => d.date === on);
  const closed = days.find((d) => d.date === on)?.closed;
  return (
    <>
      <BackTop to="/parent/all" label="전체" title="식단표" sub={child?.display_name} />
      <main className="body">
        <WeekTabs label="기간" value={String(week)} onPick={(k) => { setWeek(Number(k)); setPick(null); }}
          items={WEEKS.map((label, i) => ({ k: String(i), label, sub: `${md(start(i))}~${md(addDays(start(i), 4))}` }))} />
      {!child || q.isLoading ? <div className="skel" /> : q.isError ?
        <button type="button" className="btn ghost" onClick={() => void q.refetch()}>식단 다시 불러오기</button> :
        <>
          <DayTabs days={days} value={on} today={today} onPick={setPick} />
          <DaySlide day={on}>
            <section className="card" style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 12, padding: 16 }}>
              <h3>{on === today ? "오늘 식단" : dateLabel(on)}</h3>
              {!day && (closed ? <><p className="wp-off" style={{ margin: 0 }}>{closed}</p><p className="small" style={{ margin: 0 }}>원이 쉬는 날이라 식단이 없어요.</p></> : <p className="small" style={{ margin: 0 }}>등록된 식단이 없어요.</p>)}
              {day?.meals.map((m) => (
                <div key={m.meal} style={{ display: "grid", gap: 4 }}>
                  <p className="small" style={{ margin: 0 }}>{m.meal}</p>
                  {m.dishes.map((dish, i) => (
                    <p key={i} style={{ margin: 0 }}>{dish.name}{dish.numbers.length > 0 && <span className="small"> {dish.numbers.map((n) => `${n} ${dish.names[n] ?? "원에 확인 중"}`).join(", ")}</span>}</p>
                  ))}
                </div>
              ))}
              {day && day.missing.length > 0 && <p className="small" style={{ margin: 0 }}>{day.missing.join(", ")}은 원에 확인 중이에요</p>}
              {day && <MealPhotoOf date={on} />}
            </section>
          </DaySlide>
        </>}
      </main>
    </>
  );
}
