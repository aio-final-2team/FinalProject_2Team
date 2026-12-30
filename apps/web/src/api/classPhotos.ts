import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError } from "./client";
import { fitPhotos, PhotoFileError, UPLOAD_MS } from "@/lib/photoFile";
import type { ActivityItem, ActivitySource } from "@/domain/notes";

export type PhotoFace = { id: string; box: number[]; det?: number; decided_by?: string | null; decided_at?: string | null; decision: "auto" | "ambiguous" | "unknown"; child_id: string | null; candidates: { child_id: string; percent: number }[] };
export type ClassPhoto = { id: string; status: "processing" | "blurry" | "ready" | "published" | "removed" | "failed"; file_url: string; faces: PhotoFace[]; sent_in_note?: boolean };
export type FamilyClassPhoto = { id: string; classroom_id?: string; taken_on: string; file_url: string; media_type: string; size_bytes: number; status: "published"; same_file_key?: string | null; child_ids?: string[] | null };
export type RemainingPost = { post_id: string; lane: "org"; created_at: string; can_delete?: boolean };
export type RemainingCopies = { org_posts: RemainingPost[]; class_post_count: number; growth_video_count: number };
export type AssignmentResult = {
  photo_id: string;
  face_id: string;
  child_id: string | null;
  sent_audience_count?: number | null;
  has_unsettled_faces?: boolean;
  sent_in_note?: boolean;
  remaining_copies?: RemainingCopies;
};

/** 보호자 반 사진 목록에서 고른 아이에게 해당하는 사진만 골라요. 서버가 child_ids를 주면 그 목록만 보고, 없을 때만 반으로 걸러요. */
export const photoForChild = (
  p: Pick<FamilyClassPhoto, "classroom_id" | "child_ids">,
  child?: { id: string; classroom_id: string },
) => (!child ? false : p.child_ids ? p.child_ids.includes(child.id) : (!p.classroom_id || p.classroom_id === child.classroom_id));
export type PhotoDay = { items: ClassPhoto[]; children: { child_id: string; photo_ids: string[] }[]; blurry: string[]; review: (PhotoFace & { photo_id: string })[]; unclassified: string[]; no_children?: string[] };
export type SuggestedActivity = Omit<ActivityItem, "sources"> & { candidate_id: string; sources: Exclude<ActivitySource, "teacher">[] };
export type ActivitySuggestions = { activities: SuggestedActivity[]; unused_photo_ids: string[]; skipped_photos: { photo_id: string; reason: string }[]; skipped_photo_count: number };

/** 올린 장 수와 못 올린 사진(고른 파일·원래 이름·까닭). 폰에서 바로 찍으면 이름이 모두 image.jpg일 수 있어 file로 가린다 */
export type PhotoUpload = { sent: number; failed: { file: File; name: string; problem: string }[] };

/** 선생님이 같은 파일을 반 사진으로도 보내고 반 소식에도 올리면 앨범에는 한 번만 보인다. 먼저 온 것을 남긴다 */
export function onePerFile<T extends { same_file_key?: string | null }>(photos: T[]): T[] {
  const seen = new Set<string>();
  return photos.filter((p) => !p.same_file_key || (!seen.has(p.same_file_key) && !!seen.add(p.same_file_key)));
}

/** 담임이 별도로 공개한 반 사진. 서버가 보호자 권한으로 볼 수 있는 사진만 돌려준다. */
export function useFamilyClassPhotos(enabled = true) {
  return useQuery({ queryKey: ["family-class-photos"], queryFn: () => api<{ items: FamilyClassPhoto[] }>("/api/v1/class-photos").then(r => r.items), enabled, retry: false });
}

/** 고른 사진을 그날 앨범으로 보낸다. 받는 집은 서버가 정한다(한 번에 20장까지) */
export const publishPhotos = (cid: string, date: string, ids: string[]) =>
  api(`/api/v1/classrooms/${cid}/class-photos/publish?taken_on=${date}`, { method: "POST", body: JSON.stringify({ photo_ids: ids }) });

