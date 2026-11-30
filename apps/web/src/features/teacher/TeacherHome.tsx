import { Link, useNavigate } from "react-router";
import { useCards } from "@/api/cards";
import { useCareRequests } from "@/api/care";
import { useChildren, useNotes } from "@/api/notes";
import { useSession } from "@/app/session";
import { useRecords } from "@/features/records/store";
import { MainLogo, SymbolMark } from "@/components/Brand";
import { SubButton } from "@/components/Dock";
import { BellLink } from "@/components/BellLink";
import { Icon } from "@/components/Icon";
import { dateLabel, todayKST } from "@/domain/notes";
import { QueryState } from "@/components/QueryState";
import { TodayClass } from "./TodayClass";

/** 홈은 입력 화면이 아니라 API 상태를 요약하고 다음 행동 하나를 안내한다. */
export function TeacherHome() {
  const { user } = useSession();
  const nav = useNavigate();
  const cid = user?.classroom_ids[0];
  const date = todayKST();
  const kids = useChildren(cid);
  const notes = useNotes(cid, date);
  const inbox = useCards("review");
  const { records } = useRecords(cid, date);
  const care = useCareRequests(cid);
  const careOpen = (care.data ?? []).filter((c) => c.status !== "completed").length;

  const recorded = (kids.data ?? []).filter((k) => records[k.id]?.length).length;
  const urgent = (inbox.data?.items ?? []).filter((c) => c.risk === "urgent");
  const list = notes.data ?? [];
  const c = { needs_check: 0, draft: 0, ready: 0, sent: 0 };
  list.forEach((n) => c[n.status]++);
  const allSent = list.length > 0 && c.sent === list.length;
  const allReady = list.length > 0 && c.ready === list.length;
  // TODO(#368): 반·담임 표시 이름 API가 오면 실제 값으로 교체한다.
  const homeTitle = "별빛반 손영민 선생님";

  const noteState = !list.length
    ? { title: "오늘 알림장을 아직 만들지 않았어요", sub: recorded ? `관찰 기록 ${recorded}명의 내용을 반영할 수 있어요` : "오늘 함께한 활동부터 적으면 돼요", action: "알림장 만들기" }
    : allSent
      ? { title: `${c.sent}가정에 알림장을 보냈어요`, sub: "보낸 내용은 알림장에서 다시 볼 수 있어요", action: "보낸 알림장 보기" }
      : c.needs_check
        ? { title: `먼저 확인할 알림장 ${c.needs_check}개`, sub: "표시된 내용만 확인하면 돼요", action: `${c.needs_check}명 확인하기` }
        : c.draft
          ? { title: `문제없이 작성된 알림장 ${c.draft}개`, sub: "한 번에 확인할 수 있어요", action: "초안 확인하기" }
          : allReady
            ? { title: `${list.length}명에게 보낼 준비가 끝났어요`, sub: "마지막으로 받는 사람을 확인해 주세요", action: "알림장 보내기" }
            : { title: "알림장을 확인하고 있어요", sub: `확인 완료 ${c.ready}명`, action: "계속 확인하기" };

  return (
    <div className="mx-auto max-w-[680px] px-4 pb-32 lg:pb-10">
      <div className="flex min-h-[52px] items-center justify-between pt-2">
        <MainLogo className="h-9" />
        <BellLink to="/teacher/notifications" />
      </div>

      {/* 오늘 카드: 반·담임, 날짜, 일정으로 가는 버튼 */}
      <section className="relative mt-1 overflow-hidden rounded-[26px] bg-tint p-5">
        <h1 className="max-w-[16rem] text-large-title font-bold tracking-[-0.01em]">{homeTitle}</h1>
        <p className="mt-0.5 text-footnote font-medium text-ink2">{dateLabel(date)}</p>
        <Link to="/teacher/calendar" className="mt-4 inline-flex h-9 items-center rounded-full bg-card px-3.5 text-footnote font-bold text-accent-ink shadow-card active:scale-[.97]">원 일정 보기</Link>
        <SymbolMark motion="blink" className="pointer-events-none absolute right-5 top-1/2 size-[72px] -translate-y-1/2" />
      </section>

      <QueryState queries={[kids, notes, inbox]} skeleton={3}>
      {urgent.length > 0 && (
        <section className="mt-5 rounded-[22px] bg-ink p-4 text-card">
          <div className="flex items-center justify-between">
            <span className="text-callout font-bold">먼저 확인해요</span>
            <span className="rounded-full bg-card/15 px-2.5 py-0.5 text-caption font-bold">긴급 {urgent.length}건</span>
          </div>
          <h2 className="mt-2 text-headline font-bold">아이 안전과 관련된 요청이 있어요</h2>
          <p className="mt-1 text-footnote opacity-90">{[...new Set(urgent.map((c) => c.urgentReason).filter(Boolean))].join(" · ") || "원장님께도 함께 보고됐어요"}</p>
          <button type="button" onClick={() => nav(`/teacher/inbox/${urgent[0].id}`)} className="mt-3 flex h-[52px] w-full items-center justify-center rounded-md bg-card text-body font-semibold text-ink active:scale-[.98]">
            긴급 요청 확인하기
          </button>
        </section>
      )}

      <h2 className="mb-2.5 mt-6 px-1 text-callout font-bold text-ink">오늘 우리 반</h2>
      <div className="grid grid-cols-2 gap-3">
        <TodayClass />

        <section className="col-span-2 rounded-[24px] bg-ok-tint p-4">
          <span className={`inline-flex rounded-full px-2.5 py-1 text-caption font-bold ${allSent ? "bg-card text-ok" : "bg-card text-accent-ink"}`}>알림장</span>
          <h3 className="mt-2 text-headline font-bold">{noteState.title}</h3>
          <p className="mt-1 text-footnote leading-relaxed text-ink2">{noteState.sub}</p>
          <SubButton className="mt-3 w-full rounded-lg !bg-card" onClick={() => nav("/teacher/notes?tab=notes")}>{noteState.action}</SubButton>
        </section>

        <Tile to="/teacher/inbox" icon="inbox" title="받은함" sub={`보호자 이야기 ${inbox.data?.counts.review ?? 0}건`} count={inbox.data?.counts.review ?? 0} tone="bg-lav-tint" wide />
        {/* 귀가·투약은 확인하면 보호자께 알림이 가는 가벼운 줄로 둔다 */}
        <Link to="/teacher/care" className="col-span-2 flex min-h-[56px] items-center gap-3 rounded-[20px] bg-tint px-4 py-2.5 transition-transform duration-100 active:scale-[.98]">
          <span className="grid size-9 shrink-0 place-items-center rounded-xl bg-card text-accent-ink shadow-card"><Icon name="medication" className="size-[18px]" /></span>
          <span className="min-w-0 flex-1">
            <b className="block text-callout">{careOpen ? `귀가·투약 ${careOpen}건` : "귀가·투약"}</b>
            <span className="block truncate text-footnote text-ink2">{careOpen ? "확인하면 보호자께 알림이 가요" : "확인할 요청이 없어요"}</span>
          </span>
          <Icon name="chevR" className="size-4 shrink-0 text-ink2" />
        </Link>
      </div>

      <Label>더 보기</Label>
      <NavList>
        <NavRow to="/teacher/feed" icon="class" title="원 소식과 앨범" sub="원에 올라온 이야기와 사진을 볼 수 있어요" />
        <NavRow to="/teacher/busy" icon="hourglass" title="바쁜 시간" sub="상담을 받을 수 없는 시간을 정해요" />
        <NavRow to="/teacher/class-consents" icon="document" title="보호자 동의 현황" sub="아이별로 필수 동의를 확인해요" />
      </NavList>

      </QueryState>
    </div>
  );
}

