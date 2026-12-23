import { Navigate, useParams } from "react-router";
import { useNotes } from "@/api/notes";
import { useClassId, thisWeek } from "./media";

/** Resolve the legacy note link using today's list API, then forward to an existing v2 flow. */
export default function NoteRouteResolver() {
  const { noteId = "" } = useParams();
  const classroomId = useClassId();
  const { today } = thisWeek();
  const notes = useNotes(classroomId, today);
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
    return <Navigate to={`/teacher/notes/history/${encodeURIComponent(note.child_id)}?date=${today}`} replace />;
  }
  return <Navigate to="/teacher/notes/check" replace state={{ noteId: note.id }} />;
}
