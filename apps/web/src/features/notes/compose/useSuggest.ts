import { useMutation } from "@tanstack/react-query";
import { api } from "@/api/client";
import type { ActivityItem } from "@/domain/notes";

/** 사진에서 활동 글 제안 (서버 #435: POST /classrooms/{id}/note-activities/suggest). 사진 1~10장, 정리가 끝난 사진만 받는다 */
export function useSuggestActivities(cid: string, date: string, teacherText: string) {
  return useMutation({
    mutationFn: (photoIds: string[]) =>
      api<{ activities: ActivityItem[]; unused_photo_ids?: string[]; skipped_photo_ids?: string[] }>(`/api/v1/classrooms/${encodeURIComponent(cid)}/note-activities/suggest`, {
        method: "POST",
        signal: AbortSignal.timeout(40_000),
        body: JSON.stringify({ note_date: date, photo_ids: photoIds, teacher_text: Array.from(teacherText.trim()).slice(0, 1000).join("") || null }),
      }),
  });
}
