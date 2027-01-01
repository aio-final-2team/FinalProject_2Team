import type { CareItem } from "@/api/care";

/** 끝 글자에 받침이 있으면 '이에요', 없으면 '예요'. 한글로 끝나지 않으면 '이에요' */
const isIt = (word: string, only = false) => {
  const code = word.trim().charCodeAt(word.trim().length - 1) - 0xac00;
  return `${only ? "" : word}${code >= 0 && code < 11172 && code % 28 === 0 ? "예요" : "이에요"}`;
};

/** 서버가 현재 판에 붙인 안내만 그린다. 관계 코드의 표기 외에 글 뜻을 추측하지 않는다. */
export function pickupNotice(c?: Pick<CareItem, "pickup_notice" | "pickup_name" | "pickup_relation" | "pickup_method"> | null): string | null {
  const notice = c?.pickup_notice;
  if (!notice) return null;
  const bus = c?.pickup_method === "bus";
  if (bus && notice.state === "unclear") return "글로는 하원 방법을 알기 어려워요. 보호자에게 통학버스 하원이 맞는지 물어봐 주세요.";
  if (bus && notice.state === "pending") return "글과 고른 하원 방법이 같은지 아직 확인하지 못했어요. 보호자 글에서 하원 방법을 확인해 주세요.";
  if (notice.state === "unclear") return "글로는 누가 오는지 알기 어려워요. 보호자에게 누가 오시는지 물어봐 주세요.";
  if (notice.state === "pending") return "글과 고른 분이 같은지 아직 확인하지 못했어요. 보호자 글을 보고 누가 오시는지 확인해 주세요.";
  const relations: Record<string, string> = { mother: "엄마", father: "아빠", grandparent: "조부모", other: "그 밖의 보호자" };
  const relation = relations[c?.pickup_relation ?? ""] ?? c?.pickup_relation;
  const chosen = [c?.pickup_name, relation].filter(Boolean).join(" · ") || "칸에 적힌 분";
  const lines = [];
  if (notice.person) lines.push(bus ? `글에는 “${notice.person}”, 고른 하원 방법은 통학버스예요.` : `글에는 “${notice.person}”, 고른 분은 ${isIt(chosen)}.`);
  if (notice.submitted_relation) lines.push(`보낸 관계는 “${relations[notice.submitted_relation] ?? notice.submitted_relation}”, 등록된 관계는 “${relation || "정해지지 않음"}”${isIt(relation || "정해지지 않음", true)}.`);
  return `${lines.join(" ")} ${bus ? "보호자에게 하원 방법과 오는 분을 확인해 주세요." : "누가 오시는지 보호자에게 물어봐 주세요."}`;
}
