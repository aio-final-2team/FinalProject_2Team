import { Link } from "react-router";
import type { ReactNode } from "react";
import { useCards } from "@/api/cards";
import { useCareRequests } from "@/api/care";
import { useClassPhotos } from "@/api/classPhotos";
import { useClassroomConsents } from "@/api/consents";
import { usePosts } from "@/api/feed";
import { useNextMeal } from "@/api/meals";
import { useChildren, useNotes } from "@/api/notes";
import { BUSY_LABEL, kstDay, kstHm, useBusyBlocks } from "@/api/staff";
import { useSession } from "@/app/session";
import { SHOW_OPTIONAL_FEATURES } from "@/config/features";
import { useRecords } from "@/features/records/store";
import { loadCompose } from "@/features/notes/composeDraft";
import { AuthPhoto } from "@/components/AuthPhoto";
import { MainLogo, SymbolMark } from "@/components/Brand";
import { BellLink } from "@/components/BellLink";
import { Icon } from "@/components/Icon";
import { QueryState } from "@/components/QueryState";
import { dateLabel, todayKST } from "@/domain/notes";

// TODO(#368): 반 이름 API가 오면 실제 값으로 교체한다(디코 12/02 요청).
const CLASS_NAME = "별빛반";
const STEPS = ["사진", "활동", "초안", "확인", "보냄"] as const;

/**
 * 교사 홈 (12/02 정보 구조 시안).
 * 원칙: 아래 탭에 있는 것(알림장·관찰 기록·받은함·AI에게 묻기)은 짧게, 홈에서만 열 수 있는 것은 크게.
 * 순서: 오늘 → 투약·귀가(급하면 크게) → 오늘 알림장(관찰 기록 포함) → 우리 반 살림(사진·원 소식, 식단, 바쁜 시간, 동의 현황).
 * 숫자는 서버 값으로만 그린다.
 */
