// [TEST] 크롬 두 개(담임=앱 화면 안 iframe, 보호자=Jitsi 바로)로 상담 녹음이 두 소리를 다 담는지 본다
const { chromium } = require(process.env.PLAYWRIGHT || "playwright-core");
const http = require("http");
const fs = require("fs");
const ROOM = "ycrectest" + Date.now() % 100000;
const JITSI = process.env.JITSI || "http://localhost:18180";
const OUT = process.argv[2] || "out.webm";
const DIR = process.env.WAV_DIR || __dirname;
const CHROME = process.env.CHROME || "/usr/bin/google-chrome";
const HASH = "#config.disableDeepLinking=true&config.toolbarButtons=%5B%22microphone%22%2C%22camera%22%5D";
const extraNoGesture = process.env.NOGESTURE === "1";
const parentHtml = `<!doctype html><meta charset=utf-8><body><button id=go>녹음 시작</button>
<iframe id=f src="${JITSI}/${ROOM}${HASH}" allow="camera; microphone; autoplay" style="width:800px;height:500px"></iframe>
<script>
window.log=[];window.chunks=[];window.mime="";
const f=document.getElementById('f');
addEventListener('message',e=>{const d=e.data;if(!d||d.yc!=='rec')return;log.push(d.ev+(d.reason?':'+d.reason:''));if(d.ev==='chunk')chunks.push(d.blob);if(d.ev==='started')mime=d.mime;});
window.cmd=c=>f.contentWindow.postMessage({yc:'rec',cmd:c},'*');
window.dump=async()=>{const b=new Blob(chunks,{type:mime});const buf=new Uint8Array(await b.arrayBuffer());let s='';for(let i=0;i<buf.length;i+=8192)s+=String.fromCharCode.apply(null,buf.subarray(i,i+8192));return btoa(s);};
document.getElementById('go').onclick=()=>cmd('start');
</script>`;
const srv = http.createServer((q, r) => { r.writeHead(200, { "content-type": "text/html; charset=utf-8" }); r.end(parentHtml); }).listen(18190, "127.0.0.1");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
(async () => {
  const args = (wav) => ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", `--use-file-for-fake-audio-capture=${wav}`, "--no-sandbox", ...(process.env.AP ? ["--autoplay-policy=" + process.env.AP] : [])];
  const t = await chromium.launch({ executablePath: CHROME, headless: true, args: args(DIR + "/" + (process.env.TW || "teacher.wav") + "") });
  const g = await chromium.launch({ executablePath: CHROME, headless: true, args: args(DIR + "/" + (process.env.GW || "guardian.wav") + "") });
  const gp = await (await g.newContext({ permissions: ["microphone", "camera"] })).newPage();
  await gp.goto(`${JITSI}/${ROOM}${HASH}`);
  const tp = await (await t.newContext({ permissions: ["microphone", "camera"] })).newPage();
  await tp.goto("http://127.0.0.1:18190/");
  await sleep(12000);
  const tf = tp.frames().find((x) => x.url().includes("18180"));
  const localAudio = (fr) => fr.evaluate(() => APP.store.getState()["features/base/tracks"].filter((t) => t.local && t.mediaType === "audio" && !t.muted).length);
  console.log("마이크 켜진 채 입장", "담임", await localAudio(tf), "보호자", await localAudio(gp));
  await tp.evaluate(() => cmd("hello"));
  await sleep(500);
  if (extraNoGesture) await tp.evaluate(() => cmd("start")); else await tp.click("#go");
  await sleep(8000);
  if (process.env.REJOIN === "1") { console.log("보호자 끊김 8s"); await gp.reload(); await sleep(14000); console.log("보호자 다시 들어옴 ~22s"); }
  else await sleep(2000);
  await tp.evaluate(() => cmd("pause"));
  await sleep(4000);
  await tp.evaluate(() => cmd("start"));
  await sleep(8000);
  await tp.evaluate(() => cmd("stop"));
  await sleep(1500);
  const log = await tp.evaluate(() => ({ log: window.log.filter((x) => x !== "chunk"), chunks: window.chunks.length, mime: window.mime }));
  console.log(JSON.stringify(log));
  const b64 = await tp.evaluate(() => dump());
  fs.writeFileSync(OUT, Buffer.from(b64, "base64"));
  console.log("bytes", fs.statSync(OUT).size);
  await t.close(); await g.close(); srv.close();
})().catch((e) => { console.error(e); process.exit(1); });
