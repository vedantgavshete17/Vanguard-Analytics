const member = document.querySelector('meta[name="workspace-member"]')?.content;
const storageKey = (key) => member && member !== "0" ? "vanguard.member." + member + "." + key : key;
const byId = (id) => document.getElementById(id);
const moneyFormatter = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" });
const money = (value) => value == null ? "Unavailable" : moneyFormatter.format(value);
const percent = (value) => value == null ? "Unavailable" : (value * 100).toFixed(1) + "%";

function element(tag, contents, className) {
  const node = document.createElement(tag);
  if (contents != null) node.textContent = contents;
  if (className) node.className = className;
  return node;
}

async function api(path, method = "GET", payload, token) {
  const options = { method };
  if (payload !== undefined) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(payload);
  }
  if (token) options.headers = { ...options.headers, Authorization: "Bearer " + token };
  const response = await fetch("/api" + path, options);
  const data = await response.json();
  if (response.status === 401 && data.detail === "Sign in to continue") {
    location.replace("/login");
    throw new Error(data.detail);
  }
  if (!response.ok) {
    const detail = Array.isArray(data.detail)
      ? data.detail.map((item) => item.loc.at(-1) + " · " + item.msg).join(". ")
      : data.detail;
    throw new Error(detail || "Request failed (" + response.status + ")");
  }
  return data;
}

// Share only the initial dashboard reads with the one-time sign-in briefing.
const openingReads = new Map();
function dashboardData(path) {
  if (document.body.dataset.briefing !== "yes") return api(path);
  if (openingReads.has(path)) return openingReads.get(path);
  const read = api(path).finally(() => openingReads.delete(path));
  openingReads.set(path, read);
  return read;
}


const activeLoads = new Map();

async function render(id, load) {
  const target = byId(id);
  const chart = target.querySelector("canvas");
  if (chart) chartObserver.unobserve(chart);
  const token = Symbol();
  activeLoads.set(id, token);
  target.textContent = "Loading…";
  try {
    const nodes = await load();
    if (activeLoads.get(id) === token) {
      target.replaceChildren(...nodes);
      const chart = target.querySelector("canvas");
      if (chart) chartObserver.observe(chart);
    }
  } catch (error) {
    if (activeLoads.get(id) === token) {
      target.replaceChildren(element("p", error.message, "error"));
    }
  }
}

function table(headers, rows, emptyDescription) {
  if (!rows.length) return element("p", emptyDescription);
  const wrapper = element("div", null, "table-wrap");
  const result = element("table");
  const header = result.createTHead().insertRow();
  for (const label of headers) {
    const cell = element("th", label);
    cell.scope = "col";
    header.append(cell);
  }
  const body = result.createTBody();
  for (const values of rows) {
    const row = body.insertRow();
    for (const value of values) {
      const cell = row.insertCell();
      if (value instanceof Node) cell.append(value);
      else cell.textContent = value ?? "Unavailable";
    }
  }
  wrapper.append(result);
  return wrapper;
}

function removeButton(path, reload, label) {
  const button = element("button", "Remove");
  button.setAttribute("aria-label", "Remove " + label);
  button.addEventListener("click", async () => {
    button.disabled = true;
    try {
      await api(path, "DELETE");
      await reload();
    } catch (error) {
      button.after(element("p", error.message, "error"));
      button.disabled = false;
    }
  });
  return button;
}

function historyChart(rows) {
  const figure = element("figure", null, "chart");
  const caption = element("figcaption");
  const canvas = element("canvas");
  canvas.tabIndex = 0;
  canvas.setAttribute("aria-label", "Daily adjusted closes. Use the left and right arrow keys to browse sessions.");
  figure.append(caption, canvas);

  const prices = rows.map((row) => row.close);
  const low = Math.min(...prices);
  const high = Math.max(...prices);
  const spread = high - low || Math.max(high * 0.01, 1);
  const bottomPrice = low - spread * 0.08;
  const priceRange = spread * 1.16;
  const ticks = Array.from({ length: 5 }, (_, index) => bottomPrice + priceRange * index / 4);
  const axisFont = "600 12px system-ui";
  let selected = rows.length - 1;
  let plotLeft = 0;
  let plotRight = 0;

  function plot() {
    const {width, height} = canvas.getBoundingClientRect();
    if (!width || !height) return;
    const ratio = window.devicePixelRatio || 1;
    const pixelWidth = Math.round(width * ratio);
    const pixelHeight = Math.round(height * ratio);
    if (canvas.width !== pixelWidth) canvas.width = pixelWidth;
    if (canvas.height !== pixelHeight) canvas.height = pixelHeight;
    const context = canvas.getContext("2d");
    context.setTransform(ratio, 0, 0, ratio, 0, 0);
    context.clearRect(0, 0, width, height);
    context.font = axisFont;
    const left = Math.ceil(Math.max(...ticks.map((price) => context.measureText(money(price)).width))) + 24;
    const right = width - 20;
    if (right <= left) return;
    plotLeft = left;
    plotRight = right;
    const top = 20;
    const bottom = height - 40;
    const x = (index) => left + (right - left) * index / Math.max(1, rows.length - 1);
    const y = (price) => bottom - (bottom - top) * (price - bottomPrice) / priceRange;

    context.fillStyle = "#aed1e5";
    context.strokeStyle = "#7290ae55";
    context.lineWidth = 1;
    context.textAlign = "right";
    context.textBaseline = "middle";
    for (const price of ticks) {
      const level = y(price);
      context.fillText(money(price), left - 10, level);
      context.beginPath();
      context.moveTo(left, level);
      context.lineTo(right, level);
      context.stroke();
    }
    const dateY = height - 15;
    const firstDate = rows[0].date;
    const lastDate = rows.at(-1).date;
    const dateWidth = context.measureText(firstDate).width + context.measureText(lastDate).width;
    const dateStart = right - left >= dateWidth + 12 ? left : 12;
    context.textAlign = "left";
    context.fillText(firstDate, dateStart, dateY);
    if (rows.length > 6 && right - left > 280) {
      const middle = Math.floor(rows.length / 2);
      context.textAlign = "center";
      context.fillText(rows[middle].date, x(middle), dateY);
    }
    if (rows.length > 1) {
      context.textAlign = "right";
      context.fillText(lastDate, right, dateY);
    }
    const area = context.createLinearGradient(0, top, 0, bottom);
    area.addColorStop(0, "#18a89255");
    area.addColorStop(.52, "#5488dc38");
    area.addColorStop(1, "#ab55940d");
    const gradient = context.createLinearGradient(left, 0, right, 0);
    gradient.addColorStop(0, "#46f2cc");
    gradient.addColorStop(.55, "#51ceff");
    gradient.addColorStop(1, "#bc9aff");
    context.beginPath();
    context.moveTo(x(0), y(prices[0]));
    for (let index = 1; index < prices.length; index += 1) context.lineTo(x(index), y(prices[index]));
    context.strokeStyle = gradient;
    context.lineWidth = 3;
    context.stroke();
    context.lineTo(x(prices.length - 1), bottom);
    context.lineTo(left, bottom);
    context.closePath();
    context.fillStyle = area;
    context.fill();

    const markerX = x(selected);
    const markerY = y(prices[selected]);
    context.beginPath();
    context.moveTo(markerX, top);
    context.lineTo(markerX, bottom);
    context.strokeStyle = "#516c91b3";
    context.lineWidth = 1;
    context.stroke();
    context.beginPath();
    context.arc(markerX, markerY, 4.5, 0, Math.PI * 2);
    context.fillStyle = "#f6b643";
    context.fill();
    context.strokeStyle = "#172b43";
    context.lineWidth = 2;
    context.stroke();
  }

  function show(index) {
    selected = Math.min(rows.length - 1, Math.max(0, index));
    caption.textContent = rows[selected].date + " / " + money(prices[selected]);
    plot();
  }
  for (const eventName of ["pointermove", "pointerdown"]) {
    canvas.addEventListener(eventName, (event) => {
      const rect = canvas.getBoundingClientRect();
      if (plotRight > plotLeft) {
        const fraction = (event.clientX - rect.left - plotLeft) / (plotRight - plotLeft);
        show(Math.round(fraction * (rows.length - 1)));
      }
    });
  }
  canvas.addEventListener("keydown", (event) => {
    if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const index = {ArrowLeft: selected - 1, ArrowRight: selected + 1, Home: 0, End: rows.length - 1};
    show(index[event.key]);
  });
  canvas.redraw = plot;
  show(selected);
  return figure;
}

