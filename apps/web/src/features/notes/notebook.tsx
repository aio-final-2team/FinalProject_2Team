import { useEffect, useRef } from "react";
import { useQueries } from "@tanstack/react-query";
import { Link, Navigate, useSearchParams } from "react-router";
import { loadInputId, notesQueryOptions, useNotes } from "@/api/notes";
import { loadCompose } from "./composeDraft";
import { useSession } from "@/app/session";
import { MealRepresentative } from "@/components/MealRepresentative";
import { QueryState } from "@/components/QueryState";
import { Card, CardHead, ListRow, rowsClass } from "@/components/Card";
import { Icon } from "@/components/Icon";
import { ScreenTop } from "@/components/ScreenTop";
import { COMMON_KEYS, dateLabel, itemLabel, noMd, todayKST, type DailyNote, type NoteItem } from "@/domain/notes";
import { NotebookCtx } from "./notebookCtx";
import { NotesPage } from "./NotesPage";
import { NotePhotos } from "./NotePhotos";

const WEEK = 7;
const LANDING_COUNT = 3;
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
const isSentToClass = (notes?: DailyNote[]) => !!notes?.length && notes.every((note) => note.status === "sent");
const dateOnly = new Intl.DateTimeFormat("ko-KR", { month: "long", day: "numeric", timeZone: "UTC" });

function classContent(notes: DailyNote[]) {
  const [first, ...others] = notes;
  if (!first || !isSentToClass(notes)) return { items: [], photos: [] };

  // 아이별로 수정된 줄은 반 전체에 같은 내용으로 보냈다고 볼 수 없다.
  const commonLines = (note: DailyNote) => new Map(note.content.items
    .filter((item) => COMMON_KEYS.includes(item.key) && item.source.type !== "request")
    .map((item): [string, NoteItem] => [JSON.stringify([item.key, item.label, noMd(item.value).trim()]), item]));
  const otherLines = others.map(commonLines);
  const items = [...commonLines(first)].filter(([key]) => otherLines.every((lines) => lines.has(key))).map(([, item]) => item);
  const photos = (first.photos ?? []).filter((photo) => others.every((note) =>
    note.photos?.some((other) => other.photo_id === photo.photo_id && other.caption === photo.caption)));
  return { items, photos };
}

