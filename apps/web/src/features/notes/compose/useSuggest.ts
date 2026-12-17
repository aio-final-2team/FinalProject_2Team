import { useMutation } from "@tanstack/react-query";
import { api, ApiError } from "@/api/client";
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

/** 활동 후보가 없거나 요청이 실패했을 때 안내와 사진 재시도 여부를 함께 정한다. */
export function suggestionFailure(error: unknown) {
  if (error instanceof ApiError && error.code === "PHOTO_AI_VIRTUAL_ONLY") {
    return { message: `${error.message} 활동 글을 직접 적어 주세요.`, canRetry: false };
  }
  return { message: "직접 활동 글을 쓰거나 활동 사진에 사진을 더 등록해 다시 찾아보세요.", canRetry: true };
}