const chartObserver = new ResizeObserver((entries) => {
  for (const {target} of entries) target.redraw();
});

function selectQuote(symbol) {
  for (const quote of byId("quotes").querySelectorAll("[data-symbol]")) {
    quote.setAttribute("aria-pressed", String(quote.dataset.symbol === symbol));
  }
}

let daily = {};
let overviewTimer;
let failures = 0;
let checking = false;
const ist = iso => new Date(iso).toLocaleString("en-IN", {timeZone:"Asia/Kolkata", hour12:false}) + " IST";

function paintStock() {
  const target = byId("stock-snapshot");
  const row = daily[byId("history-symbol").value];
  if (!row) {
    target.textContent = "Daily analysis unavailable for this symbol.";
    return;
  }
  const title = element("h3", row.name + " · " + row.symbol);
  const cards = element("dl", null, "daily-grid");
  const delta = row.change == null ? "Unavailable" : (row.change > 0 ? "+" : "") + money(row.change) + " (" + row.pct.toFixed(2) + "%)";
  for (const [label,value] of [
    ["Synthetic close · " + row.as_of, money(row.close)],
    ["Daily change",delta], ["Previous close",money(row.previous)],
    ["Shares traded",row.volume.toLocaleString("en-IN")],
    ["Rule signal",row.signal || "Unavailable"],
    ["Daily volatility",row.volatility == null ? "Unavailable" : (100 * row.volatility).toFixed(2) + "%"]
  ]) {
    const card = element("div");
    card.append(element("dt",label),element("dd",value));
    cards.append(card);
  }
  target.replaceChildren(title,cards);
  if (row.score == null) {
    target.append(element("p","Insufficient valid history to calculate a screening score."));
    return;
  }
  const details = element("details");
  details.append(element("summary","Understand the indicators · " + row.score + "/100 rule points"));
  const rsi = row.rsi > 70 ? "Strong recent gains can signal overbought conditions. A fall is not certain." :
    row.rsi < 30 ? "Losses dominate recent moves. A rebound is not certain." : "Above 50, recent gains outweigh losses. Below 50, losses outweigh gains.";
  const parts = Object.entries(row.score_breakdown).map(([key,value]) => key + " " + value).join(" · ");
  for (const [label,text] of [
    ["Score",parts + ". Higher totals rank first. Ties are alphabetical."],
    ["RSI (14) · " + row.rsi.toFixed(2), rsi],
    ["SMA", "Equal-weight closing averages over 20 and 50 sessions are " + money(row.sma_20) + " and " + money(row.sma_50) + "."],
    ["EMA", "Recent prices count more. The 12 and 26 session averages are " + money(row.ema_12) + " and " + money(row.ema_26) + "."],
    ["MACD", "The difference between those EMAs is " + row.macd.toFixed(2) + ". Its smoothed signal is " + row.macd_signal.toFixed(2) + ". The histogram measures their gap (" + row.macd_histogram.toFixed(2) + ")."],
    ["Volume", "Shares traded were " + row.volume_ratio.toFixed(2) + " times the preceding 20-session average."],
    ["Momentum", "The closing price changed " + percent(row.momentum) + " over five sessions."],
    ["Volatility", "The spread of 20 daily returns measures movement in either direction."],
    ["Maximum drawdown", "The largest fall from a prior closing peak over the full snapshot was " + percent(row.drawdown) + "."]
  ]) {
    const line = element("p");
    line.append(element("strong",label+" · "),document.createTextNode(text));
    details.append(line);
  }
  target.append(details);
}

async function refreshOverview(manual=false) {
  if (checking) return;
  checking = true;
  clearTimeout(overviewTimer);
  let delay = 300;
  const root = byId("market-pulse");
  try {
    const view = await api("/market-overview" + (manual ? "?refresh=true" : ""));
    if (view.mode !== "synthetic") throw new Error("Unexpected source");
    daily = view.rows;
    delay = view.refresh_seconds;
    failures = 0;
    const rows = Object.values(daily);
    const date = rows.map(r=>r.as_of).sort().at(-1);
    const current = rows.filter(r=>r.as_of===date);
    const losers = current.filter(r=>r.pct<0).sort((a,b)=>a.pct-b.pct);
    const volatile = current.filter(r=>Number.isFinite(r.volatility)).sort((a,b)=>b.volatility-a.volatility);
    const note = view.checked_ist ? "Last successful cache read " + ist(view.checked_ist) : "Cache unavailable";
    root.replaceChildren(element("p", view.session + " · NSE weekday schedule only. Holidays and special sessions unverified. " + note + "."),
      element("p","Stale synthetic daily closes · No exchange feed. NIFTY 50 and SENSEX unavailable."));
    if (view.missing.length) root.append(element("p", (view.retained ? "Refresh failed. Showing prior snapshot. " : "Unavailable: ") + view.missing.join(", ")));
    const grid = element("div",null,"daily-grid");
    for (const [label,items,metric] of [["Largest declines",losers,r=>r.pct],["Most volatile · daily",volatile,r=>100*r.volatility]]) {
      const box = element("div");
      box.append(element("strong",label + " · selected stocks"));
      for (const r of items.slice(0,3)) {
        const link = element("button",r.symbol+" "+metric(r).toFixed(2)+"%","stock-link");
        link.onclick=()=>openStock(r.symbol);
        box.append(link);
      }
      if (!items.length) box.append(element("p", current.length && items===losers ? "No declines" : "Unavailable"));
      grid.append(box);
    }
    root.append(grid);
    paintStock();
  } catch {
    delay = Math.min(900,15*2**Math.min(6,failures++));
    root.textContent="Refresh unavailable. Any displayed figures are stale synthetic data. Retrying in "+delay+" seconds.";
  } finally {
    checking=false;
    overviewTimer=setTimeout(()=>refreshOverview(),delay*1000);
  }
}

