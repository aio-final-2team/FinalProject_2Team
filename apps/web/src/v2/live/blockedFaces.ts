/**
 * 보내기에서 서버가 막은 얼굴(409 details.faces, core/class_photos.check_publish_faces). 자동으로 붙은 이름도
 * 담임이 정해야 보낼 수 있는 때가 있는데, 어느 얼굴인지는 보내 봐야 안다. 얼굴 확인 화면에서 정할 때까지
 * 반·날짜별로 이 창에 적어 두어, 새로고침하거나 나갔다 와도 이어서 정한다. 번호만 두고 이름은 두지 않는다.
 */
export type BlockedFace = { photo_id: string; face_id: string };
const key = (cls: string, date: string) => `yuchion.blocked-faces.${cls}.${date}`;

export function blockedFaces(cls: string, date: string): BlockedFace[] {
  try {
    const saved: unknown = JSON.parse(sessionStorage.getItem(key(cls, date)) ?? "[]");
    return Array.isArray(saved) ? saved.filter((f) => typeof f?.photo_id === "string" && typeof f?.face_id === "string") : [];
  } catch { return []; }
}
const save = (cls: string, date: string, faces: BlockedFace[]) => {
  try { if (faces.length) sessionStorage.setItem(key(cls, date), JSON.stringify(faces)); else sessionStorage.removeItem(key(cls, date)); } catch { /* 저장이 막힌 창이면 다시 보낼 때 서버가 또 알려 준다 */ }
};
export function addBlocked(cls: string, date: string, faces: BlockedFace[]) {
  const all = [...blockedFaces(cls, date).filter((x) => !faces.some((f) => f.face_id === x.face_id)), ...faces.map(({ photo_id, face_id }) => ({ photo_id, face_id }))];
  save(cls, date, all);
  return all;
}
export const settleBlocked = (cls: string, date: string, faceId: string) => save(cls, date, blockedFaces(cls, date).filter((f) => f.face_id !== faceId));
