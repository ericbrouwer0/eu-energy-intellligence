const $ = (id) => document.getElementById(id);
const markets = {
  "DE-LU": { name: "Germany", country: "de" },
  NL: { name: "Netherlands", country: "nl" },
  FR: { name: "France", country: "fr" },
  BE: { name: "Belgium", country: "be" },
  AT: { name: "Austria", country: "at" },
};
const colors = {
  wind: "#c7f284",
  solar: "#e5bf74",
  hydro: "#69b8cb",
  biomass: "#7b9d65",
  nuclear: "#9198c5",
  gas: "#657e88",
  coal: "#46565f",
  other: "#a98d7e",
  storage: "#b4bfc1",
  geothermal: "#82996b",
};
const fmt = (n, d = 1) =>
  n == null
    ? "n/a"
    : Number(n).toLocaleString("en-GB", {
        minimumFractionDigits: d,
        maximumFractionDigits: d,
      });
const baseLayout = {
  paper_bgcolor: "transparent",
  plot_bgcolor: "transparent",
  font: {
    family: "DM Sans, system-ui, sans-serif",
    color: "#9aa9ad",
    size: 10,
  },
  margin: { l: 50, r: 22, t: 24, b: 40 },
  hoverlabel: { bgcolor: "#26332b", font: { color: "#edf1ed", size: 12 } },
  showlegend: false,
  xaxis: {
    gridcolor: "#263237",
    showgrid: false,
    zeroline: false,
    tickfont: { size: 10 },
    automargin: true,
  },
  yaxis: {
    gridcolor: "#293337",
    zerolinecolor: "#6c7d73",
    zerolinewidth: 1,
    tickfont: { size: 10 },
    automargin: true,
  },
  hovermode: "x unified",
};
const config = { responsive: true, displayModeBar: false };
function plot(id, data, layout = {}) {
  return Plotly.react(
    id,
    data,
    {
      ...baseLayout,
      ...layout,
      xaxis: { ...baseLayout.xaxis, ...layout.xaxis },
      yaxis: { ...baseLayout.yaxis, ...layout.yaxis },
    },
    config,
  );
}
let activeController = null,
  generation = 0,
  selectedQuery = "compare",
  accessToken = "";
function error(message) {
  $("notice").textContent = message;
  $("notice").hidden = false;
}
async function api(path, body, signal) {
  const response = await fetch("/api/" + path, {
    method: body ? "POST" : "GET",
    headers: {
      ...(body ? { "Content-Type": "application/json" } : {}),
      ...(accessToken ? { Authorization: "Bearer " + accessToken } : {}),
    },
    body: body ? JSON.stringify(body) : undefined,
    signal,
  });
  if (!response.ok) {
    if (response.status === 401)
      throw new Error(
        "Open Connect an agent and enter your deployment token to view live data.",
      );
    throw new Error(
      "The query could not run. Check the date range and data availability.",
    );
  }
  return response.json();
}
function selection() {
  const start = $("start").value,
    end = $("end").value;
  if (!start || !end || start > end)
    throw new Error("Choose a valid start and end date.");
  const days = (Date.parse(end) - Date.parse(start)) / 86400000 + 1;
  if (days > 90) throw new Error("Select up to 90 days for the dashboard.");
  return { start, end, markets: [$("market").value], days };
}
function queryOptions(extra = {}) {
  const { days, ...q } = selection();
  return { ...q, ...extra };
}
function showView(view) {
  document
    .querySelectorAll(".view")
    .forEach((el) => (el.hidden = el.id !== view));
  document
    .querySelectorAll(".nav-item")
    .forEach((el) => el.classList.toggle("active", el.dataset.view === view));
  $("page-title").textContent = {
    overview: "Overview",
    explorer: "Tool explorer",
    connect: "Connect an agent",
  }[view];
  if (view === "overview")
    setTimeout(
      () =>
        document
          .querySelectorAll(".js-plotly-plot")
          .forEach((el) => Plotly.Plots.resize(el)),
      20,
    );
  window.scrollTo({ top: 0, behavior: "instant" });
}
document
  .querySelectorAll("[data-view]")
  .forEach((el) => (el.onclick = () => showView(el.dataset.view)));
