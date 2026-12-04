import { Navigate, useSearchParams } from "react-router";
import { NotebookCtx } from "./notebookCtx";
import { NotesPage } from "./NotesPage";

/**
 * 교사 알림장 탭. 12/04부터 관찰 기록은 알림장 안 칸이 아니라 홈 '활동 중 남기기'에서 여는 기록 화면(/teacher/records)이다(03 기준: 기록 화면 유지·입구 이동).
 * 예전 주소(?tab=records)는 그 화면으로 보낸다.
 */
export function NotebookPage() {
  const [params] = useSearchParams();
  if (params.get("tab") === "records") return <Navigate to="/teacher/records" replace />;
  return <NotebookCtx.Provider value={{ title: "알림장", top: null }}><NotesPage /></NotebookCtx.Provider>;
}
