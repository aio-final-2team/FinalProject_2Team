/** 모델·wasm은 같은 출처에서 제공해요. 버전·해시를 고정하고 사진은 보내지 않아요. */
import { mkdir, copyFile, readFile, writeFile, readdir } from "node:fs/promises";
import { createHash } from "node:crypto";
const dir = new URL("../public/face-model/", import.meta.url);
await mkdir(new URL("wasm/", dir), { recursive: true });
const wasm = new URL("../node_modules/@mediapipe/tasks-vision/wasm/", import.meta.url);
for (const file of await readdir(wasm)) if (file.startsWith("vision_wasm_internal.")) await copyFile(new URL(file, wasm), new URL(`wasm/${file}`, dir));
const target = new URL("face_landmarker.task", dir), sha = "64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff";
let data = await readFile(target).catch(() => null);
if (!data || createHash("sha256").update(data).digest("hex") !== sha) {
  const response = await fetch("https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task", { signal: AbortSignal.timeout(60_000) });
  if (!response.ok) throw new Error("얼굴 모델을 받지 못했어요");
  data = Buffer.from(await response.arrayBuffer());
  if (createHash("sha256").update(data).digest("hex") !== sha) throw new Error("얼굴 모델 해시가 달라요");
  await writeFile(target, data);
}
