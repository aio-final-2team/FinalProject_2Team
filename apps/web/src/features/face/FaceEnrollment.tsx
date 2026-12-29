import { formatKST } from "@/domain/datetime";
import { useEffect, useRef, useState } from "react";
import { Link, useParams } from "react-router";
import { useQuery } from "@tanstack/react-query";
import type { FaceLandmarker } from "@mediapipe/tasks-vision";
import { api } from "@/api/client";
import { useConsents } from "@/api/consents";
import { nameI } from "@/domain/notes";
import { useHideTabBar } from "@/app/keyboard";
import { Capture, centerMessage, directionName, ringPoint, slotKey, type Frame } from "./capture";
import { cameraFailure, failureLine, readCamera, saveCamera, type FailureReason, type Missing } from "./failure";
import "./face.css";

type State = { status: "none" | "processing" | "ready" | "failed"; used: number; total: number; updated_at: string | null; reason?: FailureReason; missing?: Missing[] };
type Shot = { slot: string; yaw: number; pitch: number; blob: Blob; url: string };
const empty = (rear: boolean): Frame => ({ message: centerMessage(rear), x: 0, y: 0, fill: 0 });
const path = (id: string) => `/api/v1/children/${id}/face-enrollment`;
export function FaceEnrollmentCard({ childId, name }: { childId: string; name: string }) {
  const consents = useConsents();
  const allowed = !!consents.data?.items.some(i => i.item === "child_face" && i.agreed_at);
  const q = useQuery({ queryKey: ["face-enrollment", childId], enabled: allowed, queryFn: () => api<State>(path(childId)) });
  if (!allowed || !q.data) return null;
  return <Link className="mt-4 block rounded-2xl bg-card p-4 shadow-card" to={`/parent/children/${childId}/face-enrollment`}>
    <b>{q.data.status === "none" ? `${nameI(name)} 얼굴을 등록하면 반 사진에서 ${nameI(name)}를 찾아 드려요` : "아이 얼굴 등록"}</b>
    <p className="mt-1 text-footnote text-ink2">{q.data.status === "none" ? "아이 얼굴 등록 시작하기" : q.data.status === "processing" ? "얼굴을 정리하고 있어요" : "등록 내역 · 다시 등록 · 지우기"}</p></Link>;
}
export function FaceEnrollment() {
  useHideTabBar();
  const { childId = "" } = useParams();
  const me = useQuery({ queryKey: ["me"], queryFn: () => api<{ children: { id: string; display_name: string }[] }>("/api/v1/me") });
  const consents = useConsents(), child = me.data?.children.find(c => c.id === childId);
  const allowed = !!child && !!consents.data?.items.some(i => i.item === "child_face" && i.agreed_at);
  const [stage, setStage] = useState<"idle" | "permission" | "capture" | "confirm">("idle"), [error, setError] = useState<{ message: string; denied?: boolean }>();
  const [pending, setPending] = useState(false), [deleting, setDeleting] = useState(false), [confirmDelete, setConfirmDelete] = useState(false);
  const [frame, setFrame] = useState(empty(false)), [count, setCount] = useState(0), [seconds, setSeconds] = useState(0);
  const [rear, setRear] = useState(false), [cameras, setCameras] = useState(1);
  const shots = useRef<Shot[]>([]), video = useRef<HTMLVideoElement>(null), stream = useRef<MediaStream | null>(null);
  const detector = useRef<FaceLandmarker | null>(null), run = useRef(0), raf = useRef(0), capture = useRef(new Capture());
  const q = useQuery({ queryKey: ["face-enrollment", childId], enabled: allowed, queryFn: () => api<State>(path(childId)), refetchInterval: query => query.state.data?.status === "processing" ? 2000 : false });
  const clear = () => { shots.current.forEach(s => URL.revokeObjectURL(s.url)); shots.current = []; setCount(0); };
  const stop = () => { run.current++; cancelAnimationFrame(raf.current); stream.current?.getTracks().forEach(t => t.stop()); stream.current = null; detector.current?.close(); detector.current = null; };
  useEffect(() => {
    setStage("idle");
    const leave = () => { stop(); clear(); setStage("idle"); };
    const hide = () => { if (document.hidden) leave(); };
    window.addEventListener("pagehide", leave); document.addEventListener("visibilitychange", hide);
    return () => { stop(); clear(); window.removeEventListener("pagehide", leave); document.removeEventListener("visibilitychange", hide); };
  }, [childId]);
  useEffect(() => { if (!allowed) { stop(); clear(); setStage("idle"); } }, [allowed]);
  async function begin(useRear = rear) {
    stop(); clear(); setError(undefined); setRear(useRear); setFrame(empty(useRear)); setStage("permission");
    const token = run.current;
    try {
      const media = await navigator.mediaDevices.getUserMedia({ audio: false, video: { facingMode: useRear ? "environment" : "user", width: { ideal: 1280 }, height: { ideal: 1280 } } });
      if (run.current !== token) { media.getTracks().forEach(t => t.stop()); return; }
      stream.current = media;
      setCameras((await navigator.mediaDevices.enumerateDevices()).filter(d => d.kind === "videoinput").length);
      const { FaceLandmarker, FilesetResolver } = await import("@mediapipe/tasks-vision");
      const files = await FilesetResolver.forVisionTasks("/face-model/wasm");
      if (run.current !== token) return;
      const model = await FaceLandmarker.createFromOptions(files, { baseOptions: { modelAssetPath: "/face-model/face_landmarker.task", delegate: "CPU" }, runningMode: "VIDEO", numFaces: 2 });
      if (run.current !== token) { model.close(); return; }
      const started = performance.now();
      detector.current = model; capture.current = new Capture(useRear); saveCamera(childId, useRear); setStage("capture");
      const step = async () => {
        if (run.current !== token) return;
        const v = video.current;
        if (!v) { raf.current = requestAnimationFrame(step); return; }
        try {
          if (v.srcObject !== media) { v.srcObject = media; await v.play(); }
          if (v.readyState < 2) { raf.current = requestAnimationFrame(step); return; }
          const now = performance.now(), f = capture.current.step(model.detectForVideo(v, now).faceLandmarks, v.videoWidth, now);
          if (f.shot && f.box) {
            const b = f.box, w = v.videoWidth, h = v.videoHeight, size = Math.min(Math.max((b.x1 - b.x0) * w, (b.y1 - b.y0) * h) * 1.6, w, h);
            const c = document.createElement("canvas"); c.width = c.height = 480;
            c.getContext("2d")!.drawImage(v, Math.min(Math.max((b.x0 + b.x1) * w / 2 - size / 2, 0), w - size), Math.min(Math.max((b.y0 + b.y1) * h / 2 - size / 2, 0), h - size), size, size, 0, 0, 480, 480);
            const blob = await new Promise<Blob | null>(resolve => c.toBlob(resolve, "image/jpeg", .9));
            if (run.current !== token) return;
            if (!blob || blob.size > 300 * 1024) throw new Error("capture_size");
            shots.current.push({ slot: f.shot, yaw: f.x, pitch: f.y, blob, url: URL.createObjectURL(blob) });
          }
          setFrame(f); setCount(capture.current.count);
          if (shots.current.length === 30) { setSeconds(Math.round((now - started) / 1000)); stop(); setStage("confirm"); return; }
          raf.current = requestAnimationFrame(step);
        } catch { if (run.current === token) { stop(); clear(); setRear(false); setStage("idle"); setError(cameraFailure(null)); } }
      };
      raf.current = requestAnimationFrame(step);
    } catch (e) { if (run.current === token) { stop(); setRear(false); setStage("idle"); setError(cameraFailure(e)); } }
  }
  async function upload() {
    if (pending) return;
    setPending(true); setError(undefined);
    try {
      const data = new FormData();
      data.append("slots", JSON.stringify(shots.current.map(({ slot, yaw, pitch }) => ({ slot, yaw, pitch }))));
      shots.current.forEach((s, i) => data.append("files", s.blob, `capture-${i}.jpg`));
      await api(path(childId), { method: "POST", body: data }); clear(); setStage("idle"); await q.refetch();
    } catch { setError({ message: "올리지 못했어요. 등록 상태를 확인하고 다시 시도해 주세요" }); const current = await q.refetch(); if (current.data?.status === "processing" || current.data?.status === "ready") { clear(); setStage("idle"); } }
    finally { setPending(false); }
  }
  async function remove() {
    setDeleting(true); setError(undefined);
    try { await api(path(childId), { method: "DELETE" }); setConfirmDelete(false); await q.refetch(); }
    catch { setError({ message: "지우지 못했어요. 다시 시도해 주세요" }); } finally { setDeleting(false); }
  }
  if (me.isPending || consents.isPending) return <p className="p-5">등록 내역을 읽고 있어요</p>;
  if (me.isError || consents.isError) return <p className="p-5">등록 내역을 불러오지 못했어요 <button onClick={() => { void me.refetch(); void consents.refetch(); }}>다시 시도</button></p>;
  if (!child) return <p className="p-5">연결된 아이만 등록할 수 있어요</p>;
  return <main className="face-page">
    <Link to="/parent/child" className="face-back">← 아이 앨범</Link><h1>아이 얼굴 등록</h1><p className="face-sub">{child.display_name} · {rear ? "별 쪽으로 폰을 옮겨요" : "별을 따라 고개를 돌려요"}</p>
    {!allowed ? <Link to="/consents/agree">자녀 얼굴로 찾기 동의하기</Link> : <>
      {error && <div role="alert"><p>{error.message}</p>{error.denied && <p>브라우저 주소 옆 카메라 권한 또는 휴대폰 설정에서 이 앱의 카메라를 허용한 뒤 다시 시작해 주세요.</p>}</div>}
      {stage === "idle" && <>
        {q.isPending ? <p>등록 내역을 읽고 있어요</p> : q.isError ? <button onClick={() => void q.refetch()}>등록 내역 다시 읽기</button> : q.data.status === "processing" ? <p role="status">얼굴을 정리하고 있어요</p> : <>
          {q.data.status === "ready" ? <><h2>{q.data.used}장으로 등록했어요</h2><p>등록한 날 {q.data.updated_at && formatKST(q.data.updated_at)}</p></> : q.data.status === "failed" ? <p role="status">{failureLine(q.data.reason, q.data.used, q.data.total, q.data.missing, readCamera(childId))}</p> : <section className="face-intro"><h2>이렇게 해요</h2><p>{nameI(child.display_name)} 얼굴을 등록하면 반 사진에서 {nameI(child.display_name)}를 찾아 드려요</p><ol><li>폰을 아이 얼굴 앞에 들어요.</li><li>처음엔 화면을 똑바로 봐요.</li><li>흰 점을 별에 대고 잠깐 멈춰요.</li><li>안쪽 링은 조금, 바깥 링은 크게 돌려요.</li></ol><p>보호자가 화면을 보며 찍어 주려면 시작한 뒤 카메라 바꾸기를 눌러요. 아이는 앞만 보고, 보호자가 별 쪽으로 폰을 옮겨요.</p><p>아이 얼굴만 찍어 주세요</p><p>사진은 얼굴 특징만 남기고 저장하지 않아요</p></section>}
          <button onClick={() => void begin()}>{q.data.status === "none" ? "시작" : "다시 등록"}</button>
          {q.data.status === "ready" && <><button className="ghost" onClick={() => setConfirmDelete(true)}>지우기</button>{confirmDelete && <section role="group" aria-label="등록 얼굴 지우기"><p>등록한 얼굴을 지울까요?</p><button disabled={deleting} onClick={() => void remove()}>지우기 확인</button><button className="ghost" onClick={() => setConfirmDelete(false)}>취소</button></section>}</>}
        </>}
      </>}
      {stage === "permission" && <p role="status">카메라 권한을 확인하고 있어요</p>}
      {stage === "capture" && <><h2 aria-live="polite">{frame.message}</h2><div className="face-stage"><video ref={video} className={rear ? "rear" : undefined} playsInline muted autoPlay /><Rings capture={capture.current} frame={frame} /></div><p role="status">{count} / 30</p><p className="face-help">{rear ? "아이는 앞만 보면 돼요. 흰 점이 별에 닿게 폰을 얼굴 둘레로 천천히 옮기고 잠깐 멈춰요." : "아이가 고개를 돌리기 어려우면 아이는 앞을 보고 보호자가 폰을 얼굴 둘레로 천천히 돌려요."}</p>{cameras > 1 && <button className="ghost" onClick={() => void begin(!rear)}>카메라 바꾸기</button>}<button className="ghost" onClick={() => void begin()}>처음부터</button></>}
      {stage === "confirm" && <><h2>30장을 다 찍었어요</h2><p>{seconds}초 걸렸어요</p><div className="face-grid">{shots.current.map((s, i) => <figure key={i}><img src={s.url} alt={`${i + 1}번째 촬영`} /><figcaption>{s.slot === "center" ? "정면" : `${directionName(Number(s.slot.split("-")[0]))} ${s.slot.endsWith("small") ? "작게" : "크게"}`}</figcaption></figure>)}</div><button disabled={pending} onClick={() => void upload()}>{pending ? "올리고 있어요" : "올리기"}</button><button disabled={pending} className="ghost" onClick={() => void begin()}>다시 찍기</button></>}
      {stage !== "idle" && <button className="ghost" disabled={pending} onClick={() => { stop(); clear(); setStage("idle"); }}>취소</button>}
    </>}
  </main>;
}
function Rings({ capture: c, frame: f }: { capture: Capture; frame: Frame }) {
  const at = (angle: number, radius: number) => ringPoint(angle, radius, c.rear);
  const mag = Math.hypot(f.x, f.y), radius = mag < .12 ? 85 * mag / .12 : mag < .25 ? 85 + (mag - .12) / .13 * 25 : 110 + Math.min((mag - .25) / .45, 1) * 35;
  const dot = at(Math.atan2(-f.y, f.x), radius), star = f.target && at(f.target.bin * Math.PI / 6, f.target.level ? 120 : 97);
  return <svg viewBox="0 0 320 320" className="face-rings" aria-label="정면 6장과 방향 24칸 촬영 게이지">
    {[0, 1].flatMap(level => Array.from({ length: 12 }, (_, bin) => { const r = 92 + level * 25, a = bin * Math.PI / 6, start = at(a - .22, r), end = at(a + .22, r); return <path key={`${bin}-${level}`} d={`M${start.x},${start.y} A${r},${r} 0 0 ${c.rear ? 1 : 0} ${end.x},${end.y}`} stroke={c.slots.has(slotKey({ bin, level })) ? "#4fc3b0" : "#ffffff55"} strokeWidth="6" strokeLinecap="round" fill="none" />; }))}
    <circle cx="160" cy="160" r="78" fill="none" stroke="#4fc3b0" strokeWidth="3" pathLength="6" strokeDasharray={`${c.centers} 6`} transform="rotate(-90 160 160)" />
    {star && <text x={star.x} y={star.y + 7} textAnchor="middle" fill="#ffd257" fontSize="24">★</text>}
    <circle cx={dot.x} cy={dot.y} r="6" fill="white" /><circle cx={dot.x} cy={dot.y} r="11" fill="none" stroke="#9be37a" strokeWidth="3" pathLength="1" strokeDasharray={`${f.fill} 1`} />
  </svg>;
}
