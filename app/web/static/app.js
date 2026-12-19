// No inline scripts (CSP). Every feature here is an extra: the pages work without JavaScript.
// confirm dialogs · offline shell · install button · camera + photo shrink · video -> rack pictures · share · shared-in files · phone alerts · voice
(function () {
  "use strict";

  // Opened from the Google Play app (android/: a Trusted Web Activity)? Play's payments policy doesn't allow
  // selling the plan with our own payment page inside the Play app, so [data-buy] parts are hidden there and
  // [data-play-note] shown. The app opens /app?twa=1 and Chrome passes android-app:// as the referrer; the
  // flag lives in this tab's sessionStorage only, so the same phone's Chrome browser still shows the plans.
  try {
    if (/[?&]twa=1/.test(location.search) || document.referrer.indexOf("android-app://in.bizsaathi.app") === 0) {
      sessionStorage.setItem("bs-play", "1");
    }
    if (sessionStorage.getItem("bs-play") === "1") {
      document.documentElement.classList.add("in-play");
      document.querySelectorAll("[data-buy]").forEach(function (el) { el.hidden = true; });
      document.querySelectorAll("[data-play-note]").forEach(function (el) { el.hidden = false; });
    }
  } catch (err) { /* storage blocked: show the page as it is */ }

  // "Are you sure?" on buttons with data-confirm
  document.addEventListener("click", function (e) {
    var b = e.target.closest("[data-confirm]");
    if (b && !window.confirm(b.getAttribute("data-confirm"))) { e.preventDefault(); }
  });

  var swReady = "serviceWorker" in navigator
    ? navigator.serviceWorker.register("/sw.js").then(function () { return navigator.serviceWorker.ready; })
    : Promise.reject(new Error("no service worker"));
  swReady.catch(function () {});

  // Toasts: the "Saved" message after a Save (made by the server, data-toast) and short notes made here. Each one
  // slides up above the tabs, goes by itself after a few seconds (longer for long text) and has ✕ to close it now.
  function hideToast(d) {
    if (!d || d.classList.contains("out")) { return; }
    d.classList.add("out");
    setTimeout(function () { d.remove(); }, 260);
  }
  function keepToast(d) {
    var text = d.textContent || "";
    var timer = setTimeout(function () { hideToast(d); }, Math.min(9000, 3500 + text.length * 40));
    d.addEventListener("click", function (e) {
      if (e.target.closest("[data-toast-x]")) { clearTimeout(timer); hideToast(d); }
    });
  }
  function toast(text) {
    if (!text) { return; }
    document.querySelectorAll(".toast").forEach(hideToast);
    var d = document.createElement("div");
    d.className = "toast toast-info"; d.setAttribute("role", "status");
    var m = document.createElement("span"); m.className = "toast-m"; m.textContent = text;
    d.appendChild(m);
    document.body.appendChild(d);
    keepToast(d);
  }
  document.querySelectorAll("[data-toast]").forEach(keepToast);

  // A refusal that comes back after a redirect (e.g. "Please enter a 10-digit mobile number" on Staff) shows the form
  // empty again. What was typed is kept in this tab for a minute when a form is sent, and put back into the same
  // form's empty boxes if the next page says it was not saved. Never passwords, hidden fields, files or ticks.
  var KEEP = "bs-typed";
  var keepable = function (el) {
    var t = (el.type || "").toLowerCase();
    return el.name && el.name !== "csrf" && ["hidden", "password", "file", "checkbox", "radio", "submit", "button"].indexOf(t) < 0;
  };
  document.addEventListener("submit", function (e) {
    var f = e.target;
    if (!f || (f.getAttribute("method") || "get").toLowerCase() !== "post" || f.enctype === "multipart/form-data") { return; }
    var vals = {};
    Array.prototype.forEach.call(f.elements, function (el) { if (keepable(el) && el.value) { vals[el.name] = el.value; } });
    try { sessionStorage.setItem(KEEP, JSON.stringify({a: f.getAttribute("action") || "", at: Date.now(), v: vals})); } catch (err) {}
  });
  (function () {
    var saved = null;
    try { saved = JSON.parse(sessionStorage.getItem(KEEP) || "null"); sessionStorage.removeItem(KEEP); } catch (err) {}
    if (!saved || Date.now() - saved.at > 60000 || !document.querySelector("[data-error]")) { return; }
    document.querySelectorAll("main form[method=post]").forEach(function (f) {
      if ((f.getAttribute("action") || "") !== saved.a) { return; }
      Array.prototype.forEach.call(f.elements, function (el) {
        if (keepable(el) && !el.value && saved.v[el.name] !== undefined && el.tagName !== "SELECT") { el.value = saved.v[el.name]; }
      });
    });
  })();

  // A Save that didn't work: the red box on top says why; when the server names the box at fault (data-field), that
  // box turns red with the same words under it, and the page scrolls to it so it is seen on a phone. Typing in it
  // takes the red off. Without a field the red box itself is scrolled to and read out.
  (function () {
    var box = document.querySelector("[data-error]");
    if (!box) { return; }
    var name = box.getAttribute("data-field");
    var field = null;
    if (name) {
      var all = document.querySelectorAll("main form [name]");
      for (var i = 0; i < all.length; i++) {
        if (all[i].name === name && all[i].type !== "hidden") { field = all[i]; break; }
      }
    }
    if (!field) { box.scrollIntoView({block: "center"}); box.focus({preventScroll: true}); return; }
    var msg = document.createElement("p");
    msg.className = "field-err"; msg.id = "err-" + name.replace(/[^\w-]/g, ""); msg.setAttribute("role", "alert");
    msg.textContent = box.querySelector("[data-error-text]").textContent;
    field.parentNode.insertBefore(msg, field.nextSibling);
    var fold = field.closest("details");
    if (fold) { fold.open = true; }
    box.hidden = true;  // the same words now stand under the box at fault
    field.classList.add("invalid");
    field.setAttribute("aria-invalid", "true");
    field.setAttribute("aria-describedby", msg.id);
    var clear = function () {
      field.classList.remove("invalid"); field.removeAttribute("aria-invalid"); field.removeAttribute("aria-describedby");
      msg.remove(); field.removeEventListener("input", clear); field.removeEventListener("change", clear);
    };
    field.addEventListener("input", clear); field.addEventListener("change", clear);
    field.scrollIntoView({block: "center"});
    try { field.focus({preventScroll: true}); } catch (e) { field.focus(); }
  })();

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

  // ---- Camera (and video) buttons next to photo inputs (input keeps working as a normal file picker) ----
  function captureButton(input, label, type) {
    var b = document.createElement("button");
    b.type = "button"; b.className = "alt block camera"; b.textContent = label;
    input.parentNode.insertBefore(b, input);
    b.addEventListener("click", function () {
      var accept = input.getAttribute("accept");
      input.setAttribute("capture", "environment");
      input.setAttribute("accept", type);
      input.click();
      setTimeout(function () {  // back to "any file" for the next tap
        input.removeAttribute("capture");
        if (accept) { input.setAttribute("accept", accept); } else { input.removeAttribute("accept"); }
      }, 0);
    });
  }
  document.querySelectorAll("input[type=file][data-camera]").forEach(function (input) {
    captureButton(input, input.getAttribute("data-camera"), "image/*");
    if (input.hasAttribute("data-video")) { captureButton(input, input.getAttribute("data-video"), "video/*"); }
  });

  // ---- Video and live camera -> still pictures (frames) put into the photo field as the pages of one bill.
  // Only pictures are uploaded (a video is far too big for slow 4G); the server is told they came from one video.
  var FRAMES = 6, FRAME_SIDE = 1600;
  function frameFile(source, w, h, n) {
    var scale = Math.min(1, FRAME_SIDE / Math.max(w, h));
    var c = document.createElement("canvas");
    c.width = Math.round(w * scale); c.height = Math.round(h * scale);
    c.getContext("2d").drawImage(source, 0, 0, c.width, c.height);
    return new Promise(function (ok) { c.toBlob(ok, "image/jpeg", 0.82); }).then(function (blob) {
      if (!blob) { throw new Error("no frame"); }
      return new File([blob], "frame-" + n + ".jpg", { type: "image/jpeg" });
    });
  }
  function videoFrames(file) {
    return new Promise(function (ok, fail) {
      var url = URL.createObjectURL(file), vid = document.createElement("video"), out = [], i = 0, times = [];
      var finished = false, guard = setTimeout(function () { done(out.length ? null : new Error("slow")); }, 45000);
      var done = function (err) {
        if (finished) { return; }
        finished = true; clearTimeout(guard); vid.removeAttribute("src"); URL.revokeObjectURL(url);
        if (err && !out.length) { fail(err); } else { ok(out); }
      };
      var started = false;
      function start() {  // after the first picture is decoded: seeking earlier never fires "seeked" on some phones
        var d = vid.duration;
        if (started || !vid.videoWidth) { return; }
        if (!isFinite(d) || d <= 0) { vid.currentTime = 1e9; return; }  // Android recordings without a length yet
        started = true;
        for (var k = 0; k < FRAMES; k++) { times.push(d * (k + 0.5) / FRAMES); }
        vid.currentTime = times[0];
      }
      vid.muted = true; vid.playsInline = true; vid.preload = "auto";
      vid.onerror = function () { done(new Error("video")); };
      vid.onloadeddata = start;
      vid.ondurationchange = function () { if (!started && isFinite(vid.duration) && vid.currentTime > 0) { vid.currentTime = 0; start(); } };
      vid.onseeked = function () {
        if (!started) { if (isFinite(vid.duration) && vid.duration > 0) { start(); } return; }
        frameFile(vid, vid.videoWidth, vid.videoHeight, i + 1).then(function (f) {
          out.push(f); i += 1;
          if (i < times.length) { vid.currentTime = times[i]; } else { done(); }
        }).catch(done);
      };
      vid.src = url;
      vid.load();
    });
  }
  document.querySelectorAll("[data-camera-tools]").forEach(function (box) {
    var form = box.closest("form"), input = document.getElementById(box.getAttribute("data-for"));
    var source = form ? form.querySelector("[data-source]") : null;
    if (!form || !input || !window.HTMLCanvasElement) { return; }
    box.hidden = false;
    var say = function (key, n) { toast((box.getAttribute("data-" + key) || "").replace("{n}", n)); };
    var vfile = box.querySelector("[data-video-file]");
    box.querySelector("[data-video-pick]").addEventListener("click", function () { vfile.click(); });
    vfile.addEventListener("change", function () {
      var f = vfile.files && vfile.files[0];
      if (!f) { return; }
      var buttons = form.querySelectorAll("button");
      buttons.forEach(function (x) { x.disabled = true; });
      videoFrames(f).then(function (frames) {
        if (source) { source.value = "video"; }
        input.bsAddPages(frames, true);
        say("frames", frames.length);
      }).catch(function () { say("no-video"); }).finally(function () {
        buttons.forEach(function (x) { x.disabled = false; }); vfile.value = "";
      });
    });
    var live = box.querySelector("[data-live-box]"), vid = box.querySelector("[data-live-video]");
    var count = box.querySelector("[data-live-count]"), stream = null, shots = 0;
    var stop = function () {
      if (stream) { stream.getTracks().forEach(function (t) { t.stop(); }); }
      stream = null; vid.srcObject = null; live.hidden = true;
    };
    var shoot = function () {
      if (!stream || !vid.videoWidth || shots >= FRAMES) { return Promise.resolve(); }
      return frameFile(vid, vid.videoWidth, vid.videoHeight, shots + 1).then(function (f) {
        shots += 1;
        if (source) { source.value = "video"; }
        input.bsAddPages([f], shots === 1);
        count.textContent = (box.getAttribute("data-count") || "{n}").replace("{n}", shots);
      });
    };
    box.querySelector("[data-live-open]").addEventListener("click", function () {
      if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { say("no-camera"); return; }
      navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" } }, audio: false })
        .then(function (s) { stream = s; shots = 0; count.textContent = ""; vid.srcObject = s; live.hidden = false; })
        .catch(function () { say("no-camera"); });
    });
    box.querySelector("[data-live-capture]").addEventListener("click", function () { shoot(); });
    box.querySelector("[data-live-read]").addEventListener("click", function () {
      (shots ? Promise.resolve() : shoot()).then(function () { return input.bsBusy; }).then(function () {
        stop();
        if (input.files && input.files.length) { input.required = false; form.submit(); }
      });
    });
    box.querySelector("[data-live-close]").addEventListener("click", stop);
    window.addEventListener("pagehide", stop);
  });
  // Places: the video itself, made small on the phone so it uploads on slow 4G and plays anywhere: played (muted)
  // into a canvas at most 480 px wide and recorded again at ~1 Mbit/s, the first 30 s only. Takes as long as the clip.
  var CLIP_SECONDS = 30, CLIP_SIDE = 480, CLIP_BITS = 1000000;
  function clipType() {
    if (!window.MediaRecorder || !MediaRecorder.isTypeSupported) { return ""; }
    return ["video/webm;codecs=vp9", "video/webm;codecs=vp8", "video/webm", "video/mp4"].filter(function (t) {
      return MediaRecorder.isTypeSupported(t);
    })[0] || "";
  }
  function smallVideo(file, say) {
    var type = clipType(), c = document.createElement("canvas");
    if (!type || !c.captureStream) { return Promise.resolve(null); }
    return new Promise(function (ok) {
      var url = URL.createObjectURL(file), vid = document.createElement("video"), parts = [], rec = null, raf = 0;
      var finished = false, guard = null, ticker = null;
      function done(f) {
        if (finished) { return; }
        finished = true; clearTimeout(guard); clearInterval(ticker); cancelAnimationFrame(raf);
        try { vid.pause(); } catch (e) { /* gone */ }
        vid.removeAttribute("src"); URL.revokeObjectURL(url); ok(f);
      }
      vid.muted = true; vid.playsInline = true; vid.preload = "auto";
      vid.onerror = function () { done(null); };
      vid.onloadeddata = function () {
        var w = vid.videoWidth, h = vid.videoHeight, scale = Math.min(1, CLIP_SIDE / Math.max(w, h));
        if (!w || !h) { done(null); return; }
        c.width = Math.round(w * scale / 2) * 2; c.height = Math.round(h * scale / 2) * 2;
        var g = c.getContext("2d"), long = Math.min(isFinite(vid.duration) ? vid.duration : CLIP_SECONDS, CLIP_SECONDS);
        try { rec = new MediaRecorder(c.captureStream(24), { mimeType: type, videoBitsPerSecond: CLIP_BITS }); }
        catch (e) { done(null); return; }
        rec.ondataavailable = function (e) { if (e.data && e.data.size) { parts.push(e.data); } };
        rec.onstop = function () {
          var blob = new Blob(parts, { type: type.split(";")[0] });
          done(blob.size ? new File([blob], "place." + (/mp4/.test(type) ? "mp4" : "webm"), { type: blob.type }) : null);
        };
        function draw() {
          g.drawImage(vid, 0, 0, c.width, c.height);
          if (vid.currentTime >= long || vid.ended) { if (rec.state === "recording") { rec.stop(); } return; }
          raf = requestAnimationFrame(draw);
        }
        vid.onended = function () { if (rec.state === "recording") { rec.stop(); } };
        g.drawImage(vid, 0, 0, c.width, c.height);
        rec.start(1000);
        vid.play().then(function () {
          draw();
          ticker = setInterval(function () { say(Math.max(Math.ceil(long - vid.currentTime), 0)); }, 4000);
        }).catch(function () { done(null); });
        guard = setTimeout(function () { if (rec.state === "recording") { rec.stop(); } }, (long + 20) * 1000);
      };
      vid.src = url; vid.load();
    });
  }
  // Videos recorded in the browser (WebM) carry no length, so the player can't seek: find it once by asking for the end
  function fixLength(v) {
    function go() {
      if (isFinite(v.duration)) { return; }
      v.addEventListener("durationchange", function back() {
        if (isFinite(v.duration)) { v.removeEventListener("durationchange", back); v.currentTime = 0; }
      });
      v.currentTime = 1e9;
    }
    if (v.readyState >= 1) { go(); } else { v.addEventListener("loadedmetadata", go, { once: true }); }
  }
  document.querySelectorAll("video.pvideo").forEach(fixLength);
  // Places page: a video picked in the photo field itself -> its frames (same as the video button on bill pages),
  // and, where the form has a [data-video-out] box, the small video too
  function dropClip(input) {
    var keep = input.form ? input.form.querySelector("[data-video-out]") : null;
    if (keep) { setFiles(keep, []); keep.bsClip = null; }
  }
  function expandVideos(input, files) {
    if (!input.hasAttribute("data-video-frames") || !files.some(isVideo)) { dropClip(input); return Promise.resolve(files); }
    toast(input.getAttribute("data-video-frames"));
    var source = input.form ? input.form.querySelector("[data-source]") : null, failed = false;
    return Promise.all(files.map(function (f) {
      return isVideo(f) ? videoFrames(f).catch(function () { failed = true; return []; }) : [f];
    })).then(function (parts) {
      var out = [].concat.apply([], parts);
      if (source) { source.value = out.length ? "video" : ""; }
      if (failed && input.hasAttribute("data-video-failed")) { toast(input.getAttribute("data-video-failed")); }
      var keep = input.form ? input.form.querySelector("[data-video-out]") : null, first = files.filter(isVideo)[0];
      if (!keep || !out.length || !first) { return out; }
      var making = input.getAttribute("data-video-making") || "";
      toast(making.replace("{n}", "…"));
      return smallVideo(first, function (n) { toast(making.replace("{n}", n)); }).then(function (clip) {
        setFiles(keep, clip ? [clip] : []);
        keep.bsClip = clip;
        toast(input.getAttribute(clip ? "data-video-ready" : "data-video-only-pics") || "");
        return out;
      });
    });
  }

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
  function setFiles(input, files) {
    try { var dt = new DataTransfer(); files.forEach(function (f) { dt.items.add(f); }); input.files = dt.files; return true; }
    catch (e) { return false; }
  }
  function isImage(f) { return /^image\//.test(f.type); }
  // Places: small pictures of what will be saved (a video shows as its 6 frames), so the owner sees it worked
  function thumbs(input, files) {
    var box = input.form ? input.form.querySelector("[data-thumbs]") : null;
    if (!box || !window.URL) { return; }
    box.querySelectorAll("img").forEach(function (im) { URL.revokeObjectURL(im.src); });
    box.textContent = "";
    var keep = input.form ? input.form.querySelector("[data-video-out]") : null;
    if (keep && keep.bsClip) {
      var v = document.createElement("video");
      v.src = URL.createObjectURL(keep.bsClip); v.controls = true; v.muted = true; v.playsInline = true;
      v.className = "pclip"; box.appendChild(v); fixLength(v);
    }
    files.filter(isImage).forEach(function (f) {
      var im = document.createElement("img");
      im.src = URL.createObjectURL(f); im.alt = ""; im.width = 72; im.height = 72;
      box.appendChild(im);
    });
    box.hidden = !box.children.length;
  }
  function isVideo(f) { return /^video\//.test(f.type); }
  // Several photos = pages of one bill: each pick (or camera shot) adds pages, up to 6; "Start again" clears them.
  document.querySelectorAll("input[type=file][data-shrink]").forEach(function (input) {
    var kept = [], MAX_PAGES = 6;
    var count = input.form ? input.form.querySelector("[data-pages-count]") : null;
    function show() {
      if (!count) { return; }
      count.hidden = kept.length < 2;
      count.textContent = (input.getAttribute("data-pages") || "{n}").replace("{n}", kept.length) + " ";
      var clear = document.createElement("button");
      clear.type = "button"; clear.className = "link"; clear.textContent = input.getAttribute("data-pages-clear") || "×";
      clear.addEventListener("click", function () { kept = []; setFiles(input, []); input.value = ""; dropClip(input); show(); thumbs(input, []); });
      count.appendChild(clear);
    }
    // video frames / live camera shots (below): replace = start a new set of pages
    input.bsAddPages = function (files, replace) {
      if (replace) { kept = []; }
      if (setFiles(input, files)) { input.dispatchEvent(new Event("change")); }
    };
    input.addEventListener("change", function () {
      var picked = Array.prototype.slice.call(input.files || []);
      if (!picked.length) { if (kept.length) { setFiles(input, kept); } return; }  // camera cancelled: keep pages
      var buttons = input.form ? input.form.querySelectorAll("button") : [];
      buttons.forEach(function (x) { x.disabled = true; });
      input.bsBusy = expandVideos(input, picked).then(function (files) { return Promise.all(files.map(shrink)); }).then(function (small) {
        var pages = input.hasAttribute("data-pages") && small.every(isImage) && kept.every(isImage)
          ? kept.concat(small).slice(0, MAX_PAGES) : small;
        if (pages.length !== picked.length || pages.some(function (f, i) { return f !== picked[i]; })) {
          if (!setFiles(input, pages)) { pages = picked; }
        }
        kept = input.hasAttribute("data-pages") ? pages : [];
        show();
        thumbs(input, Array.prototype.slice.call(input.files || []));
      }).finally(function () { buttons.forEach(function (x) { x.disabled = false; }); });
    });
  });

  // ---- Item picture: Take photo / From gallery pick a file and save it at once (no file box, no extra Save) ----
  document.querySelectorAll("form[data-photo-pick]").forEach(function (form) {
    var input = form.querySelector("input[type=file]"), buttons = form.querySelector("[data-pick-buttons]");
    var plain = form.querySelector("[data-pick-plain]");
    if (!input || !buttons || !plain) { return; }
    buttons.hidden = false; plain.hidden = true;
    buttons.addEventListener("click", function (e) {
      var b = e.target.closest("[data-pick]");
      if (!b) { return; }
      if (b.getAttribute("data-pick") === "camera") { input.setAttribute("capture", "environment"); }
      else { input.removeAttribute("capture"); }
      input.click();
    });
    var sent = false;
    input.addEventListener("change", function () {
      if (sent || !input.files || !input.files.length) { return; }
      sent = true;
      toast(form.getAttribute("data-saving-text") || "");
      buttons.querySelectorAll("button").forEach(function (x) { x.disabled = true; });
      setTimeout(function () {  // after data-shrink has started making the photo smaller
        Promise.resolve(input.bsBusy).catch(function () {}).then(function () {
          if (form.requestSubmit) { form.requestSubmit(); } else { form.submit(); }
        });
      }, 0);
    });
  });

  // ---- Share: links (Android share sheet; else copy) and posters/videos as files (WhatsApp Status) ----
  document.addEventListener("click", function (e) {
    if (e.target.closest("[data-print-page]")) { e.preventDefault(); window.print(); return; }  // card poster
    var th = e.target.closest("[data-card-theme] input[name=theme]");  // card colour: the preview follows at once
    if (th) {
      document.querySelectorAll(".vc-preview .vc").forEach(function (card) {
        card.className = card.className.replace(/\bt-[a-z]+\b/, "t-" + th.value);
      });
    }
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
        var ext = { "image/png": ".png", "image/jpeg": ".jpg", "video/mp4": ".mp4", "application/pdf": ".pdf" }[blob.type] || "";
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

  // ---- Customers from phone contacts (Contact Picker: Chrome on Android). Names + numbers go to the normal import
  // preview as tab-separated rows; nothing is saved before the owner taps Import now ----
  document.querySelectorAll("[data-contacts-form]").forEach(function (form) {
    var btn = form.querySelector("[data-pick-contacts]");
    if (!("contacts" in navigator) || !navigator.contacts.select) return;
    btn.hidden = false;
    form.querySelector("[data-pick-help]").hidden = false;
    form.querySelector("[data-no-picker]").hidden = true;
    var clean = function (s) { return String(s || "").replace(/[\t\r\n]+/g, " ").trim(); };
    btn.addEventListener("click", function () {
      navigator.contacts.select(["name", "tel", "email"], { multiple: true }).then(function (picked) {
        if (!picked || !picked.length) return;
        var rows = ["Name\tMobile\tEmail"];
        picked.forEach(function (c) {
          var name = clean((c.name || [])[0]), tels = c.tel || [];
          if (!name && !tels.length) return;
          rows.push([name, clean(tels.join(" / ")), clean((c.email || [])[0])].join("\t"));
        });
        if (rows.length < 2) return;
        form.querySelector("[name=pasted]").value = rows.join("\n");
        form.submit();
      }).catch(function () { /* the owner closed the picker */ });
    });
  });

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
  // ---- Voice: 🎤 in the header and the round button on every page. The browser turns speech into text (in the
  // language picked on the chips, remembered on this phone); the server says what it understood
  // (/app/voice/understand, reads only) and the owner taps Yes before anything opens. Opening a page changes
  // nothing, so that one goes on by itself after a moment. Nothing is ever saved from here: entries and bills open
  // their normal confirm screen / form. No speech support -> the links open /app/voice (type instead).
  var voiceForm = document.getElementById("voice");
  var Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (voiceForm && !Recognition) {
    document.querySelectorAll("[data-voice-unsupported]").forEach(function (p) { p.hidden = false; });
  }
  if (voiceForm && Recognition) {
    var vStatus = voiceForm.querySelector(".voice-status"), vLive = voiceForm.querySelector(".voice-live");
    var vResult = voiceForm.querySelector(".voice-result"), vEdit = voiceForm.querySelector("#voice-edit");
    var vSayEl = voiceForm.querySelector(".voice-say"), vLines = voiceForm.querySelector(".voice-lines");
    var vDone = voiceForm.querySelector(".voice-done"), vHint = voiceForm.querySelector(".voice-hint");
    var vYes = voiceForm.querySelector(".voice-yes");
    var chips = Array.prototype.slice.call(voiceForm.querySelectorAll("[data-voice-lang]"));
    var rec = null, autoGo = null, quiet = null, askTimer = null, asked = 0;
    var vKey = null;
    try { vKey = localStorage.getItem("bs-voice-key"); } catch (e) { vKey = null; }
    var pick = function (key) {
      var found = chips.filter(function (c) { return c.getAttribute("data-key") === key; })[0];
      if (!found) {  // first time: the shop's language
        var def = voiceForm.getAttribute("data-lang");
        found = chips.filter(function (c) { return c.getAttribute("data-voice-lang") === def; })[0] || chips[0];
      }
      chips.forEach(function (c) { c.setAttribute("aria-pressed", c === found ? "true" : "false"); });
      vKey = found.getAttribute("data-key");
      return found.getAttribute("data-voice-lang");
    };
    var vLangCode = pick(vKey);
    var vSay = function (key) { vStatus.textContent = voiceForm.getAttribute("data-" + key); };
    var stopTimers = function () { clearTimeout(autoGo); clearTimeout(quiet); clearTimeout(askTimer); autoGo = quiet = null; };
    var vClose = function () {
      stopTimers(); voiceForm.hidden = true; voiceForm.classList.remove("on");
      if (rec) { rec.onend = null; try { rec.abort(); } catch (e) {} } rec = null;
    };
    var listeningUi = function (on) {
      voiceForm.classList.toggle("on", on); vDone.hidden = !on; vHint.hidden = !on && !!vLive.textContent;
    };
    var showResult = function (d) {
      vResult.hidden = false;
      vSayEl.textContent = d.say || "";
      vSayEl.classList.toggle("error", !d.ok);
      vLines.textContent = "";
      (d.lines || []).forEach(function (t) { var li = document.createElement("li"); li.textContent = t; vLines.appendChild(li); });
      vYes.hidden = !d.ok;
      vStatus.textContent = "";
      if (d.ok && d.auto) {  // only opens a page: go on unless the owner touches something
        vSay("working");
        autoGo = setTimeout(function () { voiceForm.submit(); }, 1300);
      }
    };
    var understand = function (text) {
      stopTimers();
      var n = ++asked;
      vSay("checking");
      var data = new FormData();
      data.append("csrf", voiceForm.querySelector("[name=csrf]").value);
      data.append("text", text);
      fetch(voiceForm.getAttribute("data-understand"), { method: "POST", body: data, credentials: "same-origin" })
        .then(function (r) { if (!r.ok) { throw new Error("http " + r.status); } return r.json(); })
        .then(function (d) { if (n === asked) { showResult(d); } })
        .catch(function () { if (n === asked) { voiceForm.submit(); } });  // can't check: just do it (the next screen still asks)
    };
    var finish = function (said) {
      listeningUi(false);
      said = (said || "").trim();
      if (!said) { vSay("no-speech"); return; }
      var askForm = document.querySelector("[data-assistant-voice]");  // assistant page: ask it instead
      if (askForm) {
        vSay("working");
        askForm.querySelector("[name=text]").value = said.slice(0, 500);
        askForm.submit();
        return;
      }
      vEdit.value = said.slice(0, 500);
      understand(vEdit.value);
    };
    var vStart = function () {
      stopTimers();
      if (rec) { rec.onend = null; try { rec.abort(); } catch (e) {} rec = null; }
      vLive.textContent = ""; vResult.hidden = true; vSay("listening");
      voiceForm.hidden = false; listeningUi(true);
      var r = new Recognition();
      rec = r;
      // keep listening through short pauses while a list of goods is read out; stop ~2.5 s after the last word
      r.lang = vLangCode; r.interimResults = true; r.maxAlternatives = 1; r.continuous = true;
      var finalText = "", lastText = "";
      var wait = function (ms) { clearTimeout(quiet); quiet = setTimeout(function () { try { r.stop(); } catch (e) {} }, ms); };
      wait(9000);  // nothing said at all
      r.onresult = function (ev) {
        var interim = "";
        for (var i = ev.resultIndex; i < ev.results.length; i++) {
          if (ev.results[i].isFinal) { finalText += " " + ev.results[i][0].transcript; } else { interim += ev.results[i][0].transcript; }
        }
        lastText = (finalText + " " + interim).replace(/\s+/g, " ").trim();
        vLive.textContent = lastText;
        wait(2500);
      };
      r.onerror = function (ev) {
        if (ev.error === "no-speech" || ev.error === "aborted") { return; }
        stopTimers(); listeningUi(false);
        vSay(ev.error === "not-allowed" || ev.error === "service-not-allowed" ? "no-mic" : "no-speech");
        r.onend = null; rec = null;
      };
      r.onend = function () {
        clearTimeout(quiet);
        if (rec === r) { rec = null; }
        finish(finalText.trim() || lastText);
      };
      try { r.start(); } catch (e) { listeningUi(false); vSay("no-mic"); rec = null; }
    };
    chips.forEach(function (c) {
      c.addEventListener("click", function () {
        vLangCode = pick(c.getAttribute("data-key"));
        try { localStorage.setItem("bs-voice-key", vKey); } catch (e) {}
        vStart();  // listen again in the new language
      });
    });
    vEdit.addEventListener("input", function () {  // the owner corrects a word: check again
      clearTimeout(autoGo); clearTimeout(askTimer);
      askTimer = setTimeout(function () { if (vEdit.value.trim()) { understand(vEdit.value); } }, 700);
    });
    vResult.addEventListener("pointerdown", function (e) { if (!e.target.closest(".voice-yes")) { clearTimeout(autoGo); } });
    voiceForm.addEventListener("submit", function () { stopTimers(); vSay("working"); });
    document.addEventListener("click", function (e) {
      if (e.target.closest("[data-voice-start]")) { e.preventDefault(); vStart(); return; }
      if (voiceForm.hidden) { return; }
      if (e.target.closest("[data-voice-toggle]")) { if (rec) { rec.stop(); } else { vStart(); } return; }
      if (e.target.closest("[data-voice-stop]")) { if (rec) { rec.stop(); } else { vClose(); } return; }
      if (e.target.closest("[data-voice-again]")) { vStart(); return; }
      if (e.target.closest("[data-voice-close]") || e.target === voiceForm) { vClose(); }  // ✕ or tap outside
    });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !voiceForm.hidden) { vClose(); } });
  }
  // ---- Bill / purchase lines: price per unit after discount, item details and a selling price when an item is
  // picked, "+ Add line". Only shown to help the owner: the server works out every amount again on Save. ----
  function toPaise(s) {
    s = String(s || "").replace(/[₹,\s]/g, "").replace(/^rs\.?/i, "");
    if (!/^\d+(\.\d{1,2})?$/.test(s)) { return null; }
    var parts = s.split(".");
    return parseInt(parts[0], 10) * 100 + (parts[1] ? parseInt((parts[1] + "0").slice(0, 2), 10) : 0);
  }
  function rupees(p) { return p % 100 ? (p / 100).toFixed(2) : String(p / 100); }
  function exGst(p, g) { return g ? Math.round(p * 100 / (100 + g)) : p; }  // pricing.ex_gst
  function withGst(p, g) {  // pricing.with_gst: the price with GST, rounded to the nearest rupee
    if (!g) { return p; }
    return Math.floor((Math.round(p * (100 + g) / 100) + 50) / 100) * 100;
  }
  function addGst(p, g) {  // pricing.add_gst: a typed price before GST with GST added exactly
    if (!g) { return p; }
    var exact = Math.round(p * (100 + g) / 100), whole = Math.floor((exact + 50) / 100) * 100;
    return exGst(whole, g) === p ? whole : exact;
  }
  // "Sale rate before GST" and "Sale rate with GST" (item form): typing one fills the other from the GST % box;
  // a changed GST % keeps the price the shop keeps (data-keep) and works out the other
  document.querySelectorAll("form").forEach(function (form) {
    var ex = form.querySelector("[data-pair=ex]"), inc = form.querySelector("[data-pair=in]");
    if (!ex || !inc) { return; }
    var gBox = form.querySelector(ex.closest("[data-gstpair]").getAttribute("data-gst"));
    function g() { return gBox ? parseFloat(gBox.value || "0") || 0 : 0; }
    function fromEx() { var p = toPaise(ex.value); inc.value = p ? rupees(withGst(p, g())) : ""; }
    function fromIn() { var p = toPaise(inc.value); ex.value = p ? rupees(exGst(p, g())) : ""; }
    ex.addEventListener("input", fromEx);
    inc.addEventListener("input", fromIn);
    if (gBox) { gBox.addEventListener("input", function () { if (form.getAttribute("data-storeincl") === "1") { fromIn(); } else { fromEx(); } }); }
  });
  function inr(p) {
    return "₹" + (p / 100).toLocaleString("en-IN", { minimumFractionDigits: p % 100 ? 2 : 0, maximumFractionDigits: 2 });
  }
  function toRupee(p) { return Math.floor((p + 50) / 100) * 100; }
  // Item search while typing (inputs with data-find): the shop's own items from /app/items/find, best first, with
  // short forms / other spellings / sounds matched on the server (engines/item_search.py). Only the items found come
  // to the phone, never the whole list (10,000 items made the bill page 2 MB and slow). Picking one fires "itempick".
  var itemInfo = {};  // item name (lower case) -> what the forms need to fill a line
  var finder = { list: null, input: null, active: -1, timer: null, ctl: null, cache: {} };
  function finderHide() {
    if (finder.list) { finder.list.remove(); }
    if (finder.input) { finder.input.setAttribute("aria-expanded", "false"); finder.input.removeAttribute("aria-activedescendant"); }
    finder.list = null; finder.active = -1;
  }
  function finderFetch(input, q, done) {
    var url = input.getAttribute("data-find"), key = url + "|" + q.toLowerCase();
    if (finder.cache[key]) { done(finder.cache[key]); return; }
    if (finder.ctl) { finder.ctl.abort(); }
    finder.ctl = window.AbortController ? new AbortController() : null;
    fetch(url + (url.indexOf("?") >= 0 ? "&" : "?") + "q=" + encodeURIComponent(q),
      { credentials: "same-origin", headers: { Accept: "application/json" }, signal: finder.ctl ? finder.ctl.signal : undefined })
      .then(function (r) { return r.ok ? r.json() : { items: [] }; })
      .then(function (j) {
        var list = (j && j.items) || [];
        list.forEach(function (d) { if (!d.cust) { itemInfo[d.name.toLowerCase()] = d; } });
        finder.cache[key] = list; done(list);
      })
      .catch(function () {});
  }
  function finderPick(input, d) {
    if (!d.cust) { itemInfo[d.name.toLowerCase()] = d; }
    input.value = d.name;
    finderHide();
    input.dispatchEvent(new CustomEvent("itempick", { bubbles: true, detail: d }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
  }
  function finderMark(n) {
    if (!finder.list) { return; }
    var opts = finder.list.querySelectorAll("[role=option]");
    if (!opts.length) { return; }
    finder.active = (n + opts.length) % opts.length;
    opts.forEach(function (o, i) { o.classList.toggle("on", i === finder.active); o.setAttribute("aria-selected", i === finder.active ? "true" : "false"); });
    finder.input.setAttribute("aria-activedescendant", opts[finder.active].id);
    opts[finder.active].scrollIntoView({ block: "nearest" });
  }
  function finderShow(input, list) {
    finderHide();
    if (!list.length || document.activeElement !== input) { return; }
    var ul = document.createElement("ul"), tstock = input.getAttribute("data-tstock") || "{qty}";
    ul.className = "isugg"; ul.id = "isugg"; ul.setAttribute("role", "listbox");
    list.forEach(function (d, n) {
      var li = document.createElement("li"), b = document.createElement("b");
      li.id = "isugg-" + n; li.setAttribute("role", "option"); li.setAttribute("aria-selected", "false");
      b.textContent = d.name; li.appendChild(b);
      var meta = [d.show || "", d.stock ? tstock.replace("{qty}", d.stock + (d.unit ? " " + d.unit : "")) : ""].filter(Boolean).join(" · ");
      if (meta) { var sm = document.createElement("small"); sm.textContent = meta; li.appendChild(sm); }
      li.addEventListener("mousedown", function (e) { e.preventDefault(); });  // keep the keyboard open
      li.addEventListener("click", function () { finderPick(input, d); });
      ul.appendChild(li);
    });
    var at = input.closest("[data-findbox]") || input;
    at.insertAdjacentElement("afterend", ul);
    finder.list = ul; finder.input = input;
    input.setAttribute("aria-expanded", "true"); input.setAttribute("aria-controls", "isugg");
  }
  function finderAsk(input, now) {
    clearTimeout(finder.timer);
    var q = input.value.trim();
    if (!q) { finderHide(); return; }
    finder.timer = setTimeout(function () {
      finderFetch(input, q, function (list) {
        if (input.value.trim() !== q) { return; }
        finderShow(input, list);
        if (!input.closest("[data-cpick]") && itemInfo[q.toLowerCase()]) { input.dispatchEvent(new CustomEvent("itemknown", { bubbles: true })); }
      });
    }, now ? 0 : 150);
  }
  document.querySelectorAll("input[data-find]").forEach(function (input) {
    input.setAttribute("autocomplete", "off"); input.setAttribute("role", "combobox");
    input.setAttribute("aria-autocomplete", "list"); input.setAttribute("aria-expanded", "false");
    input.removeAttribute("list");
  });
  document.addEventListener("input", function (e) {
    var input = e.target;
    if (input && input.matches && input.matches("input[data-find]") && e.isTrusted !== false) { finderAsk(input); }
  });
  document.addEventListener("focusin", function (e) {
    var input = e.target;
    if (input && input.matches && input.matches("input[data-find]") && input.value.trim() && finder.input !== input) { finderAsk(input, true); }
  });
  document.addEventListener("focusout", function (e) {
    if (e.target === finder.input) { setTimeout(function () { if (document.activeElement !== finder.input) { finderHide(); } }, 150); }
  });
  document.addEventListener("keydown", function (e) {
    if (!finder.list || e.target !== finder.input) { return; }
    if (e.key === "ArrowDown") { e.preventDefault(); finderMark(finder.active + 1); }
    else if (e.key === "ArrowUp") { e.preventDefault(); finderMark(finder.active - 1); }
    else if (e.key === "Escape") { finderHide(); }
    else if (e.key === "Enter" && finder.active >= 0) {
      e.preventDefault();
      var q = finder.input.value.trim(), url = finder.input.getAttribute("data-find");
      var list = finder.cache[url + "|" + q.toLowerCase()] || [];
      if (list[finder.active]) { finderPick(finder.input, list[finder.active]); }
    }
  });
  document.addEventListener("itempick", function (e) {  // Where things are: picking a suggestion looks it up / adds it
    var f = e.target.closest && e.target.closest("form.findbar, form[data-pickgo]");
    if (f) { if (f.requestSubmit) { f.requestSubmit(); } else { f.submit(); } }
  });
  document.addEventListener("click", function (e) {  // "Which one?" buttons under a line the voice or a document filled
    var b = e.target.closest("[data-pickname]");
    if (!b) { return; }
    var ln = b.closest("[data-ln]"), input = ln && ln.querySelector("input[data-find]"), name = b.getAttribute("data-pickname");
    if (!input) { return; }
    finderFetch(input, name, function (list) {
      var d = list.filter(function (x) { return x.name.toLowerCase() === name.toLowerCase(); })[0];
      if (d) { finderPick(input, d); var p = b.closest("[data-picks]"); if (p) { p.remove(); } }
    });
  });

  document.querySelectorAll("form[data-billform]").forEach(function (form) {
    var box = form.querySelector("[data-lines]");
    if (!box) { return; }
    var purchase = form.getAttribute("data-purchase") === "1";
    var taxed = form.getAttribute("data-taxed") === "1";
    var sellIncl = form.getAttribute("data-incl") === "1", itc = form.getAttribute("data-itc") === "1";
    var gstShop = form.getAttribute("data-gstshop") === "1";
    var inclBox = form.querySelector("[data-inclbox]"), marginIn = form.querySelector("[data-margin]");
    var modeSel = form.querySelector("[data-pricemode]");  // purchase: rates before GST | incl. GST | MRP
    function inclusive() { return purchase ? !!(modeSel && modeSel.value !== "excl") : !!(inclBox && (inclBox.type === "hidden" || inclBox.checked)); }
    // sales bill: the item list keeps sale prices before GST unless the shop types GST-inclusive prices (Settings);
    // a price filled from it is put the way this bill's rates are typed (pricing.for_bill): ₹100 + GST is ₹118 when
    // "Rates include GST" is ticked, so the customer pays the same either way
    var storeIncl = form.getAttribute("data-storeincl") === "1";
    function forBill(s, ln, incl) {
      var p = toPaise(s), g = taxed ? parseFloat(val(ln, "gst") || "0") || 0 : 0;
      if (!p || !g || incl === storeIncl) { return s || ""; }
      return rupees(incl ? withGst(p, g) : exGst(p, g));
    }
    var items = itemInfo;  // the items on the lines when the page came, then every item a search found
    form.querySelectorAll("#itemlist option").forEach(function (o) { items[o.value.toLowerCase()] = o.dataset; });
    function tpl(name, key, val) { return (box.getAttribute(name) || "").replace("{" + key + "}", val); }
    function field(ln, f) { return ln.querySelector("[data-f=" + f + "]"); }
    function val(ln, f) { var x = field(ln, f); return x ? x.value.trim() : ""; }

    var intra = box.getAttribute("data-intra") === "1", totBox = form.querySelector("[data-totals]");
    function totals() {
      if (!totBox) { return; }
      var sum = [0, 0, 0, 0], any = false;
      box.querySelectorAll("[data-ln]").forEach(function (ln) {
        if (!ln.dataset.calc) { return; }
        any = true;
        ln.dataset.calc.split(",").forEach(function (v, i) { sum[i] += parseInt(v, 10); });
      });
      totBox.hidden = !any;
      var exact = sum[0] + sum[1] + sum[2] + sum[3];
      // a sales bill's final total is rounded to the nearest rupee (gst.compute), the difference shown as round off
      var whole = totBox.hasAttribute("data-round") ? Math.floor((exact + 50) / 100) * 100 : exact;
      var vals = { taxable: sum[0], cgst: sum[1], sgst: sum[2], igst: sum[3], round: whole - exact, total: whole };
      Object.keys(vals).forEach(function (k) {
        var cell = totBox.querySelector("[data-tot=" + k + "]");
        if (cell) { cell.textContent = inr(vals[k]); }
        var row = totBox.querySelector("[data-row=" + k + "]");
        if (row) { row.hidden = !vals[k]; }
      });
      var note = totBox.querySelector("[data-totnote]");
      if (note) { note.hidden = true; }  // the printed-total check is the server's, shown again after Save
      var bar = form.querySelector("[data-savetotal]");  // the always-visible Make bill bar shows the total too
      if (bar) { bar.textContent = any ? (totBox.querySelector("th") || {}).textContent + " " + inr(vals.total) : ""; }
    }
    var UNITW = { kg: "kg", kgs: "kg", kilo: "kg", kilos: "kg", ltr: "ltr", ltrs: "ltr", lit: "ltr", litre: "ltr", litres: "ltr",
      liter: "ltr", l: "ltr", m: "m", mtr: "m", mtrs: "m", meter: "m", metre: "m", meters: "m", metres: "m", ft: "ft", feet: "ft" };
    var CONTW = ["empty", "khali", "tare", "capacity", "cap"], CONTHSN = ["7310", "7311", "7612", "7613", "3923"];
    function isContainer(name, hsn) {  // engines/units.is_container: "Empty Cylinder 61kg" is sold whole
      var words = (name || "").toLowerCase().match(/[a-z]+/g) || [], h = (hsn || "").replace(/\s/g, "");
      return words.some(function (w) { return CONTW.indexOf(w) >= 0; }) || CONTHSN.some(function (p) { return h.indexOf(p) === 0; });
    }
    function guessUnit(name, unit, hsn) {  // engines/units.guess: "R32 40Kg" -> kg, 40
      if (isContainer(name, hsn)) { return null; }
      var rx = /(\d+(?:\.\d+)?)\s*(kilos|kilo|kgs|kg|litres|liters|litre|liter|ltrs|ltr|lit|metres|meters|metre|meter|mtrs|mtr|feet|ft|l|m)(?![a-z])/gi, m, last = null;
      while ((m = rx.exec(name || "")) !== null) {
        var before = m.index ? name.charAt(m.index - 1) : "";
        if (!/[\w.]/.test(before)) { last = m; }
      }
      if (!last) { return null; }
      var per = parseFloat(last[1]), w = UNITW[last[2].toLowerCase()];
      if (!(per > 1) || (unit && (UNITW[unit.toLowerCase()] || unit.toLowerCase()) === w)) { return null; }
      return { unit: w, per: per };
    }
    function altOf(ln) {  // the purchase line's second selling unit: the item's, else the size in its name
      var name = ln.querySelector(".ln-name").value.trim(), it = items[name.toLowerCase()];
      if (it) { return it.alt ? { unit: it.alt, per: parseFloat(it.per) || 0 } : null; }
      return guessUnit(name, val(ln, "unit"), val(ln, "hsn"));
    }
    function noAlt(ln) { var c = ln.querySelector("[data-f=noalt]"); return !!(c && c.checked); }
    function looksPerAlt(sell, cost, per) {  // engines/units.looks_per_alt
      if (!sell || !cost || !(per > 1)) { return false; }
      var ac = cost / per;
      return sell < cost / 2 && sell >= ac / 2 && sell <= ac * 5;
    }
    function altMargin(ln, cost, g, sellAlt) {  // profit per kg on the cost per kg
      var box = ln.querySelector("[data-altbox]"), a = altOf(ln);
      if (!box) { return; }
      box.hidden = !a;
      if (!a) { return; }
      var lab = box.querySelector("[data-altlabel]"), nl = box.querySelector("[data-noaltlabel]"), fl = box.querySelector("[data-altfields]");
      if (lab) { lab.textContent = (lab.getAttribute("data-tpl") || "").replace("{unit}", a.unit); }
      if (nl) { nl.textContent = (nl.getAttribute("data-tpl") || "").replace("{unit}", a.unit); }
      if (fl) { fl.hidden = noAlt(ln); }
      if (lab) { lab.hidden = noAlt(ln); }
      if (noAlt(ln)) { return; }
      var out = box.querySelector("[data-lmargin-alt]"), sell = sellAlt || toPaise(val(ln, "sella"));
      if (!out) { return; }
      if (!sell || !cost || !(a.per > 0)) { out.textContent = ""; return; }
      var ac = Math.round(cost / a.per), sNet = gstShop && g ? Math.round(sell * 100 / (100 + g)) : sell, m = sNet - ac;
      var pct = String(Math.round(m * 1000 / ac) / 10);
      out.textContent = tpl(m < 0 ? "data-tlossalt" : "data-tmgalt", "amt", inr(Math.abs(m))).replace("{pct}", pct).replace(/\{unit\}/g, a.unit).replace("{cost}", inr(ac));
      out.classList.toggle("loss", m < 0);
    }
    function finalRate(net, withTax, g) { return itc || !g ? net : withTax; }  // what one piece costs the shop
    function showMargin(ln, cost, g) {  // Sell at less the final purchase rate, per piece
      var out = ln.querySelector("[data-lmargin]");
      if (!out) { return; }
      var sell = toPaise(val(ln, "sell")), a = altOf(ln), costIn = toPaise(val(ln, "cost"));
      altMargin(ln, cost, g);
      if (sell && a && !noAlt(ln) && looksPerAlt(sell, costIn || cost, a.per) && !val(ln, "sella")) {  // a price per kg typed here
        out.textContent = box.getAttribute("data-tperalt").replace(/\{unit\}/g, a.unit);
        out.classList.remove("loss"); altMargin(ln, cost, g, sell); return;
      }
      if (!sell || !cost) { out.textContent = ""; return; }
      var sNet = gstShop && g ? Math.round(sell * 100 / (100 + g)) : sell, m = sNet - cost;  // shown with GST
      var pct = String(Math.round(m * 1000 / cost) / 10);
      out.textContent = tpl(m < 0 ? "data-tloss" : "data-tmg", "amt", inr(Math.abs(m))).replace("{pct}", pct);
      out.classList.toggle("loss", m < 0);
      marginDrop(ln, sell, sNet, cost, g);
    }
    function pct1(bp) { return String(Math.round(bp / 10) / 10); }
    function marginDrop(ln, sell, sNet, cost, g) {  // pricing.margin_drop: a supplier's price rise took the margin
      // below the usual one -> say so, with the selling price that keeps the old margin
      var box2 = ln.querySelector("[data-mwarn]");
      if (!box2) { return; }
      var name = ln.querySelector(".ln-name").value.trim(), it = items[name.toLowerCase()];
      var old = it ? parseInt(it.cost || "0", 10) : 0, mv = parseFloat(marginIn ? marginIn.value : "");
      var usual = Math.round((isNaN(mv) ? 20 : mv) * 100);  // the form's "Usual margin for new items (%)"
      var nowBp = Math.round((sNet - cost) * 10000 / cost), wasBp = old ? Math.round((sNet - old) * 10000 / old) : 0;
      if (!sell || !old || cost <= old || nowBp >= usual || wasBp - nowBp < 50) { box2.hidden = true; return; }
      var net = Math.round(cost * (10000 + wasBp) / 10000);
      if (gstShop && g) { net = Math.round(net * (100 + g) / 100); }
      var price = Math.ceil(net / 100) * 100, mrp = toPaise(val(ln, "mrp"));
      if (mrp && price > mrp) { price = mrp; }
      box2.querySelector("[data-mwarntext]").textContent = box.getAttribute("data-tmdrop")
        .replace("{was}", pct1(wasBp)).replace("{now}", pct1(nowBp)).replace("{usual}", pct1(usual));
      var b = box2.querySelector("[data-usesell]");
      b.hidden = !(price > sell);
      b.setAttribute("data-price", rupees(price));
      b.textContent = tpl("data-tuse", "price", inr(price));
      box2.hidden = false;
    }
    function lineGst(ln) { return taxed ? parseFloat(val(ln, "gst") || "0") || 0 : 0; }
    function syncSellx(ln) {  // purchase line: the selling price before GST beside the one with GST
      var x = field(ln, "sellx"), p = toPaise(val(ln, "sell"));
      if (x && document.activeElement !== x) { x.value = p ? rupees(exGst(p, lineGst(ln))) : ""; }
    }
    function costTyped(ln, byTotal) {  // the owner changed the purchase rate or the line total (incl. GST): the
      // discount takes the difference (pricing.line_for_cost / line_for_total)
      var cost = toPaise(val(ln, byTotal ? "ltot" : "cost")), qty = parseFloat(val(ln, "qty") || "1"), price = toPaise(val(ln, "rate"));
      var g = taxed ? parseFloat(val(ln, "gst") || "0") || 0 : 0;
      if (!cost || !(qty > 0)) { return; }
      var total = byTotal ? cost : cost * qty, costIncl = !!g;  // the fields are with GST
      if (inclusive() && g && !costIncl) { total = total * (100 + g) / 100; } else if (!inclusive() && costIncl) { total = total * 100 / (100 + g); }
      var after = Math.round(total), gross = price ? Math.round(qty * price) : 0, fp = field(ln, "dpct"), fa = field(ln, "damt");
      if (fp) { fp.value = ""; }
      if (gross && after <= gross) { if (fa) { fa.value = gross - after ? rupees(gross - after) : ""; } }
      else { field(ln, "rate").value = rupees(Math.round(after / qty)); if (fa) { fa.value = ""; } }
    }
    function lotsFor(ln, it) {  // sales bill: the item's price batches to sell from, and its picture
      var box = ln.querySelector("[data-lotbox]"), pick = ln.querySelector("[data-lotpick]");
      var sel = field(ln, "batch"), img = ln.querySelector("[data-lphoto]");
      if (!box || !sel) { return; }
      var lots = [];
      try { lots = it && it.lots ? JSON.parse(it.lots) : []; } catch (err) { lots = []; }
      while (sel.options.length > 1) { sel.remove(1); }
      lots.forEach(function (o) {
        var opt = document.createElement("option");
        opt.value = o.key; opt.textContent = o.label; opt.setAttribute("data-sell", o.sell || "");
        sel.appendChild(opt);
      });
      sel.value = "";
      pick.hidden = !lots.length;
      if (img) { if (it && it.photo) { img.src = it.photo; img.hidden = false; } else { img.hidden = true; img.removeAttribute("src"); } }
      box.hidden = !lots.length && !(it && it.photo);
    }
    function unitRate(ln, it, incl) {  // the sale price for the unit picked: the batch's own, else the item's
      var sel = field(ln, "sunit"), alt = sel && sel.value === "alt" && it && it.alt;
      var b = field(ln, "batch"), o = b && b.selectedIndex > 0 ? b.options[b.selectedIndex] : null;
      incl = incl === undefined ? inclusive() : incl;
      if (alt) { return forBill((o && o.getAttribute("data-sella")) || it.altprice || "", ln, incl); }
      return forBill((o && o.getAttribute("data-sell")) || (it && it.price) || "", ln, incl);
    }
    function unitsFor(ln, it, picked) {  // sales bill: sell per cylinder or per kg (the item's second unit)
      var box = ln.querySelector("[data-unitbox]"), sel = field(ln, "sunit");
      if (!box || !sel) { return; }
      if (!it || !it.alt) { box.hidden = true; sel.value = "base"; return; }
      box.hidden = false;
      sel.options[0].textContent = it.base; sel.options[1].textContent = it.alt;
      if (!picked) { return; }
      sel.value = it.usual === "alt" ? "alt" : "base";  // the way the shop usually sells it
      var hint = box.querySelector("[data-uhint]");
      if (hint) { hint.textContent = it.usual ? (box.getAttribute("data-tu-" + it.usual) || "").replace("{unit}", it.alt).replace("{base}", it.base) : ""; }
      var r = field(ln, "rate"), p = unitRate(ln, it);
      if (r && p && (sel.value === "alt" || !r.value)) { r.value = p; }
    }
    function convHint(ln, it) {  // "= 0.25 cylinder" / "= 80 kg" beside the unit
      var out = ln.querySelector("[data-uconv]"), sel = field(ln, "sunit"), box = ln.querySelector("[data-unitbox]");
      if (!out || !sel || !it || !it.alt) { if (out) { out.textContent = ""; } return; }
      var per = parseFloat(it.per) || 0, q = parseFloat(val(ln, "qty") || "1");
      if (!(per > 0) || !(q > 0)) { out.textContent = ""; return; }
      var alt = sel.value === "alt", n = alt ? q / per : q * per;
      out.textContent = (box.getAttribute("data-tuhint") || "").replace("{qty}", String(Math.round(n * 1000) / 1000)).replace("{base}", alt ? it.base : it.alt);
    }
    function saleSum(ln, qty, price, g, off, withTax, net, total, tax) {  // sales line: "2 × ₹2,950 = ₹5,900 ·
      // GST ₹900 included", the discount first when there is one; the price before GST box follows the price
      var out = ln.querySelector("[data-sum]"), x = field(ln, "ratex");
      if (x && document.activeElement !== x) { x.value = price ? rupees(inclusive() && g ? exGst(price, g) : price) : ""; }
      if (!out) { return; }
      var each = taxed && g ? withTax : net, bits = [];
      if (off) { bits.push(tpl("data-tsumdisc", "amt", inr(off))); }
      bits.push(tpl("data-tsum", "qty", String(qty)).replace("{rate}", inr(each)).replace("{total}", inr(total)));
      if (tax) { bits.push(tpl("data-tsumtax", "gst", inr(tax))); }
      out.textContent = bits.join(" · ");
    }
    function reanchor(ln) {  // purchase line: the GST % changed (typed, or filled from the item list) after the owner
      // typed the purchase rate or line total WITH GST: keep what they typed and work the rate out again (before, the
      // rate stayed and GST was added on top of it again: ₹118 typed became ₹139.24)
      var a = ln.dataset.anchor;
      if (a !== "cost" && a !== "ltot") { return false; }
      if (!ln.dataset.rateTyped) { field(ln, "rate").value = ""; var fa0 = field(ln, "damt"); if (fa0) { fa0.value = ""; } }
      costTyped(ln, a === "ltot");
      update(ln, false, false, a === "cost", a === "ltot");
      return true;
    }
    function update(ln, picked, init, keepCost, keepTotal) {
      var name = ln.querySelector(".ln-name").value.trim(), it = items[name.toLowerCase()];
      if (it && picked) {  // fill what the owner left empty from the item list
        var gstBefore = val(ln, "gst");
        [["hsn", "hsn"], ["unit", "unit"], ["gst", "gst"], ["mrp", "mrp"]].forEach(function (p) {
          var x = field(ln, p[0]);
          if (x && !x.value && it[p[1]]) { x.value = it[p[1]]; }
        });
        if (purchase && val(ln, "gst") !== gstBefore && reanchor(ln)) { return; }
        var rate = field(ln, "rate");
        if (!purchase && rate && !rate.value && it.price) { rate.value = forBill(it.price, ln, inclusive()); }
      }
      if (!purchase && picked) { lotsFor(ln, it); unitsFor(ln, it, true); }
      if (!purchase) { convHint(ln, it); }
      var more = ln.querySelector("[data-more]");
      if (more) {
        var bits = ["hsn", "unit"].map(function (f) { return val(ln, f); }).filter(Boolean);
        more.textContent = bits.length ? " " + bits.join(" · ") : "";
      }
      var out = ln.querySelector("[data-net]"), baseOut = ln.querySelector("[data-base]");
      var qty = parseFloat(val(ln, "qty") || "1"), price = toPaise(val(ln, "rate"));
      var g = parseFloat(val(ln, "gst") || "0") || 0, dp = val(ln, "dpct").replace(/[%\s]/g, "");
      var d = dp ? dp + "%" : val(ln, "damt").replace(/[₹,\s]/g, "");
      if (!taxed) { g = 0; }
      if (!price || !(qty > 0)) {
        if (out) { out.textContent = ""; }
        if (baseOut) { baseOut.textContent = ""; }
        showMargin(ln, 0, 0);
        var lt0 = ln.querySelector("[data-ltotal]"); if (lt0) { lt0.textContent = ""; }
        var tf0 = field(ln, "ltot"); if (tf0 && !keepTotal) { tf0.value = ""; }
        var c0 = ln.querySelector("[data-calc]"); if (c0) { c0.textContent = ""; }
        var s0 = ln.querySelector("[data-sum]"); if (s0) { s0.textContent = ""; }
        var x0 = field(ln, "ratex"); if (x0 && document.activeElement !== x0) { x0.value = ""; }
        delete ln.dataset.calc; totals(); return;
      }
      var gross = qty * price, off = 0;
      if (/%$/.test(d)) { off = gross * (parseFloat(d) || 0) / 100; } else if (d) { off = toPaise(d) || 0; }
      var each = Math.max(gross - Math.min(off, gross), 0) / qty, net, withTax;
      if (inclusive() && g) { withTax = Math.round(each); net = Math.round(each * 100 / (100 + g)); }
      else { net = Math.round(each); withTax = Math.round(each * (100 + g) / 100); }
      if (baseOut) {  // the typed rate before any discount, before and with GST
        var bEx = inclusive() && g ? Math.round(price * 100 / (100 + g)) : price;
        var bIn = inclusive() && g ? price : Math.round(price * (100 + g) / 100);
        baseOut.textContent = taxed && g && (off || inclusive())
          ? tpl("data-tbase", "excl", inr(bEx)).replace("{incl}", inr(bIn)) : "";
      }
      if (out) {
        if (purchase) {  // what one piece really cost on this bill
          out.textContent = taxed && g ? tpl("data-tpaid", "tax", inr(withTax)).replace("{net}", inr(net))
            : tpl("data-tpaidplain", "net", inr(net));
        } else {
          out.textContent = tpl("data-tnet", "net", inr(net)) + (taxed && g ? " · " + tpl("data-tnettax", "net", inr(withTax)) : "");
        }
      }
      var costIn = field(ln, "cost"), cost = finalRate(net, withTax, g);
      ln.dataset.basis = String(cost);
      if (costIn && !keepCost) { costIn.value = rupees(withTax); }
      // the line's discount, taxable value, GST and total (as engines/gst.py works them out), then the bill totals
      var grossP = Math.round(gross), offP = Math.min(Math.round(off), grossP), after = grossP - offP;
      var taxable = after, cg = 0, sg = 0, ig = 0;
      if (inclusive() && g) {
        taxable = Math.round(after * 100 / (100 + g));
        if (intra) { cg = Math.floor((after - taxable) / 2); sg = after - taxable - cg; } else { ig = after - taxable; }
      } else if (g && intra) { cg = sg = Math.round(taxable * g / 200); } else if (g) { ig = Math.round(taxable * g / 100); }
      ln.dataset.calc = [taxable, cg, sg, ig].join(",");
      var lt = ln.querySelector("[data-ltotal]");
      if (lt) { lt.textContent = tpl("data-tltotal", "qty", String(qty)).replace("{rate}", inr(withTax)); }
      var tf = field(ln, "ltot");
      if (tf && !keepTotal) { tf.value = rupees(taxable + cg + sg + ig); }
      var fp = field(ln, "dpct"), fa = field(ln, "damt");  // the discount the other way round, greyed in the empty field
      if (fp) { fp.placeholder = !dp && offP && grossP ? String(Math.round(offP * 10000 / grossP) / 100) : "%"; }
      if (fa) { fa.placeholder = dp && offP ? rupees(offP) : "₹"; }
      var calc = ln.querySelector("[data-calc]");
      if (calc) {
        var bits = [];
        if (offP && grossP) { bits.push(tpl("data-tdisc", "amt", inr(offP)).replace("{pct}", String(Math.round(offP * 10000 / grossP) / 100))); }
        bits.push(tpl("data-ttaxable", "amt", inr(taxable)));
        if (ig) { bits.push("IGST " + inr(ig)); } else if (cg || sg) { bits.push("CGST " + inr(cg), "SGST " + inr(sg)); }
        bits.push(tpl("data-ttotal", "amt", inr(taxable + cg + sg + ig)));
        calc.textContent = bits.join(" · ");
      }
      saleSum(ln, qty, price, g, offP, withTax, net, taxable + cg + sg + ig, cg + sg + ig);
      totals();
      showMargin(ln, cost, g);
      syncSellx(ln);
      if (init) { return; }
      var sell = field(ln, "sell");
      if (!purchase || !sell || sell.dataset.touched || form.querySelector("#kind").value === "return") { return; }
      var s = null, note = "";
      var base = it && toPaise(it.price), old = it && parseInt(it.cost || "0", 10);
      if (base) {
        s = base; note = tpl("data-tlast", "price", inr(base));
        if (old && cost > old && it.src !== "item") { s = toRupee(Math.round(base * cost / old)); note = tpl("data-tmargin", "price", inr(base)); }
      } else {
        var m = parseFloat(marginIn && marginIn.value) || 0;
        s = Math.round(cost * (100 + m) / 100);
        if (sellIncl && g) { s = Math.round(s * (100 + g) / 100); }
        s = toRupee(s); note = tpl("data-tmarkup", "pct", m);
      }
      var mrp = toPaise(val(ln, "mrp")) || (modeSel && modeSel.value === "mrp" ? price : 0);
      if (mrp) {
        var cap = (sellIncl || !gstShop) ? mrp : Math.round(mrp * 100 / (100 + g));
        if (s > cap) { s = cap; note += " · " + box.getAttribute("data-tcap"); }
      }
      if (gstShop && !sellIncl && g) {  // the form shows selling prices with GST
        s = toRupee(Math.round(s * (100 + g) / 100));
        if (mrp && s > mrp) { s = mrp; }
      }
      note += " · " + tpl(itc ? "data-tcostex" : "data-tcostin", "cost", inr(cost));
      sell.value = rupees(s); sell.classList.add("sugg"); syncSellx(ln);
      var sugg = ln.querySelector("[data-sugg]");
      if (sugg) { sugg.textContent = note; }
      showMargin(ln, cost, g);
    }
    box.addEventListener("click", function (e) {  // "Use ₹x": the selling price that keeps the old margin
      var b = e.target.closest && e.target.closest("[data-usesell]");
      if (!b) { return; }
      var ln = b.closest("[data-ln]"), sell = ln && field(ln, "sell");
      if (!sell) { return; }
      sell.value = b.getAttribute("data-price");
      sell.dispatchEvent(new Event("input", { bubbles: true }));  // touched, before-GST box, profit (handler below)
    });
    box.addEventListener("focusin", function (e) {  // a suggested price is replaced by what the owner types, not
      // added to (a tap on a right-aligned box puts the cursor before the number: "4" + "496" made ₹4,496)
      var t = e.target;
      if (t.classList && t.classList.contains("sugg") && t.select) { setTimeout(function () { t.select(); }, 0); }
    });
    box.addEventListener("input", function (e) {
      var ln = e.target.closest("[data-ln]");
      if (!ln) { return; }
      var f = e.target.getAttribute("data-f");
      if (f === "sella" || f === "noalt") {
        var g1 = taxed ? parseFloat(val(ln, "gst") || "0") || 0 : 0;
        showMargin(ln, parseInt(ln.dataset.basis || "0", 10), g1); return;
      }
      if (f === "sellx") {  // typed before GST: the selling price with GST follows
        var sx = toPaise(val(ln, "sellx")), sf = field(ln, "sell");
        if (sf) { sf.value = sx ? rupees(withGst(sx, lineGst(ln))) : ""; sf.dataset.touched = "1"; sf.classList.remove("sugg"); }
        showMargin(ln, parseInt(ln.dataset.basis || "0", 10) || toPaise(val(ln, "cost")) || 0, lineGst(ln)); return;
      }
      if (f === "sell") {
        e.target.dataset.touched = "1"; e.target.classList.remove("sugg"); syncSellx(ln);
        var g0 = taxed ? parseFloat(val(ln, "gst") || "0") || 0 : 0;
        showMargin(ln, parseInt(ln.dataset.basis || "0", 10) || toPaise(val(ln, "cost")) || 0, g0); return;  // the final rate, not the rate incl. GST
      }
      if (f === "batch" || f === "sunit") {  // a price batch or the unit picked: its sale price goes into the rate
        var r = field(ln, "rate"), it0 = items[ln.querySelector(".ln-name").value.trim().toLowerCase()];
        var sp = unitRate(ln, it0);
        if (r && sp) { r.value = sp; }
        update(ln, false); return;
      }
      if (f === "ratex" || (f === "gst" && !purchase && val(ln, "ratex"))) {  // sales line: typed before GST, or the
        // GST % changed: the price with GST is worked out from the price before GST (as the item list keeps it)
        var px = toPaise(val(ln, "ratex")), rf = field(ln, "rate");
        if (rf && (px || f === "ratex")) { rf.value = px ? rupees(addGst(px, lineGst(ln))) : ""; }
        update(ln, false); return;
      }
      if (f === "cost") { ln.dataset.anchor = "cost"; costTyped(ln); update(ln, false, false, true); return; }
      if (f === "ltot") { ln.dataset.anchor = "ltot"; costTyped(ln, true); update(ln, false, false, false, true); return; }
      if (f === "rate" || f === "dpct" || f === "damt") { ln.dataset.rateTyped = "1"; delete ln.dataset.anchor; }
      if (purchase && f === "gst" && reanchor(ln)) { return; }
      update(ln, e.target.classList.contains("ln-name"));
    });
    box.addEventListener("input", function () { growLines(); });  // every field: a purchase rate or line total completes a line too
    box.addEventListener("itempick", function (e) {  // an item picked from the search under the line
      var ln = e.target.closest("[data-ln]");
      if (!ln) { return; }
      ln.querySelectorAll(".ln-tags, .ln-match, [data-picks]").forEach(function (x) { x.remove(); });
      update(ln, true);
      growLines();
      var q = field(ln, "qty");
      if (q && !q.value && !(scanBox && !scanBox.hidden)) { q.focus(); }
    });
    box.addEventListener("itemknown", function (e) {  // the name typed in full is an item: fill the line as a pick would
      var ln = e.target.closest("[data-ln]");
      if (ln) { update(ln, true); growLines(); }
    });
    if (modeSel) {
      modeSel.addEventListener("change", function () {
        var label = box.getAttribute("data-rl-" + modeSel.value);
        box.querySelectorAll("[data-ratelabel]").forEach(function (l) { if (label) { l.textContent = label; } });
        box.querySelectorAll("[data-ln]").forEach(function (ln) { update(ln, false); });
      });
    }
    if (inclBox) {
      inclBox.addEventListener("change", function () {
        var now = inclusive();
        box.querySelectorAll("[data-ln]").forEach(function (ln) {
          // a rate that is still the item list's price (as the box was) follows the box: what the customer pays stays
          // the same; a rate the owner typed stays as typed and is now read the new way
          var it = items[ln.querySelector(".ln-name").value.trim().toLowerCase()], r = field(ln, "rate");
          if (it && r && r.value) {
            var was = unitRate(ln, it, !now);
            if (was && toPaise(r.value) === toPaise(was)) { r.value = unitRate(ln, it, now); }
          }
          update(ln, false);
        });
      });
    }
    if (marginIn) { marginIn.addEventListener("input", function () { box.querySelectorAll("[data-ln]").forEach(function (ln) { update(ln, false); }); }); }
    var gstinIn = purchase && form.querySelector("[name=s_gstin]");
    if (gstinIn) {  // gst.claims_itc: input GST is claimed back (cost before GST) only from a supplier with a GSTIN
      gstinIn.addEventListener("input", function () {
        var now = gstShop && /^[0-9]{2}[A-Z0-9]{13}$/.test(gstinIn.value.trim().toUpperCase());
        if (now === itc) { return; }
        itc = now; form.setAttribute("data-itc", itc ? "1" : "");
        box.querySelectorAll("[data-ln]").forEach(function (ln) { update(ln, false); });
      });
    }
    box.querySelectorAll("[data-ln]").forEach(function (ln) { update(ln, false, true); });
    var add = form.querySelector("[data-addline]");
    function renumber() {  // the cards still shown are numbered 1, 2, 3 ... again
      var n = 0;
      box.querySelectorAll("[data-ln]").forEach(function (ln) { if (!ln.hidden) { n += 1; var no = ln.querySelector(".ln-no"); if (no) { no.textContent = n; } } });
    }
    function lineDone(ln) {  // an item and a price (rate, purchase rate or line total): the line is complete
      return !!ln.querySelector(".ln-name").value.trim() && ["rate", "cost", "ltot"].some(function (f) { return (val(ln, f) || "").trim(); });
    }
    function growLines() {  // one empty card at a time: the next one shows once every card shown is complete
      var shown = Array.prototype.filter.call(box.querySelectorAll("[data-ln]"), function (ln) { return !ln.hidden; });
      var open = shown.some(function (ln) { return !ln.querySelector(".ln-name").value.trim(); });
      if (!open && shown.every(lineDone)) {
        var next = box.querySelector("[data-ln][hidden]");
        if (next) { next.hidden = false; renumber(); open = true; }
      }
      if (add) { add.hidden = open || !box.querySelector("[data-ln][hidden]"); }  // "+ Add line" only when no empty card is shown
    }
    box.addEventListener("click", function (e) {  // ✕ on a line: empty it and put it away (asks first when it has anything in it)
      var rm = e.target.closest("[data-rmline]");
      if (!rm) { return; }
      var ln = rm.closest("[data-ln]"), name = ln.querySelector(".ln-name");
      var typed = Array.prototype.some.call(ln.querySelectorAll("input:not([type=hidden]):not([type=checkbox])"), function (x) { return x.value.trim(); });
      if (typed && !window.confirm(box.getAttribute("data-trm") || "Remove this line?")) { return; }
      ln.querySelectorAll("input").forEach(function (x) {
        if (x.type === "checkbox") { x.checked = false; return; }
        x.value = ""; delete x.dataset.touched; x.classList.remove("sugg");
      });
      ln.querySelectorAll("select").forEach(function (x) { x.selectedIndex = 0; });
      ln.querySelectorAll(".ln-tags, .ln-match").forEach(function (x) { x.remove(); });
      ln.querySelectorAll("[data-lotbox], [data-unitbox], [data-altbox]").forEach(function (x) { x.hidden = true; });
      ln.querySelectorAll("[data-lmargin], [data-lmargin-alt], [data-sugg], [data-more]").forEach(function (x) { x.textContent = ""; });
      update(ln, false);
      name.dispatchEvent(new Event("change", { bubbles: true }));  // the form now has unsaved changes
      var shown = box.querySelectorAll("[data-ln]:not([hidden])").length;
      if (shown > 1) { ln.hidden = true; box.appendChild(ln); }
      renumber();
      growLines();
    });
    if (add) {
      growLines();
      add.addEventListener("click", function () {
        var next = box.querySelector("[data-ln][hidden]");
        if (next) { next.hidden = false; renumber(); next.querySelector(".ln-name").focus(); }
        growLines();
      });
    }
    form.bsScan = function (code) {  // a scanned barcode (app.js "Barcode scanning"): its item onto a line
      var url = "/app/items/find?code=" + encodeURIComponent(code) + (purchase ? "&for=purchase" : "");
      return fetch(url, { credentials: "same-origin", headers: { Accept: "application/json" } })
        .then(function (r) { return r.ok ? r.json() : { items: [] }; })
        .then(function (j) {
          var d = (j.items || [])[0], shownCode = j.code || code;
          var lines = Array.prototype.slice.call(box.querySelectorAll("[data-ln]"));
          var nameOf = function (ln) { return ln.querySelector(".ln-name").value.trim().toLowerCase(); };
          if (d) {
            itemInfo[d.name.toLowerCase()] = d;
            var same = lines.filter(function (ln) { return !ln.hidden && nameOf(ln) === d.name.toLowerCase(); })[0];
            if (same) {  // on the bill already: one more of it
              var q0 = field(same, "qty"), n = (parseFloat(q0.value) || 1) + 1;
              q0.value = String(Math.round(n * 1000) / 1000);
              q0.dispatchEvent(new Event("input", { bubbles: true }));
              scanMark(same);
              return { text: scanText("more", { name: d.name, qty: q0.value }) };
            }
          } else if (!purchase) {
            return { text: scanText("unknown", { code: shownCode }), bad: true };
          }
          var ln = lines.filter(function (x) { return !x.hidden && !nameOf(x); })[0] || lines.filter(function (x) { return x.hidden; })[0];
          if (!ln) { return { text: scanText("full"), bad: true }; }
          ln.hidden = false; renumber();
          if (add) { add.hidden = !box.querySelector("[data-ln][hidden]"); }
          var no = (ln.querySelector(".ln-no") || {}).textContent || "";
          var bc = field(ln, "bc");
          if (!d) {  // a purchase of something new: the code waits on the line for its name, saved with the item
            if (bc) { bc.value = shownCode; bc.dispatchEvent(new Event("input", { bubbles: true })); }
            scanMark(ln);
            return { text: scanText("unknown-pur", { code: shownCode, n: no }), bad: true, close: true, focus: ln.querySelector(".ln-name") };
          }
          var q = field(ln, "qty");
          if (q && !q.value) { q.value = "1"; }
          if (bc && !bc.value && d.barcode) { bc.value = d.barcode; }
          finderPick(ln.querySelector(".ln-name"), d);
          scanMark(ln);
          return { text: scanText("added", { name: d.name }) };
        });
    };
  });

  // Barcode scanning. [data-scan] buttons open the camera (_scan.html), read with the browser's BarcodeDetector
  // (Chrome on Android; nothing is sent anywhere but the code), or the code is typed there. USB / Bluetooth scanners
  // type the code + Enter like a very fast keyboard: that burst is caught on any page and goes to the box it was typed
  // in when that is a Barcode box ([data-barcode-field]), else to the page's [data-scan-default] button's use.
  // Uses (data-scan): field = fill the box named by data-scan-to · lines = the item onto a bill / purchase line (one
  // more of it when already there; form.bsScan) · count = +1 on the stock count · find = the item on the Items page.
  var scanBox = document.querySelector("[data-scanbox]");
  var FORMATS = ["ean_13", "ean_8", "upc_a", "upc_e", "code_128", "code_39", "code_93", "itf", "codabar", "qr_code", "data_matrix"];
  var scan = { mode: null, btn: null, stream: null, timer: null, last: "", lastAt: 0, busy: false, detector: null };
  function scanText(key, vals) {
    var s = scanBox ? scanBox.getAttribute("data-" + key) || "" : "";
    Object.keys(vals || {}).forEach(function (k) { s = s.split("{" + k + "}").join(vals[k]); });
    return s;
  }
  function scanSay(text, bad) {
    var st = scanBox && scanBox.querySelector("[data-scan-status]");
    if (scanBox && !scanBox.hidden && st) { st.textContent = text; st.classList.toggle("bad", !!bad); } else { toast(text); }
  }
  function scanMark(el) {
    el.classList.add("scanned");
    setTimeout(function () { el.classList.remove("scanned"); }, 1500);
    if (!scanBox || scanBox.hidden) { el.scrollIntoView({ block: "nearest" }); }
  }
  function beep(bad) {
    try { if (navigator.vibrate) { navigator.vibrate(bad ? [60, 60, 60] : 70); } } catch (e) { /* no vibration */ }
    try {
      var Ctx = window.AudioContext || window.webkitAudioContext;
      if (!Ctx) { return; }
      scan.audio = scan.audio || new Ctx();
      var o = scan.audio.createOscillator(), g = scan.audio.createGain();
      o.frequency.value = bad ? 300 : 1200; g.gain.value = 0.08;
      o.connect(g); g.connect(scan.audio.destination); o.start(); o.stop(scan.audio.currentTime + (bad ? 0.25 : 0.09));
    } catch (e) { /* no sound */ }
  }
  function countScan(code) {
    var table = document.querySelector("[data-counttable]");
    if (!table) { return Promise.resolve({ text: "" }); }
    return fetch("/app/items/find?for=name&code=" + encodeURIComponent(code), { credentials: "same-origin", headers: { Accept: "application/json" } })
      .then(function (r) { return r.ok ? r.json() : { items: [] }; })
      .then(function (j) {
        var d = (j.items || [])[0];
        if (!d) { return { text: scanText("unknown", { code: j.code || code }), bad: true }; }
        var input = table.querySelector("[data-count-for='" + d.id + "']");
        if (!input) {  // not on this page of the list: its row goes on top
          var tr = document.createElement("tr"), a = document.createElement("td"), b = document.createElement("td"), c = document.createElement("td");
          a.textContent = d.name; b.textContent = (d.stock || "0") + (d.unit ? " " + d.unit : "");
          input = document.createElement("input");
          input.name = "c" + d.id; input.setAttribute("data-count-for", d.id); input.setAttribute("inputmode", "decimal");
          input.size = 5; input.autocomplete = "off"; input.setAttribute("aria-label", d.name);
          c.appendChild(input); tr.appendChild(a); tr.appendChild(b); tr.appendChild(c);
          var empty = table.querySelector("[data-count-empty]");
          if (empty) { empty.remove(); }
          table.querySelector("tr").insertAdjacentElement("afterend", tr);
        }
        input.value = String(Math.round(((parseFloat(input.value) || 0) + 1) * 1000) / 1000);
        input.dispatchEvent(new Event("input", { bubbles: true }));
        scanMark(input.closest("tr"));
        return { text: scanText("more", { name: d.name, qty: input.value }) };
      });
  }
  function scanUse(mode, btn, code) {  // -> Promise of { text, bad, close, focus }
    if (mode === "field") {
      var to = btn && btn.getAttribute("data-scan-to") ? document.querySelector(btn.getAttribute("data-scan-to")) : btn;
      if (to) { to.value = code; to.dispatchEvent(new Event("input", { bubbles: true })); to.dispatchEvent(new Event("change", { bubbles: true })); }
      return Promise.resolve({ text: scanText("got", { code: code }), close: true });
    }
    if (mode === "lines") {
      var f = btn && btn.closest("form[data-billform]");
      return f && f.bsScan ? f.bsScan(code) : Promise.resolve({ text: "" });
    }
    if (mode === "count") { return countScan(code); }
    if (mode === "labels") {  // labels page: the item already listed gets one more label, else look it up
      var box = document.querySelector("form[data-labelform] input[data-code='" + code.replace(/[^0-9A-Za-z\-]/g, "") + "']");
      if (box) {
        box.value = String((parseInt(box.value, 10) || 0) + 1);
        box.dispatchEvent(new Event("input", { bubbles: true }));
        return Promise.resolve({ text: scanText("got", { code: code }) });
      }
      window.location.href = "/app/items/labels?q=" + encodeURIComponent(code);
      return Promise.resolve({ text: scanText("got", { code: code }), close: true });
    }
    if (mode === "find") {
      window.location.href = "/app/items?scan=1&q=" + encodeURIComponent(code);
      return Promise.resolve({ text: scanText("got", { code: code }), close: true });
    }
    return Promise.resolve({ text: "" });
  }
  function scanStop() {
    clearTimeout(scan.timer); scan.timer = null;
    if (scan.stream) { scan.stream.getTracks().forEach(function (t) { t.stop(); }); }
    scan.stream = null;
    if (scanBox) {
      var vid = scanBox.querySelector("[data-scan-video]");
      if (vid) { vid.srcObject = null; }
      scanBox.querySelector("[data-scan-view]").hidden = true;
    }
  }
  function scanClose() { scanStop(); if (scanBox) { scanBox.hidden = true; } }
  function gotCode(raw, mode, btn, camera) {
    var code = String(raw || "").trim();
    if (!code || scan.busy) { return; }
    var now = Date.now();
    if (camera && code === scan.last && now - scan.lastAt < 2500) { return; }  // the same pack still in front of the camera
    scan.last = code; scan.lastAt = now; scan.busy = true;
    scanUse(mode, btn, code).then(function (res) {
      if (res.text) { beep(res.bad); scanSay(res.text, res.bad); }
      if (res.close && scanBox && !scanBox.hidden) { scanClose(); if (res.text) { toast(res.text); } }
      if (res.focus) { res.focus.focus(); }
    }).catch(function () { beep(true); }).finally(function () { scan.busy = false; });
  }
  function scanLoop(vid) {
    scan.timer = setTimeout(function () {
      if (!scan.stream) { return; }
      if (vid.readyState < 2 || scan.busy) { scanLoop(vid); return; }
      scan.detector.detect(vid).then(function (codes) {
        var c = codes && codes[0] && codes[0].rawValue;
        if (c) { gotCode(c, scan.mode, scan.btn, true); }
      }).catch(function () {}).then(function () { if (scan.stream) { scanLoop(vid); } });
    }, 160);
  }
  function scanOpen(btn) {
    scan.btn = btn; scan.mode = btn.getAttribute("data-scan"); scan.last = "";
    scanBox.hidden = false;
    var typed = scanBox.querySelector("[data-scan-typed]"), vid = scanBox.querySelector("[data-scan-video]");
    typed.value = ""; scanSay("");
    var noDetect = function () { scanSay(scanText("no-detect"), true); typed.focus(); };
    if (!("BarcodeDetector" in window)) { noDetect(); return; }
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) { scanSay(scanText("no-cam"), true); typed.focus(); return; }
    var formats = window.BarcodeDetector.getSupportedFormats ? window.BarcodeDetector.getSupportedFormats() : Promise.resolve(FORMATS);
    formats.then(function (have) {
      var want = FORMATS.filter(function (f) { return (have || []).indexOf(f) >= 0; });
      if (!want.length) { throw new Error("no formats"); }
      scan.detector = new window.BarcodeDetector({ formats: want });
      return navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" } }, audio: false }).catch(function () {
        scanSay(scanText("no-cam"), true); typed.focus(); return null;
      });
    }).then(function (s) {
      if (!s) { return; }
      if (scanBox.hidden) { s.getTracks().forEach(function (t) { t.stop(); }); return; }
      scan.stream = s; vid.srcObject = s;
      scanBox.querySelector("[data-scan-view]").hidden = false;
      var p = vid.play(); if (p && p.catch) { p.catch(function () {}); }
      scanSay(scanText("looking")); scanLoop(vid);
    }).catch(noDetect);
  }
  if (scanBox) {
    document.addEventListener("click", function (e) {
      var b = e.target.closest("[data-scan]");
      if (b) { e.preventDefault(); scanOpen(b); return; }
      if (e.target.closest("[data-scan-close]")) { scanClose(); }
      if (e.target.closest("[data-scan-ok]")) {
        var t = scanBox.querySelector("[data-scan-typed]");
        gotCode(t.value, scan.mode, scan.btn); t.value = ""; t.focus();
      }
    });
    scanBox.querySelector("[data-scan-typed]").addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); gotCode(e.target.value, scan.mode, scan.btn); e.target.value = ""; }
    });
    document.addEventListener("keydown", function (e) { if (e.key === "Escape" && !scanBox.hidden) { scanClose(); } });
    window.addEventListener("pagehide", scanStop);
    document.addEventListener("visibilitychange", function () { if (document.hidden && !scanBox.hidden) { scanClose(); } });
  }
  var burst = { s: "", at: 0, start: 0 };  // keys typed by a scanner: < 35 ms apart, then Enter
  document.addEventListener("keydown", function (e) {
    if (e.ctrlKey || e.altKey || e.metaKey || e.isComposing) { return; }
    var now = Date.now();
    if (e.key === "Enter") {
      var s = burst.s, quick = s.length >= 6 && now - burst.at < 100 && (burst.at - burst.start) / (s.length - 1) < 35;
      burst.s = "";
      var el = e.target, typedBox = scanBox && scanBox.querySelector("[data-scan-typed]");
      if (!quick || el === typedBox) { return; }
      var inField = el && el.matches && el.matches("[data-barcode-field]");
      var open = scanBox && !scanBox.hidden, def = document.querySelector("[data-scan-default]");
      if (!inField && !open && !def) { return; }
      e.preventDefault(); e.stopPropagation();
      if (el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA") && el.value.slice(-s.length) === s) {
        el.value = el.value.slice(0, el.value.length - s.length);  // the code typed into the box goes to its use
        el.dispatchEvent(new Event("input", { bubbles: true }));
      }
      if (inField) { gotCode(s, "field", el); }
      else if (open) { gotCode(s, scan.mode, scan.btn); }
      else { gotCode(s, def.getAttribute("data-scan"), def); }
      return;
    }
    if (!e.key || e.key.length !== 1) { if (e.key !== "Shift") { burst.s = ""; } return; }
    if (now - burst.at > 50) { burst.s = ""; burst.start = now; }
    burst.s += e.key; burst.at = now;
  }, true);

  // Cancel / Back: a form with a Cancel button (or data-guard) remembers when something was typed; then Cancel,
  // the header ← Back and leaving the page ask before the typed text is lost. Save clears the warning.
  var guarded = function (f) { return f && f.tagName === "FORM" && (f.hasAttribute("data-guard") || !!f.querySelector("[data-cancel]")); };
  var dirty = [], leaving = false;
  var mark = function (f) { if (guarded(f) && dirty.indexOf(f) < 0) { dirty.push(f); } };
  document.querySelectorAll("form [data-dirty]").forEach(function (m) { mark(m.closest("form")); });
  ["input", "change"].forEach(function (ev) {
    document.addEventListener(ev, function (e) { if (e.target && e.target.form) { mark(e.target.form); } });
  });
  document.addEventListener("submit", function (e) {
    if (!(e.submitter && e.submitter.getAttribute("formtarget") === "_blank")) { leaving = true; }
  });

  // Save takes a moment on a slow connection: the button says "Saving…" and a second tap doesn't send the form
  // again (two taps made two bills). Back to normal if the page comes back (Back button) or after 20 s.
  var saving = function () { return document.body.getAttribute("data-saving") || "Saving…"; };
  document.addEventListener("submit", function (e) {
    var f = e.target;
    if (!f || (f.getAttribute("method") || "get").toLowerCase() !== "post" || f.target === "_blank") { return; }
    if (e.submitter && e.submitter.getAttribute("formtarget") === "_blank") { return; }  // a preview in a new tab
    if (e.defaultPrevented) { return; }
    if (f.getAttribute("data-busy")) { e.preventDefault(); return; }
    f.setAttribute("data-busy", "1");
    var b = e.submitter || f.querySelector("button:not([type=button]):not([type=reset])");
    if (b && b.tagName === "BUTTON") {
      b.setAttribute("data-label", b.textContent);
      b.textContent = saving();
      b.setAttribute("aria-busy", "true");
      b.classList.add("busy");
    }
    setTimeout(function () { idle(f); }, 20000);
  });
  var idle = function (f) {
    f.removeAttribute("data-busy");
    f.querySelectorAll("button.busy").forEach(function (b) {
      b.textContent = b.getAttribute("data-label") || b.textContent;
      b.removeAttribute("aria-busy");
      b.classList.remove("busy");
    });
  };
  window.addEventListener("pageshow", function () { document.querySelectorAll("form[data-busy]").forEach(idle); });
  var unsaved = function () { return document.body.getAttribute("data-unsaved") || "Discard changes?"; };
  document.addEventListener("click", function (e) {
    var c = e.target.closest("[data-cancel], [data-back]");
    if (!c) { return; }
    var form = c.closest("form"), mine = form ? (dirty.indexOf(form) >= 0 ? [form] : []) : dirty;
    if (c.hasAttribute("data-back")) { mine = dirty; }
    if (mine.length && !window.confirm(unsaved())) { e.preventDefault(); return; }
    if (c.type === "reset") { dirty = dirty.filter(function (f) { return f !== form; }); } else { leaving = true; }
  });
  // New bill | Past bills switch: swap the page in place, so Back (phone or header) leaves the bill screen in one step
  // instead of walking back through every New/Past tap (founder 2026-12-19: "not consistent routing")
  document.addEventListener("click", function (e) {
    var a = e.target.closest("a[data-tabswap]");
    if (!a || e.defaultPrevented || e.ctrlKey || e.metaKey || e.shiftKey || e.button) { return; }
    e.preventDefault();
    if (a.getAttribute("aria-current") === "page") { return; }
    if (dirty.length && !window.confirm(unsaved())) { return; }
    leaving = true;
    navHow = "replace";
    window.location.replace(a.href);
  });
  window.addEventListener("beforeunload", function (e) {
    if (!leaving && dirty.length) { e.preventDefault(); e.returnValue = ""; }
  });
  window.addEventListener("pageshow", function () { leaving = false; });

  // ---- Back = the screen you came from (founder 2026-12-19: "check the position of back button and redirection in
  // all the menu"). The header ← links to the screen's usual parent, which is used when the page was opened fresh
  // (a shared link, a phone alert) or without JavaScript. Otherwise this tab keeps a trail of the screens it went
  // through (sessionStorage) and ← goes back to the one before, in one tap, the same way the phone's Back would:
  //  - a form that was saved (its page has a Cancel link) leaves the trail: ← after Save never opens the form again;
  //  - a "saved" card (?made=1) and a form shown again after a refused Save leave the trail once you go on, so
  //    Next bill -> ← goes where you were before the bills, not back through every bill made;
  //  - opening a screen that is already on the trail cuts the trail back to it (no A -> B -> A -> B loops);
  //  - a bottom tab, or a screen without ← (Home, Customers, Items, More), starts a new trail.
  // Each page's history entry carries its number (history.state.bsN), so ← walks the browser's own history back
  // (history.go) to that screen: the phone's Back button then agrees with the header ←.
  var NAV = "bs-nav", NAV_HOW = "bs-nav-how", NAV_MAX = 40, navHow = null;
  var navRead = function (k) { try { return JSON.parse(sessionStorage.getItem(k)); } catch (err) { return null; } };
  var navWrite = function (k, val) { try { sessionStorage.setItem(k, JSON.stringify(val)); } catch (err) { /* off */ } };
  var navTrail = function () { var t = navRead(NAV); return Array.isArray(t) ? t : []; };
  var navNum = function () { var st = window.history && history.state; return st && typeof st.bsN === "number" ? st.bsN : null; };
  var navSetNum = function (n) {
    if (!window.history || !history.replaceState) { return; }
    var st = history.state && typeof history.state === "object" ? history.state : {};
    st.bsN = n;
    try { history.replaceState(st, ""); } catch (err) { /* keep going without numbers */ }
  };
  var navRoot = function () { return !document.querySelector("header.top a[data-back]"); };
  document.addEventListener("click", function () { navHow = null; }, true);  // a new tap: forget an earlier submit
  document.addEventListener("click", function (e) {
    if (!e.defaultPrevented && e.target.closest("nav.tabs a")) { navHow = "tab"; }
  });
  document.addEventListener("submit", function (e) {
    if (e.defaultPrevented) { return; }
    var f = e.target, sub = e.submitter;
    if ((f.getAttribute("target") || (sub && sub.getAttribute("formtarget")) || "_self") !== "_self") { return; }
    var post = ((sub && sub.getAttribute("formmethod")) || f.getAttribute("method") || "get").toLowerCase() === "post";
    navHow = post && f.id !== "voice" && document.querySelector("main a[data-cancel]") ? "post" : "link";
  });
  window.addEventListener("pagehide", function () {
    var t = navTrail(), cur = t[t.length - 1];
    if (cur) { navWrite(NAV_HOW, { how: navHow || "link", k: cur.k, n: cur.n }); }
  });
  window.addEventListener("pageshow", function () {
    var how = navRead(NAV_HOW);
    try { sessionStorage.removeItem(NAV_HOW); } catch (err) { /* off */ }
    var trail = navTrail(), top = trail[trail.length - 1], n = navNum();
    if (n === null) {  // a new history entry: one more than the page it was opened from (same when replaced)
      n = how && top && how.k === top.k && how.n === top.n ? top.n + (how.how === "replace" ? 0 : 1) : 0;
      navSetNum(n);
    }
    trail = trail.filter(function (e) { return e.n < n; });  // forward pages (Back was used) and a replaced page
    if (how && how.how === "post") {
      trail = trail.filter(function (e) { return !(e.k === how.k && e.n === how.n); });
    }
    while (trail.length && trail[trail.length - 1].t) { trail.pop(); }
    if (navRoot() || (how && how.how === "tab") || n === 0) { trail = []; }
    var key = location.pathname;
    trail = trail.filter(function (e) { return e.k !== key; });
    trail.push({ k: key, u: location.pathname + location.search, n: n,
      t: /[?&]made=1(&|$)/.test(location.search) || document.body.hasAttribute("data-posted") });
    navWrite(NAV, trail.slice(-NAV_MAX));
  });
  document.addEventListener("click", function (e) {
    var a = e.target.closest("header.top a[data-back]");
    if (!a || e.defaultPrevented || e.ctrlKey || e.metaKey || e.shiftKey || e.button) { return; }
    var t = navTrail(), cur = t[t.length - 1], prev = t[t.length - 2];
    if (!cur || !prev || cur.n !== navNum() || cur.k !== location.pathname) { navHow = "back"; return; }  // the link
    e.preventDefault();
    if (prev.n < cur.n) { history.go(prev.n - cur.n); } else { navHow = "replace"; location.replace(prev.u); }
  });

  // ---- Bluetooth receipt printer (ESC/POS). Chrome on Android: Web Bluetooth straight to a BLE printer;
  // otherwise (or if that fails) the RawBT app takes the same bytes by an Android intent. The server makes the
  // bytes (/app/bills/{id}/receipt.bin): text for English, pictures for Hindi/Tamil/Telugu, sized for the paper. ----
  var PRINTER_SERVICES = [
    "000018f0-0000-1000-8000-00805f9b34fb", "e7810a71-73ae-499d-8c15-faa9aef0c3f2",
    "49535343-fe7d-4ae5-8fa9-9fafd205e455", "0000ff00-0000-1000-8000-00805f9b34fb",
    "0000ffe0-0000-1000-8000-00805f9b34fb", "0000fee7-0000-1000-8000-00805f9b34fb",
    "0000ae30-0000-1000-8000-00805f9b34fb", "0000ae00-0000-1000-8000-00805f9b34fb"
  ];
  var printer = null;  // {device, ch} while the page is open
  var PRINTER_KEY = "bs-printer";
  function receiptBytes(url) {
    return fetch(url, { credentials: "same-origin" }).then(function (r) {
      if (!r.ok) { throw new Error("receipt " + r.status); }
      return r.arrayBuffer();
    }).then(function (b) { return new Uint8Array(b); });
  }
  function writable(service) {
    return service.getCharacteristics().then(function (chars) {
      for (var i = 0; i < chars.length; i++) {
        var p = chars[i].properties;
        if (p.writeWithoutResponse || p.write) { return chars[i]; }
      }
      return null;
    });
  }
  function openPrinter(device) {
    return device.gatt.connect().then(function (server) {
      return server.getPrimaryServices();
    }).then(function (services) {
      var pick = function (i) {
        if (i >= services.length) { throw new Error("no writable characteristic"); }
        return writable(services[i]).then(function (ch) { return ch || pick(i + 1); });
      };
      return pick(0);
    }).then(function (ch) {
      printer = { device: device, ch: ch };
      try { localStorage.setItem(PRINTER_KEY, JSON.stringify({ id: device.id, name: device.name || "" })); } catch (e) {}
      device.addEventListener("gattserverdisconnected", function () { if (printer && printer.device === device) { printer = null; } });
      return printer;
    });
  }
  function knownPrinter() {
    if (printer && printer.device.gatt.connected) { return Promise.resolve(printer); }
    if (printer) { return openPrinter(printer.device); }
    var saved = null;
    try { saved = JSON.parse(localStorage.getItem(PRINTER_KEY) || "null"); } catch (e) {}
    if (!saved || !navigator.bluetooth.getDevices) { return Promise.resolve(null); }
    return navigator.bluetooth.getDevices().then(function (list) {
      var d = list.filter(function (x) { return x.id === saved.id; })[0];
      return d ? openPrinter(d).catch(function () { return null; }) : null;
    }).catch(function () { return null; });
  }
  function choosePrinter() {
    return navigator.bluetooth.requestDevice({ acceptAllDevices: true, optionalServices: PRINTER_SERVICES })
      .then(openPrinter);
  }
  function sendBytes(p, bytes) {
    var size = 100, at = 0;  // small writes: most cheap BLE printers take ~100-180 bytes a packet
    var noReply = p.ch.properties.writeWithoutResponse && p.ch.writeValueWithoutResponse;
    var next = function () {
      if (at >= bytes.length) { return Promise.resolve(); }
      var part = bytes.slice(at, at + size);
      at += size;
      var w = noReply ? p.ch.writeValueWithoutResponse(part)
        : (p.ch.writeValueWithResponse ? p.ch.writeValueWithResponse(part) : p.ch.writeValue(part));
      return w.then(function () {
        return noReply ? new Promise(function (ok) { setTimeout(ok, 15); }) : null;  // let the printer keep up
      }).then(next);
    };
    return next();
  }
  function toBase64(bytes) {
    var s = "";
    for (var i = 0; i < bytes.length; i += 8192) { s += String.fromCharCode.apply(null, bytes.subarray(i, i + 8192)); }
    return btoa(s);
  }
  function rawbt(bytes) {
    var a = document.createElement("a");  // Android opens RawBT (or its Play Store page) for this intent
    a.href = "intent:base64," + toBase64(bytes) + "#Intent;scheme=rawbt;package=ru.a402d.rawbtprinter;end;";
    document.body.appendChild(a);
    a.click();
    a.remove();
  }
  // Print or share card: the picked size + style go into the PDF / share / Bluetooth / preview links
  document.querySelectorAll("[data-gst-pick]").forEach(function (box) {
    var form = box.form || box.closest("form"), shop = box.getAttribute("data-shop-state");
    var sync = function () {
      var on = box.querySelector("input[type=radio]:checked"), v = on ? on.value : "";
      box.querySelectorAll(".pick label").forEach(function (l) { l.classList.toggle("on", l.querySelector("input").checked); });
      var g = box.querySelector("[data-gst-box]");
      if (g) { g.hidden = on && on.name === "want_gst" ? v !== "1" : true; }
      box.querySelectorAll("[data-kind-help]").forEach(function (p) { p.hidden = p.getAttribute("data-kind-help") !== v; });
      var gi = form && form.querySelector("[name=b_gstin]"), st = form && form.querySelector("[name=b_state]");
      var cust = gi && /^[0-9]{2}/.test(gi.value.trim()) ? gi.value.trim().slice(0, 2) : (st ? st.value : "");
      var inter = !!(shop && cust && cust !== shop);
      box.querySelectorAll("[data-split]").forEach(function (p) { p.hidden = p.getAttribute("data-split") !== (inter ? "inter" : "intra"); });
    };
    box.addEventListener("change", sync);
    if (form) { ["b_gstin", "b_state"].forEach(function (n) { var el = form.querySelector("[name=" + n + "]"); if (el) { el.addEventListener("input", sync); el.addEventListener("change", sync); } }); }
    sync();
  });
  document.querySelectorAll("[data-billout]").forEach(function (form) {
    var base = form.getAttribute("data-bill"), rw = form.getAttribute("data-rw") || "58";
    var pick = function (name) { var x = form.querySelector("input[name=" + name + "]:checked"); return x ? x.value : ""; };
    form.addEventListener("change", function () {
      var size = pick("size"), style = pick("style"), q = "size=" + size + (style ? "&style=" + style : "");
      var w = size === "58" || size === "80" ? size : rw, rq = "w=" + w + (style ? "&style=" + style : "");
      form.querySelectorAll(".pick label").forEach(function (l) { l.classList.toggle("on", l.querySelector("input").checked); });
      form.querySelectorAll("[data-style-help]").forEach(function (p) { p.hidden = p.getAttribute("data-style-help") !== style; });
      var pdf = form.querySelector("[data-out=pdf]");
      if (pdf) { pdf.href = base + ".pdf?" + q; pdf.setAttribute("data-share-file", base + ".pdf?" + q); }
      var png = form.querySelector("[data-out=png]");
      if (png) { png.src = base + "/receipt.png?" + rq; }
      form.setAttribute("data-receipt", base + "/receipt.bin?" + rq);
      var now = form.querySelector("[data-fmt-now]");
      if (now) {
        now.textContent = Array.prototype.map.call(form.querySelectorAll(".pick input:checked"),
          function (x) { return x.parentNode.textContent.trim(); }).join(" · ");
      }
    });
  });
  // Barcode labels page: the copies typed + paper + ticks go into the PDF / share / Bluetooth links
  document.querySelectorAll("form[data-labelform]").forEach(function (form) {
    var rw = form.getAttribute("data-rw") || "58", count = form.querySelector("[data-label-count]");
    var sync = function () {
      var parts = [], n = 0, size = "a4";
      new FormData(form).forEach(function (val, key) {
        if (/^n[0-9]+$/.test(key)) {
          var c = Math.max(0, Math.min(200, parseInt(val, 10) || 0));
          if (!c) { return; }
          n += c;
        }
        if (key === "size") { size = val; }
        parts.push(encodeURIComponent(key) + "=" + encodeURIComponent(val));
      });
      var q = parts.join("&");
      form.querySelectorAll(".pick label").forEach(function (l) { l.classList.toggle("on", l.querySelector("input").checked); });
      form.querySelectorAll("[data-a4-only]").forEach(function (el) { el.hidden = size !== "a4"; });
      var pdf = form.querySelector("[data-out=pdf]");
      if (pdf) { pdf.href = "/app/items/labels.pdf?" + q; pdf.setAttribute("data-share-file", "/app/items/labels.pdf?" + q); }
      var roll = size === "a4" ? rw : size;
      form.setAttribute("data-receipt", "/app/items/labels.bin?" + q.replace(/(^|&)size=[^&]*/, "$1size=" + roll));
      var raw = form.querySelector("[data-print-rawbt]");
      if (raw) { raw.href = form.getAttribute("data-receipt"); }
      if (count) { count.textContent = n === 1 ? count.getAttribute("data-one") : count.getAttribute("data-many").replace("{n}", n); }
      form.querySelectorAll("button:not([type=button]), [data-print-bt]").forEach(function (b) { b.disabled = n === 0; });
    };
    form.querySelectorAll("[data-copies]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var how = btn.getAttribute("data-copies");
        form.querySelectorAll("input.copies").forEach(function (i) {
          i.value = how === "stock" ? String(Math.min(200, parseInt(i.getAttribute("data-stock"), 10) || 0)) : how;
        });
        sync();
      });
    });
    form.addEventListener("input", sync);
    form.addEventListener("change", sync);
    sync();
  });
  document.querySelectorAll("[data-receipt]").forEach(function (box) {
    var url = function () { return box.getAttribute("data-receipt"); };
    var status = box.querySelector("[data-print-status]");
    var main = box.querySelector("[data-print-bt]");
    var alt = box.querySelector("[data-print-rawbt]");
    var forget = box.querySelector("[data-print-forget]");
    var say = function (key, name) {
      if (status) { status.textContent = (box.getAttribute("data-" + key) || "").replace("{name}", name || ""); }
    };
    var hasBt = !!(navigator.bluetooth && navigator.bluetooth.requestDevice);
    if (!hasBt && main) { main.hidden = true; if (alt) { alt.classList.remove("alt"); } say("no-bt"); }
    var saved = null;
    try { saved = JSON.parse(localStorage.getItem(PRINTER_KEY) || "null"); } catch (e) {}
    if (saved && forget && hasBt) { forget.hidden = false; say("paired", saved.name); }
    if (forget) {
      forget.addEventListener("click", function () {
        try { localStorage.removeItem(PRINTER_KEY); } catch (e) {}
        if (printer && printer.device.gatt.connected) { printer.device.gatt.disconnect(); }
        printer = null; forget.hidden = true; say("forgot");
      });
    }
    if (main) {
      main.addEventListener("click", function () {
        var bytes = receiptBytes(url());  // starts now; the chooser must open while the tap still counts
        main.disabled = true; say("connecting");
        knownPrinter().then(function (p) { return p || choosePrinter(); }).then(function (p) {
          say("printing", p.device.name);
          return bytes.then(function (b) { return sendBytes(p, b); }).then(function () { return p; });
        }).then(function (p) {
          say("printed", p.device.name);
          if (forget) { forget.hidden = false; }
        }).catch(function (err) {
          if (err && err.name === "NotFoundError") { say("cancelled"); } else { say("bt-failed"); }
          if (window.console) { console.warn("receipt print", err); }
        }).finally(function () { main.disabled = false; });
      });
    }
    if (alt) {
      alt.addEventListener("click", function (e) {
        e.preventDefault();
        say("rawbt");
        receiptBytes(url()).then(rawbt).catch(function () { say("bt-failed"); });
      });
    }
  });

})();

