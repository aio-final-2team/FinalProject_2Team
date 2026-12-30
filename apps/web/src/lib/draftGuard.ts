/* 쓰던 글 이탈 확인 공통 상태·판정.
   선생님(v2)·원장님(비-v2/v2)·보호자(pv2) 화면이 모두 같은 규칙으로 판단하고,
   AppFeel의 왼쪽 끝 밀기·헤더 뒤로·yuchion:back과 라우터의 useBlocker가 이중으로 묻지 않게 맞춘다. */

export type DraftField = HTMLInputElement | HTMLTextAreaElement;
export const DRAFT_FIELD =
  'textarea:not([data-nodraft]),input:not([data-nodraft],[type="checkbox"],[type="radio"],[type="file"],[type="range"],[type="date"],[type="time"],[type="search"])';

const MODAL_ROOT = '[role="dialog"],[role="alertdialog"],.sheet,.cs-sheet,.psheet,.psheet-bg,.csheet-bg';
export const BUSY_SELECTOR =
  '[role="dialog"],[role="alertdialog"],[role="menu"],.sheet,.cs-sheet,.psheet,.csheet-bg,html.v2-call';

const AUTH_PATHS = ["/login", "/signup", "/auth", "/consents/agree"];

export function isAuthPath(pathname: string): boolean {
  return pathname === "/" || AUTH_PATHS.some((p) => pathname === p || pathname.startsWith(`${p}/`));
}

export type SimpleLoc = { pathname: string; search: string; hash: string };

export function samePlace(a: SimpleLoc, b: SimpleLoc): boolean {
  return a.pathname === b.pathname && a.search === b.search && a.hash === b.hash;
}

const tracked = new Map<DraftField, string>();

export function trackDraftField(target: EventTarget | Element | null) {
  const field = target as DraftField | null;
  if (!field || !field.matches?.(DRAFT_FIELD)) return;
  if (field.closest?.('[role="search"]') || field.closest?.(MODAL_ROOT)) return;
  if (!tracked.has(field)) tracked.set(field, field.value);
}

export function hasDirtyDraft(root?: ParentNode | null): boolean {
  let dirty = false;
  for (const [field, initial] of tracked) {
    if (!field.isConnected) {
      tracked.delete(field);
      continue;
    }
    if (root && !root.contains(field)) continue;
    if (!field.matches?.(DRAFT_FIELD)) continue;
    if (field.value.trim() && field.value !== initial) dirty = true;
  }
  return dirty;
}

export function clearTrackedDrafts() {
  tracked.clear();
}

/** 저장이 끝나 화면에 남아 있는 칸의 기준 값을 갱신한다. target이 없으면 추적 중인 모든 칸, 요소면 해당 칸, 영역이면 내부 칸을 갱신한다. */
export function markDraftSaved(target?: DraftField | ParentNode | null, value?: string) {
  for (const [field] of tracked) {
    if (!field.isConnected) {
      tracked.delete(field);
      continue;
    }
    if (!target) {
      tracked.set(field, field.value);
    } else if (field === target) {
      tracked.set(field, value ?? field.value);
    } else if ("contains" in target && target.contains(field)) {
      tracked.set(field, field.value);
    }
  }
}

let bypassUntil = 0;

/** 보낸 직후나 확인 창에서 '지우고 나가기'를 고른 직후의 다음 1회 이동만 우회한다. */
export function allowDraftLeave(ms = 250) {
  bypassUntil = Date.now() + ms;
}

export function consumeDraftLeaveBypass(): boolean {
  if (bypassUntil && Date.now() <= bypassUntil) {
    bypassUntil = 0;
    return true;
  }
  bypassUntil = 0;
  return false;
}

let appFeelCount = 0;

export function registerAppFeel() {
  appFeelCount += 1;
  return () => {
    appFeelCount = Math.max(0, appFeelCount - 1);
  };
}

export function isAppFeelMounted(): boolean {
  return appFeelCount > 0;
}

export function isBusyScreen(): boolean {
  return typeof document !== "undefined" && !!document.querySelector(BUSY_SELECTOR);
}

/** useSheetBack이 닫히며 호출하는 history.back()이 끝난 뒤에 다음 이동을 실행한다. */
export function afterSheetClose(run: () => void) {
  if (typeof window === "undefined") return;
  if (!window.history.state?.sheet) {
    window.setTimeout(run, 0);
    return;
  }
  let done = false;
  const finish = () => {
    if (done) return;
    done = true;
    window.removeEventListener("popstate", finish);
    window.clearTimeout(timer);
    window.setTimeout(run, 0);
  };
  const timer = window.setTimeout(finish, 600);
  window.addEventListener("popstate", finish);
}

export function shouldBlockDraftLeave(args: {
  currentLocation: SimpleLoc;
  nextLocation: SimpleLoc;
  historyAction?: string;
  blocked?: boolean;
}): boolean {
  if (samePlace(args.currentLocation, args.nextLocation)) return false;
  if (consumeDraftLeaveBypass()) return false;
  if (isAuthPath(args.currentLocation.pathname) || isAuthPath(args.nextLocation.pathname)) return false;
  if (args.blocked) return true;
  return hasDirtyDraft();
}
