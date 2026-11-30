import { useSyncExternalStore } from "react";

/**
 * 오늘 알림장의 대표 사진 선택(활동 사진 1장)과 선생님 확인. 서버에 알림장 사진 칸이 생기기 전까지 이 기기에 저장한다.
 * 서버가 확정 사진(photos)을 주면 그쪽이 우선이다. 서버 계약이 확정되면 이 파일만 서버 저장으로 바꾼다.
 */
export type PhotoSelection = { loaded: boolean; repId: string | null; confirmed: boolean };
const EMPTY: PhotoSelection = { loaded: false, repId: null, confirmed: false };
const key = (cid: string, date: string) => `yuchion.notePhotos.${cid}.${date}`;
const listeners = new Set<() => void>();
const cache = new Map<string, PhotoSelection>();

function read(k: string): PhotoSelection {
  const hit = cache.get(k);
  if (hit) return hit;
  let v = EMPTY;
  try {
    const raw = JSON.parse(localStorage.getItem(k) ?? "null");
    if (raw && typeof raw === "object") v = { loaded: !!raw.loaded, repId: typeof raw.repId === "string" ? raw.repId : null, confirmed: !!raw.confirmed };
  } catch {
    /* 저장이 막힌 브라우저면 빈 선택으로 시작 */
  }
  cache.set(k, v);
  return v;
}

function write(k: string, v: PhotoSelection) {
  cache.set(k, v);
  try {
    localStorage.setItem(k, JSON.stringify(v));
  } catch {
    /* 이번 화면에서는 계속 쓸 수 있다 */
  }
  listeners.forEach((l) => l());
}

export const readPhotoSelection = (cid: string | undefined, date: string) => read(key(cid ?? "-", date));

export function useNotePhotoSelection(cid: string | undefined, date: string) {
  const k = key(cid ?? "-", date);
  const sel = useSyncExternalStore(
    (cb) => {
      listeners.add(cb);
      return () => listeners.delete(cb);
    },
    () => read(k),
  );
  return [sel, (next: Partial<PhotoSelection>) => write(k, { ...read(k), ...next })] as const;
}
