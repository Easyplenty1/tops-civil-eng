/* 3.0 Online: the phone home screen (icon groups) and the bottom bar, for staff on phone sized screens.
   Built from the side menu, so each person sees exactly what he is allowed to see. */
(function () {
  if (window.matchMedia && !window.matchMedia("(max-width: 760px)").matches) return;
  var nav = document.querySelector("nav.side");
  if (!nav) return;
  var GROUPS = [
    ["Results", ["Load Saved Work", "Broadsheet", "Charts", "Detail Result Sheet", "Students", "New result sheet",
                 "Reports", "Success Failure Rate", "Results collation", "Student result check"]],
    ["Teaching", ["AI in class", "Lecture notes", "Live class", "Materials", "My classes", "Time Table", "Course curriculum"]],
    ["Exams", ["Exam collation", "Exam Questions", "Practical coverage"]],
    ["Department", ["Course Allocation", "Project Supervision", "Project Topics", "Student complaints", "Student Register",
                    "NELFUND list", "WhatsApp", "Comments", "Phone app", "Departments"]],
    ["Me", ["My account", "My Google Drive", "Backup", "Fingerprint"]],
    ["Management", ["AI key (department)", "Staff accounts", "Settings", "Activity log", "AI keys of the staff", "Email", "Network", "Features", "Adverts"]]
  ];
  var COLORS = ["#e6f4ea", "#e7effc", "#fff1dc", "#fde9e7", "#efe9fb", "#e3f4f4"];
  var links = Array.prototype.slice.call(nav.querySelectorAll("a[href]")).filter(function (a) { return a.querySelector(".ic"); });
  function label(a) {
    var c = a.cloneNode(true);
    c.querySelectorAll(".ic, .count").forEach(function (x) { x.remove(); });
    return c.textContent.replace(/\s+/g, " ").trim();
  }
  function groupOf(t) {
    for (var i = 0; i < GROUPS.length; i++)
      for (var j = 0; j < GROUPS[i][1].length; j++) if (t.indexOf(GROUPS[i][1][j]) === 0) return i;
    return GROUPS.length;
  }
  function find(words) {
    for (var i = 0; i < links.length; i++) { var t = label(links[i]); for (var j = 0; j < words.length; j++) if (t.indexOf(words[j]) === 0) return links[i]; }
    return null;
  }

  // ---------------------------------------------------------------- bottom bar ----
  var here = location.pathname;
  var home = find(["Dashboard"]), res = find(["Load Saved Work"]), add = find(["New result sheet"]),
      ai = find(["Lecture notes", "AI in class", "AI key (department)"]);
  var bar = document.createElement("div");
  bar.className = "m-bar";
  function item(a, ico, txt, cls) {
    var el = document.createElement("a");
    el.className = "m-it " + (cls || "");
    el.href = a ? a.getAttribute("href") : "#";
    if (a && a.getAttribute("href") === here) el.classList.add("on");
    el.innerHTML = '<span class="m-ico">' + ico + '</span><span>' + txt + '</span>';
    return el;
  }
  bar.appendChild(item(home, "🏠", "Home"));
  bar.appendChild(item(res, "📄", "Results"));
  bar.appendChild(item(add, "＋", "New", "m-new"));
  if (ai) bar.appendChild(item(ai, "✨", "AI"));
  var more = item(null, "☰", "More");
  more.addEventListener("click", function (e) { e.preventDefault(); document.body.classList.toggle("nav-open"); });
  bar.appendChild(more);
  document.body.appendChild(bar);
  document.body.classList.add("has-mbar");

  // ------------------------------------------------------- home screen (dashboard) ----
  var box = document.getElementById("m-home");
  if (!box) return;
  var out = {};
  links.forEach(function (a) {
    var t = label(a);
    if (t === "Dashboard") return;
    var g = groupOf(t);
    (out[g] = out[g] || []).push({a: a, t: t, ic: a.querySelector(".ic").textContent.trim(), n: (a.querySelector(".count") || {}).textContent});
  });
  var html = "";
  Object.keys(out).sort(function (x, y) { return x - y; }).forEach(function (g) {
    html += '<h3 class="m-grp">' + (GROUPS[g] ? GROUPS[g][0] : "More") + '</h3><div class="m-grid">';
    out[g].forEach(function (x, i) {
      html += '<a class="m-tile" href="' + x.a.getAttribute("href") + '"><span class="m-tic" style="background:' +
        COLORS[(i + Number(g)) % COLORS.length] + '">' + x.ic.replace(/</g, "&lt;") + (x.n ? '<b class="m-badge">' + x.n + '</b>' : "") +
        '</span><span class="m-tl">' + x.t.replace(/</g, "&lt;") + '</span></a>';
    });
    html += "</div>";
  });
  box.innerHTML = html;
  box.hidden = false;
})();
