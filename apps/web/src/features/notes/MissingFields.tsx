import { useId, useState } from "react";
import { Link } from "react-router";
import { useChildren, useNotePage } from "@/api/notes";
import { useSession } from "@/app/session";
import { todayKST, type MissingField } from "@/domain/notes";
import { Icon } from "@/components/Icon";

const LABEL: Record<MissingField, string> = {
  activity: "활동", observation: "관찰", care: "돌봄 요청", photo: "사진", previous_record: "이전 확정 기록",
};

export function MissingHint({ fields, consultation = false }: { fields?: MissingField[]; consultation?: boolean }) {
  const labels = fields?.filter((code) => Object.hasOwn(LABEL, code))
    .map((code) => consultation && code === "observation" ? "오늘 관찰" : LABEL[code]);
  if (!labels?.length) return null;
  return <p className="text-callout text-ink2 text-pretty">이 아이는 {labels.join("·")}이 비어 있어요.</p>;
}

/** 일반 초안은 검토함 카드에 없어도 오늘 알림장과 같은 자료로 본다. */
export function MissingNotes() {
  const { user } = useSession();
  const room = user?.role === "teacher" ? user.classroom_ids[0] : undefined;
  const page = useNotePage(room, todayKST());
  const [open, setOpen] = useState(false);
  const id = useId();
  const missing = !page.isError && room ? page.data?.missing_fields : undefined;
  const children = useChildren(open && missing ? room : undefined);
  if (!missing) return null;
  const rows = Object.entries(missing).filter(([, fields]) => fields.length);
  if (!rows.length) return null;
  const names = new Map(children.data?.map((c) => [c.id, c.display_name]));
  const notes = new Map(page.data?.items.map((n) => [n.child_id, n.id]));
  return (
    <section aria-label="알림장 빈 칸" className="mt-4 rounded-2xl bg-card px-4 py-1 shadow-card">
      <button type="button" aria-controls={id} aria-expanded={open} onClick={() => setOpen(!open)}
        className="flex min-h-11 w-full items-center gap-2 text-callout font-semibold text-accent-ink">
        오늘 알림장 · 빠진 칸 {open ? "접기" : "보기"} ({rows.length}명)
        <Icon name="chevR" className={`ml-auto size-4 ${open ? "rotate-90" : ""}`} />
      </button>
      <div id={id} hidden={!open}>
        <p className="mb-2 text-footnote text-ink2">마감 자료를 기준으로 보여 줘요. 빈 칸이 있어도 보낼 수 있어요.</p>
        {children.isError && <p role="alert">아이 이름을 불러오지 못했어요.</p>}
        <ul>
          {rows.map(([child, fields]) => {
            const note = notes.get(child);
            const name = names.get(child);
            return (
              <li key={child} className="border-t border-sep py-3 [overflow-wrap:anywhere]">
                {note ? <Link to={`/teacher/notes/${note}`} className="font-bold text-accent-ink underline">{name ?? "알림장 열기"}</Link>
                  : <b>{name ?? "아이"}</b>}
                <MissingHint fields={fields} />
              </li>
            );
          })}
        </ul>
      </div>
    </section>
  );
}