export function NotebookPage() {
  const [params] = useSearchParams();
  if (params.get("tab") === "records") return <Navigate to="/teacher/records" replace />;
  if (params.get("view") === "today" || params.get("tab") === "notes") {
    return <NotebookCtx.Provider value={{ title: "알림장", top: null }}><NotesPage /></NotebookCtx.Provider>;
  }

  const date = params.get("sent");
  const sourceArchive = params.get("archive");
  if (validDate(date)) {
    return <SentDay date={date} archiveEnd={validDate(sourceArchive) ? sourceArchive : undefined} />;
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
  const sent = isSentToClass(list);
  /* 12/18 성주: 쓰다 만 내용(이 기기 임시 저장)이나 시작한 초안 작업이 있으면 '작성 중' */
  const draft = cid ? loadCompose(cid, today) : null;
  const writing = !!cid && (!!loadInputId(cid, today) || !!draft?.activities.trim() || !!draft?.supplies.trim() || !!draft?.activityItems.length || !!draft?.coverPhotoId);
  const status = !cid ? "담당 반이 없어요." : notes.isError ? "알림장을 불러오지 못했어요." : notes.isPending ? "불러오는 중이에요." :
    !list.length ? (writing ? "작성 중" : "작성 전") : sent ? "발송 완료" :
      list.some((note) => note.status === "sent") ? "일부 발송" :
        list.every((note) => note.status === "ready") ? "발송 준비 완료" : "검토 중";
  const className = user?.classrooms?.find((c) => c.id === cid)?.name;
  const action = cid && !notes.isError && !notes.isPending && !sent ? (list.length || writing ? "이어서 확인" : "알림장 만들기") : null;
  return (
    <div className="mx-auto grid max-w-[680px] gap-3 px-4 pb-10">
      <ScreenTop brand={false} title={archiveOnly ? "보낸 알림장" : "알림장"} sub={archiveOnly ? undefined : className}
        back={archiveOnly ? { to: notesPath, label: "알림장" } : undefined} />
      {!archiveOnly && (
        <Card aria-labelledby="today-note-title">
          <div className="flex items-center gap-3">
            <span className={`grid size-11 shrink-0 place-items-center rounded-lg ${sent && !notes.isError ? "bg-ok-tint text-ok" : "bg-tint text-accent-ink"}`}>
              <Icon name={sent && !notes.isError ? "check" : "document"} className="size-6" />
            </span>
            <div className="min-w-0 flex-1">
              <h2 id="today-note-title" className="text-footnote font-semibold text-ink2">오늘 알림장</h2>
              {sent && !notes.isError ? (
                <Link to={`${notesPath}?view=today`} aria-label="발송 완료, 오늘 발송 내역 관리"
                  className="flex min-h-8 items-center gap-0.5 text-headline font-bold text-ink">{status}<Icon name="chevR" className="size-4 text-ink3" /></Link>
              ) : <p className="text-headline font-bold">{status}</p>}
            </div>
            {action && (
              <Link to={`${notesPath}?view=today`}
                className="inline-flex h-11 shrink-0 items-center rounded-md bg-brand-fill px-4 text-callout font-bold text-on-brand transition-transform duration-100 active:scale-[.97]">
                {action}
              </Link>
            )}
            {cid && notes.isError && <button type="button" onClick={() => void notes.refetch()}
              className="h-11 shrink-0 rounded-md bg-tint px-4 text-callout font-bold text-accent-ink">다시 불러오기</button>}
          </div>
        </Card>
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
  const sent = days.filter((_, index) => isSentToClass(queries[index]?.data));
  const busy = queries.some((query) => query.isPending);
  const hasError = queries.some((query) => query.isError);

  const canRestorePosition = !!focusDate && sent.includes(focusDate);
  useEffect(() => {
    if (busy || !canRestorePosition) return;
    const link = listRef.current?.querySelector<HTMLElement>(`[data-note-date="${focusDate}"]`);
    link?.focus({ preventScroll: true });
    link?.scrollIntoView({ block: "nearest", inline: "nearest" });
  }, [busy, canRestorePosition, end, focusDate]);

  return (
    <Card aria-label="보낸 알림장" className={archiveOnly ? "" : "pt-1"}>
      {!archiveOnly && <CardHead title="보낸 알림장" more={cid ? { to: archivePath(), label: "전체 보기" } : undefined} />}
      {archiveOnly && cid && (
        <div className="-mt-2 flex items-center justify-between gap-2">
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
        /* 12/18 성주 '나': 알림장 첫 화면은 최근 3개, 나머지는 전체 보기 */
        <ul ref={listRef} className={rowsClass}>
          {(archiveOnly ? sent : sent.slice(0, LANDING_COUNT)).map((date) => (
            <li key={date}>
              <ListRow data-note-date={date} to={sentPath(date, archiveOnly ? end : undefined)} icon="document"
                title={<time dateTime={date}>{dateOnly.format(new Date(date))}</time>} />
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

function SentDay({ date, archiveEnd }: { date: string; archiveEnd?: string }) {
  const { user } = useSession();
  const cid = user?.classroom_ids[0];
  const notes = useNotes(cid, date);
  const sent = isSentToClass(notes.data);
  const { items, photos } = classContent(notes.data ?? []);
  const story = items.filter((item) => item.key === "day");
  const facts = items.filter((item) => item.key !== "day");
  return (
    <div className="mx-auto grid max-w-[680px] gap-3 px-4 pb-10">
      <ScreenTop brand={false} title="우리 반 알림장" sub={dateLabel(date)}
        back={archiveEnd ? { to: archivePath(archiveEnd, date), label: "보낸 알림장" } : { to: `${notesPath}?focus=${date}`, label: "알림장" }} />
      <QueryState queries={[notes]} errorTitle="보낸 알림장을 불러오지 못했어요">
        {sent ? (
          /* 12/18 성주: 보낸 알림장은 그날 보호자가 받은 알림장 그대로(아이별 개인 내용만 빼고). 학부모 알림장과 같은 순서: 사진 → 이야기 → 식단·준비물 → 급식 사진 */
          <Card className="grid gap-4 overflow-hidden">
            {photos.length > 0 && <NotePhotos photos={photos} />}
            {story.length > 0 && <div className="rounded-xl bg-g p-3.5">
              <p className="mb-1 text-footnote font-semibold text-ink2">오늘의 이야기</p>
              {story.map((item, index) => <p key={index} className="mt-1 whitespace-pre-line text-callout leading-relaxed">{noMd(item.value)}</p>)}
            </div>}
            {facts.length > 0 && <div>
              <dl className="grid gap-2 text-callout sm:grid-cols-2">
                {facts.map((item, index) => (
                  <div key={`${item.key}-${index}`} className="rounded-xl bg-tint px-3.5 py-3">
                    <dt className="font-display text-footnote font-bold text-accent-ink">{itemLabel(item)}</dt>
                    <dd className="mt-0.5 min-w-0 whitespace-pre-line leading-relaxed">{noMd(item.value)}</dd>
                  </div>
                ))}
              </dl>
              {facts.some((item) => item.key === "meal") && <MealRepresentative date={date} />}
            </div>}
            {!items.length && !photos.length && <p className="text-footnote text-ink2">반 전체에 같은 내용으로 보낸 항목이 없어요.</p>}
          </Card>
        ) : <p className="text-footnote text-ink2">이 날짜의 반 전체 발송 내역이 없어요.</p>}
      </QueryState>
    </div>
  );
}
