import { Link } from "react-router";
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
import { Buddy, MainLogo, type Expression } from "@/components/Brand";
import "./teacherHome.css";
/* 카드 안 평면 버디: 3D 버디 몸 색(가운데 톤 #7A99F1)에 맞춘 선생님 홈 전용 색. 학부모 화면 평면 버디는 그대로 */
import buddyGuideSoft from "@/assets/brand/flat-soft/buddy-flat-guide.svg";
import { BellLink } from "@/components/BellLink";
import { Icon } from "@/components/Icon";
import { QueryState } from "@/components/QueryState";
import { dateLabel, todayKST } from "@/domain/notes";

const STEPS = ["사진", "활동", "초안", "확인", "보냄"] as const;
/** 이름 뒤에 '선생님'을 한 번만 붙인다(시연 계정 이름은 이미 'OO반 선생님') */
const teacherName = (n?: string) => (!n ? "선생님" : n.endsWith("선생님") ? n : `${n} 선생님`);
/** 시간대 인사 (한국 시간 기준) */
const greet = () => {
  const h = (new Date().getUTCHours() + 9) % 24;
  return h < 12 ? "좋은 아침이에요" : h < 18 ? "좋은 오후예요" : "오늘도 수고 많으셨어요";
};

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

  /* 담임 반 이름(#439 user.classrooms). 서버가 주기 전에는 비워 둔다 */
  const className = user?.classrooms?.find((c) => c.id === cid)?.name;
  const total = kids.data?.length ?? 0;
  const recorded = (kids.data ?? []).filter((k) => records[k.id]?.length).length;

  /* 투약·귀가(+긴급 문의): 선생님 확인이 필요한 것만 줄로 */
  const open = (care.data ?? []).filter((c) => c.status !== "completed" && c.status !== "rejected");
  const med = open.filter((c) => c.type === "medication" && c.next_action === "confirm");
  const strange = open.filter((c) => c.type === "pickup" && c.unregistered_pickup);
  const pickup = open.filter((c) => c.type === "pickup" && c.next_action === "confirm" && !c.unregistered_pickup);
  const urgent = (inbox.data?.items ?? []).filter((c) => c.risk === "urgent");
  /* 투약: 먹일 시간이 빠른 순으로 '하늘 11:30' (#439 medication_time). 시간이 없으면 이름만 */
  const medLine = (xs: { child_name?: string; medication_time?: string | null }[]) =>
    [...xs].sort((a, b) => (a.medication_time ?? "99").localeCompare(b.medication_time ?? "99")).slice(0, 3).map((x) => [x.child_name, x.medication_time].filter(Boolean).join(" ")).filter(Boolean).join(" · ");
  const names = (xs: { child_name?: string }[]) => [...new Set(xs.map((x) => x.child_name).filter(Boolean))].slice(0, 3).join(" · ");
  const rows = [
    med.length > 0 && { key: "med", label: `투약 확인 ${med.length}`, sub: medLine(med) || "약과 먹일 시간을 확인해요", to: "/teacher/care" },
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

  /* 버디 표정으로 지금 상황을 보여 준다(버디 = 함께 도와주는 친구). 같은 내용을 아래 한 줄로도 말해 그림만으로 판단하지 않게 한다 */
  const failed = [kids, notes, inbox, care].some((q) => q.isError);
  const mood: { face: Expression; line: string } = failed
    ? { face: "sorry", line: "일부 정보를 불러오지 못했어요. 잠시 뒤 다시 확인해 주세요." }
    : rows.length
      ? { face: "guide", line: "먼저 확인할 요청이 있어요. 아래에서 바로 볼 수 있어요." }
      : allSent
        ? { face: "done", line: "오늘 알림장을 모두 보냈어요. 수고 많으셨어요." }
        : step >= 3
          ? { face: "check", line: "알림장은 확인만 남았어요." }
          : step >= 1
            ? { face: "processing", line: "알림장을 만들고 있어요. 이어서 하면 돼요." }
            : { face: "hello", line: "오늘 우리 반의 하루를 확인해요." };

  return (
    <div className="teacher-home min-h-dvh bg-page pb-32 lg:pb-10">
      <header className="bg-page px-4 pt-[max(10px,env(safe-area-inset-top))]">
        <div className="mx-auto flex h-14 max-w-[680px] items-center justify-between">
          <span className="lg:hidden">
            <MainLogo className="h-8" />
          </span>
          <span className="ml-auto">
            <BellLink to="/teacher/notifications" />
          </span>
        </div>
      </header>

      <div className="mx-auto max-w-[680px] px-4 pt-3">
        {/* 메인 카드: 인사와 원 일정(가정통신문은 원 일정 안). 버디가 카드 위로 걸친다(EEO 레퍼런스) */}
        <section className="relative mt-7 rounded-[30px] px-5 pb-5 pt-5 text-[var(--home-hero-fg)] [background:var(--home-hero-bg)]">
          <Buddy face={mood.face} className="pointer-events-none absolute -top-11 right-2 size-[112px] drop-shadow-[0_10px_14px_rgba(20,40,110,.18)]" />
          <p className="text-caption font-bold text-[var(--home-hero-sub)]">{dateLabel(date)}{className ? ` · ${className}` : ""}</p>
          <h1 className="mt-1 max-w-[64%] font-display text-[24px] font-bold leading-snug">
            {greet()}, {teacherName(user?.display_name)}
          </h1>
          <p className="mt-1 max-w-[64%] text-footnote text-[var(--home-hero-sub)]" aria-live="polite">{mood.line}</p>
          <Link to="/teacher/calendar" className="mt-3.5 inline-flex h-9 items-center rounded-full bg-[var(--home-hero-pill)] px-3.5 text-footnote font-bold text-[var(--home-hero-pill-fg)] active:scale-[.97]">
            원 일정 · 가정통신문
          </Link>
        </section>

        <QueryState queries={[kids, notes, inbox]} skeleton={3}>
          {/* 투약·귀가: 홈이 유일한 입구. 확인할 게 있으면 크게, 없으면 한 줄 */}
          {rows.length > 0 ? (
            <>
              <SectionHead title="먼저 확인해요" right={`아이 안전 ${rows.length}건`} />
              <section aria-label="먼저 확인해요" className="rounded-[26px] border-[1.5px] border-[var(--home-safe-border)] bg-[var(--home-safe-bg)] p-5 text-[var(--home-safe-fg)]">
                <span className="inline-flex h-6 items-center rounded-full bg-[var(--home-pink)] px-2.5 text-caption font-bold text-[var(--home-pink-ink)]">안전</span>
                <h2 className="mt-2.5 font-display text-[19px] font-bold leading-snug">확인이 필요한 요청이 있어요</h2>
                <ul className="mt-3 grid gap-1.5">
                  {rows.map((r) => (
                    <li key={r.key}>
                      <Link to={r.to} className="flex items-center justify-between gap-2 rounded-2xl bg-[var(--home-safe-row)] px-3 py-2.5 active:scale-[.99]">
                        <b className="shrink-0 text-callout">{r.label}</b>
                        <span className="min-w-0 truncate text-footnote opacity-80">{r.sub}</span>
                      </Link>
                    </li>
                  ))}
                </ul>
                <Link to={careFirst ? "/teacher/care" : `/teacher/inbox/${urgent[0]?.id}`} className="mt-3 flex h-12 items-center justify-center rounded-2xl bg-[var(--home-safe-btn)] text-body font-bold text-[var(--home-safe-btn-fg)] active:scale-[.98]">
                  {careFirst ? "투약·귀가 확인하기" : "긴급 요청 확인하기"}
                </Link>
              </section>
            </>
          ) : (
            <>
              <SectionHead title="투약·귀가" right="확인하면 보호자께 알림이 가요" />
              <Link to="/teacher/care" className="flex items-center gap-3 rounded-[22px] bg-[var(--home-mint-tint)] px-4 py-3.5 active:scale-[.99]">
                <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-card/75"><Icon name="medication" className="size-5" /></span>
                <span className="min-w-0 flex-1">
                  <b className="block text-callout">{open.length ? `진행 중인 요청 ${open.length}건` : "오늘 요청은 모두 확인했어요"}</b>
                  <span className="block truncate text-footnote text-ink2">{open.length ? "완료를 기록하면 보호자께 알림이 가요" : "새 요청이 오면 여기 맨 위에 보여요"}</span>
                </span>
                <span className="shrink-0 text-footnote font-bold text-[var(--home-mint-ink)]">목록 ›</span>
              </Link>
            </>
          )}

          {/* 오늘 알림장: 알림장 탭이 있으니 짧게. 관찰 기록은 알림장의 재료라 이 카드 안 한 줄 */}
          <SectionHead title="오늘 알림장" right={allSent ? "보낸 내용은 알림장 탭에서" : "17:00까지"} />
          <section aria-label="오늘 알림장" className="rounded-[26px] border-[1.5px] border-accent/45 bg-card p-4 shadow-card">
            <span className="inline-flex h-6 items-center rounded-full bg-[var(--home-mint-tint)] px-2.5 text-caption font-bold text-[var(--home-mint-ink)]">{note.title}</span>
            <h3 className="mt-2 font-display text-headline font-bold leading-snug">{note.sub}</h3>
            <ol className="mt-3 grid grid-cols-5 gap-1" aria-label={`알림장 단계: ${STEPS[Math.min(step, 4)]}${allSent ? " 끝" : ""}`}>
              {STEPS.map((s, i) => (
                <li key={s} className="grid gap-1 text-center">
                  <span className={`h-[7px] rounded-full ${i < step ? "bg-[var(--home-mint)]" : i === step ? "bg-accent" : "bg-g"}`} />
                  <span className={`text-caption ${i === step ? "font-bold text-accent-ink" : "text-ink3"}`}>{s}</span>
                </li>
              ))}
            </ol>
            <Link to="/teacher/notes?tab=records" className="mt-3 flex items-center justify-between gap-2 rounded-2xl bg-g px-3 py-2.5 text-footnote">
              <span>
                <b className="font-semibold">관찰 기록</b>
                <span className="text-ink2"> · 알림장에 들어가요</span>
              </span>
              <b className="shrink-0 text-accent-ink tabular-nums">{recorded}/{total}명 ›</b>
            </Link>
            <Link to="/teacher/notes?tab=notes" className="mt-2.5 flex h-12 items-center justify-center rounded-2xl bg-accent text-body font-bold text-on-accent active:scale-[.98]">
              {note.action}
            </Link>
          </section>

          {/* 우리 반 살림: 아래 탭에 없어서 홈에서만 열 수 있는 것 */}
          <SectionHead title="우리 반 살림" right="홈에서만 열 수 있어요" pad={SHOW_OPTIONAL_FEATURES} />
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

function SectionHead({ title, right, pad = false }: { title: string; right?: string; pad?: boolean }) {
  return (
    <div className={`mb-2.5 mt-6 flex items-end justify-between gap-3 px-1 ${pad ? "pr-[84px]" : ""}`}>
      <h2 className="shrink-0 font-display text-[18px] font-bold">{title}</h2>
      {right && <span className="truncate text-caption font-semibold text-ink2">{right}</span>}
    </div>
  );
}

/** 사진 공개와 원 소식은 다른 일이므로 가로로 나란히 두고 각각 한 번만 진입한다. */
function PhotoAndFeed({ cid, date, orgId }: { cid?: string; date: string; orgId?: string }) {
  const { day } = useClassPhotos(cid ?? "", date);
  const posts = usePosts(orgId ? { kind: "org", id: orgId } : undefined);
  const items = (day.data?.items ?? []).filter((p) => p.status !== "removed");
  const unsent = items.filter((p) => p.status === "ready").length;
  const faces = day.data?.review.length ?? 0;
  const todayPosts = (posts.data ?? []).filter((p) => p.status === "published" && kstDay(p.created_at) === date).length;
  const feedText = todayPosts ? `오늘 새 글 ${todayPosts}개` : "원에 올라온 이야기와 사진";
  if (!SHOW_OPTIONAL_FEATURES) return (
    <Link to="/teacher/feed" className="flex min-h-16 items-center justify-between rounded-[24px] bg-[var(--home-t-feed)] px-4 py-3.5 active:scale-[.99]">
      <span><b className="block font-display text-headline">원 소식</b><span className="text-footnote text-ink2">{feedText}</span></span>
      <b className="text-accent-ink">보기 ›</b>
    </Link>
  );
  return (
    <div className="mt-4 grid grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)] gap-2.5" aria-label="오늘 사진과 원 소식">
      <section aria-label="오늘 사진" className="relative flex min-h-[214px] min-w-0 flex-col rounded-[26px] bg-[var(--home-t-photo)] p-3.5 sm:p-4">
        <img src={buddyGuideSoft} alt="" draggable={false} className="pointer-events-none absolute -top-8 right-2 size-12 sm:size-[58px]" />
        <h3 className="font-display text-[17px] font-bold sm:text-headline">오늘 사진</h3>
        <p className="mt-0.5 pr-1 text-[12px] leading-snug text-ink2 sm:text-footnote">{items.length ? `${items.length}장${faces ? ` · 확인할 얼굴 ${faces}` : ""}${unsent ? ` · 보낼 사진 ${unsent}장` : ""}` : "오늘 올린 사진이 없어요"}</p>
        {items.length > 0 && (
          <ul className="mt-2.5 flex gap-1.5" aria-label="오늘 올린 사진">
            {items.slice(0, 3).map((p, i) => (
              <li key={p.id} className="relative size-10 shrink-0 overflow-hidden rounded-xl sm:size-12">
                <AuthPhoto photo={p} alt="" className="size-full" />
                {i === 2 && items.length > 3 && <span className="absolute inset-0 grid place-items-center bg-ink/45 text-caption font-bold text-card">+{items.length - 3}</span>}
              </li>
            ))}
          </ul>
        )}
        <Link to="/teacher/photos" className="mt-auto flex min-h-12 items-center gap-1.5 rounded-2xl bg-[var(--home-chip)] px-2.5 py-2 text-[13px] font-bold active:scale-[.98] sm:gap-2 sm:text-footnote">
          <span className="grid size-7 shrink-0 place-items-center rounded-xl bg-card text-accent-ink"><Icon name="photo" className="size-4" /></span>
          <span className="min-w-0 flex-1 leading-tight">{items.length ? "사진 확인·보내기" : "사진 올리기"}</span>
          <span className="text-accent-ink">›</span>
        </Link>
      </section>
      <section aria-label="원 소식" className="flex min-h-[214px] min-w-0 flex-col rounded-[26px] bg-[var(--home-t-feed)] p-3.5 sm:p-4">
        <h3 className="font-display text-[17px] font-bold sm:text-headline">원 소식</h3>
        <p className="mt-0.5 text-[12px] leading-snug text-ink2 sm:text-footnote">{feedText}</p>
        <Link to="/teacher/feed" className="mt-auto flex min-h-12 items-center justify-between gap-1 rounded-2xl bg-[var(--home-chip)] px-2.5 py-2 text-[13px] font-bold active:scale-[.98] sm:text-footnote">
          <span>원 소식 보기</span><span className="text-accent-ink">›</span>
        </Link>
      </section>
    </div>
  );
}


function MealTile({ date }: { date: string }) {
  const meal = useNextMeal(date).data;
  return (
    <Link to="/teacher/class" className="flex min-h-[132px] flex-col rounded-[24px] bg-[var(--home-t-meal)] p-4 active:scale-[.98]">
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
    <p className="flex gap-1.5 rounded-xl bg-[var(--home-chip)] px-2.5 py-2 text-footnote">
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
    <Link to="/teacher/busy" className="relative flex min-h-[132px] flex-col rounded-[24px] bg-[var(--home-t-busy)] p-4 active:scale-[.98]">
      <h3 className="font-display text-headline font-bold">바쁜 시간</h3>
      <p className="mt-0.5 text-footnote leading-snug text-ink2">{first ? "오늘 상담 받지 않는 시간" : "상담 받을 수 없는 시간을 정해요"}</p>
      <p className="mt-auto pr-12 text-callout font-bold leading-snug">
        {first ? `${kstHm(first.start_at)}–${kstHm(first.end_at)} ${BUSY_LABEL[first.kind]}` : "오늘 설정한 시간이 없어요"}
        {today.length > 1 && <span className="block text-caption font-semibold text-ink2">외 {today.length - 1}개</span>}
      </p>
      <span aria-hidden className="absolute bottom-3 right-3 grid size-10 place-items-center rounded-xl bg-[var(--home-chip)] text-[var(--home-lav-ink)]">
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
    <Link to="/teacher/class-consents" className="col-span-2 flex items-center justify-between gap-3 rounded-[24px] bg-[var(--home-t-cons)] px-4 py-3.5 active:scale-[.99]">
      <span className="min-w-0">
        <h3 className="font-display text-headline font-bold">보호자 동의 현황</h3>
        <span className="block text-footnote text-ink2">{all.length && done < all.length ? `아직 ${all.length - done}명이 남았어요` : "필수 동의를 마친 아이"}</span>
      </span>
      <b className="shrink-0 text-[24px] font-black tracking-[-0.03em] tabular-nums">{q.data ? `${done}/${all.length}명` : "–"}</b>
    </Link>
  );
}
