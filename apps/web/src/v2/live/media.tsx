import { useSheetDrag } from "./useSheetDrag";
import { useState } from "react";
import { useQueries, useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useDocuments, type Doc } from "@/api/documents";
import { usePhotoUrl } from "@/api/feed";
import { weekMeals } from "@/api/meals";
import type { MealPhoto } from "@/api/mealPhotos";
import type { ProfilePhoto } from "@/components/ChildAvatar";
import { useSession } from "@/app/session";
import { useSheetBack } from "@/components/useSheetBack";
import { OnState } from "./OnState";

/**
 * v2 화면이 쓰는 사진·식단 연결부. 팀 서버 API 그대로 부른다:
 * 식단표 = 자료(API 29) 본문 표, 급식 참고 사진 = API 76(목록)·77(파일), 아이 사진 = 아이 정보의 profile_photo(API 75).
 * 12/21 목데이터를 지우고 팀 서버 응답을 그대로 쓴다(Docker 빌드가 apps/web 밖 시드 파일을 읽지 못해서).
 */
export function useWeekMenu(from: string, to: string) {
  const docs = useDocuments(true);
  const picked = (docs.data ?? []).filter((d) => d.doc_type === "menu" && d.status === "active" && d.effective_from <= to && (!d.effective_to || d.effective_to >= from));
  const details = useQueries({
    queries: picked.map((d) => ({ queryKey: ["document", d.id], queryFn: () => api<{ document: Doc }>(`/api/v1/documents/${d.id}`).then((r) => r.document), staleTime: 5 * 60_000 })),
  });
  return {
    data: weekMeals(details.flatMap((q) => q.data ? [q.data] : []), from, to),
    isLoading: docs.isLoading || details.some((q) => q.isLoading),
    isError: docs.isError || details.some((q) => q.isError),
    refetch: () => Promise.all([docs.refetch(), ...details.filter((q) => q.isError).map((q) => q.refetch())]),
  };
}

export const useMealPhotos = (from: string, to: string) =>
  useQuery({ queryKey: ["meal-photos", from, to], queryFn: () => api<{ items: MealPhoto[] }>(`/api/v1/meal-photos?from=${from}&to=${to}`).then((r) => r.items), staleTime: 60 * 60_000 });

/** 급식 참고 사진 한 장. 사진이 없거나 못 받으면 빈 칸(회색)으로 둔다 */
export function MealImg({ photo, style, alt, className }: { photo?: MealPhoto; style: React.CSSProperties; alt: string; className?: string }) {
  const q = usePhotoUrl(photo?.file_url ?? "");
  /* 원본 전체가 보이게(12/21): 높이를 안 주면 원래 비율 그대로. 높이를 준 칸(작은 썸네일)만 contain */
  return q.data ? <img src={q.data} alt={alt} className={className} style={{ objectFit: "contain", display: "block", ...style }} /> : <span aria-hidden className={className} style={{ display: "block", background: "var(--tint)", ...style }} />;
}

/** 아이 동그라미(v2 .av 모양). 프로필 사진이 있으면 사진, 없으면 이름 첫 글자 */
export function Face({ name, photo, size = 36 }: { name: string; photo?: ProfilePhoto; size?: number }) {
  const q = usePhotoUrl(photo?.file_url ?? "");
  const box = { width: size, height: size, fontSize: Math.round(size * 0.4) };
  return q.data ? <img src={q.data} alt="" className="av" style={{ ...box, objectFit: "cover", padding: 0 }} /> : <span className="av" style={box}>{name[0]}</span>;
}

/** 보호자가 확인한 돌봄 메모(#768). 새것부터 온다. 예전 서버에는 칸이 없다 */
export type CareNote = { id: number; category?: string | null; content: string; confirmed_at?: string | null };
export type Kid = { id: string; display_name: string; profile_photo?: ProfilePhoto; care_notes?: CareNote[] | null };
/** 반 아이 고르기 격자(얼굴 확인의 '다른 아이'와 사진의 '아이가 있어요'가 같이 쓴다).
    off인 아이는 흐리게 두고 누를 수 없다(사진: 보호자가 얼굴 찾기에 아직 동의하지 않은 아이 — 서버가 422로 막는다) */
export function KidGrid({ kids, on, onPick, disabled, off }: { kids: Kid[]; on: (id: string) => boolean; onPick: (id: string) => void; disabled?: boolean; off?: (id: string) => boolean }) {
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(64px, 1fr))", gap: 10 }}>
      {kids.map((k) => (
        <button key={k.id} type="button" disabled={disabled || off?.(k.id)} aria-pressed={on(k.id)} onClick={() => onPick(k.id)} style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 4, borderRadius: 12, outline: on(k.id) ? "2px solid var(--blue)" : "none", outlineOffset: 4, opacity: off?.(k.id) ? 0.45 : undefined }}>
          <Face name={k.display_name} photo={k.profile_photo} size={44} />
          <span style={{ fontSize: 12, fontWeight: on(k.id) ? 700 : 500 }}>{k.display_name}</span>
        </button>
      ))}
    </div>
  );
}
/** 담임 반 id(세션). 맡은 반이 없는 선생님(보조 교사)은 "" — 반 자료를 부르지 않고 NoClass를 보여 준다.
    12/24 QA: 예전엔 없는 반 번호로 불러 화면마다 다른 오류("불러오지 못했어요"·"담임 반만 볼 수 있어요")가 떴다 */
