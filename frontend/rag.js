(() => {
  const get = id => document.getElementById("rag" + id);
  const form = get("-form"), log = get("-log"), input = form.querySelector("input");
  const add = (parent, tag, text = "") => {
    const node = document.createElement(tag);
    node.textContent = text;
    parent.append(node);
    return node;
  };
  // Markdown subset. No raw HTML, embedded resources or link destinations.
  function markdown(parent, text) {
    let list;
    for (const line of text.split("\n")) {
      const bullet = /^[-*] /.test(line);
      if (!bullet) list = null;
      if (!line.trim()) continue;
      if (bullet && !list) list = add(parent, "ul");
      const row = add(list || parent, bullet ? "li" : "p");
      for (const part of line.replace(/^[-*] /, "").split(/(\*\*[^*]+\*\*|`[^`]+`)/g)) {
        if (part.startsWith("**") && part.endsWith("**")) add(row, "strong", part.slice(2, -2));
        else if (part.startsWith("`") && part.endsWith("`")) add(row, "code", part.slice(1, -1));
        else row.append(document.createTextNode(part));
      }
    }
  }
  const label = key => ({
    volatility:"Daily volatility", rsi:"RSI", macd:"MACD", price:"Close (INR)",
    next_session:"Next session estimate", score:"Rule score / 100", weights_pct:"Portfolio weights (%)",
    test_accuracy:"Historical accuracy", majority_baseline:"Majority baseline",
    realized_INR:"Realized P&L (INR)", unrealized_INR:"Unrealized P&L (INR)"
  })[key] || key.replaceAll("_"," ").replace("pct","(%)");
  function display(value, key) {
    if (value == null) return "Unavailable";
    if (typeof value === "object") return Object.entries(value).map(([k,v]) =>
      (Array.isArray(value) ? "" : label(k) + " · ") + display(v,k)).join("\n") || "No records";
    if (typeof value === "number" && ["volatility","test_accuracy","majority_baseline","momentum_5","training_median"].includes(key))
      return (value*100).toFixed(2) + "%";
    return String(value).replaceAll("_"," ");
  }
  function metrics(parent, data) {
    const keys = Object.keys(data);
    if (!keys.length) return;
    const symbols = keys.every(k => data[k]?.symbol === k);
    const details = add(parent, "details");
    details.open = symbols && keys.length > 1;
    add(details, "summary", "View financial details");
    const wrapper = add(details,"div");
    wrapper.tabIndex = 0;
    const table = add(wrapper, "table");
    const head = add(add(table,"thead"),"tr");
    for (const title of ["Metric", ...(symbols ? keys : ["Value"])]) add(head,"th",title).scope="col";
    const body = add(table,"tbody");
    const records = symbols ? Object.values(data) : [data];
    for (const k of Object.keys(records[0])) {
      if (["symbol","ml_probability"].includes(k)) continue;
      const row = add(body,"tr");
      add(row,"th",label(k)).scope="row";
      for (const item of records) {
        const cell = add(row,"td",display(item[k],k));
        if (k==="weights_pct") {
          cell.replaceChildren();
          for (const [stock,value] of Object.entries(item[k])) {
            const name=add(cell,"label",stock+" "+value+"% ");
            const meter=add(name,"meter");
            meter.max=100;
            meter.value=value;
          }
          if (!Object.keys(item[k]).length) cell.textContent="No holdings";
        }
      }
    }
  }
  let pending, conversation = crypto.randomUUID();
  const starter = ["Analyse Reliance","Compare TCS and Infosys","My portfolio risk",
    "Highest ranked stocks","My stop-loss alerts","Explain RSI to a beginner","TCS ML prediction"];
  function suggest(options) {
    get("-tips").replaceChildren();
    for (const q of options) add(get("-tips"),"button",q).onclick=()=>{
      if (pending) return;
      input.value=q;
      form.requestSubmit();
    };
  }
  suggest(starter);
  get("-open").onclick = () => {
    document.getElementById("workspace-drawer").close();
    get("").showModal();
    input.focus();
  };
  function reset() {
    pending?.abort();
    pending = null;
    const retired=conversation;
    conversation=crypto.randomUUID();
    log.replaceChildren();
    form.querySelector("button").disabled=false;
    suggest(starter);
    input.focus();
    fetch("/api/assistant/conversation?conversation_id="+retired,{method:"DELETE",keepalive:true}).catch(()=>{});
  }
  form.onreset = reset;
  window.addEventListener("pagehide",reset);
  form.onsubmit = async event => {
    event.preventDefault();
    if (pending || !input.value.trim()) return;
    const question=input.value.trim();
    input.value="";
    while (log.children.length >= 16) { log.firstElementChild.remove(); log.firstElementChild?.remove(); }
    const user=add(log,"p","You · "+question);
    user.className="rag-user";
    const reply=add(log,"article","Vanguard is checking the evidence…");
    reply.scrollIntoView({block:"nearest"});
    pending=new AbortController();
    form.querySelector("button").disabled=true;
    try {
      const response=await fetch("/api/assistant/chat",{
        method:"POST",signal:pending.signal,headers:{"Content-Type":"application/json","X-Workspace":document.body.dataset.member},
        body:JSON.stringify({question,conversation_id:conversation})
      });
      if (!response.ok) {
        if (response.status===401) {
          reset();
          add(log,"p","Your session ended. Please sign in again.");
        } else reply.textContent=response.status===429 ? "Please wait a minute before asking again." : "I couldn’t process that question. Please try again.";
        return;
      }
      const result=await response.json();
      if (!reply.isConnected) return;
      reply.replaceChildren();
      add(reply,"strong","Vanguard");
      const mode=result.mode==="retrieval-only" ? "Extractive fallback · no LLM" : result.mode;
      add(reply,"small"," · "+mode+(result.data_timestamp ? " · "+result.data_timestamp : ""));
      markdown(reply,result.answer);
      metrics(reply,result.metrics);
      if (result.sources.length) {
        const sources=add(reply,"details");
        add(sources,"summary","Sources ("+result.sources.length+")");
        result.sources.forEach(s=>add(sources,"p",s));
      }
      if (result.limitations) add(reply,"small",result.limitations);
      const copy=add(reply,"button","Copy response");
      copy.onclick=async()=>{
        try {
          await navigator.clipboard.writeText([result.answer,result.data_timestamp,result.limitations,...result.sources].filter(Boolean).join("\n"));
          copy.textContent="Copied";
        } catch { copy.textContent="Select text to copy"; }
      };
      const values=Object.values(result.metrics);
      if (result.metrics.weights_pct) suggest(["Which holding contributes most to my risk?","Explain that in simple terms"]);
      else if (values.length>=2 && values[0]?.symbol) suggest(["Which one is riskier?","How would they affect my portfolio?"]);
      else if (values[0]?.symbol) suggest(["What about its volatility?","What does its ML prediction mean?"]);
      else if (result.availability==="documents") suggest(["Can you give me an example?","Explain that in simple terms"]);
    } catch (error) {
      if (error.name!=="AbortError") reply.textContent="Assistant unavailable. Please retry.";
    } finally {
      if (reply.isConnected) {
        pending=null;
        form.querySelector("button").disabled=false;
        reply.scrollIntoView({block:"start"});
      }
    }
  };
})();
