import { ASK_TITLE } from "@/domain/agentNames";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link, Outlet, useLocation, useNavigate } from "react-router";
import { MeSheet } from "@/components/MeSheet";
import { TabBar, tabOn } from "@/components/TabBar";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { careToCheck, useCareRequests } from "@/api/care";
import { inboxReviewCount, useCards } from "@/api/cards";
import { useNotes } from "@/api/notes";
import { useFollowups, useReviewList } from "@/api/reviews";
import { todayKST } from "@/domain/notes";
import { useSession } from "@/app/session";
import { navKind } from "@/v2/live/keepScroll";
import { OfflineBar } from "@/components/OfflineBar";
import { MainLogo, SymbolMark } from "@/components/Brand";
import { Icon } from "@/components/Icon";
import type { Role } from "@/domain/types";

/** 안쪽으로 가면 오른쪽에서, 돌아가면 왼쪽에서, 탭끼리는 겹쳐 바뀐다. 규칙과 시간은 학부모 화면과 같다(12/24 두 화면 통일) */
function useNavMotion() {
  const { pathname } = useLocation();
  const prev = useRef(pathname);
  useLayoutEffect(() => {
    const from = prev.current;
    prev.current = pathname;
    if (from === pathname) return;
    const el = document.documentElement;
    el.dataset.vnav = navKind(from, pathname);
    const t = window.setTimeout(() => delete el.dataset.vnav, 420);
    return () => window.clearTimeout(t);
  }, [pathname]);
}

/**
 * 교사·원장 화면 틀. 웹 우선: 1024px 이상은 왼쪽 메뉴, 그보다 좁으면 아래 탭 바.
 * 원장도 현황·받은함·검토함·원 소식은 같은 탭 규칙으로 이동한다.
 */
