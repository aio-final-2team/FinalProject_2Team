import { Link } from "react-router";
import { VISIBILITY_LABEL, type Doc } from "@/api/documents";
import { docTitle } from "@/domain/docTitle";

/** 같은 파일이 이미 있으면 서버는 새로 올리지 않고 그 자료를 돌려준다(API 3.22). 이번에 고른 제목·범위·날짜가 쓰이지 않았다고 그대로 알린다.
    범위를 바꾸는 API는 없어서, 내린 뒤 다시 올리는 길로 데려간다 */
export function SameFile({ doc, role, onLeave }: { doc: Doc; role: "teacher" | "director"; onLeave?: () => void }) {
  const whole = !doc.classroom_ids?.length;
  return (
    <div className="grid gap-3" role="status">
      <p style={{ fontWeight: 700 }}>같은 파일이 이미 있어서 새로 올리지 않았어요</p>
      <p>‘{docTitle(doc)}’ 자료로 올라가 있어요. {whole ? "원 전체" : role === "teacher" ? "우리 반" : "반별"} 자료이고, {VISIBILITY_LABEL[doc.visibility ?? "all"]} 볼 수 있어요. 방금 고른 제목·공개 범위·날짜는 쓰이지 않았어요.</p>
      <p>{whole && role === "teacher" ? "원 전체 자료는 원장님만 바꿀 수 있어요. 바꿔야 하면 원장님께 말씀해 주세요." : "바꾸려면 그 자료를 내린 뒤 다시 올려 주세요."}</p>
      <Link to={`/${role}/class/${doc.id}`} onClick={onLeave} className="inline-flex h-12 items-center justify-center rounded-md bg-tint px-4 text-callout font-semibold text-accent-ink">올려 둔 자료 보기</Link>
    </div>
  );
}
