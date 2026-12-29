import { careDone, careLineText, careStatusText, itemLabel, type NoteItem } from "@/domain/notes";

/** 알림장의 투약·하원 줄. '보호자 요청' 제목 하나 아래에 모으고, 줄마다 서버가 준 지금 상태(request_status)를 붙인다.
 *  보낸 글은 바뀌지 않아도 상태는 볼 때마다 새 값이라, 보낸 뒤 완료해도 보인다. 보호자 화면과 선생님 화면이 같이 쓴다(12/29 성주) */
export function CareLines({ items }: { items: NoteItem[] }) {
  return (
    <ul className="care-lines">
      {items.map((it, i) => {
        const state = careStatusText(it);
        return (
          <li key={it.source.request_id ?? i}>
            <span className="care-k">{itemLabel(it)}</span>
            <span className="care-v">{careLineText(it)}</span>
            {state && <span className={`care-st${careDone(it) ? " done" : ""}`}>{state}</span>}
          </li>
        );
      })}
    </ul>
  );
}