// Customer box on New bill / quotation (review 2026-12-17): type a few letters and pick (the hidden contact_id), or
// keep the typed name for a new customer; Walk-in is one tap. Works without JS too: the name alone makes a customer.
(function () {
  document.querySelectorAll("[data-cpick]").forEach(function (box) {
    var id = box.querySelector("input[name=contact_id]"), name = box.querySelector("input[name=new_name]"),
      walk = box.querySelector("[data-walkin]"), note = box.querySelector("[data-cp-new]");
    if (!id || !name) { return; }
    // "new customer" only when nothing typed matches: hidden while suggestions are open
    function showNote() { if (note) { note.hidden = !(name.value.trim() && !id.value && name.getAttribute("aria-expanded") !== "true"); } }
    if (window.MutationObserver) { new MutationObserver(showNote).observe(name, { attributes: true, attributeFilter: ["aria-expanded"] }); }
    box.addEventListener("itempick", function (e) {
      if (e.detail && e.detail.id) { id.value = String(e.detail.id); }
      showNote();
    });
    name.addEventListener("input", function (e) { if (e.isTrusted !== false) { id.value = ""; } showNote(); });
    if (walk) {
      walk.addEventListener("click", function () {
        var on = walk.getAttribute("aria-pressed") !== "true";
        walk.setAttribute("aria-pressed", on ? "true" : "false");
        id.value = on ? "walkin" : "";
        name.hidden = on;
        if (on) { name.value = ""; } else { name.focus(); }
        showNote();
        id.dispatchEvent(new Event("change", { bubbles: true }));
      });
    }
  });
})();

