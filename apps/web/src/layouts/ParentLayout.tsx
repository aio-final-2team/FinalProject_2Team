import { Link, Outlet, useLocation, useNavigate } from "react-router";
import { useState } from "react";
import { MeSheet } from "@/components/MeSheet";
import { TabBar, tabOn } from "@/components/TabBar";
import { Icon } from "@/components/Icon";
import { BuddyMotion, MainLogo } from "@/components/Brand";
import { useSession } from "@/app/session";

/** 학부모 공통 화면 틀. PC는 왼쪽 메뉴, 모바일은 아래 탭을 쓴다. */
export function ParentLayout() {
  const { user, signOut } = useSession();
  const nav = useNavigate();
  const { pathname } = useLocation();
  const [me, setMe] = useState(false);
  const items = [
    { to: "/parent/home", icon: "home", label: "홈", also: ["/parent/notifications"] },
    { to: "/parent/feed", icon: "photo", label: "사진" },
    { to: "/parent/requests", icon: "inquiry", label: "요청", not: ["/parent/requests/new"] },
  ];
  return (
    <div className="min-h-full lg:grid lg:grid-cols-[232px_1fr]">
      <aside className="sticky top-0 hidden h-dvh flex-col gap-6 border-r border-sep bg-card px-4 py-6 lg:flex">
        <div className="px-2">
          <MainLogo className="h-10" />
        </div>
        <button type="button" onClick={() => setMe(true)} className="flex items-center gap-2 rounded-xl px-2 py-2 text-left text-sub text-ink2 hover:bg-fill">
          <Icon name="profile" className="size-5" />
          <span className="truncate">{user?.display_name ?? "보호자"}</span>
        </button>
        <nav className="grid gap-1" aria-label="주 메뉴">
          {items.map((it) => (
            <Link
              key={it.to}
              to={it.to}
              aria-current={tabOn(pathname, it) ? "page" : undefined}
              className={`flex items-center gap-3 rounded-xl px-3 py-2.5 text-body font-semibold transition-colors ${tabOn(pathname, it) ? "bg-tint text-accent-ink" : "text-ink hover:bg-fill"}`}
            >
              <Icon name={it.icon} className="size-5" />
              {it.label}
            </Link>
          ))}
        </nav>
        {/* 대화 입구는 메뉴 맨 아래에 하나. 웹에서 움직이는 캐릭터는 이 버디뿐이다(12/03) */}
        <Link to="/parent/requests/new" aria-current={pathname === "/parent/requests/new" ? "page" : undefined} className="mt-auto flex items-center gap-2.5 rounded-2xl bg-tint p-3 transition-transform duration-150 active:scale-[.98]">
          <BuddyMotion face="ring" className="size-12 shrink-0" />
          <span className="min-w-0">
            <b className="block font-display text-callout text-ink">유치온 친구</b>
            <span className="block text-footnote text-ink2">궁금한 걸 말해 보세요</span>
          </span>
        </Link>
        <button
          className="flex items-center gap-3 rounded-xl px-3 py-2.5 text-sub text-ink2 hover:bg-fill"
          onClick={() => { signOut(); nav("/login"); }}
        >
          <Icon name="logout" className="size-5" />
          로그아웃
        </button>
      </aside>

      <main className="min-w-0 pb-[calc(76px+env(safe-area-inset-bottom))] lg:pb-0">
        <Outlet />
      </main>

      <TabBar className="max-w-none lg:hidden" items={items} center={{ to: "/parent/requests/new", label: "유치온 친구", mascot: "buddy" }} extra={{ icon: "profile", label: "내 정보", onClick: () => setMe(true) }} />
      <MeSheet open={me} onClose={() => setMe(false)} />
    </div>
  );
}
