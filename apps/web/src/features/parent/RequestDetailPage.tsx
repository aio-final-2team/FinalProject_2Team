import { useParams } from "react-router";
import { RequestThread } from "@/v2/parent/RequestThread";

export { RequestThread } from "@/v2/parent/RequestThread";

export function RequestDetailPage() {
  const { requestId } = useParams();
  return <RequestThread requestId={requestId} />;
}
