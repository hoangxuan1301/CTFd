(function () {
  "use strict";

  if (window.__AEC_INITIALIZED__) {
    return;
  }
  window.__AEC_INITIALIZED__ = true;

  const DEFAULT_SETTINGS = {
    fb_notify: true,
    fb_sound: true,
    fb_anim: true,
    top3_notify: true,
    top3_sound: true,
    top3_anim: true,
    cd_enabled: true,
    cd_sound: true,
    cd_effects: true,
  };

  const state = {
    urlRoot: (window.init && window.init.urlRoot) || "",
    csrfNonce: (window.init && window.init.csrfNonce) || "",
    settings: Object.assign({}, DEFAULT_SETTINGS),
    lastEventId: 0,
    seenEventIds: new Set(),
    endTime: null,
    serverOffsetMs: 0,
    eventSource: null,
    sseFailures: 0,
    pollTimer: null,
    countdownTimer: null,
    lastSecondShown: null,
    prevRemainingSec: null,
    audioUnlocked: false,
    hudCollapsed: false,
    sounds: {},
    takeoverQueue: [],
    takeoverActive: false,
  };

  function apiUrl(path) {
    const root = state.urlRoot.replace(/\/+$/, "");
    return root + "/admin/event-center" + path;
  }

  function apiFetch(path, options) {
    const opts = Object.assign(
      {
        method: "GET",
        credentials: "same-origin",
        headers: {},
      },
      options || {}
    );
    opts.headers = Object.assign(
      {
        Accept: "application/json",
        "Content-Type": "application/json",
        "CSRF-Token": state.csrfNonce || (window.init && window.init.csrfNonce) || "",
      },
      opts.headers || {}
    );
    return window.fetch(apiUrl(path), opts);
  }

  // ---------- Audio Manager ----------
  function initAudio() {
    const files = {
      first_blood: "/assets/sounds/first_blood.mp3",
      top3: "/assets/sounds/top3_alert.mp3",
      cd_warn: "/assets/sounds/countdown_warn.wav",
      cd_tick: "/assets/sounds/countdown_tick.wav",
      cd_end: "/assets/sounds/countdown_end.wav",
    };
    Object.keys(files).forEach((key) => {
      const audio = new Audio(apiUrl(files[key]));
      audio.preload = "auto";
      state.sounds[key] = audio;
    });

    const unlockHandler = () => {
      state.audioUnlocked = true;
      const btn = document.getElementById("aec-audio-unlock-btn");
      if (btn) btn.style.display = "none";
      window.removeEventListener("pointerdown", unlockHandler);
      window.removeEventListener("keydown", unlockHandler);
    };
    window.addEventListener("pointerdown", unlockHandler, { once: true });
    window.addEventListener("keydown", unlockHandler, { once: true });
  }

  function claimSoundForEvent(dedupKey) {
    if (!dedupKey) return true;
    const storageKey = "aec_snd_" + dedupKey;
    try {
      const existing = window.localStorage.getItem(storageKey);
      const now = Date.now();
      if (existing && now - parseInt(existing, 10) < 30000) {
        return false;
      }
      window.localStorage.setItem(storageKey, String(now));
      return true;
    } catch (_e) {
      return true;
    }
  }

  function playSound(key, dedupKey) {
    if (dedupKey && !claimSoundForEvent(dedupKey)) {
      return;
    }
    const audio = state.sounds[key];
    if (!audio) return;
    try {
      audio.currentTime = 0;
      const p = audio.play();
      if (p && typeof p.catch === "function") {
        p.catch(() => {
          const btn = document.getElementById("aec-audio-unlock-btn");
          if (btn) btn.style.display = "block";
        });
      }
    } catch (_e) {
      // Ignore autoplay errors silently
    }
  }

  // ---------- Safe DOM Alert Rendering ----------
  function ensureStage() {
    let stage = document.getElementById("aec-alert-stage");
    if (!stage) {
      stage = document.createElement("div");
      stage.id = "aec-alert-stage";
      document.body.appendChild(stage);
    }
    return stage;
  }

  function attachVideoAnimation(container, videoPath) {
    if (!videoPath) return;
    const video = document.createElement("video");
    video.className = "aec-video-bg";
    video.src = apiUrl(videoPath);
    video.autoplay = true;
    video.muted = true;
    video.loop = true;
    video.playsInline = true;
    video.preload = "auto";

    const scrim = document.createElement("div");
    scrim.className = "aec-video-scrim";

    container.insertBefore(scrim, container.firstChild);
    container.insertBefore(video, container.firstChild);

    try {
      const p = video.play();
      if (p && typeof p.catch === "function") {
        p.catch(() => {});
      }
    } catch (_e) {}
  }

  function formatUtcTime(isoStr) {
    if (!isoStr) return new Date().toLocaleTimeString();
    const d = new Date(isoStr);
    if (isNaN(d.getTime())) return String(isoStr);
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  }

  function stopSound(key) {
    const audio = key ? state.sounds[key] : null;
    if (audio) {
      try {
        audio.pause();
        audio.currentTime = 0;
      } catch (_e) {}
    }
  }

  function stopAllSounds() {
    Object.keys(state.sounds).forEach((k) => stopSound(k));
  }

  function showAlertCard(opts) {
    state.takeoverQueue.push(opts);
    if (!state.takeoverActive) {
      renderNextTakeover();
    }
  }

  function renderNextTakeover() {
    if (state.takeoverQueue.length === 0) {
      state.takeoverActive = false;
      const stage = ensureStage();
      stage.classList.remove("aec-stage-active");
      return;
    }

    state.takeoverActive = true;
    const opts = state.takeoverQueue.shift();
    const stage = ensureStage();
    stage.textContent = "";
    stage.classList.add("aec-stage-active");

    if (opts.soundKey) {
      playSound(opts.soundKey, opts.soundDedupKey || null);
    }

    const card = document.createElement("div");
    card.className = "aec-alert-card aec-theme-" + opts.theme;
    if (opts.animate) {
      card.classList.add("aec-animated");
    }

    const panel = document.createElement("div");
    panel.className = "aec-takeover-panel";

    const header = document.createElement("div");
    header.className = "aec-alert-header";

    const badge = document.createElement("span");
    badge.className = "aec-alert-badge";
    badge.textContent = opts.badge;
    header.appendChild(badge);

    const closeBtn = document.createElement("button");
    closeBtn.className = "aec-alert-close";
    closeBtn.type = "button";
    closeBtn.setAttribute("aria-label", "Return");
    closeBtn.textContent = "×";
    header.appendChild(closeBtn);
    panel.appendChild(header);

    const title = document.createElement("div");
    title.className = "aec-alert-title";
    title.textContent = opts.title;
    panel.appendChild(title);

    const body = document.createElement("div");
    body.className = "aec-alert-body";
    opts.buildBody(body);
    panel.appendChild(body);

    const meta = document.createElement("div");
    meta.className = "aec-alert-meta";
    const metaLeft = document.createElement("span");
    metaLeft.textContent = opts.metaLeft || "ADMIN EVENT CENTER";
    const metaRight = document.createElement("span");
    metaRight.textContent = (opts.metaRight ? opts.metaRight + " • " : "") + "RETURNING IN 6s";
    meta.appendChild(metaLeft);
    meta.appendChild(metaRight);
    panel.appendChild(meta);

    const progWrap = document.createElement("div");
    progWrap.className = "aec-takeover-progress-wrap";
    const progBar = document.createElement("div");
    progBar.className = "aec-takeover-progress-bar";
    const ttl = opts.durationMs || 6000;
    progBar.style.animationDuration = ttl + "ms";
    progWrap.appendChild(progBar);
    panel.appendChild(progWrap);

    card.appendChild(panel);

    if (opts.animate && opts.videoPath) {
      attachVideoAnimation(card, opts.videoPath);
    }

    let timerId = null;
    const onKeyDown = (e) => {
      if (e.key === "Escape") dismiss();
    };

    const dismiss = () => {
      if (card.dataset.closing) return;
      card.dataset.closing = "1";
      if (timerId) clearTimeout(timerId);
      window.removeEventListener("keydown", onKeyDown);
      card.classList.add("aec-closing");
      card.querySelectorAll("video").forEach((v) => {
        try {
          v.pause();
        } catch (_e) {}
      });
      if (opts.soundKey) {
        stopSound(opts.soundKey);
      } else {
        stopAllSounds();
      }
      setTimeout(() => {
        if (card.parentNode) card.parentNode.removeChild(card);
        renderNextTakeover();
      }, 340);
    };

    closeBtn.addEventListener("click", dismiss);
    window.addEventListener("keydown", onKeyDown);
    timerId = setTimeout(dismiss, ttl);

    stage.appendChild(card);
  }

  function renderFirstBloodEvent(ev, isTest) {
    const p = ev.payload || {};
    if (!isTest && !state.settings.fb_notify) {
      return;
    }

    const playSnd = isTest || state.settings.fb_sound;
    const showAnim = isTest ? true : Boolean(state.settings.fb_anim);
    showAlertCard({
      theme: "first_blood",
      badge: isTest ? "SIMULATION // FIRST BLOOD" : "FIRST BLOOD DETECTED",
      title: p.title || "FIRST BLOOD",
      animate: showAnim,
      videoPath: "/assets/animations/first_blood.mp4",
      soundKey: playSnd ? "first_blood" : null,
      soundDedupKey: isTest ? null : "ev_" + ev.id,
      durationMs: 6000,
      metaLeft: (p.challenge_category || "CHALLENGE").toUpperCase(),
      metaRight: formatUtcTime(p.solved_at || ev.created_at),
      buildBody: (el) => {
        const solverSpan = document.createElement("span");
        solverSpan.className = "aec-highlight";
        solverSpan.textContent = p.account_name || "Unknown Team";

        const chalSpan = document.createElement("strong");
        chalSpan.textContent = p.challenge_name || "Unknown Challenge";

        el.appendChild(solverSpan);
        el.appendChild(document.createTextNode(" secured First Blood on "));
        el.appendChild(chalSpan);
        if (p.solver_user_name && p.user_mode === "teams" && p.solver_user_name !== p.account_name) {
          el.appendChild(document.createTextNode(" (by " + p.solver_user_name + ")"));
        }
        el.appendChild(document.createTextNode("!"));
      },
    });
  }

  function renderTop3Event(ev, isTest) {
    const p = ev.payload || {};
    if (!isTest && !state.settings.top3_notify) {
      return;
    }

    const playSnd = isTest || state.settings.top3_sound;
    const subtype = ev.subtype || "top_3";
    const themeMap = {
      new_champion: "new_champion",
      top_2: "top_2",
      top_3: "top_3",
    };
    const showAnim = isTest ? true : Boolean(state.settings.top3_anim);

    showAlertCard({
      theme: themeMap[subtype] || "top_3",
      badge: isTest ? "SIMULATION // PODIUM" : "LEADERBOARD SHIFT // #" + (p.rank || "?"),
      title: p.title || "TOP 3 ACHIEVED",
      animate: showAnim,
      videoPath: "/assets/animations/top3_alert.mp4",
      soundKey: playSnd ? "top3" : null,
      soundDedupKey: isTest ? null : "ev_" + ev.id,
      durationMs: 6000,
      metaLeft: "SCORE: " + (p.score != null ? p.score : 0) + " PTS",
      metaRight: formatUtcTime(p.achieved_at || ev.created_at),
      buildBody: (el) => {
        const accSpan = document.createElement("span");
        accSpan.className = "aec-highlight";
        accSpan.textContent = p.account_name || "Unknown";

        el.appendChild(accSpan);
        el.appendChild(
          document.createTextNode(" surged into Rank #" + (p.rank || "?") + " on the leaderboard!")
        );
      },
    });
  }

  function handleIncomingEvent(ev) {
    if (!ev || !ev.id) return;
    if (state.seenEventIds.has(ev.id)) return;
    state.seenEventIds.add(ev.id);
    if (ev.id > state.lastEventId) {
      state.lastEventId = ev.id;
    }

    if (ev.event_type === "first_blood") {
      renderFirstBloodEvent(ev, false);
      prependEventToDashboardLog(ev);
    } else if (ev.event_type === "top3_achievement") {
      renderTop3Event(ev, false);
      prependEventToDashboardLog(ev);
    } else if (ev.event_type === "scoreboard_updated") {
      const p = ev.payload || {};
      if (Array.isArray(p.top3)) {
        updateLiveTop3Panel(p.top3);
      }
      refreshAdminScoreboardTable();
    } else if (ev.event_type === "config_updated") {
      const p = ev.payload || {};
      if (p.server_now) {
        state.serverOffsetMs = p.server_now * 1000 - Date.now();
      }
      state.endTime = p.end_time || null;
      state.lastSecondShown = null;
      state.prevRemainingSec = null;
      renderCountdownTick();
    }
  }

  // ---------- Countdown HUD ----------
  function ensureCountdownHud() {
    let hud = document.getElementById("aec-countdown-hud");
    if (!hud) {
      hud = document.createElement("div");
      hud.id = "aec-countdown-hud";

      const top = document.createElement("div");
      top.className = "aec-hud-top";

      const titleWrap = document.createElement("span");
      const dot = document.createElement("span");
      dot.id = "aec-hud-dot";
      dot.className = "aec-hud-status-dot";
      const label = document.createElement("span");
      label.textContent = "FINAL COUNTDOWN";
      titleWrap.appendChild(dot);
      titleWrap.appendChild(label);

      const actions = document.createElement("div");
      actions.className = "aec-hud-actions";

      const dashLink = document.createElement("a");
      dashLink.className = "aec-hud-btn";
      dashLink.href = apiUrl("");
      dashLink.textContent = "OPS";
      dashLink.title = "Open Admin Event Center";

      const collapseBtn = document.createElement("button");
      collapseBtn.type = "button";
      collapseBtn.className = "aec-hud-btn";
      collapseBtn.id = "aec-hud-collapse";
      collapseBtn.textContent = "–";
      collapseBtn.addEventListener("click", () => {
        state.hudCollapsed = !state.hudCollapsed;
        hud.classList.toggle("aec-hud-collapsed", state.hudCollapsed);
        collapseBtn.textContent = state.hudCollapsed ? "+" : "–";
      });

      actions.appendChild(dashLink);
      actions.appendChild(collapseBtn);
      top.appendChild(titleWrap);
      top.appendChild(actions);

      const timer = document.createElement("div");
      timer.className = "aec-hud-timer";
      timer.id = "aec-hud-timer";
      timer.textContent = "--:--:--";

      const details = document.createElement("div");
      details.className = "aec-hud-details";
      const endLine = document.createElement("div");
      endLine.id = "aec-hud-endtime";
      endLine.textContent = "END: NOT CONFIGURED";
      const stateLine = document.createElement("div");
      stateLine.id = "aec-hud-state";
      stateLine.textContent = "SYNC: SERVER CLOCK";
      details.appendChild(endLine);
      details.appendChild(stateLine);

      const unlockBtn = document.createElement("button");
      unlockBtn.type = "button";
      unlockBtn.id = "aec-audio-unlock-btn";
      unlockBtn.className = "aec-audio-unlock";
      unlockBtn.style.display = "none";
      unlockBtn.textContent = "Click to enable HUD Audio";
      unlockBtn.addEventListener("click", () => {
        state.audioUnlocked = true;
        unlockBtn.style.display = "none";
        playSound("cd_tick");
      });

      hud.appendChild(top);
      hud.appendChild(timer);
      hud.appendChild(details);
      hud.appendChild(unlockBtn);
      document.body.appendChild(hud);
    }

    let f10 = document.getElementById("aec-final10-banner");
    if (!f10) {
      f10 = document.createElement("div");
      f10.id = "aec-final10-banner";
      const fLabel = document.createElement("div");
      fLabel.className = "aec-f10-label";
      fLabel.id = "aec-f10-label";
      fLabel.textContent = "FINAL COUNTDOWN";
      const fNum = document.createElement("div");
      fNum.className = "aec-f10-num";
      fNum.id = "aec-f10-num";
      fNum.textContent = "10";
      f10.appendChild(fLabel);
      f10.appendChild(fNum);
      document.body.appendChild(f10);
    }

    return hud;
  }

  function setHudStatus(mode) {
    const dot = document.getElementById("aec-hud-dot");
    if (!dot) return;
    dot.classList.remove("aec-dot-polling", "aec-dot-offline");
    if (mode === "polling") dot.classList.add("aec-dot-polling");
    if (mode === "offline") dot.classList.add("aec-dot-offline");
  }

  function formatDuration(sec) {
    if (sec <= 0) return "00:00";
    const days = Math.floor(sec / 86400);
    const hrs = Math.floor((sec % 86400) / 3600);
    const mins = Math.floor((sec % 3600) / 60);
    const secs = Math.floor(sec % 60);
    const pad = (n) => (n < 10 ? "0" + n : String(n));
    if (days > 0) {
      return days + "d " + pad(hrs) + ":" + pad(mins) + ":" + pad(secs);
    }
    return pad(hrs) + ":" + pad(mins) + ":" + pad(secs);
  }

  function getMilestoneKey(endTime, milestone) {
    return "aec_cd_m_" + String(endTime) + "_" + milestone;
  }

  function hasFiredMilestone(endTime, milestone) {
    try {
      return window.sessionStorage.getItem(getMilestoneKey(endTime, milestone)) === "1";
    } catch (_e) {
      return false;
    }
  }

  function markFiredMilestone(endTime, milestone) {
    try {
      window.sessionStorage.setItem(getMilestoneKey(endTime, milestone), "1");
    } catch (_e) {
      // ignore
    }
  }

  function fireCountdownMilestone(endTime, milestone, title, bodyText, theme, soundKey) {
    if (endTime && hasFiredMilestone(endTime, milestone)) {
      return;
    }
    if (endTime) {
      markFiredMilestone(endTime, milestone);
    }

    showAlertCard({
      theme: theme,
      badge: "FINAL COUNTDOWN // ALERT",
      title: title,
      animate: Boolean(state.settings.cd_effects),
      soundKey: state.settings.cd_sound && soundKey ? soundKey : null,
      soundDedupKey: endTime ? "cd_" + endTime + "_" + milestone : null,
      durationMs: 6000,
      metaLeft: "SERVER TIME SYNC",
      metaRight: new Date().toLocaleTimeString(),
      buildBody: (el) => {
        el.textContent = bodyText;
      },
    });
  }

  function renderCountdownTick() {
    const hud = ensureCountdownHud();
    const f10 = document.getElementById("aec-final10-banner");

    if (!state.settings.cd_enabled) {
      hud.style.display = "none";
      if (f10) f10.classList.remove("aec-visible");
      return;
    }
    hud.style.display = "block";

    const timerEl = document.getElementById("aec-hud-timer");
    const endEl = document.getElementById("aec-hud-endtime");
    const stateEl = document.getElementById("aec-hud-state");

    hud.classList.remove(
      "aec-cd-warn10",
      "aec-cd-warn5",
      "aec-cd-critical",
      "aec-cd-last10",
      "aec-cd-ended",
      "aec-cd-fx"
    );
    if (state.settings.cd_effects) {
      hud.classList.add("aec-cd-fx");
    }

    if (!state.endTime) {
      timerEl.textContent = "NO END TIME";
      endEl.textContent = "END: NOT CONFIGURED";
      stateEl.textContent = "STATUS: STANDBY";
      if (f10) f10.classList.remove("aec-visible");
      return;
    }

    const endMs = state.endTime * 1000;
    const endDate = new Date(endMs);
    endEl.textContent = "END: " + endDate.toLocaleString();

    const serverNowMs = Date.now() + state.serverOffsetMs;
    const remainingSec = Math.ceil((endMs - serverNowMs) / 1000);

    const prevRem = state.prevRemainingSec;
    state.prevRemainingSec = remainingSec;

    if (remainingSec <= 0) {
      timerEl.textContent = "00:00";
      stateEl.textContent = "TIME'S UP / GAME OVER";
      hud.classList.add("aec-cd-ended");
      if (f10) f10.classList.remove("aec-visible");

      if (state.lastSecondShown !== 0) {
        state.lastSecondShown = 0;
        if (remainingSec >= -15 || (prevRem !== null && prevRem > 0)) {
          fireCountdownMilestone(
            state.endTime,
            "ended",
            "TIME'S UP / GAME OVER",
            "The competition End Time has been reached (00:00).",
            "cd_critical",
            "cd_end"
          );
        }
      }
      return;
    }

    timerEl.textContent = formatDuration(remainingSec);

    if (remainingSec <= 10) {
      hud.classList.add("aec-cd-critical", "aec-cd-last10");
      stateEl.textContent = "FINAL 10 SECONDS: " + remainingSec + "s";

      if (state.settings.cd_effects && f10) {
        document.getElementById("aec-f10-label").textContent = "FINAL COUNTDOWN";
        document.getElementById("aec-f10-num").textContent = String(remainingSec);
        f10.classList.add("aec-visible");
      } else if (f10) {
        f10.classList.remove("aec-visible");
      }

      if (state.lastSecondShown !== remainingSec) {
        state.lastSecondShown = remainingSec;
        if (state.settings.cd_sound) {
          playSound("cd_tick", "tick_" + state.endTime + "_" + remainingSec);
        }
      }
      return;
    }

    if (f10) f10.classList.remove("aec-visible");
    state.lastSecondShown = remainingSec;

    if (remainingSec <= 60) {
      hud.classList.add("aec-cd-critical");
      stateEl.textContent = "URGENT: UNDER 60 SECONDS";
      if (remainingSec >= 55 || (prevRem !== null && prevRem > 60)) {
        fireCountdownMilestone(
          state.endTime,
          "60s",
          "60 SECONDS REMAINING",
          "Final minute! Competition ends in " + remainingSec + " seconds.",
          "cd_critical",
          "cd_warn"
        );
      }
    } else if (remainingSec <= 300) {
      hud.classList.add("aec-cd-warn5");
      stateEl.textContent = "ALERT: UNDER 5 MINUTES";
      if (remainingSec >= 295 || (prevRem !== null && prevRem > 300)) {
        fireCountdownMilestone(
          state.endTime,
          "5m",
          "5 MINUTES REMAINING",
          "Competition enters the final 5 minutes.",
          "cd_warn",
          "cd_warn"
        );
      }
    } else if (remainingSec <= 600) {
      hud.classList.add("aec-cd-warn10");
      stateEl.textContent = "NOTICE: UNDER 10 MINUTES";
      if (remainingSec >= 595 || (prevRem !== null && prevRem > 600)) {
        fireCountdownMilestone(
          state.endTime,
          "10m",
          "10 MINUTES REMAINING",
          "Competition has 10 minutes remaining.",
          "cd_warn",
          "cd_warn"
        );
      }
    } else {
      stateEl.textContent = "SYNC: SERVER CLOCK ACTIVE";
    }
  }

  function startCountdownLoop() {
    if (state.countdownTimer) clearInterval(state.countdownTimer);
    renderCountdownTick();
    state.countdownTimer = setInterval(renderCountdownTick, 250);
  }

  // ---------- SSE + Fallback Polling ----------
  function stopPolling() {
    if (state.pollTimer) {
      clearInterval(state.pollTimer);
      state.pollTimer = null;
    }
  }

  function pollOnce() {
    apiFetch("/api/events?since_id=" + encodeURIComponent(state.lastEventId))
      .then((r) => (r.ok ? r.json() : null))
      .then((res) => {
        if (!res || !res.success) return;
        if (res.server_now) {
          state.serverOffsetMs = res.server_now * 1000 - Date.now();
        }
        if ("end_time" in res) {
          state.endTime = res.end_time;
        }
        (res.data || []).forEach(handleIncomingEvent);
      })
      .catch(() => {});
  }

  function startPollingFallback() {
    setHudStatus("polling");
    if (state.pollTimer) return;
    pollOnce();
    state.pollTimer = setInterval(pollOnce, 4000);
  }

  function connectSSE() {
    if (typeof window.EventSource === "undefined") {
      startPollingFallback();
      return;
    }
    if (state.eventSource) {
      state.eventSource.close();
      state.eventSource = null;
    }

    const url = apiUrl("/stream?since_id=" + encodeURIComponent(state.lastEventId));
    const es = new window.EventSource(url, { withCredentials: true });
    state.eventSource = es;

    es.addEventListener("ready", (e) => {
      state.sseFailures = 0;
      stopPolling();
      setHudStatus("live");
      try {
        const d = JSON.parse(e.data);
        if (d.server_now) {
          state.serverOffsetMs = d.server_now * 1000 - Date.now();
        }
        if ("end_time" in d) {
          state.endTime = d.end_time;
        }
      } catch (_err) {}
    });

    es.addEventListener("ping", (e) => {
      try {
        const d = JSON.parse(e.data);
        if (d.server_now) {
          state.serverOffsetMs = d.server_now * 1000 - Date.now();
        }
        if ("end_time" in d) {
          state.endTime = d.end_time;
        }
      } catch (_err) {}
    });

    ["first_blood", "top3_achievement", "scoreboard_updated", "config_updated"].forEach((evName) => {
      es.addEventListener(evName, (e) => {
        try {
          const ev = JSON.parse(e.data);
          handleIncomingEvent(ev);
        } catch (_err) {}
      });
    });

    es.onerror = () => {
      state.sseFailures += 1;
      if (state.sseFailures >= 3) {
        es.close();
        state.eventSource = null;
        startPollingFallback();
        setTimeout(() => {
          state.sseFailures = 0;
          connectSSE();
        }, 30000);
      } else {
        setHudStatus("polling");
      }
    };
  }

  // ---------- Live Top 3 & Admin Scoreboard Auto-Refresh ----------
  function updateLiveTop3Panel(newTop3) {
    const container = document.getElementById("aec-live-top3-list");
    if (!container) return;

    const prevMap = new Map();
    container.querySelectorAll(".aec-top3-row").forEach((row) => {
      const id = Number(row.getAttribute("data-account-id"));
      const rank = Number(row.getAttribute("data-rank"));
      const score = Number(row.getAttribute("data-score"));
      if (id) prevMap.set(id, { rank, score });
    });

    container.textContent = "";
    if (!newTop3 || newTop3.length === 0) {
      const empty = document.createElement("div");
      empty.className = "text-muted small";
      empty.textContent = "No ranked teams/players yet.";
      container.appendChild(empty);
      return;
    }

    newTop3.forEach((entry) => {
      const row = document.createElement("div");
      row.className = "aec-top3-row aec-rank-" + entry.rank;
      row.setAttribute("data-account-id", String(entry.account_id));
      row.setAttribute("data-rank", String(entry.rank));
      row.setAttribute("data-score", String(entry.score));

      const left = document.createElement("span");
      // Đã thêm fallback an toàn
      left.textContent = "#" + entry.rank + " — " + (entry.name || "Unknown");

      const right = document.createElement("span");
      right.className = "aec-top3-score";
      right.textContent = (entry.score || 0) + " pts";

      const prev = prevMap.get(Number(entry.account_id));
      if (!prev || entry.rank < prev.rank) {
        row.classList.add("aec-row-up");
      } else if (entry.rank > prev.rank) {
        row.classList.add("aec-row-down");
      }
      if (!prev || entry.score !== prev.score) {
        right.classList.add("aec-score-pop");
      }

      row.appendChild(left);
      row.appendChild(right);
      container.appendChild(row);
    });
  }

  function refreshAdminScoreboardTable() {
    const standingsTab = document.getElementById("standings");
    if (!standingsTab) return;
    const tbody = standingsTab.querySelector("tbody");
    if (!tbody) return;

    const prevMap = new Map();
    tbody.querySelectorAll("tr").forEach((tr) => {
      const link = tr.querySelector("a");
      const tds = tr.querySelectorAll("td");
      if (!link || tds.length < 4) return;
      const key = link.textContent.trim();
      const rank = parseInt(tr.querySelector("th, td")?.textContent.trim() || "0", 10) || 0;
      // Sửa lỗi index: Cột Score nằm ở vị trí thứ 4 (index 3)
      const score = parseInt(tds[3]?.textContent.trim() || "0", 10) || 0;
      prevMap.set(key, { rank, score });
    });

    apiFetch("/api/standings")
      .then((r) => (r.ok ? r.json() : null))
      .then((res) => {
        if (!res || !res.success || !Array.isArray(res.data)) return;
        const rows = tbody.querySelectorAll("tr");
        // Update existing rows in-place if DOM matches, or update rank/score cells
        const byName = new Map();
        res.data.forEach((item) => byName.set(item.name, item));
        const rowArr = Array.from(rows);
        rowArr.sort((a, b) => {
          const na = a.querySelector("a")?.textContent.trim() || "";
          const nb = b.querySelector("a")?.textContent.trim() || "";
          const ra = byName.get(na)?.rank ?? 999999;
          const rb = byName.get(nb)?.rank ?? 999999;
          return ra - rb;
        });
        rowArr.forEach((tr) => {
          const name = tr.querySelector("a")?.textContent.trim() || "";
          const item = byName.get(name);
          if (item) {
            const placeEl = tr.querySelector("th");
            const tds = tr.querySelectorAll("td");
            if (placeEl) placeEl.textContent = String(item.rank);
            // Sửa index tương tự ở đây
            if (tds.length >= 4) {
              tds[3].textContent = String(item.score);
            }
            const prev = prevMap.get(name);
            if (prev) {
              if (item.rank < prev.rank) tr.classList.add("aec-row-up");
              else if (item.rank > prev.rank) tr.classList.add("aec-row-down");
              if (item.score !== prev.score && tds[3]) tds[3].classList.add("aec-score-pop");
            }
          }
          tbody.appendChild(tr);
        });
      })
      .catch(() => {});
  }

  // ---------- Dashboard Helpers ----------
  function prependEventToDashboardLog(ev) {
    const list = document.getElementById("aec-event-log-list");
    if (!list) return;

    const emptyMsg = document.getElementById("aec-empty-log-msg");
    if (emptyMsg) emptyMsg.remove();

    const p = ev.payload || {};
    const item = document.createElement("div");
    item.className = "aec-log-item";
    if (ev.event_type === "first_blood") {
      item.classList.add("aec-log-fb");
    } else if (ev.subtype === "top_2") {
      item.classList.add("aec-log-top2");
    } else if (ev.subtype === "top_3") {
      item.classList.add("aec-log-top3");
    }

    const strong = document.createElement("strong");
    strong.textContent = "[" + (p.title || ev.event_type) + "] ";
    item.appendChild(strong);

    if (ev.event_type === "first_blood") {
      item.appendChild(document.createTextNode((p.account_name || "?") + " breached "));
      const chalPill = document.createElement("span");
      chalPill.className = "aec-chal-pill";
      chalPill.textContent = p.challenge_name || "?";
      item.appendChild(chalPill);
    } else if (ev.event_type === "top3_achievement") {
      item.appendChild(
        document.createTextNode(
          (p.account_name || "?") + " reached Rank #" + (p.rank || "?") + " (" + (p.score || 0) + " pts)"
        )
      );
    }

    const timeEl = document.createElement("span");
    timeEl.className = "float-right text-muted";
    timeEl.textContent = formatUtcTime(ev.created_at);
    item.appendChild(timeEl);

    list.insertBefore(item, list.firstChild);
  }

  function bindDashboardControls() {
    const root = document.getElementById("aec-dashboard-root");
    if (!root) return;

    const checkboxes = root.querySelectorAll("input[data-aec-setting]");
    checkboxes.forEach((cb) => {
      const key = cb.getAttribute("data-aec-setting");
      cb.checked = Boolean(state.settings[key]);
      cb.addEventListener("change", () => {
        const nextVal = Boolean(cb.checked);
        state.settings[key] = nextVal;
        const payload = {};
        payload[key] = nextVal;
        apiFetch("/api/settings", {
          method: "PUT",
          body: JSON.stringify(payload),
        })
          .then((r) => r.json())
          .then((res) => {
            if (res && res.success && res.data) {
              state.settings = Object.assign({}, DEFAULT_SETTINGS, res.data);
              renderCountdownTick();
              const status = document.getElementById("aec-settings-saved");
              if (status) {
                status.textContent = "Saved";
                status.style.opacity = "1";
                setTimeout(() => {
                  status.style.opacity = "0";
                }, 1500);
              }
            }
          })
          .catch(() => {});
      });
    });

    // TEST SOUND buttons
    root.querySelectorAll("[data-aec-test-sound]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const kind = btn.getAttribute("data-aec-test-sound");
        playSound(kind);
      });
    });

    // TEST ANIMATION buttons
    root.querySelectorAll("[data-aec-test-anim]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const kind = btn.getAttribute("data-aec-test-anim");
        const nowIso = new Date().toISOString();
        if (kind === "first_blood") {
          renderFirstBloodEvent(
            {
              id: "test_fb_" + Date.now(),
              event_type: "first_blood",
              subtype: "first_blood",
              created_at: nowIso,
              payload: {
                title: "FIRST BLOOD",
                account_name: "RedSpecter_Team",
                solver_user_name: "h4x0r_01",
                challenge_name: "Kernel_Overdrive",
                challenge_category: "PWN",
                user_mode: "teams",
                solved_at: nowIso,
              },
            },
            true
          );
        } else if (kind === "new_champion" || kind === "top_2" || kind === "top_3") {
          const map = {
            new_champion: { rank: 1, title: "NEW CHAMPION", name: "CyberVanguard", score: 2450 },
            top_2: { rank: 2, title: "TOP 2 ACHIEVED", name: "NullPointer_Sec", score: 2100 },
            top_3: { rank: 3, title: "TOP 3 ACHIEVED", name: "ByteBreakers", score: 1850 },
          };
          const item = map[kind];
          renderTop3Event(
            {
              id: "test_t3_" + Date.now(),
              event_type: "top3_achievement",
              subtype: kind,
              created_at: nowIso,
              payload: {
                title: item.title,
                rank: item.rank,
                account_name: item.name,
                score: item.score,
                achieved_at: nowIso,
              },
            },
            true
          );
        } else if (kind === "cd_warn") {
          showAlertCard({
            theme: "cd_warn",
            badge: "SIMULATION // COUNTDOWN",
            title: "5 MINUTES REMAINING",
            animate: true,
            soundKey: "cd_warn",
            durationMs: 6000,
            metaLeft: "TEST ALERT",
            metaRight: new Date().toLocaleTimeString(),
            buildBody: (el) => {
              el.textContent = "Simulated 5-minute tactical countdown warning.";
            },
          });
        } else if (kind === "cd_end") {
          showAlertCard({
            theme: "cd_critical",
            badge: "SIMULATION // COUNTDOWN",
            title: "TIME'S UP / GAME OVER",
            animate: true,
            soundKey: "cd_end",
            durationMs: 6000,
            metaLeft: "TEST ALERT",
            metaRight: new Date().toLocaleTimeString(),
            buildBody: (el) => {
              el.textContent = "Simulated 00:00 competition end alert.";
            },
          });
        }
      });
    });
  }

  // ---------- Bootstrap ----------
  function bootstrap() {
    initAudio();
    apiFetch("/api/state")
      .then((r) => {
        if (!r.ok) throw new Error("Forbidden");
        return r.json();
      })
      .then((res) => {
        if (!res || !res.success || !res.data) return;
        const d = res.data;
        state.lastEventId = Number(d.latest_event_id || 0);
        state.settings = Object.assign({}, DEFAULT_SETTINGS, d.settings || {});
        if (d.server_now) {
          state.serverOffsetMs = d.server_now * 1000 - Date.now();
        }
        state.endTime = d.end_time || null;

        bindDashboardControls();
        startCountdownLoop();
        connectSSE();
      })
      .catch(() => {
        // Non-admin or session expired
      });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bootstrap);
  } else {
    bootstrap();
  }
})();
