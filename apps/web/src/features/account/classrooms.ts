import { useCallback, useState } from "react";
import { useQueries } from "@tanstack/react-query";
import { useOrgClassrooms, useTeachers } from "@/api/staff";
import { api } from "@/api/client";
import type { ChildView } from "@/api/notes";
import { useSession } from "@/app/session";

export type KnownClass = { id: string; name: string };

const key = (org: string) => `yuchion.setup.classrooms.${org}`;
function read(org: string): KnownClass[] {
  try {
    return JSON.parse(localStorage.getItem(key(org)) ?? "[]");
  } catch {
    return [];
  }
}

/**
 * 내가 아는 반 목록.
 * - 담임: 로그인 응답의 classroom_ids (이름은 모르니 '우리 반')
 * - 원장: 서버가 준 원의 모든 반(12/30) + 이 기기에서 방금 만든 반
 */
export function useKnownClassrooms() {
  const { user } = useSession();
  const org = user?.org_id ?? "-";
  const isDirector = user?.role === "director";
  const [made, setMade] = useState<KnownClass[]>(() => read(org));
  const teachers = useTeachers(isDirector), rooms = useOrgClassrooms(isDirector);
  const add = useCallback(
    (c: KnownClass) => {
      setMade((cur) => {
        const next = cur.some((x) => x.id === c.id) ? cur : [...cur, c];
        try {
          localStorage.setItem(key(org), JSON.stringify(next));
        } catch {
          /* 이 화면에서는 계속 쓸 수 있다 */
        }
        return next;
      });
    },
    [org],
  );
  const map = new Map<string, KnownClass>();
  if (isDirector) {
    made.forEach((c) => map.set(c.id, c));
    rooms.data?.forEach((c) => map.set(c.id, { id: c.id, name: c.name }));
    teachers.data?.forEach((t) => t.classrooms.forEach((c) => map.set(c.id, { id: c.id, name: c.name })));
  } else {
    (user?.classroom_ids ?? []).forEach((id, i, all) => map.set(id, { id, name: all.length > 1 ? `우리 반 ${i + 1}` : "우리 반" }));
  }
  return { classes: [...map.values()], add };
}

/** 알려진 반들의 아이를 한 줄로 모은다 */
export function useAllChildren(classes: KnownClass[]) {
  const results = useQueries({
    queries: classes.map((c) => ({
      queryKey: ["children", c.id],
      queryFn: () => api<{ items: ChildView[] }>(`/api/v1/classrooms/${c.id}/children`).then((r) => r.items),
      staleTime: 60_000,
    })),
  });
  const children = results.flatMap((r, i) => (r.data ?? []).map((ch) => ({ ...ch, classroomName: classes[i].name })));
  return { children, loading: results.some((r) => r.isLoading) };
}