export function TeacherHome() {
  const { user } = useSession();
  const cid = user?.classroom_ids[0];
  const date = todayKST();
  const kids = useChildren(cid);
  const notes = useNotes(cid, date);
  const inbox = useCards("review");
  const { records } = useRecords(cid, date);
  const care = useCareRequests(cid);

  const total = kids.data?.length ?? 0;
  const recorded = (kids.data ?? []).filter((k) => records[k.id]?.length).length;

  /* 투약·귀가(+긴급 문의): 선생님 확인이 필요한 것만 줄로 */
  const open = (care.data ?? []).filter((c) => c.status !== "completed" && c.status !== "rejected");
  const med = open.filter((c) => c.type === "medication" && c.next_action === "confirm");
  const strange = open.filter((c) => c.type === "pickup" && c.unregistered_pickup);
  const pickup = open.filter((c) => c.type === "pickup" && c.next_action === "confirm" && !c.unregistered_pickup);
  const urgent = (inbox.data?.items ?? []).filter((c) => c.risk === "urgent");
  const names = (xs: { child_name?: string }[]) => [...new Set(xs.map((x) => x.child_name).filter(Boolean))].slice(0, 3).join(" · ");
  const rows = [
    med.length > 0 && { key: "med", label: `투약 확인 ${med.length}`, sub: names(med) || "약과 먹일 시간을 확인해요", to: "/teacher/care" },
    strange.length > 0 && { key: "strange", label: `등록 안 된 보호자 귀가 ${strange.length}`, sub: names(strange) || "데리러 오는 분을 확인해요", to: "/teacher/care" },
    pickup.length > 0 && { key: "pickup", label: `귀가 확인 ${pickup.length}`, sub: names(pickup) || "귀가 방법이 바뀌었어요", to: "/teacher/care" },
    urgent.length > 0 && { key: "urgent", label: `긴급 문의 ${urgent.length}`, sub: [...new Set(urgent.map((c) => c.urgentReason).filter(Boolean))].join(" · ") || "받은함에서 답해 주세요", to: `/teacher/inbox/${urgent[0]?.id}` },
  ].filter(Boolean) as { key: string; label: string; sub: string; to: string }[];
  const careFirst = med.length + strange.length + pickup.length > 0;

  /* 오늘 알림장 단계: 사진 → 활동 → 초안 → 확인 → 보냄 */
  const photos = useClassPhotos(cid ?? "", date);
  const photoItems = (photos.day.data?.items ?? []).filter((p) => p.status !== "removed");
  const list = notes.data ?? [];
  const c = { needs_check: 0, draft: 0, ready: 0, sent: 0 };
  list.forEach((n) => c[n.status]++);
  const allSent = list.length > 0 && c.sent === list.length;
  const allReady = list.length > 0 && c.ready === list.length;
  const draft = cid ? loadCompose(cid, date) : null;
  const started = !!(draft?.activities.trim() || draft?.activityItems?.length);
  const step = allSent ? 5 : list.length ? (allReady ? 4 : 3) : started ? 2 : photoItems.length ? 1 : 0;
  const sentAt = list.find((n) => n.sent_at)?.sent_at;
  const note = [
    { title: "아직 시작 전", sub: "사진부터 올려도 되고, 활동을 바로 적어도 돼요", action: "알림장 만들기" },
    { title: "만드는 중", sub: `사진 ${photoItems.length}장을 올렸어요. 다음은 활동 고르기`, action: "이어서 만들기" },
    { title: "만드는 중", sub: "활동을 적었어요. 다음은 아이별 초안 만들기", action: "이어서 만들기" },
    c.needs_check ? { title: "확인하는 중", sub: `먼저 확인할 알림장이 ${c.needs_check}개 있어요`, action: `${c.needs_check}명 확인하기` } : { title: "확인하는 중", sub: `확인 ${c.ready}/${list.length}명`, action: "초안 확인하기" },
    { title: "보낼 준비 끝", sub: `${list.length}명에게 보낼 준비가 끝났어요`, action: "알림장 보내기" },
    { title: "보냈어요", sub: `${c.sent}가정에 보냈어요${sentAt ? ` · ${new Date(sentAt).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false })}` : ""}`, action: "보낸 알림장 보기" },
  ][step];

  return (
    <div className="min-h-full pb-32 lg:pb-10">
      <header className="bg-card px-4 pt-[max(10px,env(safe-area-inset-top))]">
        <div className="mx-auto flex h-14 max-w-[680px] items-center justify-between">
          <MainLogo className="h-8" />
          <BellLink to="/teacher/notifications" />
        </div>
      </header>

      <div className="mx-auto max-w-[680px] px-4 pt-3">
        {/* 오늘: 날짜·반, 원 일정(가정통신문은 원 일정 안에 있다) */}
        <section className="flex items-center justify-between gap-3 overflow-hidden rounded-[28px] bg-tint px-5 py-4">
          <div className="min-w-0">
            <h1 className="font-display text-[24px] font-bold leading-tight">오늘</h1>
            <p className="mt-0.5 text-footnote font-semibold text-ink2">{dateLabel(date)} · {CLASS_NAME}</p>
            <Link to="/teacher/calendar" className="mt-2.5 inline-flex h-9 items-center rounded-full bg-card px-3.5 text-footnote font-bold text-accent-ink active:scale-[.97]">
              원 일정 · 가정통신문
            </Link>
          </div>
          <SymbolMark motion="blink" className="pointer-events-none size-[72px] shrink-0 rotate-[-6deg]" />
        </section>

        <QueryState queries={[kids, notes, inbox]} skeleton={3}>
          {/* 투약·귀가: 홈이 유일한 입구. 확인할 게 있으면 크게, 없으면 한 줄 */}
          {rows.length > 0 ? (
            <>
              <SectionHead title="먼저 확인해요" right={`아이 안전 ${rows.length}건`} />
              <section aria-label="먼저 확인해요" className="relative overflow-hidden rounded-[26px] bg-urg-bg p-5 text-urg-fg">
                <span aria-hidden className="absolute -right-5 -top-6 size-[92px] rounded-[45%_55%_52%_48%] bg-[#ff7589]">
                  <i className="absolute left-7 top-10 h-[11px] w-2 rounded-full bg-[#813145]" />
                  <i className="absolute left-[54px] top-10 h-[11px] w-2 rounded-full bg-[#813145]" />
                </span>
                <span className="inline-flex h-6 items-center rounded-full bg-[#ff7589] px-2.5 text-caption font-bold text-[#2a0f17]">안전</span>
                <h2 className="mt-2.5 max-w-[75%] font-display text-[19px] font-bold leading-snug">확인이 필요한 요청이 있어요</h2>
                <ul className="mt-3 grid gap-1.5">
                  {rows.map((r) => (
                    <li key={r.key}>
                      <Link to={r.to} className="flex items-center justify-between gap-2 rounded-2xl bg-current/10 px-3 py-2.5 active:scale-[.99]">
                        <b className="shrink-0 text-callout">{r.label}</b>
                        <span className="min-w-0 truncate text-footnote opacity-80">{r.sub}</span>
                      </Link>
                    </li>
                  ))}
                </ul>
                <Link to={careFirst ? "/teacher/care" : `/teacher/inbox/${urgent[0]?.id}`} className="mt-3 flex h-12 items-center justify-center rounded-2xl bg-card text-body font-bold text-ink active:scale-[.98]">
                  {careFirst ? "투약·귀가 확인하기" : "긴급 요청 확인하기"}
                </Link>
              </section>
            </>
          ) : (
            <>
              <SectionHead title="투약·귀가" right="확인하면 보호자께 알림이 가요" />
              <Link to="/teacher/care" className="flex items-center gap-3 rounded-[22px] bg-ok-tint px-4 py-3.5 active:scale-[.99]">
                <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-card/75"><Icon name="medication" className="size-5" /></span>
                <span className="min-w-0 flex-1">
                  <b className="block text-callout">{open.length ? `진행 중인 요청 ${open.length}건` : "오늘 요청은 모두 확인했어요"}</b>
                  <span className="block truncate text-footnote text-ink2">{open.length ? "완료를 기록하면 보호자께 알림이 가요" : "새 요청이 오면 여기 맨 위에 보여요"}</span>
                </span>
                <span className="shrink-0 text-footnote font-bold text-ok">목록 ›</span>
              </Link>
            </>
          )}

          {/* 오늘 알림장: 알림장 탭이 있으니 짧게. 관찰 기록은 알림장의 재료라 이 카드 안 한 줄 */}
          <SectionHead title="오늘 알림장" right="알림장 탭에서 자세히" />
          <section aria-label="오늘 알림장" className="rounded-[24px] bg-card px-4 py-3.5 shadow-card">
            <div className="flex items-center justify-between gap-2">
              <h3 className="font-display text-headline font-bold">{note.title}</h3>
              {!allSent && <span className="rounded-full bg-tint px-2.5 py-0.5 text-caption font-bold text-accent-ink">17:00까지</span>}
            </div>
            <p className="mt-1 text-footnote text-ink2">{note.sub}</p>
            <ol className="mt-2.5 flex gap-1" aria-label={`알림장 단계: ${STEPS[Math.min(step, 4)]}${allSent ? " 끝" : ""}`}>
              {STEPS.map((s, i) => (
                <li key={s} className={`h-1.5 flex-1 rounded-full ${i < step ? "bg-mint" : i === step ? "bg-accent" : "bg-fill"}`} aria-label={s} />
              ))}
            </ol>
            <Link to="/teacher/notes?tab=records" className="mt-3 flex items-center justify-between gap-2 border-t border-sep pt-2.5 text-footnote">
              <span>
                <b className="font-semibold">관찰 기록</b>
                <span className="text-ink2"> · 알림장에 들어가요</span>
              </span>
              <b className="shrink-0 text-accent-ink tabular-nums">{recorded}/{total}명 ›</b>
            </Link>
            <div className="mt-1.5 flex justify-end">
              <Link to="/teacher/notes?tab=notes" className="inline-flex h-9 items-center text-callout font-bold text-accent-ink">
                {note.action} ›
              </Link>
            </div>
          </section>

          {/* 우리 반 살림: 아래 탭에 없어서 홈에서만 열 수 있는 것 */}
          <SectionHead title="우리 반 살림" right="홈에서만 열 수 있어요" />
          <PhotoAndFeed cid={cid} date={date} orgId={user?.org_id} />
          <div className="mt-2.5 grid grid-cols-2 gap-2.5">
            <MealTile date={date} />
            <BusyTile date={date} />
            <ConsentRow cid={cid} />
          </div>
        </QueryState>
      </div>
    </div>
  );
}

