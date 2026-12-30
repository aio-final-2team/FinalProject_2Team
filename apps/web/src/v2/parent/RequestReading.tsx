import type { RequestSummary } from "@/api/requests";
import { OrgCallCard } from "./OrgCall";

/** 접수 직후에는 아직 급한 글인지 모른다. 읽기를 마치기 전까지 같은 안내를 쓴다. */
export const isReading = (r: Pick<RequestSummary, "status">) => r.status === "received" || r.status === "classified";

export function RequestReading() {
  return <><p className="small">선생님께 전했어요. 급한 일이면 바로 전화해 주세요.</p><OrgCallCard /></>;
}
