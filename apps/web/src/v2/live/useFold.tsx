import { useLayoutEffect, useRef, useState, type ReactNode } from "react";

const calm = () => typeof matchMedia !== "function" || matchMedia("(prefers-reduced-motion: reduce)").matches;

/**
 * 처리해서 목록에서 빠진 줄을 제자리에서 접는다(12/30). 갑자기 사라져 아래 줄이 튀지 않게 200ms 동안만 남겨 둔다.
 * scope가 바뀌거나(다른 탭) 한꺼번에 많이 바뀌면 접지 않고 새 목록을 바로 보인다.
 */
export function useFold<T extends { id: string }>(items: T[], scope = ""): { item: T; out: boolean }[] {
  const prev = useRef({ scope, items });
  const [gone, setGone] = useState<{ scope: string; list: { item: T; at: number }[] }>({ scope, list: [] });
  const ids = items.map((i) => i.id).join();
  useLayoutEffect(() => {
    const was = prev.current;
    prev.current = { scope, items };
    if (was.scope !== scope || calm()) return;
    const now = new Set(items.map((i) => i.id));
    const list = was.items.map((item, at) => ({ item, at })).filter((x) => !now.has(x.item.id));
    if (list.length && list.length <= 2) setGone({ scope, list });
    // eslint-disable-next-line react-hooks/exhaustive-deps -- 어떤 줄이 있는지가 바뀔 때만 비교한다
  }, [ids, scope]);
  useLayoutEffect(() => {
    if (!gone.list.length) return;
    const t = window.setTimeout(() => setGone((g) => ({ ...g, list: [] })), 220);
    return () => window.clearTimeout(t);
  }, [gone]);
  const rows = items.map((item) => ({ item, out: false }));
  if (gone.scope === scope) for (const { item, at } of gone.list) if (!items.some((i) => i.id === item.id)) rows.splice(Math.min(at, rows.length), 0, { item, out: true });
  return rows;
}

/** 접히는 줄. 접히는 동안에는 누를 수 없고 읽어 주지도 않는다 */
export function FoldRow({ out, children }: { out: boolean; children: ReactNode }) {
  return out ? <div className="foldrow" inert aria-hidden="true"><div>{children}</div></div> : <>{children}</>;
}

/** 훅을 부를 수 없는 자리(먼저 돌아가는 화면 뒤)에서 쓰는 목록 */
export function FoldList<T extends { id: string }>({ items, scope, children }: { items: T[]; scope?: string; children: (item: T) => ReactNode }) {
  return <>{useFold(items, scope).map((x) => <FoldRow key={x.item.id} out={x.out}>{children(x.item)}</FoldRow>)}</>;
}
