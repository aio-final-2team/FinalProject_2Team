import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "./client";
import { shrink } from "@/lib/photoFile";

/** 자료 (API 28·29, 문서 3.23). 상세에 본문 조각(chunks)이 온다. suspicious는 시키는 말처럼 보이는 문단이 있는 조각. 그 문단만 검색·답변에서 빠진다 */
export type Chunk = { index: number; location: string | null; content: string; suspicious: boolean };
/** 다른 자료와 다르게 적힌 곳. new는 나중에 올린 자료, old는 먼저 올린 자료 */
export type DocConflict = {
  id?: string;
  label?: string;
  choice?: "new" | "old" | "both" | null;
  can_choose?: boolean;
  other_document_id?: string;
  lines?: { side: "new" | "old"; document_id: string; document_title: string; quote: string; value: string }[];
};
export type MenuRow = {
  id: string; day: string | null; meal: string; status: string; legend: Record<string, string | null>;
  dishes: { name: string; marks: string }[];
  evidence: { reason?: string; lines?: { when: string; label: string; quote: string }[]; unused?: {token: string}[] };
};
export type MenuQuestion = { item: string; suggested: string[];
  foods: { day: string; meal: string; name: string; absent: string | null; answer: "yes" | "no" | "unknown" | null }[] };
/** questions가 null이면 서버가 알레르기 물음을 준비하는 중이에요 */
export type MenuReview = { state: "reading" | "empty" | "ready"; rows: MenuRow[]; editable: boolean;
  alternatives?: (Pick<MenuRow, "id" | "day" | "meal" | "dishes" | "legend"> & { title: string })[]; questions?: MenuQuestion[] | null };
/** AI가 자료에서 옮긴 일정 한 줄. unread는 날짜를 사람이 확인해야 하고, before는 앞 판에서 확인한 날이다 */
export type EventRow = {
  id: string; status: "pending" | "unread" | "confirmed"; title: string; date: string; end_date: string | null; closed: boolean; kind: "event" | "period";
  quote: string; reason: string | null; weekdays: string[]; last_date: string | null; conflict: boolean; missing: boolean;
  before: { event_id: string; date: string; end_date: string | null; closed: boolean } | null;
};
export type EventReview = { unread_pages?: number[]; partial_pages?: number[]; state: "reading" | "failed" | "empty" | "ready"; rows: EventRow[] };
export type ReadingLine = { id: string; page: number; text: string; has_box: boolean };
export type ReadingReview = { lines: ReadingLine[]; notes: string[] };
export type Withdraw = { allowed: boolean; events: number; closed_days: number; menu_days: number };
export type Doc = { withdraw?: Withdraw | null; reading_review?: ReadingReview | null; menu_review?: MenuReview | null; event_review?: EventReview | null; visibility?: string; id: string; title: string; display_title?: string | null; doc_type: string; status: string; effective_from: string; effective_to: string | null; ingest_status: string; chunk_count: number; classroom_ids?: string[]; chunks?: Chunk[]; conflicts?: DocConflict[]; comparison?: "waiting" | "failed" | "done" | null; open_conflicts?: number; checking?: { index: number; line: number; value: string; changed?: boolean }[]; error?: { code: string; message: string } | null };

export const DOC_TYPE_LABEL: Record<string, string> = { notice: "가정통신문", menu: "식단표", schedule: "일정", policy: "운영 규정", consult_timetable: "상담 시간표", law: "법령", public_data: "공공 자료" };

export const useDocuments = (refresh = false) => useQuery({
  queryKey: ["documents"],
  queryFn: () => api<{ items: Doc[] }>("/api/v1/documents?size=100&sort=-created_at").then((r) => r.items),
  refetchInterval: refresh ? 30_000 : false,
});
export const useDocument = (id?: string) => useQuery({ queryKey: ["document", id], queryFn: () => api<{ document: Doc }>(`/api/v1/documents/${id}`).then((r) => r.document), enabled: !!id, refetchInterval: q => { const r = q.state.data?.menu_review; return r?.state === "reading" || q.state.data?.comparison === "waiting" ? 2000 : r?.questions === null ? 5000 : false; } });