export const useClassId = () => useSession().user?.classroom_ids?.[0] ?? "";
/** 맡은 반이 없는 선생님에게 반 화면 대신 한 가지로 알린다 */
export function NoClass() {
  return <OnState title="맡은 반이 없어요" sub="원장님이 반을 정하면 우리 반 아이·알림장·사진·케어가 여기에 보여요." />;
}
/** 우리 반 아이 목록(API: 반 아이들). of: 담임 반이 아닌 반을 볼 때 */
export function useKids(enabled = true, of?: string) {
  const own = useClassId(), cls = of ?? own;
  return useQuery({ enabled: enabled && !!cls, queryKey: ["v2-kids", cls], queryFn: () => api<{ items: Kid[] }>(`/api/v1/classrooms/${cls}/children`).then((r) => r.items), staleTime: 5 * 60_000 });
}
/** 아이 id → 사진. 이름이 같은 아이가 있어 이름으로는 찾지 않는다. id가 없거나 우리 반 목록에 없으면 기본 얼굴 */
export function useKidPhotos() {
  const q = useKids();
  return (id?: string | null) => id ? q.data?.find((k) => k.id === id)?.profile_photo : undefined;
}

/** 알레르기 번호 풀이: 식단 안내 자료(MN-ALLERGY)의 "①난류 ②우유 …" 줄을 읽는다 */
export function useAllergyNames() {
  const docs = useDocuments();
  const doc = (docs.data ?? []).find((d) => d.doc_type === "menu" && d.title.includes("알레르기"));
  const q = useQuery({ queryKey: ["document", doc?.id], queryFn: () => api<{ document: Doc }>(`/api/v1/documents/${doc!.id}`).then((r) => r.document), enabled: !!doc, staleTime: 60 * 60_000 });
  const map: Record<string, string> = {};
  for (const c of q.data?.chunks ?? []) for (const m of c.content.matchAll(/([\u2460-\u2473])\s*([^\s\u2460-\u2473,·]+)/g)) map[m[1]] = m[2];
  return map;
}
export const ALLERGY_RE = /[\u2460-\u2473]/g;

/** 오늘(한국 시간)과 이번 주 월~금 */
export function thisWeek() {
  const now = new Date(Date.now() + 9 * 3600_000);
  const today = now.toISOString().slice(0, 10);
  const dow = (now.getUTCDay() + 6) % 7;
  const d = (n: number) => new Date(now.getTime() + (n - dow) * 86400_000).toISOString().slice(0, 10);
  return { today, from: d(0), to: d(4) };
}
const DOW = ["일", "월", "화", "수", "목", "금", "토"];
export const dayLong = (iso: string) => { const d = new Date(`${iso}T00:00:00Z`); return `${d.getUTCMonth() + 1}월 ${d.getUTCDate()}일 ${DOW[d.getUTCDay()]}요일`; };
export const dayShort = (iso: string) => `${DOW[new Date(`${iso}T00:00:00Z`).getUTCDay()]}요일`;

/** 온 캐릭터 한 줄: 어느 AI가 무엇을 했는지(12/18: 맨 위 확인할 것 한 줄, 과정은 아래 접기). 색은 늘 연보라 하나(12/18 성주: 보라 하나, 버터색 금지). "확인할 것" 머리말은 쓰지 않는다(12/21 성주). tone은 남겨 두되 모양은 같다 */
export function AiLine({ who, children }: { who?: string; children: React.ReactNode; tone?: "warn" }) {
  return (
    <p className="ai">
      <img src="/v2/on.svg" alt="" />
      <span>{who && <><b>{who}</b> · </>}{children}</span>
    </p>
  );
}

