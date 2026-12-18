import { useState } from "react";
import { useQueries, useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import { useDocuments, type Doc } from "@/api/documents";
import { usePhotoUrl } from "@/api/feed";
import { parseMenu, type MealDay } from "@/api/meals";
import type { MealPhoto } from "@/api/mealPhotos";
import type { ProfilePhoto } from "@/components/ChildAvatar";
import { useSession } from "@/app/session";

/**
 * v2 화면이 쓰는 사진·식단 연결부. 팀 서버 API 그대로 부른다:
 * 식단표 = 자료(API 29) 본문 표, 급식 참고 사진 = API 76(목록)·77(파일), 아이 사진 = 아이 정보의 profile_photo(API 75).
 * 지금은 목데이터(teacherMock)가 같은 길로 팀 저장소 시드(data/fixtures/kg-demo-01)를 돌려준다. 연결할 때 화면은 안 바꾼다.
 */
export function useWeekMenu(from: string, to: string) {
  const docs = useDocuments();
  const picked = (docs.data ?? []).filter((d) => d.doc_type === "menu" && d.status === "active" && d.title.includes("식단표") && !d.title.startsWith("가상"));
  const details = useQueries({
    queries: picked.map((d) => ({ queryKey: ["document", d.id], queryFn: () => api<{ document: Doc }>(`/api/v1/documents/${d.id}`).then((r) => r.document), staleTime: 5 * 60_000 })),
  });
  const days: MealDay[] = details.flatMap((q) => (q.data?.chunks ?? []).flatMap((c) => parseMenu(c.content, Number(q.data!.effective_from.slice(0, 4)))));
  const uniq = new Map(days.filter((d) => d.date >= from && d.date <= to).map((d) => [d.date, d]));
  return { data: [...uniq.values()].sort((a, b) => a.date.localeCompare(b.date)), isLoading: docs.isLoading || details.some((q) => q.isLoading) };
}

export const useMealPhotos = (from: string, to: string) =>
  useQuery({ queryKey: ["meal-photos", from, to], queryFn: () => api<{ items: MealPhoto[] }>(`/api/v1/meal-photos?from=${from}&to=${to}`).then((r) => r.items), staleTime: 60 * 60_000 });

/** 급식 참고 사진 한 장. 사진이 없거나 못 받으면 빈 칸(회색)으로 둔다 */
export function MealImg({ photo, style, alt }: { photo?: MealPhoto; style: React.CSSProperties; alt: string }) {
  const q = usePhotoUrl(photo?.file_url ?? "");
  return q.data ? <img src={q.data} alt={alt} style={{ objectFit: "cover", display: "block", ...style }} /> : <span aria-hidden style={{ display: "block", background: "var(--fill2)", ...style }} />;
}

/** 아이 동그라미(v2 .av 모양). 프로필 사진이 있으면 사진, 없으면 이름 첫 글자 */
export function Face({ name, photo, size = 36 }: { name: string; photo?: ProfilePhoto; size?: number }) {
  const q = usePhotoUrl(photo?.file_url ?? "");
  const box = { width: size, height: size, fontSize: Math.round(size * 0.4) };
  return q.data ? <img src={q.data} alt="" className="av" style={{ ...box, objectFit: "cover", padding: 0 }} /> : <span className="av" style={box}>{name[0]}</span>;
}

export type Kid = { id: string; display_name: string; profile_photo?: ProfilePhoto };
/** 담임 반 id(세션). 목데이터도 시드 별빛반 id를 쓴다 */
export const useClassId = () => useSession().user?.classroom_ids?.[0] ?? "00000000-0000-4000-8000-000000000101";
/** 우리 반 아이 목록(API: 반 아이들) */
export function useKids() {
  const cls = useClassId();
  return useQuery({ queryKey: ["v2-kids", cls], queryFn: () => api<{ items: Kid[] }>(`/api/v1/classrooms/${cls}/children`).then((r) => r.items), staleTime: 5 * 60_000 });
}
/** 이름 → 사진(캔버스 글에 이름만 있을 때) */
export function useKidPhotos() {
  const q = useKids();
  return (name: string) => q.data?.find((k) => k.display_name === name)?.profile_photo;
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

/** 온 캐릭터 한 줄: 어느 AI가 무엇을 했는지(12/18: 맨 위 확인할 것 한 줄, 과정은 아래 접기). 색은 늘 연보라 하나, 확인 필요는 "확인할 것"만 굵게(12/18 성주: 보라 하나, 버터색 금지) */
export function AiLine({ who, children, tone }: { who: string; children: React.ReactNode; tone?: "warn" }) {
  return (
    <p className="ai">
      <img src="/v2/on.svg" alt="" />
      <span><b>{who}</b> · {tone === "warn" && <strong style={{ color: "var(--ink)", fontWeight: 700 }}>확인할 것 </strong>}{children}</span>
    </p>
  );
}

export type Evidence = { document_title: string; location?: string | null; effective_from?: string | null; quote: string };
/** 근거 칩: 누르면 원 자료의 그 부분이 아래 시트로 열린다(노션 AI·Perplexity 출처 미리보기) */
export function EvidenceChips({ items }: { items: Evidence[] }) {
  const [open, setOpen] = useState<Evidence | null>(null);
  if (!items.length) return null;
  return (
    <>
      <div className="chips">
        {items.map((e, i) => (
          <button key={i} type="button" className="chip" onClick={() => setOpen(e)} style={{ cursor: "pointer" }}>
            {e.document_title.length > 16 ? `${e.document_title.slice(0, 16)}…` : e.document_title}{e.location ? ` · ${e.location}` : ""}
          </button>
        ))}
      </div>
      {open && (
        <>
          <div className="scrim" onClick={() => setOpen(null)} style={{ position: "fixed", zIndex: 40 }} />
          <div className="sheet" role="dialog" aria-label="근거 자료" style={{ position: "fixed", zIndex: 41 }}>
            <span className="grab" />
            <p className="cap">근거 자료</p>
            <p className="hl">{open.document_title}</p>
            <p className="cap num">{[open.location, open.effective_from && `${open.effective_from} 시행`].filter(Boolean).join(" · ")}</p>
            <blockquote style={{ margin: 0, padding: "12px 14px", borderRadius: 12, background: "var(--fill)", fontSize: 15, lineHeight: 1.55, color: "var(--ink)" }}>{open.quote}</blockquote>
            <button type="button" className="btn gray" onClick={() => setOpen(null)}>닫기</button>
          </div>
        </>
      )}
    </>
  );
}
