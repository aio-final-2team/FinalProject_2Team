/* 한 글에 부탁한 약이 둘 이상일 때의 확인 카드. 약마다 요청을 하나씩 전한다. 선생님은 약 하나를 먹이고 완료를 한 번 누르므로, 한 요청에 담으면 나머지 약이 끝난 일로 보인다(12/30). */
import { useState } from "react";
import type { CareInput } from "@/api/requests";

export type Med = Pick<CareInput, "medication_name" | "medication_dose" | "medication_time">;
type Field = { key: string; label: string; ph: string };
const KEYS = ["medication_name", "medication_dose", "medication_time"] as const;

/** 접수에 보낼 약. 빈칸은 빼고, 모두 빈 약은 null */
export function medOf(m: Med): Med | null {
  const kept = Object.fromEntries(KEYS.flatMap((k) => (m[k]?.trim() ? [[k, m[k]!.trim()]] : []))) as Med;
  return Object.keys(kept).length ? kept : null;
}

/** 약 하나가 한 줄. 고칠 때만 칸을 편다 */
export function Meds({ meds, fields, days, onChange }: { meds: Med[]; fields: Field[]; days: number; onChange: (meds: Med[]) => void }) {
  const [open, setOpen] = useState<number | null>(null);
  return (
    <>
      <p style={{ margin: 0 }}>약 {meds.length}개를 따로 전해요</p>
      {days > 1 && <p className="small" style={{ margin: "4px 0 0" }}>{days}일 동안 날마다 {meds.length}개씩, 모두 {meds.length * days}번 전해요.</p>}
      <ul style={{ listStyle: "none", margin: "6px 0 0", padding: 0 }}>
        {meds.map((m, i) => {
          const name = m.medication_name?.trim() || `${i + 1}번째 약`;
          const blank = fields.filter((f) => !m[f.key as keyof Med]?.trim());
          return (
            <li key={i} aria-label={name} style={{ borderTop: "1px solid var(--line)", padding: "8px 0" }}>
              <b style={{ display: "block", overflowWrap: "anywhere" }}>{fields.map((f) => m[f.key as keyof Med]?.trim()).filter(Boolean).join(" · ")}</b>
              {blank.length > 0 && <p className="small" style={{ margin: "2px 0 0" }}>{blank.map((f) => f.label).join(", ")} 칸이 비어 있어요</p>}
              {open === i && fields.map((f) => (
                <label key={f.key} className="small" style={{ display: "block", marginTop: 8 }}>{f.label}
                  <input value={m[f.key as keyof Med] ?? ""} placeholder={f.ph} maxLength={100} aria-label={`${i + 1}번째 약 ${f.label}`}
                    onChange={(e) => onChange(meds.map((x, n) => (n === i ? { ...x, [f.key]: e.target.value } : x)))}
                    style={{ display: "block", width: "100%", minHeight: 36, font: "inherit", fontSize: 15, fontWeight: 600, border: 0, borderBottom: "1px solid var(--line)", background: "transparent", color: "var(--ink)", padding: "2px 0" }} />
                </label>
              ))}
              <span style={{ display: "flex", gap: 16, marginTop: 4 }}>
                <button type="button" className="lnk" aria-label={`${name} ${open === i ? "접기" : "고치기"}`} aria-expanded={open === i} onClick={() => setOpen(open === i ? null : i)}>{open === i ? "접기" : "고치기"}</button>
                <button type="button" className="lnk" aria-label={`${name} 빼기`} onClick={() => { setOpen(null); onChange(meds.filter((_, n) => n !== i)); }}>빼기</button>
              </span>
            </li>
          );
        })}
      </ul>
    </>
  );
}