function SectionHead({ title, right }: { title: string; right?: string }) {
  return (
    <div className="mb-2.5 mt-6 flex items-end justify-between gap-3 px-1">
      <h2 className="shrink-0 font-display text-[18px] font-bold">{title}</h2>
      {right && <span className="truncate text-caption font-semibold text-ink2">{right}</span>}
    </div>
  );
}

/** 사진·원 소식: 오늘 사진 정리 상태(선택 기능 스위치를 따른다)와 원 소식 한 줄 */
function PhotoAndFeed({ cid, date, orgId }: { cid?: string; date: string; orgId?: string }) {
  const { day } = useClassPhotos(cid ?? "", date);
  const posts = usePosts(orgId ? { kind: "org", id: orgId } : undefined);
  const items = (day.data?.items ?? []).filter((p) => p.status !== "removed");
  const unsent = items.filter((p) => p.status === "ready").length;
  const faces = day.data?.review.length ?? 0;
  const todayPosts = (posts.data ?? []).filter((p) => p.status === "published" && kstDay(p.created_at) === date).length;
  const feedLine = (
    <Link to="/teacher/feed" className={`flex items-center justify-between gap-2 text-footnote ${SHOW_OPTIONAL_FEATURES ? "mt-3 border-t border-lav/20 pt-2.5" : ""}`}>
      <span className="min-w-0 truncate">
        <b className="font-semibold">원 소식·앨범</b>
        <span className="text-ink2"> · {todayPosts ? `오늘 새 글 ${todayPosts}개` : "원에 올라온 이야기와 사진"}</span>
      </span>
      <b className="shrink-0 text-lav">열기 ›</b>
    </Link>
  );
  if (!SHOW_OPTIONAL_FEATURES) return <div className="rounded-[24px] bg-lav-tint px-4 py-3.5">{feedLine}</div>;
  return (
    <section aria-label="사진·원 소식" className="rounded-[24px] bg-lav-tint p-4">
      <div className="flex items-center justify-between gap-2">
        <h3 className="font-display text-headline font-bold">사진·원 소식</h3>
        <Link to="/teacher/photos" className="text-caption font-bold text-lav">사진 정리 ›</Link>
      </div>
      {items.length ? (
        <>
          <div className="mb-2.5 mt-2 flex flex-wrap gap-1.5">
            <Pill>오늘 사진 {items.length}장</Pill>
            {unsent > 0 && <Pill strong>가정에 안 보낸 사진 {unsent}장</Pill>}
            {faces > 0 && <Pill strong>확인할 얼굴 {faces}</Pill>}
          </div>
          <ul className="grid grid-cols-4 gap-1.5" aria-label="오늘 올린 사진">
            {items.slice(0, 4).map((p, i) => (
              <li key={p.id} className="relative aspect-square overflow-hidden rounded-xl">
                <AuthPhoto photo={p} alt="" className="size-full" />
                {i === 3 && items.length > 4 && <span className="absolute inset-0 grid place-items-center bg-ink/45 text-callout font-bold text-card">+{items.length - 4}</span>}
              </li>
            ))}
          </ul>
          <Link to="/teacher/photos" className="mt-2.5 flex h-11 items-center justify-center rounded-2xl bg-card text-callout font-bold text-lav active:scale-[.98]">
            아이 확인하고 가정에 보내기
          </Link>
        </>
      ) : (
        <Link to="/teacher/photos" className="mt-2.5 block rounded-2xl border-[1.5px] border-dashed border-lav/35 bg-card/60 px-4 py-3.5 text-center text-footnote text-ink2">
          오늘 올린 사진이 없어요
          <b className="mt-0.5 block text-lav">사진 올리기</b>
        </Link>
      )}
      {feedLine}
    </section>
  );
}

