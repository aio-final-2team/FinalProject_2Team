import { useState } from "react";
import { Link } from "react-router";
import { UploadSheet } from "@/features/teacher/UploadSheet";
import { useCareRequests } from "@/api/care";
import { useCards } from "@/api/cards";
import { useDirectorNoteSummary, useOverview, type Overview } from "@/api/overview";
import { Icon } from "@/components/Icon";
import { QueryState } from "@/components/QueryState";
import { ScreenTop } from "@/components/ScreenTop";
import { fmtDateTime } from "@/domain/datetime";
import { dateLabel, todayKST } from "@/domain/notes";

const when = fmtDateTime;

type Task = NonNullable<Overview["document_tasks"]>[number];
const taskLine = (t: Task) => t.kind === "closed" && t.date ? `${dateLabel(t.date)}${t.end_date ? `~${dateLabel(t.end_date)}` : ""}을 쉬는 날로 정할까요?`
  : t.kind === "choose" ? `${t.what} · 맞는 쪽을 골라 주세요` : t.kind === "events" ? "자료에 적힌 일정을 확인해 주세요" : t.what ?? "자료를 다시 읽어야 해요";

/** 원장 현황 (API 21). 숫자를 누르면 받은함의 해당 목록으로 간다. */
export function OverviewPage() {
  const q = useOverview();
  const notes = useDirectorNoteSummary(todayKST());
  const [up, setUp] = useState(false);
  const care = useCareRequests(undefined, true);
  const o = q.data;
  /* 12/24 QA: 원장님 첫 화면에서 긴급 보고가 안 보였다. 받은함과 같은 목록에서 세어 맨 위에 둔다 */
  const reports = (useCards("review").data?.items ?? []).filter((c) => c.escalated).length;
  const careOpen = (care.data ?? []).filter((c) => c.status !== "completed").length;

  const tiles: { label: string; n: number; to: string; alert?: boolean }[] = o
    ? [
        { label: "미배정", n: o.unassigned, to: "/director/inbox?filter=unassigned" },
        { label: "대기 중", n: o.waiting, to: "/director/inbox?filter=review" },
        { label: "처리 기한 지남", n: o.delayed, to: "/director/inbox?filter=review&delayed=1", alert: o.delayed > 0 },
        { label: "오늘 끝낸 글", n: o.done_today, to: "/director/inbox?filter=done" },
      ]
    : [];

  return (
    <div className="mx-auto max-w-[960px] px-4 pb-10 lg:px-8">
      <ScreenTop title="현황" sub={`원 전체 · ${dateLabel(todayKST())}`} />
      <QueryState queries={[q]} skeleton={3} errorTitle="현황을 불러오지 못했어요">
        {o && (
          <>
            {!!o.menu_tasks?.missing.length && (
              <button type="button" onClick={() => setUp(true)} className="mt-3 w-full rounded-lg bg-card p-3 text-left shadow-card">
                <b className="block text-headline">다음 주 식단이 비어 있어요</b>
                <span className="text-footnote text-ink2">{o.menu_tasks.missing.map(dateLabel).join(" · ")} · 자료 올리기</span>
              </button>
            )}
            {o.menu_tasks?.documents.map(doc => (
              <Link key={doc.id} className="mt-3 block rounded-lg bg-card p-3 shadow-card" to={`/director/class/${doc.id}`}>
                <b className="block text-headline">식단을 확인해 주세요</b><span className="text-footnote text-ink2">{doc.title}</span>
              </Link>
            ))}
            {o.menu_tasks?.questions?.map(ask => (
              <Link key={ask.id} className="mt-3 block rounded-lg bg-card p-3 shadow-card" to={`/director/class/${ask.id}`}>
                <b className="block text-headline">알레르기 물음 {ask.count}개</b><span className="text-footnote text-ink2">{ask.title}</span>
              </Link>
            ))}
            {o.document_tasks?.map((task, i) => (
              <Link key={i} className="mt-3 block rounded-lg bg-card p-3 shadow-card" to={`/director/class/${task.id}`}>
                <b className="block text-headline">{taskLine(task)}</b><span className="text-footnote text-ink2">{task.kind === "closed" ? `${task.what} · ${task.title}` : task.title}</span>
              </Link>
            ))}
            {reports > 0 && (
              <Link to="/director/inbox?filter=review" className="mt-4 flex min-h-14 items-center gap-3 rounded-xl bg-urg-bg p-4 text-urg-fg active:scale-[.99]">
                <Icon name="urgent" className="size-5 shrink-0" />
                <b className="min-w-0 flex-1 text-headline">먼저 볼 원장 보고 {reports}건</b>
                <Icon name="chevR" className="size-4 shrink-0" />
              </Link>
            )}
            <ul className="mt-4 grid grid-cols-2 gap-2 lg:grid-cols-4 lg:gap-3">
              {tiles.map((t) => (
                <li key={t.label}>
                  <Link to={t.to} className={`block min-h-24 rounded-xl p-4 active:scale-[.98] ${t.alert ? "bg-urg-bg text-urg-fg" : "bg-card shadow-card"}`}>
                    <span className={`text-footnote font-semibold ${t.alert ? "opacity-90" : "text-ink2"}`}>{t.label}</span>
                    <b className="mt-1 block text-[32px] font-bold leading-none tabular-nums">{t.n}</b>
                  </Link>
                </li>
              ))}
            </ul>
            <p className="mt-2 px-1 text-footnote text-ink2">대기 중에는 확인 필요, 판단 필요, 보류한 글이 모두 들어 있어요. 받은함의 완료에는 지난 글도 함께 보여요.</p>

            <section className="mt-4 rounded-xl bg-card p-4 shadow-card">
              <div className="flex items-center gap-3">
                <span className="grid size-10 shrink-0 place-items-center rounded-md bg-tint text-accent-ink"><Icon name="document" className="size-5" /></span>
                <span className="min-w-0 flex-1">
                  <b className="block text-headline">학부모가 아직 확인하지 않은 완료 {o.completed_unconfirmed}건</b>
                  <span className="text-footnote text-ink2">최근 30일 동안 끝낸 요청이에요</span>
                </span>
              </div>
            </section>

            <h2 className="mb-2 mt-6 px-1 text-headline font-bold">운영 바로가기</h2>
            <div className="grid gap-3 lg:grid-cols-2">
            <Link to="/director/reviews" className="flex min-h-16 items-center gap-3 rounded-xl bg-card p-4 shadow-card active:scale-[.99]">
              <span className="grid size-10 shrink-0 place-items-center rounded-md bg-tint text-accent-ink"><Icon name="approve" className="size-5" /></span>
              <span className="min-w-0 flex-1"><b className="block text-headline">검토함</b><span className="text-footnote text-ink2">확인과 판단이 필요한 업무를 봐요</span></span>
              <Icon name="chevR" className="size-4 shrink-0 text-ink2" />
            </Link>
            <Link to="/director/calendar" className="flex min-h-16 items-center gap-3 rounded-xl bg-card p-4 shadow-card active:scale-[.99]">
              <span className="grid size-10 shrink-0 place-items-center rounded-md bg-tint text-accent-ink"><Icon name="clock" className="size-5" /></span>
              <span className="min-w-0 flex-1"><b className="block text-headline">원 일정</b><span className="text-footnote text-ink2">확정할 일정과 쉬는 날을 확인해요</span></span>
              <Icon name="chevR" className="size-4 shrink-0 text-ink2" />
            </Link>
            <button type="button" onClick={() => setUp(true)} className="flex min-h-16 w-full items-center gap-3 rounded-xl bg-card p-4 text-left shadow-card active:scale-[.99]">
              <span className="grid size-10 shrink-0 place-items-center rounded-md bg-tint text-accent-ink"><Icon name="document" className="size-5" /></span>
              <span className="min-w-0 flex-1">
                <b className="block text-headline">자료 올리기</b>
                <span className="text-footnote text-ink2">통신문, 식단표, 일정, 운영 규정을 원 전체에 올려요</span>
              </span>
              <Icon name="chevR" className="size-4 shrink-0 text-ink2" />
            </button>
            <Link to="/director/notices" className="flex min-h-16 items-center gap-3 rounded-xl bg-card p-4 shadow-card active:scale-[.99]">
              <span className="grid size-10 shrink-0 place-items-center rounded-md bg-tint text-accent-ink"><Icon name="document" className="size-5" /></span>
              <span className="min-w-0 flex-1">
                <b className="block text-headline">올린 자료</b>
                <span className="text-footnote text-ink2">올린 통신문, 식단표, 일정, 운영 규정을 다시 봐요</span>
              </span>
              <Icon name="chevR" className="size-4 shrink-0 text-ink2" />
            </Link>
            <Link to="/director/care" className="flex min-h-16 items-center gap-3 rounded-xl bg-card p-4 shadow-card active:scale-[.99]">
              <span className="grid size-10 shrink-0 place-items-center rounded-md bg-tint text-accent-ink"><Icon name="medication" className="size-5" /></span>
              <span className="min-w-0 flex-1">
                <b className="block text-headline">귀가·투약 대기 {careOpen}건</b>
                <span className="text-footnote text-ink2">담임이 확인하고 완료하는 요청이에요</span>
              </span>
              <Icon name="chevR" className="size-4 shrink-0 text-ink2" />
            </Link>

            <Link to="/director/class-consents" className="flex min-h-16 items-center gap-3 rounded-xl bg-card p-4 shadow-card active:scale-[.99]">
              <span className="grid size-10 shrink-0 place-items-center rounded-md bg-tint text-accent-ink"><Icon name="document" className="size-5" /></span>
              <span className="min-w-0 flex-1">
                <b className="block text-headline">보호자 동의 현황</b>
                <span className="text-footnote text-ink2">반별로 아이마다 필수 동의를 확인해요</span>
              </span>
              <Icon name="chevR" className="size-4 shrink-0 text-ink2" />
            </Link>
            <Link to="/director/join-requests" className="flex min-h-16 items-center gap-3 rounded-xl bg-card p-4 shadow-card active:scale-[.99]">
              <span className="grid size-10 shrink-0 place-items-center rounded-md bg-tint text-accent-ink"><Icon name="profile" className="size-5" /></span>
              <span className="min-w-0 flex-1"><b className="block text-headline">보호자 연결 요청</b><span className="text-footnote text-ink2">아이와 보호자 연결을 확인해요</span></span>
              <Icon name="chevR" className="size-4 shrink-0 text-ink2" />
            </Link>
            </div>
            <UploadSheet open={up} onClose={() => setUp(false)} />

            <h2 className="mb-2 mt-6 px-1 text-footnote font-semibold text-ink2">담당 다시 정하기 기록</h2>
            {o.reassignments.length ? (
              <ul className="overflow-hidden rounded-xl bg-card shadow-card [&>li+li]:border-t [&>li+li]:border-sep">
                {o.reassignments.map((r, i) => (
                  <li key={i} className="px-3 py-3">
                    <b className="block text-callout">{r.reason}</b>
                    <span className="text-caption text-ink2">{when(r.at)}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="rounded-xl bg-card p-4 text-center text-callout text-ink2 shadow-card">아직 담당을 바꾼 기록이 없어요</p>
            )}

            <h2 className="mb-2 mt-6 px-1 text-footnote font-semibold text-ink2">AI 평가 결과</h2>
            {o.eval.length ? (
              <ul className="overflow-hidden rounded-xl bg-card shadow-card [&>li+li]:border-t [&>li+li]:border-sep">
                {o.eval.map((e, i) => (
                  <li key={i} className="flex items-center justify-between gap-3 px-3 py-3">
                    <span className="min-w-0"><b className="block truncate text-callout">{e.suite}</b><span className="text-caption text-ink2">{when(e.started_at)}</span></span>
                    <b className="shrink-0 text-callout tabular-nums">{e.passed}/{e.total}</b>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="rounded-xl bg-card p-4 text-center text-callout text-ink2 shadow-card">아직 평가 결과가 없어요</p>
            )}

            <section aria-labelledby="director-notes-heading" className="mt-6 rounded-xl bg-card p-4 shadow-card">
              <h2 id="director-notes-heading" className="text-headline font-bold">원 전체 오늘 알림장</h2>
              {notes.isPending ? <p className="mt-2 text-footnote text-ink2" role="status">현황을 불러오는 중이에요</p>
                : notes.isError ? <div className="mt-2 flex items-center justify-between gap-3 text-footnote text-ink2" role="alert"><span>알림장 현황을 불러오지 못했어요</span><button type="button" className="min-h-11 shrink-0 font-semibold text-accent-ink" onClick={() => void notes.refetch()}>다시 시도</button></div>
                : <>
                  <p className="mt-1 text-footnote text-ink2">오늘 초안이 만들어진 아이 {notes.data.total}명 기준</p>
                  <dl className="mt-3 grid grid-cols-2 gap-2 sm:grid-cols-4">
                    {[["보냄", notes.data.sent], ["확인 필요", notes.data.needsCheck], ["보내기 전", notes.data.ready], ["초안", notes.data.draft]].map(([label, count]) => (
                      <div key={label} className="rounded-lg bg-fill p-3"><dt className="text-footnote text-ink2">{label}</dt><dd className="mt-1 text-title2 font-bold tabular-nums">{count}</dd></div>
                    ))}
                  </dl>
                  <p className="mt-2 text-footnote text-ink2">내용 확인과 발송은 담당 선생님이 진행해요.</p>
                </>}
            </section>
          </>
        )}
      </QueryState>
    </div>
  );
}
