// The assistant uses the same read-only endpoints as the signed-in dashboard.
(() => {
  const dialog = byId("assistant");
  const log = byId("ask-log");
  const form = byId("ask-form");
  const input = byId("ask-text");
  const send = byId("ask-send");
  const mic = byId("ask-mic");
  const voice = byId("ask-voice");
  const ai = byId("ask-ai");
  const status = byId("ask-status");
  const greeting = "What would you like to understand? Ask about your simulated holdings, a stock like TCS, or a trading term. Demo prices are synthetic. I can’t place orders.";
  const glossary = [
    [/\brsi\b|relative strength index/, "RSI measures how strong recent price rises were compared with falls. It runs from 0 to 100. A high reading can persist while a stock keeps rising."],
    [/\bmacd\b/, "MACD compares a faster and a slower moving average of prices. It helps track shifts in momentum, but it can lag a sudden reversal."],
    [/\bvolatility\b/, "Volatility describes how much prices fluctuate. Larger swings mean the value of your holding can change more sharply in either direction."],
    [/\bvolume\b/, "Volume counts shares traded over a period. High volume shows activity. It can accompany both rising and falling prices."],
    [/\bbullish\b|\bbearish\b/, "Bullish describes signs of upward movement. Bearish describes signs of downward movement. The screener combines trend, momentum, volume and stability. Its score is not a probability."],
    [/unreali[sz]ed|what (is|does) (p.?l|profit|loss)/, "Unrealized gain or loss is the difference between the value of shares you still hold and what you paid. For example, 10 shares bought at ₹100 and valued at ₹95 show a ₹50 loss."],
    [/what is (a )?stock\b|what (are|is) (a )?shares?\b/, "One share is a small ownership stake in a company. Its price can rise or fall. In My Stocks you can practise with simulated shares."],
    [/what is (a )?stop[ -]?loss/, "A stop-loss is an order designed to exit a position when a trigger price is reached. Execution and price aren’t guaranteed. A price alert alone only sends a warning."],
    [/what is (a )?(portfolio|holding)/, "Your portfolio is the collection of investments you own. My Stocks shows your simulated holdings. Each slice represents part of your original investment."],
    [/how (does|do).*predict|explain.*(forecast|model|prediction)/, "The model uses the last five trading sessions’ return to estimate whether the next close will be higher. Check its historical accuracy against the simple baseline under Market history. The cached forecast may already be in the past."],
  ];
  // Nearest-example retrieval for paraphrased questions without a device model.
  // The model only chooses a topic. Figures are calculated from the user's rows.
  const topics = [
    ["balance", ["how much money have i invested", "what are my investments worth", "how am i doing", "show my balance", "what is my total return", "what did i spend on shares", "how much have i earned"]],
    ["losses", ["where am i losing money", "which shares lost money", "which investments fell below cost", "show my losses", "what is in the red", "what are my worst performers"]],
    ["profits", ["what is in the green", "which shares have made money", "show my winners", "show my gains", "which are my best performers"]],
    ["Diversification spreads an investment across different assets or companies. If one falls, its effect depends on how much of your money is in it. Different stocks can still fall together.",
      ["what is diversification", "explain diversification", "why diversify", "spreading risk across stocks", "all eggs in one basket"]],
    ["A dividend is a payment a company makes to shareholders. Companies can change or stop these payments. Your simulated gain or loss here uses cached share prices.",
      ["what are dividends", "explain dividend payments", "how do dividends work"]],
    ["Each slice in My Stocks is based on purchase cost. For example, ₹2,500 of ₹10,000 invested makes a 25% slice. Select it to see the latest cached value.",
      ["explain the pie chart", "what does each slice mean", "what is allocation", "why is one slice bigger", "what are the percentages on the ring"]],
    ["Average cost is total purchase cost divided by shares owned. Two shares at ₹100 and one at ₹130 give an average of ₹110 per share.",
      ["explain average cost", "average purchase price", "how is average cost calculated"]],
    ["A cached close is a saved price from a completed trading session. Look at the date beside the stock. Reloading the dashboard reads the saved data again.",
      ["why is the price old", "what does cached mean", "why are prices delayed", "is this data live", "how fresh are these prices"]],
    ["The screener ranks stocks using trend, RSI, MACD, volume and stability. The score tells you how those indicators line up. It cannot tell you the chance of a profit.",
      ["explain technical score", "how does the screener work", "what do the rankings mean", "is score a probability"]],
  ];
  const wordsOf = text => new Set(text.toLowerCase().split(/\W+/).filter(word =>
    word && !/^(a|an|the|are|is|what|which|how|can|do|does|i|my|me|to|in|of|on|it|explain|please|show|tell|about|give|you|have|with|why|did|this)$/.test(word)));
  const examples = topics.flatMap(([topic, phrases]) => phrases.map(phrase => ({topic, tokens:wordsOf(phrase)})));
  const counts = new Map();
  for (const {tokens} of examples) {
    for (const token of tokens) counts.set(token, (counts.get(token) || 0) + 1);
  }
  const weight = token => Math.log((examples.length + 1) / (1 + (counts.get(token) || 0))) ** 2;
  const sumWeights = tokens => [...tokens].reduce((sum, token) => sum + weight(token), 0);
  function closestTopic(question) {
    const tokens = wordsOf(question);
    const length = sumWeights(tokens);
    if (!length) return null;
    let best = .63;
    let match = null;
    for (const sample of examples) {
      const overlap = [...sample.tokens].filter(token => tokens.has(token));
      const similarity = sumWeights(overlap) / Math.sqrt(length * sumWeights(sample.tokens));
      if (similarity > best) {
        best = similarity;
        match = sample.topic;
      }
    }
    return match;
  }

  const aliases = [
    [/\btata consultancy services\b|\bt c s\b/, "TCS"], [/\binfosys\b/, "INFY"],
    [/\bstate bank of india\b|\bsbi\b/, "SBIN"], [/\bhdfc bank\b/, "HDFCBANK"],
    [/\bicici bank\b/, "ICICIBANK"], [/\btata steel\b/, "TATASTEEL"],
    [/\baxis bank\b/, "AXISBANK"], [/\bsun pharma\b/, "SUNPHARMA"],
    [/\badani ports\b/, "ADANIPORTS"], [/\bbajaj finance\b/, "BAJFINANCE"],
    [/\bhindustan unilever\b/, "HINDUNILVR"], [/\bpower grid\b/, "POWERGRID"],
  ];
  let lastSymbol = null;
  let session = null;
  let turn = 0;
  let listening = null;
  let spoken = null;
  let lastReply = greeting;

  function bubble(text, user = false, link = null) {
    const message = element("article", null, user ? "question" : "answer");
    message.append(element("p", text));
    if (link) {
      const anchor = element("a", link.label + " →");
      anchor.href = "#" + link.page;
      anchor.onclick = event => {
        dialog.close();
        if (link.symbol) {
          event.preventDefault();
          openStock(link.symbol);
        }
      };
      message.append(anchor);
    }
    log.append(message);
    log.scrollTop = log.scrollHeight;
  }

  async function holdings(q, symbol) {
    const link = { page: "portfolio", label: "My Stocks" };
    const rows = await api("/portfolio");
    const stocks = groupHoldings(rows.filter(row => !symbol || symbol === row.symbol));
    if (!stocks.length) return { text: symbol ? "You have no simulated holding in " + symbol + "." : "Your simulated portfolio is empty. Add your first holding in My Stocks.", link };
    const priced = stocks.filter(s => s.value != null);
    const missing = stocks.filter(s => s.value == null).map(s => s.symbol);
    const dates = [...new Set(priced.map(s => s.quote?.as_of).filter(Boolean))].sort();
    const stamp = dates.length ? "\nCached closes • " + dates.join(", ") : "";
    const warning = missing.length ? "\nMissing prices for " + missing.join(", ") + ". A full valuation is unavailable." : "";
    const losing = /\b(down|losing|losers?|falling|losses|red|underwater|worst)\b/.test(q) || /\bin (a )?loss\b/.test(q);
    const winning = /\b(winners?|gaining|green|profitable|best)\b/.test(q);
    const delta = s => s.value - s.cost;
    let text = "";
    if ((losing || winning) && !symbol) {
      const matches = priced.filter(s => losing ? delta(s) < 0 : delta(s) > 0)
        .sort((a,b) => (delta(a) - delta(b)) * (losing ? 1 : -1));
      text = matches.length ? (losing ? "Below" : "Above") + " your simulated purchase cost\n" +
        matches.map(s => s.symbol + "  " + money(delta(s)) + " (" + percent(delta(s)/s.cost) + ")").join("\n")
        : "No priced simulated holdings are " + (losing ? "below" : "above") + " your purchase cost.";
    } else {
      const cost = stocks.reduce((sum, s) => sum + s.cost, 0);
      const value = priced.reduce((sum, s) => sum + s.value, 0);
      text = (symbol || "Simulated portfolio") + " • " + money(cost) + " invested.";
      if (!missing.length) text += "\nValue " + money(value) + "\nUnrealized " +
        (value < cost ? "loss " : "gain ") + money(Math.abs(value - cost)) + " (" + percent((value-cost)/cost) + ").";
    }
    return { text: text + stamp + warning, link };
  }

  async function answer(question) {
    const q = question.toLowerCase().replace(/[^\w]+/g, " ").trim();
    const definition = glossary.find(([pattern]) => pattern.test(q));
    if (definition) return { text: definition[1] };
    if (/^(hi|hello|hey|help|what can you do)( vanguard)?$/.test(q)) return { text: greeting };
    if (/\b(buy|sell|order|trade|invest in|recommend|guarantee)\b/.test(q) && !/average buy price/.test(q))
      return { text: "I can explain the figures and help you practise. I can’t recommend a trade, guarantee returns or place orders.", link: {page:"portfolio", label:"Practice trading"} };
    if (/alert|notify|stop loss/.test(q)) {
      if (/my alerts|price alerts|active alerts|triggered/.test(q)) {
        const data = await api("/alerts");
        const active = data.alerts.filter(a => a.active);
        return { text: "Active manual price alerts • " + active.length + "\n" +
          active.map(a => a.symbol + " at or " + a.direction + " " + money(a.threshold)).join("\n") +
          "\nRecorded alert events • " + data.events.length, link:{page:"alerts",label:"Price alerts"} };
      }
      return { text: "In Settings, enter a Paper loss percentage and save it. It’s measured from your average buy price. Check monitoring status in Alerts. I haven’t changed your settings.", link:{page:"settings",label:"Alert settings"} };
    }
    if (/watch ?list/.test(q)) {
      const rows = await api("/watchlist");
      return { text: rows.length ? "Your watchlist includes " + rows.map(s => s.symbol).join(", ") + "." : "Your watchlist is empty.", link:{page:"watchlist",label:"Watchlist"} };
    }
    const words = q.toUpperCase().split(" ");
    const universe = [...byId("history-symbol").options].map(o => o.value);
    if (!universe.length) universe.push(...await api("/universe"));
    const symbols = universe.filter(s => words.includes(s) || aliases.some(([re, name]) => s === name && re.test(q)));
    if (symbols.length > 1) return {text:"Please ask about one stock at a time."};
    const forecast = /\b(predict\w*|forecast\w*|tomorrow|outlook|will it rise)\b/.test(q);
    const symbol = symbols[0] || ((forecast || /\b(it|its|that stock)\b/.test(q)) ? lastSymbol : null);
    if (symbol) lastSymbol = symbol;
    else if (!forecast) lastSymbol = null;
    if (!symbol && !forecast && !/\b(market|gainers|losers)\b/.test(q)) {
      const topic = closestTopic(q);
      if (topic === "losses" || topic === "profits" || topic === "balance")
        return holdings({losses:"losing", profits:"green", balance:"total"}[topic]);
      if (topic) return {text:topic};
    }
    if (/portfolio|my stocks|holding|positions?|my shares|my investments?|my profit|my loss|losing|am i (up|down)|how much (have i|did i)|profit and loss/.test(q) || (symbol && /\bmy\b/.test(q) && !forecast))
      return holdings(q, symbol);
    if (forecast && !symbol) return {text:"Which stock? Try “TCS forecast”."};
    if (symbol) {
      const link = {page:"market", label:symbol + " history", symbol};
      if (forecast) {
        const model = await api("/stocks/" + symbol + "/model");
        if (!model.forecast) return {text:"No cached forecast is available for " + symbol + ".",link};
        const f = model.forecast;
        return {text: symbol + " • The estimate for the trading session after " + f.as_of + " was " +
          (f.direction === "up" ? "a higher close" : "a flat or lower close") + ". That session may have passed.\nHistorical accuracy " +
          percent(model.accuracy) + " versus " + percent(model.baseline_accuracy) + " for the baseline. This doesn’t measure profitability.",link};
      }
      const data = await api("/stocks/" + symbol);
      return {text: symbol + " • Cached close " + money(data.price) + " on " + data.as_of +
        (data.change_pct == null ? "." : ".\nChange from the prior close " + data.change_pct.toFixed(2) + "%.") +
        (/\bwhy\b/.test(q) ? " The price data alone can’t establish why it moved." : ""),link};
    }
    if (/market|top gainers|top losers|biggest (gainers|losers)|stocks are (up|down)/.test(q)) {
      const quotes = (await api("/stocks")).filter(s => s.as_of && Number.isFinite(s.change_pct));
      const date = quotes.map(s => s.as_of).sort().at(-1);
      const current = quotes.filter(s => s.as_of === date);
      const down = /losers|down/.test(q);
      const movers = current.filter(s => down ? s.change_pct < 0 : s.change_pct > 0)
        .sort((a,b) => (a.change_pct - b.change_pct) * (down ? 1 : -1)).slice(0, 3);
      return {text: date ? "Cached session " + date + " • " + current.length + " tracked stocks with changes.\n" +
        (down ? "Top declines" : "Top gains") + "\n" + (movers.map(s => s.symbol + " " + s.change_pct.toFixed(2) + "%").join("\n") || "None.") : "No cached price changes available.",link:{page:"market",label:"Market"}};
    }
    if (/\b(price|quote|my|today|now|stock tip|live|predict|news)\b/.test(q))
      return {text:"I couldn’t match this to a tracked stock or workspace figure. Try “TCS price” or “My portfolio”.",link:{page:"market",label:"Tracked stocks"}};
    if (session) {
      const reply = await session.prompt(question);
      return {text: "Device AI • Verify important details\n" + reply};
    }
    return {text: "Try “My portfolio”, “Which holdings are down?”, “TCS price”, “TCS forecast”, “My alerts” or “Explain RSI”. Use an NSE symbol from Market for stock questions."};
  }

  // The optional model receives only questions that need a general explanation.
  const modelOptions = {initialPrompts: [{role:"system",content:
    "You are a beginner's stock market tutor. Give plain English answers under 90 words about investing concepts only. You have no account data, market data, browsing, actions or orders. Never invent quotes, news or forecasts, recommend trades, or ask for sensitive data. Decline unrelated requests."}]};
  async function checkAI() {
    if (!window.LanguageModel) return;
    try {
      const state = await LanguageModel.availability();
      if (!["available","downloadable","downloading"].includes(state)) return;
      ai.hidden = false;
      ai.textContent = state === "available" ? "Enable device AI" : "Download device AI";
    } catch { /* Local dashboard answers remain available. */ }
  }
  function disableAI() {
    session?.destroy();
    session = null;
    byId("ask-mode").textContent = "Workspace answers · Read only";
    ai.textContent = "Enable device AI";
  }
  ai.onclick = async () => {
    if (session) {
      resetChat();
      return;
    }
    if (ai.textContent.startsWith("Download") && !window.confirm("Download your browser’s on-device AI model? This can use several GB of data and storage.")) return;
    ai.disabled = true;
    const id = turn;
    status.textContent = "Preparing device AI…";
    try {
      const model = await LanguageModel.create({...modelOptions, monitor(m) {
        m.addEventListener("downloadprogress", e => {
          if (id === turn) status.textContent = "Loading AI " + Math.round(e.loaded * 100) + "%";
        });
      }});
      if (id !== turn) { model.destroy(); return; }
      session = model;
      byId("ask-mode").textContent = "Device AI + workspace · Read only";
      ai.textContent = "End AI chat";
      status.textContent = "Device AI is ready for general learning questions.";
    } catch {
      if (id === turn) status.textContent = "Device AI unavailable. You can still ask about your workspace.";
    } finally { if (id === turn) ai.disabled = false; }
  };
  void checkAI();

  const synth = window.speechSynthesis;
  function silence() {
    if (spoken) {
      spoken = null;
      synth.cancel();
      finishPlayback();
      delete dialog.dataset.active;
    }
  }
  function speak(text, briefing = false) {
    silence();
    if (!briefing && (voice.getAttribute("aria-pressed") !== "true" || !dialog.open)) return;
    const utterance = new SpeechSynthesisUtterance(text.replaceAll("₹", " rupees "));
    utterance.lang = "en-IN";
    utterance.onend = utterance.onerror = e => {
      if (spoken !== utterance) return;
      spoken = null;
      delete dialog.dataset.active;
      if (briefing) {
        finishPlayback();
        if (e.error) info.textContent = "Audio unavailable. Select Listen to try again.";
      } else if (e.error) status.textContent = "Couldn’t play audio. The reply is in the chat.";
    };
    spoken = utterance;
    dialog.dataset.active = "speaking";
    try { synth.speak(utterance); } catch { utterance.onerror({error:"unavailable"}); }
  }
  if (!synth || !window.SpeechSynthesisUtterance) voice.hidden = true;
  voice.onclick = () => {
    const enabled = voice.getAttribute("aria-pressed") !== "true";
    voice.setAttribute("aria-pressed", String(enabled));
    voice.textContent = enabled ? "Voice on" : "Voice off";
    if (enabled && !listening) speak(lastReply);
    else silence();
  };

  const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Recognition || !window.isSecureContext) {
    mic.disabled = true;
    mic.title = "Dictation needs a supported browser on localhost or HTTPS.";
    byId("ask-note").textContent = "Dictation unavailable here. Try localhost or HTTPS in a supported browser. Voice playback may use online services.";
  }
  function stopListening() {
    const active = listening;
    listening = null;
    mic.setAttribute("aria-pressed","false");
    mic.setAttribute("aria-label","Dictate question");
    delete dialog.dataset.active;
    reply.removeAttribute("aria-label");
    reply.setAttribute("aria-pressed","false");
    reply.textContent = "Voice reply";
    active?.abort();
  }
  function dictate(button, feedback, receive) {
    if (listening) {
      stopListening();
      feedback.textContent = "Dictation stopped.";
      return;
    }
    silence();
    try {
      const recognition = new Recognition();
      listening = recognition;
      recognition.lang = "en-IN";
      recognition.onresult = e => {
        if (listening !== recognition) return;
        receive(e.results[0][0].transcript);
      };
      recognition.onerror = e => {
        if (listening !== recognition) return;
        feedback.textContent = e.error === "not-allowed" ? "Microphone permission denied." : "Couldn’t hear you. Please try again.";
      };
      recognition.onend = () => {
        if (listening !== recognition) return;
        if (feedback.textContent === "Listening…") feedback.textContent = "No speech detected.";
        stopListening();
      };
      feedback.textContent = "Listening…";
      if (button === mic) dialog.dataset.active = "listening";
      button.setAttribute("aria-pressed","true");
      button.setAttribute("aria-label","Stop listening");
      recognition.start();
    } catch {
      stopListening();
      feedback.textContent = "Voice input unavailable.";
    }
  }

  mic.onclick = () => dictate(mic, status, transcript => {
    input.value = transcript.slice(0, input.maxLength);
    status.textContent = "Review the transcript, then press Send.";
    input.focus();
  });

  async function ask(text) {
    if (!text || send.disabled) return;
    if (ai.disabled) { status.textContent = "Device AI is still loading. Please wait or clear the chat."; return; }
    stopListening();
    silence();
    const id = ++turn;
    bubble(text,true);
    input.value = "";
    send.disabled = mic.disabled = ai.disabled = true;
    status.textContent = "Checking…";
    try {
      const result = await answer(text);
      if (id !== turn) return;
      lastReply = result.text;
      bubble(lastReply, false, result.link);
      status.textContent = "";
      speak(lastReply);
    } catch {
      if (id === turn) status.textContent = "I couldn’t get an answer. Try again or check the dashboard.";
    } finally {
      if (id === turn) {
        send.disabled = ai.disabled = false;
        mic.disabled = !Recognition || !window.isSecureContext;
      }
    }
  }
  function resetChat() {
    turn++;
    silence();
    stopListening();
    disableAI();
    send.disabled = ai.disabled = false;
    mic.disabled = !Recognition || !window.isSecureContext;
    lastSymbol = null;
    input.value = status.textContent = "";
    lastReply = greeting;
    log.replaceChildren();
    bubble(greeting);
  }
  form.onsubmit = event => {
    event.preventDefault();
    void ask(input.value.trim());
  };
  byId("ask-ideas").onclick = event => {
    if (event.target.matches("button")) void ask(event.target.textContent);
  };
  byId("ask-open").onclick = () => {
    silence();
    stopListening();
    dialog.showModal();
    log.scrollTop = log.scrollHeight;
  };
  byId("ask-close").onclick = () => dialog.close();
  byId("ask-clear").onclick = resetChat;
  dialog.onclose = () => {
    silence();
    stopListening();
    status.textContent = "";
    voice.setAttribute("aria-pressed","false");
    voice.textContent = "Voice off";
  };
  function portfolioUpdate(rows) {
    if (!rows) return ["Simulated holdings unavailable."];
    const stocks = groupHoldings(rows);
    if (!stocks.length) return ["Your simulated portfolio is empty. Add a holding to start tracking it."];
    const priced = stocks.filter(s => s.value != null);
    const dates = [...new Set(priced.map(s => s.quote?.as_of).filter(Boolean))].sort();
    const date = dates.length > 1 ? dates[0] + " to " + dates.at(-1) : dates[0];
    const down = priced.filter(s => s.value < s.cost).length;
    const count = down === 1 ? "1 holding is" : down + " holdings are";
    const summary = down ? count + " below purchase cost." : "No priced holdings are below purchase cost.";
    if (priced.length !== stocks.length) {
      return ["Missing prices for " + (stocks.length - priced.length) + " of " + stocks.length + " holdings. " + (priced.length ? summary : ""),
        "Some simulated holdings are missing prices."];
    }
    const value = priced.reduce((sum,s) => sum + s.value, 0);
    const cost = priced.reduce((sum,s) => sum + s.cost, 0);
    const change = value === cost ? "unchanged" : (value > cost ? "up " : "down ") + percent(Math.abs(value-cost)/cost);
    return [money(value) + ", " + change + " from cost. " + summary + " Cached " + date + ".",
      "Your simulated portfolio is " + change + " from cost at cached prices. " + summary];
  }

  function marketUpdate(rows) {
    const prices = rows?.filter(s => s.as_of && Number.isFinite(s.change_pct)) ?? [];
    const date = prices.map(s => s.as_of).sort().at(-1);
    if (!date) return ["Market changes unavailable."];
    const current = prices.filter(s => s.as_of === date);
    const up = current.filter(s => s.change_pct > 0).length;
    const down = current.filter(s => s.change_pct < 0).length;
    const flat = current.length - up - down;
    const dateLabel = new Date(date + "T00:00:00Z").toLocaleDateString("en-IN", {
      day:"numeric", month:"short", year:"numeric", timeZone:"UTC"
    });
    return ["Cached session " + dateLabel + ". Of " + current.length + " tracked stocks, " +
      up + " rose, " + down + " fell" + (flat ? " and " + flat + " were flat" : "") + "."];
  }

  function recentAlerts(positions, manual) {
    const positionEvents = positions?.events ?? [];
    const manualEvents = manual?.events ?? [];
    const recent = [...positionEvents, ...manualEvents]
      .filter(e => Date.now() - Date.parse(e.triggered_at) < 86400000)
      .sort((a,b) => Date.parse(b.triggered_at) - Date.parse(a.triggered_at));
    return recent;
  }

  function alertUpdate(positions, manual, recent) {
    const latest = recent[0];
    const partial = !positions || !manual;
    if (latest) {
      const symbol = latest.symbol || manual.alerts.find(a => a.id === latest.alert_id)?.symbol;
      return ["Latest recorded alert" + (symbol ? " for " + symbol : "") + " at " +
        money(latest.observed_price) + " · " + new Date(latest.triggered_at).toLocaleString() +
        (partial ? ". Some alerts unavailable." : "."), "You have alerts from the last 24 hours."];
    }
    if (partial) return ["Alert history incomplete. Check Alerts."];
    const loss = positions.settings.paper == null ? "Paper loss alerts are off." : "Paper loss threshold " + positions.settings.paper + "%.";
    return ["No alerts recorded in the past 24 hours. " + loss];
  }

  const brief = byId("briefing");
  const reply = byId("brief-answer");
  const play = byId("brief-play");
  const mute = byId("brief-mute");
  const info = byId("brief-status");
  const preference = byId("brief-preference");
  const soundKey = storageKey("vanguard.signInVoice");
  let automatic = true;
  let script = "";
  try { automatic = localStorage.getItem(soundKey) !== "off"; } catch {}
  function setAutomatic(enabled, save) {
    automatic = enabled;
    preference.value = enabled ? "on" : "off";
    mute.textContent = enabled ? "Mute at sign-in" : "Enable at sign-in";
    if (!enabled && brief.hasAttribute("data-speaking")) silence();
    if (save) {
      try { localStorage.setItem(soundKey, preference.value); }
      catch { byId("brief-pref-status").textContent = info.textContent = "Couldn’t save voice preference in this browser."; }
    }
  }
  setAutomatic(automatic, false);
  preference.onchange = () => setAutomatic(preference.value === "on", true);
  mute.onclick = () => setAutomatic(!automatic, true);
  function finishPlayback() {
    delete brief.dataset.speaking;
    play.textContent = "Listen";
  }
  function playBriefing() {
    if (listening) stopListening();
    if (!script || brief.hidden || document.hidden || dialog.open || voice.hidden) return;
    silence();
    info.textContent = "";
    brief.dataset.speaking = "";
    play.textContent = "Stop";
    speak(script, true);
  }
  function dismiss() {
    if (reply.getAttribute("aria-pressed") === "true") stopListening();
    if (byId("updates").open) byId("updates").close();
    if (brief.hasAttribute("data-speaking")) silence();
    brief.hidden = true;
  }
  play.onclick = () => brief.hasAttribute("data-speaking") ? silence() : playBriefing();
  byId("brief-close").onclick = dismiss;
  window.addEventListener("hashchange", dismiss);
  window.addEventListener("pagehide", dismiss);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden && brief.hasAttribute("data-speaking")) silence();
  });

  async function welcome() {
    const name = byId("profile-form").elements.display_name.value.trim() || document.body.dataset.firstName;
    const hour = new Date().getHours();
    const hello = "Good " + (hour < 12 ? "morning" : hour < 17 ? "afternoon" : "evening") +
      (name ? ", " + name : "") + ".";
    brief.hidden = false;
    byId("brief-title").textContent = hello;
    play.hidden = mute.hidden = voice.hidden;
    const paths = ["/portfolio","/position-alerts","/alerts","/stocks"];
    const results = await Promise.all(paths.map(path => Promise.race([
      dashboardData(path).catch(() => null),
      new Promise(resolve => setTimeout(() => resolve(null), 8000))
    ])));
    openingReads.clear();
    delete document.body.dataset.briefing;
    if (brief.hidden) return;
    const [rows,positions,manual,quotes] = results;
    const recent = recentAlerts(positions, manual);
    const items = [
      ["My Stocks · Simulated", "portfolio", portfolioUpdate(rows)],
      ["Alerts", "alerts", alertUpdate(positions, manual, recent)],
      ["Market", "market", marketUpdate(quotes)],
    ];
    byId("brief-items").replaceChildren(...items.map(([title, page, [text]]) => {
      const link = element("a");
      link.href = "#" + page;
      link.append(element("strong", title + " →"), document.createTextNode(text));
      link.onclick = dismiss;
      return link;
    }));
    const present = prepareBriefingSlides(rows, positions, manual, quotes, recent);
    const prompt = byId("brief-prompt").textContent;
    byId("brief-question").hidden = false;
    function respond(yes) {
      silence();
      stopListening();
      info.textContent = "";
      if (yes) present();
      else dismiss();
    }
    byId("brief-yes").onclick = () => respond(true);
    byId("brief-no").onclick = () => respond(false);
    reply.hidden = !Recognition || !window.isSecureContext;
    reply.onclick = () => {
      dictate(reply, info, text => {
        const answer = text.toLowerCase().trim();
        if (/^(yes|yeah|sure|show me)\b/.test(answer)) respond(true);
        else if (/^(no|nope|skip)\b/.test(answer)) respond(false);
        else info.textContent = "Please answer yes or no, or choose a button.";
      });
      if (listening) reply.textContent = "Stop listening";
    };
    script = [hello, "This demo uses synthetic prices.", ...items.map(([, , [text, spokenText]]) => spokenText || text), prompt].join(" ");
    play.disabled = false;
    if (automatic && !turn && !document.querySelector("dialog[open]")) playBriefing();
  }
  if (document.body.dataset.briefing === "yes") void welcome();

  window.addEventListener("pagehide", resetChat);
  bubble(greeting);
})();
