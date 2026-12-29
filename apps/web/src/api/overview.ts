import { useQuery } from "@tanstack/react-query";
import { api } from "./client";
import type { NoteStatus } from "@/domain/notes";

/** 원장 현황 (API 21, 문서 3.18) */
export type Overview = {
  menu_tasks?: { documents: { id: string; title: string }[]; missing: string[]; questions?: { id: string; title: string; count: number }[] } | null;
  document_tasks?: { kind: "closed" | "choose" | "events" | "retry"; id: string; title: string; what: string | null; date?: string | null; end_date?: string | null }[];
  unassigned: number;
  waiting: number;
  delayed: number;
  done_today: number;
  completed_unconfirmed: number;
  reassignments: { card_id: string; from: string | null; to: string; reason: string; at: string }[];
  eval: { suite: string; requested_model: string; returned_model: string | null; passed: number; total: number; started_at: string }[];
};

export const useOverview = () => useQuery({ queryKey: ["overview"], queryFn: () => api<Overview>("/api/v1/overview"), refetchInterval: 60_000 });

type NotePage = { items: { id: string; status: NoteStatus }[]; total: number; page: number; size: number };
export type DirectorNoteSummary = { total: number; sent: number; needsCheck: number; ready: number; draft: number };

/** 원장에게 허용된 날짜별 목록으로 원 전체 알림장 건수만 센다. 응답에 반 정보가 없어 반별 수치는 만들지 않는다. */
export const useDirectorNoteSummary = (date: string) => useQuery({
  queryKey: ["director-note-summary", date],
  queryFn: async (): Promise<DirectorNoteSummary> => {
    const path = `/api/v1/daily-notes?date=${encodeURIComponent(date)}&size=100&sort=created_at`;
    const first = await api<NotePage>(`${path}&page=1`);
    const pages = Math.ceil(first.total / first.size);
    const rest = await Promise.all(Array.from({ length: Math.max(0, pages - 1) }, (_, i) => api<NotePage>(`${path}&page=${i + 2}`)));
    const rows = [first, ...rest].flatMap((page, i) => {
      if (page.total !== first.total || page.page !== i + 1) throw new Error("알림장 목록이 바뀌었어요.");
      return page.items;
    });
    if (rows.length !== first.total || new Set(rows.map((row) => row.id)).size !== rows.length) throw new Error("알림장 목록을 모두 불러오지 못했어요.");
    return {
      total: rows.length,
      sent: rows.filter((row) => row.status === "sent").length,
      needsCheck: rows.filter((row) => row.status === "needs_check").length,
      ready: rows.filter((row) => row.status === "ready").length,
      draft: rows.filter((row) => row.status === "draft").length,
    };
  },
  refetchInterval: 60_000,
});
