import type { CareInput, CareView } from "@/api/requests";

export type CareKey = "medication_name" | "medication_time" | "medication_dose" | "pickup_method" | "pickup_name" | "pickup_relation" | "pickup_time" | "care_date";
type Patch = { [K in keyof CareInput | "care_date"]?: string | null };

/**
 * 한 칸을 고칠 때 서버에 보낼 값.
 * - 오는 분이 바뀌면 이름과 관계를 함께 보낸다. 이름만 보내면 앞 사람의 관계가 새 사람에게 남는다.
 * - 등록 보호자로 접수된 요청은 pickup_guardian_id를 null로 풀어야 한다. 남겨 두면 서버가 등록된 이름·관계로 다시 채운다.
 *   null을 보내면 서버가 이름·관계를 비우므로 관계만 고칠 때도 지금 이름을 같이 보낸다.
 * - 시간·투약 칸과 할 날은 그 칸만 보낸다.
 */
export function carePatch(care: Pick<CareView, "pickup_guardian_id" | "pickup_name" | "pickup_method">, key: CareKey, value: string, newName?: string | null): Patch {
  if (key === "pickup_method") return value === "bus" ? { pickup_method: "bus" } : { pickup_method: "person" };
  if (key !== "pickup_name" && key !== "pickup_relation") return { [key]: value };
  const who: Patch = key === "pickup_relation" ? { pickup_name: newName ?? care.pickup_name ?? null, pickup_relation: value } : { pickup_name: value };
  if (care.pickup_method === "bus") return { pickup_method: "person", ...who };
  return care.pickup_guardian_id ? { pickup_guardian_id: null, ...who } : who;
}

/** 서버가 돌려준 값이 보낸 값과 같은가. 다르면 고쳤다고 말하지 않는다 */
export function careSaved(sent: Patch, saved?: Partial<CareView> | null) {
  if (!saved) return false;
  return (Object.keys(sent) as (keyof Patch)[]).every((k) => {
    const got = saved[k] ?? null, want = sent[k] ?? null;
    return k === "pickup_time" ? got?.slice(0, 5) === want?.slice(0, 5) : got === want;
  });
}
