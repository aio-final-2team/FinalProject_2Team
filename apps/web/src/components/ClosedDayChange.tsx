/** 쉬는 날은 원 전체에 반영되므로 저장 전에 영향을 확인해요. */
export function ClosedDayChange({ closed, busy, onConfirm, onCancel }: { closed: boolean; busy: boolean; onConfirm: () => void; onCancel: () => void }) {
  return <div role="group" aria-label="쉬는 날 변경 확인" className="grid gap-2">
    <p>모든 반의 상담 후보·버스·알림장 다음 등원일에 반영돼요.</p>
    <p>{closed ? "이 기간을 원이 쉬는 날로 바꿀까요?" : "일정은 두고 쉬는 날만 해제할까요? 주말·공휴일·다른 휴원은 그대로예요."}</p>
    <button type="button" className="btn" disabled={busy} onClick={onConfirm}>{closed ? "쉬는 날로 바꾸기" : "쉬는 날 해제하기"}</button>
    <button type="button" className="btn gray" disabled={busy} onClick={onCancel}>취소</button>
  </div>;
}
