import { useEffect, useRef } from "react";
import { useQueries } from "@tanstack/react-query";
import { Link, Navigate, useSearchParams } from "react-router";
import { notesQueryOptions, useChildren, useNotes } from "@/api/notes";
import { useSession } from "@/app/session";
import { QueryState } from "@/components/QueryState";
import { ScreenTop } from "@/components/ScreenTop";
import { dateLabel, noMd, todayKST } from "@/domain/notes";
import { NotebookCtx } from "./notebookCtx";
import { NotesPage } from "./NotesPage";
import { NotePhotos } from "./NotePhotos";

const WEEK = 7;
const notesPath = "/teacher/notes";
const shift = (date: string, days: number) => {
  const value = new Date(`${date}T00:00:00Z`);
  value.setUTCDate(value.getUTCDate() + days);
  return value.toISOString().slice(0, 10);
};
const archivePath = (end?: string, focus?: string) => `${notesPath}?view=archive${end ? `&end=${end}` : ""}${focus ? `&focus=${focus}` : ""}`;
const sentPath = (date: string, archiveEnd?: string) => `${notesPath}?sent=${date}${archiveEnd ? `&archive=${archiveEnd}` : ""}`;
const validDate = (date: string | null): date is string =>
  !!date && /^\d{4}-\d{2}-\d{2}$/.test(date) && !Number.isNaN(Date.parse(date)) && date <= todayKST() && shift(date, 0) === date;

export function NotebookPage() {
  const [params] = useSearchParams();
  if (params.get("tab") === "records") return <Navigate to="/teacher/records" replace />;
  if (params.get("view") === "today" || params.get("tab") === "notes") {
    return <NotebookCtx.Provider value={{ title: "알림장", top: null }}><NotesPage /></NotebookCtx.Provider>;
  }

  const date = params.get("sent");
  const sourceArchive = params.get("archive");
  if (validDate(date)) {
    return <SentDay date={date} noteId={params.get("note")} archiveEnd={validDate(sourceArchive) ? sourceArchive : undefined} />;
  }
  const end = params.get("end");
  const focus = params.get("focus");
  return <NoteLanding archiveOnly={params.get("view") === "archive"} archiveEnd={validDate(end) ? end : undefined}
    focusDate={validDate(focus) ? focus : undefined} />;
}

function NoteLanding({ archiveOnly, archiveEnd, focusDate }: { archiveOnly: boolean; archiveEnd?: string; focusDate?: string }) {
  const { user } = useSession();
  const cid = user?.classroom_ids[0];
  const today = todayKST();
  const notes = useNotes(archiveOnly ? undefined : cid, today);
  const list = notes.data ?? [];
  const sentCount = list.filter((note) => note.status === "sent").length;
  const drafts = list.length - sentCount;
  const status = !cid ? "담당 반이 없어요." : notes.isError ? "알림장을 불러오지 못했어요." : notes.isPending ? "불러오는 중이에요." :
    !list.length ? "오늘 알림장을 만들 수 있어요." :
      !drafts ? `${sentCount}명에게 보냈어요.` :
        sentCount ? `${sentCount}명에게 보냈어요. ${drafts}명 남았어요.` : `보내기 전 알림장 ${drafts}명`;
  return (
    <div className="mx-auto grid max-w-[680px] gap-3 px-4 pb-10">
      <ScreenTop brand={false} title={archiveOnly ? "보낸 알림장" : "알림장"}
        back={archiveOnly ? { to: notesPath, label: "알림장" } : undefined} />
      {!archiveOnly && (
        <section aria-labelledby="today-note-title" className="rounded-[20px] bg-card p-4 shadow-card">
          <h2 id="today-note-title" className="text-headline font-bold">오늘 알림장</h2>
          <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
            <p className="text-callout font-semibold">{status}</p>
            {cid && !notes.isError && !notes.isPending && (
              <Link to={list.length && !drafts ? sentPath(today) : `${notesPath}?view=today`}
                className="inline-flex min-h-11 items-center rounded-xl bg-tint px-3 text-footnote font-bold text-accent-ink">
                {list.length && !drafts ? "보낸 내용 보기" : list.length ? "이어서 확인" : "알림장 만들기"}
              </Link>
            )}
            {cid && notes.isError && <button type="button" onClick={() => void notes.refetch()}
              className="min-h-11 rounded-xl bg-tint px-3 text-footnote font-bold text-accent-ink">다시 불러오기</button>}
          </div>
        </section>
      )}
      <SentArchive cid={cid} today={today} archiveOnly={archiveOnly} end={archiveOnly && archiveEnd ? archiveEnd : today} focusDate={focusDate} />
    </div>
  );
}

