import { useCalendar, type CalendarItem } from "@/api/calendar";
import { QueryState } from "@/components/QueryState";
import { ScreenTop } from "@/components/ScreenTop";
import { StateView } from "@/components/StateView";

const day = (value: string) =>
  new Date(`${value}T00:00:00`).toLocaleDateString("ko-KR", { month: "long", day: "numeric", weekday: "short" });

const period = (item: CalendarItem) => {
  if (!item.end_date || item.end_date === item.date) return day(item.date);
  return `${day(item.date)} ~ ${day(item.end_date)}`;
};

/** 가정통신문과 일정 자료에서 서버가 추출한 학부모용 원 일정. */
export function ParentCalendar() {
  const calendar = useCalendar();
  return (
    <div className="mx-auto max-w-[680px] px-4 pb-10">
      <ScreenTop audience="parent" back={{ to: "/parent/home", label: "홈" }} title="원 일정" sub="앞으로 60일 일정을 보여 드려요" />
      <QueryState queries={[calendar]} skeleton={5} errorTitle="일정을 불러오지 못했어요">
        {!calendar.data?.length ? (
          <div className="mt-5">
            <StateView kind="empty" audience="parent" title="예정된 일정이 없어요" sub="새 일정이 올라오면 여기에 보여 드릴게요" />
          </div>
        ) : (
          <ol className="mt-5 overflow-hidden rounded-xl bg-card shadow-card [&>li+li]:border-t [&>li+li]:border-sep">
            {calendar.data.map((item, index) => (
              <li key={`${item.document_id}-${item.date}-${index}`} className="flex gap-3 px-4 py-4">
                <time className="min-w-20 text-footnote font-bold text-accent-ink">{period(item)}</time>
                <span className="min-w-0 flex-1">
                  <b className="block break-keep text-callout">{item.title}</b>
                  <span className="mt-0.5 block text-footnote text-ink2">{item.document_title}{item.location ? ` · ${item.location}` : ""}</span>
                </span>
              </li>
            ))}
          </ol>
        )}
      </QueryState>
    </div>
  );
}