// Lists that filter as you type (review 2026-12-17): a GET form with data-live fetches its own page in the background
// and swaps the [data-live-results] blocks, so the keyboard stays open; the Show / search button stays for no-JS.
(function () {
  var forms = document.querySelectorAll("form[data-live]");
  if (!forms.length || !window.fetch || !window.DOMParser) { return; }
  forms.forEach(function (form) {
    form.querySelectorAll("[data-live-hide]").forEach(function (b) { b.hidden = true; });
    var timer = null, ctl = null, last = "";
    function run() {
      var qs = new URLSearchParams(new FormData(form)).toString(), url = form.action.split("?")[0] + (qs ? "?" + qs : "");
      if (url === last) { return; }
      last = url;
      if (ctl) { ctl.abort(); }
      ctl = window.AbortController ? new AbortController() : null;
      document.querySelectorAll("[data-live-results]").forEach(function (el) { el.setAttribute("aria-busy", "true"); });
      fetch(url, { credentials: "same-origin", signal: ctl ? ctl.signal : undefined })
        .then(function (r) { return r.ok ? r.text() : null; })
        .then(function (html) {
          if (!html) { window.location = url; return; }
          var doc = new DOMParser().parseFromString(html, "text/html");
          document.querySelectorAll("[data-live-results]").forEach(function (el) {
            var fresh = el.id && doc.getElementById(el.id);
            if (fresh) { el.innerHTML = fresh.innerHTML; }
            el.removeAttribute("aria-busy");
          });
          if (window.history && history.replaceState) { history.replaceState(history.state, "", url); }  // keeps bsN (Back)
          document.dispatchEvent(new Event("bs:swapped"));  // the ticks of a bulk bar go back on
        })
        .catch(function () {});
    }
    form.addEventListener("input", function (e) {
      if (!e.target.matches("input[type=search],input[type=text],input:not([type])")) { return; }
      clearTimeout(timer); timer = setTimeout(run, 300);
    });
    form.addEventListener("change", function (e) { if (e.target.matches("select,input[type=date]")) { clearTimeout(timer); run(); } });
    form.addEventListener("submit", function (e) { e.preventDefault(); clearTimeout(timer); run(); });
  });
})();

