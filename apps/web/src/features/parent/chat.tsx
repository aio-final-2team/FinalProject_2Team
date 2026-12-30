import type { ReactNode } from "react";
import { Link } from "react-router";
import { BuddyMotion } from "@/components/Brand";

/**
 * 대화창 버디는 링 버디 하나로 고정한다(12/03 성주: 캐릭터 하나, 모션은 둥둥 떠다니기만).
 * live: 지금 보호자 차례이거나 기다리는 중인 줄만 떠다니고, 지난 줄은 멈춰 있다.
 */
function Avatar({ live }: { live?: boolean }) {
  return <BuddyMotion face="ring" still={!live} className="size-[52px] shrink-0" />;
}

/**
 * 버디가 연달아 말하면 마지막 말풍선에만 캐릭터를 둔다(메신저처럼). 대화 항목은 한 목록에 나란히 두고(감싸는 div 없이),
 * 바로 다음 형제도 버디 줄([data-buddy])이면 이 줄의 캐릭터 자리는 비워 둔다. 손으로 줄마다 숨기지 않는다(12/03).
 */
/* 뒤에 버디 줄이 더 있으면 이 줄은 떠다니지 않는다 → 한 화면에서 움직이는 캐릭터는 마지막 하나뿐 */
const GROUP = "[&:has(+[data-buddy])_[data-avatar]]:invisible [&:has(~[data-buddy])_.buddy-m]:animate-none";

/** 버디 말풍선 */
export function BuddyLine({ children, live }: { children: ReactNode; live?: boolean }) {
  return (
    <div data-buddy className={`flex items-end gap-2 ${GROUP}`}>
      <span data-avatar className="shrink-0"><Avatar live={live} /></span>
      <div data-bubble="buddy" className="max-w-[78%] [overflow-wrap:anywhere] rounded-2xl rounded-bl-sm bg-card px-3.5 py-2.5 text-callout leading-relaxed shadow-card">{children}</div>
    </div>
  );
}

/**
 * 생각 중 말풍선: 떠다니는 버디 + 점 세 개(선생님 'AI에게 묻기'와 같은 점 모션). 실제로 기다리는 동안에만 보여 준다
 * (보내는 중, AI가 요청을 정리해 선생님께 넘기는 중). 아래 한 줄로 무엇을 기다리는지 글로도 알려 준다.
 */
/** "요청 탭에서도 볼 수 있어요" 안의 '요청 탭'은 누르면 요청 탭으로 간다 */
export function RequestsTabLink() {
  return <Link to="/parent/requests" className="font-semibold text-accent-ink underline underline-offset-2">요청 탭</Link>;
}

export function BuddyThinking({ label }: { label: string }) {
  return (
    <div data-buddy className={`flex items-end gap-2 ${GROUP}`} role="status" aria-label={label}>
      <span data-avatar className="shrink-0"><Avatar live /></span>
      <div>
        <p className="flex h-10 w-fit items-center gap-1.5 rounded-2xl rounded-bl-sm bg-card px-4 shadow-card" aria-hidden>
          {[0, 1, 2].map((d) => <span key={d} className="m-dot size-1.5 rounded-full bg-ink2" style={{ animationDelay: `${d * 0.15}s` }} />)}
        </p>
        <p className="mt-1 px-1 text-caption text-ink2">{label}</p>
      </div>
    </div>
  );
}

/** 내 말풍선 */
/* 띄어쓰기 없는 긴 글은 목록 칸을 글 길이만큼 넓혀 화면이 옆으로 밀렸다. anywhere여야 칸의 최소 폭도 줄어든다(break-word는 아니다) */
export function Mine({ children }: { children: ReactNode }) {
  return <p data-bubble="mine" className="ml-auto max-w-[78%] whitespace-pre-line [overflow-wrap:anywhere] rounded-2xl rounded-br-sm bg-brand-fill px-3.5 py-2.5 text-callout leading-relaxed text-on-brand">{children}</p>;
}

/** 대화 속 버튼. tone(12/23 성주: 선택지·완료·고치기가 같은 모양이라 위계가 안 보였다)
 *  main=끝내는 행동(채움) · pick=고르는 선택지 · act=다른 행동 · quiet=그만두기·아니요(글자만) · danger=되돌릴 수 없는 취소 */
export type QuickTone = "main" | "pick" | "act" | "quiet" | "danger";
export function Quick({ items, onPick }: { items: [string, string, QuickTone?][]; onPick: (value: string) => void }) {
  return (
    <div data-quick className="ml-[60px] flex flex-wrap gap-1.5">
      {items.map(([v, label, tone]) => (
        <button key={v || label} type="button" data-tone={tone ?? "pick"} onClick={() => onPick(v)} className="h-10 rounded-full border-[1.5px] border-sep bg-card px-3.5 text-footnote font-bold text-ink active:scale-[.97]">{label}</button>
      ))}
    </div>
  );
}

/** 내가 할 일 카드(12/23 A안, 뮤즈 벤치마킹): 고르기·확인·취소는 말풍선이 아니라 카드 한 장. 주 버튼은 카드당 하나 */
export function Decide({ title, q, sub, children, label }: { title?: string; q: ReactNode; sub?: ReactNode; children: ReactNode; label?: string }) {
  return (
    <section data-decide aria-label={label ?? (typeof q === "string" ? q : undefined)} className="ml-[60px] grid gap-2 rounded-2xl bg-card p-3.5 shadow-card">
      {title && <p data-decide-t className="text-caption font-bold text-accent-ink">{title}</p>}
      <p data-decide-q className="text-callout font-bold">{q}</p>
      {sub && <p data-decide-s className="-mt-1 text-footnote text-ink2">{sub}</p>}
      {children}
    </section>
  );
}
