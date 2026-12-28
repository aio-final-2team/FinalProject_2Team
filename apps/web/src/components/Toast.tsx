import { AnimatePresence, animate, motion, useMotionValue, useReducedMotion } from "motion/react";
import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import type { Role } from "@/domain/types";
import { useSession } from "@/app/session";
import { Buddy, SymbolMark } from "./Brand";
import { Icon } from "./Icon";

type Kind = "ok" | "undo" | "error";
type ToastInput = { kind: Kind; title: string; sub?: string; action?: { label: string; run: () => void }; ms?: number };
type ToastState = ToastInput & { id: number; owner: string };

const Ctx = createContext<(t: ToastInput) => void>(() => {});
export const useToast = () => useContext(Ctx);

const DEFAULT_MS: Record<Kind, number> = { ok: 3000, undo: 5000, error: 0 };
const BADGE: Record<Kind, { cls: string; icon: string }> = {
  ok: { cls: "from-[#A8A3F4] to-[#5562F0]", icon: "approve" },
  undo: { cls: "from-[#A8A3F4] to-[#5562F0]", icon: "pending" },
  error: { cls: "from-[#A8A3F4] to-[#5562F0]", icon: "retry" },
};

/**
 * 토스트는 한 번에 하나. 탭바·아래 버튼 칸 바로 위에 아래에서 튀어 오르고, 아래로 밀면 닫힌다 (디자인 시스템 7.7). 손을 대고 있는 동안은 사라지지 않는다.
 * 성공 알림은 잠시 뒤 자동으로 닫히고, 되돌리기는 버튼에 남은 초를 표시한다.
 * 실패는 직접 닫거나 다시 시도할 때까지 남는다.
 * 왼쪽 마크: 학부모 = 말풍선 친구, 교사·원장 = '온' 심볼 + 상태 배지.
 */
export function ToastProvider({ role, children }: { role: Role; children: ReactNode }) {
  const { user } = useSession();
  const owner = `${user?.org_id}:${user?.id}:${role}`;
  const [t, setT] = useState<ToastState | null>(null);
  const show = useCallback((x: ToastInput) => setT({ ...x, id: Date.now(), owner }), [owner]);
  // 원이나 계정이 바뀌면 이전 알림과 다시 시도 동작을 퇴장 애니메이션 없이 없앤다.
  if (t && t.owner !== owner) setT(null);
  return (
    <Ctx.Provider value={show}>
      {children}
      <div className="pointer-events-none fixed inset-x-0 top-[calc(12px+env(safe-area-inset-top))] z-[60] flex justify-center px-3 lg:top-6" /* 12/08 성주: 알림·토스트는 아래 버튼과 겹치지 않게 모두 위에서 */ role="status" aria-live="polite">
        <AnimatePresence key={owner} mode="wait">{t && <ToastView key={t.id} t={t} role={role} onDone={() => setT((now) => (now?.id === t.id ? null : now))} /* 나가는 중인 알림이 새 알림을 지우지 않게 */ />}</AnimatePresence>
      </div>
    </Ctx.Provider>
  );
}

function ToastView({ t, role, onDone }: { t: ToastState; role: Role; onDone: () => void }) {
  const reduce = useReducedMotion();
  const ms = t.ms ?? DEFAULT_MS[t.kind];
  const progress = useMotionValue(1);
  const [left, setLeft] = useState(Math.ceil(ms / 1000));
  const ctrl = useRef<ReturnType<typeof animate> | null>(null);

  useEffect(() => {
    if (!ms) return;
    ctrl.current = animate(progress, 0, { duration: ms / 1000, ease: "linear", onComplete: onDone });
    const unsub = progress.on("change", (v) => setLeft(Math.max(0, Math.ceil((v * ms) / 1000))));
    return () => {
      ctrl.current?.stop();
      unsub();
    };
  }, [ms, progress, onDone]);

  const b = BADGE[t.kind];
  return (
    <motion.div
      className="pointer-events-auto relative flex w-full max-w-[420px] cursor-grab touch-none select-none items-center gap-3 overflow-hidden rounded-[18px] bg-raise px-3.5 pb-3.5 pt-3 shadow-float ring-[.5px] ring-edge"
      initial={reduce ? { opacity: 0 } : { y: -120 }}
      animate={reduce ? { opacity: 1 } : { y: 0 }}
      exit={reduce ? { opacity: 0 } : { y: -140, transition: { duration: 0.28, ease: [0.4, 0, 1, 1] } }}
      transition={{ type: "spring", bounce: 0.15, duration: 0.5 }}
      drag="y"
      dragConstraints={{ top: 0, bottom: 0 }}
      dragElastic={{ top: 1, bottom: 0.15 }}
      onDragStart={() => ctrl.current?.pause()}
      onDragEnd={(_, i) => {
        if (i.offset.y < -28 || i.velocity.y < -350) onDone();
        else ctrl.current?.play();
      }}
    >
      <span className="relative grid size-9 shrink-0 place-items-center">
        {role === "parent" ? (
          <Buddy face={t.kind === "error" ? "check" : "done"} className="size-9" small />
        ) : (
          <>
            <SymbolMark className="size-8" />
            <span className={`absolute -bottom-0.5 -right-1 grid size-4 place-items-center rounded-full bg-gradient-to-br text-[9px] text-white ring-2 ring-card ${b.cls}`}>
              <Icon name={b.icon} />
            </span>
          </>
        )}
      </span>
      <span className="grid min-w-0 flex-1 break-keep pr-1">
        <b className="text-balance text-[14px]">{t.title}</b>
        {t.sub && <span className="whitespace-pre-line text-pretty text-[12px] text-ink2">{t.sub}</span>}
      </span>
      {t.action && (
        <button
          className={`shrink-0 px-1 py-1.5 text-[13px] font-bold tabular-nums ${t.kind === "error" ? "text-danger" : "text-accent"}`}
          onPointerDown={(e) => e.stopPropagation()}
          onClick={() => {
            t.action!.run();
            if (t.kind !== "error") onDone();
          }}
        >
          {t.action.label}
          {t.kind === "undo" ? ` ${left}` : ""}
        </button>
      )}
      {/* 닫기: 어떤 토스트든 눌러서 닫을 수 있다(누르는 영역 44×44). 아래로 밀어도 닫힌다 */}
      <button type="button" aria-label="닫기" className="-mr-2 grid size-11 shrink-0 place-items-center rounded-full text-ink2 active:scale-90" onPointerDown={(e) => e.stopPropagation()} onClick={onDone}>
        <svg viewBox="0 0 24 24" className="size-[18px]" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" aria-hidden>
          <path d="M6 6l12 12M18 6L6 18" />
        </svg>
      </button>
    </motion.div>
  );
}
