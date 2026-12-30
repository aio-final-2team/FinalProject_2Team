import type { ProfilePhoto } from "@/components/ChildAvatar";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef } from "react";
import { dayKST } from "@/domain/datetime";
import type { ActivityItem, Child, DailyNote, DraftJob, MissingField, NoteItem } from "@/domain/notes";
import { api, uuid } from "./client";

type Page<T> = { items: T[]; total: number; page: number; size: number };

/** API 30: 반 아이 목록(이름순) */
/** 아이 정보에 서버가 프로필 사진(`profile_photo`)을 붙여 주면 아이 동그라미에 보여 준다. 없으면 이름 글자 */
export type ChildView = Child & { profile_photo?: ProfilePhoto };
export const useChildren = (classroomId?: string) =>
  useQuery({
    queryKey: ["children", classroomId],
    queryFn: () => api<{ items: ChildView[] }>(`/api/v1/classrooms/${classroomId}/children`).then((r) => r.items),
    enabled: !!classroomId,
    staleTime: 5 * 60_000,
  });

/** API 24: 날짜별 아이 알림장 (담임은 classroom_id 필수) */
export type NotePage = Page<DailyNote> & { missing_fields?: Record<string, MissingField[]> };

/** 캐시에는 develop 모양(NotePage: items + missing_fields)으로 저장한다. 100개를 넘으면 쪽을 이어 받아 하나로 모은다 */
async function fetchNotePage(classroomId?: string, date?: string): Promise<NotePage> {
  const path = `/api/v1/daily-notes?classroom_id=${encodeURIComponent(classroomId ?? "")}&date=${date}&size=100&sort=created_at`;
  const first = await api<NotePage>(`${path}&page=1`);
  if (first.items.length === first.total) return first;
  if (!first.items.length || !Number.isSafeInteger(first.size) || first.size < 1) throw new Error("알림장 목록을 모두 불러오지 못했어요.");
  const byId = new Map(first.items.map((note) => [note.id, note]));
  const missing = { ...first.missing_fields };
  for (let page = 2; page <= Math.ceil(first.total / first.size); page++) {
    const next = await api<NotePage>(`${path}&page=${page}`);
    if (next.total !== first.total || next.page !== page) throw new Error("알림장 목록이 바뀌었어요.");
    next.items.forEach((note) => byId.set(note.id, note));
    Object.assign(missing, next.missing_fields);
  }
  if (byId.size !== first.total) throw new Error("알림장 목록을 모두 불러오지 못했어요.");
  return { ...first, items: [...byId.values()], missing_fields: missing };
}
const noteQuery = (classroomId?: string, date?: string) => ({
  queryKey: ["notes", classroomId, date],
  queryFn: () => fetchNotePage(classroomId, date),
  enabled: !!classroomId && !!date,
});

/** 목록만 쓰는 화면용: 같은 캐시에서 items만 꺼낸다 */
export const notesQueryOptions = (classroomId?: string, date?: string) => ({ ...noteQuery(classroomId, date), select: (page: NotePage) => page.items });
export const fetchNotes = (classroomId?: string, date?: string) => fetchNotePage(classroomId, date).then((page) => page.items);
export const useNotePage = (classroomId?: string, date?: string) => useQuery(noteQuery(classroomId, date));
export const useNotes = (classroomId?: string, date?: string) => useQuery(notesQueryOptions(classroomId, date));

/** 캐시의 알림장 하나를 바꾼다(NotePage 모양 유지) */
export const replaceNote = <T extends { id: string }>(note: T) => (page?: NotePage) =>
  page && { ...page, items: page.items.map((n) => n.id === note.id ? { ...n, ...note } : n) };
const updateNote = (note: DailyNote) => replaceNote(note);

/** API 22: 초안 만들기(202). child_memos는 v0.4에서 더해진 선택 칸 */
export function useCreateDraft() {
  return useMutation({
    mutationFn: (body: { classroom_id: string; note_date: string; activities?: string | null; activity_items?: ActivityItem[]; supplies: string; child_memos?: { child_id: string; memo: string }[] }) =>
      api<DraftJob>("/api/v1/daily-notes/drafts", { method: "POST", body: JSON.stringify(body) }),
  });
}

/** API 23: 진행 상태. 끝날 때까지 0.8초마다 다시 본다 */
export const useDraftJob = (inputId?: string) =>
  useQuery({
    queryKey: ["draft-job", inputId],
    queryFn: () => api<DraftJob>(`/api/v1/daily-notes/drafts/${inputId}`),
    enabled: !!inputId,
    refetchInterval: (q) => (q.state.data && ["succeeded", "failed"].includes(q.state.data.draft_status) ? false : 800),
  });

/** API 25: 고치기·확인. content를 보내면 전체 내용을 바꾼다 */
export function usePatchNote(classroomId?: string, date?: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: { content?: { items: NoteItem[] }; resolved_checks?: string[]; confirm?: boolean } }) =>
      api<{ note: DailyNote }>(`/api/v1/daily-notes/${id}`, { method: "PATCH", body: JSON.stringify(body) }).then((r) => r.note),
    onSuccess: (note) => {
      qc.setQueryData<NotePage>(["notes", classroomId, date], updateNote(note));
    },
  });
}