export const VISIBILITY_LABEL: Record<string, string> = { all: "모두", parents: "보호자만", staff: "교직원만" };
/** 글·PDF·워드·한글·찍은 서류(jpg/jpeg/png/webp), 서버는 2MiB 이하. 그림은 올리기 전에 2400 JPEG로 준비한다 */
export const DOC_FILE_TYPES = ".md,.markdown,.txt,.pdf,.docx,.hwpx,.hwp,.jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp";
export const DOC_FILE_RE = /\.(md|markdown|txt|pdf|docx|hwpx|hwp|jpg|jpeg|png|webp)$/i;
export const DOC_IMAGE_RE = /\.(jpg|jpeg|png|webp)$/i;
export const MAX_DOC_BYTES = 2 * 1024 * 1024;
export const DOC_FILE_HINT = "PDF·한글·워드·글 파일이나 찍은 서류를 올릴 수 있어요. 스캔 PDF는 한 번에 12쪽까지 읽어요.";
export async function fitDocument(file: File): Promise<File> {
  const fit = await shrink(file, { maxBytes: MAX_DOC_BYTES, maxEdge: 2400, qualities: [.95, .85, .75], shrinkMore: false });
  if (!fit) throw new Error("서류를 2MB 이하로 줄이지 못했어요. 글씨가 또렷하게 보이게 다시 올려 주세요.");
  return fit;
}

/** 자료 올리기 (API 27). 새 자료는 202, 같은 파일이 이미 있으면 200 + 기존 자료. 적재 결과는 응답의 ingest_status(succeeded·failed) */
export function useUploadDocument() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (v: { file: File; display_title: string; doc_type: string; visibility: string; classroom_ids: string[]; effective_from: string }) => {
      const f = new FormData();
      f.set("file", v.file);
      f.set("display_title", v.display_title);
      f.set("doc_type", v.doc_type);
      f.set("visibility", v.visibility);
      v.classroom_ids.forEach((c) => f.append("classroom_ids", c));
      f.set("effective_from", v.effective_from);
      let status = 0; /* 200이면 같은 파일이 이미 있어서 새로 올리지 않고 그 자료를 돌려준 것이다(API 3.22) */
      return api<{ document: Doc }>("/api/v1/documents", { method: "POST", body: f, onStatus: (s) => { status = s; } }).then((r) => ({ ...r.document, existed: status === 200 }));
    },
    onSuccess: (document) => {
      void qc.invalidateQueries({ queryKey: ["documents"] });
      if (document.status === "active" && document.ingest_status === "succeeded") {
        void qc.invalidateQueries({ queryKey: ["calendar"] });
      }
    },
  });
}

/** 공통 제목 고치기 (API 155). 파일 이름은 그대로다 */
export function useRenameDocument(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (display_title: string) => api<{ document: Doc }>(`/api/v1/documents/${id}`, { method: "PATCH", body: JSON.stringify({ display_title }) }).then((r) => r.document),
    onSuccess: ({ display_title }) => {
      qc.setQueryData<Doc>(["document", id], (d) => d && { ...d, display_title });
      void qc.invalidateQueries({ queryKey: ["documents"] });
    },
  });
}

/** 안내문 문장별 대상 확인 (장부 Y-430). AI가 제안하고 사람이 확인한 것만 답에 쓰인다 */
export type AudienceTarget = { kind: "all" | "classrooms" | "age"; classroom_ids?: string[]; ages?: number[] };
export type AudienceLine = { text: string; proposed: AudienceTarget | null; reason: string | null; confirmed: AudienceTarget | null; confirmed_at: string | null };
export type Audience = {
  document_id: string;
  classrooms: { id: string; name: string; age_group: number | null }[];
  chunks: { chunk_index: number; location: string | null; content: string; lines: AudienceLine[] }[];
  confirmed_count: number;
  proposed_count: number;
  reconfirm_needed: boolean;
};

export const useAudience = (id?: string) =>
  useQuery({ queryKey: ["audience", id], queryFn: () => api<{ audience: Audience }>(`/api/v1/documents/${id}/audience`).then((r) => r.audience), enabled: !!id, retry: false });

export function useAudienceActions(id: string) {
  const qc = useQueryClient();
  const done = (r: { audience: Audience }) => qc.setQueryData(["audience", id], r.audience);
  return {
    suggest: useMutation({ mutationFn: () => api<{ audience: Audience }>(`/api/v1/documents/${id}/audience/suggestions`, { method: "POST" }), onSuccess: done }),
    save: useMutation({
      mutationFn: (lines: { chunk_index: number; text: string; target: AudienceTarget | null }[]) =>
        api<{ audience: Audience }>(`/api/v1/documents/${id}/audience`, { method: "PUT", body: JSON.stringify({ lines }) }),
      onSuccess: done,
    }),
  };
}


export function useWithdrawDocument(id: string) {
  const qc = useQueryClient();
  return useMutation({ mutationFn: () => api<void>(`/api/v1/documents/${id}`, { method: "DELETE" }),
    onSuccess: () => { for (const key of ["documents", "document", "calendar", "ask-cal", "meals", "overview", "notifications"]) void qc.invalidateQueries({ queryKey: [key] }); } });
}
