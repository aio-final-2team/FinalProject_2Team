import type { CareItem } from "@/api/care";

/** 서버가 현재 판에 붙인 안내만 그린다. 관계 코드의 표기 외에 글 뜻을 추측하지 않는다. */
export function pickupNotice(c?: Pick<CareItem, "pickup_notice" | "pickup_name" | "pickup_relation"> | null): string | null {
  const notice = c?.pickup_notice;
  if (!notice) return null;
  if (notice.state === "unclear") return "글로는 누가 오는지 알기 어려워요. 보호자에게 누가 오시는지 물어봐 주세요.";
  if (notice.state === "pending") return "글과 고른 분을 아직 대조하지 못했어요. 보호자 글을 보고 누가 오시는지 확인해 주세요.";
  const relations: Record<string, string> = { mother: "엄마", father: "아빠", grandparent: "조부모", other: "다른 분" };
  const relation = relations[c?.pickup_relation ?? ""] ?? c?.pickup_relation;
  const chosen = [c?.pickup_name, relation].filter(Boolean).join(" · ") || "칸에 적힌 분";
  const lines = [];
  if (notice.person) lines.push(`글에는 “${notice.person}”, 고른 분은 ${chosen}예요.`);
  if (notice.submitted_relation) lines.push(`보낸 관계는 “${relations[notice.submitted_relation] ?? notice.submitted_relation}”, 등록된 관계는 “${relation || "정해지지 않음"}”예요.`);
  return `${lines.join(" ")} 누가 오시는지 보호자에게 물어봐 주세요.`;
}
