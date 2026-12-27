"use strict";
(() => {
  const $ = id => document.getElementById(id);
  const num = n => Number.isFinite(n) ? n.toLocaleString("zh-CN") : "—";
  const pct = n => Number.isFinite(n) ? `${(n * 100).toFixed(2)}%` : "—";
  const labels = {materials:"材料",energy:"能源",industrial:"工业",technology:"科技",consumer:"消费",composite:"综合"};
  const sideLabel = side => side === "buy" ? "买入" : side === "sell" ? "卖出" : String(side ?? "—");
  const industryLabel = v => labels[v] ?? v ?? "—";
  const map = pairs => new Map(Array.isArray(pairs) ? pairs : Object.entries(pairs ?? {}));
  let token = "", phase = "idle", current = null, queue = [], frozen = null, lastRound = 0, lastAcceptedRound = 0, retryOperation = null, activePoll = false;
  const profiles = new Map(), disclosures = new Map(), news = new Map(), references = new Map(), traded = new Map(), executionFills = new Map(), receipts = new Map(), ownOrders = new Map();
  let rules = {}, incompleteFills = false, referenceBasis = "";
  function setText(id, value) { $(id).textContent = String(value); }
  function node(tag, value, className) { const el = document.createElement(tag); if(value != null) el.textContent = String(value); if(className) el.className=className; return el; }
  function showError(text) { setText("error",text); $("error").hidden = !text; }
  function notice(text) { setText("message",text); }
  function state(text, visual="active") { setText("connection-status",text); $("connection-status").dataset.state=visual; }
  function canEdit() { return phase === "open" && current !== null; }
  function syncControls() {
    const editing = canEdit(), cap = current?.max_actions ?? 0;
    $("order-fields").disabled = !editing || queue.length >= cap;
    $("cancel-fields").disabled = !editing || queue.length >= cap || ownOrders.size === 0;
    $("submit-decision").disabled = !editing || queue.length===0;
    $("hold").disabled = !editing || queue.length!==0;
    $("retry").hidden = retryOperation===null;
    $("connect-button").disabled = phase!=="idle";
    $("token").disabled = phase!=="idle";
  }
  function fail(message, retry) {
    phase = "uncertain"; retryOperation = retry ?? null;
    showError(message); state("请求异常","error"); syncControls(); renderQueue();
  }
  async function request(path, method="GET", body, extra={}) {
    const controller=new AbortController();
    const timeout=setTimeout(()=>controller.abort(),4000);
    const options={signal:controller.signal,method,headers:{Authorization:"Bearer "+token,...extra},cache:"no-store",credentials:"omit",redirect:"error",referrerPolicy:"no-referrer"};
    if(body!==undefined){options.headers["Content-Type"]="application/json";options.body=body;}
    try {
      const response=await fetch(path,options);
      if(response.status===204) return {status:204,data:null};
      let data=null;
      try { data=await response.json(); } catch { /* malformed success is never accepted */ }
      return {status:response.status,data};
    } finally { clearTimeout(timeout); }
  }
  function responseError(result) { return `HTTP ${result.status}${typeof result.data?.detail==="string" ? " · "+result.data.detail : ""}`; }
  async function ready() {
    phase="connecting"; retryOperation=null; syncControls(); state("连接中"); showError("");
    try {
      const result=await request("/ready","POST",undefined,{"X-MarketWorld-Terminal-Ack":"v1"});
      if(result.status!==200 || result.data?.status!=="ready" || result.data?.terminal_ack!=="v1") {
        if(result.status===401){token="";phase="idle";$("token").value="";showError("参赛会话令牌无效，请重新输入。");state("未连接","error");syncControls();return;}
        fail("会话未确认终局协议 v1："+responseError(result),ready);return;
      }
      $("token").value="";$("connect-form").hidden=true;
      $("workspace").hidden=false;state("已连接");phase="waiting";notice("正在等待服务器开放决策窗口。");syncControls();
      void poll();
    } catch { fail("连接结果未知。可以重试完全相同的就绪请求；请不要刷新页面。",ready); }
  }
  $("connect-form").addEventListener("submit",event=>{
    event.preventDefault();if(phase!=="idle")return;
    const value=$("token").value.trim();
    if(!/^[\x21-\x7e]{32,128}$/.test(value)){showError("请输入有效的 ASCII 参赛令牌。");return;}
    token=value;$("token").value=""; $("workspace").hidden=false;void ready();
  });
  async function poll() {
    if(activePoll||phase!=="waiting")return;
    activePoll=true;
    try {
      while(phase==="waiting"){
        const result=await request("/window");
        if(result.status===204){await new Promise(resolve=>setTimeout(resolve,100));continue;}
        if(result.status!==200||!result.data){fail("读取决策窗口失败："+responseError(result), resumePoll);return;}
        const data=result.data;
        if(data.terminal==="completed"){
          if(!Number.isSafeInteger(data.completed_rounds)||data.completed_rounds<1 || lastAcceptedRound<1 || data.completed_rounds!==lastRound || data.completed_rounds!==lastAcceptedRound){
            fail("终局轮数与本页最后观察轮次不一致，无法确认；请联系操作员。",null);return;
          }
          await acknowledge(data.completed_rounds);return;
        }
        if(!Number.isSafeInteger(data.round)||!Number.isSafeInteger(data.observation?.market_revision)||typeof data.protocol!=="string"||!Number.isSafeInteger(data.max_actions)||data.max_actions<0||!Array.isArray(data.observation?.instruments)){
          fail("服务器窗口格式无法识别，交易已锁定。",resumePoll);return;
        }
        if(data.round<=lastRound){
          fail("服务器返回重复或过期轮次，交易已锁定；请检查会话状态。",resumePoll);return;
        }
        if(data.round!==lastRound+1){
          fail("未收到完整连续轮次（首轮必须为第 1 轮），拒绝自动跳轮或补发历史指令。刷新后的中途恢复暂不支持，请联系操作员。",null);return;
        }
        current=data;lastRound=data.round;queue=[];frozen=null;phase="open";
        absorb(data);render();state("等待本轮决策");notice(`第 ${data.round} 轮已开放。请提交指令，或明确选择本轮观望。`);
        showError("");syncControls();
        return;
      }
    } catch { fail("读取决策窗口中断。可以重试读取，不会自动下单。",resumePoll); }
    finally { activePoll=false; }
  }
  function resumePoll(){phase="waiting";retryOperation=null;showError("");syncControls();void poll();}
  async function acknowledge(rounds) {
    phase="terminal";retryOperation=null;syncControls();state("终局确认中");notice(`服务器报告完成 ${rounds} 轮，发送协商的终局确认。`);
    try{
      const result=await request("/terminal-ack?completed_rounds="+String(rounds),"POST");
      if(result.status!==200||result.data?.status!=="acknowledged"){fail("终局确认未获服务器确认："+responseError(result),()=>acknowledge(rounds));return;}
      phase="complete";token="";state("会话已完成","complete");
      notice(`终局确认成功：服务器报告完成 ${rounds} 轮，本页已确认该准确轮数。最终成交与评分以操作员独立报告为准。`);
      showError("");syncControls();
    }catch{fail("终局确认结果未知；可重试同一准确轮数。连接关闭不代表确认成功。",()=>acknowledge(rounds));}
  }
  $("retry").addEventListener("click",()=>{const operation=retryOperation;if(!operation)return;retryOperation=null;syncControls();void operation();});
  function absorb(d) {
    for(const profile of d.public_company_profiles??[])profiles.set(profile.symbol,profile);
    for(const row of d.public_reference_history??[])references.set(row.day,map(row.reference_ticks));
    for(const bar of d.public_traded_history??[])traded.set(`${bar.symbol}:${bar.day}`,bar);
    if(d.public_traded_history_basis)referenceBasis=d.public_traded_history_basis.continuous_with_formal_exchange?"成交历史与正式市场连续":"成交历史为独立预历史";
    const w=d.world;
    if(w){
      references.set(w.day,map(w.reference_ticks));
      for(const row of w.disclosures??[]){
        disclosures.set(`${row.symbol}:${row.effective_day}:${row.published_day}`,row);
      }
      for(const event of w.news??[]){
        const key=String(event.event_id);
        const old=news.get(key);
        news.set(key,{...event,receivedDay:old?.receivedDay??w.day,receivedRound:old?.receivedRound??d.round});
      }
    }
    for(const f of d.execution_updates?.fills??[])executionFills.set(`${f.sequence}:${f.trade_index}`,f);
    if(d.execution_updates?.has_more)incompleteFills=true;
    for(const r of d.previous_receipts??[]){
      receipts.set(r.action_id,r);
      if(r.cancelled_order_id && r.accepted) {
        const info=ownOrders.get(r.cancelled_order_id);
        if(info)info.cancelled=true;
      }
    }
    rules=d.trading_rules??rules;
  }
  function fillTable(id, rows, count) {
    const tbody=$(id);tbody.replaceChildren();
    if(!rows.length){const tr=node("tr"),td=node("td","暂无数据","empty");td.colSpan=count;tr.append(td);tbody.append(tr);return;}
    for(const row of rows)tbody.append(row);
  }
  function trWith(values,styles=[]) {
    const tr=node("tr");
    values.forEach((v,i)=>{const td=node(i===0?"th":"td",v,styles[i]);if(i===0)td.scope="row";tr.append(td);});
    return tr;
  }
  function instrument(id=$("symbol").value){return current?.observation?.instruments.find(q=>q.instrument_id===id);}
  function replaceOptions(el, values, preferred) {
    const old=preferred??el.value;
    el.replaceChildren(...values.map(([v,label])=>{const option=node("option",label);option.value=v;return option;}));
    if(values.some(([v])=>v===old))el.value=old;
  }
  function render() {
    const d=current,o=d.observation,w=d.world;
    setText("round",d.round);setText("day",w?`${w.day} / ${w.window}`:"—");setText("revision",o.market_revision);
    setText("budget",Number.isFinite(d.timing?.decision_budget_seconds)?`${d.timing.decision_budget_seconds} 秒`:"未公布");
    setText("mode",`Tick ${o.current_tick} · ${d.timing?.mode??"未公布节奏"} · 时限非倒计时`);
    replaceOptions($("symbol"),o.instruments.map(q=>[q.instrument_id,q.instrument_id+(profiles.get(q.instrument_id)?.industry?" · "+industryLabel(profiles.get(q.instrument_id).industry):"")]));
    replaceOptions($("industry-filter"),[["","全部"],...Array.from(new Set(Array.from(profiles.values(),p=>p.industry))).filter(Boolean).map(x=>[x,industryLabel(x)])]);
    const orders=Array.from(ownOrders.values()).filter(x=>!x.cancelled);
    replaceOptions($("cancel-id"),[["",orders.length?"请选择本人订单":"暂无已提交订单"],...orders.map(x=>[x.order_id,`${x.instrument_id} ${sideLabel(x.side)} ${x.order_id.slice(0,12)}…`])]);
    setText("fee",Number.isFinite(rules.fee_bps)?`费率 ${rules.fee_bps} bps`:"费率未公布");
    renderAccount();renderQuotes();renderResearch();renderNews();renderExecutions();renderQueue();renderTicket(true);
  }
  function renderAccount(){
    const a=current.observation.account;
    setText("cash",num(a?.cash_minor));setText("available",num(a?.available_cash_minor));setText("reserved",num(a?.reserved_cash_minor));
    const positions=(a?.positions??[]).filter(p=>p.quantity!==0||p.reserved_quantity!==0);
    let total=0n,complete=true;
    for(const p of positions){
      const q=instrument(p.instrument_id);
      if(!Number.isSafeInteger(q?.last_price_ticks)||q.last_trade_tick==null||!Number.isSafeInteger(p.quantity)||p.quantity<0){complete=false;continue;}
      total+=BigInt(q.last_price_ticks)*BigInt(p.quantity);
    }
    setText("value",complete?total.toLocaleString("zh-CN"):"缺少成交价");
    setText("equity",complete&&Number.isSafeInteger(a?.cash_minor)?(total+BigInt(a.cash_minor)).toLocaleString("zh-CN"):"—");
    fillTable("holdings-body",positions.map(p=>trWith([p.instrument_id,num(p.quantity),num(p.available_quantity),num(p.reserved_quantity)])),4);
  }
  function renderQuotes(){
    const ref=map(current?.world?.reference_ticks), selector=$("industry-filter").value,selected=$("symbol").value;
    const rows=[];
    for(const q of current.observation.instruments){
      const p=profiles.get(q.instrument_id);
      if(selector&&p?.industry!==selector)continue;
      const bid=q.best_bid,ask=q.best_ask,reference=ref.get(q.instrument_id),mid=bid&&ask?(bid[0]+ask[0])/2:null;
      const deviation=mid!==null&&reference>0?mid/reference-1:null;
      const tr=trWith(["",industryLabel(p?.industry),bid?`${num(bid[0])} / ${num(bid[1])}`:"—",ask?`${num(ask[0])} / ${num(ask[1])}`:"—",q.last_trade_tick==null?"—":num(q.last_price_ticks),num(reference),pct(deviation),q.trading_halted?"停牌":bid&&ask?"交易中":"缺报价"],["","","bid","ask","", "",deviation<0?"negative":deviation>0?"positive":"","warning-text"]);
      const pick=node("button",q.instrument_id);pick.type="button";pick.setAttribute("aria-pressed",String(q.instrument_id===selected));pick.setAttribute("aria-label",`查看 ${q.instrument_id} 并选入委托单`);
      pick.addEventListener("click",()=>{$("symbol").value=q.instrument_id;renderQuotes();renderResearch();renderTicket(true); $("symbol").focus();});
      tr.firstElementChild.append(pick);if(q.instrument_id===selected)tr.classList.add("selected");rows.push(tr);
    }
    fillTable("quotes-body",rows,8);
  }
  function renderResearch(){
    const symbol=$("symbol").value,q=instrument(symbol),profile=profiles.get(symbol);
    setText("research-symbol",symbol||"—");
    $("company-meta").replaceChildren(...[`行业：${industryLabel(profile?.industry)}`,`发行股数：${num(profile?.shares)}`,`最新成交时点：${num(q?.last_trade_tick)}`, `累计成交量：${num(q?.cumulative_volume)}`,`累计成交额：${num(q?.cumulative_turnover_minor)}`,`历史口径：${referenceBasis||"未公布"}`].map(s=>node("span",s)));
    const ds=Array.from(disclosures.values()).filter(x=>x.symbol===symbol).sort((a,b)=>b.published_day-a.published_day||b.effective_day-a.effective_day);
    fillTable("disclosure-body",ds.map(x=>trWith([num(x.published_day),num(x.effective_day),num(x.book_equity_minor),num(x.revenue_minor),num(x.income_minor)])),5);
    const days=Array.from(references.keys()).sort((a,b)=>a-b);
    const values=days.map(day=>({day,ref:references.get(day)?.get(symbol),bar:traded.get(`${symbol}:${day}`)}));
    fillTable("history-body",values.slice(-30).reverse().map(x=>trWith([num(x.day),num(x.ref),num(x.bar?.close_ticks),num(x.bar?.volume)])),4);
    renderChart(values);
  }
  function svgEl(name,attrs,text){const e=document.createElementNS("http://www.w3.org/2000/svg",name);for(const[k,v] of Object.entries(attrs))e.setAttribute(k,String(v));if(text!=null)e.textContent=String(text);return e;}
  function renderChart(values){
    const svg=$("history-chart");svg.replaceChildren();
    const valid=values.flatMap(x=>[x.ref,x.bar?.close_ticks]).filter(Number.isFinite);
    if(!valid.length){svg.append(svgEl("text",{x:25,y:85},"暂无历史数据"));setText("history-caption","未收到此证券历史。");return;}
    const min=Math.min(...valid),max=Math.max(...valid),span=max-min||1,first=values[0].day,last=values.at(-1).day;
    const x=day=>52+(day-first)/(last-first||1)*550,y=v=>132-(v-min)/span*99;
    for(let i=0;i<=3;i++){const val=min+span*i/3,yy=y(val);svg.append(svgEl("line",{class:"grid",x1:52,x2:602,y1:yy,y2:yy}),svgEl("text",{x:4,y:yy+3},num(Math.round(val))));}
    function series(key,style){
      let d="",connected=false;
      for(const row of values){const v=key(row);if(!Number.isFinite(v)){connected=false;continue;}d+=`${connected?"L":"M"}${x(row.day)} ${y(v)} `;connected=true;if(style==="traded")svg.append(svgEl("circle",{class:"dot",cx:x(row.day),cy:y(v),r:1.5}));}
      svg.append(svgEl("path",{class:style,d}));
    }
    series(v=>v.ref,"ref");series(v=>v.bar?.close_ticks,"traded");
    svg.append(svgEl("text",{x:52,y:149},`D${first}`),svgEl("text",{x:602,y:149,"text-anchor":"end"},`D${last}`),svgEl("text",{x:52,y:18,class:"legend-ref"},"— 参考估值"),svgEl("text",{x:148,y:18,class:"legend-traded"},"— 成交收盘（缺失不连线）"));
    const refs=values.filter(x=>Number.isFinite(x.ref)),bars=values.filter(x=>Number.isFinite(x.bar?.close_ticks));
    setText("history-caption",`已收到 ${refs.length} 个参考日、${bars.length} 个有成交收盘数据的日。参考价并非可成交价；正式市场的窗口参考观测不会被当作成交收盘。`);
  }
  function renderNews(){
    const w=current.world,env=[];
    if(w){env.push(`宏观需求（bps）：${num(w.macro_demand_bps)}`);for(const [k,v] of map(w.index_levels))env.push(`${industryLabel(k)}指数：${num(v)}`);}
    for(const [k,v] of map(current.public_sentiment_bps))if(v!==0)env.push(`${industryLabel(k)}情绪（bps）：${num(v)}`);
    $("market-env").replaceChildren(...env.map(s=>node("span",s)));
    const sorted=Array.from(news.values()).sort((a,b)=>b.receivedRound-a.receivedRound);
    $("news-list").replaceChildren(...(sorted.length?sorted.map(n=>{
      const box=node("article",null,"news-item");
      box.append(node("span",n.unverified?"未核实":"公开消息","tag"),node("strong",n.headline??n.event_id),node("p",`首次收到：D${n.receivedDay} / 第 ${n.receivedRound} 轮 · 信号（bps）：${num(n.signal_bps)}${n.industry?" · 行业："+industryLabel(n.industry):""}${n.corrects_event_id?" · 更正 "+n.corrects_event_id:""}`));return box;
    }):[node("p","暂未收到公开消息。","empty")]));
  }
  function renderExecutions(){
    const fs=Array.from(executionFills.values()).reverse();
    fillTable("fills-body",fs.map(f=>trWith([num(f.executed_at),f.instrument_id,sideLabel(f.side),num(f.price_ticks),num(f.quantity),f.order_id])),6);
    const rs=Array.from(receipts.values()).reverse();
    fillTable("receipts-body",rs.map(r=>trWith([num(r.accepted_tick),r.action_id,r.action_type==="submit_order"?"新委托":r.action_type==="cancel_order"?"撤单":r.action_type,r.accepted?"接受":"拒绝",r.error_message??r.error_code??(r.cancelled_order_id?"已撤 "+r.cancelled_order_id:"—")],["","","",r.accepted?"":"warning-text",""])),5);
    setText("fills-warning",incompleteFills?"已出现分页剩余成交；本页仅累计服务器随窗口发送的成交，不保证完整。":`已收到 ${fs.length} 条成交更新。`);
  }
  function side(){return document.querySelector('input[name="side"]:checked')?.value??"buy";}
  function renderTicket(resetPrice=false){
    const q=instrument(),s=side(),quote=s==="buy"?q?.best_ask:q?.best_bid;
    setText("bid-price",q?.best_bid?`${num(q.best_bid[0])} / ${num(q.best_bid[1])}`:"—");
    setText("ask-price",q?.best_ask?`${num(q.best_ask[0])} / ${num(q.best_ask[1])}`:"—");
    $("bid-price").disabled=!canEdit()||!q?.best_bid;$("ask-price").disabled=!canEdit()||!q?.best_ask;
    const lot=rules.lot_sizes?.[q?.instrument_id]??1;
    $("qty").min=String(lot);$("qty").step=String(lot);
    if(resetPrice){$("price").value=quote?.[0]??"";$("qty").value=String(lot);}
    const available=current?.observation.account?.positions?.find(p=>p.instrument_id===q?.instrument_id)?.available_quantity;
    setText("lot-hint",`最小交易单位：${num(lot)} 股 · 账户可卖：${num(available)} 股`);
    estimate();
  }
  function estimate(){
    const q=instrument(),p=Number($("price").value),n=Number($("qty").value),s=side();
    const valid=Number.isSafeInteger(p)&&p>0&&Number.isSafeInteger(n)&&n>0,quote=s==="buy"?q?.best_ask:q?.best_bid;
    const a=current?.observation.account;
    const fee=rules.fee_bps;
    let value=null,estimateFee=null;
    if(valid){value=BigInt(p)*BigInt(n);if(Number.isSafeInteger(fee)&&fee>=0)estimateFee=(value*BigInt(fee)+9999n)/10000n;}
    setText("notional",value===null?"—":value.toLocaleString("zh-CN"));
    setText("fee-est",estimateFee===null?"—":estimateFee.toLocaleString("zh-CN"));
    setText("depth-est",quote?num(quote[1]):"—");
    const warnings=[];
    if(q?.trading_halted)warnings.push("当前停牌。");
    if(valid&&quote&&n>quote[1])warnings.push("超过最优档数量，可能部分成交。");
    const position=a?.positions?.find(x=>x.instrument_id===q?.instrument_id);
    if(valid&&s==="sell"&&Number.isSafeInteger(position?.available_quantity)&&n>position.available_quantity)warnings.push("超出当前可卖数量。");
    if(s==="buy"&&value!==null&&Number.isSafeInteger(a?.available_cash_minor)&&value+(estimateFee??0n)>BigInt(a.available_cash_minor))warnings.push("可能超出可用现金。");
    warnings.push("金额为整数最小货币单位，手续费按上取整估算；未计其他待提交指令，成交以服务器为准。");
    setText("estimate-warning",warnings.join(" "));
  }
  $("industry-filter").addEventListener("change",renderQuotes);
  $("symbol").addEventListener("change",()=>{renderQuotes();renderResearch();renderTicket(true);});
  document.querySelectorAll('input[name="side"]').forEach(x=>x.addEventListener("change",()=>renderTicket(true)));
  ["price","qty"].forEach(id=>$(id).addEventListener("input",estimate));
  ["bid","ask"].forEach(key=>$(key+"-price").addEventListener("click",()=>{const quote=instrument()?.["best_"+key];if(canEdit()&&quote){$("price").value=quote[0];estimate();}}));
  function renderQueue(){
    const cap=current?.max_actions??"—";setText("queue-count",`${queue.length} / ${cap}`);
    $("queue-empty").hidden=queue.length>0;
    $("queue-list").replaceChildren(...queue.map((a,i)=>{
      const li=node("li");
      const text=a.kind==="submit"?`${sideLabel(a.side)} ${a.instrument_id} · ${num(a.quantity)} 股 @ ${num(a.price_ticks)} tick`:`撤单 ${a.order_id.slice(0,16)}…`;
      li.append(node("span",text));
      const button=node("button","移除");button.type="button";button.disabled=!canEdit();button.setAttribute("aria-label",`移除第 ${i+1} 条指令：${text}`);
      button.addEventListener("click",()=>{if(canEdit()){queue.splice(i,1);renderQueue();syncControls();}});li.append(button);return li;
    }));
  }
  $("order-form").addEventListener("submit",e=>{
    e.preventDefault();if(!canEdit()||queue.length>=current.max_actions)return;
    const q=instrument(),price=Number($("price").value),quantity=Number($("qty").value),lot=rules.lot_sizes?.[q?.instrument_id]??1;
    if(!q||q.trading_halted||!Number.isSafeInteger(price)||price<1||price>2147483647||!Number.isSafeInteger(quantity)||quantity<1||quantity>2147483647||quantity%lot!==0){showError("请核对证券状态、整数限价与最小交易单位。");return;}
    if(!globalThis.crypto?.randomUUID){showError("当前浏览器不支持安全 UUID 生成，请使用现代本地浏览器。");return;}
    queue.push({kind:"submit",order_id:crypto.randomUUID(),instrument_id:q.instrument_id,side:side(),price_ticks:price,quantity});
    showError("");renderQueue();syncControls();
  });
  $("cancel-form").addEventListener("submit",e=>{
    e.preventDefault();if(!canEdit()||queue.length>=current.max_actions)return;
    const id=$("cancel-id").value;
    if(!id||!ownOrders.has(id)||queue.some(a=>a.kind==="cancel"&&a.order_id===id)){showError("请选择本人已提交且未重复列入撤单的订单。");return;}
    queue.push({kind:"cancel",order_id:id});showError("");renderQueue();syncControls();
  });
  function freezeDecision(hold){
    if(!canEdit()|| (hold?queue.length!==0:queue.length===0))return;
    frozen=JSON.stringify({protocol:current.protocol,round:current.round,observed_revision:current.observation.market_revision,actions:queue});
    void sendDecision();
  }
  $("submit-decision").addEventListener("click",()=>freezeDecision(false));
  $("hold").addEventListener("click",()=>freezeDecision(true));
  async function sendDecision(){
    if(!frozen)return;
    phase="submitting";retryOperation=null;syncControls();renderQueue();state("提交中");showError("");
    try{
      const result=await request("/decision","POST",frozen);
      if(result.status===202&&["received","already_received"].includes(result.data?.status)){
        const sent=JSON.parse(frozen);
        lastAcceptedRound=sent.round;
        for(const action of sent.actions)if(action.kind==="submit")ownOrders.set(action.order_id,{...action});
        phase="waiting";retryOperation=null;syncControls();state("等待下一轮");
        notice(`第 ${sent.round} 轮${sent.actions.length?"的 "+sent.actions.length+" 条指令":"观望指令"}已被服务器接收（HTTP 202）。成交尚未确认，等待下一轮或终局。`);
        void poll();return;
      }
      if(result.status===409){
        phase="conflict";retryOperation=null;syncControls();state("本轮冲突","error");
        showError("服务器拒绝了本轮请求："+responseError(result)+"。已冻结相同决策，不会更改、重发不同指令或跳轮。请联系操作员。");return;
      }
      if(result.status===410){fail("会话已经关闭："+responseError(result),null);return;}
      fail("指令未取得可靠传输确认："+responseError(result)+"；只能重试冻结后的完全相同指令。",sendDecision);
    }catch{fail("指令传输结果未知。可以重试同一轮、同一版本、同一 UUID 及同一完整内容；不可修改指令或跳轮。",sendDecision);}
  }
  syncControls();
})();
