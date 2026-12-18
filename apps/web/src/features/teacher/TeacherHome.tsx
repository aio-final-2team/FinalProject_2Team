import { useState } from "react";
import { Link } from "react-router";
import { useCards } from "@/api/cards";
import { useCareRequests, type CareItem } from "@/api/care";
import { useClassPhotos } from "@/api/classPhotos";
import { useClassroomConsents } from "@/api/consents";
import { usePosts } from "@/api/feed";
import { useNextMeal } from "@/api/meals";
import { useChildren, useNotes } from "@/api/notes";
import { BUSY_LABEL, kstDay, kstHm, useBusyBlocks } from "@/api/staff";
import { useSession } from "@/app/session";
import { SHOW_OPTIONAL_FEATURES } from "@/config/features";
import "./teacherHome.css";
import { ChildAvatar } from "@/components/ChildAvatar";
import { Sheet } from "@/components/Sheet";
import { BellLink } from "@/components/BellLink";
import { Icon } from "@/components/Icon";
import { QueryState } from "@/components/QueryState";
import { dateLabel, todayKST } from "@/domain/notes";

const careTime = (item: CareItem) => item.type === "medication" ? item.medication_time : item.pickup_time;
const careLabel = (item: CareItem) => item.type === "medication" ? "투약" : "하원";

