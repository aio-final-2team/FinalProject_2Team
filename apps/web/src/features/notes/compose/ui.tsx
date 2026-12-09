import type { FocusEvent, ReactNode } from "react";
import { Icon } from "@/components/Icon";

/** 알림장 안 단계 사이 뒤로 가기. 화면 뒤로 가기(BackLink)와 같은 모양(17/500 + 아이콘 20, 높이 44) */
export function StepBack({ children, onClick }: { children: ReactNode; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} className="mt-1 inline-flex min-h-11 items-center gap-0.5 text-body font-medium text-accent active:opacity-70">
      <Icon name="chevL" className="size-5" />
      {children}
    </button>
  );
}

/** 알림장 만들기 안의 한 단계 카드 (시안 1-A: 한 화면에서 위로 내려가며) */
export function StepCard({ id, title, tag, tone = "plain", sub, children, hideHead = false }: { id: string; title: string; tag?: string; tone?: "plain" | "req" | "ok"; sub?: ReactNode; children: ReactNode; /** 단계 머리(큰 제목)가 같은 말을 하면 카드 제목·설명을 숨긴다(읽기 프로그램용 이름은 남김) */ hideHead?: boolean }) {
  /* 상태·개수는 알약 없이 색 글자만(기초규칙 7.2, 12/07 통일): 필수 = 블루, 개수·선택 = 회색 */
  const tagCls = tone === "req" ? "text-accent-ink" : "text-ink2";
  return (
    <section id={id} aria-label={title} className="mt-3 scroll-mt-16 rounded-[22px] bg-card p-3.5 shadow-card">
      <h2 className={hideHead ? "sr-only" : "flex items-baseline justify-between gap-2 text-headline font-bold"}>
        {title}
        {tag && <span className={`shrink-0 text-footnote font-bold tabular-nums ${tagCls}`}>{tag}</span>}
      </h2>
      {sub && !hideHead && <p className="mb-2.5 mt-0.5 text-footnote text-ink2">{sub}</p>}
      {children}
    </section>
  );
}

/** 사진 격자 마지막 칸: 사진 더 올리기(12/07 성주: 활동 사진·알림장 두 화면 같은 자리). input은 숨긴 파일 입력 */
export function AddPhotoTile({ input, busy }: { input: ReactNode; busy?: boolean }) {
  return (
    <li>
      <label className={`grid aspect-square w-full cursor-pointer place-items-center content-center gap-1 rounded-xl border-[1.5px] border-dashed border-line bg-page text-caption font-semibold text-accent-ink transition-transform duration-100 active:scale-[.97] ${busy ? "pointer-events-none opacity-50" : ""}`}>
        <Icon name="plus" className="size-5" />
        사진 더 올리기
        {input}
      </label>
    </li>
  );
}

/** 문장 바로 뒤에 붙는 글자 링크(예: 확인할 얼굴 1 ›). 누르는 영역을 위아래로 넓힌다 */
export function InlineAction({ children, onClick }: { children: ReactNode; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} className="relative whitespace-nowrap font-semibold text-accent-ink after:absolute after:-inset-x-1 after:-inset-y-3 after:content-[''] active:opacity-70">
      {children}
    </button>
  );
}

/** 상태 한 마디. 알약 없이 색 글자만(7.2). 누를 수 있으면 파란 글자 링크(누르는 영역 44) */
export function Pill({ children, tone = "gray", onClick }: { children: ReactNode; tone?: "gray" | "ok" | "warn"; onClick?: () => void }) {
  const cls = onClick ? "text-accent-ink" : tone === "ok" ? "text-accent" : "text-ink2";
  const base = `inline-flex min-h-11 items-center text-footnote font-semibold ${cls}`;
  return onClick ? (
    <button type="button" onClick={onClick} className={`${base} active:scale-[.97]`}>
      {children}
    </button>
  ) : (
    <span className={base}>{children}</span>
  );
}

/** 위쪽에 붙는 단계 칩. 누르면 그 단계로 내려간다 */
export function StepChips({ steps }: { steps: { id: string; label: string; state: "done" | "on" | "todo" }[] }) {
  return (
    <nav aria-label="알림장 만들기 단계" className="sticky top-0 z-10 -mx-4 flex gap-1.5 overflow-x-auto bg-page/95 px-4 py-1.5 backdrop-blur [scrollbar-width:none]">
      {steps.map((s, i) => (
        <button
          key={s.id}
          type="button"
          onClick={() => document.getElementById(s.id)?.scrollIntoView({ behavior: "smooth", block: "start" })}
          aria-current={s.state === "on" ? "step" : undefined}
          className={`h-7 shrink-0 rounded-full border px-2.5 text-caption font-semibold ${s.state === "done" ? "border-transparent bg-tint text-accent" : s.state === "on" ? "border-accent bg-accent text-on-accent" : "border-line bg-card text-ink2"}`}
        >
          {i + 1} {s.label}
        </button>
      ))}
    </nav>
  );
}

/**
 * 끝난 단계 접기(12/02 시안 2B). 마지막으로 만진 단계와 아직 안 끝난 단계는 펼치고, 끝난 다른 단계는 한 줄 요약으로 접는다.
 * 접힌 줄을 누르면 다시 펼친다. 접힌 줄이 단계 칩의 이동 대상(id)을 이어받는다.
 */
export function Fold({ id, done, active, onActive, summary, children }: { id: string; done: boolean; active: boolean; onActive: () => void; summary: string; children: ReactNode }) {
  if (done && !active)
    return (
      <button id={id} type="button" onClick={onActive} className="mt-3 flex w-full scroll-mt-16 items-center gap-2 rounded-[22px] bg-card px-3.5 py-3 text-left shadow-card active:scale-[.99]">
        <span className="grid size-5 shrink-0 place-items-center rounded-full bg-tint text-[11px] font-bold text-accent">✓</span>
        <b className="min-w-0 flex-1 truncate text-callout">{summary}</b>
        <span className="text-footnote font-semibold text-ink2">고치기 ›</span>
      </button>
    );
  /* 누르는 순간(pointerdown)에 단계를 바꾸면 위쪽 단계가 접히면서 버튼이 손가락 밑에서 사라져 첫 탭이 빗나간다.
     그래서 누름이 끝난 뒤(click)에 바꾼다. 포커스는 키보드로 옮겨 온 경우(focus-visible)만 따라가고, 마우스·터치로 버튼을 눌러 생긴 포커스는 click이 맡는다 */
  const onFocus = (e: FocusEvent<HTMLElement>) => {
    let keyboard = true;
    try { keyboard = e.target.matches(":focus-visible"); } catch { /* 지원하지 않으면 예전처럼 포커스에도 따라간다 */ }
    if (keyboard) onActive();
  };
  return <div onFocusCapture={onFocus} onClickCapture={onActive}>{children}</div>;
}
