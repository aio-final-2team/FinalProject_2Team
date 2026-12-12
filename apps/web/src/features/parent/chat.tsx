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
      <div className="max-w-[78%] rounded-2xl rounded-bl-sm bg-card px-3.5 py-2.5 text-callout leading-relaxed shadow-card">{children}</div>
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
export function Mine({ children }: { children: ReactNode }) {
  return <p className="ml-auto max-w-[78%] whitespace-pre-line rounded-2xl rounded-br-sm bg-brand-fill px-3.5 py-2.5 text-callout leading-relaxed text-on-brand">{children}</p>;
}

/** 빠른 답 칩(버디 말풍선 아래). value가 비면 label로 구분 */
export function Quick({ items, onPick }: { items: [string, string][]; onPick: (value: string) => void }) {
  return (
    <div className="ml-[60px] flex flex-wrap gap-1.5">
      {items.map(([v, label]) => (
        <button key={v || label} type="button" onClick={() => onPick(v)} className="h-10 rounded-full border-[1.5px] border-sep bg-card px-3.5 text-footnote font-bold text-ink active:scale-[.97]">{label}</button>
      ))}
    </div>
  );
}
