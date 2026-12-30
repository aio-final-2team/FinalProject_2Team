/* 학부모 v2 · 묻고 전하기 대화 보관. 선생님 AI(AskV2.tsx)와 같은 방식으로 sessionStorage에 남긴다.
   - 키에 yuchion.v2. 접두사를 써서 로그아웃(session.tsx signOut) 시 자동으로 지워진다.
   - 사용자·아이·알림장 날짜별로 나눠서 다른 계정이나 다른 아이 대화가 섞이지 않는다.
   - 보내기 전 확인 카드(draft)와 그 직전 안내 말(forDraft)은 저장·복원하지 않아 두 번 보내지지 않는다. */
import type { CareInput, RequestType } from "@/api/requests";
import type { Look, Remaining } from "./BuddyFound";
import type { When } from "./careDays";
import type { Med } from "./meds";

export type Kind = RequestType | "reply";
export type DraftTurn = When & {
  kind: Kind;
  body: string;
  fill?: CareInput;
  typed?: CareInput;
  meds?: Med[];
  question?: boolean;
  keep?: CareInput;
  parsed?: boolean;
  prev?: string;
};
export type Sent = { id: string; type: RequestType; text: string; dates: string[] };
export type CancelTurn = {
  kind: "medication" | "pickup" | "consultation" | "any";
  text: string;
  ids: string[];
  justSentId?: string;
  notice?: string;
  multiChild?: boolean;
  moreCount?: number;
  otherChildrenNotice?: string;
  irreversibleTarget?: { id: string; status: string } | null;
};
export type BuddyTurn = {
  id: number;
  me?: string;
  text?: string;
  urgentCall?: boolean;
  sendRaw?: string;
  statusFor?: { id: string; type: RequestType };
  forDraft?: boolean;
  look?: Look;
  q?: string;
  askable?: boolean;
  emptyGroup?: number;
  restored?: boolean;
  remaining?: Remaining[];
  sent?: Sent;
  draft?: DraftTurn;
  cancel?: CancelTurn;
};
export type SavedBuddy = {
  date?: string;
  turns: BuddyTurn[];
  used: string[];
  said: string[];
  shown: { from: string; to: string }[];
};

const MAX_TURNS = 20;
const USER_KEY = "yuchion.user";
export const EMPTY_HISTORY: SavedBuddy = { turns: [], used: [], said: [], shown: [] };
export const kstToday = (now = Date.now()) => new Date(now + 9 * 3_600_000).toISOString().slice(0, 10);

const storage = () => {
  try {
    return typeof sessionStorage !== "undefined" ? sessionStorage : null;
  } catch {
    return null;
  }
};

function sessionUserId(): string {
  const s = storage();
  if (!s) return "-";
  try {
    const parsed = JSON.parse(s.getItem(USER_KEY) ?? "null") as { id?: unknown } | null;
    return typeof parsed?.id === "string" && parsed.id ? parsed.id : "-";
  } catch {
    return "-";
  }
}

export const historyKey = (childId: string, noteDate?: string | null) =>
  `yuchion.v2.buddy.${sessionUserId()}.${childId}.${noteDate || "main"}`;

const isValidTurn = (turn: unknown): turn is BuddyTurn =>
  !!turn && typeof turn === "object" && typeof (turn as BuddyTurn).id === "number";

const sanitizeTurns = (turns: BuddyTurn[], markRestored: boolean): BuddyTurn[] =>
  turns
    .filter((t) => isValidTurn(t) && !t.draft && !t.forDraft && !t.cancel)
    .slice(-MAX_TURNS)
    .map((t) => {
      const { sendRaw: _dropRaw, ...base } = t;
      if (!base.look) return base;
      const { emptyGroup: _drop, ...rest } = base;
      return markRestored ? { ...rest, restored: true } : rest;
    });

export function readBuddyHistory(key: string, today = kstToday()): SavedBuddy {
  const s = storage();
  if (!s) return EMPTY_HISTORY;
  try {
    const raw = JSON.parse(s.getItem(key) ?? "null") as Partial<SavedBuddy> | null;
    if (!raw || typeof raw !== "object" || !Array.isArray(raw.turns)) return EMPTY_HISTORY;
    if (!raw.date || raw.date !== today) {
      clearBuddyHistory(key);
      return EMPTY_HISTORY;
    }
    return {
      date: raw.date,
      turns: sanitizeTurns(raw.turns, true),
      used: Array.isArray(raw.used) ? raw.used.filter((v): v is string => typeof v === "string") : [],
      said: Array.isArray(raw.said) ? raw.said.filter((v): v is string => typeof v === "string").slice(-3) : [],
      shown: Array.isArray(raw.shown)
        ? raw.shown.filter((v): v is { from: string; to: string } => !!v && typeof v.from === "string" && typeof v.to === "string")
        : [],
    };
  } catch {
    return EMPTY_HISTORY;
  }
}

export function writeBuddyHistory(key: string, data: SavedBuddy, today = kstToday()): void {
  const s = storage();
  if (!s) return;
  try {
    const currentUser = sessionUserId();
    if (!key.startsWith(`yuchion.v2.buddy.${currentUser}.`)) return;
    const turns = sanitizeTurns(data.turns, false);
    if (!turns.length && !data.used.length) {
      s.removeItem(key);
      return;
    }
    const payload: SavedBuddy = {
      date: today,
      turns,
      used: data.used,
      said: data.said.slice(-3),
      shown: data.shown,
    };
    s.setItem(key, JSON.stringify(payload));
  } catch {
    /* 저장소를 못 쓰면 현재 화면에서만 유지한다 */
  }
}

export function clearBuddyHistory(key: string): void {
  const s = storage();
  if (!s) return;
  try {
    s.removeItem(key);
    s.removeItem(`${key}.at`);
  } catch {
    /* 무시 */
  }
}

export function saveScrollAt(key: string, turnId: number, top: number): void {
  const s = storage();
  if (!s) return;
  try {
    const currentUser = sessionUserId();
    if (!key.startsWith(`yuchion.v2.buddy.${currentUser}.`)) return;
    s.setItem(`${key}.at`, JSON.stringify({ id: turnId, top }));
  } catch {
    /* 저장을 못 하면 맨 아래로 돌아온다 */
  }
}

export function takeScrollAt(key: string): { id: number; top: number } | null {
  const s = storage();
  if (!s) return null;
  try {
    const raw = s.getItem(`${key}.at`);
    s.removeItem(`${key}.at`);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as { id?: unknown; top?: unknown } | null;
    return typeof parsed?.id === "number" && typeof parsed?.top === "number"
      ? { id: parsed.id, top: parsed.top }
      : null;
  } catch {
    return null;
  }
}