function loadHistory() {
  paintStock();
  const symbol = byId("history-symbol").value;
  if (!symbol) {
    for (const id of ["history-view", "model-view"]) {
      activeLoads.delete(id);
      byId(id).textContent = "Select a symbol to view its data.";
    }
    return;
  }
  selectQuote(symbol);
  byId("market-data-context").textContent = "Loading data source and date…";
  const period = byId("history-period").value;
  return Promise.all([
    render("history-view", async () => {
      const data = await api("/stocks/" + symbol + "/history?period=" + period);
      if (!data.records.length) return [element("p", "No historical sessions in this period.")];
      if (byId("history-symbol").value === symbol && byId("history-period").value === period) {
        const source = data.source.includes("synthetic") ? "Synthetic daily history" : "Cached daily market history";
        const age = Math.max(0, Math.floor((Date.now() - Date.parse(data.as_of + "T00:00:00+05:30")) / 86400000));
        byId("market-data-context").textContent = source + " through " + data.as_of
          + (age ? " · " + age + " calendar days old" : "") + ".";
      }
      const details = element("details");
      details.append(element("summary", "View OHLCV records"));
      details.append(table(["Date", "Open", "High", "Low", "Close", "Volume"],
        data.records.slice().reverse().map((row) => [
          row.date, money(row.open), money(row.high), money(row.low), money(row.close), row.volume.toLocaleString("en-IN"),
        ]), "No historical sessions."));
      return [element("p", symbol + " · Synthetic prices through " + data.as_of), historyChart(data.records), details];
    }),
    render("model-view", async () => {
      const data = await api("/stocks/" + symbol + "/model");
      if (data.status !== "ok") return [element("p", "Model unavailable. " + data.reason)];
      const forecast = data.forecast;
      const validation = data.walk_forward;
      const evidence = validation ? [
        element("h3", "Walk-forward validation"),
        element("p", validation.test_samples + " test observations. Accuracy "
          + percent(validation.model.accuracy) + " vs " + percent(validation.baseline.accuracy)
          + " baseline. Balanced accuracy " + percent(validation.model.balanced_accuracy)
          + " vs " + percent(validation.baseline.balanced_accuracy) + " baseline."),
        table(["Test period", "Observations", "Model", "Baseline"], validation.folds.map(fold => [
          fold.test_start + " to " + fold.test_end, fold.samples,
          percent(fold.accuracy), percent(fold.baseline_accuracy),
        ]), "No walk-forward folds."),
      ] : [];
      const outlook = forecast ? [
        element("p", "Next-session estimate: " + (forecast.direction === "up" ? "Higher close" : "Flat or lower close"), "model-outlook"),
        element("p", "For the trading session after " + forecast.as_of + " (synthetic history). This estimate may already be outdated. Historical accuracy is not forecast confidence."),
      ] : [];
      const scenario = data.preopen_scenario;
      const labels = {up: "Higher close", flat_or_down: "Flat or lower close", skip: "No signal · below the selection threshold"};
      const comparison = [
        element("h3", "Pre-open scenario · experimental"),
        element("p", scenario ? labels[scenario.direction] : "Scenario unavailable", "model-outlook"),
        element("p", "Synthetic stocks with flat overnight ETF returns. No live market data."),
        element("h3", "Separate historical study · 20 stocks"),
        element("p", "Jan 2025 – Dec 2026 · Real historical inputs including overnight ETF moves. These figures do not measure the simulation above."),
        table(["Pre-open model", "Accuracy", "Coverage"], [
          ["All 9,700 cases", "54.03%", "100%"],
          ["2,201 selected cases", "58.97%", "22.69%"],
        ], "No results."),
        element("p", "The model skipped 77.31% of cases in selective mode. Historical results include opening gaps and do not predict trading returns."),
      ];
      return [...outlook, element("p", "Historical directional accuracy " + percent(data.accuracy)
        + " · Training-majority baseline " + percent(data.baseline_accuracy)),
      element("p", data.test_samples + " held-out sessions, " + data.test_start + " to " + data.test_end + "."), ...evidence, ...comparison];
    }),
  ]);
}

function openStock(symbol) {
  const select = byId("history-symbol");
  select.value = symbol;
  if (location.hash !== "#market") location.hash = "#market";
  void loadHistory();
}

let screenerRows = [];

function showRankings(rows) {
  const query = byId("rank-filter").value.trim().toUpperCase();
  const signal = byId("rank-signal").value;
  const filtered = rows.filter((row) => (row.symbol.includes(query) || daily[row.symbol]?.name.toUpperCase().includes(query)) && (!signal || row.signal === signal));
  if (byId("rank-sort").value === "symbol") {
    filtered.sort((a, b) => a.symbol.localeCompare(b.symbol));
  }
  return table(["Rank", "Symbol", "Rule score / 100", "Signal", "Points by component", "Synthetic close date"],
    filtered.map((row) => {
      const stock = element("button", row.symbol, "stock-link");
      stock.type = "button";
      stock.addEventListener("click", () => openStock(row.symbol));
      const signalLabel = row.signal ?? "Unavailable";
      const signalStyle = signalLabel.toLowerCase().split(" ").at(-1);
      return [row.rank, stock, row.score, element("span", signalLabel, "signal " + signalStyle),
        Object.entries(row.components).map(([label, points]) => label + " · " + points).join(" · "), row.as_of];
    }), "No stocks match these filters.");
}

function loadScreener() {
  return render("rankings", async () => {
    screenerRows = await api("/screener");
    const signal = byId("rank-signal");
    const previous = signal.value;
    const labels = [...new Set(screenerRows.map((row) => row.signal).filter(Boolean))].sort();
    signal.replaceChildren(new Option("All signals", ""), ...labels.map((label) => new Option(label)));
    if (labels.includes(previous)) signal.value = previous;
    return [showRankings(screenerRows)];
  });
}

function loadWatchlist() {
  return render("watch-rows", async () => {
    const rows = await api("/watchlist");
    return [table(["Symbol", "Action"], rows.map(({symbol}) =>
      [symbol, removeButton("/watchlist/" + symbol, loadWatchlist, symbol)]), "Your watchlist is empty.")];
  });
}

function groupHoldings(rows) {
  const grouped = new Map();
  for (const row of rows) {
    const item = grouped.get(row.symbol) ?? { symbol: row.symbol, cost: 0, shares: 0, value: 0, quote: row.quote };
    item.cost += row.cost_basis;
    item.shares += Number(row.quantity);
    item.value = item.value == null || row.market_value == null ? null : item.value + row.market_value;
    grouped.set(row.symbol, item);
  }
  return [...grouped.values()].sort((a, b) => b.cost - a.cost);
}

