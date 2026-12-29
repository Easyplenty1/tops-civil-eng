/* 3.0 (Nov): 👆 fingerprint / face sign-in with the browser's passkeys (WebAuthn). */
(function () {
  function b2a(buf) {
    var s = '', b = new Uint8Array(buf);
    for (var i = 0; i < b.length; i++) s += String.fromCharCode(b[i]);
    return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
  }
  function a2b(s) {
    s = s.replace(/-/g, '+').replace(/_/g, '/'); while (s.length % 4) s += '=';
    var r = atob(s), b = new Uint8Array(r.length);
    for (var i = 0; i < r.length; i++) b[i] = r.charCodeAt(i);
    return b.buffer;
  }
  function post(url, fields) {
    var fd = new FormData();
    fd.append('csrf', window.TOPS_CSRF || '');
    for (var k in fields) fd.append(k, fields[k]);
    return fetch(url, {method: 'POST', body: fd, credentials: 'same-origin', headers: {'X-Requested-With': 'fetch'}})
      .then(function (r) { return r.json().catch(function () { return {ok: false, error: 'The app did not answer (' + r.status + '). Refresh the page and try again.'}; }); })
      .then(function (j) { if (j && j.stale) setTimeout(function () { location.reload(); }, 1500); return j; });
  }
  function supported() {
    return !!(window.PublicKeyCredential && navigator.credentials && window.isSecureContext);
  }
  function why(e) {
    var n = e && e.name;
    if (n === 'NotAllowedError') {
      var warn = location.protocol === 'https:' && !/^(localhost|127\.)/.test(location.hostname)
        ? ' If the address bar shows "Not secure", install the certificate first (page /trust)' +
          (/^(localhost|127\.)/.test(location.hostname) ? '' : ', or on the server PC use http://localhost:' + (location.port === '5443' ? '5000' : location.port) + '.') : '';
      return 'Not completed. Check: (1) fingerprint / face / PIN is set up on this device (Windows: Settings, Accounts, Sign-in options, Windows Hello; phone: screen lock and fingerprint), ' +
             '(2) you touched the sensor or entered the PIN before the window closed.' + warn;
    }
    if (n === 'InvalidStateError') return 'This device is already registered for this account.';
    if (n === 'SecurityError') return 'This address is not secure enough for fingerprint / face. Use the secure name address.';
    if (n === 'NotSupportedError') return 'This device has no fingerprint reader or face camera set up (Windows Hello / screen lock).';
    return (e && e.message) || String(e);
  }
  function say(el, msg, bad) {
    if (!el) { alert(msg); return; }
    el.hidden = false; el.textContent = msg; el.className = 'flash ' + (bad ? 'error' : 'ok');
  }

  window.topsPasskeyAdd = function (btn, out) {
    if (!supported()) return say(out, 'This browser or address cannot use fingerprint / face. Open the app on its secure name address.', true);
    var dev = (document.getElementById('pk-device') || {}).value || '';
    btn.disabled = true;
    post('/passkey/register/begin', {device: dev}).then(function (o) {
      if (o.ok === false) throw {message: o.error};
      o.challenge = a2b(o.challenge); o.user.id = a2b(o.user.id);
      (o.excludeCredentials || []).forEach(function (c) { c.id = a2b(c.id); });
      return navigator.credentials.create({publicKey: o});
    }).then(function (c) {
      var t = c.response.getTransports ? c.response.getTransports() : [];
      return post('/passkey/register/finish', {data: JSON.stringify({
        id: c.id, rawId: b2a(c.rawId), type: c.type,
        response: {clientDataJSON: b2a(c.response.clientDataJSON), attestationObject: b2a(c.response.attestationObject), transports: t},
        clientExtensionResults: {}})});
    }).then(function (r) {
      if (!r.ok) throw {message: r.error};
      say(out, r.msg, false); setTimeout(function () { location.reload(); }, 1800);
    }).catch(function (e) { say(out, why(e), true); }).then(function () { btn.disabled = false; });
  };

  window.topsPasskeyLogin = function (btn, out) {
    if (!supported()) return say(out, 'This browser or address cannot use fingerprint / face. Open the secure name address below.', true);
    btn.disabled = true;
    post('/passkey/login/begin', {}).then(function (o) {
      if (o.ok === false) throw {message: o.error};
      o.challenge = a2b(o.challenge);
      (o.allowCredentials || []).forEach(function (c) { c.id = a2b(c.id); });
      return navigator.credentials.get({publicKey: o});
    }).then(function (c) {
      var nx = (location.search.match(/[?&]next=([^&]+)/) || [])[1];
      return post('/passkey/login/finish', {next: nx ? decodeURIComponent(nx) : '', data: JSON.stringify({
        id: c.id, rawId: b2a(c.rawId), type: c.type,
        response: {clientDataJSON: b2a(c.response.clientDataJSON), authenticatorData: b2a(c.response.authenticatorData),
                   signature: b2a(c.response.signature), userHandle: c.response.userHandle ? b2a(c.response.userHandle) : null},
        clientExtensionResults: {}})});
    }).then(function (r) {
      if (!r.ok) throw {message: r.error};
      location.href = r.go;
    }).catch(function (e) { say(out, why(e), true); btn.disabled = false; });
  };
})();