/** API 26: 반 알림장 한 번에 보내기. 확인 안 된 아이가 있으면 409 NOTE_BATCH_BLOCKED */
export function useSendNotes(classroomId?: string, date?: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () =>
      api<{ sent_count: number }>("/api/v1/daily-notes/send", { method: "POST", body: JSON.stringify({ classroom_id: classroomId, note_date: date }) }),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ["v2-inbox", "note-batches", "needs_review"] });
      void qc.invalidateQueries({ queryKey: ["v2-sum-notes"] });
      void qc.invalidateQueries({ queryKey: ["cards"] });
      return qc.invalidateQueries({ queryKey: ["notes", classroomId, date] });
    },
  });
}

/* ── 입력 ID 기억: 다시 만들기(API 26)가 input_id를 쓴다. 알림장 응답에는 input_id가 없어서 이 기기에 둔다 ── */
const inKey = (cid: string, date: string) => `yuchion.input.${cid}.${date}`;
export function saveInputId(cid: string, date: string, id: string) {
  try {
    localStorage.setItem(inKey(cid, date), id);
  } catch {
    /* 저장이 막히면 다시 만들기 버튼만 숨긴다 */
  }
}
export function loadInputId(cid: string | undefined, date: string): string | null {
  try {
    return cid ? localStorage.getItem(inKey(cid, date)) : null;
  } catch {
    return null;
  }
}

export function clearInputId(cid: string, date: string) {
  try {
    localStorage.removeItem(inKey(cid, date));
    localStorage.removeItem(`yuchion.plainOk.${cid}.${date}`);
  } catch {
    /* 저장이 막힌 브라우저면 지울 것이 없다 */
  }
}

/** QA 전용 API 71: 한 반·날짜의 알림장을 지우고 초안 만들기부터 다시 시험한다. 서버의 QA_TOOLS가 꺼져 있으면 404다 */
export type NoteReset = { classroom_id: string; note_date: string; deleted: { inputs: number; notes: number; cards: number; notifications: number; events: number }; unlinked_replies: number };
export function useResetNotes(classroomId: string | undefined, date: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api<NoteReset>("/api/v1/qa/daily-notes/reset", { method: "POST", body: JSON.stringify({ classroom_id: classroomId, note_date: date }) }),
    onSuccess: () => {
      if (classroomId) clearInputId(classroomId, date);
      for (const k of ["notes", "draft-job", "cards", "notifications", "v2-sum-notes"]) qc.invalidateQueries({ queryKey: [k] });
      void qc.invalidateQueries({ queryKey: ["v2-inbox", "note-batches", "needs_review"] });
      window.dispatchEvent(new Event("yuchion:notes-reset"));
    },
  });
}

/** API 26(3.26): 저장해 둔 입력으로 아직 확인하지 않은 초안만 다시 만든다. 고친 알림장·확인한 알림장은 보존(kept_edited) */
export function useRegenerate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (inputId: string) => api<DraftJob & { kept_edited: number }>(`/api/v1/daily-notes/drafts/${inputId}/regenerate`, { method: "POST" }),
    onSuccess: (_r, inputId) => {
      qc.invalidateQueries({ queryKey: ["draft-job", inputId] });
      qc.invalidateQueries({ queryKey: ["notes"] });
    },
  });
}

/** 보낸 알림장 정정 (API 52, 문서 3.30). 내용 전체를 바꾸고 사유(1~500자)와 조회한 판(version)을 보낸다. 학부모에게 정정 알림이 간다 */
export function useCorrectNote(classroomId?: string, date?: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, version, items, reason_text }: { id: string; version: number; items: NoteItem[]; reason_text: string }) =>
      api<{ note: DailyNote }>(`/api/v1/daily-notes/${id}/correct`, {
        method: "POST",
        body: JSON.stringify({ version, reason_text, content: { items: items.map(({ key, label, value, source }) => ({ key, label, value, source })) } }),
      }).then((r) => r.note),
    onSuccess: (note) => {
      qc.setQueryData<NotePage>(["notes", classroomId, date], updateNote(note));
    },
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ["v2-inbox", "note-batches", "needs_review"] });
      void qc.invalidateQueries({ queryKey: ["v2-sum-notes"] });
      void qc.invalidateQueries({ queryKey: ["cards"] });
      return qc.invalidateQueries({ queryKey: ["notes", classroomId, date] });
    },
  });
}

/** 보낸 알림장에 답장한다(API 62). 새 문의로 접수되고 기존 문의 흐름을 탄다. 202 */
export function useNoteReply(noteId?: string) {
  const qc = useQueryClient();
  /* 접수는 됐는데 응답만 끊겼을 수 있다. 실패한 뒤 같은 날 같은 답장을 다시 보내면 같은 키를 써서 한 건만 접수한다 */
  const sent = useRef({ content: "", key: "" });
  return useMutation({
    mutationFn: (body: string) => {
      const content = JSON.stringify([dayKST(), noteId, body]);
      if (sent.current.content !== content) sent.current = { content, key: uuid() };
      return api<{ request_id: string }>(`/api/v1/daily-notes/${noteId}/replies`, { method: "POST", body: JSON.stringify({ body, client_request_id: sent.current.key }) });
    },
    onSuccess: () => {
      sent.current = { content: "", key: "" };
      qc.invalidateQueries({ queryKey: ["parent-notes"] });
      qc.invalidateQueries({ queryKey: ["my-requests"] });
    },
  });
}

/** 준비물을 챙겼다고 표시한다(API 68). 다시 눌러도 처음 확인 시각을 돌려준다 */
export function useSuppliesCheck(noteId?: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api<{ supplies_checked_at: string }>(`/api/v1/daily-notes/${noteId}/supplies-check`, { method: "POST" }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["parent-notes"] }),
  });
}
