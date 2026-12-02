import { useRef, useState } from "react";
import { useNavigate } from "react-router";
import { useSession } from "@/app/session";
import { useClassPhotos, type SuggestedActivity } from "@/api/classPhotos";
import { ApiError } from "@/api/client";
import { useChildren } from "@/api/notes";
import { ScreenTop } from "@/components/ScreenTop";
import { AuthPhoto } from "@/components/AuthPhoto";
import { Button } from "@/components/Button";
import { todayKST, type ActivityItem } from "@/domain/notes";
import { loadCompose, saveCompose } from "../composeDraft";

export function PhotoPage() {
  const { user } = useSession();
  const cid = user!.classroom_ids[0];
  const date = todayKST();
  const nav = useNavigate();
  const { day, upload, assign, publish, suggest } = useClassPhotos(cid, date);
  const children = useChildren(cid).data ?? [];
  const saved = loadCompose(cid, date);
  const [chosen, setChosen] = useState<string[]>([]);
  const [checked, setChecked] = useState<string[]>([]);
  const [activityPhotos, setActivityPhotos] = useState<string[]>([]);
  const [activity, setActivity] = useState(saved.activities);
  const [suggestions, setSuggestions] = useState<SuggestedActivity[]>([]);
  const [selected, setSelected] = useState<number | null>(null);
  const [title, setTitle] = useState("");
  const [cover, setCover] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [sizes, setSizes] = useState<Record<string, [number, number]>>({});
  const busy = useRef(false);
  const photos = day.data?.items.filter((p) => p.status !== "removed") ?? [];
  const name = (id: string | null) => children.find((c) => c.id === id)?.display_name ?? "모르는 얼굴";
  const run = async (job: () => Promise<unknown>, success: string) => {
    if (busy.current) return;
    busy.current = true;
    setMessage("");
    setError("");
    try { await job(); setMessage(success); }
    catch (e) { setError(e instanceof Error ? e.message : "다시 시도해 주세요"); }
    finally { busy.current = false; }
  };
  const chooseSuggestion = (item: SuggestedActivity, index: number) => {
    setSelected(index);
    setTitle(item.title);
    setActivity(item.text);
    setCover(item.cover_photo_id ?? item.photo_ids[0] ?? null);
    setMessage(item.confirmed ? "제안된 글을 골랐어요. 내용을 확인하고 고칠 수 있어요" : "사진만 보고 만든 제안이에요. 내용이 맞는지 확인해 주세요");
    setError("");
  };
  const requestSuggestions = async () => {
    if (!activityPhotos.length) { setError("활동 글에 사용할 사진을 한 장 이상 골라 주세요"); return; }
    setMessage("");
    setError("");
    try {
      const result = await suggest.mutateAsync({ photo_ids: activityPhotos, teacher_text: activity.trim() || undefined });
      setSuggestions(result.activities);
      if (result.activities.length === 0) {
        setSelected(null);
        setCover(null);
        setError("사진에서 제안할 활동 글을 찾지 못했어요. 아래에 직접 적어 주세요");
        return;
      }
      chooseSuggestion(result.activities[0], 0);
    } catch (e) {
      const unavailable = e instanceof ApiError && (e.code === "AI_UNAVAILABLE" || e.status === 503);
      setSuggestions([]);
      setSelected(null);
      setError(unavailable ? "지금은 활동 글을 제안하지 못해요. 아래에 직접 적어 주세요" : e instanceof Error ? e.message : "활동 글을 제안하지 못했어요");
    }
  };
  const saveManual = () => {
    if (!activity.trim()) { setError("오늘 활동을 한 줄 이상 적어 주세요"); return; }
    saveCompose(cid, date, { ...loadCompose(cid, date), activities: activity.trim(), activityItems: [] });
    nav("/teacher/notes");
  };
  const saveSuggested = () => {
    const source = selected === null ? null : suggestions[selected];
    if (!source || !title.trim() || !activity.trim()) { setError("사용할 활동 글을 고르고 내용을 확인해 주세요"); return; }
    if (!cover) { setError("알림장에 넣을 대표 사진을 한 장 골라 주세요"); return; }
    const item: ActivityItem = {
      title: title.trim(),
      text: activity.trim(),
      sources: Array.from(new Set([...source.sources, "teacher" as const])),
      confirmed: true,
      cover_photo_id: cover,
      photo_ids: Array.from(new Set([...source.photo_ids, cover])),
    };
    saveCompose(cid, date, { ...loadCompose(cid, date), activities: item.text, activityItems: [item] });
    nav("/teacher/notes");
  };

  return <div className="px-4 pb-24">
    <ScreenTop title="오늘 사진 정리" back={{ to: "/teacher/notes", label: "알림장으로" }} />
    <p className="my-3 text-footnote text-ink2">사진에 나온 아이를 확인하고 가정에 공개해요. 정리가 끝난 사진으로 활동 글과 대표 사진도 고를 수 있어요.</p>
    <label className="block rounded-lg bg-tint p-4 text-center font-semibold text-accent-ink">사진 올리기 · 최대 20장
      <input aria-label="사진 올리기" type="file" accept="image/jpeg,image/png,image/webp" multiple disabled={upload.isPending} className="mt-2 block w-full text-footnote" onChange={(e) => {
        const files = Array.from(e.target.files ?? []); e.target.value = "";
        if (!files.length) return;
        if (files.length > 20 || files.some((f) => f.size > 5 * 1024 * 1024 || !["image/jpeg", "image/png", "image/webp"].includes(f.type))) { setError("JPEG·PNG·WebP 사진을 20장까지, 한 장에 5MB 이하로 골라 주세요"); return; }
        void run(() => upload.mutateAsync(files), "사진을 올렸어요. 아이별로 정리하고 있어요");
      }} />
    </label>
    {day.isLoading && <p role="status">사진을 불러오고 있어요</p>}
    {day.isError && <div role="alert" className="my-3 text-footnote text-danger"><p>사진 서버에 연결하지 못했어요. 기능 배포 상태와 연결을 확인해 주세요.</p><Button onClick={() => void day.refetch()}>다시 불러오기</Button></div>}
    {message && <p role="status" className="my-3 rounded-md bg-ok-tint p-2 text-footnote text-ok">{message}</p>}
    {error && <p role="alert" className="my-3 rounded-md bg-danger-tint p-2 text-footnote text-danger">{error}</p>}
    {photos.length === 0 && !day.isLoading && <p className="my-4 text-ink2">오늘 올린 사진이 없어요. 사진 없이도 알림장을 작성할 수 있어요.</p>}
    <div className="mt-4 grid gap-4">{photos.map((p) => <article key={p.id} className="rounded-lg bg-card p-3 shadow-card">
      <div className="relative">
        <AuthPhoto photo={p} alt="오늘 올린 활동 사진" className="h-auto w-full rounded-md" onSize={(w, h) => setSizes((v) => v[p.id]?.[0] === w && v[p.id]?.[1] === h ? v : { ...v, [p.id]: [w, h] })} />
        {sizes[p.id] && p.faces.map((f, i) => <span key={f.id} aria-hidden className="pointer-events-none absolute border-2 border-accent" style={{ left: `${f.box[0] / sizes[p.id][0] * 100}%`, top: `${f.box[1] / sizes[p.id][1] * 100}%`, width: `${(f.box[2] - f.box[0]) / sizes[p.id][0] * 100}%`, height: `${(f.box[3] - f.box[1]) / sizes[p.id][1] * 100}%` }}><b className="bg-card px-1 text-caption text-ink">{i + 1}</b></span>)}
      </div>
      <p className="my-2 text-footnote">{p.status === "processing" ? "아이별로 정리하고 있어요" : p.status === "blurry" ? "흐린 사진 · 직접 확인해 주세요" : p.status === "published" ? "가정에 공개했어요" : "사진 속 아이를 확인해 주세요"}</p>
      {p.faces.map((f, i) => <label key={f.id} className="my-2 block text-footnote">얼굴 {i + 1} · {name(f.child_id)}{f.decision === "ambiguous" ? " · 확인 필요" : ""}
        <select aria-label={`얼굴 ${i + 1} 아이 변경`} value={f.child_id ?? ""} disabled={assign.isPending} className="ml-2 max-w-full rounded-md bg-fill p-2" onChange={(e) => {
          setChecked((v) => v.filter((id) => id !== p.id));
          void run(() => assign.mutateAsync({ photo: p.id, face: f.id, child: e.target.value || null }), "아이 표시를 바꿨어요");
        }}><option value="">모르는 얼굴</option>{children.map((c) => <option key={c.id} value={c.id}>{c.display_name}{f.candidates.some((x) => x.child_id === c.id) ? ` · ${f.candidates.find((x) => x.child_id === c.id)!.percent}%` : ""}</option>)}</select>
      </label>)}
      {p.status !== "processing" && p.status !== "published" && <div className="grid gap-2 text-footnote">
        <label><input type="checkbox" checked={checked.includes(p.id)} onChange={(e) => { setChecked((v) => e.target.checked ? [...v, p.id] : v.filter((id) => id !== p.id)); setChosen((v) => v.filter((id) => id !== p.id)); }} /> 사진과 아이 표시를 확인했어요</label>
        <label><input type="checkbox" disabled={!checked.includes(p.id)} checked={chosen.includes(p.id)} onChange={(e) => setChosen((v) => e.target.checked ? [...v, p.id] : v.filter((id) => id !== p.id))} /> 가정에 공개할 사진</label>
      </div>}
      {(p.status === "ready" || p.status === "published") && <label className="mt-2 block text-footnote font-semibold text-accent-ink"><input type="checkbox" checked={activityPhotos.includes(p.id)} disabled={!activityPhotos.includes(p.id) && activityPhotos.length >= 10} onChange={(e) => {
        setActivityPhotos((v) => e.target.checked ? [...v, p.id] : v.filter((id) => id !== p.id));
        setSuggestions([]); setSelected(null); setCover(null);
      }} /> 활동 글 제안에 사용할 사진</label>}
    </article>)}</div>
    <div className="my-4"><Button disabled={!chosen.length || chosen.length > 20 || publish.isPending || assign.isPending} loading={publish.isPending} onClick={() => void run(async () => { await publish.mutateAsync(chosen); setChosen([]); setChecked([]); }, "서버 저장을 확인했어요. 선택한 사진을 가정에 공개했어요")}>선택한 사진 가정에 공개</Button></div>

    <section className="rounded-lg bg-card p-4 shadow-card">
      <h2 className="text-headline font-bold">사진으로 오늘 활동 만들기</h2>
      <p className="my-2 text-footnote text-ink2">정리가 끝난 사진을 고르면 활동 글 후보를 제안해요. 제안은 선생님이 확인하고 고친 뒤에만 알림장에 들어가요.</p>
      <Button disabled={!activityPhotos.length || suggest.isPending} loading={suggest.isPending} onClick={() => void requestSuggestions()}>선택한 {activityPhotos.length || ""}장으로 활동 글 제안받기</Button>
      {suggest.isPending && <p role="status" className="mt-2 text-footnote text-ink2">사진을 살펴보고 활동 글을 만들고 있어요. 최대 30초 정도 걸릴 수 있어요.</p>}

      {suggestions.length > 0 && <div className="my-4 grid gap-2" aria-label="활동 글 후보">
        {suggestions.map((item, index) => <button key={`${item.title}-${index}`} type="button" onClick={() => chooseSuggestion(item, index)} className={`rounded-lg border p-3 text-left ${selected === index ? "border-accent bg-tint" : "border-line bg-card"}`}>
          <span className="flex items-center justify-between gap-2"><b className="text-callout">{item.title}</b>{!item.confirmed && <span className="rounded-full bg-tint px-2 py-0.5 text-caption font-bold text-accent-ink">확인 필요</span>}</span>
          <span className="mt-1 block text-footnote text-ink2">{item.text}</span>
        </button>)}
      </div>}

      <label className="mt-4 block text-footnote font-semibold">활동 제목
        <input value={title} maxLength={50} onChange={(e) => setTitle(e.target.value)} className="mt-1 w-full rounded-md border border-line bg-card p-3 font-normal" placeholder="예: 블록으로 만든 우리 동네" />
      </label>
      <label className="mt-3 block text-footnote font-semibold">활동 글
        <textarea aria-label="알림장에 담을 오늘 활동" value={activity} maxLength={500} onChange={(e) => setActivity(e.target.value)} className="mt-1 w-full rounded-md border border-line bg-card p-3 font-normal" placeholder="예: 블록으로 길과 집을 만들었어요" />
      </label>

      {selected !== null && activityPhotos.length > 0 && <fieldset className="mt-4">
        <legend className="text-footnote font-semibold">알림장 대표 사진 1장</legend>
        <div className="mt-2 grid grid-cols-3 gap-2">{activityPhotos.map((id) => {
          const photo = photos.find((p) => p.id === id);
          if (!photo) return null;
          return <label key={id} className={`overflow-hidden rounded-lg border-2 ${cover === id ? "border-accent" : "border-transparent"}`}>
            <AuthPhoto photo={photo} alt="대표 사진 후보" className="aspect-square w-full" />
            <span className="block p-1 text-center text-caption"><input type="radio" name="cover-photo" checked={cover === id} onChange={() => setCover(id)} /> 대표 사진</span>
          </label>;
        })}</div>
      </fieldset>}

      <div className="mt-4 grid gap-2">
        <Button disabled={selected === null || !title.trim() || !activity.trim() || !cover} onClick={saveSuggested}>선택한 글과 대표 사진을 알림장에 담기</Button>
        <Button variant="plain" disabled={!activity.trim()} onClick={saveManual}>사진 없이 직접 쓴 활동 글 담기</Button>
      </div>
      <p className="mt-2 text-caption text-ink2">사진 공개와 알림장 발송은 별개예요. 가정 공개는 서버 저장이 성공한 뒤에만 완료로 표시해요.</p>
    </section>
  </div>;
}