document
  .querySelectorAll("[data-open]")
  .forEach((el) => (el.onclick = () => showView(el.dataset.open)));
$("connect-link").onclick = (e) => {
  e.preventDefault();
  showView("connect");
};
$("mcp-endpoint").textContent = location.origin + "/mcp/";
$("auth-form").onsubmit = (e) => {
  e.preventDefault();
  accessToken = $("access-token").value;
  $("access-token").value = "";
  showView("overview");
  load();
};
$("copy-config").onclick = async () => {
  try {
    await navigator.clipboard.writeText($("config-code").textContent);
    $("copy-config").textContent = "Copied";
    setTimeout(
      () => ($("copy-config").textContent = "Copy configuration"),
      2000,
    );
  } catch {
    error("Select and copy the configuration text to your client.");
  }
};
function spark(id, values, color) {
  plot(
    id,
    [
      {
        y: values,
        type: "scatter",
        mode: "lines",
        line: { color, width: 1.6 },
        hoverinfo: "skip",
      },
    ],
    {
      margin: { l: 0, r: 0, t: 0, b: 0 },
      xaxis: { visible: false },
      yaxis: { visible: false },
      height: 27,
    },
  );
}
async function load() {
  const request = ++generation;
  if (activeController) activeController.abort();
  activeController = new AbortController();
  const signal = activeController.signal;
  try {
    $("notice").hidden = true;
    const q = selection(),
      country = markets[q.markets[0]].country;
    const { days, ...params } = q;
    const [prices, comparison, mix, corr, mixTotal] = await Promise.all([
      api(
        "query",
        { ...params, granularity: days <= 7 ? "hour" : "day" },
        signal,
      ),
      api(
        "query",
        { ...params, markets: Object.keys(markets), granularity: "total" },
        signal,
      ),
      api(
        "query",
        {
          ...params,
          dataset: "generation",
          markets: [country],
          granularity: "day",
        },
        signal,
      ),
      api("correlation", { ...params, category: "wind" }, signal),
      api(
        "query",
        {
          ...params,
          dataset: "generation",
          markets: [country],
          granularity: "total",
        },
        signal,
      ),
    ]);
    if (request !== generation) return;
    const selected = comparison.rows.find((r) => r.market === q.markets[0]);
    if (!selected || !prices.rows.length) {
      throw new Error(
        "No observations in this period. Demo data covers 2 September through 30 November 2026.",
      );
    }
    $("price-value").textContent = fmt(selected.value, 2);
    $("negative-value").textContent = fmt(
      selected.negative_hours,
      selected.negative_hours % 1 ? 1 : 0,
    );
    $("negative-detail").textContent =
      `${fmt((selected.negative_hours / (days * 24)) * 100)}% of the selected period`;
    $("market-count").textContent = new Set(
      comparison.rows.map((r) => r.market),
    ).size;
    $("price-market").textContent = markets[q.markets[0]].name;
    $("price-coverage").textContent =
      `Coverage ${fmt(selected.coverage * 100, 1)}%`;
    const share =
      mixTotal.renewable_generation_share?.[0]?.share == null
        ? null
        : mixTotal.renewable_generation_share[0].share * 100;
    $("renewable-value").textContent = fmt(share);
    $("renewable-bar").style.width = (share || 0) + "%";
    spark(
      "spark-price",
      prices.rows.map((r) => r.value),
      "#c7f284",
    );
    spark(
      "spark-negative",
      prices.rows.map((r) => r.negative_hours),
      "#92b4ac",
    );
    plot(
      "price-chart",
      [
        {
          x: prices.rows.map((r) => r.bucket),
          y: prices.rows.map((r) => r.value),
          type: "scatter",
          mode: "lines",
          line: { color: "#c7f284", width: 1.8 },
          fill: "tozeroy",
          fillcolor: "rgba(199,242,132,0.055)",
          connectgaps: false,
          name: markets[q.markets[0]].name,
          hovertemplate: "€%{y:.2f} / MWh<extra></extra>",
        },
      ],
      { xaxis: { nticks: 7 }, yaxis: { ticksuffix: "  " } },
    );
    const ranked = [...comparison.rows].sort((a, b) => a.value - b.value);
    plot(
      "comparison-chart",
      [
        {
          type: "bar",
          orientation: "h",
          y: ranked.map((r) => markets[r.market].name),
          x: ranked.map((r) => r.value),
          marker: {
            color: ranked.map((r) =>
              r.market === q.markets[0] ? "#c7f284" : "#567569",
            ),
          },
          width: 0.42,
          text: ranked.map((r) => fmt(r.value, 2)),
          textposition: "outside",
          textfont: { size: 11, color: "#cdd8cf" },
          cliponaxis: false,
          hovertemplate: "%{y}: €%{x:.2f}/MWh<extra></extra>",
        },
      ],
      {
        margin: { l: 93, r: 52, t: 23, b: 35 },
        xaxis: { showgrid: true, nticks: 4 },
        yaxis: { autorange: "reversed", showgrid: false },
        hovermode: "closest",
      },
    );
    const categories = [...new Set(mix.rows.map((r) => r.category))].sort(
      (a, b) =>
        ["coal", "gas", "nuclear", "biomass", "hydro", "wind", "solar"].indexOf(
          a,
        ) -
        ["coal", "gas", "nuclear", "biomass", "hydro", "wind", "solar"].indexOf(
          b,
        ),
    );
    plot(
      "generation-chart",
      categories.map((category) => {
        const rows = mix.rows.filter((r) => r.category === category);
        return {
          x: rows.map((r) => r.bucket),
          y: rows.map((r) => (r.value == null ? null : r.value / 1000)),
          type: "scatter",
          mode: "lines",
          stackgroup: "one",
          name: category[0].toUpperCase() + category.slice(1),
          line: { color: colors[category], width: 0.5 },
          fillcolor: colors[category],
          hovertemplate: "%{y:.2f} GW<extra>%{fullData.name}</extra>",
        };
      }),
      {
        showlegend: true,
        legend: {
          orientation: "h",
          y: -0.22,
          x: 0,
          font: { size: 9 },
          traceorder: "reversed",
        },
        margin: { l: 46, r: 20, t: 23, b: 67 },
        xaxis: { nticks: 5 },
        yaxis: { ticksuffix: " " },
      },
    );
    $("correlation-value").textContent = "r " + fmt(corr.pearson_r, 2);
    plot(
      "scatter-chart",
      [
        {
          x: corr.pairs.map((p) => p.generation_mw / 1000),
          y: corr.pairs.map((p) => p.price),
          type: "scatter",
          mode: "markers",
          marker: { size: 4, color: "#99c7a6", opacity: 0.45 },
          hovertemplate:
            "Wind %{x:.1f} GW<br>Price €%{y:.2f}/MWh<extra></extra>",
        },
      ],
      {
        margin: { l: 48, r: 23, t: 24, b: 52 },
        hovermode: "closest",
        xaxis: {
          title: { text: "Wind generation (GW)", font: { size: 10 } },
          showgrid: true,
        },
        yaxis: { title: { text: "€/MWh", font: { size: 10 } } },
      },
    );
    $("mode-tag").textContent = prices.synthetic
      ? "SYNTHETIC DATA"
      : "LIVE SOURCE";
    $("refresh-label").textContent =
      `Published ${new Date(prices.published_at).toLocaleDateString("en-GB", { day: "numeric", month: "short" })}`;
    $("footer-source").textContent = prices.synthetic
      ? "Synthetic demonstration · Not market advice"
      : "Energy-Charts.info · CC BY 4.0 · Prices: Bundesnetzagentur | SMARD.de";
    await loadWindows();
  } catch (e) {
    if (e.name !== "AbortError" && request === generation) error(e.message);
  }
}
async function loadWindows() {
  const button = $("window-form").querySelector("button");
  button.disabled = true;
  try {
    const q = selection();
    const windowStart = new Date(
      Math.max(Date.parse(q.start), Date.parse(q.end) - 31 * 86400000),
    )
      .toISOString()
      .slice(0, 10);
    const data = await api("windows", {
      bidding_zone: q.markets[0],
      start: windowStart,
      end: q.end,
      hours: Number($("duration").value),
      power_kw: Number($("power").value),
    });
    $("window-results").replaceChildren();
    if (!data.windows.length) {
      const p = document.createElement("p");
      p.textContent = "No complete operating windows in this period.";
      $("window-results").append(p);
    }
    data.windows.forEach((w, i) => {
      const card = document.createElement("div");
      card.className = "window-card";
      const when = document.createElement("div");
      when.className = "window-time";
      const start = new Date(w.start),
        end = new Date(w.end);
      const date = start.toLocaleDateString("en-GB", {
          timeZone: "UTC",
          day: "numeric",
          month: "short",
        }),
        time = (d) =>
          d.toLocaleTimeString("en-GB", {
            timeZone: "UTC",
            hour: "2-digit",
            minute: "2-digit",
          });
      when.textContent = `${date} · ${time(start)} – ${time(end)}`;
      const subtitle = document.createElement("small");
      subtitle.textContent = `UTC · ${fmt(w.energy_mwh, 1)} MWh${i === 0 ? " · Lowest cost" : ""}`;
      when.append(subtitle);
      const cost = document.createElement("div");
      cost.className = "window-cost";
      cost.textContent = `€${fmt(w.cost_eur, 2)}`;
      const saving = document.createElement("small");
      saving.textContent = `€${fmt(w.savings_eur, 2)} below average window`;
      cost.append(saving);
      card.append(when, cost);
      $("window-results").append(card);
    });
  } catch (e) {
    error(e.message);
  } finally {
    button.disabled = false;
  }
}
$("window-form").onsubmit = (e) => {
  e.preventDefault();
  loadWindows();
};
["market", "start", "end"].forEach(
  (id) =>
    ($(id).onchange = () => {
      document
        .querySelectorAll("[data-days]")
        .forEach((b) => b.classList.remove("selected"));
      load();
    }),
);
document.querySelectorAll("[data-days]").forEach(
  (button) =>
    (button.onclick = () => {
      const end = Date.parse($("end").value);
      if (!Number.isFinite(end)) return;
      $("start").value = new Date(
        end - (Number(button.dataset.days) - 1) * 86400000,
      )
        .toISOString()
        .slice(0, 10);
      document
        .querySelectorAll("[data-days]")
        .forEach((b) => b.classList.toggle("selected", b === button));
      load();
    }),
);
document.querySelectorAll("[data-query]").forEach(
  (button) =>
    (button.onclick = () => {
      selectedQuery = button.dataset.query;
      document
        .querySelectorAll("[data-query]")
        .forEach((b) => b.classList.toggle("selected", b === button));
    }),
);
$("run-query").onclick = async () => {
  const button = $("run-query");
  button.disabled = true;
  $("query-time").textContent = "RUNNING";
  const start = performance.now();
  try {
    let result;
    if (selectedQuery === "freshness") result = await api("freshness");
    else if (selectedQuery === "windows") {
      const q = selection();
      result = await api("windows", {
        bidding_zone: q.markets[0],
        start: q.start,
        end: q.end,
        hours: 4,
        power_kw: 500,
      });
    } else
      result = await api(
        "query",
        queryOptions(
          selectedQuery === "compare"
            ? { markets: Object.keys(markets), granularity: "total" }
            : { dataset: "generation", markets: ["de"], granularity: "total" },
        ),
      );
    $("query-output").textContent = JSON.stringify(result, null, 2);
    $("query-time").textContent = `${Math.round(performance.now() - start)} ms`;
  } catch (e) {
    $("query-output").textContent = e.message;
    $("query-time").textContent = "ERROR";
  } finally {
    button.disabled = false;
  }
};
load();
