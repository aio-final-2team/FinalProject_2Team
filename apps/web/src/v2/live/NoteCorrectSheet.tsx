import { useState } from "react";
import { useCorrectNote } from "@/api/notes";
import { useToast } from "@/components/Toast";
import { receivedLabel, type DailyNote, type NoteItem } from "@/domain/notes";
import { correctionMessage } from "@/features/notes/correctionError";
import { Fail } from "./OnState";
import { Sheet } from "./ThreadActions";

/** 새로 적은 글에 든 같은 반 다른 아이 이름. 성을 뺀 이름으로 적어도 찾고, 이 아이 이름에 든 글자와 처음부터 있던 이름은 세지 않는다 */
export function newNames(before: string[], after: string[], child: string, others: string[]) {
  const given = (n: string) => (n.length > 2 && !/\s/.test(n) ? n.slice(1) : n);
  const has = (text: string, n: string) => text.replaceAll(child, "").replaceAll(given(child), "").includes(given(n));
  const added = after.filter((v, i) => v !== before[i]).join("\n");
  return [...new Set(others)].filter((n) => n && given(n) !== given(child) && has(added, n) && !has(before.join("\n"), n));
}

/** 보낸 알림장 한 장 정정(API 52, v2). 고친 내용 전체와 사유를 보내고, 보호자에게 정정 알림이 간다.
 *  항목 이름은 바로 뒤에 보이는 알림장과 같은 말(receivedLabel)을 쓴다 */
export function NoteCorrectSheet({ note, child, others = [], onClose, cid, date }: { note: DailyNote; child: string; others?: string[]; onClose: () => void; cid?: string; date: string }) {
  const correct = useCorrectNote(cid, date);
  const toast = useToast();
  const [base] = useState(note); /* 뒤에서 목록이 새로 와도 쓰던 글과 판 번호가 어긋나지 않게 연 때의 것을 쓴다 */
  const [items, setItems] = useState<NoteItem[]>(base.content.items);
  const [reason, setReason] = useState("");
  const [err, setErr] = useState("");
  const [asked, setAsked] = useState(""); /* 다른 아이 이름을 알리고 한 번 더 누르기를 기다리는 글 */
  const changed = items.some((it, i) => it.value !== base.content.items[i]?.value);
  const ready = changed && !!reason.trim();
  const names = newNames(base.content.items.map((it) => it.value), items.map((it) => it.value), child, others);
  const text = JSON.stringify(items.map((it) => it.value));
  const asking = names.length > 0 && asked === text;
  const submit = () => {
    if (!ready || correct.isPending) return;
    if (names.length && !asking) { setAsked(text); return; }
    setErr("");
    correct.mutate({ id: base.id, version: base.version ?? 1, items, reason_text: reason.trim() }, {
      onSuccess: () => { onClose(); toast({ kind: "ok", title: "정정했어요", sub: "보호자에게 정정 알림이 가요" }); },
      onError: (e) => {
        const m = correctionMessage(e);
        if (m.close) { onClose(); toast({ kind: "error", title: m.title, sub: m.sub }); }
        else setErr(`${m.title}. ${m.sub}.`);
      },
    });
  };
  return (
    <Sheet label="보낸 알림장 정정" onClose={onClose} dirty={changed || !!reason.trim()}>
      <div>
        <p className="hl" style={{ fontSize: 19 }}>보낸 알림장 정정</p>
        <p className="fn" style={{ marginTop: 4 }}>잘못된 내용을 고치면 보호자 화면이 바뀌고 정정 알림이 가요.</p>
      </div>
      {items.map((it, i) => (
        <label key={`${it.key}-${i}`} className="nc-f">
          <span>{receivedLabel(it, child)}</span>
          <textarea className="rfree" rows={Math.max(1, it.value.split("\n").length)} value={it.value}
            onChange={(e) => setItems((xs) => xs.map((x, j) => (j === i ? { ...x, value: e.target.value } : x)))} />
        </label>
      ))}
      <label className="nc-f nc-why">
        <span>정정 사유 <small>교직원만 볼 수 있어요</small></span>
        <input className="rfree" value={reason} maxLength={500} onChange={(e) => setReason(e.target.value)} placeholder="예: 활동 기록 오기" />
      </label>
      {asking && <Fail>{`${names.join(", ")} 이름이 들어 있어요. 이 알림장은 ${child} 보호자에게 가요. 맞으면 한 번 더 눌러 주세요.`}</Fail>}
      <button type="button" className={`b1${ready ? "" : " off"}`} style={{ flex: "none" }} disabled={!ready || correct.isPending} onClick={submit}>
        {correct.isPending ? "정정하는 중" : asking ? "그대로 정정하기" : "정정하기"}
      </button>
      {err && <Fail>{err}</Fail>}
    </Sheet>
  );
}