function Pill({ children, strong = false }: { children: ReactNode; strong?: boolean }) {
  return <span className={`rounded-full bg-card/70 px-2.5 py-1 text-caption font-bold ${strong ? "text-lav" : ""}`}>{children}</span>;
}

function MealTile({ date }: { date: string }) {
  const meal = useNextMeal(date).data;
  return (
    <Link to="/teacher/class" className="flex min-h-[132px] flex-col rounded-[24px] bg-card p-4 shadow-card active:scale-[.98]">
      <h3 className="font-display text-headline font-bold">{meal && !meal.today ? `${meal.label} 식단` : "오늘 식단"}</h3>
      {meal ? (
        <div className="mt-2 grid gap-1.5">
          <MealLine label="점심" text={meal.lunch} />
          {meal.snack && <MealLine label="간식" text={meal.snack} />}
        </div>
      ) : (
        <p className="mt-1 text-footnote text-ink2">식단표를 열어 확인해요</p>
      )}
    </Link>
  );
}

function MealLine({ label, text }: { label: string; text: string }) {
  return (
    <p className="flex gap-1.5 rounded-xl bg-g px-2.5 py-2 text-footnote">
      <b className="shrink-0">{label}</b>
      <span className="min-w-0 truncate text-ink2">{text}</span>
    </p>
  );
}