export function StaffLayout({ role }: { role: Exclude<Role, "parent"> }) {
  const { signOut, user } = useSession();
  useNavMotion();
  useEffect(() => {
    const prior = window.history.scrollRestoration;
    window.history.scrollRestoration = "manual";
    return () => { window.history.scrollRestoration = prior; };
  }, []);
  const nav = useNavigate();
  const { data } = useCards("review", "all", role === "director");
  /* 담임 받은함 배지도 InboxV2('선생님 차례')와 같은 v2-inbox 캐시·전체 페이지를 써서 목록과 숫자가 어긋나지 않게 한다 */
  const v2Review = useQuery({
    enabled: role === "teacher",
    queryKey: ["v2-inbox", "all", "needs_review"],
    refetchInterval: 30_000,
    queryFn: async () => {
      const first = await api<{ items: { id: string; kind: string }[]; total: number }>("/api/v1/cards?filter=needs_review&size=100&page=1");
      const items = [...first.items];
      for (let page = 2; page <= 100 && items.length < first.total; page++) {
        const next = await api<{ items: { id: string; kind: string }[]; total: number }>(`/api/v1/cards?filter=needs_review&size=100&page=${page}`);
        if (!next.items.length) break;
        items.push(...next.items);
      }
      return { ...first, items };
    },
  });
  const today = todayKST();
  const classroomId = role === "teacher" ? user?.classroom_ids[0] : undefined;
  const notes = useNotes(classroomId, today);
  const care = useCareRequests(classroomId);
  /* 선생님 받은함의 '선생님 차례' 숫자와 같게, 먼저 정할 글(긴급인지 정할 글)도 센다. 원장님께 올린 글은 원장님이 정한다. 캐시는 받은함·홈과 같이 쓴다 */
  const judge = useQuery({
    enabled: role === "teacher", queryKey: ["v2-inbox", "uncertain"], refetchInterval: 30_000,
    queryFn: () => api<{ total: number; items: { kind: string }[] }>("/api/v1/cards?filter=uncertain&size=50"),
  });
  /* 반 알림장 확인은 받은함에서 빼고 알림장 숫자가 센다(12/28). 오늘 것은 알림장으로 세고, 지난날 다 보내지 못한 것은 한 건씩 더한다 */
  const batches = useQuery({
    enabled: role === "teacher", queryKey: ["v2-inbox", "note-batches", "needs_review"], refetchInterval: 30_000,
    queryFn: () => api<{ total: number }>("/api/v1/cards?filter=needs_review&kind=daily_note&size=1"),
  }).data?.total ?? 0;
  const mixed = useFollowups(role === "teacher");
  const teacherReview = role === "teacher" ? v2Review.data : undefined;
  const review = inboxReviewCount({
    role,
    reviewTotal: teacherReview ? teacherReview.items.length : (data?.counts.review ?? 0),
    reviewItems: teacherReview ? teacherReview.items : (data?.items ?? []),
    uncertainTotal: judge.data?.total,
    uncertainItems: judge.data?.items,
    mixedCount: mixed.left.length,
  });
  /* 12/22 받은함 숫자 = 보호자 글 확인 필요, 홈 숫자 = AI가 확인을 기다리는 일(검토함).
     오늘 케어 요청은 홈의 '오늘 케어' 카드가 이미 세므로 홈 탭 배지에서 빼고(AgentSummary와 같은 기준), 다른 날 케어·상담 준비처럼 홈 '정해 주세요'에 뜨는 항목만 센다 */
  const reviewList = useReviewList(role === "teacher" ? undefined : false);
  const aiCheck = role !== "teacher" || care.isLoading || mixed.loading
    ? 0
    : reviewList.data?.filter((r) => r.allowed_actions.length && r.target.source_kind !== "daily_note_revision" && !r.target.card_id && !mixed.cardOf(r) && !care.data?.some((c) => careToCheck(c, today) && c.id === r.target.source_id && c.type === r.target.work_type)).length ?? 0;
  const unsent = notes.data?.filter((n) => n.status !== "sent") ?? [];
  const toCheck = unsent.filter((n) => n.status !== "ready").length;
  const noteLeft = (toCheck || (unsent.length ? 1 : 0)) + Math.max(0, batches - (unsent.length ? 1 : 0)); /* 모두 확인했으면 보내기 한 건 */
  const base = `/${role}`;
  /* 11/27까지 교사 탭은 홈 · 알림장 (문의는 따로, 11/20 제안) */
  const items =
    role === "teacher"
      ? [
          { to: `${base}/home`, icon: "home", label: "홈", count: aiCheck, also: [`${base}/care`, `${base}/child`, `${base}/records`, `${base}/notifications`, `${base}/notify-settings`, `${base}/soon`] },
          { to: `${base}/notes`, icon: "document", label: "알림장", count: noteLeft },
          { to: `${base}/inbox`, icon: "inbox", label: "받은함", count: review },
          /* 12/18 성주: 선생님은 '내 정보' 자리에 전체(캔버스 v2). 로그아웃은 전체 맨 아래, 넓은 화면은 옆 메뉴 맨 아래 */
          { to: `${base}/all`, icon: "grid", label: "전체", count: 0, also: [`${base}/calendar`, `${base}/busy`, `${base}/class-consents`, `${base}/class-faces`, `${base}/consults`, `${base}/join-requests`, `${base}/me`, `${base}/class`, `${base}/feed`, `${base}/memory`, `${base}/photos`] },
        ]
      : [
          { to: `${base}/overview`, icon: "home", label: "현황", count: 0, also: [`${base}/care`, `${base}/notifications`, `${base}/calendar`] },
          { to: `${base}/inbox`, icon: "inbox", label: "받은함", count: review },
          { to: `${base}/reviews`, icon: "approve", label: "검토함", count: 0 },
          { to: `${base}/feed`, icon: "class", label: "원 소식", count: 0 },
        ];
  const [me, setMe] = useState(false);
  const { pathname } = useLocation();

  useLayoutEffect(() => {
    window.scrollTo(0, 0);
  }, [pathname]);

  return (
    <div className={`min-h-full lg:grid lg:grid-cols-[232px_1fr] ${role === "teacher" ? "[--tab-lift:20px] lg:[--tab-lift:0px]" : ""}`}>
      <aside className="sticky top-0 hidden h-dvh flex-col gap-6 border-r border-sep bg-card px-4 py-6 lg:flex">
        <div className="px-2">
          <MainLogo className="h-10" />
        </div>
        <div className="px-2 text-sub text-ink2">{user?.display_name ?? (role === "teacher" ? "선생님" : "원장")}</div>
        <nav className="grid gap-1" aria-label="주 메뉴">
          {items.map((it) => (
            <Link
              key={it.to}
              to={it.to}
              aria-current={tabOn(pathname, it) ? "page" : undefined}
              className={`flex items-center gap-3 rounded-xl px-3 py-2.5 text-body font-semibold transition-colors ${tabOn(pathname, it) ? "bg-tint text-accent-ink" : "text-ink hover:bg-fill"}`}
            >
              <Icon name={it.icon} className="size-5" />
              <span className="flex-1">{it.label}</span>
              {it.count > 0 && <span className="rounded-full bg-accent px-2 text-cap font-bold text-on-accent tabular-nums">{it.count}</span>}
            </Link>
          ))}
        </nav>
        <Link to={`${base}/ask`} aria-current={tabOn(pathname, { to: `${base}/ask` }) ? "page" : undefined} className={`flex items-center gap-3 rounded-xl px-3 py-2.5 text-body font-semibold transition-colors ${tabOn(pathname, { to: `${base}/ask` }) ? "bg-tint text-accent-ink" : "text-ink hover:bg-fill"}`}>
          <SymbolMark motion="curious" className="size-5" />
          {ASK_TITLE}
        </Link>
        {/* 원장은 아래 탭 바의 '내 정보'가 웹 폭에서는 숨는다. 원 준비·초대·연결 요청·동의 내역이 거기 들어 있어서 왼쪽 메뉴에도 둔다 */}
        {role === "director" && (
          <button type="button" className="mt-auto flex items-center gap-3 rounded-xl px-3 py-2.5 text-body font-semibold text-ink hover:bg-fill" onClick={() => setMe(true)}>
            <Icon name="profile" className="size-5" />
            내 정보
          </button>
        )}
        <button
          className={`${role === "director" ? "" : "mt-auto "}flex items-center gap-3 rounded-xl px-3 py-2.5 text-sub text-ink2 hover:bg-fill`}
          onClick={() => {
            signOut();
            nav("/login");
          }}
        >
          <Icon name="logout" className="size-5" />
          로그아웃
        </button>
      </aside>

      <main className="min-w-0 pb-[calc(76px+env(safe-area-inset-bottom)+var(--tab-lift,0px))] lg:pb-0">
        <OfflineBar />
        <Outlet />
      </main>

      <MeSheet open={me} onClose={() => setMe(false)} />
      <TabBar center={role === "teacher" ? { to: `${base}/ask`, label: ASK_TITLE, mascot: true } : undefined} className="max-w-none lg:hidden" items={items.map((it) => ({ to: it.to, icon: it.icon, label: it.label, count: it.count, also: it.also }))} extra={role === "teacher" ? undefined : { icon: "profile", label: "내 정보", onClick: () => setMe(true) }} />
    </div>
  );
}
