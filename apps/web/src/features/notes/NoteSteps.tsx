import { Icon } from "@/components/Icon";
/** 알림장 다섯 단계(자료 → 활동 → 초안 → 확인 → 보냄). 홈 '오늘 마무리'와 알림장 화면 위가 같은 막대를 쓴다(12/07 통일) */
/* 첫 단계는 사진·관찰 기록·반 활동 한 줄을 함께 모으는 '오늘 모인 자료'(12/04 결정, 12/07 성주 1-가) */
export const NOTE_STEPS = ["자료", "활동", "초안", "확인", "보냄"] as const;


/**
 * step = 지금 단계 번호(0~4), 5 = 모두 끝. 디자인 시스템 .steps(캔버스 DS6): 12px 점 + 12px 글자.
 * 지난 단계는 파랗게 채운 점, 지금 단계는 파란 테두리 + 연한 파랑 둘레 + 블루 글자, 다음 단계는 회색 테두리.
 */
export function NoteSteps({ step, className = "" }: { step: number; className?: string }) {
  /* 캔버스 V2 단계: 18px 동그라미를 선으로 잇는다. 지난 단계 = 파랑 채움 + 체크, 지금 = 파란 테두리, 다음 = 회색 테두리 */
  return (
    <ol className={`grid grid-cols-5 ${className}`} aria-label={`알림장 단계: ${step >= 5 ? "모두 끝" : NOTE_STEPS[step]}`}>
      {NOTE_STEPS.map((s, i) => (
        <li key={s} aria-current={i === step ? "step" : undefined}
          className={`relative grid justify-items-center gap-1 text-caption font-bold ${i === step ? "text-accent-ink" : i < step ? "text-ink" : "text-ink2"}`}>
          {i > 0 && <span aria-hidden className={`absolute right-1/2 top-[8px] h-0.5 w-full -translate-x-[9px] ${i <= step ? "bg-accent" : "bg-sep"}`} />}
          <span aria-hidden className={`relative grid size-[18px] place-items-center rounded-full border-2 ${i < step ? "border-accent bg-accent text-white" : i === step ? "border-accent bg-card" : "border-ink3 bg-card"}`}>
            {i < step && <Icon name="check" className="size-2.5" />}
          </span>
          {s}
        </li>
      ))}
    </ol>
  );
}
