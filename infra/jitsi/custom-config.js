/* 들어가기 전 화면 없이 마이크·카메라를 켠 채 바로 들어가요. 앱 주소(#config.prejoinConfig.enabled)로 끄면 Jitsi가 마이크를 끈 채 들어가요 */
config.prejoinConfig = Object.assign({}, config.prejoinConfig, { enabled: false });
/* 앱은 한국어만 써요. 방 화면의 안내는 한국어로 띄우고, 위에 뜨던 방 이름(영문·숫자)은 숨겨요.
   브라우저 언어를 따라가지 않게 custom-interface_config.js도 같이 둬요(README '값') */
config.defaultLanguage = "ko";
config.hideConferenceSubject = true;
/* 유치온 상담 녹음. ~/.jitsi-meet-cfg/web/custom-config.js에 두면 Jitsi가 config.js 끝에 붙여요(README '녹음').
   앱 화면 안(iframe)에서만 움직이고, 앱이 보낸 시작·멈춤에 따라 방 안의 소리(내 마이크+상대)를 하나로 섞어 녹음해요.
   녹음 조각은 몇 초마다 시킨 앱 화면에만 보내요. 서버에는 아무것도 남기지 않아요. */
(function () {
  if (window.parent === window) return;
  var rec = null, ctx = null, dest = null, owner = null, linked = {}, unsub = null;
  function post(m) { m.yc = "rec"; window.parent.postMessage(m, owner || "*"); }
  function tracks() { var s = window.APP && APP.store && APP.store.getState(); return (s && s["features/base/tracks"]) || []; }
  function link() {
    tracks().forEach(function (t) {
      var ms = t.mediaType === "audio" && t.jitsiTrack && t.jitsiTrack.getOriginalStream && t.jitsiTrack.getOriginalStream();
      if (!ms || linked[ms.id] || !ms.getAudioTracks().length) return;
      try { linked[ms.id] = ctx.createMediaStreamSource(ms); linked[ms.id].connect(dest); } catch (e) { /* 다음 변화 때 다시 봐요 */ }
    });
  }
  function fail(reason) { post({ ev: "error", reason: reason }); }
  function start() {
    if (rec) { if (rec.state === "paused") rec.resume(); return post({ ev: "started", mime: rec.mimeType }); }
    if (!window.MediaRecorder || !(window.AudioContext || window.webkitAudioContext)) return fail("unsupported");
    ctx = new (window.AudioContext || window.webkitAudioContext)();
    dest = ctx.createMediaStreamDestination();
    link();
    unsub = APP.store.subscribe(link);
    var mime = ["audio/webm;codecs=opus", "audio/mp4", "audio/webm"].filter(function (m) { return MediaRecorder.isTypeSupported(m); })[0];
    try { rec = new MediaRecorder(dest.stream, { mimeType: mime, audioBitsPerSecond: 32000 }); } catch (e) { return fail("unsupported"); }
    rec.ondataavailable = function (e) { if (e.data && e.data.size) post({ ev: "chunk", blob: e.data }); };
    rec.onstop = function () { post({ ev: "stopped" }); };
    (ctx.state === "running" ? Promise.resolve() : ctx.resume()).then(function () {
      if (ctx.state !== "running") { rec = null; return fail("blocked"); }
      rec.start(4000);
      post({ ev: "started", mime: rec.mimeType });
    }, function () { rec = null; fail("blocked"); });
  }
  function stop() {
    if (!rec) return post({ ev: "stopped" });
    if (rec.state !== "inactive") rec.stop();
    if (unsub) unsub();
    var c = ctx; rec = null; ctx = null; linked = {};
    setTimeout(function () { c && c.close(); }, 500);
  }
  window.addEventListener("message", function (e) {
    var d = e.data;
    if (e.source !== window.parent || !d || d.yc !== "rec") return;
    if (owner && e.origin !== owner) return;
    owner = e.origin;
    if (d.cmd === "hello") post({ ev: "ready" });
    else if (d.cmd === "start") start();
    else if (d.cmd === "pause") { if (rec && rec.state === "recording") { rec.requestData(); rec.pause(); } post({ ev: "paused" }); }
    else if (d.cmd === "stop") stop();
  });
  /* 회의 화면이 닫힐 때 남은 조각을 마저 보내요 */
  window.addEventListener("pagehide", function () { if (rec && rec.state !== "inactive") rec.stop(); });
})();
