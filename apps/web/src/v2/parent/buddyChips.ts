import type { RequestType } from "@/api/requests";

export type BuddyChip = { id: string; kind: RequestType | "reply" | null; label: string };

export function buddyChips(name: string, note: boolean, used: string[]): BuddyChip[] {
  const look: BuddyChip[] = [
    { id: "child-day", kind: null, label: `오늘 ${name}는 어땠어?` },
    { id: "meal", kind: null, label: "오늘 뭐 먹었어?" },
    { id: "supplies", kind: null, label: "내일 준비물이 뭐야?" },
  ];
  const chips: BuddyChip[] = note ? [{ id: "reply", kind: "reply", label: "선생님께 답장 쓸게요" }, ...look] : [...look,
    { id: "consultation", kind: "consultation", label: "선생님과 상담하고 싶어" },
    { id: "medication", kind: "medication", label: "약을 보내려고 해요" },
    { id: "pickup", kind: "pickup", label: "하원 때 다른 분이 가요" },
  ];
  return chips.filter((chip) => !used.includes(chip.id));
}
