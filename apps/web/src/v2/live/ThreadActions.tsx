import { useSheetDrag } from "./useSheetDrag";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Fail, LoadFailLine } from "./OnState";
import { mdDow, mdText } from "./when";
import { createPortal } from "react-dom";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError, api } from "@/api/client";
import { directorSpoke } from "@/api/cards";
import { useClosedDays } from "@/api/staff";
import { useSheetBack } from "@/components/useSheetBack";
import { addDays, HOLD_RANGE, holdDays, ymd } from "./holdDays";

/**
 * 받은함 글 화면(v2)의 상태별 행동(12/23 성주 결정, 결정 페이지 MghVb1Zmw2ZAZ6ydZp7DQs).
 * - 덜 쓰는 행동(보류·거절·원장님께 보고, 상담이면 시간 거절·상담 거절)은 오른쪽 위 ⋯ 메뉴.
 * - 이유는 아래 시트에서 한 줄 라디오 목록으로 고른다(날짜만 세 칸). 닫기 버튼 이름은 "닫기"(상담 취소와 헷갈림 방지).
 * - 서버 계약: POST /cards/{id}/decisions (hold: reason_text+hold_until, dismiss·reject: reason_code(+reason_text), complete: 보호자 미확인이면 reason_text),
 *   POST /cards/{id}/reclassify (normal: reason, urgent: risk_category 필수).
 */

export type SheetKind = "escalate" | "dismiss" | "consult_dismiss" | "reject_time" | "hold" | "urgent" | "complete";
type Choice = { label: string; code?: string };

/** 보호자에게 가는 이유(문의 거절·상담 거절)는 보호자가 읽는 문장으로 쓴다 */
const DISMISS: Choice[] = [
  { label: "개인정보라 알려 드릴 수 없어요", code: "privacy" },
  { label: "유치원에서 답하기 어려운 내용이에요", code: "policy" },
  { label: "같은 내용을 이미 안내했어요" },
];
const CONSULT_DISMISS: Choice[] = [{ label: "전화로 먼저 이야기 나눌게요" }, { label: "최근에 같은 내용으로 상담했어요" }];
const REJECT_TIME: Choice[] = [{ label: "그 시간에 다른 일정이 있어요", code: "slot_unavailable" }, { label: "상담실을 쓸 수 없어요", code: "room_unavailable" }];
const HOLD: Choice[] = [{ label: "원장님 확인이 필요해요" }, { label: "자료를 찾고 있어요" }, { label: "보호자와 통화할 예정이에요" }];
const URGENT: Choice[] = [
  { label: "아이 안전", code: "child_safety" },
  { label: "교직원을 향한 위협", code: "staff_attack" },
  { label: "법적·외부 기관 문제", code: "legal_external" },
  { label: "개인정보 유출", code: "privacy_leak" },
];

const SHEET: Record<SheetKind, { title: string; sub: string; choices: Choice[]; ok: string; danger?: boolean; free?: boolean }> = {
  escalate: { title: "원장님께 보고", sub: "보호자에게는 보이지 않아요.", choices: [], ok: "보고하기", free: true },
  dismiss: { title: "이 문의를 거절할까요?", sub: "고른 이유가 보호자에게 함께 가요.", choices: DISMISS, ok: "거절하기", danger: true, free: true },
  consult_dismiss: { title: "이 상담을 받지 않을까요?", sub: "고른 이유가 보호자에게 함께 가요. 상담은 여기서 끝나요.", choices: CONSULT_DISMISS, ok: "상담 거절하기", danger: true, free: true },
  reject_time: { title: "이 시간은 어려울까요?", sub: "스케줄 에이전트가 다른 시간을 다시 골라 보호자에게 보내요.", choices: REJECT_TIME, ok: "다른 시간 받기", free: true },
  hold: { title: "잠시 미뤄 둘까요?", sub: "보호자에게는 다시 볼 날만 보여요. 이유는 선생님만 봐요.", choices: HOLD, ok: "보류하기", free: true },
  urgent: { title: "어떤 긴급인가요?", sub: "긴급으로 정하면 받은함 맨 위로 올라가고 원장님도 함께 봐요.", choices: URGENT, ok: "긴급으로 정하기", danger: true },
  complete: { title: "이 글을 마무리할까요?", sub: "보호자가 아직 답을 읽지 않았어요. 마무리하는 이유를 한 줄 남겨 주세요.", choices: [], ok: "처리 완료", free: true },
};

export const dayText = (iso: string) => mdDow(`${iso.slice(0, 10)}T00:00:00+09:00`);