function stockDashboard(rows) {
  const root = element("div", null, "stock-dashboard");
  const stocks = groupHoldings(rows);
  const total = stocks.reduce((sum, item) => sum + item.cost, 0);
  const value = stocks.every(item => item.value != null)
    ? stocks.reduce((sum, item) => sum + item.value, 0) : null;
  const layout = element("div", null, "stock-layout");
  const legend = element("div", null, "stock-legend");
  const panel = element("div", null, "stock-panel");
  panel.tabIndex = -1;
  const svgNode = tag => document.createElementNS("http://www.w3.org/2000/svg", tag);
  const pie = svgNode("svg");
  pie.setAttribute("viewBox", "-106 -106 212 212");
  pie.setAttribute("aria-hidden", "true");
  const dial = element("div", null, "stock-dial");
  const core = element("div", null, "stock-core");
  core.setAttribute("aria-hidden", "true");
  const name = element("span");
  const reading = element("strong");
  const unit = element("span");
  core.append(name, reading, unit);
  dial.append(pie, core);
  layout.append(dial, legend);
  root.append(layout);

  let current = null;
  function preview(stock) {
    name.textContent = stock ? stock.symbol : "Portfolio";
    reading.textContent = stock ? stock.label : stocks.length;
    unit.textContent = stock ? "Invested" : stocks.length === 1 ? "Stock" : "Stocks";
    for (const item of stocks) {
      item.slice.classList.toggle("dim", !!stock && item !== stock);
      item.slice.classList.toggle("highlight", item === stock);
      item.button.classList.toggle("highlight", item === stock);
    }
  }
  if (!stocks.length) {
    dial.classList.add("empty");
    preview(null);
    const add = element("button", "Add first holding");
    add.onclick = () => {
      const form = byId("portfolio-form");
      form.closest("details").open = true;
      form.elements.symbol.focus();
    };
    legend.append(element("h3", "Start your stock mix"),
      element("p", "Add a simulated holding to see how your money is split across stocks and track gains and losses."), add);
    return root;
  }
  const list = element("div", null, "stock-list");
  const labels = element("div", null, "stock-labels");
  labels.append(element("span", "Stock"), element("span", "Invested"), element("span", "Share"));
  legend.append(element("h3", "Investment split"),
    element("p", "Select a slice or stock to see its details. Each slice shows a share of your total purchase cost."),
    labels, list);
  root.append(panel);

  function show(selected, scroll = true) {
    current = selected;
    preview(current);
    const item = selected ?? { cost: total, value };
    const gain = item.value == null ? null : item.value - item.cost;
    const heading = element("div", null, "section-heading");
    heading.append(element("h3", selected ? item.symbol : "All stocks (" + stocks.length + ")"));
    if (selected) {
      const reset = element("button", "Show all stocks");
      reset.onclick = () => {
        show(null, false);
        item.button.focus({ preventScroll: true });
        preview(null);
        layout.scrollIntoView({ block: "center" });
      };
      heading.append(reset);
    }
    for (const stock of stocks) {
      stock.button.setAttribute("aria-pressed", String(stock === selected));
    }
    const stats = element("dl", null, "market-stats");
    function stat(label, number, style) {
      const cell = element("div");
      cell.append(element("dt", label), element("dd", number, style));
      stats.append(cell);
    }
    stat("Amount invested", money(item.cost));
    stat("Value at cached close", money(item.value));
    stat("Gain or loss", gain == null ? "Unavailable" : money(gain) + " (" + percent(gain / item.cost) + ")",
      gain > 0 ? "stock-up" : gain < 0 ? "stock-down" : "");
    if (selected) {
      stat("Shares owned", item.shares.toLocaleString("en-IN", {maximumFractionDigits: 10}));
      stat("Average buy price", money(item.cost / item.shares));
      stat("Close · " + (item.quote?.as_of ?? "No quote"), money(item.quote?.price));
    }
    panel.replaceChildren(heading, stats);
    if (gain == null) panel.append(element("p", "Missing cached prices prevent a full valuation."));
    else panel.append(element("p", "Gains and losses reflect shares you still own. Prices may have changed since the cached close."));
    if (scroll) {
      panel.focus({ preventScroll: true });
      panel.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth", block: "center" });
    }
  }

  const colors = ["#47eaff", "#638aff", "#b194ff", "#ffb75d", "#3ce4b0", "#ff779a"];
  let start = 0;
  const point = angle => [100 * Math.sin(angle), -100 * Math.cos(angle)].join(" ");
  stocks.forEach((stock, index) => {
    const share = stock.cost / total;
    const label = share < .0005 ? "<0.1%" : percent(share);
    const end = start + 2 * Math.PI * share;
    stock.label = label;
    const color = colors[index] ?? "hsl(" + ((index * 137.508) % 360) + " 78% 68%)";
    const slice = svgNode(stocks.length === 1 ? "circle" : "path");
    if (stocks.length === 1) slice.setAttribute("r", "100");
    else slice.setAttribute("d", "M0 0 L" + point(start) + " A100 100 0 " + (share > .5 ? 1 : 0) + " 1 " + point(end) + " Z");
    start = end;
    slice.setAttribute("fill", color);
    const title = svgNode("title");
    title.textContent = stock.symbol + " · " + label + " · " + money(stock.cost);
    slice.append(title);
    pie.append(slice);
    const button = element("button");
    const dot = element("span");
    button.style.setProperty("--stock", color);
    button.style.setProperty("--fraction", share);
    button.append(dot, element("strong", stock.symbol), element("span", money(stock.cost)), element("b", label));
    list.append(button);
    stock.slice = slice;
    stock.button = button;
    slice.onclick = button.onclick = () => show(stock);
    button.onfocus = () => preview(stock);
    button.onblur = () => preview(current);
    for (const target of [button, slice]) {
      target.onmouseenter = () => preview(stock);
      target.onmouseleave = () => preview(current);
    }
  });
  show(null, false);
  return root;
}

function loadPortfolio() {
  return render("position-rows", async () => {
    const rows = await dashboardData("/portfolio");
    if (!rows.length) return [stockDashboard(rows)];
    return [stockDashboard(rows), element("h3", "All holdings"), table(["Symbol", "Quantity", "Average cost", "Market value", "Unrealized P/L", "Cached as of", "Action"],
      rows.map((row) => [row.symbol, row.quantity, money(row.average_cost), money(row.market_value),
        money(row.unrealized_pl), row.quote?.as_of, removeButton("/portfolio/" + row.id, reloadHoldings, row.symbol + " position")]),
      "No simulated positions.")];
  });
}

function loadPaperTrades() {
  return render("trade-rows", async () => {
    const trades = await api("/portfolio/trades");
    return [table(["Stock", "Side", "Shares", "Simulated price", "Price date", "Realized P/L"],
      trades.map((trade) => [trade.symbol, trade.side === "buy" ? "Buy" : "Sell", trade.quantity,
        money(trade.price), trade.as_of, trade.realized_pl == null ? "—" : money(trade.realized_pl)]),
      "No simulated trades yet.")];
  });
}

