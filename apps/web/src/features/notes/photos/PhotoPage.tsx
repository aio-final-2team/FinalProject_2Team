import { useRef, useState } from "react";
import { useNavigate } from "react-router";
import { useSession } from "@/app/session";
import { useClassPhotos } from "@/api/classPhotos";
import { useChildren } from "@/api/notes";
import { ScreenTop } from "@/components/ScreenTop";
import { AuthPhoto } from "@/components/AuthPhoto";
import { Button } from "@/components/Button";
import { todayKST } from "@/domain/notes";
import { loadCompose, saveCompose } from "../composeDraft";

export function PhotoPage() {
  const { user } = useSession();
  const cid = user!.classroom_ids[0];
  const date = todayKST();
  const nav = useNavigate();
  const { day, upload, assign, publish, suggest } = useClassPhotos(cid, date);
  const children = useChildren(cid).data ?? [];
  const [chosen, setChosen] = useState<string[]>([]);
  const [checked, setChecked] = useState<string[]>([]);
  const [activity, setActivity] = useState(() => loadCompose(cid, date).activities);
  const [observation, setObservation] = useState("");
  const [suggested, setSuggested] = useState(false);
  const [message, setMessage] = useState("");
  const [sizes, setSizes] = useState<Record<string, [number, number]>>({});
  const busy = useRef(false);
  const name = (id: string | null) => children.find(c => c.id === id)?.display_name ?? "모르는 얼굴";
  const reviewedIds = (day.data?.items ?? []).filter(p => p.status === "published" ||
    (p.status === "ready" && checked.includes(p.id))).map(p => p.id);
  const run = async (job: () => Promise<unknown>, success: string) => {
    if (busy.current) return;
    busy.current = true;
    setMessage("");
    try { await job(); setMessage(success); }
    catch (e) { setMessage(e instanceof Error ? e.message : "다시 시도해 주세요"); }
    finally { busy.current = false; }
  };
  return <div className="px-4 pb-24">
    <ScreenTop title="오늘 사진 정리" back={{ to: "/teacher/notes", label: "알림장으로" }} />
    <p className="my-3 text-footnote text-ink2">사진에 나온 아이를 확인하고 가정에 공개해요. 활동 글은 알림장으로 가져갈 수 있어요.</p>
    <label className="block rounded-lg bg-tint p-4 text-center font-semibold text-accent-ink">사진 올리기 · 최대 20장
      <input aria-label="사진 올리기" type="file" accept="image/jpeg,image/png,image/webp" multiple disabled={upload.isPending} className="mt-2 block w-full text-footnote" onChange={e => {
        const files = Array.from(e.target.files ?? []); e.target.value = "";
        if (!files.length) return;
        if (files.length > 20 || files.some(f => f.size > 5 * 1024 * 1024 || !["image/jpeg", "image/png", "image/webp"].includes(f.type))) { setMessage("JPEG·PNG·WebP 사진을 20장까지, 한 장에 5MB 이하로 골라 주세요"); return; }
        void run(() => upload.mutateAsync(files), "사진을 올렸어요. 아이별로 정리하고 있어요");
      }} />
    </label>
    {day.isLoading && <p role="status">사진을 불러오고 있어요</p>}
    {day.isError && <div role="alert" className="my-3 text-footnote text-danger"><p>사진 서버에 연결하지 못했어요. 기능 배포 상태와 연결을 확인해 주세요.</p><Button onClick={() => void day.refetch()}>다시 불러오기</Button></div>}
    {message && <p role="status" className="my-3 text-footnote">{message}</p>}
    {day.data?.items.length === 0 && <p className="my-4 text-ink2">오늘 올린 사진이 없어요. 사진 없이도 알림장을 작성할 수 있어요.</p>}
    <div className="mt-4 grid gap-4">{day.data?.items.filter(p => p.status !== "removed").map(p => <article key={p.id} className="rounded-lg bg-card p-3 shadow-card">
      <div className="relative">
        <AuthPhoto photo={p} alt="오늘 올린 활동 사진" className="h-auto w-full rounded-md" onSize={(w, h) => setSizes(v => v[p.id]?.[0] === w && v[p.id]?.[1] === h ? v : { ...v, [p.id]: [w, h] })} />
        {sizes[p.id] && p.faces.map((f, i) => <span key={f.id} aria-hidden className="pointer-events-none absolute border-2 border-accent" style={{ left: `${f.box[0] / sizes[p.id][0] * 100}%`, top: `${f.box[1] / sizes[p.id][1] * 100}%`, width: `${(f.box[2] - f.box[0]) / sizes[p.id][0] * 100}%`, height: `${(f.box[3] - f.box[1]) / sizes[p.id][1] * 100}%` }}><b className="bg-card px-1 text-caption text-ink">{i + 1}</b></span>)}
      </div>
      <p className="my-2 text-footnote">{p.status === "processing" ? "아이별로 정리하고 있어요" : p.status === "blurry" ? "흐린 사진 · 직접 확인해 주세요" : p.status === "published" ? "가정에 공개했어요" : "사진 속 아이를 확인해 주세요"}</p>
      {p.faces.map((f, i) => <label key={f.id} className="my-2 block text-footnote">얼굴 {i + 1} · {name(f.child_id)}{f.decision === "ambiguous" ? " · 확인 필요" : ""}
        <select aria-label={`얼굴 ${i + 1} 아이 변경`} value={f.child_id ?? ""} disabled={assign.isPending} className="ml-2 max-w-full rounded-md bg-fill p-2" onChange={e => {
          setChecked(v => v.filter(id => id !== p.id));
          void run(() => assign.mutateAsync({ photo: p.id, face: f.id, child: e.target.value || null }), "아이 표시를 바꿨어요");
        }}><option value="">모르는 얼굴</option>{children.map(c => <option key={c.id} value={c.id}>{c.display_name}{f.candidates.some(x => x.child_id === c.id) ? ` · ${f.candidates.find(x => x.child_id === c.id)!.percent}%` : ""}</option>)}</select>
      </label>)}
      {p.status !== "processing" && p.status !== "published" && <div className="grid gap-2 text-footnote">
        <label><input type="checkbox" checked={checked.includes(p.id)} onChange={e => { setChecked(v => e.target.checked ? [...v, p.id] : v.filter(id => id !== p.id)); setChosen(v => v.filter(id => id !== p.id)); }} /> 사진과 아이 표시를 확인했어요</label>
        <label><input type="checkbox" disabled={!checked.includes(p.id)} checked={chosen.includes(p.id)} onChange={e => setChosen(v => e.target.checked ? [...v, p.id] : v.filter(id => id !== p.id))} /> 가정에 공개할 사진</label>
      </div>}
    </article>)}</div>
    <div className="my-4"><Button disabled={!chosen.length || chosen.length > 20 || publish.isPending || assign.isPending} onClick={() => void run(async () => { await publish.mutateAsync(chosen); setChosen([]); setChecked([]); }, "선택한 사진을 가정에 공개했어요")}>선택한 사진 가정에 공개</Button></div>
    <section className="rounded-lg bg-card p-4 shadow-card">
      <h2 className="text-headline font-bold">알림장에 담을 오늘 활동</h2>
      <p className="my-2 text-footnote text-ink2">확인한 사진과 선생님 기록을 바탕으로 활동 문장을 제안해요. 사진만 보고 활동을 추측하지 않아요.</p>
      <textarea aria-label="알림장에 담을 오늘 활동" value={activity} maxLength={2000} onChange={e => setActivity(e.target.value)} className="w-full rounded-md border border-line bg-card p-3" placeholder="예: 블록으로 길과 집을 만들었어요" />
      <textarea aria-label="활동 관찰 기록" value={observation} maxLength={2000} onChange={e => setObservation(e.target.value)} className="mt-2 w-full rounded-md border border-line bg-card p-3" placeholder="선생님이 확인한 관찰 내용을 더 적어 주세요 (선택)" />
      <div className="my-2"><Button variant="tinted" disabled={!activity.trim() || !reviewedIds.length || suggest.isPending}
        onClick={() => void run(async () => {
          const result = await suggest.mutateAsync({ photo_ids: reviewedIds, teacher_activity: activity.trim(), observation: observation.trim() });
          setActivity(result.text);
          setSuggested(true);
        }, "AI 제안을 만들었어요. 내용을 확인하고 고쳐 주세요")}>활동 글 AI 제안받기</Button></div>
      {!reviewedIds.length && <p className="text-caption text-ink2">사진에서 아이 표시를 확인한 뒤 제안받을 수 있어요.</p>}
      {suggested && <p className="text-caption font-semibold text-accent-ink">AI 제안입니다. 선생님이 확인·수정한 뒤 알림장에 담아 주세요.</p>}
      <p className="my-2 text-caption text-ink2">사진 공개와 알림장 발송은 별개예요. 대표 사진을 알림장에 저장하는 기능은 아직 연결되지 않았어요.</p>
      <Button disabled={!activity.trim()} onClick={() => { saveCompose(cid, date, { ...loadCompose(cid, date), activities: activity.trim() }); nav("/teacher/notes"); }}>활동 글을 알림장에 담기</Button>
    </section>
  </div>;
}