// Pick many rows, then one action for all of them (_bulk.html): "☑ Select" shows a tick box on each row and the bar
// above the tabs ("n selected", Select all, Done, the actions). The ticks are kept while the list is searched as you
// type; rows ticked but no longer shown are still sent. An action button stays off until something is ticked.
(function () {
  var forms = document.querySelectorAll("form[data-bulk]");
  if (!forms.length || !window.Set) { return; }
  document.body.classList.add("has-bulk");
  forms.forEach(function (form) {
    var id = form.id, chosen = new Set(), count = form.querySelector("[data-bulk-count]");
    var all = form.querySelector("[data-bulk-all]"), allText = all.textContent;
    var toggles = document.querySelectorAll('[data-bulk-toggle="' + id + '"]');
    var boxes = function () { return Array.prototype.slice.call(document.querySelectorAll('input.selbox[form="' + id + '"]')); };
    var panels = function () { return form.querySelectorAll(".bulk-panel"); };
    var row = function (b) { var r = b.closest("tr, li"); if (r) { r.classList.toggle("picked", b.checked); } };
    panels().forEach(function (p) { p.hidden = true; });
    function show() {
      count.textContent = count.getAttribute("data-tpl").replace("{n}", chosen.size);
      form.querySelectorAll("[data-bulk-need]").forEach(function (b) { b.disabled = !chosen.size; });
      form.querySelectorAll("[data-confirm-tpl]").forEach(function (b) {
        b.setAttribute("data-confirm", b.getAttribute("data-confirm-tpl").replace("{n}", chosen.size));
      });
      var shown = boxes();
      all.textContent = shown.length && shown.every(function (b) { return b.checked; }) ? all.getAttribute("data-none") : allText;
    }
    toggles.forEach(function (t) { t.setAttribute("data-off", t.textContent); });
    function open(on) {
      document.body.classList.toggle("picking", on);
      toggles.forEach(function (t) {
        t.setAttribute("aria-pressed", on ? "true" : "false");
        t.textContent = t.getAttribute(on ? "data-on" : "data-off") || t.textContent;
      });
      if (!on) {
        chosen.clear();
        boxes().forEach(function (b) { b.checked = false; row(b); });
        panels().forEach(function (p) { p.hidden = true; });
      }
      show();
    }
    toggles.forEach(function (t) { t.addEventListener("click", function () { open(!document.body.classList.contains("picking")); }); });
    form.querySelector("[data-bulk-close]").addEventListener("click", function () { open(false); });
    document.addEventListener("change", function (e) {
      var b = e.target;
      if (!b.matches || !b.matches('input.selbox[form="' + id + '"]')) { return; }
      if (b.checked) { chosen.add(b.value); } else { chosen.delete(b.value); }
      row(b); show();
    });
    // While ticking, a tap anywhere on a row ticks it (row buttons are hidden, a row's link doesn't open).
    document.addEventListener("click", function (e) {
      if (!document.body.classList.contains("picking") || e.target.closest(".bulkbar, input.selbox")) { return; }
      var r = e.target.closest("tr, li"), b = r && r.querySelector('input.selbox[form="' + id + '"]');
      if (!b) { return; }
      e.preventDefault();
      b.checked = !b.checked;
      b.dispatchEvent(new Event("change", { bubbles: true }));
    });
    document.addEventListener("bs:swapped", function () {
      boxes().forEach(function (b) { b.checked = chosen.has(b.value); row(b); });
      show();
    });
    all.addEventListener("click", function () {
      var shown = boxes(), every = shown.length && shown.every(function (b) { return b.checked; });
      shown.forEach(function (b) {
        b.checked = !every;
        if (b.checked) { chosen.add(b.value); } else { chosen.delete(b.value); }
        row(b);
      });
      show();
    });
    form.querySelectorAll("[data-bulk-panel]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var name = btn.getAttribute("data-bulk-panel");
        panels().forEach(function (p) { p.hidden = !(p.getAttribute("data-panel") === name && p.hidden); });
        var first = form.querySelector('.bulk-panel[data-panel="' + name + '"]:not([hidden]) input, .bulk-panel[data-panel="' + name + '"]:not([hidden]) select');
        if (first && first.type !== "file") { first.focus(); }
      });
    });
    // Enter in a panel's box means that panel's own button, not the bar's first one.
    form.addEventListener("keydown", function (e) {
      var p = e.key === "Enter" && e.target.closest(".bulk-panel");
      var go = p && p.querySelector("button[name=action]");
      if (go) { e.preventDefault(); go.click(); }
    });
    form.addEventListener("submit", function (e) {
      if (!chosen.size) { e.preventDefault(); return; }
      form.querySelectorAll("input[data-kept]").forEach(function (i) { i.remove(); });
      var here = {};
      boxes().forEach(function (b) { if (b.checked) { here[b.value] = 1; } });
      chosen.forEach(function (val) {
        if (here[val]) { return; }
        var i = document.createElement("input");
        i.type = "hidden"; i.name = "ids"; i.value = val; i.setAttribute("data-kept", "");
        form.appendChild(i);
      });
    });
    show();
  });
})();

