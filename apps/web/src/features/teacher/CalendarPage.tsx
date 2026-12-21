import { useState } from "react";
import { Link } from "react-router";
import { useDocuments } from "@/api/documents";
import { Icon } from "@/components/Icon";
import { kstDate, useCalendar, type CalendarItem } from "@/api/staff";
import { QueryState } from "@/components/QueryState";
import { ScreenTop } from "@/components/ScreenTop";
import { StateView } from "@/components/StateView";
import { useSession } from "@/app/session";
import { dateLabel } from "@/domain/notes";
import { UploadSheet } from "./UploadSheet";

const DAYS = 45;
/** 문서에서 일정을 찾은 위치. 본문이면 알려 줄 게 없어서 숨긴다 */
const place = (i: CalendarItem) => (i.location === "본문" || /^\d+\s*쪽$/.test(i.location) ? "" : i.location);

const eventName = (item: CalendarItem) => item.title.replace(/\s+/g, "");

function DateComparisons({ items }: { items: CalendarItem[] }) {
  const conflicts = new Map<string, { name: string; title: string; dates: string[] }>();
  for (const item of items) {
    if (!item.conflict) continue;
    const name = eventName(item);
    const dates = [...new Set([item.date, ...(item.conflict_dates ?? [])])].sort();
    conflicts.set(JSON.stringify([name, dates]), { name, title: item.title, dates });
  }
  if (!conflicts.size) return null;

  return (
    <section className="mt-5 grid gap-2" aria-label="날짜 확인이 필요한 일정">
      <h2 className="px-1 text-footnote font-semibold text-ink2">날짜 확인이 필요한 일정</h2>
      {[...conflicts].map(([key, { name, title, dates }]) => (
        <article key={key} className="rounded-lg bg-card p-3 shadow-card ring-1 ring-inset ring-sep">
          <div className="flex items-baseline justify-between gap-2">
            <h3 className="break-keep text-callout font-semibold">{title}</h3>
            <span className="shrink-0 rounded-md bg-danger-tint px-2 py-1 text-caption font-semibold text-danger">날짜 다름</span>
          </div>
          <p className="mt-1 text-footnote text-ink2">원문에서 시작일을 확인해 주세요.</p>
          <dl className="mt-2 grid divide-y divide-sep rounded-md bg-fill px-3">
            {dates.map((date) => {
              const sources = new Map(items.filter((item) => item.date === date && eventName(item) === name)
                .flatMap((item) => item.sources?.length ? item.sources : [item])
                .map((source) => [source.document_id, source]));
              return (
                <div key={date} className="grid grid-cols-[auto_minmax(0,1fr)] items-start gap-3 py-2.5">
                  <dt className="whitespace-nowrap pt-1 text-footnote font-semibold">{dateLabel(date).replace(/ [일월화수목금토]요일$/, "")}</dt>
                  <dd className="min-w-0">
                    {[...sources.values()].map((source) => (
                      <Link key={source.document_id} to={`/teacher/class/${source.document_id}`} className="flex min-h-9 items-center justify-between gap-2 break-keep text-footnote font-semibold text-accent-ink">
                        {source.document_title}<Icon name="chevR" className="size-4 shrink-0" />
                      </Link>
                    ))}
                  </dd>
                </div>
              );
            })}
          </dl>
        </article>
      ))}
    </section>
  );
}

