import { useEffect, useRef, useState } from "react";
import { Outlet, useBlocker, useLocation } from "react-router";
import {
  allowDraftLeave,
  afterSheetClose,
  clearTrackedDrafts,
  hasDirtyDraft,
  isAppFeelMounted,
  isAuthPath,
  isBusyScreen,
  shouldBlockDraftLeave,
  trackDraftField,
} from "@/lib/draftGuard";
import { useSheetBack } from "./useSheetBack";

/** 쓰던 글이 있으면 아래 메뉴·링크·브라우저 뒤로 가기 등 어느 길로 나가든 한 번만 확인한다.
    useBlocker로 막은 상태(blocker.state === "blocked")에서는 useSheetBack을 켜지 않아 history delta가 어긋나지 않게 한다. */
export function DraftLeaveGuard() {
  const loc = useLocation();
  const place = `${loc.pathname}${loc.search}${loc.hash}`;
  const [nativeAsk, setNativeAsk] = useState(false);
  useSheetBack(nativeAsk, () => setNativeAsk(false));

  const blockerStateRef = useRef<"unblocked" | "blocked" | "proceeding">("unblocked");
  const resetRef = useRef<(() => void) | null>(null);
  const blocker = useBlocker(({ currentLocation, nextLocation, historyAction }) => {
    const blocked = blockerStateRef.current === "blocked";
    const block = shouldBlockDraftLeave({ currentLocation, nextLocation, historyAction, blocked });
    if (block && blocked && historyAction === "POP") {
      window.setTimeout(() => resetRef.current?.(), 0);
    }
    return block;
  });

  blockerStateRef.current = blocker.state;
  resetRef.current = blocker.state === "blocked" ? blocker.reset : null;

  useEffect(() => {
    const onFocus = (e: FocusEvent) => trackDraftField(e.target);
    document.addEventListener("focusin", onFocus);
    return () => document.removeEventListener("focusin", onFocus);
  }, []);

  useEffect(() => {
    clearTrackedDrafts();
    setNativeAsk(false);
    trackDraftField(document.activeElement);
  }, [place]);

  const open = blocker.state === "blocked" || nativeAsk;
  const cancel = () => {
    if (blocker.state === "blocked") blocker.reset();
    else setNativeAsk(false);
  };
  const confirmLeave = () => {
    if (blocker.state === "blocked") {
      blocker.proceed();
      return;
    }
    if (nativeAsk) {
      setNativeAsk(false);
      afterSheetClose(() => {
        allowDraftLeave(1500);
        window.history.back();
      });
    }
  };

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") cancel();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  useEffect(() => {
    const onBack = (e: Event) => {
      if (e.defaultPrevented) return;
      if (open) {
        e.preventDefault();
        cancel();
        return;
      }
      if (window.history.state?.sheet) return;
      if (!isAppFeelMounted() && !isBusyScreen() && !isAuthPath(loc.pathname) && hasDirtyDraft()) {
        e.preventDefault();
        setNativeAsk(true);
      }
    };
    window.addEventListener("yuchion:back", onBack);
    return () => window.removeEventListener("yuchion:back", onBack);
  });

  return (
    <>
      <Outlet />
      {open && (
        <>
          <div className="fixed inset-0 z-50 bg-scrim" onClick={cancel} />
          <div
            role="alertdialog"
            aria-modal="true"
            aria-label="쓰던 글 지우기"
            className="fixed inset-x-0 bottom-0 z-50 rounded-t-[22px] bg-raise px-4 pb-[max(34px,env(safe-area-inset-bottom))] pt-[18px] shadow-sheet"
          >
            <div className="mx-auto w-full max-w-[648px]">
              <p className="mb-2.5 text-center text-[15px] font-semibold text-ink">쓰던 글을 지우고 나갈까요?</p>
              <div className="flex gap-2">
                <button
                  type="button"
                  autoFocus
                  className="h-11 flex-1 rounded-xl bg-tint px-3.5 text-[15px] font-bold text-accent-ink"
                  onClick={cancel}
                >
                  계속 쓰기
                </button>
                <button
                  type="button"
                  className="h-11 flex-1 rounded-xl bg-[#B42318] px-3.5 text-[15px] font-bold text-white"
                  onClick={confirmLeave}
                >
                  지우고 나가기
                </button>
              </div>
            </div>
          </div>
        </>
      )}
    </>
  );
}
