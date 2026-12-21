import { MEMORY_TITLE } from "@/domain/agentNames";
import { useNavigate } from "react-router";
import { useSession } from "@/app/session";
import { SubButton } from "@/components/Dock";
import { Sheet } from "@/components/Sheet";

const ROLE_LABEL = { teacher: "담임 교사", director: "원장", parent: "보호자" } as const;

/** 내 정보: 이름·역할과 로그아웃. 교사·원장은 아래 탭, 학부모는 화면 머리의 내 정보 버튼에서 같은 시트를 연다 */
export function MeSheet({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { user, role, signOut } = useSession();
  const nav = useNavigate();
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
      {role === "director" && <SubButton tone="tint" className="h-[52px] w-full" onClick={() => { onClose(); nav("/director/setup"); }}>원 준비</SubButton>}
      <SubButton tone="tint" className="h-[52px] w-full" onClick={() => { onClose(); nav("/consents"); }}>개인정보·동의 내역</SubButton>
      <SubButton tone="tint" className="h-[52px] w-full" onClick={() => { onClose(); nav("/account"); }}>계정 관리</SubButton>
      <SubButton tone="gray" className="h-[52px] w-full" onClick={() => { signOut(); nav("/login"); }}>로그아웃</SubButton>
    </Sheet>
  );
}
