import { Navigate } from "react-router";

/** 예전 식단 주소로 들어와도 같은 식단표를 보여 줘요. */
export function ClassPage() {
  return <Navigate to="/teacher/class" replace />;
}
