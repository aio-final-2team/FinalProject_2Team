import { useEffect, useState } from "react";

// 사진 점검의 재전달 기준과 같아요(app/modules/photos/class_photos.py의 pending).
export const PHOTO_RETRY_WAIT_MS = 5 * 60 * 1000;
export const processingLabel = (elapsed: number) => elapsed >= PHOTO_RETRY_WAIT_MS
  ? "사진 정리가 오래 걸리고 있어요. 다른 일을 먼저 해도 돼요."
  : "정리 중";

/** 이 사진이 정리 중인 동안만 기다리고, 정리가 끝나면 타이머도 해제해요. */
export function PhotoProcessing() {
  const [elapsed, setElapsed] = useState(0);
  useEffect(() => {
    const timer = window.setTimeout(() => setElapsed(PHOTO_RETRY_WAIT_MS), PHOTO_RETRY_WAIT_MS);
    return () => window.clearTimeout(timer);
  }, []);
  return <span role="status" className="absolute inset-0 grid place-items-center bg-ink/45 p-2 text-center text-caption font-bold text-card">{processingLabel(elapsed)}</span>;
}
