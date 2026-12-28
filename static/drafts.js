/* v4.1 — unfinished work is never lost.
   Every POST form keeps what you type / choose as a DRAFT (host PC + this browser) until you press Save.
   Coming back: the work is brought back, with "Save it now" / "Discard it", at the same place on the page.
   "+ Add a new lecturer…" in lecturer drop-downs adds the name without leaving the page. */
(function () {
  var D = window.__DRAFTS;
  if (!D) return;
  var SKIP_ACTION = /(login|logout|forgot|password|delete|reset|restore|publish|approve|review|seen|release|unrelease|pullback|submit|clear|drafts\/|quick|skip|storage|backup|logo)/i;
  var LS = 'tops-draft:' + D.owner + ':';
  var here = location.pathname + location.search;

  function ls(op, k, v) { try { if (op === 'get') return localStorage.getItem(LS + k); if (op === 'set') localStorage.setItem(LS + k, v); else localStorage.removeItem(LS + k); } catch (e) { return null; } }
  function fields(f) {
    return [].filter.call(f.elements, function (el) {
      if (!el.name || el.disabled || el.name === 'csrf') return false;
      var t = (el.type || '').toLowerCase();
      return ['file', 'password', 'hidden', 'submit', 'button', 'reset', 'image'].indexOf(t) < 0;
    });
  }
  function eligible(f) {
    if ((f.method || '').toLowerCase() !== 'post') return false;
    if (f.classList.contains('no-draft') || f.id === 'entry-form' || f.id === 'proj-form') return false;
    if (SKIP_ACTION.test(f.getAttribute('action') || '')) return false;
    var fs = fields(f);
    return fs.some(function (el) { return /^(text|number|email|tel|date|search|url|textarea|select-one|select-multiple|checkbox|radio)$/.test(el.type) || el.tagName === 'TEXTAREA'; });
  }
  function snap(f) {
    var o = {};
    fields(f).forEach(function (el) {
      var t = el.type;
      if (t === 'checkbox' || t === 'radio') o[el.name + '=' + el.value] = el.checked ? 1 : 0;
      else if (t === 'select-multiple') o[el.name] = [].filter.call(el.options, function (x) { return x.selected; }).map(function (x) { return x.value; });
      else o[el.name] = el.value;
    });
    return o;
  }
  function apply(f, o) {
    fields(f).forEach(function (el) {
      var t = el.type;
      if (t === 'checkbox' || t === 'radio') { var k = el.name + '=' + el.value; if (k in o) el.checked = !!o[k]; }
      else if (t === 'select-multiple') { if (o[el.name]) [].forEach.call(el.options, function (x) { x.selected = o[el.name].indexOf(x.value) > -1; }); }
      else if (el.name in o) {
        if (el.tagName === 'SELECT' && ![].some.call(el.options, function (x) { return x.value === o[el.name]; })) return;
        el.value = o[el.name];
      }
      if (el.classList.contains('st-sel') && el.onchange) { try { el.onchange(); } catch (e) {} }
    });
  }
  function same(a, b) { return JSON.stringify(a) === JSON.stringify(b); }
  function post(url, data, beacon) {
    var fd = new FormData(); fd.append('csrf', D.csrf);
    Object.keys(data).forEach(function (k) { [].concat(data[k]).forEach(function (v) { fd.append(k, v); }); });
    if (beacon && navigator.sendBeacon) { navigator.sendBeacon(url, fd); return Promise.resolve(); }
    return fetch(url, { method: 'POST', body: fd, credentials: 'same-origin' }).then(function (r) { return r.json(); }).catch(function () {});
  }
  function fmt(at) { return (at || '').replace('T', ' ').slice(0, 16); }
  function stamp() {                       // local time, the same form as the host PC: 2026-10-31 10:02:15
    var d = new Date(), p = function (n) { return (n < 10 ? '0' : '') + n; };
    return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) + ' ' + p(d.getHours()) + ':' + p(d.getMinutes()) + ':' + p(d.getSeconds());
  }

  var forms = [].filter.call(document.querySelectorAll('form'), eligible);
  var idx = {};
  forms.forEach(function (f) {
    var a = (f.getAttribute('action') || '').split('?')[0] || here.split('?')[0];
    idx[a] = (idx[a] || 0) + 1;
    var key = here + '|' + a + '|' + idx[a];
    var initial = snap(f), timer = null, dirty = false;
    // ---------------------------------------------------------- bring back
    var srv = D.here[key], loc = null;
    try { loc = JSON.parse(ls('get', key) || 'null'); } catch (e) { loc = null; }
    var d = null;
    if (srv) { try { d = JSON.parse(srv.data); d.at = srv.at; } catch (e) { d = null; } }
    if (loc && !srv && loc.synced) { ls('del', key); loc = null; }   // saved or discarded on another computer
    if (loc && (!d || (loc.at || '') > (d.at || ''))) d = loc;
    if (d && d.fields && !same(d.fields, initial)) {
      apply(f, d.fields);
      dirty = true;
      var bar = document.createElement('div');
      bar.className = 'draft-bar';
      bar.innerHTML = '<span>↩ <b>Your unfinished work was brought back</b> <small>(kept ' + fmt(d.at) + ')</small> — it is not saved yet.</span>' +
        '<button type="button" class="btn small green" data-a="save">💾 Save it now</button>' +
        '<button type="button" class="btn small ghost" data-a="discard">✖ Discard it</button>';
      f.parentNode.insertBefore(bar, f);
      bar.addEventListener('click', function (e) {
        var a2 = e.target.getAttribute('data-a');
        if (a2 === 'save') {
          var b = f.querySelector('button[name=go][value=stay]') || f.querySelector('button:not([type=button]):not([name=delete_one]), input[type=submit]');
          if (f.requestSubmit) f.requestSubmit(b || undefined); else f.submit();
        } else if (a2 === 'discard') {
          ls('del', key); post(D.del, { key: key }).then(function () { location.reload(); });
        }
      });
      if (d.scroll) setTimeout(function () { window.scrollTo(0, d.scroll); }, 60);
    }
    // ---------------------------------------------------------------- keep
    function keep(beacon) {
      var now = snap(f);
      if (same(now, initial)) {
        if (dirty) { ls('del', key); post(D.del, { key: key }, beacon); dirty = false; }
        return;
      }
      dirty = true;
      var rec = { fields: now, at: stamp(), scroll: window.scrollY };
      if (beacon && navigator.sendBeacon) rec.synced = 1;              // sent to the host PC as the page closes
      ls('set', key, JSON.stringify(rec));
      var p = post(D.save, { key: key, url: here, title: document.title, data: JSON.stringify(rec) }, beacon);
      if (!beacon) p.then(function (j) { if (j && j.ok) { rec.synced = 1; ls('set', key, JSON.stringify(rec)); } });
    }
    function later() { clearTimeout(timer); timer = setTimeout(function () { timer = null; keep(false); }, 1200); }
    f.addEventListener('input', later);
    f.addEventListener('change', later);
    f.addEventListener('submit', function () {        // saved for real: the draft is no longer needed
      clearTimeout(timer); timer = null; ls('del', key); post(D.del, { key: key }, true); dirty = false; f.__sent = true;
    });
    window.addEventListener('pagehide', function () { if (!f.__sent && timer) { clearTimeout(timer); timer = null; keep(true); } });
    f.__draftKeep = function () { clearTimeout(timer); timer = null; keep(false); };
  });

  // ------------------------------------------------- chip: unfinished work elsewhere
  var keysHere = Object.keys(D.here);
  var others = D.all.filter(function (x) { return x.url !== here; });
  if (others.length) {
    var chip = document.createElement('div');
    chip.className = 'draft-chip';
    chip.innerHTML = '<button type="button" class="dc-t">✏ Unfinished work <b>' + others.length + '</b></button><div class="dc-list">' +
      others.slice(0, 8).map(function (x) {
        return '<a href="' + x.url.replace(/"/g, '&quot;') + '">' + (x.title || x.url).replace(/</g, '&lt;').replace(/ · TOPS Result Web| · Result Web/, '') +
          '<small>' + x.at + '</small></a>';
      }).join('') + '<small class="dc-note">Not saved yet — open it and press Save.</small></div>';
    document.body.appendChild(chip);
    chip.querySelector('.dc-t').addEventListener('click', function () { chip.classList.toggle('open'); });
  }

  // ------------------------------------------------------ + Add a new lecturer…
  if (D.quick_staff) {
    var sels = [].filter.call(document.querySelectorAll('select[data-add=staff]'), function (s) { return s.form; });
    sels.forEach(function (s) {
      var o = document.createElement('option'); o.value = '__add'; o.textContent = '＋ Add a new lecturer…'; s.appendChild(o);
      var prev = s.value;
      s.addEventListener('focus', function () { prev = s.value; });
      s.addEventListener('change', function () {
        if (s.value !== '__add') { prev = s.value; return; }
        var name = window.prompt('New lecturer — full name with the title (e.g. Engr. Bello Musa):', '');
        if (!name) { s.value = prev; return; }
        post(D.quick_staff, { name: name }).then(function (j) {
          if (!j || !j.ok) { window.alert((j && j.error) || 'Could not add the lecturer.'); s.value = prev; return; }
          sels.forEach(function (x) {
            if (![].some.call(x.options, function (op) { return op.value === String(j.id); })) {
              var op = document.createElement('option'); op.value = j.id; op.textContent = j.name;
              x.insertBefore(op, x.querySelector('option[value="__add"]'));
            }
          });
          s.value = String(j.id); prev = s.value;
          if (s.form && s.form.__draftKeep) s.form.__draftKeep();
        });
      });
    });
  }
})();
