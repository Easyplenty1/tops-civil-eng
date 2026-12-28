/* 3.0 Dec: Send to WhatsApp. The message, the comment and the signature are put together here; the file(s) are
   fetched from the app and handed to WhatsApp (phone share screen), or saved for the PC. */
(function () {
  var box = document.getElementById("wa");
  if (!box) return;
  var $ = function (id) { return document.getElementById(id); };
  var out = $("wa-out");

  function grp() {
    var r = document.querySelector('input[name="wa-grp"]:checked');
    return r ? { name: r.value, link: r.getAttribute("data-link") || "" } : { name: "", link: "" };
  }
  function text() {
    var base = $("wa-base").value.replace(/\s+$/, "");
    if ($("nt-title")) {
      var t = $("nt-title").value.trim(), w = $("nt-when").value.trim(), v = $("nt-where").value.trim();
      var head = (t ? "*" + t + "*\n\n" : "") + (w ? "Date and time: *" + w + "*\n" : "") + (v ? "Venue: *" + v + "*\n" : "");
      base = (head + (base ? "\n" + base : "")).trim();
    }
    var note = $("wa-note").value.trim();
    var s = base + (note ? "\n\n*Note:* " + note : "");
    var sig = $("wa-sig").value.trim();
    return (s + (sig ? "\n\n" + sig : "")).trim();
  }
  function files() {
    return Array.prototype.slice.call(document.querySelectorAll(".wa-file:checked")).map(function (c) {
      return { url: c.value, label: c.getAttribute("data-label") };
    });
  }
  function preview() {
    $("wa-preview").textContent = text();
    var g = grp();
    $("wa-open").hidden = !g.link;
  }
  ["wa-base", "wa-note", "nt-title", "nt-when", "nt-where"].forEach(function (id) {
    if ($(id)) $(id).addEventListener("input", preview);
  });
  document.querySelectorAll('input[name="wa-grp"], .wa-file').forEach(function (r) { r.addEventListener("change", preview); });
  preview();

  function log(how) {
    var fd = new FormData();
    fd.append("csrf", box.getAttribute("data-csrf")); fd.append("k", box.getAttribute("data-k"));
    fd.append("grp", grp().name + (how ? " (" + how + ")" : "")); fd.append("text", text());
    fd.append("files", files().map(function (f) { return f.label; }).join(", "));
    try { fetch(box.getAttribute("data-log"), { method: "POST", body: fd, credentials: "same-origin" }); } catch (e) {}
  }
  function nameOf(resp, label) {
    var cd = resp.headers.get("Content-Disposition") || "";
    var m = /filename\*=UTF-8''([^;]+)/i.exec(cd) || /filename="?([^";]+)"?/i.exec(cd);
    return m ? decodeURIComponent(m[1]) : label.replace(/[^\w .()-]+/g, "_");
  }
  function fetchFiles() {
    return Promise.all(files().map(function (f) {
      return fetch(f.url, { credentials: "same-origin" }).then(function (r) {
        if (!r.ok) throw new Error(f.label + " could not be made (" + r.status + ")");
        var ct = r.headers.get("Content-Type") || "application/octet-stream";
        if (ct.indexOf("text/html") === 0) throw new Error(f.label + ": nothing to send yet");
        return r.blob().then(function (b) { return new File([b], nameOf(r, f.label), { type: ct.split(";")[0] }); });
      });
    }));
  }
  function save(fs) {
    fs.forEach(function (f) {
      var a = document.createElement("a");
      a.href = URL.createObjectURL(f); a.download = f.name; document.body.appendChild(a); a.click();
      setTimeout(function () { URL.revokeObjectURL(a.href); a.remove(); }, 4000);
    });
  }
  function copy() {
    var t = text();
    if (navigator.clipboard && window.isSecureContext) return navigator.clipboard.writeText(t);
    var ta = document.createElement("textarea"); ta.value = t; document.body.appendChild(ta); ta.select();
    try { document.execCommand("copy"); } catch (e) {} ta.remove(); return Promise.resolve();
  }
  function say(t) { out.textContent = t; }

  $("wa-go").addEventListener("click", function () {
    var t = text();
    say("Getting it ready…");
    fetchFiles().then(function (fs) {
      if (window.AndroidBridge && window.AndroidBridge.shareFiles) {      // inside the TOPS Results app (APK)
        return Promise.all(fs.map(function (f) {
          return new Promise(function (ok) { var r = new FileReader(); r.onload = function () { ok({ name: f.name, mime: f.type || "application/octet-stream", b64: String(r.result).split(",")[1] }); }; r.readAsDataURL(f); });
        })).then(function (list) {
          window.AndroidBridge.shareFiles(JSON.stringify(list), t);
          log("app share"); say("✔ Handed to WhatsApp" + (fs.length ? " with the file(s)" : "") + ". Pick the group and tap Send.");
        });
      }
      if (navigator.share && (!fs.length || (navigator.canShare && navigator.canShare({ files: fs })))) {
        var data = fs.length ? { files: fs, text: t } : { text: t };
        return navigator.share(data).then(function () { log("share"); say("✔ Handed to WhatsApp. Pick the group and tap Send."); })
          .catch(function (e) { if (e && e.name === "AbortError") say("Not sent."); else throw e; });
      }
      if (fs.length) save(fs);
      copy();
      window.open("https://wa.me/?text=" + encodeURIComponent(t), "_blank");
      log("web");
      say(fs.length ? "✔ WhatsApp opened with the message. The file(s) were saved to Downloads: attach them in the chat (📎)."
        : "✔ WhatsApp opened with the message. Pick the group and tap Send.");
    }).catch(function (e) { say("⚠ " + (e && e.message ? e.message : e)); });
  });
  $("wa-desk").addEventListener("click", function () {
    var t = text();
    fetchFiles().then(function (fs) {
      if (fs.length) save(fs);
      copy();
      location.href = "whatsapp://send?text=" + encodeURIComponent(t);
      log("desktop");
      say("✔ WhatsApp Desktop opened with the message (it is also copied: paste it with Ctrl+V if needed)."
        + (fs.length ? " The file(s) were saved to Downloads: drag them into the chat." : "")
        + " No WhatsApp Desktop? Use Send with WhatsApp, which opens WhatsApp Web.");
    }).catch(function (e) { say("⚠ " + (e && e.message ? e.message : e)); });
  });
  $("wa-copy").addEventListener("click", function () { copy(); say("✔ Copied. Paste it in WhatsApp."); });
  $("wa-open").addEventListener("click", function () {
    copy(); var g = grp(); if (g.link) window.open(g.link, "_blank");
    log("group link"); say("✔ The message is copied. In the group, paste it (long press, Paste) and send.");
  });
})();