let latestAlertEvents;

function loadAlerts(snapshot) {
  return render("alert-rows", async () => {
    const data = snapshot ?? await dashboardData("/alerts");
    latestAlertEvents = data.events[0]?.id ?? null;
    const symbols = new Map(data.alerts.map((alert) => [alert.id, alert.symbol]));
    return [table(["Symbol", "Direction", "Threshold", "Last evaluated", "Action"],
      data.alerts.map((row) => [row.symbol, row.direction, money(row.threshold), row.last_as_of ? ist(row.last_as_of) : "Pending",
        removeButton("/alerts/" + row.id, loadAlerts, row.symbol + " alert")]), "No price alerts configured."),
    element("h3", "Alert events"),
    table(["Symbol", "Observed price", "Quote time", "Recorded at"], data.events.map((event) =>
      [symbols.get(event.alert_id), money(event.observed_price), ist(event.observed_as_of),
        ist(event.triggered_at)]), "No alert events.")];
  });
}

function loadReports() {
  return render("report-rows", async () => {
    const data = await api("/reports");
    return [element("p", data.valued_positions + " of " + data.position_count + " simulated positions valued from cached closes."),
      element("p", "Cost basis " + money(data.cost_basis) + " · Market value " + money(data.market_value)
        + " · Unrealized P/L " + money(data.unrealized_pl)),
      element("p", "Top ranked · " + data.ranked_count + " eligible"),
      table(["Rank", "Symbol", "Score", "As of"], data.top_ranked.map((row) =>
        [row.rank, row.symbol, row.score, row.analysis_date]), "No ranking results available.")];
  });
}

function reloadHoldings() {
  return Promise.all([loadPortfolio(), loadPaperTrades(), loadReports()]);
}

