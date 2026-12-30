/* 학부모 v2 틀. 캔버스 '학부모 · 첫 화면은 우리 아이 하나'(P1~P13)의 5칸 탭 그대로. 12/22 */
import { Link, Outlet, useLocation, useNavigate, useNavigationType } from "react-router";
import { useSession } from "@/app/session";
import { THEME_KEY } from "@/app/theme";
import { Suspense, useEffect, useLayoutEffect, useRef, type ReactNode } from "react";
import { MainLogo } from "@/components/Brand";
import { OfflineBar } from "@/components/OfflineBar";
import { nameI } from "@/domain/notes";
import { BUDDY, useChild, useTodayRequests } from "./data";
import { WebRail } from "./Todo";
import { useScrolled } from "./motion";
import { PullRefresh } from "./AppFeel";
import "./pv2.css";
import "../weekplan.css";

const S = (w: number, sw = 1.8) => ({ width: w, height: w, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: sw, strokeLinecap: "round" as const, strokeLinejoin: "round" as const, "aria-hidden": true });
/* 아이콘은 캔버스 보드에 그려진 것과 같은 선 */
export const Ic = {
  home: <svg {...S(22)}><path d="M4 10.5 12 4l8 6.5V20a1 1 0 0 1-1 1h-5v-6h-4v6H5a1 1 0 0 1-1-1z" /></svg>,
  feed: <svg {...S(22)}><rect x="4" y="5" width="16" height="14" rx="2" /><circle cx="9" cy="10" r="1.6" /><path d="m5 17 5-5 4 4 2-2 3 3" /></svg>,
  req: <svg {...S(22)}><path d="M5 5h14a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H9l-4 3V6a1 1 0 0 1 1-1z" /></svg>,
  all: <svg {...S(22)}><rect x="4" y="4" width="6.5" height="6.5" rx="1.5" /><rect x="13.5" y="4" width="6.5" height="6.5" rx="1.5" /><rect x="4" y="13.5" width="6.5" height="6.5" rx="1.5" /><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.5" /></svg>,
  bell: <svg {...S(22)}><path d="M6 16V11a6 6 0 1 1 12 0v5l1.5 2h-15z" /><path d="M10 20a2 2 0 0 0 4 0" /></svg>,
  bus: <svg {...S(18)}><rect x="5" y="4" width="14" height="13" rx="3" /><path d="M5 11h14M8 20v-3M16 20v-3" /></svg>,
  call: <svg {...S(18)}><path d="M6 4h3l1.5 4.5L8.5 10a12 12 0 0 0 5.5 5.5l1.5-2L20 15v3a2 2 0 0 1-2.2 2A15.5 15.5 0 0 1 4 6.2 2 2 0 0 1 6 4z" /></svg>,
  check: <svg {...S(16, 2)}><path d="m5 12 4.5 4.5L19 7" /></svg>,
  plus: <svg {...S(20, 2)}><path d="M12 5v14M5 12h14" /></svg>,
  chev: <svg {...S(16)}><path d="m9 6 6 6-6 6" /></svg>,
  back: <svg {...S(18, 2)}><path d="m15 6-6 6 6 6" /></svg>,
  close: <svg {...S(20, 2)}><path d="M6 6l12 12M18 6 6 18" /></svg>,
  prev: <svg {...S(26, 2)}><path d="m15 5-7 7 7 7" /></svg>,
  next: <svg {...S(26, 2)}><path d="m9 5 7 7-7 7" /></svg>,
  x: <svg {...S(12, 2.6)}><path d="M6 6l12 12M18 6 6 18" /></svg>,
  video: <svg {...S(18)}><rect x="3" y="6" width="13" height="12" rx="2" /><path d="m16 10 5-3v10l-5-3z" /></svg>,
  up: <svg {...S(18, 2.2)}><path d="M12 19V5M5 12l7-7 7 7" /></svg>,
  search: <svg {...S(18)}><circle cx="11" cy="11" r="7" /><path d="m20 20-4-4" /></svg>,
  tInquiry: <svg {...S(18)}><path d="M5 5h14v10H9l-4 4z" /></svg>,
  tConsult: <svg {...S(18)}><rect x="4" y="5" width="16" height="15" rx="2" /><path d="M4 10h16M9 3v4M15 3v4" /></svg>,
  tComplaint: <svg {...S(18)}><path d="M6 21V4M6 4h11l-2 4 2 4H6" /></svg>,
  tMed: <svg {...S(18)}><rect x="3.5" y="9" width="17" height="6" rx="3" transform="rotate(-45 12 12)" /><path d="m9.5 9.5 5 5" /></svg>,
  tPickup: <svg {...S(18)}><circle cx="12" cy="6" r="2.5" /><path d="M8 21l2-7 2 2 2 5M10 14l-2-3 4-2 3 3 3 1" /></svg>,
  out: <svg {...S(18)}><path d="M14 4h4a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-4M10 17l-5-5 5-5M5 12h11" /></svg>,
  person: <svg {...S(18)}><circle cx="12" cy="8" r="4" /><path d="M4 20c1.5-3.5 4.5-5 8-5s6.5 1.5 8 5" /></svg>,
  spark: <svg {...S(18)}><path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6" /></svg>,
  shield: <svg {...S(18)}><path d="M12 3 5 6v6c0 4.5 3 7.5 7 9 4-1.5 7-4.5 7-9V6z" /><path d="m9 12 2 2 4-4" /></svg>,
  menu: <svg {...S(18)}><path d="M3 2v7c0 1.1.9 2 2 2h4a2 2 0 0 0 2-2V2M7 2v20M21 15V2a5 5 0 0 0-5 5v6c0 1.1.9 2 2 2h3Zm0 0v7" /></svg>,
  letter: <svg {...S(18)}><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z" /><path d="M14 2v6h6M8 13h8M8 17h5" /></svg>,
  news: <svg {...S(18)}><rect x="4" y="4" width="16" height="16" rx="2" /><path d="M8 9h8M8 13h8M8 17h5" /></svg>,
  photo: <svg {...S(18)}><rect x="3" y="5" width="18" height="14" rx="2" /><circle cx="9" cy="10" r="1.8" /><path d="m21 16-5-5-8 8" /></svg>,
  lock: <svg {...S(16)}><rect x="5" y="11" width="14" height="9" rx="2" /><path d="M8 11V8a4 4 0 0 1 8 0v3" /></svg>,
};

