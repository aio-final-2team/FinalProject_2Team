import { Link } from "react-router";
import { useCards } from "@/api/cards";
import { useCareRequests } from "@/api/care";
import { useClassPhotos } from "@/api/classPhotos";
import { useNextMeal } from "@/api/meals";
import { useChildren, useNotes } from "@/api/notes";
import { useSession } from "@/app/session";
import { useRecords } from "@/features/records/store";
import { loadCompose } from "@/features/notes/composeDraft";
import { MainLogo, SymbolMark } from "@/components/Brand";
import { BellLink } from "@/components/BellLink";
import { Icon } from "@/components/Icon";
import { QueryState } from "@/components/QueryState";
import { dateLabel, todayKST } from "@/domain/notes";

// TODO(#368): 반 이름 API가 오면 실제 값으로 교체한다.
const CLASS_NAME = "별빛반";
const STEPS = ["사진", "활동", "초안", "확인", "보냄"] as const;

/**
 * 교사 홈 (레퍼런스형 번토 카드, 12/02 시안 B).
 * 위에서부터 중요한 순서: 아이 안전(투약·귀가·긴급) → 오늘 알림장(17:00) → 관찰 기록·받은함·투약·귀가 → 오늘 식단.
 * 홈은 입력하는 곳이 아니라 서버 상태를 요약하고 다음 행동 하나를 안내한다. 0건인 안전 카드는 그리지 않는다.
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
  const photos = useClassPhotos(cid ?? "", date);
  const meal = useNextMeal(date).data;

  const total = kids.data?.length ?? 0;
  const recorded = (kids.data ?? []).filter((k) => records[k.id]?.length).length;
  const careItems = (care.data ?? []).filter((c) => c.status !== "completed" && c.status !== "rejected");
  const med = careItems.filter((c) => c.type === "medication" && c.next_action === "confirm");
  const pickup = careItems.filter((c) => c.type === "pickup" && c.unregistered_pickup);
  const urgent = (inbox.data?.items ?? []).filter((c) => c.risk === "urgent");
  const names = (xs: { child_name?: string }[]) => [...new Set(xs.map((x) => x.child_name).filter(Boolean))].slice(0, 3).join(" · ");

  /* 먼저 확인해요: 아이 안전과 관련된 것만, 0건이면 줄을 그리지 않는다 */
  const safety = [
    med.length > 0 && { key: "med", label: `투약 확인 ${med.length}`, sub: names(med) || "먹일 시간과 약을 확인해요", to: "/teacher/care" },
    pickup.length > 0 && { key: "pickup", label: `등록 안 된 보호자 귀가 ${pickup.length}`, sub: names(pickup) || "데리러 오는 분을 확인해요", to: "/teacher/care" },
    urgent.length > 0 && { key: "urgent", label: `긴급 문의 ${urgent.length}`, sub: [...new Set(urgent.map((c) => c.urgentReason).filter(Boolean))].join(" · ") || "원장님께도 함께 보고됐어요", to: `/teacher/inbox/${urgent[0]?.id}` },
  ].filter(Boolean) as { key: string; label: string; sub: string; to: string }[];
  const safetyCount = med.length + pickup.length + urgent.length;
  const safetyGo = med.length || pickup.length ? { label: "투약·귀가 확인하기", to: "/teacher/care" } : { label: "긴급 요청 확인하기", to: `/teacher/inbox/${urgent[0]?.id}` };

  /* 오늘 알림장 단계: 사진 → 활동 → 초안 → 확인 → 보냄 */
  const list = notes.data ?? [];
  const c = { needs_check: 0, draft: 0, ready: 0, sent: 0 };
  list.forEach((n) => c[n.status]++);
  const allSent = list.length > 0 && c.sent === list.length;
  const allReady = list.length > 0 && c.ready === list.length;
  const photoCount = (photos.day.data?.items ?? []).filter((p) => p.status !== "removed").length;
  const draft = cid ? loadCompose(cid, date) : null;
  const started = !!(draft?.activities.trim() || draft?.activityItems?.length);
  const step = allSent ? 5 : list.length ? (allReady ? 4 : 3) : started ? 2 : photoCount ? 1 : 0;
  const sentAt = list.find((n) => n.sent_at)?.sent_at;
  const note = [
    { sub: "아직 시작 전이에요. 사진부터 올려도 돼요", action: "알림장 만들기" },
    { sub: `사진 ${photoCount}장을 올렸어요. 다음은 활동 고르기`, action: "이어서 만들기" },
    { sub: "활동을 적었어요. 다음은 아이별 초안 만들기", action: "이어서 만들기" },
    c.needs_check ? { sub: `먼저 확인할 알림장이 ${c.needs_check}개 있어요`, action: `${c.needs_check}명 확인하기` } : { sub: `초안을 확인하고 있어요 · 확인 ${c.ready}/${list.length}명`, action: "초안 확인하기" },
    { sub: `${list.length}명에게 보낼 준비가 끝났어요`, action: "알림장 보내기" },
    { sub: `${c.sent}가정에 보냈어요${sentAt ? ` · ${new Date(sentAt).toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", hour12: false })}` : ""}`, action: "보낸 알림장 보기" },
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
        {/* 오늘: 날짜와 원 일정(가정통신문은 원 일정 안에 있다) */}
        <section className="relative overflow-hidden rounded-[30px] bg-tint p-5 pb-4">
          <h1 className="font-display text-[28px] font-bold leading-tight">오늘</h1>
          <p className="mt-1 text-footnote font-semibold text-ink2">{dateLabel(date)} · {CLASS_NAME}</p>
          <Link to="/teacher/calendar" className="mt-3 inline-flex h-9 items-center rounded-full bg-card px-3.5 text-footnote font-bold text-accent-ink active:scale-[.97]">
            원 일정 · 가정통신문
          </Link>
          <SymbolMark motion="blink" className="pointer-events-none absolute -bottom-2 right-3 size-[92px] rotate-[-6deg]" />
        </section>

        <QueryState queries={[kids, notes, inbox]} skeleton={3}>
          {safety.length > 0 && (
            <>
              <SectionHead title="먼저 확인해요" right={`아이 안전 ${safetyCount}건`} />
              <section aria-label="먼저 확인해요" className="relative overflow-hidden rounded-[28px] bg-urg-bg p-5 text-urg-fg">
                <span aria-hidden className="absolute -right-5 -top-6 size-[100px] rounded-[45%_55%_52%_48%] bg-[#ff7589]">
                  <i className="absolute left-8 top-11 h-[11px] w-2 rounded-full bg-[#813145]" />
                  <i className="absolute left-[60px] top-11 h-[11px] w-2 rounded-full bg-[#813145]" />
                </span>
                <span className="inline-flex h-6 items-center rounded-full bg-[#ff7589] px-2.5 text-caption font-bold text-white">안전</span>
                <h2 className="mt-3 max-w-[70%] font-display text-[21px] font-bold leading-snug">확인이 필요한 요청이 있어요</h2>
                <ul className="mt-3 grid gap-1.5">
                  {safety.map((s) => (
                    <li key={s.key}>
                      <Link to={s.to} className="flex items-center justify-between gap-2 rounded-2xl bg-current/10 px-3 py-2.5 active:scale-[.99]">
                        <b className="shrink-0 text-callout">{s.label}</b>
                        <span className="min-w-0 truncate text-footnote opacity-80">{s.sub}</span>
                      </Link>
                    </li>
                  ))}
                </ul>
                <Link to={safetyGo.to} className="mt-3.5 flex h-12 items-center justify-center rounded-2xl bg-card text-body font-bold text-ink active:scale-[.98]">
                  {safetyGo.label}
                </Link>
              </section>
            </>
          )}

          <SectionHead title="오늘 우리 반" right="필요한 일을 바로 열어요" />
          {/* 오늘 알림장: 17:00 마감. 지금 단계와 다음 행동 하나 */}
          <section aria-label="오늘 알림장" className="rounded-[26px] bg-brand-fill p-4 text-on-brand">
            <h2 className="font-display text-headline font-bold">오늘 알림장</h2>
            <p className="mt-0.5 text-footnote opacity-85">{note.sub}</p>
            <ol className="mt-3 grid grid-cols-5 gap-1" aria-label={`알림장 단계: ${STEPS[Math.min(step, 4)]}`}>
              {STEPS.map((s, i) => (
                <li key={s} className="grid gap-1 text-center">
                  <span className={`h-[7px] rounded-full ${i < step ? "bg-[#8ff0c8]" : i === step ? "bg-on-brand" : "bg-on-brand/25"}`} />
                  <span className={`text-caption ${i === step ? "font-bold" : "opacity-70"}`}>{s}</span>
                </li>
              ))}
            </ol>
            <div className="mt-2.5 flex flex-wrap gap-1.5">
              {photoCount > 0 && <Chip>사진 {photoCount}장</Chip>}
              {total > 0 && <Chip>관찰 기록 {recorded}/{total}명</Chip>}
              {!allSent && <Chip>17:00까지</Chip>}
            </div>
            <Link to="/teacher/notes?tab=notes" className="mt-3 flex h-12 items-center justify-center rounded-2xl bg-card text-body font-bold text-accent-ink active:scale-[.98]">
              {note.action}
            </Link>
          </section>

          <div className="mt-2.5 grid grid-cols-2 gap-2.5">
            <Tile to="/teacher/notes?tab=records" tone="bg-sun-tint" icon="observation" title="관찰 기록" sub={recorded ? `${total}명 중 ${recorded}명 기록했어요` : "아직 기록이 없어요"} num={recorded} unit="명" />
            <Tile to="/teacher/inbox" tone="bg-lav-tint" icon="inbox" title="받은함" sub={inbox.data?.counts.review ? "보호자 이야기를 살펴봐요" : "새 이야기가 없어요"} num={inbox.data?.counts.review ?? 0} unit="건" />
            <Tile to="/teacher/care" tone="bg-ok-tint" icon="medication" title="투약·귀가" sub={careItems.length ? "확인하면 보호자께 알림이 가요" : "오늘 요청은 모두 확인했어요"} num={careItems.length} unit="건" />
            <Link to="/teacher/class" className="flex min-h-[148px] flex-col rounded-[26px] bg-card p-4 shadow-card active:scale-[.98]">
              <h3 className="font-display text-headline font-bold">{meal && !meal.today ? `${meal.label} 식단` : "오늘 식단"}</h3>
              {meal ? (
                <div className="mt-2.5 grid gap-1.5">
                  <MealLine label="점심" text={meal.lunch} />
                  {meal.snack && <MealLine label="간식" text={meal.snack} />}
                </div>
              ) : (
                <p className="mt-1 text-footnote text-ink2">식단표를 열어 확인해요</p>
              )}
            </Link>
          </div>

          {/* 가끔 여는 것 */}
          <nav aria-label="더 보기" className="mt-5 flex flex-wrap gap-2">
            {[
              ["/teacher/feed", "원 소식과 앨범"],
              ["/teacher/busy", "바쁜 시간"],
              ["/teacher/class-consents", "보호자 동의 현황"],
            ].map(([to, label]) => (
              <Link key={to} to={to} className="inline-flex h-10 items-center gap-1 rounded-full bg-card px-3.5 text-footnote font-semibold text-ink shadow-card active:scale-[.97]">
                {label}
                <Icon name="chevR" className="size-3.5 text-ink2" />
              </Link>
            ))}
          </nav>
        </QueryState>
      </div>
    </div>
  );
}

function SectionHead({ title, right }: { title: string; right?: string }) {
  return (
    <div className="mb-2.5 mt-6 flex items-end justify-between px-1">
      <h2 className="font-display text-[19px] font-bold">{title}</h2>
      {right && <span className="text-caption font-semibold text-ink2">{right}</span>}
    </div>
  );
}

function Chip({ children }: { children: React.ReactNode }) {
  return <span className="rounded-full bg-on-brand/18 px-2.5 py-1 text-caption font-bold">{children}</span>;
}

function MealLine({ label, text }: { label: string; text: string }) {
  return (
    <p className="flex gap-1.5 rounded-xl bg-g px-2.5 py-2 text-footnote">
      <b className="shrink-0">{label}</b>
      <span className="min-w-0 truncate text-ink2">{text}</span>
    </p>
  );
}

/** 큰 숫자 카드. 카드 전체가 눌린다 */
function Tile({ to, tone, icon, title, sub, num, unit }: { to: string; tone: string; icon: string; title: string; sub: string; num: number; unit: string }) {
  return (
    <Link to={to} className={`relative flex min-h-[148px] flex-col overflow-hidden rounded-[26px] p-4 active:scale-[.98] ${tone}`}>
      <h3 className="font-display text-headline font-bold">{title}</h3>
      <p className="mt-0.5 pr-2 text-footnote leading-snug text-ink2">{sub}</p>
      <p className="mt-auto text-[36px] font-black leading-none tracking-[-0.04em] tabular-nums">
        {num}
        <small className="ml-0.5 text-callout font-bold">{unit}</small>
      </p>
      <span aria-hidden className="absolute bottom-3 right-3 grid size-12 place-items-center rounded-2xl bg-card/75">
        <Icon name={icon} className="size-6" />
      </span>
    </Link>
  );
}
