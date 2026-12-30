import { LoadFailLine } from "./OnState";
import { DaySlide, DayTabs, MealList, MenuDocs, useWeekDays, WeekTabs } from "../WeekPlan";
import { range } from "./when";
import { useState } from "react";
import { AGENT } from "@/domain/agentNames";
import { AiLine, dayLong, dayShort, MealImg, thisWeek, useClassId, useMealPhotos, useWeekMenu } from "./media";
import { Head } from "./MoreParts";

const addDays = (iso: string, n: number) => new Date(Date.parse(`${iso}T00:00:00Z`) + n * 86400_000).toISOString().slice(0, 10);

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
