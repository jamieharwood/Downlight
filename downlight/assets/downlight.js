/* Downlight page script. Runs inside the document WebView with a CSP nonce; document
 * content cannot add scripts of its own. */
(function () {
  "use strict";
  var cfg = window.DOWNLIGHT || {};
  var root = document.documentElement;

  function post(msg) {
    try { window.webkit.messageHandlers.downlight.postMessage(JSON.stringify(msg)); } catch (e) { /* not in the app */ }
  }

  // Copy buttons on code blocks
  document.addEventListener("click", function (ev) {
    var btn = ev.target.closest && ev.target.closest("button.copy");
    if (!btn) return;
    ev.preventDefault();
    var pre = btn.closest(".code-block").querySelector("pre");
    post({ type: "copy", text: pre.innerText });
    btn.textContent = "Copied";
    btn.classList.add("done");
    setTimeout(function () { btn.textContent = "Copy"; btn.classList.remove("done"); }, 1500);
  });

  // Math (KaTeX, when bundled)
  function renderMath() {
    if (!window.katex) return;
    document.querySelectorAll(".math").forEach(function (el) {
      var display = el.classList.contains("block") || el.tagName === "DIV";
      try {
        window.katex.render(el.textContent, el, { displayMode: display, throwOnError: false, output: "htmlAndMathml" });
      } catch (e) { el.classList.add("math-error"); }
    });
  }

  // Mermaid diagrams (when bundled)
  function renderMermaid() {
    if (!window.mermaid) return Promise.resolve();
    var dark = root.dataset.theme === "dark";
    window.mermaid.initialize({ startOnLoad: false, theme: dark ? "dark" : "default", securityLevel: "strict" });
    return window.mermaid.run({ querySelector: "pre.mermaid" }).catch(function () {});
  }

  window.downlight = {
    setTheme: function (theme, dim) {
      root.dataset.theme = theme === "night" ? "dark" : theme;
      if (theme === "night") {
        root.dataset.night = "";
        root.style.setProperty("--night-dim", String(dim));
      } else {
        delete root.dataset.night;
      }
    },
    scrollToAnchor: function (id) {
      var el = document.getElementById(id);
      if (el) { el.scrollIntoView({ block: "start" }); }
    },
    scrollY: function () { return window.scrollY; },
    article: function () { return document.querySelector("article").innerHTML; }
  };

  // Report which heading is at the top, so the outline can follow along.
  var headings = Array.prototype.slice.call(document.querySelectorAll("article h1[id],article h2[id],article h3[id],article h4[id],article h5[id],article h6[id]"));
  var lastActive = null, ticking = false;
  function reportActive() {
    ticking = false;
    var active = null;
    for (var i = 0; i < headings.length; i++) {
      if (headings[i].getBoundingClientRect().top <= 80) active = headings[i].id; else break;
    }
    if (!active && headings.length) active = headings[0].id;
    if (active !== lastActive) { lastActive = active; post({ type: "active", id: active }); }
  }
  window.addEventListener("scroll", function () {
    if (!ticking) { ticking = true; requestAnimationFrame(reportActive); }
  }, { passive: true });

  renderMath();
  renderMermaid().then(function () {
    if (cfg.restoreY) window.scrollTo(0, cfg.restoreY);
    else if (location.hash) {
      var el = document.getElementById(decodeURIComponent(location.hash.slice(1)));
      if (el) el.scrollIntoView();
    }
    reportActive();
  });
})();