/** 화면 맨 아래 시트(v2 .scrim + .sheet) */
export function Sheet({ label, onClose, dirty, children }: { label: string; onClose: () => void; dirty?: boolean; children: ReactNode }) {
  const sc = useSheetDrag(onClose, dirty);
  useSheetBack(true, () => { void sc.close(); }, true); /* 뒤로 가기도 쓰던 글 확인을 거친다 */
  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") void sc.close(); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [sc.close]);
  /* 12/24 QA: 창이 올라오는 동안(.44s) 누르면 단추 대신 뒤 배경이 눌려 창이 닫혔다. 다 올라온 뒤부터 누름을 받는다 */
  const [ready, setReady] = useState(false);
  useEffect(() => { const t = window.setTimeout(() => setReady(true), 460); return () => window.clearTimeout(t); }, []);
  return createPortal(
    <>
      <div className="scrim" onClick={ready ? () => void sc.close() : undefined} />
      <div className="sheet" role="dialog" aria-modal="true" aria-label={label} style={{ maxHeight: "88%", overflow: "auto" }} onClickCapture={ready ? undefined : (e) => { e.preventDefault(); e.stopPropagation(); }}>
        {sc.grab}
        {children}
      </div>
    </>,
    document.querySelector(".v2.v2-in > .scr") ?? document.body,
  );
}

export type ActionBody = { kind: SheetKind; code?: string; text: string; until?: string };

export function ReasonSheet({ kind, onClose, onSubmit }: { kind: SheetKind; onClose: () => void; onSubmit: (b: ActionBody) => Promise<void> }) {
  const s = SHEET[kind];
  const [pick, setPick] = useState<number | "free" | null>(["complete", "escalate"].includes(kind) ? "free" : null);
  const [free, setFree] = useState("");
  const closed = useClosedDays(ymd(new Date()), ymd(addDays(new Date(), HOLD_RANGE)), kind === "hold");
  const days = closed.data ? holdDays(closed.data) : []; /* 쉬는 날을 읽기 전에는 날짜를 고르게 하지 않는다 */
  const [day, setDay] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const qc = useQueryClient();
  const freeRef = useRef<HTMLTextAreaElement>(null);
  useEffect(() => { if (pick === "free" && kind !== "complete") freeRef.current?.focus(); }, [pick, kind]);
  const text = pick === "free" ? free.trim() : pick === null ? "" : s.choices[pick].label;
  const ready = (kind === "escalate" || !!text) && (kind !== "hold" || days.some((x) => x.value === day));
  const go = async () => {
    if (!ready || busy) return;
    setBusy(true); setErr("");
    try {
      await onSubmit({ kind, code: pick === "free" || pick === null ? undefined : s.choices[pick].code, text, until: day });
    } catch (e) {
      /* 409면 최신 글을 새로 불러온다. 목록·글은 30초 동안 옛 판 번호를 쓰므로 닫고 다시 열기만 해서는 계속 막힌다 */
      if (e instanceof ApiError && e.status === 409) {
        void qc.invalidateQueries();
        setErr(directorSpoke(e) ?? (e.code === "CARD_VERSION_CONFLICT" ? "그 사이 글이 바뀌어서 새로 불러왔어요. 닫고 내용을 본 뒤 다시 눌러 주세요." : `${e.message} 최신 내용을 새로 불러왔어요.`));
      } else setErr(e instanceof ApiError && e.message ? e.message : "처리하지 못했어요. 다시 눌러 주세요.");
      setBusy(false);
    }
  };
  return (
    <Sheet label={s.title} onClose={onClose} dirty={!!free.trim()}>
      <div>
        <p className="hl" style={{ fontSize: 19 }}>{s.title}</p>
        <p className="fn" style={{ marginTop: 4 }}>{s.sub}</p>
      </div>
      {kind === "hold" && <p className="cap" style={{ fontWeight: 700 }}>이유</p>}
      {s.choices.length > 0 && (
        <div className="rchoices" role="radiogroup" aria-label="이유">
          {s.choices.map((c, i) => (
            <button key={c.label} type="button" role="radio" aria-checked={pick === i} className={`ropt${pick === i ? " on" : ""}`} onClick={() => setPick(i)}>
              <i aria-hidden="true" />{c.label}
            </button>
          ))}
          {s.free && (
            <button type="button" role="radio" aria-checked={pick === "free"} className={`ropt${pick === "free" ? " on" : ""}`} onClick={() => setPick("free")}>
              <i aria-hidden="true" />직접 쓰기
            </button>
          )}
        </div>
      )}
      {pick === "free" && (
        <textarea ref={freeRef} className="rfree" rows={2} maxLength={kind === "escalate" ? 500 : 300} value={free} onChange={(e) => setFree(e.target.value)}
          placeholder={kind === "escalate" ? "원장님께 물을 말 (선택)" : kind === "complete" ? "예: 전화로 이야기 나누고 마무리했어요" : "이유를 한 줄로 적어 주세요"} aria-label={kind === "escalate" ? "원장님께 물을 말" : "이유 직접 쓰기"} />
      )}
      {kind === "hold" && (
        <>
          <p className="cap" style={{ fontWeight: 700 }}>다시 볼 날</p>
          <div className="rdays" role="radiogroup" aria-label="다시 볼 날">
            {days.map((x) => (
              <button key={x.label} type="button" role="radio" aria-checked={day === x.value} className={day === x.value ? "on" : ""} onClick={() => setDay(x.value)}>
                {x.label}<small className="num">{mdText(`${x.value}T00:00:00+09:00`)}</small>
              </button>
            ))}
          </div>
          {!days.length && (closed.isError ? (
            <LoadFailLine text="원 쉬는 날을 불러오지 못했어요." onRetry={() => void closed.refetch()} />
          ) : <p className="fn" role="status">{closed.data ? "고를 수 있는 등원일이 없어요. 원 일정의 쉬는 날을 확인해 주세요." : "원 쉬는 날을 확인하고 있어요."}</p>)}
        </>
      )}
      <button type="button" className={`b1${ready ? "" : " off"}`} style={ready && s.danger ? { background: "var(--danger-fill)" } : undefined} disabled={!ready || busy} onClick={go}>
        {busy ? "처리하는 중" : s.ok}
      </button>
      {err && <Fail>{err}</Fail>}
      <button type="button" className="txtbtn" style={{ color: "var(--ink2)", fontSize: 15 }} onClick={onClose}>닫기</button>
    </Sheet>
  );
}

