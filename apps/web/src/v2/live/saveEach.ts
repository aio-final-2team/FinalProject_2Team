/**
 * 여러 아이에게 같은 기록을 하나씩 저장한다(API가 child_id 하나만 받음).
 * 한 아이가 실패해도 나머지는 계속 저장하고, 저장된 아이와 못 한 아이를 나눠 돌려준다.
 */
export async function saveEach(ids: string[], post: (id: string) => Promise<unknown>) {
  const done: string[] = [];
  const failed: string[] = [];
  for (const id of ids) {
    try {
      await post(id);
      done.push(id);
    } catch {
      failed.push(id);
    }
  }
  return { done, failed };
}

/** 일부만 저장됐을 때 안내 한 줄. 다 저장됐으면 null */
export function partialLine(total: number, missed: string[]) {
  if (!missed.length) return null;
  const who = missed.length > 2 ? `${missed.slice(0, 2).join(", ")} 외 ${missed.length - 2}명` : missed.join(", ");
  return `${total ? `${total}명은 저장했어요. ` : ""}저장하지 못한 아이: ${who}. 쓴 글은 그대로 있어요. 다시 누르면 못 한 아이만 저장해요.`;
}
