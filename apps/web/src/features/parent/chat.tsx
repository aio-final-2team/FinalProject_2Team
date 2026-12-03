import type { ReactNode } from "react";
import { Buddy, BuddyMotion } from "@/components/Brand";

/** 버디 말풍선: 대화 속 캐릭터는 3D(12/03). 지금 보호자 답을 기다리는 줄(waiting)만 로고 링 버디가 움직인다 */
export function BuddyLine({ children, face = "hello", avatar = true, waiting }: { children: ReactNode; face?: "hello" | "guide" | "done" | "waiting"; avatar?: boolean; waiting?: boolean }) {
  return (
    <div className="flex items-end gap-2">
      {waiting ? <BuddyMotion face="wait" className="size-11 shrink-0" /> : avatar ? <Buddy face={face} className="size-11 shrink-0" /> : <span aria-hidden className="w-11 shrink-0" />}
      <p className="max-w-[78%] rounded-2xl rounded-bl-sm bg-card px-3.5 py-2.5 text-callout leading-relaxed shadow-card">{children}</p>
    </div>
  );
}

/**
 * 생각 중 말풍선: 움직이는 버디 + 점 세 개(선생님 'AI에게 묻기'와 같은 점 모션). 실제로 기다리는 동안에만 보여 준다
 * (보내는 중, AI가 요청을 정리해 선생님께 넘기는 중). 아래 한 줄로 무엇을 기다리는지 글로도 알려 준다.
 */
export function BuddyThinking({ label }: { label: string }) {
  return (
    <div className="flex items-end gap-2" role="status" aria-label={label}>
      <BuddyMotion face="processing" className="size-11 shrink-0" />
      <div>
        <p className="flex h-10 w-fit items-center gap-1.5 rounded-2xl rounded-bl-sm bg-card px-4 shadow-card" aria-hidden>
          {[0, 1, 2].map((d) => <span key={d} className="m-dot size-1.5 rounded-full bg-ink2" style={{ animationDelay: `${d * 0.15}s` }} />)}
        </p>
        <p className="mt-1 px-1 text-caption text-ink2">{label}</p>
      </div>
    </div>
  );
}