export function TeacherHome() {
  const { user } = useSession();
  const cid = user?.classroom_ids[0];
  const date = todayKST();
  const kids = useChildren(cid);
  const notes = useNotes(cid, date);
  const inbox = useCards("review");
  const care = useCareRequests(cid);
  const photos = useClassPhotos(cid ?? "", date);
  const [recordOpen, setRecordOpen] = useState(false);

  const className = user?.classrooms?.find((c) => c.id === cid)?.name ?? "우리 반";
  const children = kids.data ?? [];
  const urgent = (inbox.data?.items ?? []).filter((c) => c.risk === "urgent");
  const firstUrgent = urgent[0];
  const openCare = (care.data ?? [])
    .filter((c) => c.status === "received" || c.status === "assigned")
    .sort((a, b) => (careTime(a) ?? "99").localeCompare(careTime(b) ?? "99"));
  const visibleCare = openCare.slice(0, 3);
  const faceReviewCount = new Set((photos.day.data?.review ?? []).map((face) => face.photo_id)).size;
  const noteList = notes.data ?? [];
  const notesToReview = noteList.filter((note) => note.status !== "sent");

  return (
    <div className="teacher-home min-h-dvh bg-page pb-32 lg:pb-10">
      <header className="mx-auto flex max-w-[680px] items-center justify-between gap-2 px-4 pb-3 pt-[max(16px,env(safe-area-inset-top))]">
        <div className="min-w-0">
          <h1 className="break-words font-display text-[24px] font-bold leading-tight">{className}</h1>
          <p className="mt-1 text-footnote text-ink2">{dateLabel(date)}{kids.data && ` · 아이 ${children.length}명`}</p>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <button type="button" onClick={() => setRecordOpen(true)} className="inline-flex min-h-11 items-center gap-1 rounded-full bg-card px-3 text-footnote font-bold shadow-card">
            <Icon name="plus" className="size-4" /> 기록
          </button>
          <BellLink to="/teacher/notifications" />
        </div>
      </header>

      <main className="mx-auto grid max-w-[680px] gap-3 px-4">
        {firstUrgent && (
          <section aria-label="긴급 문의" className="rounded-[20px] bg-[var(--home-safe-bg)] p-3.5 text-[var(--home-safe-fg)]">
            <p className="text-caption font-bold">긴급 문의{urgent.length > 1 && ` ${urgent.length}건`}</p>
            <h2 className="mt-1 text-headline font-bold">{firstUrgent.title}</h2>
            {firstUrgent.urgentReason && <p className="mt-1 text-footnote opacity-80">{firstUrgent.urgentReason}</p>}
            <Link to={`/teacher/inbox/${firstUrgent.id}`} className="mt-2 flex min-h-11 items-center justify-center rounded-xl bg-[var(--home-safe-btn)] text-footnote font-bold text-[var(--home-safe-btn-fg)]">
              문의 확인하기
            </Link>
          </section>
        )}

        {visibleCare.length > 0 && (
          <section aria-labelledby="home-care-title" className="rounded-[20px] bg-card p-3.5 shadow-card">
            <div className="flex items-center justify-between gap-2">
              <h2 id="home-care-title" className="text-headline font-bold">오늘 케어 <span className="tabular-nums">{openCare.length}</span></h2>
              <Link to="/teacher/care" className="inline-flex min-h-11 items-center px-1 text-footnote font-bold text-accent-ink">전체 보기</Link>
            </div>
            {care.isError && <p className="pb-2 text-footnote text-ink2" role="status">마지막으로 불러온 요청이에요.</p>}
            <ul className="grid grid-cols-3 gap-1.5">
              {visibleCare.map((item) => {
                const time = careTime(item);
                const params = new URLSearchParams({ type: item.type, request: item.id });
                return (
                  <li key={item.id} className="min-w-0">
                    <Link to={`/teacher/care?${params}`} className="grid h-full min-h-14 content-start gap-0.5 rounded-xl bg-fill px-2 py-2">
                      <span className="text-callout font-bold tabular-nums">{time ?? "시간 미정"}</span>
                      <span className="break-words text-footnote">{item.child_name ? `${item.child_name} · ` : ""}{careLabel(item)}</span>
                      {item.unregistered_pickup && <span className="text-caption font-semibold text-danger">미등록 인계자</span>}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </section>
        )}

        <section aria-labelledby="home-children-title" className="rounded-[20px] bg-card p-3.5 shadow-card">
          <h2 id="home-children-title" className="mb-2 text-headline font-bold">아이들</h2>
          <QueryState queries={[kids]} skeleton={2} errorTitle="아이 목록을 불러오지 못했어요">
            {children.length > 0 ? (
              <ul className="grid grid-cols-5 gap-1.5">
                {children.map((child) => (
                  <li key={child.id} className="min-w-0">
                    <Link to="/teacher/records" state={{ childId: child.id }} className="grid min-h-16 justify-items-center gap-1 rounded-xl px-1 py-1.5 text-center hover:bg-fill focus-visible:bg-fill">
                      <ChildAvatar name={child.display_name} photo={child.profile_photo} size={36} />
                      <span className="max-w-full break-words text-footnote font-semibold">{child.display_name}</span>
                    </Link>
                  </li>
                ))}
              </ul>
            ) : <p className="text-footnote text-ink2">우리 반에 등록된 아이가 없어요.</p>}
          </QueryState>
        </section>

        {visibleCare.length === 0 && (
          <Link to="/teacher/care" className="flex min-h-11 items-center justify-between gap-2 rounded-[20px] bg-card px-3.5 py-2 text-footnote font-bold shadow-card">
            <span>오늘 케어 내역</span>
            {care.isError && <span className="font-normal text-danger">요청을 불러오지 못했어요</span>}
            <Icon name="chevR" className="size-4 text-ink2" />
          </Link>
        )}

        {SHOW_OPTIONAL_FEATURES && faceReviewCount > 0 && (
          <Link to="/teacher/photos?tab=faces" className="flex min-h-11 items-center justify-between gap-2 rounded-[20px] bg-card px-3.5 py-2 text-footnote shadow-card">
            <span><b className="block text-callout">오늘 사진</b>아이 확인이 필요한 사진 {faceReviewCount}장</span>
            <Icon name="chevR" className="size-4 text-ink2" />
          </Link>
        )}

        {notesToReview.length > 0 && (
          <Link to="/teacher/notes" className="flex min-h-11 items-center justify-between gap-2 rounded-[20px] bg-card px-3.5 py-2 text-footnote shadow-card">
            <span><b className="block text-callout">오늘 알림장</b>발송 전 {notesToReview.length}명</span>
            <Icon name="chevR" className="size-4 text-ink2" />
          </Link>
        )}

        <details className="overflow-hidden rounded-[20px] bg-card shadow-card">
          <summary className="min-h-11 cursor-pointer px-3.5 py-3 text-callout font-bold">우리 반 운영</summary>
          <ul>
            <Row to="/teacher/calendar" label="원 일정" text="가정통신문과 일정을 확인해요" />
            <MealRow date={date} />
            <BusyRow date={date} />
            <ConsentRow cid={cid} />
            <FeedRow date={date} orgId={user?.org_id} />
          </ul>
        </details>
      </main>

      <Sheet open={recordOpen} onClose={() => setRecordOpen(false)} title="기록">
        <Link to="/teacher/records" className="flex min-h-11 items-center gap-2 rounded-xl bg-fill px-3 text-callout font-bold">
          <Icon name="write" className="size-4" /> 관찰 기록
        </Link>
        {SHOW_OPTIONAL_FEATURES && (
          <Link to="/teacher/photos" className="flex min-h-11 items-center gap-2 rounded-xl bg-fill px-3 text-callout font-bold">
            <Icon name="photo" className="size-4" /> 사진 올리기
          </Link>
        )}
        <button type="button" onClick={() => setRecordOpen(false)} className="min-h-11 text-footnote font-semibold text-ink2">닫기</button>
      </Sheet>
    </div>
  );
}

function Row({ to, label, text, right }: { to: string; label: string; text: string; right?: string }) {
  return (
    <li className="border-t border-sep first:border-t-0">
      <Link to={to} className="flex min-h-14 items-center gap-3 px-4 py-3 active:bg-g">
        <b className="w-20 shrink-0 text-callout">{label}</b>
        <span className="min-w-0 flex-1 truncate text-footnote text-ink2">{text}</span>
        {right && <b className="shrink-0 text-callout tabular-nums">{right}</b>}
        <Icon name="chevR" className="size-4 shrink-0 text-ink2" />
      </Link>
    </li>
  );
}

function MealRow({ date }: { date: string }) {
  const meal = useNextMeal(date).data;
  return <Row to="/teacher/class" label={meal && !meal.today ? `${meal.label} 식단` : "오늘 식단"} text={meal ? [meal.lunch, meal.snack].filter(Boolean).join(" · ") : "식단표를 열어 확인해요"} />;
}

function BusyRow({ date }: { date: string }) {
  const q = useBusyBlocks(date, date);
  const today = (q.data ?? []).filter((b) => kstDay(b.start_at) === date).sort((a, b) => a.start_at.localeCompare(b.start_at));
  const first = today[0];
  return <Row to="/teacher/busy" label="바쁜 시간" text={first ? `${kstHm(first.start_at)}–${kstHm(first.end_at)} ${BUSY_LABEL[first.kind]}${today.length > 1 ? ` 외 ${today.length - 1}개` : ""}` : "상담 받을 수 없는 시간을 정해요"} />;
}

function ConsentRow({ cid }: { cid?: string }) {
  const q = useClassroomConsents(cid);
  const all = q.data ?? [];
  const done = all.filter((c) => c.complete).length;
  return <Row to="/teacher/class-consents" label="보호자 동의" text={all.length && done < all.length ? `아직 ${all.length - done}명이 남았어요` : "필수 동의를 마친 아이"} right={q.data ? `${done}/${all.length}명` : undefined} />;
}

/** 원 소식: 필요할 때 원 전체에 게시하는 보조 영역(03 기준) */
function FeedRow({ date, orgId }: { date: string; orgId?: string }) {
  const posts = usePosts(orgId ? { kind: "org", id: orgId } : undefined);
  const todayPosts = (posts.data ?? []).filter((p) => p.status === "published" && kstDay(p.created_at) === date).length;
  return <Row to="/teacher/feed" label="원 소식" text={todayPosts ? `오늘 새 글 ${todayPosts}개` : "원 전체 이야기·앨범"} />;
}
