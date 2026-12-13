// No inline scripts (CSP). Every feature here is an extra: the pages work without JavaScript.
// confirm dialogs · offline shell · install button · camera + photo shrink · share · shared-in files · phone alerts · voice
(function () {
  "use strict";

  // "Are you sure?" on buttons with data-confirm
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-confirm]");
    if (b && !window.confirm(b.getAttribute("data-confirm"))) { e.preventDefault(); }
  });

  var swReady = "serviceWorker" in navigator
    ? navigator.serviceWorker.register("/sw.js").then(function () { return navigator.serviceWorker.ready; })
    : Promise.reject(new Error("no service worker"));
  swReady.catch(function () {});

  function toast(text) {
    if (!text) { return; }
    var d = document.createElement("div");
    d.className = "toast"; d.setAttribute("role", "status"); d.textContent = text;
    document.body.appendChild(d);
    setTimeout(function () { d.remove(); }, 2500);
  }

  // ---- Install (Android Chrome shows its own prompt only sometimes; this button asks any time) ----
  var installEvent = null;
  var installCard = document.getElementById("install");
  var standalone = window.matchMedia && window.matchMedia("(display-mode: standalone)").matches;
  window.addEventListener("beforeinstallprompt", function (e) {
    e.preventDefault();
    installEvent = e;
    if (installCard && !standalone) { installCard.hidden = false; }
  });
  window.addEventListener("appinstalled", function () { if (installCard) { installCard.hidden = true; } });
  document.addEventListener("click", function (e) {
    if (!e.target.closest("[data-install]") || !installEvent) { return; }
    installEvent.prompt();
    installEvent.userChoice.finally(function () { installEvent = null; if (installCard) { installCard.hidden = true; } });
  });

  // ---- Camera button next to photo inputs (input keeps working as a normal file picker) ----
  document.querySelectorAll("input[type=file][data-camera]").forEach(function (input) {
    var b = document.createElement("button");
    b.type = "button"; b.className = "alt block camera"; b.textContent = input.getAttribute("data-camera");
    input.parentNode.insertBefore(b, input);
    b.addEventListener("click", function () {
      var accept = input.getAttribute("accept");
      input.setAttribute("capture", "environment");
      input.setAttribute("accept", "image/*");
      input.click();
      setTimeout(function () {  // back to "any file" for the next tap
        input.removeAttribute("capture");
        if (accept) { input.setAttribute("accept", accept); } else { input.removeAttribute("accept"); }
      }, 0);
    });
  });

  // ---- Shrink big photos before upload: cheap phones take 8-12 MB photos, slow 4G uploads them ----
  var SHRINK_OVER = 1.5 * 1024 * 1024, MAX_SIDE = 2000;
  function shrink(file) {
    if (!/^image\/(jpeg|png|webp)$/.test(file.type) || file.size <= SHRINK_OVER || !window.createImageBitmap) {
      return Promise.resolve(file);
    }
    return createImageBitmap(file).then(function (img) {
      var scale = Math.min(1, MAX_SIDE / Math.max(img.width, img.height));
      var c = document.createElement("canvas");
      c.width = Math.round(img.width * scale); c.height = Math.round(img.height * scale);
      c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
      return new Promise(function (ok) { c.toBlob(ok, "image/jpeg", 0.85); });
    }).then(function (blob) {
      if (!blob || blob.size >= file.size) { return file; }
      return new File([blob], file.name.replace(/\.\w+$/, "") + ".jpg", { type: "image/jpeg" });
    }).catch(function () { return file; });
  }
  function setFile(input, file) {
    try { var dt = new DataTransfer(); dt.items.add(file); input.files = dt.files; return true; } catch (e) { return false; }
  }
  document.querySelectorAll("input[type=file][data-shrink]").forEach(function (input) {
    input.addEventListener("change", function () {
      var file = input.files && input.files[0];
      if (!file) { return; }
      var buttons = input.form ? input.form.querySelectorAll("button") : [];
      buttons.forEach(function (x) { x.disabled = true; });
      shrink(file).then(function (small) { if (small !== file) { setFile(input, small); } })
        .finally(function () { buttons.forEach(function (x) { x.disabled = false; }); });
    });
  });

  // ---- Share: links (Android share sheet; else copy) and posters/videos as files (WhatsApp Status) ----
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-share-url]");
    if (b && navigator.share) {
      e.preventDefault();
      navigator.share({ title: b.getAttribute("data-share-title") || "", text: b.getAttribute("data-share-text") || "",
                        url: b.getAttribute("data-share-url") }).catch(function () {});
    } else if (b && navigator.clipboard && b.hasAttribute("data-copied")) {
      e.preventDefault();
      navigator.clipboard.writeText(b.getAttribute("data-share-url")).then(function () { toast(b.getAttribute("data-copied")); });
    }
    var f = e.target.closest("[data-share-file]");
    if (f && navigator.canShare) {
      e.preventDefault();
      fetch(f.getAttribute("data-share-file"), { credentials: "same-origin" }).then(function (r) {
        if (!r.ok) { throw new Error(r.status); }
        return r.blob();
      }).then(function (blob) {
        var ext = { "image/png": ".png", "image/jpeg": ".jpg", "video/mp4": ".mp4" }[blob.type] || "";
        var file = new File([blob], (f.getAttribute("data-name") || "bizsaathi") + ext, { type: blob.type });
        if (!navigator.canShare({ files: [file] })) { throw new Error("cannot share files"); }
        return navigator.share({ files: [file], text: f.getAttribute("data-share-text") || "" });
      }).catch(function (err) {
        if (!err || err.name !== "AbortError") { window.location.href = f.getAttribute("href"); }  // download instead
      });
    }
  });

  // ---- A file shared in from another app (sw.js kept it): hand it to the forms on /app/share-in ----
  var shareCard = document.getElementById("share-in");
  if (shareCard && window.caches) {
    caches.open("bizsaathi-share").then(function (c) {
      return c.match("/shared-file").then(function (r) {
        c.delete("/shared-file");  // read once: the file lives only in this page from now on
        if (!r) { return null; }
        return r.blob().then(function (blob) {
          return new File([blob], decodeURIComponent(r.headers.get("X-Name") || "shared"), { type: blob.type });
        });
      });
    }).then(function (file) {
      var inputs = shareCard.querySelectorAll("[data-shared-file]");
      if (!file || !inputs.length) { document.getElementById("share-missing").hidden = false; return; }
      return shrink(file).then(function (small) {
        var ok = true;
        inputs.forEach(function (i) { ok = setFile(i, small) && ok; });
        if (!ok) { document.getElementById("share-missing").hidden = false; return; }
        var name = document.getElementById("share-name");
        name.textContent = "📎 " + small.name; name.hidden = false;
        document.getElementById("share-choices").hidden = false;
      });
    }).catch(function () { document.getElementById("share-missing").hidden = false; });
  }

  // ---- Phone alerts (Web Push). Owner only; the server sends nothing until this phone says yes ----
  var alerts = document.getElementById("alerts");
  if (alerts) {
    var msg = alerts.querySelector("[data-alerts-msg]");
    var on = alerts.querySelector("[data-alerts-on]"), off = alerts.querySelector("[data-alerts-off]");
    var say = function (key) { msg.textContent = alerts.getAttribute("data-" + key); msg.hidden = false; };
    var post = function (path, fields) {
      fields.csrf = alerts.getAttribute("data-csrf");
      return fetch(path, { method: "POST", credentials: "same-origin", body: new URLSearchParams(fields) })
        .then(function (r) { if (!r.ok) { throw new Error(r.status); } });
    };
    var keyBytes = function (b64) {
      var s = atob((b64 + "===".slice((b64.length + 3) % 4)).replace(/-/g, "+").replace(/_/g, "/"));
      return Uint8Array.from(s, function (ch) { return ch.charCodeAt(0); });
    };
    var show = function (sub) { on.hidden = !!sub; off.hidden = !sub; if (sub) { say("done"); } };
    if (!("PushManager" in window) || !("Notification" in window)) {
      say("unsupported");
    } else {
      swReady.then(function (reg) {
        return reg.pushManager.getSubscription().then(function (sub) {
          if (Notification.permission === "denied") { say("blocked"); on.hidden = false; return; }
          show(sub);
          if (sub) {  // keep the server in step (new login on this phone, or keys rotated by the browser)
            var k = sub.toJSON().keys || {};
            post("/app/push/subscribe", { endpoint: sub.endpoint, p256dh: k.p256dh || "", auth: k.auth || "" }).catch(function () {});
          }
          on.addEventListener("click", function () {
            on.disabled = true;
            Notification.requestPermission().then(function (p) {
              if (p !== "granted") { say("blocked"); return; }
              return reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: keyBytes(alerts.getAttribute("data-key")) })
                .then(function (s) {
                  var k = s.toJSON().keys || {};
                  return post("/app/push/subscribe", { endpoint: s.endpoint, p256dh: k.p256dh || "", auth: k.auth || "" })
                    .then(function () { show(s); });
                });
            }).catch(function () { say("unsupported"); }).finally(function () { on.disabled = false; });
          });
          off.addEventListener("click", function () {
            reg.pushManager.getSubscription().then(function (s) {
              if (!s) { show(null); return; }
              return post("/app/push/unsubscribe", { endpoint: s.endpoint }).catch(function () {})
                .then(function () { return s.unsubscribe(); }).then(function () { show(null); msg.hidden = true; });
            });
          });
        });
      }).catch(function () { say("unsupported"); });
    }
  }
  // ---- Voice commands: 🎤 in the header. The browser turns speech into text; the server decides what it means
  // and never saves anything without a Yes on the next screen. No speech support -> the link opens /app/voice.
  var voiceForm = document.getElementById("voice");
  var Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (voiceForm && !Recognition) {
    document.querySelectorAll("[data-voice-unsupported]").forEach(function (p) { p.hidden = false; });
  }
  if (voiceForm && Recognition) {
    var vStatus = voiceForm.querySelector(".voice-status"), vText = voiceForm.querySelector(".voice-text");
    var vLang = voiceForm.querySelector("[data-voice-lang]"), rec = null, sent = false;
    var saved = null;
    try { saved = localStorage.getItem("bs-voice-lang"); } catch (e) { saved = null; }
    vLang.value = saved || voiceForm.getAttribute("data-lang");
    var vSay = function (key) { vStatus.textContent = voiceForm.getAttribute("data-" + key); };
    var vClose = function () { voiceForm.hidden = true; voiceForm.classList.remove("on"); if (rec) { try { rec.abort(); } catch (e) {} } rec = null; };
    var vStart = function () {
      sent = false; vText.textContent = ""; vSay("listening");
      voiceForm.hidden = false; voiceForm.classList.add("on");
      rec = new Recognition();
      rec.lang = vLang.value; rec.interimResults = true; rec.maxAlternatives = 1; rec.continuous = false;
      var finalText = "";
      rec.onresult = function (ev) {
        var interim = "";
        for (var i = ev.resultIndex; i < ev.results.length; i++) {
          if (ev.results[i].isFinal) { finalText += ev.results[i][0].transcript; } else { interim += ev.results[i][0].transcript; }
        }
        vText.textContent = (finalText + " " + interim).trim();
      };
      rec.onerror = function (ev) {
        voiceForm.classList.remove("on");
        vSay(ev.error === "not-allowed" || ev.error === "service-not-allowed" ? "no-mic" : "no-speech");
      };
      rec.onend = function () {
        rec = null;
        voiceForm.classList.remove("on");
        var said = (finalText || vText.textContent).trim();
        if (said && !sent) {
          sent = true; vSay("working");
          voiceForm.querySelector("[name=text]").value = said.slice(0, 200);
          voiceForm.submit();
        } else if (!said && !voiceForm.hidden && vStatus.textContent === voiceForm.getAttribute("data-listening")) {
          vSay("no-speech");
        }
      };
      try { rec.start(); } catch (e) { vSay("no-mic"); }
    };
    vLang.addEventListener("change", function () {
      try { localStorage.setItem("bs-voice-lang", vLang.value); } catch (e) {}
      if (rec) { rec.onend = null; try { rec.abort(); } catch (e) {} }
      vStart();
    });
    document.addEventListener("click", function (e) {
      if (e.target.closest("[data-voice-start]")) { e.preventDefault(); vStart(); return; }
      if (e.target.closest("[data-voice-stop]")) { if (rec) { rec.stop(); } else { vClose(); } return; }
      if (e.target === voiceForm) { vClose(); }  // tap outside the box
    });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !voiceForm.hidden) { vClose(); } });
  }
})();