const TABS = [
  { to: "/parent/home", label: "홈", icon: Ic.home, on: ["/parent/home", "/parent/notes", "/parent/notifications"] },
  { to: "/parent/feed", label: "피드", icon: Ic.feed, on: ["/parent/feed", "/parent/album"] },
  { to: "/parent/buddy", label: "묻고 전하기", icon: null, on: ["/parent/buddy"] },
  { to: "/parent/requests", label: "요청", icon: Ic.req, on: ["/parent/requests"] },
  { to: "/parent/all", label: "전체", icon: Ic.all, on: ["/parent/all", "/parent/memory", "/parent/consultations", "/parent/bus"] },
];

/** 옮기는 방향: 탭 첫 화면끼리는 tab, 첫 화면에서 안쪽은 push, 안쪽에서 첫 화면으로는 pop */
function navDir(from: string, to: string) {
  const root = (p: string) => TABS.some((t) => t.to === p);
  const depth = (p: string) => p.split("/").filter(Boolean).length;
  if (root(from) && root(to)) return "tab";
  if (root(from)) return "push";
  if (root(to)) return "pop";
  return depth(to) < depth(from) ? "pop" : "push";
}

/* 뒤로 가기에 적힌 이름과 실제로 가는 곳을 맞춘다(12/24 #740): 목록 화면에서 안쪽 화면을 열면 그 목록을 기억해 두고, 뒤로는 거기로 간다.
   새로고침했거나 목록을 거치지 않고 열었으면 화면마다 정해 둔 곳으로 간다 */
const LISTS: Record<string, string> = { "/parent/home": "홈", "/parent/feed": "피드", "/parent/requests": "요청", "/parent/all": "전체", "/parent/notifications": "알림", "/parent/consultations": "상담", "/parent/all/care-history": "하원·투약 기록" };
const cameFrom = new Map<string, { to: string; label: string }>();
let last = { path: "", full: "" };
function remember(path: string, full: string) {
  if (last.path && last.path !== path) {
    const label = LISTS[last.path];
    if (label) cameFrom.set(path, { to: last.full, label });
    else cameFrom.delete(path);
  }
  last = { path, full };
}
/** 안쪽 화면의 뒤로: 열어 본 목록, 모르면 base */
export function useBackTo(base: { to: string; label: string }) {
  return cameFrom.get(useLocation().pathname) ?? base;
}

