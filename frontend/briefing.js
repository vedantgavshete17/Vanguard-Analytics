// Present a consistent snapshot of the same data used by the sign-in briefing.
function prepareBriefingSlides(rows, positions, manual, quotes, events) {
  const deck = byId("updates");
  const stage = byId("deck-stage");
  const steps = byId("deck-steps");
  const toggle = byId("deck-play");
  const back = byId("deck-prev");
  const next = byId("deck-next");
  const stocks = groupHoldings(rows || []);
  const palette = ["#51ecff", "#a694ff", "#ffb261", "#46edbd", "#ff88bb"];
  const rise = "#53f2bc";
  const fall = "#ff91aa";
  const signed = number => (number > 0 ? "+" : "") + percent(number);
  const sum = (items, key) => items.reduce((total, item) => total + item[key], 0);

  function ring(parts, reading, label) {
    const orbit = element("div", null, "deck-orbit");
    const core = element("div");
    core.append(element("strong", reading), element("span", label));
    orbit.append(core);
    const total = sum(parts, "value");
    if (total) {
      let edge = 0;
      const stops = parts.map(part => {
        const start = edge;
        edge += part.value / total * 100;
        return part.color + " " + start + "% " + edge + "%";
      });
      orbit.style.setProperty("--ring", "conic-gradient(" + stops.join(",") + ")");
    }
    return orbit;
  }

  function line(list, label, amount, color, detail) {
    const row = element("div", null, "deck-row");
    row.style.setProperty("--tint", color);
    row.append(element("strong", label), element("b", amount));
    if (detail) row.append(element("small", detail));
    list.append(row);
  }

  function slide(title, accent, headline, body, visual, list, page, action) {
    const frame = element("article", null, "deck-frame");
    const text = element("div", null, "deck-text");
    const link = element("a", action + " →");
    link.href = "#" + page;
    link.onclick = () => deck.close();
    text.append(element("h2", title), element("strong", headline, "deck-headline"), element("p", body), list, link);
    const projection = element("div", null, "deck-projection");
    projection.append(visual);
    frame.append(text, projection);
    return {title, accent, frame};
  }

  function allocation() {
    const list = element("div", null, "deck-list");
    list.classList.add("deck-allocation");
    const cost = sum(stocks,"cost");
    const parts = stocks.slice(0,4).map(s => ({label:s.symbol, value:s.cost}));
    if (stocks.length > 4) parts.push({label:"Other holdings", value:sum(stocks.slice(4),"cost")});
    parts.forEach((part,i) => {
      part.color = palette[i];
      line(list, part.label, percent(part.value/cost), part.color, money(part.value));
    });
    const note = !rows ? "Holdings couldn’t be loaded for this briefing." : !stocks.length ?
      "Add a simulated holding to see how your money is split across stocks." :
      "Total invested in simulated shares. Each colour shows a share of the purchase cost.";
    return slide("Your stock mix", palette[0], !rows ? "Unavailable" : money(cost), note,
      ring(parts, rows ? stocks.length : "—", stocks.length === 1 ? "stock" : "stocks"),
      list, "portfolio", "Open My Stocks");
  }

  function performance() {
    const list = element("div", null, "deck-list");
    const priced = stocks.filter(s => s.value != null);
    const dates = [...new Set(priced.map(s => s.quote?.as_of).filter(Boolean))].sort();
    const date = dates.length > 1 ? dates[0] + " to " + dates.at(-1) : dates[0];
    const delta = s => s.value - s.cost;
    const gain = sum(priced,"value") - sum(priced,"cost");
    const complete = priced.length === stocks.length && stocks.length > 0;
    const down = priced.filter(s => delta(s) < 0).length;
    const up = priced.filter(s => delta(s) > 0).length;
    const parts = [{value:down,color:fall},{value:up,color:rise},{value:priced.length-down-up,color:palette[1]}];
    const label = !rows ? "Unavailable" : !stocks.length ? "No holdings" : !complete ? "Partial prices" :
      (gain > 0 ? "+" : "") + money(gain);
    const note = !rows ? "Holdings couldn’t be loaded." : !stocks.length ? "As you practise, this slide will track changes from your purchase cost." :
      (complete ? "Unrealized change from cost. " : (stocks.length-priced.length) + " holdings have no cached price. ") +
      (date ? "Cached closes • " + date : "");
    priced.sort((a,b) => delta(a)-delta(b));
    for (const s of priced) {
      line(list,s.symbol,(delta(s)>0 ? "+" : "") + money(delta(s)),delta(s)<0 ? fall : delta(s)>0 ? rise : palette[1],
        signed(delta(s)/s.cost) + " from cost · " + (s.quote?.as_of || "Date unavailable"));
    }
    return slide("Gains & losses", palette[1], label, note,
      ring(parts, priced.length ? down + "/" + priced.length : "—", "below cost"), list,"portfolio","Review holdings");
  }

  function alerts() {
    const list = element("div", null, "deck-list");
    const partial = !positions || !manual;
    const active = manual?.alerts.filter(a => a.active) || [];
    const threshold = positions?.settings.paper;
    const note = partial ? "Some alert history is unavailable." : "Recorded in the past 24 hours. Check Alerts for monitoring status.";
    for (const event of events) {
      const symbol = event.symbol || manual?.alerts.find(a => a.id === event.alert_id)?.symbol;
      line(list,symbol || "Price alert",money(event.observed_price),palette[2],
        (event.source || "Manual") + " · " + new Date(event.triggered_at).toLocaleString());
    }
    if (!events.length && manual) {
      line(list,"Active price alerts", active.length, palette[0]);
      for (const a of active) line(list,a.symbol, (a.direction === "above" ? "≥ " : "≤ ") + money(a.threshold),palette[2]);
    }
    if (positions) line(list,"Paper loss threshold",threshold == null ? "Off" : threshold + "%",palette[1]);
    const radar = element("div", null, "deck-radar");
    radar.setAttribute("aria-hidden","true");
    radar.append(element("span", events.length ? "!" : partial ? "?" : "0"));
    const label = partial && !events.length ? "Incomplete" : events.length + (events.length === 1 ? " alert" : " alerts");
    return slide("Your alerts",palette[2],label,note,radar,list,"alerts","Open Alerts");
  }

  function market() {
    const prices = (quotes || []).filter(s => s.as_of && Number.isFinite(s.change_pct));
    const latest = prices.map(s => s.as_of).sort().at(-1);
    const tracked = prices.filter(s => s.as_of === latest).sort((a,b) => b.change_pct - a.change_pct);
    const up = tracked.filter(s => s.change_pct > 0).length;
    const down = tracked.filter(s => s.change_pct < 0).length;
    const flat = tracked.length-up-down;
    const list = element("div", null, "deck-list");
    for (const [label, s] of [["Largest rise",tracked[0]],["Largest fall",tracked.at(-1)]]) {
      if (!s || (label === "Largest rise" ? s.change_pct <= 0 : s.change_pct >= 0)) continue;
      line(list,s.symbol,signed(s.change_pct/100),s.change_pct>0 ? rise : fall,label + " · " + money(s.price));
    }
    const parts = [{value:up,color:rise},{value:down,color:fall},{value:flat,color:palette[1]}];
    return slide("Market moves",rise,latest ? up + " up · " + down + " down" : "Unavailable",
      latest ? "Tracked stocks with price changes for the cached session on " + latest + ". " + flat + " unchanged." : "No cached market changes available.",
      ring(parts,latest ? tracked.length : "—","tracked"),list,"market","Explore market");
  }

  const slides = [allocation(), performance(), alerts(), market()];
  let current = 0;
  let timer;
  let playing = false;
  function schedule(auto) {
    clearTimeout(timer);
    playing = auto && current < slides.length - 1;
    deck.toggleAttribute("data-paused",!playing);
    toggle.textContent = playing ? "Ⅱ Pause" : current === slides.length - 1 ? "↻ Replay" : "▷ Play";
    if (playing) timer = setTimeout(() => show(current+1,true), 12000);
  }
  function show(index, auto = false) {
    current = Math.max(0,Math.min(slides.length-1,index));
    const item = slides[current];
    deck.style.setProperty("--accent",item.accent);
    byId("deck-count").textContent = "0" + (current+1) + " / 0" + slides.length;
    stage.replaceChildren(item.frame);
    stage.scrollTop = 0;
    [...steps.children].forEach((button,i) => button.setAttribute("aria-current", String(i===current)));
    if (current === 0 && document.activeElement === back) toggle.focus({preventScroll:true});
    back.disabled = current===0;
    next.textContent = current === slides.length-1 ? "Finish ✓" : "Next →";
    schedule(auto);
  }
  slides.forEach((item,i) => {
    const button = element("button");
    button.setAttribute("aria-label", "Slide " + (i+1) + " · " + item.title);
    button.style.setProperty("--tint", item.accent);
    button.onclick = () => show(i);
    steps.append(button);
  });
  toggle.onclick = () => current === slides.length-1 ? show(0,true) : schedule(!playing);
  back.onclick = () => show(current-1);
  next.onclick = () => current === slides.length-1 ? deck.close() : show(current+1);
  byId("deck-close").onclick = () => deck.close();
  deck.onclose = () => schedule(false);
  deck.onkeydown = e => {
    if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
      e.preventDefault();
      show(current + (e.key === "ArrowLeft" ? -1 : 1));
    }
  };
  stage.addEventListener("focusin", () => schedule(false));
  stage.addEventListener("scroll", () => { if (stage.scrollTop > 0) schedule(false); });
  stage.addEventListener("wheel", () => schedule(false), {passive:true});
  let touch;
  stage.ontouchstart = e => {
    touch = e.touches[0];
    schedule(false);
  };
  stage.ontouchend = e => {
    if (!touch) return;
    const end = e.changedTouches[0];
    const dx = end.clientX - touch.clientX;
    if (Math.abs(dx) > 55 && Math.abs(dx) > Math.abs(end.clientY - touch.clientY)) show(current + (dx<0 ? 1 : -1));
  };
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && deck.open) schedule(false);
  });
  return () => {
    show(0,!matchMedia("(prefers-reduced-motion: reduce)").matches);
    deck.showModal();
  };
}
