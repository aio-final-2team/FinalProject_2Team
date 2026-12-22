/* 학부모 v2 틀. 캔버스 '학부모 · 첫 화면은 우리 아이 하나'(P1~P13)의 5칸 탭 그대로. 12/22 */
import { Link, Outlet, useLocation } from "react-router";
import { Suspense, useEffect, type ReactNode } from "react";
import { BUDDY, useTodayRequests } from "./data";
import "./pv2.css";

const S = (w: number, sw = 1.8) => ({ width: w, height: w, viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", strokeWidth: sw, strokeLinecap: "round" as const, strokeLinejoin: "round" as const, "aria-hidden": true });
/* 아이콘은 캔버스 보드에 그려진 것과 같은 선 */
export const Ic = {
  home: <svg {...S(22)}><path d="M4 10.5 12 4l8 6.5V20a1 1 0 0 1-1 1h-5v-6h-4v6H5a1 1 0 0 1-1-1z" /></svg>,
  feed: <svg {...S(22)}><rect x="4" y="5" width="16" height="14" rx="2" /><circle cx="9" cy="10" r="1.6" /><path d="m5 17 5-5 4 4 2-2 3 3" /></svg>,
  req: <svg {...S(22)}><path d="M5 5h14a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H9l-4 3V6a1 1 0 0 1 1-1z" /></svg>,
  all: <svg {...S(22)}><rect x="4" y="4" width="6.5" height="6.5" rx="1.5" /><rect x="13.5" y="4" width="6.5" height="6.5" rx="1.5" /><rect x="4" y="13.5" width="6.5" height="6.5" rx="1.5" /><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1.5" /></svg>,
  bell: <svg {...S(22)}><path d="M6 16V11a6 6 0 1 1 12 0v5l1.5 2h-15z" /><path d="M10 20a2 2 0 0 0 4 0" /></svg>,
  bus: <svg {...S(18)}><rect x="5" y="4" width="14" height="13" rx="3" /><path d="M5 11h14M8 20v-3M16 20v-3" /></svg>,
  check: <svg {...S(16, 2)}><path d="m5 12 4.5 4.5L19 7" /></svg>,
  plus: <svg {...S(20, 2)}><path d="M12 5v14M5 12h14" /></svg>,
  chev: <svg {...S(16)}><path d="m9 6 6 6-6 6" /></svg>,
  back: <svg {...S(18, 2)}><path d="m15 6-6 6 6 6" /></svg>,
  video: <svg {...S(18)}><rect x="3" y="6" width="13" height="12" rx="2" /><path d="m16 10 5-3v10l-5-3z" /></svg>,
  up: <svg {...S(18, 2.2)}><path d="M12 19V5M5 12l7-7 7 7" /></svg>,
  search: <svg {...S(18)}><circle cx="11" cy="11" r="7" /><path d="m20 20-4-4" /></svg>,
};

const TABS = [
  { to: "/parent/home", label: "우리 아이", icon: Ic.home, on: ["/parent/home", "/parent/notes", "/parent/notifications"] },
  { to: "/parent/feed", label: "피드", icon: Ic.feed, on: ["/parent/feed", "/parent/album"] },
  { to: "/parent/buddy", label: "유치온 친구", icon: null, on: ["/parent/buddy"] },
  { to: "/parent/requests", label: "요청", icon: Ic.req, on: ["/parent/requests"] },
  { to: "/parent/all", label: "전체", icon: Ic.all, on: ["/parent/all", "/parent/memory", "/parent/consultations", "/parent/bus"] },
];

export function ParentV2Layout() {
  const { pathname } = useLocation();
  const { actNow } = useTodayRequests();
  /* 떠 있는 밝게·어둡게 버튼은 이 틀에서 숨긴다(아래 탭을 가린다) */
  useEffect(() => { document.documentElement.classList.add("pv2-on"); return () => document.documentElement.classList.remove("pv2-on"); }, []);
  useEffect(() => { window.scrollTo(0, 0); }, [pathname]);
  return (
    <div className="pv2">
      <Suspense fallback={<main className="body"><div className="skel" /></main>}>
        <Outlet />
      </Suspense>
      <nav className="tabs t5" aria-label="주 메뉴" data-bottom-bar>
        {TABS.map((t) => {
          const on = t.on.some((p) => pathname === p || pathname.startsWith(p + "/"));
          return (
            <Link key={t.to} to={t.to} className={`tab${t.icon ? "" : " ctr"}${on ? " on" : ""}`} aria-current={on ? "page" : undefined}>
              {t.icon ?? <img src={BUDDY} alt="" />}
              {t.label === "요청" && actNow.length > 0 && <span className="nb" aria-label={`할 일 ${actNow.length}건`}>{actNow.length}</span>}
              {t.label}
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

/** 안쪽 화면 머리: 뒤로 + 제목 (P4·P7·P9·P13) */
export function BackTop({ to, label, title, sub, right }: { to: string; label: string; title: string; sub?: string; right?: ReactNode }) {
  return (
    <header className="top" style={{ flexDirection: "column", alignItems: "stretch", gap: 2 }}>
      <Link className="back" to={to}>{Ic.back}{label}</Link>
      <div className="between"><div style={{ minWidth: 0 }}><h1 className="ttl">{title}</h1>{sub && <p className="sub">{sub}</p>}</div>{right}</div>
    </header>
  );
}

export function Fab({ to, label }: { to: string; label: string }) {
  return <Link className="fab" to={to}>{Ic.plus}{label}</Link>;
}

/** 아이 동그라미: 이름 첫 글자 */
export function Av({ name, size = "lg", tone = "c1", children }: { name?: string; size?: "lg" | "sm" | ""; tone?: string; children?: ReactNode }) {
  return <div className={`av ${size} ${tone}`} aria-hidden="true">{children ?? (name ? name.slice(0, 1) : "")}</div>;
}
