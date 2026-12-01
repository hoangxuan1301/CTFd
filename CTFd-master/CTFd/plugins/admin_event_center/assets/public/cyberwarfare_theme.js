(function () {
  "use strict";

  function mountBackgroundVideo() {
    if (document.getElementById("aec-platform-bg-wrap")) {
      return;
    }
    const root = ((window.init && window.init.urlRoot) || "").replace(/\/+$/, "");
    const wrap = document.createElement("div");
    wrap.id = "aec-platform-bg-wrap";

    const video = document.createElement("video");
    video.id = "aec-platform-bg-video";
    video.src = root + "/platform-theme/assets/platform_bg.mp4";
    video.autoplay = true;
    video.muted = true;
    video.loop = true;
    video.playsInline = true;
    video.preload = "auto";

    const scrim = document.createElement("div");
    scrim.id = "aec-platform-bg-scrim";

    wrap.appendChild(video);
    wrap.appendChild(scrim);
    document.body.insertBefore(wrap, document.body.firstChild);

    try {
      const p = video.play();
      if (p && typeof p.catch === "function") {
        p.catch(() => {});
      }
    } catch (_e) {}
  }

  function initLivePublicScoreboard() {
    const scoreboardEl = document.getElementById("scoreboard");
    if (!scoreboardEl) return;

    const root = ((window.init && window.init.urlRoot) || "").replace(/\/+$/, "");
    let lastVersion = null;
    const prevSnapshot = new Map();

    function captureSnapshot() {
      const tbody = scoreboardEl.querySelector("tbody");
      if (!tbody) return new Map();
      const map = new Map();
      const rows = tbody.querySelectorAll("tr");
      rows.forEach((tr, idx) => {
        const link = tr.querySelector("a");
        const cells = tr.querySelectorAll("td");
        if (!link || cells.length < 2) return;
        const key = link.getAttribute("href") || link.textContent.trim();
        const score = parseInt(cells[cells.length - 1].textContent.trim(), 10) || 0;
        map.set(key, {
          rank: idx + 1,
          score: score,
          top: tr.getBoundingClientRect().top,
        });
      });
      return map;
    }

    function applyFlipAnimations(oldMap) {
      const tbody = scoreboardEl.querySelector("tbody");
      if (!tbody) return;
      const rows = tbody.querySelectorAll("tr");
      rows.forEach((tr, idx) => {
        const link = tr.querySelector("a");
        const cells = tr.querySelectorAll("td");
        if (!link || cells.length < 2) return;
        const key = link.getAttribute("href") || link.textContent.trim();
        const newRank = idx + 1;
        const scoreCell = cells[cells.length - 1];
        const newScore = parseInt(scoreCell.textContent.trim(), 10) || 0;
        const prev = oldMap.get(key);

        if (prev) {
          const deltaY = prev.top - tr.getBoundingClientRect().top;
          if (Math.abs(deltaY) > 1) {
            tr.style.transition = "none";
            tr.style.transform = "translateY(" + deltaY + "px)";
            window.requestAnimationFrame(() => {
              tr.style.transition = "transform 0.55s cubic-bezier(0.22, 1, 0.36, 1)";
              tr.style.transform = "translateY(0)";
            });
          }
          if (newRank < prev.rank) {
            tr.classList.remove("aec-row-up", "aec-row-down");
            void tr.offsetWidth;
            tr.classList.add("aec-row-up");
          } else if (newRank > prev.rank) {
            tr.classList.remove("aec-row-up", "aec-row-down");
            void tr.offsetWidth;
            tr.classList.add("aec-row-down");
          }
          if (newScore !== prev.score) {
            scoreCell.classList.remove("aec-score-pop");
            void scoreCell.offsetWidth;
            scoreCell.classList.add("aec-score-pop");
          }
        } else {
          tr.classList.add("aec-row-up");
        }
      });
    }

    function refreshScoreboard() {
      const oldMap = captureSnapshot();
      window
        .fetch(root + "/api/v1/scoreboard", {
          credentials: "same-origin",
          headers: { Accept: "application/json" },
        })
        .then((r) => (r.ok ? r.json() : null))
        .then((res) => {
          if (!res || !res.success || !Array.isArray(res.data)) return;
          if (window.Alpine && typeof window.Alpine.$data === "function") {
            const sbData = window.Alpine.$data(scoreboardEl);
            if (sbData) {
              sbData.standings = res.data;
            }
            const graphEl = document.getElementById("score-graph");
            if (graphEl) {
              const graphData = window.Alpine.$data(graphEl);
              if (graphData && typeof graphData.update === "function") {
                graphData.update();
              }
            }
          }
          window.requestAnimationFrame(() => {
            window.requestAnimationFrame(() => applyFlipAnimations(oldMap));
          });
        })
        .catch(() => {});
    }

    function checkVersion() {
      if (document.visibilityState === "hidden") return;
      window
        .fetch(root + "/platform-theme/scoreboard-version", {
          credentials: "same-origin",
          headers: { Accept: "application/json" },
        })
        .then((r) => (r.ok ? r.json() : null))
        .then((res) => {
          if (!res || !res.success) return;
          const ver = Number(res.version || 0);
          if (lastVersion === null) {
            lastVersion = ver;
            return;
          }
          if (ver !== lastVersion) {
            lastVersion = ver;
            refreshScoreboard();
          }
        })
        .catch(() => {});
    }

    checkVersion();
    setInterval(checkVersion, 2500);
  }

  function init() {
    mountBackgroundVideo();
    initLivePublicScoreboard();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }

  // --- BẮT ĐẦU ĐOẠN CODE DỌN DẸP MODAL-BACKDROP ---
  document.addEventListener('DOMContentLoaded', function() {
    document.addEventListener('hidden.bs.modal', function () {
      setTimeout(function() {
        const backdrops = document.querySelectorAll('.modal-backdrop');
        if (backdrops.length > 0) {
          backdrops.forEach(function(backdrop) {
            backdrop.remove();
          });
          document.body.classList.remove('modal-open');
          document.body.style.overflow = '';
          document.body.style.paddingRight = '';
        }
      }, 300);
    });
  });
  // --- KẾT THÚC ĐOẠN CODE DỌN DẸP ---

})();