function BusyTile({ date }: { date: string }) {
  const q = useBusyBlocks(date, date);
  const today = (q.data ?? []).filter((b) => kstDay(b.start_at) === date).sort((a, b) => a.start_at.localeCompare(b.start_at));
  const first = today[0];
  return (
    <Link to="/teacher/busy" className="relative flex min-h-[132px] flex-col rounded-[24px] bg-sun-tint p-4 active:scale-[.98]">
      <h3 className="font-display text-headline font-bold">바쁜 시간</h3>
      <p className="mt-0.5 text-footnote leading-snug text-ink2">{first ? "오늘 상담 받지 않는 시간" : "상담 받을 수 없는 시간을 정해요"}</p>
      <p className="mt-auto pr-12 text-callout font-bold leading-snug">
        {first ? `${kstHm(first.start_at)}–${kstHm(first.end_at)} ${BUSY_LABEL[first.kind]}` : "오늘 설정한 시간이 없어요"}
        {today.length > 1 && <span className="block text-caption font-semibold text-ink2">외 {today.length - 1}개</span>}
      </p>
      <span aria-hidden className="absolute bottom-3 right-3 grid size-11 place-items-center rounded-2xl bg-card/75">
        <Icon name="hourglass" className="size-5" />
      </span>
    </Link>
  );
}

function ConsentRow({ cid }: { cid?: string }) {
  const q = useClassroomConsents(cid);
  const all = q.data ?? [];
  const done = all.filter((c) => c.complete).length;
  return (
    <Link to="/teacher/class-consents" className="col-span-2 flex items-center justify-between gap-3 rounded-[24px] bg-card px-4 py-3.5 shadow-card active:scale-[.99]">
      <span className="min-w-0">
        <h3 className="font-display text-headline font-bold">보호자 동의 현황</h3>
        <span className="block text-footnote text-ink2">{all.length && done < all.length ? `아직 ${all.length - done}명이 남았어요` : "필수 동의를 마친 아이"}</span>
      </span>
      <b className="shrink-0 text-[24px] font-black tracking-[-0.03em] tabular-nums">{q.data ? `${done}/${all.length}명` : "–"}</b>
    </Link>
  );
}
