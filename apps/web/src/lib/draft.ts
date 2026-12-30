import { useEffect, useState } from "react";

/** 쓰던 글을 이 기기에 적어 둔다. 폰이 뒤에 있는 앱을 꺼도 다시 열면 남아 있게(옛 요청 화면·받은함 답장과 같은 localStorage 방식).
    빈 글이면 지우고, 로그아웃하면 다 지운다(app/session.tsx). 보냈거나 '지우고 닫기'를 했으면 dropDraft로 지운다 */
export const DRAFT_PREFIX = "yuchion.draft.";

export function readDraft(key: string) {
  try { return localStorage.getItem(DRAFT_PREFIX + key); } catch { return null; }
}

export function keepDraft(key: string, text: string) {
  try { if (text.trim()) localStorage.setItem(DRAFT_PREFIX + key, text); else localStorage.removeItem(DRAFT_PREFIX + key); } catch { /* 저장이 막히면 이번 화면에서만 유지 */ }
}

export function useDraft(key: string) {
  const [text, setText] = useState(() => readDraft(key) ?? "");
  useEffect(() => keepDraft(key, text), [key, text]);
  return [text, setText] as const;
}

export function dropDraft(key: string) {
  try { localStorage.removeItem(DRAFT_PREFIX + key); } catch { /* 무시 */ }
}

export type EvidenceDraft = { excluded: number[]; dropAll?: boolean };

export function readEvidenceDraft(key: string): EvidenceDraft {
  try {
    const raw = localStorage.getItem(DRAFT_PREFIX + key);
    if (!raw) return { excluded: [], dropAll: false };
    const v = JSON.parse(raw) as { excluded?: unknown; dropAll?: unknown } | null;
    const excluded = Array.isArray(v?.excluded) ? v.excluded.filter((x): x is number => typeof x === "number") : [];
    return { excluded, dropAll: v?.dropAll === true };
  } catch {
    return { excluded: [], dropAll: false };
  }
}

export function keepEvidenceDraft(key: string, value: EvidenceDraft) {
  try {
    if (value.excluded.length > 0 || value.dropAll) {
      localStorage.setItem(
        DRAFT_PREFIX + key,
        JSON.stringify({ excluded: value.excluded, ...(value.dropAll ? { dropAll: true } : {}) }),
      );
    } else {
      localStorage.removeItem(DRAFT_PREFIX + key);
    }
  } catch { /* 저장이 막히면 이번 화면에서만 유지 */ }
}

export function dropEvidenceDraft(key: string) {
  try { localStorage.removeItem(DRAFT_PREFIX + key); } catch { /* 무시 */ }
}
