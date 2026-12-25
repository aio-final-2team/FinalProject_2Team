/* 화상 상담 녹음(12/24). 녹음기는 화상 방(Jitsi) 화면 안 스크립트(infra/jitsi/custom-config.js)에 있다.
   이 파일은 그 녹음기를 시작·멈추고, 몇 초마다 오는 조각을 이 기기(IndexedDB)에 모아 둔다.
   나가기·뒤로 가기·창 닫힘·인터넷 끊김에도 모아 둔 데까지(마지막 4초 안쪽 빼고)는 남고, 상담 화면이 모은 것을 올린다. */
import { useCallback, useEffect, useRef, useState } from "react";

type Ev = { yc: "rec"; ev: "ready" | "started" | "paused" | "stopped" | "chunk" | "error"; blob?: Blob; mime?: string; reason?: string };
type Row = { booking: string; blob: Blob };

const DB = "yc-call-rec", STORE = "chunks";
const mem = new Map<string, Blob[]>(); /* IndexedDB를 못 쓰는 창(사생활 보호 창 등)은 이 화면이 열린 동안만 둔다 */
let dbp: Promise<IDBDatabase> | null = null;
function db() {
  dbp ??= new Promise((ok, no) => {
    const r = indexedDB.open(DB, 1);
    r.onupgradeneeded = () => r.result.createObjectStore(STORE, { autoIncrement: true }).createIndex("booking", "booking");
    r.onsuccess = () => ok(r.result);
    r.onerror = () => no(r.error);
  });
  return dbp;
}
function tx<T>(mode: IDBTransactionMode, run: (s: IDBObjectStore) => IDBRequest<T> | void) {
  return db().then((d) => new Promise<T | undefined>((ok, no) => {
    const t = d.transaction(STORE, mode), r = run(t.objectStore(STORE));
    t.oncomplete = () => ok(r ? r.result : undefined);
    t.onerror = () => no(t.error);
  }));
}
const add = (booking: string, blob: Blob) => tx("readwrite", (s) => { s.add({ booking, blob } satisfies Row); })
  .catch(() => { mem.set(booking, [...(mem.get(booking) ?? []), blob]); });

/** 이 기기에 모아 두고 아직 올리지 않은 녹음. 없으면 null */
export async function savedRecording(booking: string): Promise<File | null> {
  const rows = await tx<Row[]>("readonly", (s) => s.index("booking").getAll(booking)).catch(() => undefined);
  const blobs = [...(rows ?? []).map((r) => r.blob), ...(mem.get(booking) ?? [])];
  if (!blobs.length) return null;
  const type = blobs[0].type || "audio/webm";
  return new File(blobs, `consult.${type.includes("mp4") ? "m4a" : "webm"}`, { type: type.split(";")[0] });
}
export async function clearRecording(booking: string) {
  mem.delete(booking);
  await tx("readwrite", (s) => {
    const c = s.index("booking").openKeyCursor(IDBKeyRange.only(booking));
    c.onsuccess = () => { if (c.result) { s.delete(c.result.primaryKey); c.result.continue(); } };
  }).catch(() => undefined);
}

/* 조각은 화상 화면이 닫히는 순간(뒤로 가기)에도 오므로 듣는 곳은 화면 밖 하나로 둔다 */
let active: { booking: string; origin: string } | null = null;
let writes: Promise<unknown> = Promise.resolve();
const waiters = new Set<(d: Ev) => void>();
let ready = false;
const readyWatch = new Set<() => void>();
if (typeof window !== "undefined") window.addEventListener("message", (e: MessageEvent) => {
  const d = e.data as Ev | null;
  if (!active || e.origin !== active.origin || !d || d.yc !== "rec") return;
  if (d.ev === "chunk" && d.blob) { const b = active.booking, blob = d.blob; writes = writes.then(() => add(b, blob)); return; }
  if (d.ev === "ready") { ready = true; readyWatch.forEach((f) => f()); }
  waiters.forEach((w) => w(d));
});

/* 화상 화면이 아직 열리는 중이면 잠깐 기다린다 */
const whenReady = (ms: number) => new Promise<boolean>((ok) => {
  if (ready) return ok(true);
  const done = () => { readyWatch.delete(done); window.clearTimeout(t); ok(ready); };
  const t = window.setTimeout(done, ms);
  readyWatch.add(done);
});
export type RecFail = "not-ready" | "blocked" | "unsupported" | "timeout";
/** 화상 방 안 녹음기. ready=false면 그 방에 녹음 스크립트가 없거나 아직 안 열린 것이다 */
export function useCallRecorder(frame: React.RefObject<HTMLIFrameElement | null>, booking: string, roomUrl: string) {
  const [isReady, setReady] = useState(false);
  const started = useRef(false);
  useEffect(() => {
    let origin = "";
    try { origin = new URL(roomUrl).origin; } catch { return; }
    active = { booking, origin }; ready = false; setReady(false);
    const onReady = () => setReady(true);
    readyWatch.add(onReady);
    const hello = window.setInterval(() => { if (ready) window.clearInterval(hello); else frame.current?.contentWindow?.postMessage({ yc: "rec", cmd: "hello" }, origin); }, 700);
    return () => { window.clearInterval(hello); readyWatch.delete(onReady); };
  }, [booking, roomUrl, frame]);
  const ask = useCallback((cmd: "start" | "pause" | "stop", want: Ev["ev"]) => new Promise<void>((ok, no) => {
    const win = frame.current?.contentWindow;
    if (!win || !active) return no("not-ready" satisfies RecFail);
    const done = (f: () => void) => { waiters.delete(w); window.clearTimeout(t); f(); };
    const w = (d: Ev) => { if (d.ev === want) done(ok); else if (d.ev === "error") done(() => no((d.reason === "blocked" ? "blocked" : "unsupported") satisfies RecFail)); };
    const t = window.setTimeout(() => done(() => no("timeout" satisfies RecFail)), 4000);
    waiters.add(w);
    win.postMessage({ yc: "rec", cmd }, active.origin);
  }), [frame]);
  return {
    ready: isReady,
    /** 처음 누르면 새로 녹음하고, 멈춘 뒤 다시 누르면 같은 녹음에 이어 붙는다 */
    /** 화상 화면이 아직 열리는 중이면 5초까지 기다린다. 녹음기가 없는 방이면 false */
    waitReady: () => whenReady(5000),
    start: () => ask("start", "started").then(() => { started.current = true; }),
    pause: () => ask("pause", "paused"),
    /** 녹음을 끝내고 마지막 조각까지 기기에 적는다. 녹음한 적이 있으면 true */
    stop: async () => {
      if (!started.current) return false;
      await ask("stop", "stopped").catch(() => undefined);
      await writes;
      return true;
    },
  };
}
