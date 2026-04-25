/* BESS Control Room — frontend glue.
   - uPlot charts (theme-aware, stroke color from payload)
   - Heatmap hover tooltip
   - Pack-tab selection that retriggers HTMX heatmap fetch
   - UTC clock in the header
   - Request-trigger diagnostics call */

window.bess = (function () {
  const plots = {};
  let _currentPack = "pack-0";

  // ---- Chart theme for uPlot ----------------------------------

  const AXIS_STROKE = "#48545e";
  const GRID_STROKE = "#161e26";
  const TICK_STROKE = "#1a232b";

  function buildOpts(title, width, height, stroke) {
    return {
      title: title,
      width: width,
      height: height,
      padding: [8, 12, 2, 0],
      cursor: {
        points: { size: 6, fill: stroke, stroke: "#07090b", width: 2 },
        y: false,
      },
      scales: {
        x: { time: true },
      },
      axes: [
        {
          stroke: AXIS_STROKE,
          grid:  { stroke: GRID_STROKE, width: 1 },
          ticks: { stroke: TICK_STROKE, width: 1 },
          font:  "11px 'JetBrains Mono', ui-monospace, Menlo, monospace",
        },
        {
          stroke: AXIS_STROKE,
          grid:  { stroke: GRID_STROKE, width: 1 },
          ticks: { stroke: TICK_STROKE, width: 1 },
          font:  "11px 'JetBrains Mono', ui-monospace, Menlo, monospace",
        },
      ],
      series: [
        {},
        {
          stroke: stroke,
          width: 1.8,
          fill: (u) => {
            try {
              const ctx = u.ctx;
              const grad = ctx.createLinearGradient(0, 0, 0, u.bbox.height);
              grad.addColorStop(0, stroke + "55");
              grad.addColorStop(1, stroke + "00");
              return grad;
            } catch (e) { return null; }
          },
          points: { show: false },
        },
      ],
    };
  }

  function render(id, title, timestamps, values, stroke) {
    const container = document.getElementById(id);
    if (!container) return;
    stroke = stroke || "#39ff88";
    const data = [timestamps, values];
    if (plots[id]) {
      plots[id].setData(data);
      return;
    }
    const rect = container.getBoundingClientRect();
    const w = Math.max(300, Math.floor(rect.width));
    const h = Math.max(160, Math.floor(rect.height || 180));
    plots[id] = new uPlot(buildOpts(title, w, h, stroke), data, container);
  }

  // Handle responsive resize
  let resizeTimer = null;
  window.addEventListener("resize", () => {
    if (resizeTimer) clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      Object.keys(plots).forEach((id) => {
        const c = document.getElementById(id);
        if (!c) return;
        const r = c.getBoundingClientRect();
        plots[id].setSize({ width: Math.max(300, Math.floor(r.width)), height: Math.max(160, Math.floor(r.height || 180)) });
      });
    }, 120);
  });

  // ---- Heatmap tooltip -----------------------------------------

  const tooltip = () => document.getElementById("hm-tooltip");
  function initHeatmapTooltip() {
    const hm = document.getElementById("heatmap");
    if (!hm || hm.dataset.tooltipInit === "1") return;
    hm.dataset.tooltipInit = "1";

    hm.addEventListener("mousemove", (e) => {
      const cell = e.target.closest(".cell");
      const tt = tooltip();
      if (!cell || !tt) { if (tt) tt.style.display = "none"; return; }
      const d = cell.dataset;
      tt.innerHTML =
        `<b>${d.pack} / ${d.module} / ${d.cell}</b>` +
        `<br>TEMP  <b>${d.t} &deg;C</b>` +
        `<br>VOLT  <b>${d.v} V</b>`;
      tt.style.display = "block";
      const pad = 14;
      const x = e.clientX + pad;
      const y = e.clientY + pad;
      tt.style.left = x + "px";
      tt.style.top  = y + "px";
    });

    hm.addEventListener("mouseleave", () => {
      const tt = tooltip();
      if (tt) tt.style.display = "none";
    });
  }

  // ---- Pack tabs -----------------------------------------------

  function currentPack() { return _currentPack; }

  function selectPack(packId) {
    _currentPack = packId;
    document.querySelectorAll(".heatmap-panel .tab").forEach((t) => {
      t.classList.toggle("active", t.dataset.pack === packId);
    });
    // Force heatmap refetch now with the new pack.
    if (window.htmx) {
      htmx.trigger(document.body, "pack-change");
    }
  }

  // ---- Request trigger call ------------------------------------

  function escapeHtml(s) {
    return String(s).replace(/[<>&"]/g, (c) => ({"<": "&lt;", ">": "&gt;", "&": "&amp;", '"': "&quot;"}[c]));
  }

  function fmtRelative(nsOrSec) {
    if (nsOrSec == null) return "—";
    // accept ns (>1e15), µs (>1e12), ms, or s
    let ms;
    if (nsOrSec > 1e15) ms = nsOrSec / 1e6;
    else if (nsOrSec > 1e12) ms = nsOrSec / 1e3;
    else if (nsOrSec > 1e10) ms = nsOrSec;
    else ms = nsOrSec * 1000;
    const dt = (Date.now() - ms) / 1000;
    if (dt < 1) return "just now";
    if (dt < 60) return `${dt.toFixed(0)}s ago`;
    if (dt < 3600) return `${(dt / 60).toFixed(0)}m ago`;
    return `${(dt / 3600).toFixed(1)}h ago`;
  }

  async function callPackHealth(packId) {
    const out = document.getElementById("pack-health-output");
    if (!out) return;
    out.innerHTML =
      '<div class="pe-status">&rarr; calling <code>/api/v3/engine/pack_health</code>&hellip;</div>';

    const t0 = performance.now();
    let resp, json, err;
    try {
      resp = await fetch(`/api/pack_health?pack_id=${encodeURIComponent(packId)}`);
      json = await resp.json();
    } catch (e) {
      err = e;
    }
    const elapsed = performance.now() - t0;

    if (err || !resp || !resp.ok) {
      const msg = err ? err.message : `${resp.status} ${resp.statusText || ""}`;
      out.innerHTML =
        `<div class="pe-status pe-error">&times; ${escapeHtml(msg)} ` +
        `<span class="pe-elapsed">${elapsed.toFixed(1)} ms</span></div>` +
        (json
          ? `<details class="pe-raw"><summary>raw response</summary>` +
            `<pre>${escapeHtml(JSON.stringify(json, null, 2))}</pre></details>`
          : "");
      return;
    }

    const body = json.body || {};
    const latest = body.latest || {};
    const alert = body.latest_alert;
    const hasLatest = latest.soc != null || latest.soh != null || latest.current_a != null;

    const parts = [];
    parts.push(
      `<div class="pe-status pe-ok">&check; ${resp.status} ${escapeHtml(resp.statusText || "OK")}` +
        ` <span class="pe-elapsed">${elapsed.toFixed(1)} ms</span></div>`
    );
    parts.push(
      `<div class="pe-pack-id">PACK ${escapeHtml(String(body.pack_id || "?").toUpperCase())}</div>`
    );

    if (hasLatest) {
      const soc = latest.soc != null ? (latest.soc * 100).toFixed(1) : "—";
      const soh = latest.soh != null ? (latest.soh * 100).toFixed(1) : "—";
      const cur = latest.current_a != null ? latest.current_a.toFixed(1) : "—";
      parts.push(
        '<div class="pe-stat-grid">' +
          `<div class="pe-stat"><div class="pe-stat-label">SoC</div>` +
          `<div class="pe-stat-value">${soc}<span class="pe-unit">%</span></div></div>` +
          `<div class="pe-stat"><div class="pe-stat-label">SoH</div>` +
          `<div class="pe-stat-value">${soh}<span class="pe-unit">%</span></div></div>` +
          `<div class="pe-stat"><div class="pe-stat-label">CURRENT</div>` +
          `<div class="pe-stat-value">${cur}<span class="pe-unit">A</span></div></div>` +
          "</div>"
      );
      if (latest.time != null) {
        parts.push(
          `<div class="pe-stat-time">latest reading &middot; ${fmtRelative(latest.time)}</div>`
        );
      }
    } else {
      parts.push('<div class="pe-no-alert">// no recent readings //</div>');
    }

    if (alert) {
      const sev = (alert.severity || "warn").toLowerCase();
      const sevClass = sev === "critical" ? "crit" : sev === "warn" ? "warn" : "info";
      parts.push(
        `<div class="pe-alert pe-alert-${sevClass}">` +
          `<div class="pe-alert-head"><span class="led ${sevClass}"></span>` +
          `LATEST ALERT &middot; ${escapeHtml(sev.toUpperCase())}</div>` +
          `<div class="pe-alert-body">` +
          `<span class="pe-alert-reason">${escapeHtml(alert.reason || "—")}</span>` +
          `<span class="pe-alert-value">value = ${escapeHtml(String(alert.value ?? "—"))}</span>` +
          `<span class="pe-alert-time">${fmtRelative(alert.time)}</span>` +
          `</div></div>`
      );
    } else {
      parts.push('<div class="pe-no-alert">// no alerts on this pack //</div>');
    }

    parts.push(
      `<details class="pe-raw"><summary>raw JSON response from <code>request_pack_health.py</code></summary>` +
        `<pre>${escapeHtml(JSON.stringify(json, null, 2))}</pre></details>`
    );

    out.innerHTML = parts.join("");
  }

  // ---- UTC clock -----------------------------------------------

  function tickClock() {
    const el = document.getElementById("site-clock");
    if (!el) return;
    const d = new Date();
    const hh = String(d.getUTCHours()).padStart(2, "0");
    const mm = String(d.getUTCMinutes()).padStart(2, "0");
    const ss = String(d.getUTCSeconds()).padStart(2, "0");
    el.textContent = `${hh}:${mm}:${ss}`;
  }

  return {
    render,
    callPackHealth,
    selectPack,
    currentPack,
    initHeatmapTooltip,
    tickClock,
  };
})();

// ---- HTMX chart-payload hook -----------------------------------

document.body.addEventListener("htmx:afterSwap", function (evt) {
  const target = evt.detail.target;
  if (!target || !target.querySelector) return;

  const chartPayload = target.querySelector("[data-chart-payload]");
  if (chartPayload) {
    const id = chartPayload.getAttribute("data-chart-id");
    const title = chartPayload.getAttribute("data-chart-title") || "";
    try {
      const payload = JSON.parse(chartPayload.textContent);
      window.bess.render(id, title, payload.t, payload.v, payload.stroke);
    } catch (e) {
      console.error("bess: failed to parse chart payload", e);
    }
  }

  // After any swap that touches the heatmap, (re)bind tooltip.
  if (document.getElementById("heatmap")) {
    window.bess.initHeatmapTooltip();
  }
});

// ---- Boot ----------------------------------------------------

window.addEventListener("DOMContentLoaded", () => {
  window.bess.tickClock();
  setInterval(window.bess.tickClock, 1000);
  window.bess.initHeatmapTooltip();
});
