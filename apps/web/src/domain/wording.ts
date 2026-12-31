/** 고정 상태의 표시 용어에만 써요. 알림 제목과 본문에는 적용하지 않아요. */
export const term = <T extends string | null | undefined>(s: T): T =>
  s === "반려" ? "거절" as T : s;

/** 같은 글이 이미 보일 때만 한 번 접어요. 제목 뒤에 붙은 취소나 정정은 남겨요. */
export const showText = (value?: string, ...shown: (string | undefined)[]) => !!value && !shown.includes(value);

/** 받침이 있으면 '으로', 없거나 ㄹ이면 '로'. 끝의 괄호는 빼고 본다 */
export const ro = (w: string) => { const s = w.replace(/\s*\([^)]*\)$/, ""); const c = s.charCodeAt(s.length - 1) - 0xac00; return c >= 0 && c % 28 !== 0 && c % 28 !== 8 ? "으로" : "로"; };

type PickupWho = { pickup_recheck?: boolean; pickup_name?: string | null; pickup_relation?: string | null };
/** 등록된 보호자가 아닌 하원 요청에서 선생님께 보이는 말. 이름을 안 적은 것과 모르는 분이 오는 것을 나눠 말한다 */
export const pickupCheck = ({ pickup_name, pickup_relation, pickup_recheck }: PickupWho) =>
  pickup_recheck ? "요청한 뒤에 이 분의 등록이 바뀌었어요. 보호자나 오신 분께 직접 확인하고, 확인한 방법을 골라 주세요." :
  pickup_name?.trim() ? "등록되지 않은 분이 데리러 와요. 보호자께 먼저 확인해 주세요."
    : pickup_relation?.trim() ? "데리러 오는 분의 이름이 적혀 있지 않아요. 보호자께 확인해 주세요."
      : "데리러 오는 분이 적혀 있지 않아요. 보호자께 확인해 주세요.";
/** 목록 한 줄에 붙는 짧은 말 */
export const pickupCheckShort = ({ pickup_name, pickup_relation, pickup_recheck }: PickupWho) =>
  pickup_recheck ? "등록 변경 · 재확인 필요" :
  pickup_name?.trim() ? "등록 안 된 분" : pickup_relation?.trim() ? "오는 분 이름 없음" : "오는 분 안 적힘";

type BusPickup = { type?: string; pickup_method?: string | null; bus_assigned?: boolean | null; bus_unconfirmed?: boolean };
export const isBusPickup = (c: BusPickup) => (!c.type || c.type === "pickup") && c.pickup_method === "bus";
export const isUnassignedBusPickup = (c: BusPickup) => isBusPickup(c) && c.bus_assigned === false;
export const BUS_UNASSIGNED_WARN = "하원 통학버스 배정이 없는 아이예요. 보호자께 정류장과 탑승 가능 여부를 먼저 확인해 주세요.";
export const BUS_UNASSIGNED_SHORT = "하원 버스 미배정";
export const BUS_UNASSIGNED_CHECK = "하원 버스 미배정 아이의 탑승·정류장을 확인했어요";

export const needsBusCheck = (c: BusPickup) => isBusPickup(c) && (c.bus_assigned === false || !!c.bus_unconfirmed);
export const busCheckWarning = (c: BusPickup) => c.bus_assigned === false ? BUS_UNASSIGNED_WARN : "하원 방법을 글에서 읽었거나 사람 정보와 섞여 있어요. 보호자에게 통학버스 하원이 맞는지 확인해 주세요.";
export const busCheckLabel = (c: BusPickup) => c.bus_assigned === false ? BUS_UNASSIGNED_CHECK : "보호자에게 통학버스 하원이 맞는지 확인했어요";
export const busCheckShort = (c: BusPickup) => c.bus_assigned === false ? BUS_UNASSIGNED_SHORT : "하원 방법 확인 필요";