// A link to a form folded behind "+ Add ..." (e.g. /app/leads#add) opens it.
(function () {
  var id = window.location.hash.slice(1), el = id && document.getElementById(id), box = el && el.closest("details.addbox");
  if (box) { box.open = true; }
})();

// Period and month pickers (GST, reports, books, expenses, statement) work like the lists that filter as you type:
// a new date, month or choice shows that page at once and the Show button is hidden (it stays for no-JS).
(function () {
  document.querySelectorAll("form[data-auto]").forEach(function (form) {
    form.querySelectorAll("[data-auto-hide]").forEach(function (b) { b.hidden = true; });
    var timer = null;
    form.addEventListener("change", function (e) {
      var el = e.target;
      if (!el.matches("select,input[type=date],input[type=month]")) { return; }
      if (el.type !== "select-one" && !/^(19|20)\d\d-/.test(el.value)) { return; }  // a year still being typed
      clearTimeout(timer);
      timer = setTimeout(function () { if (!form.checkValidity || form.checkValidity()) { form.submit(); } }, 500);
    });
  });
})();

(function () {
  // sticky Save bar on long count / adjust lists: says how many rows were typed so far (review 2026-12-17)
  document.querySelectorAll("[data-savecount]").forEach(function (out) {
    var form = out.closest("form"), words = out.getAttribute("data-savecount");
    if (!form) { return; }
    function show() {
      var n = 0;
      form.querySelectorAll("input[data-count-for]").forEach(function (i) { if (i.value.trim()) { n += 1; } });
      out.textContent = n ? words.replace("%N%", String(n)) : "";
    }
    form.addEventListener("input", show); form.addEventListener("change", show); show();
  });
})();