/** 근거 두 모양을 함께 받는다: 카드 상세 EvidenceView(document_title·effective_from·quote), /staff/ask StaffEvidence(title·effective_date, 인용 없음) */
export type Evidence = { source_kind?: "document" | "director_instruction"; document_id?: string; document_title?: string; title?: string; location?: string | null; effective_from?: string | null; effective_date?: string | null; quote?: string | null };
const evTitle = (e: Evidence) => e.document_title ?? e.title ?? "원 자료";
const evDate = (e: Evidence) => e.effective_from ?? e.effective_date ?? null;
/** 근거 칩: 누르면 원 자료의 그 부분이 아래 시트로 열린다(노션 AI·Perplexity 출처 미리보기) */
export function EvidenceChips({ items }: { items: Evidence[] }) {
  const [open, setOpen] = useState<Evidence | null>(null);
  useSheetBack(!!open, () => setOpen(null));
  const sc = useSheetDrag(() => setOpen(null));
  if (!items.length) return null;
  return (
    <>
      <div className="chips" style={{ minWidth: 0, maxWidth: "100%" }}>
        {items.map((e, i) => (
          <button key={i} type="button" className="chip" onClick={() => setOpen(e)} style={{ cursor: "pointer", maxWidth: "100%" }}>
            {/* 위치가 길면 칩이 말풍선 밖으로 나갔다. 줄이고, 전체는 눌러서 본다 */}
            <span style={{ minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{evTitle(e).length > 16 ? `${evTitle(e).slice(0, 16)}…` : evTitle(e)}{e.location ? ` · ${e.location}` : ""}</span>
          </button>
        ))}
      </div>
      {open && (
        <>
          <div className="scrim" onClick={() => void sc.close()} style={{ position: "fixed", zIndex: 40 }} />
          <div className="sheet" role="dialog" aria-label="근거 자료" style={{ position: "fixed", zIndex: 41 }}>
            {sc.grab}
            <p className="cap">근거 자료</p>
            <p className="hl">{evTitle(open)}</p>
            <p className="cap num">{[open.location, evDate(open) && `${evDate(open)} 시행`].filter(Boolean).join(" · ")}</p>
            {open.quote && <blockquote style={{ margin: 0, whiteSpace: "pre-line", padding: "12px 14px", borderRadius: 12, background: "transparent", boxShadow: "inset 0 0 0 1px var(--line)", fontSize: 15, lineHeight: 1.55, color: "var(--ink)" }}>{open.quote}</blockquote>}
            <button type="button" className="btn gray" onClick={() => void sc.close()}>닫기</button>
          </div>
        </>
      )}
    </>
  );
}

/** 서버가 받는 글자 수(파이썬 len)와 같게 센다: 앞뒤 빈칸은 빼고 이모지는 한 글자 */
export const lenOf = (v: string) => [...v.trim()].length;
/** 글자 수 안내(12/24 QA: 500자에서 말없이 잘렸다). 한도의 80%부터 보이고, 넘치면 몇 자 줄일지 알려 준다. 글은 자르지 않고 저장만 막는다 */
export function LenNote({ value, max }: { value: string; max: number }) {
  const n = lenOf(value);
  if (n < max * 0.8) return null;
  return n > max
    ? <p className="cap num" role="alert" style={{ color: "var(--danger)", fontWeight: 700, textAlign: "right" }}>{max}자까지 저장할 수 있어요. {n - max}자 줄여 주세요.</p>
    : <p className="cap num" style={{ textAlign: "right" }}>{n} / {max}자</p>;
}

/** soft: 넘친 글을 자르지 않고 LenNote로 알린다(부르는 쪽이 저장을 막는다). 아니면 max에서 입력이 멈춘다.
    고치기: 글이 있던 자리에서 바로 고친다(모든 화면 공통). 누르면 바로 입력할 수 있게 커서를 끝에 두고, 글 길이만큼 늘어난다 */
export function EditField({ value, onChange, label, max, soft, small, placeholder }: { value: string; onChange: (v: string) => void; label: string; max: number; soft?: boolean; small?: boolean; placeholder?: string }) {
  const fit = (el: HTMLTextAreaElement | null) => { if (el) { el.style.height = "auto"; el.style.height = `${el.scrollHeight + 2}px`; } };
  return (
    <>
    <textarea
      className="field edit-field"
      aria-label={label}
      placeholder={placeholder}
      maxLength={soft ? undefined : max}
      value={value}
      rows={2}
      ref={(el) => { fit(el); if (el && document.activeElement !== el && !el.dataset.f) { el.dataset.f = "1"; el.focus(); el.setSelectionRange(el.value.length, el.value.length); } }}
      onChange={(e) => { onChange(e.target.value); fit(e.target); }}
      style={{ width: "100%", padding: "10px 12px", borderRadius: 12, font: "inherit", fontSize: small ? 13 : 15, lineHeight: 1.6, background: "var(--card)", boxShadow: "inset 0 0 0 2px var(--blue)", border: 0, outline: "none", resize: "none", overflow: "hidden" }}
    />
    {soft && <LenNote value={value} max={max} />}
    </>
  );
}

/** 'YYYY-MM-DD'가 든 달의 첫날·마지막 날. 31일이 없는 달에 -31을 붙이면 서버가 날짜로 읽지 못해 거절한다 */
export const monthRange = (day: string) => {
  const last = new Date(Date.UTC(Number(day.slice(0, 4)), Number(day.slice(5, 7)), 0)).getUTCDate();
  return { from: `${day.slice(0, 8)}01`, to: `${day.slice(0, 8)}${String(last).padStart(2, "0")}` };
};