export function useClassPhotos(cid: string, date: string) {
  const qc = useQueryClient();
  const key = ["class-photos", cid, date];
  const path = `/api/v1/classrooms/${cid}/class-photos`;
  const refresh = () => qc.invalidateQueries({ queryKey: key });
  const day = useQuery({ queryKey: key, enabled: !!cid, retry: false,
    queryFn: () => api<PhotoDay>(`${path}?taken_on=${date}`),
    refetchInterval: (q) => q.state.data?.items.some(p => p.status === "processing") ? 2500 : false });
  /* 서버는 묶음 하나가 깨지면 전부 안 받고 그 파일 이름을 알려 준다(details.filename). 그 사진만 빼고 나머지를 다시 보낸다.
     이름이 같은 사진이 섞여도 어느 것인지 알 수 있게 보낼 때만 앞에 번호를 붙인다 */
  const upload = useMutation({ mutationFn: async (files: File[]): Promise<PhotoUpload> => {
    const failed: PhotoUpload["failed"] = [];
    let ready: { file: File; fit: File; as: string }[] = [];
    for (const [i, file] of files.entries()) {
      try { const [fit] = await fitPhotos([file]); ready.push({ file, fit, as: `${i + 1}_${fit.name}` }); }
      catch (e) { if (!(e instanceof PhotoFileError)) throw e; failed.push({ file, name: file.name, problem: "올릴 수 있는 크기로 줄이지 못했어요." }); }
    }
    while (ready.length) {
      const body = new FormData();
      ready.forEach((x) => body.append("files", x.fit, x.as));
      try {
        await api(`${path}?taken_on=${date}`, { method: "POST", body, signal: AbortSignal.timeout(UPLOAD_MS) });
        return { sent: ready.length, failed };
      } catch (e) {
        const d = (e instanceof ApiError && e.status === 422 ? e.details : undefined) as { filename?: unknown; problem?: unknown } | undefined;
        const bad = ready.findIndex((x) => x.as === d?.filename);
        if (bad < 0) throw e;
        failed.push({ file: ready[bad].file, name: ready[bad].file.name, problem: typeof d?.problem === "string" ? d.problem : "" });
        ready = ready.filter((_, i) => i !== bad);
      }
    }
    return { sent: 0, failed };
  }, onSuccess: refresh });
  const assign = useMutation({ mutationFn: (v: { photo: string; face: string; child: string | null }) =>
    api(`/api/v1/class-photos/${v.photo}/faces/${v.face}`, { method: "PATCH", body: JSON.stringify({ child_id: v.child }) }), onSuccess: refresh });
  const publish = useMutation({ mutationFn: (ids: string[]) => publishPhotos(cid, date, ids), onSuccess: refresh });
  /* 잘못 올린 사진 지우기: 서버가 모든 집과 교사 목록에서 내리고 파일은 나중에 치운다. 다른 날 목록(지난 앨범)도 새로 받는다 */
  const remove = useMutation({ mutationFn: (id: string) => api<void>(`/api/v1/class-photos/${id}`, { method: "DELETE" }), onSuccess: () => qc.invalidateQueries({ queryKey: ["class-photos", cid] }) });
  const suggest = useMutation({
    mutationFn: ({ photo_ids, teacher_text }: { photo_ids: string[]; teacher_text?: string }) =>
      api<ActivitySuggestions>(`/api/v1/classrooms/${cid}/note-activities/suggest`, {
        method: "POST",
        body: JSON.stringify({ note_date: date, photo_ids, teacher_text: teacher_text || null }),
        signal: AbortSignal.timeout(40_000),
      }),
  });
  /* 얼굴을 찾지 못한 사진에 아이가 없음을 확인하거나 취소(PUT /class-photos/{id}/no-children). 확인한 사진만 알림장 초안 AI가 볼 수 있다 */
  const noChildren = useMutation({ mutationFn: (v: { photo: string; confirmed: boolean }) =>
    api(`/api/v1/class-photos/${v.photo}/no-children`, { method: "PUT", body: JSON.stringify({ confirmed: v.confirmed }) }), onSuccess: refresh });
  /* 얼굴을 찾지 못한 사진에 선생님이 고른 아이를 붙인다(빈 목록이면 뗀다, PUT /class-photos/{id}/children). 붙이면 그 집에 보낼 수 있다 */
  const tagChildren = useMutation({ mutationFn: (v: { photo: string; children: string[] }) =>
    api(`/api/v1/class-photos/${v.photo}/children`, { method: "PUT", body: JSON.stringify({ child_ids: v.children }) }), onSuccess: refresh });
  return { day, upload, assign, publish, suggest, remove, noChildren, tagChildren };
}