(function () {
  // "Fill details from GSTIN" (_gstin_fill.html): the state follows the GSTIN's first 2 digits as it is typed (free,
  // no request); the button, or a full 15-character GSTIN typed / pasted (once per number), asks /app/gstin/lookup
  // for the registry's name + address and fills only EMPTY fields. The owner checks them and presses Save.
  function field(id) { return id ? document.getElementById(id) : null; }
  function squeeze(v) { return (v || "").toUpperCase().replace(/[^0-9A-Z]/g, ""); }
  function put(el, value) {
    if (!el || !value) { return false; }
    if (el.value.trim() && el.value.trim().toLowerCase() !== value.toLowerCase()) { return "kept"; }
    if (el.value === value) { return false; }
    el.value = value;
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  }
  function setState(sel, code) {
    if (!sel || !code || sel.value === code || !sel.querySelector('option[value="' + code + '"]')) { return; }
    sel.value = code;
    sel.dispatchEvent(new Event("change", { bubbles: true }));
  }
  document.querySelectorAll("[data-gstin-for]").forEach(function (box) {
    var input = field(box.getAttribute("data-gstin-for")), go = box.querySelector("[data-gstin-go]");
    var msg = box.querySelector("[data-gstin-msg]"), form = box.closest("form");
    if (!input || !go || !form) { return; }
    var asked = {}, busy = false;
    function say(text, warn) { msg.textContent = text; msg.hidden = !text; msg.className = warn ? "small warn" : "small mut"; }
    function ask() {
      var g = squeeze(input.value), csrf = form.querySelector("input[name=csrf]");
      if (busy || g.length !== 15 || !csrf) { return; }
      busy = true; asked[g] = true; go.disabled = true; say(box.getAttribute("data-wait"));
      fetch("/app/gstin/lookup", { method: "POST", credentials: "same-origin", headers: { Accept: "application/json" },
        body: new URLSearchParams({ csrf: csrf.value, gstin: g }) })
        .then(function (r) { if (!r.ok) { throw new Error(r.status); } return r.json(); })
        .then(function (d) {
          if (!d.ok) { say(d.message, true); return; }
          setState(field(box.getAttribute("data-fill-state")), d.state_code);
          var kept = false;
          [["name", d.name], ["company", d.legal_name || d.name], ["address", d.address]].forEach(function (p) {
            if (put(field(box.getAttribute("data-fill-" + p[0])), p[1]) === "kept") { kept = true; }
          });
          say(d.message + (kept ? " " + d.kept : ""), d.warn);
        })
        .catch(function () { say(""); asked[g] = false; })
        .then(function () { busy = false; go.disabled = false; });
    }
    go.addEventListener("click", function () { ask(); });
    input.addEventListener("input", function () {
      var g = squeeze(input.value);
      if (g.length >= 2) { setState(field(box.getAttribute("data-fill-state")), g.slice(0, 2)); }
      if (g.length === 15 && !asked[g]) { ask(); }
    });
  });
})();