function bindForm(id, path, reload) {
  const form = byId(id);
  const requestId = form.elements.namedItem("request_id");
  if (requestId) form.addEventListener("input", () => { requestId.value = ""; });
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const output = form.querySelector("output");
    const button = form.querySelector("button");
    output.textContent = "";
    button.disabled = true;
    if (requestId && !requestId.value) requestId.value = crypto.randomUUID();
    const fields = Object.fromEntries(new FormData(form));
    for (const input of form.querySelectorAll("input[type=number]")) {
      fields[input.name] = input.valueAsNumber;
    }
    try {
      await api(path, "POST", fields);
      form.reset();
      if (requestId) requestId.value = "";
      await reload();
    } catch (error) {
      output.textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
}

function renderTopGainers(quotes, session, source) {
  const colors = ["#47eaff", "#638aff", "#b194ff", "#ffb75d", "#3ce4b0"];
  const gainers = quotes.filter(quote => Number.isFinite(quote.change_pct) && quote.change_pct > 0)
    .sort((a, b) => b.change_pct - a.change_pct || a.symbol.localeCompare(b.symbol)).slice(0, colors.length);
  const pie = byId("gainers-pie");
  const legend = byId("gainers-legend");
  const caption = byId("gainers-caption");
  pie.hidden = !gainers.length;
  if (!gainers.length) {
    caption.textContent = session ? "No positive price changes in the latest session (" + session + ")." : "Price changes are unavailable.";
    legend.replaceChildren();
    pie.style.removeProperty("background");
    return;
  }
  caption.textContent = source + " · " + session + " · Slices are proportional to percentage gains.";
  byId("gainers-leader").textContent = gainers[0].symbol;
  byId("gainers-leader-value").textContent = "+" + gainers[0].change_pct.toFixed(2) + "%";
  const total = gainers.reduce((sum, row) => sum + row.change_pct, 0);
  let start = 0;
  const slices = [];
  legend.replaceChildren(...gainers.map((row, index) => {
    const end = index === gainers.length - 1 ? 100 : start + 100 * row.change_pct / total;
    const color = colors[index];
    slices.push(color + " " + start + "% " + end + "%");
    start = end;

    const item = element("li");
    const swatch = element("span", null, "gainers-swatch");
    swatch.style.backgroundColor = color;
    swatch.setAttribute("aria-hidden", "true");
    const name = element("button", row.symbol, "gainers-stock");
    name.type = "button";
    name.addEventListener("click", () => openStock(row.symbol));
    item.append(swatch, name, element("span", "+" + row.change_pct.toFixed(2) + "%", "gainers-change"));
    return item;
  }));
  pie.style.background = "conic-gradient(" + slices.join(", ") + ")";
}

async function loadDashboard() {
  await Promise.all([
    render("quotes", async () => {
      const universe = await api("/universe");
      for (const select of document.querySelectorAll(".symbol")) {
        const selected = select.value;
        select.replaceChildren(...universe.map((symbol) => element("option", symbol)));
        if (universe.includes(selected)) select.value = selected;
      }
      void loadHistory();
      const stats = byId("market-stats");
      stats.hidden = true;
      const quotes = await dashboardData("/stocks");
      const latest = quotes.reduce((date, quote) => quote.as_of > date ? quote.as_of : date, "");
      const current = quotes.filter((quote) => quote.as_of === latest && Number.isFinite(quote.change_pct));
      renderTopGainers(current, latest, "Synthetic daily closes");
      const advancing = current.filter((quote) => quote.change_pct > 0).length;
      const declining = current.filter((quote) => quote.change_pct < 0).length;
      stats.replaceChildren(...[
        ["Selected equities with closes", quotes.filter((quote) => quote.price !== null).length + " / " + quotes.length],
        ["Latest cached session", latest || "Unavailable"],
      ].map(([label, value]) => {
        const metric = element("div");
        metric.append(element("dt", label), element("dd", value));
        return metric;
      }));
      const breadth = element("div", null, "breadth-card");
      const breakdown = element("dd", current.length ? null : "Unavailable");
      breadth.append(element("dt", "Market breadth"), breakdown);
      if (current.length) {
        const bar = element("span", null, "breadth-bar");
        const labels = element("span", null, "breadth-labels");
        bar.setAttribute("aria-hidden", "true");
        for (const [count, label] of [
          [advancing, "Advancing"], [current.length - advancing - declining, "Unchanged"], [declining, "Declining"],
        ]) {
          const style = label.toLowerCase();
          const segment = element("span", null, style);
          segment.style.flexGrow = count;
          bar.append(segment);
          labels.append(element("span", count + " " + label.toLowerCase(), style));
        }
        breakdown.append(bar, labels);
      }
      stats.append(breadth);
      stats.hidden = false;
      const buttons = quotes.map((quote) => {
        const button = element("button", null, "quote");
        button.dataset.symbol = quote.symbol;
        button.dataset.reference = quote.price ?? "";
        button.dataset.search = [quote.symbol, quote.name].join(" ").toLowerCase();
        button.setAttribute("aria-pressed", String(byId("history-symbol").value === quote.symbol));
        const price = element("span", money(quote.price), "quote-price");
        if (quote.change_pct !== null) {
          const sign = quote.change_pct > 0 ? "+" : "";
          const style = quote.change_pct < 0 ? "quote-change negative" : "quote-change";
          price.append(element("span", sign + quote.change_pct.toFixed(2) + "%", style));
        }
        button.append(element("strong", quote.symbol), price, element("small",quote.name || quote.symbol),
          element("small", quote.as_of
            ? "Reference close" + " · " + quote.as_of
            : "No cached close"));
        button.addEventListener("click", () => {
          byId("history-symbol").value = quote.symbol;
          void loadHistory();
        });
        return button;
      });
      const empty = element("p", "No matching quotes.");
      empty.id = "quote-empty";
      filterQuotes(buttons, empty);
      return [...buttons, empty];
    }),
    loadScreener(), loadWatchlist(), reloadHoldings(), loadAlerts(),
  ]);
}

function setupNavigation(landingPage) {
  const toggle = byId("sidebar-toggle");
  const nav = byId("workspace-nav");
  const drawer = byId("workspace-drawer");
  const links = [...nav.querySelectorAll("a")];
  const pages = new Map(links.map((link) => [link.hash, byId(link.hash.slice(1))]));
  const intro = document.querySelector("main > .intro");

  function showPage(moveFocus) {
    if (drawer.open) drawer.close();
    const route = pages.has(location.hash) ? location.hash : "#market";
    const page = pages.get(route);
    const heading = byId(page.getAttribute("aria-labelledby"));
    for (const view of pages.values()) view.hidden = view !== page;
    for (const link of links) {
      if (link.hash === route) link.setAttribute("aria-current", "page");
      else link.removeAttribute("aria-current");
    }
    intro.hidden = route !== "#market";
    document.title = heading.textContent + " | Vanguard Analytics";
    if (moveFocus) {
      heading.tabIndex = -1;
      heading.focus({ preventScroll: true });
      window.scrollTo(0, 0);
    }
  }

  toggle.addEventListener("click", () => {
    if (drawer.open) return;
    drawer.showModal();
    toggle.setAttribute("aria-expanded", "true");
  });
  drawer.addEventListener("close", () => toggle.setAttribute("aria-expanded", "false"));
  byId("drawer-close").addEventListener("click", () => drawer.close());
  nav.addEventListener("click", (event) => {
    const link = event.target.closest("a");
    if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    if (link.hash === location.hash) showPage(true);
    else drawer.close();
  });
  drawer.addEventListener("click", (event) => {
    if (event.target !== drawer) return;
    const bounds = drawer.getBoundingClientRect();
    if (event.clientX < bounds.left || event.clientX > bounds.right ||
        event.clientY < bounds.top || event.clientY > bounds.bottom) drawer.close();
  });
  window.addEventListener("hashchange", () => showPage(true));
  if (!location.hash && landingPage !== "market" && pages.has("#" + landingPage)) {
    history.replaceState(null, "", "#" + landingPage);
  }
  showPage(false);
}

function setupPreferences() {
  const profile = byId("profile-form");
  const settings = byId("settings-form");
  const period = byId("history-period");
  const defaultPeriod = settings.elements.chart_period;
  const landing = settings.elements.landing_page;
  const density = settings.elements.table_density;
  defaultPeriod.replaceChildren(...Array.from(period.options, (option) => option.cloneNode(true)));

  try {
    const storedProfile = JSON.parse(localStorage.getItem(storageKey("vanguard.profile")) || "null");
    profile.elements.display_name.value = storedProfile?.display_name ?? localStorage.getItem(storageKey("vanguard.displayName")) ?? "";
    for (const key of ["email", "focus", "experience"]) {
      profile.elements[key].value = storedProfile?.[key] ?? "";
    }
  } catch {
    // Dashboard controls remain available when browser storage is blocked.
  }
  try {
    const preferences = JSON.parse(localStorage.getItem(storageKey("vanguard.workspaceSettings")) || "null");
    const fields = [
      [period, preferences?.chart_period ?? localStorage.getItem(storageKey("vanguard.chartPeriod"))],
      [landing, preferences?.landing_page],
      [density, preferences?.table_density],
    ];
    for (const [field, value] of fields) {
      if (Array.from(field.options).some((option) => option.value === value)) field.value = value;
    }
  } catch {
    // Browser storage may be unavailable or contain invalid preferences.
  }
  defaultPeriod.value = period.value;
  document.body.dataset.tableDensity = density.value;

  function save(form, key, value, message) {
    const output = form.querySelector("output");
    try {
      localStorage.setItem(storageKey(key), value);
      output.textContent = message;
      return true;
    } catch {
      output.textContent = "Browser storage is unavailable.";
      return false;
    }
  }
  function updateProfileSummary() {
    const name = profile.elements.display_name.value.trim();
    const description = ["focus", "experience"].flatMap((key) => {
      const field = profile.elements[key];
      return field.value ? [field.selectedOptions[0].text] : [];
    });
    byId("profile-name").textContent = name || "Your workspace profile";
    byId("profile-initials").textContent = name.split(/\s+/u).slice(0, 2)
      .map((word) => Array.from(word)[0] ?? "").join("").toLocaleUpperCase() || "VA";
    const detail = byId("profile-description");
    detail.textContent = description.join(" · ");
    detail.hidden = !description.length;
  }

  updateProfileSummary();
  profile.addEventListener("submit", (event) => {
    event.preventDefault();
    const details = Object.fromEntries(new FormData(profile));
    details.display_name = details.display_name.trim();
    details.email = details.email.trim();
    if (!details.display_name) {
      profile.querySelector("output").textContent = "Enter a display name.";
      return;
    }
    if (save(profile, "vanguard.profile", JSON.stringify(details), "Profile saved.")) {
      profile.elements.display_name.value = details.display_name;
      updateProfileSummary();
    }
  });
  settings.addEventListener("submit", (event) => {
    event.preventDefault();
    const preferences = Object.fromEntries(new FormData(settings));
    if (save(settings, "vanguard.workspaceSettings", JSON.stringify(preferences), "Settings saved.")) {
      document.body.dataset.tableDensity = preferences.table_density;
      if (period.value !== preferences.chart_period) {
        period.value = preferences.chart_period;
        void loadHistory();
      }
    }
  });
  return landing.value;
}

function filterQuotes(buttons, empty) {
  const query = byId("quote-filter").value.trim().toLowerCase();
  let hasMatch = false;
  for (const button of buttons) {
    button.hidden = !button.dataset.search.includes(query);
    hasMatch ||= !button.hidden;
  }
  empty.hidden = hasMatch;
}

function setupQuickSearch() {
  const dialog = byId("quick-search");
  const input = byId("quick-input");
  const results = byId("quick-results");

  function updateResults() {
    const query = input.value.trim().toLowerCase();
    const items = [...byId("workspace-nav").querySelectorAll("a")].map((link) => ({
      label: link.textContent, group: "Page", open: () => { location.hash = link.hash; },
    }));
    if (query) {
      for (const option of byId("history-symbol").options) {
        items.push({label: option.value, group: "Stock", open: () => openStock(option.value)});
      }
    }
    const matches = items.filter((item) => item.label.toLowerCase().includes(query));
    results.replaceChildren(...matches.map((item) => {
      const button = element("button", null, "quick-result");
      button.type = "button";
      button.append(element("span", item.label), element("small", item.group));
      button.addEventListener("click", () => {
        dialog.close();
        item.open();
      });
      return button;
    }));
    if (!matches.length) results.append(element("p", "No matches."));
  }

  function open() {
    if (dialog.open) return;
    input.value = "";
    updateResults();
    dialog.showModal();
    input.focus();
  }

  input.addEventListener("input", updateResults);
  dialog.addEventListener("keydown", (event) => {
    const buttons = [...results.querySelectorAll("button")];
    if (event.key === "Enter" && event.target === input && buttons.length) {
      event.preventDefault();
      buttons[0].click();
    }
    if (["ArrowDown", "ArrowUp"].includes(event.key) && buttons.length) {
      event.preventDefault();
      const controls = [input, ...buttons];
      const index = controls.indexOf(document.activeElement);
      const step = event.key === "ArrowDown" ? 1 : -1;
      controls[(index + step + controls.length) % controls.length].focus();
    }
  });
  byId("quick-open").addEventListener("click", open);
  byId("quick-close").addEventListener("click", () => dialog.close());
}

setupQuickSearch();
byId("quote-filter").addEventListener("input", () => {
  const empty = byId("quote-empty");
  if (empty) filterQuotes(byId("quotes").querySelectorAll("[data-search]"), empty);
});
for (const id of ["rank-filter", "rank-signal", "rank-sort"]) {
  byId(id).addEventListener("input", () => {
    if (screenerRows.length) byId("rankings").replaceChildren(showRankings(screenerRows));
  });
}

setupNavigation(setupPreferences());
bindForm("watch-form", "/watchlist", loadWatchlist);
bindForm("portfolio-form", "/portfolio", reloadHoldings);
bindForm("paper-trade-form", "/portfolio/trades", reloadHoldings);
bindForm("alert-form", "/alerts", loadAlerts);

const positionSettings = byId("position-alert-settings");
const positionAlertFields = ["paper", "kite", "paper_gain", "kite_gain"];
const reviewForm = byId("position-review-form");
let reviewing;

function renderPositionReview() {
  if (!reviewing || !reviewForm.checkValidity()) return;
  const added = reviewForm.elements.quantity.valueAsNumber;
  const price = reviewForm.elements.price.valueAsNumber;
  const shares = reviewing.quantity + added;
  const addedCost = added * price;
  const total = reviewing.quantity * reviewing.cost + addedCost;
  byId("position-review-result").replaceChildren(table(
    ["Total shares", "Average cost per share", "Total cost basis", "Additional capital", "Position value at scenario price"],
    [[shares, money(total / shares), money(total), money(addedCost), money(shares * price)]],
  ));
}

function reviewButton(event, positions) {
  if (!event.source.endsWith(" (gain)")) return "";
  const source = event.source.slice(0, -7);
  const position = positions.find(row => row.source === source && row.symbol === event.symbol);
  if (!position) return "";
  const button = element("button", "Review position");
  button.type = "button";
  button.addEventListener("click", () => {
    reviewing = position;
    const observedPrice = position.price ?? event.observed_price;
    const profit = (observedPrice - position.cost) * position.quantity;
    const change = (observedPrice / position.cost - 1) * 100;
    byId("position-review-current").textContent = position.symbol + " · " + position.source + " · "
      + position.quantity + " shares at " + money(position.cost) + " average cost. "
      + (position.price == null ? "Alert quote " : "Last observed quote ") + money(observedPrice)
      + " · Estimated unrealized P/L " + money(profit) + " (" + percent(change / 100) + ").";
    reviewForm.elements.quantity.value = 1;
    reviewForm.elements.price.value = position.price ?? event.observed_price;
    byId("position-review").hidden = false;
    renderPositionReview();
    byId("position-review-title").focus();
  });
  return button;
}

reviewForm.addEventListener("submit", event => {
  event.preventDefault();
  renderPositionReview();
});
byId("close-position-review").addEventListener("click", () => {
  byId("position-review").hidden = true;
  reviewing = null;
  byId("position-alert-rows").querySelector("button")?.focus();
});
let positionAlertSignature;
let checkingPositionAlerts = false;

async function refreshPositionAlerts(showSettings = false) {
  if (checkingPositionAlerts) return;
  checkingPositionAlerts = true;
  try {
    const data = await dashboardData("/position-alerts");
    if (showSettings) {
      for (const source of positionAlertFields) positionSettings.elements[source].value = data.settings[source] ?? "";
      byId("kite-auto-setting").hidden = !data.kite_available;
      positionSettings.elements.kite.disabled = !data.kite_available;
      byId("kite-gain-setting").hidden = !data.kite_available;
      positionSettings.elements.kite_gain.disabled = !data.kite_available;
    }
    const health = new Map(data.health.map(row => [row.source, row]));
    const stamps = [];
    for (const source of ["Paper", "Kite"]) {
      if (source === "Kite" && !data.kite_available) {
        if (!document.querySelector(".demo-notice") && member === "0") stamps.push("Kite connection unavailable.");
        continue;
      }
      if (data.settings[source.toLowerCase()] == null && data.settings[source.toLowerCase() + "_gain"] == null) {
        stamps.push(source + " monitoring is off.");
        continue;
      }
      const row = health.get(source);
      if (!row) {
        stamps.push(source + " is waiting for its first check.");
        continue;
      }
      const stale = data.server_time - row.last_check > data.poll_seconds * 3;
      const status = stale ? "checks overdue" : ({ok: "checking", quotes_unavailable: "some quotes unavailable",
        check_failed: "last check failed"})[row.status] || row.status;
      const interruption = row.interruptions ? " · " + row.interruptions + " recorded interruptions" : "";
      const checked = " · last check " + ist(row.last_check * 1000);
      stamps.push(source + " " + status + checked + interruption + ".");
    }
    byId("position-alert-health").textContent = stamps.join(" ");
    const signature = JSON.stringify([data.monitors, data.events, data.review]);
    if (signature === positionAlertSignature) return;
    positionAlertSignature = signature;
    byId("position-alert-rows").replaceChildren(
      table(["Stock", "Source", "Threshold", "Status"],
        data.monitors.map(row => [row.symbol, row.source, money(row.threshold), row.triggered ? "Triggered" : "Monitoring"]),
        "No open positions are being monitored."),
      table(["Stock", "Source", "Alert price", "Recorded at", "Review"],
        data.events.map(row => [row.symbol, row.source, money(row.observed_price), ist(row.triggered_at), reviewButton(row, data.review)]),
        "No automatic alert events."),
    );
  } catch (error) {
    byId("position-alert-health").textContent = error.message;
    positionAlertSignature = undefined;
    byId("position-alert-rows").textContent = error.message;
    if (showSettings) positionSettings.querySelector("output").textContent = error.message;
  } finally {
    checkingPositionAlerts = false;
  }
}

positionSettings.addEventListener("submit", async (event) => {
  event.preventDefault();
  const output = positionSettings.querySelector("output");
  const button = positionSettings.querySelector("button");
  button.disabled = true;
  try {
    await api("/position-alerts", "POST", Object.fromEntries(positionAlertFields.map(source => {
      const field = positionSettings.elements[source];
      return [source, field.disabled || !field.value ? null : field.valueAsNumber];
    })));
    output.textContent = "Alert settings saved.";
    await refreshPositionAlerts();
  } catch (error) {
    output.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

void refreshPositionAlerts(true);
window.addEventListener("hashchange", () => {
  if (location.hash === "#alerts") void refreshPositionAlerts();
});
setInterval(() => {
  if (location.hash === "#alerts") void refreshPositionAlerts();
}, 5000);
byId("reload").addEventListener("click", async function () {
  this.disabled = true;
  try { await Promise.all([refreshOverview(true),loadDashboard()]); }
  finally { setTimeout(()=>{this.disabled=false;},15000); }
});
void refreshOverview();
byId("history-symbol").addEventListener("change", loadHistory);
byId("history-period").addEventListener("change", loadHistory);
let demoQuoteLoading = false;
let demoPrices = new Map();

function updateDemoQuoteViews() {
  const chosen = demoPrices.get(byId("demo-feed-symbol").value);
  if (!chosen) { byId("demo-feed-price").textContent="Tick unavailable"; byId("demo-feed-time").textContent=""; }
  if (chosen) {
    byId("demo-feed-price").textContent = money(chosen.price);
    byId("demo-feed-time").dateTime = chosen.as_of;
    byId("demo-feed-time").textContent = ist(chosen.as_of);
  }

  if (!byId("alerts").hidden) {
    const alertQuote = demoPrices.get(byId("alert-form").elements.symbol.value);
    if (alertQuote) {
      byId("demo-alert-quote").textContent = alertQuote.symbol + " / " + money(alertQuote.price)
        + ". Alerts check this feed automatically.";
    }
  }
  for (const button of byId("quotes").querySelectorAll("[data-symbol]")) {
    const quote = demoPrices.get(button.dataset.symbol);
    const target = button.querySelector(".quote-price");
    if (!quote) { target.textContent = "Tick unavailable"; continue; }
    const reference = Number(button.dataset.reference);
    const percentChange = reference > 0 ? (quote.price / reference - 1) * 100 : null;
    target.textContent = money(quote.price);
    if (percentChange !== null) {
      const style = percentChange < 0 ? "quote-change negative" : "quote-change";
      const sign = percentChange > 0 ? "+" : "";
      target.append(element("span", sign + percentChange.toFixed(2) + "%", style));
    }
  }
}

async function pollDemoFeed() {
  if (demoQuoteLoading) return;
  demoQuoteLoading = true;
  try {
    const quotes = await api("/demo/quotes");
    demoPrices = new Map(quotes.map((quote) => [quote.symbol, quote]));
    updateDemoQuoteViews();
    if (!byId("alerts").hidden && latestAlertEvents !== undefined) {
      const data = await api("/alerts");
      if ((data.events[0]?.id ?? null) !== latestAlertEvents) await loadAlerts(data);
    }
  } catch (error) {
    demoPrices.clear();
    updateDemoQuoteViews();
    byId("demo-feed-price").textContent = "Synthetic feed unavailable";
  } finally {
    demoQuoteLoading = false;
  }
}

byId("demo-feed-symbol").addEventListener("change", updateDemoQuoteViews);
byId("alert-form").elements.symbol.addEventListener("change", updateDemoQuoteViews);
window.addEventListener("hashchange", updateDemoQuoteViews);
setInterval(pollDemoFeed, 3000);

byId("evaluate").addEventListener("click", () => {
  void render("alert-rows", async () => {
    await api("/alerts/evaluate", "POST");
    await loadAlerts();
    return [];
  });
});
void loadDashboard().then(pollDemoFeed);

const kitePath = "/kite/stop-loss";
let kiteToken;
let kiteLoading = false;
let kiteClockOffset = 0;

function updateKiteTimers() {
  const now = Date.now() / 1000 + kiteClockOffset;
  for (const timer of byId("kite-rows").querySelectorAll("[data-deadline]")) {
    const remaining = Math.max(0, Math.ceil(Number(timer.dataset.deadline) - now));
    timer.textContent = remaining ? remaining + " s left" : "Checking Kite";
  }
}

async function loadKiteRules() {
  if (!kiteToken || kiteLoading) return;
  kiteLoading = true;
  try {
    const data = await api(kitePath, "GET", undefined, kiteToken);
    kiteClockOffset = data.server_time - Date.now() / 1000;
    byId("kite-panel").hidden = !data.configured;
    byId("kite-status").textContent = !data.configured ? "Kite is not configured."
      : data.live ? "Live mode. Expired rules can place real orders." : "Demo broker · Simulation mode.";
    const rows = data.rules.map((rule) => {
      const status = element("span", rule.state);
      if (rule.state === "countdown") status.dataset.deadline = rule.deadline;
      let cancel;
      if (["armed", "countdown"].includes(rule.state)) {
        cancel = element("button", "Cancel");
        cancel.setAttribute("aria-label", "Cancel stop-loss rule " + rule.id);
        cancel.onclick = async () => {
          try {
            await api(kitePath + "/" + rule.id, "DELETE", undefined, kiteToken);
            await loadKiteRules();
          } catch (error) {
            byId("kite-status").textContent = error.message;
          }
        };
      }
      return [rule.symbol, rule.product, status, rule.detail ?? rule.broker_id ?? "", cancel ?? ""];
    });
    byId("kite-rows").replaceChildren(table(
      ["Symbol", "Product", "Status", "Details", "Action"], rows, "No Kite stop-loss rules.",
    ));
    updateKiteTimers();
  } catch (error) {
    byId("kite-status").textContent = error.message;
  } finally {
    kiteLoading = false;
  }
}

byId("kite-connect").addEventListener("submit", (event) => {
  event.preventDefault();
  kiteToken = new FormData(event.currentTarget).get("token");
  event.currentTarget.reset();
  void loadKiteRules();
});

byId("kite-rule").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const body = Object.fromEntries(new FormData(form));
  for (const key of ["threshold", "delay_seconds", "quantity", "stop_price", "limit_price"]) {
    body[key] = Number(body[key]);
  }
  const button = form.querySelector("button");
  button.disabled = true;
  try {
    await api(kitePath, "POST", body, kiteToken);
    await loadKiteRules();
  } catch (error) {
    byId("kite-status").textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

setInterval(updateKiteTimers, 1000);
setInterval(loadKiteRules, 5000);
