import { useState } from "react";
import { calendarDate } from "@/domain/calendar";
import { Link, useSearchParams } from "react-router";
import { addDays, mondayOf, useMeals } from "@/api/meals";
import { kstDate } from "@/api/staff";
import { dateLabel } from "@/domain/notes";
import { range } from "../live/when";
import { useChild } from "./data";
import { MealPhotoOf } from "./NoteV2";
import { BackTop } from "./ParentV2Layout";
import { DaySlide, DayTabs, MealList, MenuDocs, useWeekDays, WeekTabs } from "../WeekPlan";

const WEEKS = ["지난주", "이번 주", "다음 주"];

/** 식단표. 선생님 식단표(MealsV2)와 같은 순서: 주 → 요일 → 고른 날 한 장(12/21 성주, 학부모도 12/29에 맞춤). 쉬는 날도 칸은 남긴다.
    번호 이름은 서버(names)가 준 것만 음식 옆에 쓰고, 없으면 확인 중이라고 쓴다 */
export default function WeekMeals() {
  const { child } = useChild();
  const today = kstDate();
  const selected = calendarDate(useSearchParams()[0].get("date"));
  const monday = mondayOf(selected ?? today);
  const [week, setWeek] = useState(1);
  const [pick, setPick] = useState<string | null>(selected);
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
          items={(selected ? ["앞 주", "고른 주", "뒤 주"] : WEEKS).map((label, i) => ({ k: String(i), label, sub: range(start(i), addDays(start(i), 4)) }))} />
      {!child || q.isLoading ? <div className="card" role="status"><p className="muted">식단을 불러오는 중이에요.</p></div> : q.isError ?
        <div className="card" role="alert"><p>식단을 불러오지 못했어요.</p><button type="button" className="btn ghost" onClick={() => void q.refetch()}>다시 불러오기</button></div> :
        <>
          <DayTabs days={days} value={on} today={today} onPick={setPick} />
          <DaySlide day={on}>
            <section className="card" style={{ display: "grid", gridTemplateColumns: "minmax(0, 1fr)", gap: 12, padding: 16 }}>
              {day && <div className="wp-photo"><MealPhotoOf date={on} /></div>}
              <h3>{on === today ? "오늘 식단" : dateLabel(on)}</h3>
              {!day && (closed ? <><p className="wp-off" style={{ margin: 0 }}>{closed}</p><p className="small" style={{ margin: 0 }}>원이 쉬는 날이라 식단이 없어요.</p></> : <p className="small" style={{ margin: 0 }}>등록된 식단이 없어요.</p>)}
              {day && <MealList meals={day.meals} unknown="원에 확인 중" />}
              {day?.meals.some((m) => m.allergy?.some((a) => a.answer === "unknown")) && <Link className="btn ghost" to="/parent/buddy?type=inquiry">선생님께 물어보기</Link>}
              {day && day.missing.length > 0 && <p className="small" style={{ margin: 0 }}>{day.missing.join(", ")}은 원에 확인 중이에요</p>}
            </section>
          </DaySlide>
        </>}
        {child && <Link className="btn ghost" to="/parent/memory#allergy">알레르기 확인·고치기</Link>}
        {child && <MenuDocs classroom={child.classroom_id} to={(id) => `/parent/notice/${id}?from=meals`} />}
      </main>
    </>
  );
}
