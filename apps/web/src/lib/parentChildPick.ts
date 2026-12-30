/** 학부모가 고른 아이. 로그아웃하거나 다른 사람으로 들어가면 지운다 */
export const PARENT_CHILD_PICK_KEY = "yuchion.p2.child";
/* 고른 아이는 한 곳에 두고 같이 본다(12/25). 화면 조각마다 따로 기억하면 홈에서 아이를 바꿔도 하원·투약 칸은 앞 아이 것으로 남는다 */
let pickedMem: string | null = null; /* 저장소를 못 쓰는 브라우저 */
const pickSubs = new Set<() => void>();

export const readPick = () => {
  try { return sessionStorage.getItem(PARENT_CHILD_PICK_KEY); } catch { return pickedMem; }
};
export const savePick = (id: string) => {
  pickedMem = id;
  try { sessionStorage.setItem(PARENT_CHILD_PICK_KEY, id); } catch { /* 무시 */ }
  pickSubs.forEach((f) => f());
};
export const clearPick = () => {
  pickedMem = null;
  try { sessionStorage.removeItem(PARENT_CHILD_PICK_KEY); } catch { /* 무시 */ }
  pickSubs.forEach((f) => f());
};
export const subPick = (f: () => void) => {
  pickSubs.add(f);
  return () => { pickSubs.delete(f); };
};