/** 원 일정. 가정통신문과 함께, 오늘부터 45일 동안 원 자료에 적힌 일정을 날짜순으로 보여 준다 */
export function CalendarPage() {
  const from = kstDate();
  const to = kstDate(DAYS);
  const q = useCalendar(from, to);
  const { user } = useSession();
  const [up, setUp] = useState(false);
  const docs = useDocuments();
  const notices = (docs.data ?? []).filter((d) => d.doc_type === "notice" && (d.status === "active" || d.status === "conflict_pending")).sort((a, b) => b.effective_from.localeCompare(a.effective_from));
  const [moreNotice, setMoreNotice] = useState(false);
  const FOLD = 3;
  const days = new Map<string, CalendarItem[]>();
  const items = q.data ?? [];
  items.forEach((i) => days.set(i.date, [...(days.get(i.date) ?? []), i]));

  return (
    <div className="mx-auto max-w-[680px] px-4 pb-10">
      <ScreenTop back={{ to: "/teacher/home", label: "홈" }} title="원 일정" sub={`가정통신문과 ${dateLabel(from)}부터 ${DAYS}일 동안의 일정이에요`} />
      <button type="button" onClick={() => setUp(true)} className="mt-3 inline-flex h-10 items-center rounded-md bg-tint px-4 text-callout font-semibold text-accent-ink active:scale-[.97]">자료 올리기</button>
      <UploadSheet open={up} onClose={() => setUp(false)} classroomId={user?.classroom_ids[0]} />
      <DateComparisons items={items} />
      {notices.length > 0 && (
        <section className="mt-5" aria-label="가정통신문">
          <h2 className="mb-2 px-1 text-footnote font-semibold text-ink2">가정통신문</h2>
          <ul className="overflow-hidden rounded-lg bg-card shadow-card [&>li+li]:border-t [&>li+li]:border-sep">
            {(moreNotice ? notices : notices.slice(0, FOLD)).map((d) => (
              <li key={d.id}>
                <Link to={`/teacher/class/${d.id}`} className="flex items-center gap-3 px-3 py-3 active:bg-fill">
                  <span className="grid size-9 shrink-0 place-items-center rounded-md bg-fill"><Icon name="document" className="size-5" /></span>
                  <span className="min-w-0 flex-1">
                    <b className="block truncate text-callout">{d.title}</b>
                    {d.status === "conflict_pending" ? (
                      <span className="text-caption font-semibold text-danger">게시 보류 · 다른 자료와 내용 확인 필요</span>
                    ) : <span className="text-caption text-ink2">{d.effective_from}부터</span>}
                  </span>
                  <Icon name="chevR" className="size-4 shrink-0 text-ink2" />
                </Link>
              </li>
            ))}
            {notices.length > FOLD && <li><button type="button" onClick={() => setMoreNotice((v) => !v)} className="h-11 w-full text-footnote font-semibold text-accent-ink">{moreNotice ? "접기" : `${notices.length - FOLD}개 더 보기`}</button></li>}
          </ul>
        </section>
      )}
      <QueryState queries={[q]} skeleton={3} errorTitle="일정을 불러오지 못했어요">
        {days.size === 0 ? (
          <div className="mt-6">
            <StateView kind="empty" audience="staff" title="이 기간에 등록된 일정이 없어요" sub={"원 자료에 일정이 올라오면\n여기에 보여요"} />
          </div>
        ) : (
          [...days].map(([date, items]) => (
            <section key={date} className="mt-5" aria-label={dateLabel(date)}>
              <h2 className="mb-2 px-1 text-footnote font-semibold text-ink2">{dateLabel(date)}</h2>
              <ul className="overflow-hidden rounded-lg bg-card shadow-card [&>li+li]:border-t [&>li+li]:border-sep">
                {items.map((i) => (
                  <li key={`${i.document_id}-${i.title}-${i.end_date ?? ""}`} className="px-3 py-3">
                    <b className="block break-keep text-callout font-semibold">{i.title}</b>
                    <span className="mt-0.5 block break-keep text-footnote text-ink2">
                      {i.end_date && i.end_date !== i.date ? `${dateLabel(i.end_date)}까지` : null}
                      {i.end_date && i.end_date !== i.date && place(i) ? ", " : null}
                      {place(i)}
                    </span>
                    <Link to={`/teacher/class/${i.document_id}`} className="mt-1 inline-block text-caption font-semibold text-accent-ink">
                      {i.document_title}
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          ))
        )}
      </QueryState>
    </div>
  );
}