// item form / bulk Set category: a tap on a category chip puts it in the Category box (data-catpick = its id, default
// icat; a new name is simply typed)
document.addEventListener("click", function (e) {
  var b = e.target.closest && e.target.closest("[data-catpick] [data-cat]");
  if (!b) { return; }
  var box = document.getElementById(b.closest("[data-catpick]").getAttribute("data-catpick") || "icat");
  if (box) { box.value = b.getAttribute("data-cat"); box.dispatchEvent(new Event("input", { bubbles: true })); }
});

// Past bills filters (_past_filters.html): a quick period clears the From / To dates, a typed date makes the period
// "Dates I pick", and picking "Dates I pick" opens More filters at From. Capture phase: runs before the live search.
(function () {
  document.querySelectorAll("form[data-pastf]").forEach(function (form) {
    var sel = form.querySelector("[data-pf-period]"), dates = form.querySelectorAll("[data-pf-date]");
    if (!sel) { return; }
    form.addEventListener("change", function (e) {
      if (e.target === sel) {
        if (sel.value === "custom") {
          var d = form.querySelector("details.more"), first = dates[0];
          if (d) { d.open = true; }
          if (first) { first.focus(); }
          if (!dates[0].value && !dates[1].value) { e.stopImmediatePropagation(); }  // nothing to show yet
        } else {
          dates.forEach(function (x) { x.value = ""; });
        }
      } else if (e.target.matches("[data-pf-date]")) {
        sel.value = "custom";
      }
    }, true);
  });
})();

// data-show-if="name:value": a part of a form shown only while that radio is picked (expenses: the new category's
// name only after "+ New category"; walkthrough 2026-12-18)
(function () {
  function sync() {
    document.querySelectorAll("[data-show-if]").forEach(function (el) {
      var p = el.getAttribute("data-show-if").split(":"), f = el.closest("form") || document;
      var on = f.querySelector('input[name="' + p[0] + '"]:checked');
      el.hidden = !(on && on.value === p[1]);
    });
  }
  document.addEventListener("change", function (e) { if (e.target.type === "radio") { sync(); } });
  sync();
})();
