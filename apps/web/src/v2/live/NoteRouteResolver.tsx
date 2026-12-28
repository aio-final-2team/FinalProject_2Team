import { Navigate, useLocation, useParams, useSearchParams } from "react-router";
import { useNotes } from "@/api/notes";
import { useClassId, thisWeek } from "./media";

/** 알림장 번호로 온 링크를 그날 목록(GET /daily-notes)에서 찾아 v2 화면으로 보낸다. ?date가 없으면 오늘이다. */
export default function NoteRouteResolver() {
  const { noteId = "" } = useParams();
  const classroomId = useClassId();
  const { today } = thisWeek();
  const { state } = useLocation();
  const asked = useSearchParams()[0].get("date");
  const date = asked && /^\d{4}-\d{2}-\d{2}$/.test(asked) ? asked : today;
  const notes = useNotes(classroomId, date);
  const note = notes.data?.find((item) => item.id === noteId);

  if (notes.isPending) return <p role="status" aria-live="polite">알림장 상태를 확인하고 있어요.</p>;
  if (notes.isError) {
    return (
      <div role="alert" style={{ padding: 16 }}>
        <p>알림장 상태를 확인하지 못했어요.</p>
        <button type="button" onClick={() => void notes.refetch()}>다시 불러오기</button>
      </div>
    );
  }
  if (!note) return <Navigate to="/teacher/notes/past" replace />;
  if (note.status === "sent") {
    return <Navigate to={`/teacher/notes/history/${encodeURIComponent(note.child_id)}?date=${date}`} replace state={state} />;
  }
  if (date !== today) return <Navigate to={`/teacher/notes/history?date=${date}`} replace />; /* 확인 화면은 오늘 것만 연다 */
  return <Navigate to="/teacher/notes/check" replace state={{ noteId: note.id }} />;
}