const parentScrollPositions = new Map<string, number>();
/** 지나온 화면. 이미 지나온 곳으로 가면 돌아온 것으로 본다(뒤로 가기 글자도 링크라 주소만으로는 모른다) */
const trail: string[] = [];

export function ParentV2Layout() {
  const { pathname, search } = useLocation();
  remember(pathname, pathname + search); /* 아래 화면이 그려지기 전에 적어 둔다 */
  /* 요청 탭 숫자: 요청 탭에 보이는 것(상담·문의·민원)만. 투약·귀가는 홈에서 본다 */
  const actNow = useTodayRequests().actNow.filter((r) => r.type !== "medication" && r.type !== "pickup");
  const { child } = useChild();
  const { signOut } = useSession();
  const nav = useNavigate();
  const isOn = (t: (typeof TABS)[number]) => t.on.some((p) => pathname === p || pathname.startsWith(p + "/"));
  const buddy = TABS[2];
  /* 웹 오른쪽 칸은 홈에만(12/22 성주 A안: 요청·피드·전체는 본문만 넓게) */
  const rail = false; /* 12/23 성주: 웹 홈도 오른쪽 칸 없이 가로로 펼친다 */
  const homeWide = pathname === "/parent/home";
  /* 대화 화면(묻고 전하기·요청 상세)과 상담 방은 읽는 폭이 따로다 */
  const wide = !homeWide && !/^\/parent\/(requests\/.|consultations\/.)/.test(pathname);
  /* 떠 있는 밝게·어둡게 버튼은 이 틀에서 숨긴다(아래 탭을 가린다) */
  useEffect(() => { document.documentElement.classList.add("pv2-on"); return () => document.documentElement.classList.remove("pv2-on"); }, []);
  /* 12/24 #740: 폰 설정이 어두우면 공용 카드 색만 어두워지고 학부모 글자는 남색으로 남아 안 보였다.
     사용자가 고른 화면 모드가 없을 때만 기기 설정을 data-theme으로 옮겨, 이 틀의 어두운 색도 같이 켠다 */
  useLayoutEffect(() => {
    const html = document.documentElement;
    const m = window.matchMedia("(prefers-color-scheme: dark)");
    /* 내 정보에서 고른 모드(yuchion.theme)가 있으면 건드리지 않는다 */
    const chosen = () => { try { return !!localStorage.getItem(THEME_KEY); } catch { return false; } };
    const sync = () => { if (chosen()) return; if (m.matches) html.dataset.theme = "dark"; else delete html.dataset.theme; };
    sync();
    m.addEventListener("change", sync);
    return () => { m.removeEventListener("change", sync); if (!chosen()) delete html.dataset.theme; };
  }, []);
  const root = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const prior = window.history.scrollRestoration;
    window.history.scrollRestoration = "manual";
    return () => { window.history.scrollRestoration = prior; };
  }, []);
  const prev = useRef(pathname);
  /* 새로 들어가면 맨 위(요청 대화는 최신 말), 돌아오거나 탭을 오가면 보던 자리에서 시작한다(12/30).
     내용이 늦게 와서 자리가 모자랄 때만 잠깐 따라가고, 손을 대거나 자리에 닿으면 멈춰 다시 끌고 가지 않는다 */
  const navType = useNavigationType();
  useLayoutEffect(() => {
    const from = prev.current;
    const at = trail.indexOf(pathname);
    const back = at >= 0 || (from !== pathname && navDir(from, pathname) !== "push") || (from !== pathname && navType === "POP");
    if (at >= 0) trail.length = at + 1; else trail.push(pathname);
    if (!back) parentScrollPositions.delete(pathname);
    const chat = /^\/parent\/requests\/./.test(pathname);
    /* 묻고 전하기는 들어올 때마다 새 대화라 예전 자리가 없다. 새 말은 그 화면이 스스로 따라 내려간다 */
    const target = chat ? Infinity : pathname === "/parent/buddy" ? 0 : parentScrollPositions.get(pathname) ?? 0;
    let settling = target > 0;
    const place = () => {
      const max = document.documentElement.scrollHeight - window.innerHeight;
      window.scrollTo(0, Math.min(target, Math.max(0, max)));
      if (!chat && max >= target) stop();
    };
    const observer = new MutationObserver(() => { if (settling) place(); });
    const stop = () => { settling = false; observer.disconnect(); };
    const HANDS = ["wheel", "touchstart", "pointerdown", "keydown"] as const;
    if (settling && root.current) {
      observer.observe(root.current, { childList: true, subtree: true });
      HANDS.forEach((k) => window.addEventListener(k, stop, { passive: true }));
    }
    place();
    const timer = window.setTimeout(stop, 1200);
    const save = () => { if (!settling) parentScrollPositions.set(pathname, window.scrollY); };
    window.addEventListener("scroll", save, { passive: true });
    return () => {
      window.removeEventListener("scroll", save);
      HANDS.forEach((k) => window.removeEventListener(k, stop));
      window.clearTimeout(timer);
      stop();
    };
  }, [pathname]); // eslint-disable-line react-hooks/exhaustive-deps -- 들어올 때 한 번만 자리를 잡는다
  /* 묻고 전하기: 새 말이나 확인 카드가 나온 뒤 늦게 붙는 안내(쉬는 날 등)로 카드가 커지면 끝까지 한 번 더 따라간다.
     새 말이 나온 뒤 2초 동안만이고, 손으로 움직이면 바로 멈춘다 */
  useEffect(() => {
    const el = root.current;
    if (pathname !== "/parent/buddy" || !el) return;
    let until = 0, chat: Element | null = null;
    const follow = () => {
      if (Date.now() > until) return;
      const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
      chat?.lastElementChild?.scrollIntoView({ block: "end", behavior: still ? "auto" : "smooth" });
    };
    const grown = new ResizeObserver(follow);
    const said = new MutationObserver(() => { until = Date.now() + 2000; });
    const find = () => {
      const now = el.querySelector("main.chat");
      if (!now || now === chat) return;
      grown.disconnect(); said.disconnect();
      chat = now;
      grown.observe(now); said.observe(now, { childList: true });
    };
    const mount = new MutationObserver(find);
    mount.observe(el, { childList: true });
    find();
    const stop = () => { until = 0; };
    window.addEventListener("wheel", stop, { passive: true });
    window.addEventListener("touchmove", stop, { passive: true });
    return () => {
      [mount, said, grown].forEach((o) => o.disconnect());
      window.removeEventListener("wheel", stop);
      window.removeEventListener("touchmove", stop);
    };
  }, [pathname]);
  /* 화면 옮김: 더 안쪽으로 가면 오른쪽에서 밀려 들어오고, 돌아가면 왼쪽에서, 탭끼리는 겹쳐 바뀐다 */
  useLayoutEffect(() => {
    const el = root.current;
    const from = prev.current;
    prev.current = pathname;
    if (!el || from === pathname) return;
    const dir = navDir(from, pathname);
    el.removeAttribute("data-nav");
    void el.offsetWidth; /* 같은 방향으로 연달아 옮겨도 다시 움직이게 */
    el.setAttribute("data-nav", dir);
    /* 끝나면 바로 뗀다: 데이터가 와서 본문이 바뀔 때 다시 미끄러지지 않게 */
    const t = window.setTimeout(() => el.removeAttribute("data-nav"), 420);
    return () => window.clearTimeout(t);
  }, [pathname]);
  const scrolled = useScrolled(4);
  return (
    <div ref={root} className={`pv2${rail ? " has-rail" : homeWide ? " home-wide" : wide ? " wide" : ""}`}>
      {/* 맨 위 상태 막대 자리: 내용이 밑으로 지나가면 반투명 재질이 깔린다(앱에서만 높이가 있다) */}
      <div className={`edge${scrolled ? " on" : ""}`} aria-hidden="true" />
      <PullRefresh />
      <OfflineBar />
      {/* 넓은 화면(1024px 이상): 팀 서버 학부모 화면처럼 왼쪽 메뉴. 아래 탭과 같은 항목, 유치온 친구는 맨 아래 카드 */}
      <aside className="side" aria-label="주 메뉴">
        <Link to="/parent/home" className="side-logo" aria-label="유치온 홈"><MainLogo className="h-7" /></Link>
        {child && <p className="side-who">{nameI(child.display_name)} 보호자</p>}
        <nav className="side-nav">
          {TABS.filter((t) => t.icon).map((t) => {
            const on = isOn(t);
            return (
              <Link key={t.to} to={t.to} className={`side-it${on ? " on" : ""}`} aria-current={on ? "page" : undefined}>
                {t.icon}<span>{t.label}</span>
                {t.label === "요청" && actNow.length > 0 && <b className="side-nb" aria-label={`할 일 ${actNow.length}건`}>{actNow.length}</b>}
              </Link>
            );
          })}
        </nav>
        <Link to={buddy.to} className={`side-buddy${isOn(buddy) ? " on" : ""}`} aria-current={isOn(buddy) ? "page" : undefined}>
          <img src={BUDDY} alt="" /><span><b>묻고 전하기</b><small>알림장을 묻거나 선생님께 전할 말을 남겨요</small></span>
        </Link>
        <button type="button" className="side-out" onClick={() => { signOut(); nav("/login"); }}>{Ic.out}로그아웃</button>
      </aside>
      <Suspense fallback={<main className="body"><div className="skel" /></main>}>
        <Outlet />
      </Suspense>
      {rail && <WebRail />}
      <nav className="tabs t5" aria-label="주 메뉴" data-bottom-bar>
        {TABS.map((t) => {
          const on = isOn(t);
          return (
            <Link key={t.to} to={t.to} className={`tab${t.icon ? "" : " ctr"}${on ? " on" : ""}`} aria-current={on ? "page" : undefined} aria-label={t.icon ? undefined : "묻기, 묻고 전하기"}>
              {t.icon ?? <img src={BUDDY} alt="" />}
              {t.label === "요청" && actNow.length > 0 && <span className="nb" aria-label={`할 일 ${actNow.length}건`}>{actNow.length}</span>}
              {/* 가운데 캐릭터 아래에도 이름을 적는다. 그림만으로는 못 찾는 분이 있었다(12/30 QA, 성주님 '묻기'로 정함). 좁은 칸이라 짧게 */}
              {t.icon ? t.label : "묻기"}
            </Link>
          );
        })}
      </nav>
    </div>
  );
}

