import { useEffect } from "react";
import type { PhotoDay } from "@/api/classPhotos";

/** 확인할 얼굴이 남은 사진은 저장된 대표에서도 빼요. */
export function useConfirmedCover(cover: string | null | undefined, review: PhotoDay["review"] | undefined, onCover?: (id: string | null) => void) {
  const needsReview = !!cover && !!review?.some(face => face.photo_id === cover);
  useEffect(() => {
    if (needsReview) onCover?.(null);
  }, [needsReview, cover, onCover]);
  return needsReview ? null : cover;
}
