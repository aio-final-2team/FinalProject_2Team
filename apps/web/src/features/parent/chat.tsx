import type { ReactNode } from "react";
import { BuddyMotion } from "@/components/Brand";

/**
 * 대화창 버디는 링 버디 하나로 고정한다(12/03 성주: 캐릭터 하나, 모션은 둥둥 떠다니기만).
 * live: 지금 보호자 차례이거나 기다리는 중인 줄만 떠다니고, 지난 줄은 멈춰 있다.
 */
function Avatar({ live }: { live?: boolean }) {
  return <BuddyMotion face="ring" still={!live} className="size-[52px] shrink-0" />;
}

/** 버디 말풍선. avatar=false면 바로 위 버디 줄에 이어 붙인다 */
export function BuddyLine({ children, avatar = true, live }: { children: ReactNode; avatar?: boolean; live?: boolean }) {
  return (
    <div className="flex items-end gap-2">
      {avatar || live ? <Avatar live={live} /> : <span aria-hidden className="w-[52px] shrink-0" />}
      <div className="max-w-[78%] rounded-2xl rounded-bl-sm bg-card px-3.5 py-2.5 text-callout leading-relaxed shadow-card">{children}</div>
    </div>
  );
}

/**
 * 생각 중 말풍선: 떠다니는 버디 + 점 세 개(선생님 'AI에게 묻기'와 같은 점 모션). 실제로 기다리는 동안에만 보여 준다
 * (보내는 중, AI가 요청을 정리해 선생님께 넘기는 중). 아래 한 줄로 무엇을 기다리는지 글로도 알려 준다.
 */
export function BuddyThinking({ label }: { label: string }) {
  return (
    <div className="flex items-end gap-2" role="status" aria-label={label}>
      <Avatar live />
      <div>
        <p className="flex h-10 w-fit items-center gap-1.5 rounded-2xl rounded-bl-sm bg-card px-4 shadow-card" aria-hidden>
          {[0, 1, 2].map((d) => <span key={d} className="m-dot size-1.5 rounded-full bg-ink2" style={{ animationDelay: `${d * 0.15}s` }} />)}
        </p>
        <p className="mt-1 px-1 text-caption text-ink2">{label}</p>
      </div>
    </div>
  );
}
