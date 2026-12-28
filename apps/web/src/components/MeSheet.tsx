import { ASK_TITLE, MEMORY_TITLE } from "@/domain/agentNames";
import { useNavigate } from "react-router";
import { useSession } from "@/app/session";
import { setTheme, useTheme } from "@/app/theme";
import { SubButton } from "@/components/Dock";
import { Sheet } from "@/components/Sheet";

const ROLE_LABEL = { teacher: "담임 교사", director: "원장", parent: "보호자" } as const;

/** 내 정보: 이름·역할과 로그아웃. 교사·원장은 아래 탭, 학부모는 화면 머리의 내 정보 버튼에서 같은 시트를 연다 */
export function MeSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { user, role, signOut } = useSession();
  const nav = useNavigate();
  const { theme } = useTheme();
  return (
    <Sheet open={open} onClose={onClose} title="내 정보">
      <p className="text-callout"><b>{user?.display_name}</b> · {role === "teacher" && user?.classrooms?.[0]?.name ? `${user.classrooms[0].name} 담임` : role ? ROLE_LABEL[role] : ""}</p>
      {role && <SubButton tone="tint" className="h-[52px] w-full" onClick={() => { onClose(); nav(`/${role}/memory`); }}>{MEMORY_TITLE}</SubButton>}
      {(role === "teacher" || role === "director") && (
        <>
          <SubButton tone="tint" className="h-[52px] w-full" onClick={() => { onClose(); nav(`/${role}/join-requests`); }}>보호자 연결 요청</SubButton>
          <SubButton tone="tint" className="h-[52px] w-full" onClick={() => { onClose(); nav(`/${role}/invites`); }}>초대 보내기</SubButton>
        </>
      )}
      {/* 원장님 폰 화면은 아래 탭이 이미 다섯 칸이라 묻기 창을 여기에 둬요. PC는 왼쪽 메뉴에 있어요 */}
      {role === "director" && <SubButton tone="tint" className="h-[52px] w-full" onClick={() => { onClose(); nav("/director/ask"); }}>{ASK_TITLE}</SubButton>}
      {role === "director" && <SubButton tone="tint" className="h-[52px] w-full" onClick={() => { onClose(); nav("/director/setup"); }}>원 준비</SubButton>}
      {/* 쉬는 날(휴원·방학)은 원장님만 정하고 취소해요(12/28). 원 준비처럼 원 전체를 정하는 일이라 여기에 둬요 */}
      {role === "director" && <SubButton tone="tint" className="h-[52px] w-full" onClick={() => { onClose(); nav("/director/calendar"); }}>원 일정</SubButton>}
      <div className="flex h-[52px] items-center justify-between rounded-md bg-tint pl-4 pr-1.5">
        <span className="text-callout font-bold text-accent-ink">화면 모드</span>
        <div role="radiogroup" aria-label="화면 모드" className="flex rounded-lg bg-fill2 p-0.5">
          {(["light", "dark"] as const).map((t) => (
            <button key={t} type="button" role="radio" aria-checked={theme === t} onClick={() => setTheme(t)}
              className={`h-10 min-w-16 rounded-md px-3 text-footnote font-bold ${theme === t ? "bg-card text-ink shadow-card" : "text-ink2"}`}>{t === "light" ? "라이트" : "다크"}</button>
          ))}
        </div>
      </div>
      <SubButton tone="tint" className="h-[52px] w-full" onClick={() => { onClose(); nav("/consents"); }}>개인정보·동의 내역</SubButton>
      <SubButton tone="tint" className="h-[52px] w-full" onClick={() => { onClose(); nav("/account"); }}>계정 관리</SubButton>
      <SubButton tone="gray" className="h-[52px] w-full" onClick={() => { signOut(); nav("/login"); }}>로그아웃</SubButton>
    </Sheet>
  );
}
