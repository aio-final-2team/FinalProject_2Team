import { directionName, guideBin } from "./capture";

/** 얼굴 등록이 실패한 이유(서버 응답의 reason). 이유를 모르는 옛 응답이면 없다 */
export type FailureReason = "few" | "directions" | "mismatch" | "error";
/** 모자란 방향. 오른쪽·위·왼쪽·아래는 화면 게이지의 네 방향 묶음(별이 그려지는 쪽)이고 front는 정면이다 */
export type Missing = "front" | "right" | "up" | "left" | "down";

/** 방향 묶음마다 대표 칸(게이지 12칸 중 가운데). 이름과 별 위치는 capture.ts 정의를 그대로 쓴다 */
const BIN: Record<Exclude<Missing, "front">, number> = { right: 0, up: 3, left: 6, down: 9 };
const ro = (name: string) => (name.endsWith("쪽") ? "으로" : "로");

const key = (childId: string) => `yuchion.face-camera.${childId}`;
type Store = Pick<Storage, "getItem" | "setItem">;
/** 마지막에 쓴 카메라를 아이별로 폰에 적어 둔다. 화면을 다시 열어도 위·아래 안내가 맞도록 */
export const saveCamera = (childId: string, rear: boolean, store: Store = localStorage) => {
  try { store.setItem(key(childId), rear ? "rear" : "front"); } catch { /* 저장이 막혀도 안내만 덜 구체적일 뿐이다 */ }
};
/** 적어 둔 카메라. 없거나 읽지 못하면 null(뒤 카메라: true, 앞 카메라: false) */
export const readCamera = (childId: string, store: Store = localStorage): boolean | null => {
  try {
    const value = store.getItem(key(childId));
    return value === "rear" ? true : value === "front" ? false : null;
  } catch { return null; }
};

/** 카메라를 모르면 위·아래는 한쪽으로 단정하지 않고, 고개를 돌리라는지 폰을 옮기라는지도 말하지 않는다 */
function unsureLine(missing: Missing[]) {
  const names = [...new Set(missing.slice(0, 2).map((m) => (m === "front" ? "정면" : m === "up" || m === "down" ? "위아래" : directionName(BIN[m]))))];
  if (names.length === 1 && names[0] === "정면") return "정면 얼굴이 모자라요. 아이 얼굴이 정면으로 보이게 하고 다시 찍어 주세요";
  if (names.length === 1 && names[0] === "위아래") return "위쪽이나 아래쪽 얼굴이 모자라요. 위아래로 더 크게 움직여서 다시 찍어 주세요";
  if (names.length === 1) return `${names[0]} 방향 얼굴이 모자라요. 별을 따라 ${names[0]}으로 더 크게 움직여서 다시 찍어 주세요`;
  return `${names.join("·")} 방향 얼굴이 모자라요. 별을 따라 그쪽으로 더 크게 움직여서 다시 찍어 주세요`;
}

/** 앞 카메라(거울)는 고개를 돌리고, 뒤 카메라는 폰을 옮긴다. 뒤 카메라는 위·아래가 서로 바뀐다(capture.ts guideBin) */
function missingLine(missing: Missing[], rear: boolean) {
  const names = missing.slice(0, 2).map((m) => (m === "front" ? "정면" : directionName(guideBin(BIN[m], rear))));
  if (names.length === 2) return `${names[0]}·${names[1]} 방향 얼굴이 모자라요. 별을 따라 ${rear ? "폰을" : "고개를"} 그쪽으로 ${rear ? "옮겨서" : "돌려서"} 다시 찍어 주세요`;
  const [name] = names;
  if (name === "정면") return `정면 얼굴이 모자라요. ${rear ? "아이 얼굴이 정면으로 보이게 폰을 들고" : "화면을 똑바로 보고"} 다시 찍어 주세요`;
  if (rear) return `${name} 방향 얼굴이 모자라요. 폰을 ${name}${ro(name)} 옮겨서 다시 찍어 주세요`;
  if (name === "위") return "위를 본 얼굴이 모자라요. 고개를 위로 들어서 다시 찍어 주세요";
  if (name === "아래") return "아래를 본 얼굴이 모자라요. 고개를 아래로 숙여서 다시 찍어 주세요";
  return `${name}으로 돌린 얼굴이 모자라요. 고개를 ${name}으로 돌려서 다시 찍어 주세요`;
}

/** 보호자가 바로 할 수 있는 행동으로 안내한다. 아이를 의심하는 말은 쓰지 않는다 */
export function failureLine(reason: FailureReason | undefined, used: number, total: number, missing?: Missing[], rear: boolean | null = null) {
  switch (reason) {
    case "few": return `${total ? `${total}장 중 ${used}장만 ` : ""}얼굴이 또렷하게 찍혔어요. 밝은 곳에서 아이 얼굴이 크게 나오게 다시 찍어 주세요`;
    case "directions": return missing?.length ? (rear === null ? unsureLine(missing) : missingLine(missing, rear)) : "여러 방향의 얼굴이 고르게 모이지 않았어요. 별을 따라 천천히, 더 크게 돌려서 다시 찍어 주세요";
    case "mismatch": return "등록해 둔 얼굴과 달라 보여요. 아이 얼굴만 나오게 다시 찍어 주세요";
    case "error": return "등록을 마치지 못했어요. 잠시 뒤 다시 시도해 주세요";
    default: return "얼굴이 잘 안 보인 사진이 많아요. 밝은 곳에서 다시 찍어 주세요";
  }
}

export function cameraFailure(error: unknown) {
  const denied = error instanceof DOMException && error.name === "NotAllowedError";
  return { denied, message: denied ? "카메라를 허용해야 등록할 수 있어요" : "카메라를 확인하고 다시 시작해 주세요" };
}
