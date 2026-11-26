/* In-browser port of scripts/lint_prompt.py (no-plastic 0.1.0). No dependencies, no network, no storage.
   The regular expressions are exported from the Python source into <script id="ug-data"> and translated here,
   so the two linters read the same rules. tests/test_site.py runs both over every example and edge prompts and
   fails on any difference in score, mode, matches or generated text. */
(function () {
  "use strict";
  var D = null, C = null;

  // ---- Python regex -> JS regex (Unicode-exact for \w \d \s \b . $)
  var WS = "\\t-\\r\\x1c-\\x20\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000";
  var WC = "\\p{L}\\p{N}_";
  var WORD_RE = /[A-Za-z0-9][A-Za-z0-9'’\-\/.]*/g;

  function tr(p) {
    var i = 0, out = "", cls = false;
    if (p.indexOf("(?i)") === 0) p = p.slice(4);
    while (i < p.length) {
      var c = p.charAt(i);
      if (c === "\\") {
        var n = p.charAt(i + 1); i += 2;
        if (n === "w") out += cls ? WC : "[" + WC + "]";
        else if (n === "d") out += "\\p{Nd}";
        else if (n === "s") out += cls ? WS : "[" + WS + "]";
        else if (n === "b") out += cls ? "\\x08" : "(?:(?<=[" + WC + "])(?![" + WC + "])|(?<![" + WC + "])(?=[" + WC + "]))";
        else out += "\\" + n;
        continue;
      }
      if (cls) { if (c === "]") cls = false; out += c; i++; continue; }
      if (c === "[") {
        cls = true; out += c; i++;
        if (p.charAt(i) === "^") { out += "^"; i++; }
        continue;
      }
      if (c === ".") { out += "[^\\n]"; i++; continue; }
      if (c === "$") { out += "(?=\\n?$)"; i++; continue; }
      out += c; i++;
    }
    return out;
  }

  function mk(p, g) {
    var ci = p.indexOf("(?i)") === 0;
    return new RegExp(tr(p), "u" + (ci ? "i" : "") + (g ? "g" : ""));
  }

  var WS_EDGE = null;
  function pyStrip(s) {
    if (!WS_EDGE) WS_EDGE = new RegExp("^[" + WS + "]+|[" + WS + "]+$", "g");
    return s.replace(WS_EDGE, "");
  }

  function esc(s) {
    return String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#x27;");
  }
  function capFirst(s) { return s.charAt(0).toUpperCase() + s.slice(1); }
  function plural(n, w) { return n + " " + w + (n === 1 ? "" : "s"); }
  function fmt(t, o) { return t.replace(/\{(\w+)\}/g, function (m, k) { return k in o ? o[k] : m; }); }

  function setData(d) {
    D = d;
    C = {
      gen: { cats: compile(d.gen.cats), flags: compile(d.gen.flags) },
      edit: { cats: compile(d.edit.cats), flags: compile(d.edit.flags) },
      verb: mk(d.verb, false), hint: mk(d.hint, false), negSplit: mk(d.negSplit, false),
      mjNo: mk(d.mjNo, true), mjParam: mk(d.mjParam, true), negated: mk(d.negated, false)
    };
  }
  function compile(list) {
    return list.map(function (c) { var o = {}; for (var k in c) o[k] = c[k]; o.rx = mk(c.re, true); return o; });
  }

  // ---- helpers ported from lint_prompt.py
  function wordCount(t) { return (t.match(WORD_RE) || []).length; }

  function find(rx, text, limit, skip) {
    var seen = new Set(), out = [], m, cps = null;
    rx.lastIndex = 0;
    while ((m = rx.exec(text)) !== null) {
      if (m[0] === "") { rx.lastIndex++; continue; }
      if (skip) {
        if (cps === null) cps = Array.from(text);
        var ci = Array.from(text.slice(0, m.index)).length;
        if (C.negated.test(cps.slice(Math.max(0, ci - 40), ci).join(""))) continue;
      }
      var key = m[0].toLowerCase();
      if (seen.has(key)) continue;
      seen.add(key);
      out.push(m[0]);
      if (out.length >= limit) break;
    }
    return out;
  }

  function splitNegative(text) {
    var neg = [], m = C.negSplit.exec(text);
    if (m) { neg.push(pyStrip(text.slice(m.index + m[0].length))); text = text.slice(0, m.index); }
    var mm;
    C.mjNo.lastIndex = 0;
    while ((mm = C.mjNo.exec(text)) !== null) {
      neg.push(pyStrip(mm[1]));
      if (mm[0] === "") C.mjNo.lastIndex++;
    }
    text = text.replace(C.mjNo, "").replace(C.mjParam, "");
    return [pyStrip(text), neg.filter(function (p) { return p; }).join("\n")];
  }

  function detectMode(text) {
    if (C.verb.test(text)) return "edit";
    if (C.hint.test(text) && wordCount(text) < 120) return "edit";
    return "generate";
  }

  function repeatedPhrases(text, n) {
    var words = (text.match(WORD_RE) || []).map(function (w) { return w.toLowerCase().replace(/^[.,;:]+|[.,;:]+$/g, ""); });
    var seen = {}, dupes = [];
    for (var i = 0; i + n <= words.length; i++) {
      var g = words.slice(i, i + n).join(" ");
      seen[g] = (seen[g] || 0) + 1;
      if (seen[g] === 2) dupes.push(g);
    }
    return dupes.slice(0, 3);
  }
  function hasOwn(o, k) { return Object.prototype.hasOwnProperty.call(o, k); }

  function tagSoup(text) {
    var parts = text.split(/[,\n]/).map(pyStrip).filter(function (p) { return p; });
    if (parts.length < 8) return false;
    var short = parts.filter(function (p) { return wordCount(p) <= 2; }).length;
    return short / parts.length >= 0.6;
  }

  function lint(text, mode) {
    mode = mode || "auto";
    var full = pyStrip(text);
    var sp = splitNegative(full), pos = sp[0], negative = sp[1];
    if (mode === "auto") mode = detectMode(pos);
    var set = mode === "generate" ? C.gen : C.edit;
    var words = wordCount(full), coverage = [], score = 0;

    set.cats.forEach(function (c) {
      var matches = find(c.rx, pos, 4, false);
      if (c.id === "negatives" && negative) {
        var named = negative.split(/[,\n]/).map(pyStrip).filter(function (w) { return w; });
        matches = ["negative: " + named.slice(0, 4).join(", ")].concat(matches);
      }
      var ok = matches.length > 0;
      if (ok) score += c.weight;
      coverage.push({ id: c.id, label: c.label, weight: c.weight, ok: ok, matches: matches.slice(0, 4), advice: ok ? null : c.advice });
    });

    var hits = [];
    set.flags.forEach(function (f) {
      var scope = f.id === "boilerplate_negatives" ? negative : pos;
      var matches = find(f.rx, scope, 4, true);
      if (matches.length) {
        var penalty = Math.min(matches.length, 3) * (f.sev === 2 ? 8 : 3);
        score -= penalty;
        hits.push({ id: f.id, label: f.label, severity: f.sev, matches: matches, penalty: penalty, advice: f.advice });
      }
    });

    if (words < 15) {
      score -= 10; hits.push({ id: "too_short", label: "too short", severity: 2, matches: [words + " words"], penalty: 10, advice: "" });
    } else if (words > 180) {
      score -= 5; hits.push({ id: "too_long", label: "long prompt", severity: 1, matches: [words + " words"], penalty: 5, advice: "" });
    }
    var dupes = repeatedPhrases(pos, 4);
    if (dupes.length) { score -= 3; hits.push({ id: "repetition", label: "repeated phrase", severity: 1, matches: dupes, penalty: 3, advice: "" }); }
    if (mode === "generate" && tagSoup(pos)) {
      score -= 8; hits.push({ id: "tag_soup", label: "tag soup", severity: 2, matches: ["comma-separated fragments"], penalty: 8, advice: "" });
    }

    score = Math.max(0, Math.min(100, score));
    var grade = score >= 85 ? "A" : score >= 70 ? "B" : score >= 50 ? "C" : score >= 30 ? "D" : "F";
    return { version: D.version, mode: mode, words: words, score: score, grade: grade, coverage: coverage, flags: hits };
  }

  function pad(s, n) { while (s.length < n) s += " "; return s; }

  function skeleton(r) {
    var by = {};
    r.coverage.forEach(function (c) { by[c.id] = c; });
    var gen = r.mode === "generate", fields = gen ? D.brief : D.editBrief;
    var lines = [gen ? "# Photographic brief (replace each [add: ...] note)" : "# Edit brief (replace each [add: ...] note)", ""];
    fields.forEach(function (f) {
      var c = by[f[0]];
      lines.push(pad(f[1] + ":", 18) + " " + (c.ok ? c.matches.join("; ") : "[" + D.ui.add + c.advice + "]"));
    });
    lines.push("");
    lines.push(gen ? D.briefTail : D.editTail + " " + D.editClose);
    return lines.join("\n");
  }

  // ---- result markup (the same markup is written by site.py for the server-rendered example)
  function quoted(ms) { return ms.map(function (m) { return "“" + esc(m) + "”"; }).join(", "); }

  function flagItem(f, mode) {
    var info = (mode === "edit" && hasOwn(D.infoEdit, f.id)) ? D.infoEdit[f.id] : D.info[f.id];
    var q = info.q === "none" ? "" : info.q === "plain" ? esc(f.matches.join(", ")) : f.matches.map(function (m) { return "<mark>“" + esc(m) + "”</mark>"; }).join(", ");
    var text = info.x.split("{q}").map(esc).join(q);
    return '<li class="' + (f.severity === 2 ? "ug-err" : "ug-warn") + '"><p class="np-fh"><b>' + esc(info.t) + '</b><span class="np-pen">' + esc(fmt(D.ui.cost, { n: f.penalty })) +
      '</span></p><p class="np-fx">' + text + "</p></li>";
  }

  function nextLine(r) {
    var U = D.ui, missing = r.coverage.filter(function (c) { return !c.ok; }).map(function (c) { return U.labels[c.id].toLowerCase(); });
    if (r.score >= 85 && !missing.length) return U.next.ready;
    if (missing.length) return fmt(U.next.add, { x: missing.slice(0, 4).join(", ") });
    return U.next.fix;
  }

  function renderResult(r) {
    var U = D.ui, h = "";
    h += '<div class="np-score np-g' + r.grade + '"><p class="np-num"><span class="sr">' + esc(U.scoreWord) + '</span><b>' + r.score + '</b><span>/100</span></p><div><p class="np-grade"><b>Grade ' + r.grade +
      "</b> · " + esc(U.grade[r.grade]) + '</p><p class="np-sub">' + esc(U.mode[r.mode]) + " · " + plural(r.words, "word") + "</p></div></div>";
    h += '<div class="np-meter" role="meter" aria-label="Prompt score" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + r.score + '"><i style="width:' + r.score + '%"></i></div>';
    h += "<h3>" + esc(U.flagsH) + "</h3>";
    if (r.flags.length) h += '<ul class="ug-checks">' + r.flags.map(function (f) { return flagItem(f, r.mode); }).join("") + "</ul>";
    else h += '<p class="ug-ok">' + esc(U.noFlags) + "</p>";
    var found = r.coverage.filter(function (c) { return c.ok; }).length;
    h += "<h3>" + esc(fmt(U.covH[r.mode], { n: found, t: r.coverage.length })) + "</h3>";
    h += '<ul class="np-cov">' + r.coverage.map(function (c) {
      var m = c.ok ? quoted(c.matches) : esc(capFirst(c.advice));
      return '<li class="' + (c.ok ? "np-found" : "np-miss") + '"><span class="np-mark" aria-hidden="true">' + (c.ok ? "✓" : "✕") + "</span><div><p><b>" + esc(U.labels[c.id]) +
        "</b><em>" + esc(fmt(c.ok ? U.found : U.missing, { w: c.weight })) + '</em></p><p class="np-m">' + m + "</p></div></li>";
    }).join("") + "</ul>";
    h += "<h3>" + esc(U.skelH) + '</h3><pre id="np-skel">' + esc(skeleton(r)) + '</pre><div class="ug-actions"><button type="button" class="btn btn-sm" data-copy="np-skel" data-kind="skeleton" data-mode="' +
      r.mode + '" data-label="' + esc(U.copy) + '">' + esc(U.copy) + "</button></div>";
    h += '<p class="np-next"><b>' + esc(U.nextLabel) + "</b> " + esc(nextLine(r)) + "</p>";
    var cta = D.cta[r.mode];
    h += '<div class="ug-cta"><p>' + esc(cta.text) + '</p><a class="btn btn-sm" href="' + esc(cta.href) + '" data-out="' + esc(cta.place) + '">' + esc(cta.label) + "</a></div>";
    return h;
  }

  function barText(r) {
    var U = D.ui, n = r.flags.length;
    return fmt(U.bar, { s: r.score, g: r.grade, f: n ? plural(n, "flag") : "no flags" });
  }

  // ---- page wiring
  function init() {
    var el = document.getElementById("ug-data");
    var ta = document.getElementById("np-text");
    if (!el || !ta) return;
    setData(JSON.parse(el.textContent));
    var out = document.getElementById("ug-lint"), bar = document.getElementById("ug-bar"), cnt = document.getElementById("np-count"),
      status = document.getElementById("np-status"), mode = "auto", timer = null, lastTrack = 0;
    var modeBtns = [].slice.call(document.querySelectorAll("[data-mode-set]"));
    var sampleBtns = [].slice.call(document.querySelectorAll("[data-sample]"));
    var barText0 = bar && bar.querySelector("span");
    var clearBtn = document.getElementById("np-clear");

    function grow() {
      if (window.CSS && CSS.supports && CSS.supports("field-sizing", "content")) return;
      ta.style.height = "auto";
      ta.style.height = Math.min(ta.scrollHeight + 2, Math.round(window.innerHeight * 0.6)) + "px";
    }
    function show() {
      grow();
      var t = ta.value;
      var wc = wordCount(t);
      cnt.textContent = plural(wc, "word") + (wc > 180 ? " (" + D.ui["long"] + ")" : "");
      var empty = pyStrip(t) === "";
      if (clearBtn) clearBtn.disabled = t === "";
      if (empty) {
        out.innerHTML = '<p class="ug-small">' + esc(D.ui.empty) + "</p>";
        if (bar) { bar.className = "ug-bar ug-bar-empty"; barText0.textContent = D.ui.empty; }
        return null;
      }
      var r = lint(t, mode);
      out.innerHTML = renderResult(r);
      if (bar) { bar.className = "ug-bar " + (r.score >= 70 ? "ug-bar-ok" : "ug-bar-bad"); barText0.textContent = barText(r); }
      return r;
    }
    function track(action, extra) {
      if (!window.ugTrack) return;
      var p = { action: action }; for (var k in extra) p[k] = extra[k];
      window.ugTrack("tool_used", p);
    }
    function setMode(m) {
      mode = m;
      modeBtns.forEach(function (b) { b.setAttribute("aria-pressed", b.getAttribute("data-mode-set") === m ? "true" : "false"); });
    }
    function loadSample(slug, silent) {
      var s = D.samples.filter(function (x) { return x.slug === slug; })[0];
      if (!s) return false;
      ta.value = s.before; setMode("auto");
      sampleBtns.forEach(function (b) { b.setAttribute("aria-pressed", b.getAttribute("data-sample") === slug ? "true" : "false"); });
      var r = show();
      if (status) status.textContent = fmt(D.ui.loaded, { t: s.title });
      if (!silent && r) track("sample", { example: slug, mode: r.mode, score: r.score });
      return true;
    }

    ta.addEventListener("input", function () {
      sampleBtns.forEach(function (b) { b.setAttribute("aria-pressed", "false"); });
      if (status) status.textContent = "";
      var r = show();
      clearTimeout(timer);
      timer = setTimeout(function () {
        if (r && Date.now() - lastTrack > 10000) { lastTrack = Date.now(); track("lint", { source: "typing", mode: r.mode, score: r.score, words: r.words }); }
      }, 1500);
    });
    modeBtns.forEach(function (b) {
      b.addEventListener("click", function () { setMode(b.getAttribute("data-mode-set")); show(); });
    });
    sampleBtns.forEach(function (b) {
      b.addEventListener("click", function () { loadSample(b.getAttribute("data-sample"), false); });
    });
    var run = document.getElementById("np-run");
    if (run) run.addEventListener("click", function () {
      var r = show();
      if (!r) { if (status) status.textContent = D.ui.emptyRun; ta.focus(); return; }
      track("lint", { source: "button", mode: r.mode, score: r.score, words: r.words });
      if (status) status.textContent = "Checked. Score " + r.score + " of 100.";
      var o = document.getElementById("ug-out");
      if (o && window.matchMedia && window.matchMedia("(max-width:1000px)").matches) o.scrollIntoView({ behavior: "smooth", block: "start" });
    });
    var clear = clearBtn;
    if (clear) clear.addEventListener("click", function () {
      ta.value = ""; setMode("auto");
      sampleBtns.forEach(function (b) { b.setAttribute("aria-pressed", "false"); });
      if (status) status.textContent = "";
      show(); ta.focus();
    });

    var q = /[?&]sample=([a-z0-9-]+)/.exec(location.search);
    if (!(q && loadSample(q[1], true))) show();
  }

  var api = { setData: setData, lint: lint, skeleton: skeleton, renderResult: renderResult };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  if (typeof document !== "undefined") {
    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
  }
})();
