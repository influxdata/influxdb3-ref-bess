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

  async function callPackHealth(packId) {
    const pre = document.getElementById("pack-health-output");
    if (pre) pre.textContent = "> querying /api/v3/engine/pack_health ...";
    try {
      const r = await fetch(`/api/pack_health?pack_id=${encodeURIComponent(packId)}`);
      const j = await r.json();
      if (pre) pre.textContent = "> 200 OK\n\n" + JSON.stringify(j, null, 2);
    } catch (e) {
      if (pre) pre.textContent = "> ERROR\n\n" + String(e);
    }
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