/** 서버로 보내는 본문. 이유 코드가 없는 이유는 other + 문장 그대로 */
export function submitAction(cardId: string, version: number, b: ActionBody) {
  const post = (path: string, body: object) => api(`/api/v1/cards/${cardId}/${path}`, { method: "POST", body: JSON.stringify({ version, ...body }) });
  if (b.kind === "escalate") return post("decisions", { decision: "escalate", ...(b.text ? { reason_text: b.text } : {}) });
  if (b.kind === "urgent") return post("reclassify", { risk_level: "urgent", risk_category: b.code, reason: b.text });
  if (b.kind === "hold") return post("decisions", { decision: "hold", reason_text: b.text, hold_until: b.until });
  if (b.kind === "complete") return post("decisions", { decision: "complete", reason_text: b.text });
  if (b.kind === "reject_time") return post("decisions", { decision: "reject", reason_code: b.code ?? "other", reason_text: b.text });
  return post("decisions", { decision: "dismiss", reason_code: b.code ?? "other", reason_text: b.text });
}

/** 오른쪽 위 ⋯ 메뉴 */
export function MoreMenu({ items }: { items: { label: string; sub?: string; danger?: boolean; disabled?: boolean; onClick: () => void }[] }) {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const off = (e: PointerEvent) => { if (!ref.current?.contains(e.target as Node)) setOpen(false); };
    const esc = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    document.addEventListener("pointerdown", off); window.addEventListener("keydown", esc);
    return () => { document.removeEventListener("pointerdown", off); window.removeEventListener("keydown", esc); };
  }, [open]);
  useSheetBack(open, () => setOpen(false)); /* 휴대폰 뒤로 가기는 글을 나가지 않고 이 메뉴만 닫는다 */
  /* 메뉴가 쌓아 둔 기록 칸을 되돌린 다음에 항목을 실행한다. 바로 실행하면 항목이 여는 시트의 기록 칸과 겹쳐 시트가 곧바로 닫힌다 */
  const pick = (run: () => void) => {
    let done = false;
    const go = () => { if (done) return; done = true; window.removeEventListener("popstate", go); window.clearTimeout(t); run(); };
    const t = window.setTimeout(go, 400);
    window.addEventListener("popstate", go);
    setOpen(false);
  };
  if (!items.length) return null;
  return (
    <div ref={ref} style={{ position: "relative", flex: "none" }}>
      <button type="button" className={`kebab${open ? " on" : ""}`} aria-label="더 보기" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        <svg width="20" height="20" viewBox="0 0 20 20" aria-hidden="true"><circle cx="4" cy="10" r="1.8" fill="currentColor" /><circle cx="10" cy="10" r="1.8" fill="currentColor" /><circle cx="16" cy="10" r="1.8" fill="currentColor" /></svg>
      </button>
      {open && (
        <div className="mmenu" role="menu">
          {items.map((it) => (
            <button key={it.label} type="button" role="menuitem" disabled={it.disabled} className={it.danger ? "d" : ""} onClick={() => pick(it.onClick)}>
              {it.label}{it.sub && <small>{it.sub}</small>}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
