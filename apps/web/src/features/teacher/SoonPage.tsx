import { Navigate } from "react-router";

/** 이전 '사진 정리 준비 중' 주소를 북마크한 경우도 완성된 알림장 화면으로 보낸다. */
export function SoonPage() {
  return <Navigate to="/teacher/notes?tab=notes" replace />;
}