function Label({ children }: { children: React.ReactNode }) {
  return <div className="mb-2.5 mt-6 px-1 text-callout font-bold text-ink">{children}</div>;
}

/** 벤토 칸: 색으로 종류를 나누고, 칸 전체가 눌린다. 개수는 오른쪽 위에 둔다 */
function Tile({ to, icon, title, sub, count = 0, tone, wide = false }: { to: string; icon: string; title: string; sub: string; count?: number; tone: string; wide?: boolean }) {
  return (
    <Link to={to} className={`relative flex rounded-[24px] p-4 transition-transform duration-100 active:scale-[.98] ${wide ? "col-span-2 items-center gap-3" : "min-h-[112px] flex-col justify-between"} ${tone}`}>
      <span className="grid size-11 place-items-center rounded-2xl bg-card text-accent-ink shadow-card"><Icon name={icon} className="size-5" /></span>
      {count > 0 && <span className="absolute right-4 top-3 font-display text-[34px] font-bold leading-none tracking-tight text-accent-ink tabular-nums">{count}</span>}
      <span className={wide ? "block" : "mt-3 block"}>
        <b className="block text-callout">{title}</b>
        <span className="block text-footnote text-ink2">{sub}</span>
      </span>
    </Link>
  );
}

/** 이동 행 묶음. 행 전체가 눌리고 높이 60 이상이라 손가락으로 누르기 쉽다 */
function NavList({ children }: { children: React.ReactNode }) {
  return <ul className="overflow-hidden rounded-xl bg-card shadow-card">{children}</ul>;
}

function NavRow({ to, icon, title, sub, count = 0, soon = false }: { to: string; icon: string; title: string; sub: string; count?: number; soon?: boolean }) {
  return (
    <li className="[&+&]:border-t [&+&]:border-sep">
      <Link to={to} className="flex min-h-[68px] items-center gap-3 px-3.5 py-3 transition-[transform,background-color] duration-100 active:scale-[.99] active:bg-fill">
        <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-tint text-accent-ink"><Icon name={icon} className="size-5" /></span>
        <span className="min-w-0 flex-1">
          <b className="block truncate text-callout">{title}</b>
          <span className="block truncate text-footnote text-ink2">{sub}</span>
        </span>
        {count > 0 && <span className="grid h-6 min-w-6 place-items-center rounded-full bg-accent px-1.5 text-caption font-bold text-on-accent">{count}</span>}
        {soon && <span className="text-caption font-semibold text-ink2">준비 중</span>}
        <Icon name="chevR" className="size-4 shrink-0 text-ink2" />
      </Link>
    </li>
  );
}