/** 탭 첫 화면 머리: 제목과 한 줄 */
export function Top({ title, sub, children }: { title: string; sub?: string; children?: ReactNode }) {
  return (
    <header className="top" style={children ? { flexDirection: "column", alignItems: "stretch", gap: 10 } : undefined}>
      <div><h1 className="ttl">{title}</h1>{sub && <p className="sub">{sub}</p>}</div>
      {children}
    </header>
  );
}

/** 안쪽 화면 머리: 뒤로 + 제목 (P4·P7·P9·P13).
    아이폰 앱처럼 '뒤로' 막대는 위에 붙어 있고, 큰 제목이 지나가면 막대에 재질과 작은 제목이 나타난다 */
export function BackTop({ to, label, title, sub, right }: { to: string; label: string; title: string; sub?: string; right?: ReactNode }) {
  const scrolled = useScrolled(40);
  return (
    <>
      <div className={`navbar${scrolled ? " on" : ""}`}>
        <Link className="back" to={to}>{Ic.back}{label}</Link>
        <span className="navbar-t" aria-hidden={!scrolled}>{title}</span>
        <span className="navbar-r" />
      </div>
      <header className="top under-nav" style={{ flexDirection: "column", alignItems: "stretch", gap: 2 }}>
        <div className="between"><div style={{ minWidth: 0 }}><h1 className="ttl">{title}</h1>{sub && <p className="sub">{sub}</p>}</div>{right}</div>
      </header>
    </>
  );
}

export function Fab({ to, label }: { to: string; label: string }) {
  return <Link className="fab" to={to}>{Ic.plus}{label}</Link>;
}

/** 아이 동그라미: 이름 첫 글자 */
export function Av({ name, size = "lg", tone = "c1", children }: { name?: string; size?: "lg" | "sm" | ""; tone?: string; children?: ReactNode }) {
  return <div className={`av ${size} ${tone}`} aria-hidden="true">{children ?? (name ? name.slice(0, 1) : "")}</div>;
}
