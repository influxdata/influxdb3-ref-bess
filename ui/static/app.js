/* Thin glue around uPlot. For each chart container, on the first partial load
   we initialize the plot; subsequent partial swaps call setData() to avoid
   re-creating the canvas. */

window.bess = (function () {
  const plots = {};

  function buildOpts(title, width, height) {
    return {
      title,
      width,
      height,
      axes: [
        { stroke: "#8b949e", grid: { stroke: "#30363d" } },
        { stroke: "#8b949e", grid: { stroke: "#30363d" } },
      ],
      series: [
        {},
        { stroke: "#58a6ff", width: 2 },
      ],
    };
  }

  function render(id, title, timestamps, values) {
    const container = document.getElementById(id);
    if (!container) return;
    const data = [timestamps, values];
    if (plots[id]) {
      plots[id].setData(data);
      return;
    }
    const rect = container.getBoundingClientRect();
    plots[id] = new uPlot(
      buildOpts(title, Math.max(300, rect.width), 220),
      data,
      container
    );
  }

  async function callPackHealth(packId) {
    const r = await fetch(`/api/pack_health?pack_id=${encodeURIComponent(packId)}`);
    const j = await r.json();
    const pre = document.getElementById("pack-health-output");
    if (pre) pre.textContent = JSON.stringify(j, null, 2);
  }

  return { render, callPackHealth };
})();

document.body.addEventListener("htmx:afterSwap", function (evt) {
  const target = evt.detail.target;
  const chartPayload = target.querySelector && target.querySelector("[data-chart-payload]");
  if (!chartPayload) return;
  const id = chartPayload.getAttribute("data-chart-id");
  const title = chartPayload.getAttribute("data-chart-title") || "";
  try {
    const payload = JSON.parse(chartPayload.textContent);
    window.bess.render(id, title, payload.t, payload.v);
  } catch (e) {
    console.error("bess: failed to parse chart payload", e);
  }
});