function SentArchive({ cid, today, archiveOnly, end, focusDate }: { cid?: string; today: string; archiveOnly: boolean; end: string; focusDate?: string }) {
  const listRef = useRef<HTMLUListElement>(null);
  const days = cid ? Array.from({ length: WEEK }, (_, index) => shift(end, -index)) : [];
  // 목록 API는 날짜별로 읽고 작성 화면과 같은 캐시를 쓴다.
  const queries = useQueries({ queries: days.map((date) => notesQueryOptions(cid, date)) });
  const sent = days.map((date, index) => ({
    date, count: queries[index]?.data?.filter((note) => note.status === "sent").length ?? 0,
  })).filter((day) => day.count > 0);
  const busy = queries.some((query) => query.isPending);
  const hasError = queries.some((query) => query.isError);

  const canRestorePosition = !!focusDate && sent.some(({ date }) => date === focusDate);
  useEffect(() => {
    if (busy || !canRestorePosition) return;
    const link = listRef.current?.querySelector<HTMLElement>(`[data-note-date="${focusDate}"]`);
    link?.focus({ preventScroll: true });
    link?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [busy, canRestorePosition, end, focusDate]);

  return (
    <section aria-label="보낸 알림장" className="min-w-0 rounded-[20px] bg-card p-4 shadow-card">
      {!archiveOnly && (
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-headline font-bold">보낸 알림장</h2>
          {cid && <Link to={archivePath()} className="inline-flex min-h-11 items-center text-footnote font-bold text-accent-ink">전체 보기</Link>}
        </div>
      )}
      {archiveOnly && cid && (
        <div className="flex items-center justify-between gap-2">
          <Link to={archivePath(shift(end, -WEEK))} className="inline-flex min-h-11 items-center px-1 text-footnote font-bold text-accent-ink">이전 주</Link>
          <span className="text-center text-caption text-ink2">{dateLabel(days[WEEK - 1])} – {dateLabel(end)}</span>
          {end < today ? (
            <Link to={archivePath(shift(end, WEEK) < today ? shift(end, WEEK) : today)}
              className="inline-flex min-h-11 items-center px-1 text-footnote font-bold text-accent-ink">다음 주</Link>
          ) : <span aria-disabled="true" className="px-1 text-footnote text-ink2">다음 주</span>}
        </div>
      )}
      {busy && <p role="status" className="py-2 text-footnote text-ink2">보낸 알림장을 불러오는 중이에요.</p>}
      {hasError && (
        <div className="flex items-center justify-between gap-2 text-footnote text-ink2">
          <p>일부 날짜를 불러오지 못했어요.</p>
          <button type="button" onClick={() => queries.forEach((query) => query.isError && void query.refetch())}
            className="min-h-11 font-bold text-accent-ink">다시 불러오기</button>
        </div>
      )}
      {!busy && !hasError && !sent.length && <p className="py-2 text-footnote text-ink2">
        {cid ? "이 기간에 보낸 알림장이 없어요." : "담당 반이 없어요."}
      </p>}
      {sent.length > 0 && (
        <ul ref={listRef} className={archiveOnly ? "grid gap-2" : "grid auto-cols-[min(72%,12rem)] grid-flow-col gap-2 overflow-x-auto pb-2 snap-x"}>
          {sent.map(({ date, count }) => (
            <li key={date} className="snap-start">
              <Link data-note-date={date} to={sentPath(date, archiveOnly ? end : undefined)} className="grid min-h-20 content-center gap-1 rounded-xl bg-fill px-3 py-2">
                <time dateTime={date} className="text-callout font-bold">{dateLabel(date)}</time>
                <span className="text-footnote text-ink2">{count}명 발송</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function SentDay({ date, noteId, archiveEnd }: { date: string; noteId: string | null; archiveEnd?: string }) {
  const { user } = useSession();
  const cid = user?.classroom_ids[0];
  const notes = useNotes(cid, date);
  const children = useChildren(cid);
  const sent = (notes.data ?? []).filter((note) => note.status === "sent");
  const selected = sent.find((note) => note.id === noteId);
  const name = (childId: string) => children.data?.find((child) => child.id === childId)?.display_name ?? "아이 알림장";
  return (
    <div className="mx-auto grid max-w-[680px] gap-3 px-4 pb-10">
      <ScreenTop brand={false} title={selected ? name(selected.child_id) : "보낸 알림장"} sub={dateLabel(date)}
        back={noteId
          ? { to: sentPath(date, archiveEnd), label: "보낸 알림장" }
          : { to: archiveEnd ? archivePath(archiveEnd, date) : `${notesPath}?focus=${date}`, label: "알림장" }} />
      <QueryState queries={[notes]} errorTitle="보낸 알림장을 불러오지 못했어요">
        {selected ? (
          <article className="grid gap-3 rounded-2xl bg-card p-4 shadow-card">
            {!!selected.photos?.length && <NotePhotos photos={selected.photos} />}
            {selected.content.items.length ? <dl className="grid gap-3">
              {selected.content.items.map((item, index) => (
                <div key={`${item.key}-${index}`}>
                  <dt className="text-footnote font-bold text-ink2">{item.label}</dt>
                  <dd className="whitespace-pre-line text-callout">{noMd(item.value)}</dd>
                </div>
              ))}
            </dl> : <p className="text-footnote text-ink2">표시할 내용이 없어요.</p>}
            {date === todayKST() && <Link to={`${notesPath}/${encodeURIComponent(selected.id)}`}
              className="inline-flex min-h-11 items-center text-footnote font-bold text-accent-ink">오늘 보낸 내용 관리</Link>}
          </article>
        ) : noteId ? <p className="text-footnote text-ink2">보낸 알림장을 찾지 못했어요.</p> : sent.length ? (
          <ul className="overflow-hidden rounded-2xl bg-card shadow-card">
            {sent.map((note) => (
              <li key={note.id} className="[&+&]:border-t [&+&]:border-sep">
                <Link to={`${sentPath(date, archiveEnd)}&note=${encodeURIComponent(note.id)}`} className="flex min-h-11 items-center justify-between gap-2 px-4 py-2 text-callout font-semibold">
                  {name(note.child_id)}
                  <span className="text-footnote text-accent-ink">내용 보기</span>
                </Link>
              </li>
            ))}
          </ul>
        ) : <p className="text-footnote text-ink2">이 날짜에 보낸 알림장이 없어요.</p>}
      </QueryState>
    </div>
  );
}
