
/** 선생님이 확정한 대표 사진을 보낼 때·아이별 확인 때 보여 준다. 확정 전이면 사진 없이 가는 것을 알린다 */
export function ConfirmedPhotos({ cid, date, compact = false }: { cid: string; date: string; compact?: boolean }) {
  void cid; void date;
  return <p className={`rounded-lg bg-g px-3 text-footnote text-ink2 ${compact ? "py-2" : "py-2.5"}`}>알림장 대표 사진은 연결 준비 중이에요. 사진 정리에서 공개한 사진은 우리 아이 사진에서 따로 볼 수 있어요.</p>;
}
