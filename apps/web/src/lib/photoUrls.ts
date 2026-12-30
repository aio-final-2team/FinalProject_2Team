import type { QueryClient } from "@tanstack/react-query";

/** 사진 주소(blob:)는 놓아주지 않으면 앱을 끌 때까지 사진이 메모리에 남는다. 캐시에서 빠지거나 새로 받아 바뀌면 옛 주소를 놓아준다 */
export function freeOldPhotos(qc: QueryClient) {
  const urls = new Map<string, string>();
  qc.getQueryCache().subscribe(({ type, query }) => {
    if (query.queryKey[0] !== "photo") return;
    const now = type === "removed" ? undefined : (query.state.data as string | undefined);
    const old = urls.get(query.queryHash);
    if (old === now) return;
    if (old) URL.revokeObjectURL(old);
    if (now) urls.set(query.queryHash, now); else urls.delete(query.queryHash);
  });
  return qc;
}
