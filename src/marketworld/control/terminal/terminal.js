"use strict";

(() => {
  const $ = id => document.getElementById(id);
  const text = (id, value) => { $(id).textContent = value ?? "—"; };
  const node = (tag, value, className) => {
    const n = document.createElement(tag);
    if (value !== undefined && value !== null) n.textContent = String(value);
    if (className) n.className = className;
    return n;
  };
  const names = {
    queued:"排队",running:"运行中",paused:"暂停",interrupted:"中断",completed:"已完成",
    failed:"失败",cancelled:"已取消",normal:"常态市场",speculation:"投机情绪",
    supply_crisis:"供应危机",information_noise:"信息噪声",transition:"产业转型",
    phase4:"12 公司 / 50 背景",standard:"20 公司 / 100 背景",pressure:"50 公司 / 500 背景",
    extreme:"100 公司 / 1000 背景","fast-forward":"快速执行","paced-standard":"标准定时",
    "paced-accelerated":"加速定时","paced-intraday":"日内 5 秒行情",budgeted:"单次决策预算",
    "continuous-v1":"连续成交历史","traded-v1":"独立成交历史（重置）",reference:"参考估值",
    "economic-world-v1":"经济世界 v1","economic-network-accounting-v2":"供应网络会计 v2",
    cash:"现金基准",http:"外部 HTTP Agent",initializing:"初始化",history:"历史交易",
    preparing:"准备",waiting_for_entrant:"等待 Agent",market:"正式交易",finalizing:"结算",
    sealing:"证据封存",compacting:"压缩",verifying:"独立验证",awaiting_terminal_ack:"等待终态确认",
    report_written:"报告已写入",scored:"已评分",unscored:"未评分",missing:"缺失",
    pending:"待执行",publishing:"发布中",reported_scored:"报告已评分",
    reported_unscored:"报告未评分",reported_failed:"报告失败",
    invalid_evidence:"证据无效","buy-hold":"买入持有","equal-weight":"等权重",
    random:"随机",momentum:"趋势", "mean-reversion":"均值回归",fundamental:"基本面",
    total_return:"账面总收益",maximum_drawdown:"最大回撤",period_volatility:"周期波动率",
    downside_deviation:"下行偏差",positive_period_ratio:"正收益周期占比",
    full_liquidation_return:"全额即时清算收益",marked_inventory_executable_fraction:"账面持仓可执行比例",
  };
  const label = value => names[value] ?? (typeof value === "string" ? value : "—");
  const terminal = state => ["completed","failed","cancelled"].includes(state);
  const active = state => ["queued","running","paused","interrupted"].includes(state);
  const num = value => Number.isFinite(value) ? value.toLocaleString("zh-CN",{maximumFractionDigits:2}) : "—";
  const pct = value => Number.isFinite(value) ? (value*100).toFixed(2)+"%" : "—";
  const mib = value => Number.isFinite(value) ? (value/1048576).toFixed(2)+" MiB" : "—";
  const seconds = value => Number.isFinite(value) ? value.toFixed(2)+" s" : "—";
  const date = value => value ? new Date(value).toLocaleString("zh-CN",{hour12:false}) : "—";
  const short = value => typeof value === "string" ? value.slice(0,12) : "—";
  const stateTone = state => state === "completed" || state === "running" ? "good" :
    state === "failed" ? "bad" : ["queued","interrupted","paused","cancelled"].includes(state) ? "warn" : "neutral";
  function tag(id, caption, tone = "neutral") {
    const t = $(id); t.className = "tag "+tone; t.textContent = caption;
  }
  const row = values => {
    const tr = node("tr");
    values.forEach(value => tr.append(node("td",value ?? "—")));
    return tr;
  };
  function emptyTable(id, columns, message) {
    const tr=node("tr"), td=node("td",message);
    td.colSpan=columns;tr.append(td);$(id).replaceChildren(tr);
  }
  let token = null, runs = [], selected = null, current = null, tab = "runs";
  let lifetime = new AbortController(), selection = new AbortController(), seriesRequest = new AbortController();
  let epoch=0, pollTimer=null, pollBusy=false, sessionInfo=null, evaluation=null, cancelTarget=null;
  let matrixSelected=new Set(), matrixResult=null, matrixBusy=false, pendingCreate=null;
  let chartRows=[], seriesCursor=0, seriesKey="", seriesBusy=false, latestQuotes=0, lastResourceRead=0;
  class RequestError extends Error {
    constructor(status){super("HTTP "+status);this.status=status;}
  }
  function status(message, healthy=Boolean(token)) {
    text("status-text",message);$("status-led").classList.toggle("online",healthy);
  }
  function errorText(err, context) {
    if(err?.name==="AbortError") return "";
    if(err?.status===401)return "认证失败或会话已失效，请重新连接。";
    if(err?.status===409)return context+"：当前状态或证据不允许该操作。";
    if(err?.status===400||err?.status===422)return context+"：参数、状态或留存证据不符合要求。";
    if(err?.status===404)return context+"：所需数据或接口不存在。";
    return context+"：连接失败或服务不可用。";
  }
  async function api(path,{method="GET",body,signal=lifetime.signal,credential=token,timeout=30000}={}) {
    if(!credential)throw new RequestError(401);
    const headers={Authorization:"Bearer "+credential};
    if(body!==undefined)headers["Content-Type"]="application/json";
    // Relative same-origin control API; no token in URLs, logs or persistent state.
    const response=await fetch(path,{method,headers,body:body===undefined?undefined:JSON.stringify(body),
      signal:AbortSignal.any([signal,AbortSignal.timeout(timeout)]),cache:"no-store",credentials:"omit",redirect:"error"});
    if(response.status===401&&credential===token){lock("操作员认证已失效，请重新连接。");}
    if(!response.ok)throw new RequestError(response.status);
    return response.json();
  }
  function path(action=""){return "/control/runs/"+encodeURIComponent(selected)+action;}
  function hideSession(){
    sessionInfo=null;$("session-url").value="";$("session-token").value="";
    $("handoff-detail").hidden=true;
    $("open-participant").removeAttribute("href");$("open-participant").hidden=true;
  }
  function lock(message="已锁定。请重新输入操作员令牌。"){
    token=null;epoch++;lifetime.abort();selection.abort();seriesRequest.abort();
    lifetime=new AbortController();selection=new AbortController();seriesRequest=new AbortController();
    clearTimeout(pollTimer);pollTimer=null;pollBusy=false;
    hideSession();runs=[];selected=null;current=null;evaluation=null;matrixSelected.clear();
    matrixResult=null;pendingCreate=null;seriesBusy=false;matrixBusy=false;
    $("matrix-group-status").hidden=true;$("matrix-group-status").replaceChildren();
    cancelTarget=null;lastResourceRead=0;latestQuotes=0;
    for(const dialog of ["create-dialog","cancel-dialog"])if($(dialog).open)$(dialog).close();
    $("create-submit").disabled=false;$("create-form").reset();
    text("login-message",message);$("operator-token").value="";
    tag("host-indicator","未连接");status(message,false);text("last-sync","—");
    resetRun();renderRuns();renderMatrix();setTab("runs");
    if(!$("login-dialog").open)$("login-dialog").showModal();
    $("operator-token").focus();
  }
  $("login-dialog").addEventListener("cancel",e=>e.preventDefault());
  $("login-form").addEventListener("submit",async e=>{
    e.preventDefault();const input=$("operator-token"), candidate=input.value.trim();
    input.value="";text("login-message","正在认证…");
    const submit=e.submitter;submit.disabled=true;
    try{
      const health=await api("/control/health",{credential:candidate});
      token=candidate;showHealth(health);$("login-dialog").close();text("login-message","");
      status("已连接 · 实验监控");await refresh();
    }catch(err){text("login-message",errorText(err,"无法连接"));input.focus();}
    finally{submit.disabled=false;}
  });
  $("lock-btn").addEventListener("click",()=>lock());
  window.addEventListener("pagehide",()=>{token=null;hideSession();lifetime.abort();selection.abort();seriesRequest.abort();});
  window.addEventListener("pageshow",e=>{if(e.persisted)lock();});
  function showHealth(health) {
    tag("host-indicator",health.scheduler==="running"?"调度运行":health.scheduler==="manual"?"手动模式":"调度"+label(health.scheduler),
      health.scheduler==="running"?"good":health.scheduler==="failed"?"bad":"warn");
  }
  function setTab(which){
    tab=which;
    $("run-workspace").hidden=which!=="runs";$("inspector").hidden=which!=="runs";
    $("matrix-workspace").hidden=which!=="matrix";
    for(const w of ["runs","matrix"]){
      const b=$("nav-"+w);b.classList.toggle("nav-active",which===w);
      if(which===w)b.setAttribute("aria-current","page");else b.removeAttribute("aria-current");
    }
    if(which==="matrix"){hideSession();renderMatrix();}
  }
  $("nav-runs").addEventListener("click",()=>{setTab("runs");refresh();});
  $("nav-matrix").addEventListener("click",()=>setTab("matrix"));
  $("state-filter").addEventListener("change",renderRuns);
  $("refresh-btn").addEventListener("click",()=>refresh());
  function renderRuns(){
    const filter=$("state-filter").value;
    const visible=runs.filter(r=>r.config?.kind==="economic-v1"&&(!filter||r.state===filter));
    text("run-count",visible.length);
    const list=$("run-list");const focused=document.activeElement?.dataset.runId;
    const key=JSON.stringify(visible.map(r=>[r.run_id,r.label,r.state,r.created_at,r.config.settings?.scenario,r.config.settings?.profile,selected===r.run_id,Boolean(token)]));
    if(list.dataset.renderKey===key&&visible.length)return;
    list.dataset.renderKey=key;const scroll=list.scrollTop;
    list.replaceChildren();
    if(!visible.length){list.append(node("p",token?"没有符合条件的经济实验。":"连接后显示已注册实验。","empty-note"));return;}
    for(const r of visible){
      const b=node("button",null,"run-item");b.type="button";b.dataset.runId=r.run_id;b.setAttribute("aria-pressed",String(selected===r.run_id));
      b.append(node("strong",r.label||short(r.run_id)),node("small",label(r.config.settings?.scenario)+" · "+label(r.config.settings?.profile)));
      const bottom=node("span",null,"item-row");
      bottom.append(node("span",label(r.state),"tag "+stateTone(r.state)),node("small",date(r.created_at)));
      b.append(bottom);b.addEventListener("click",()=>{choose(r.run_id);setTab("runs");});list.append(b);
      if(focused===r.run_id)b.focus({preventScroll:true});
    }
    list.scrollTop=scroll;
  }
  function keyValues(id,entries) {
    const dl=$(id);dl.replaceChildren();
    for(const [name,value] of entries)dl.append(node("dt",name),node("dd",value??"—"));
  }
  function showRun(r){
    current=r;const s=r.config?.settings??{};
    text("run-title",r.label||short(r.run_id));text("run-subtitle",r.run_id+"  ·  注册 "+date(r.created_at));
    tag("run-state",label(r.state),stateTone(r.state));
    $("run-meta").replaceChildren();
    for(const [name,value] of [["市场规模",label(s.profile)],["场景",label(s.scenario)],["时间策略",label(s.timing_mode)]]){
      const t=node("span",name+" ");t.append(node("b",value));$("run-meta").append(t);
    }
    keyValues("config-info",[["市场模型",label(s.world_model??"economic-world-v1")],["历史模式",label(s.history_mode)],
      ["参赛方式",label(s.entrant)],["事务组",num(s.background_group_traders)],["压缩",s.range_codec],
      ["信息服务",s.public_information_http===true?"启用":s.public_information_http===false?"禁用":"—"]]);
    $("cancel-btn").disabled=!active(r.state);$("handoff-btn").disabled=!(r.state==="running"&&s.entrant==="http");
    if($("handoff-btn").disabled)hideSession();
    $("evaluate-btn").disabled=r.state!=="completed"||$("evaluate-btn").dataset.busy==="1";
    $("failure-note").hidden=!r.failure_code;text("failure-note",r.failure_code?"失败代码："+r.failure_code:"");
    if(!$("symbol-select").options.length||$("symbol-select").disabled){
      const n={phase4:12,standard:20,pressure:50,extreme:100}[s.profile]??0;
      $("symbol-select").replaceChildren();
      for(let i=1;i<=n;i++){const id="F"+String(i).padStart(2,"0");$("symbol-select").append(node("option",id));}
      $("symbol-select").disabled=n===0;
      $("basis-select").disabled=false;
      $("basis-select").value=s.history_mode==="reference"&&s.timing_mode==="paced-intraday"?"intraday-quotes":"prehistory-traded";
      $("series-refresh").disabled=false;
    }
  }
  function resetRun(){
    current=null;
    text("run-title","未选择实验");text("run-subtitle","选择左侧实验，或创建本地模拟市场。");
    tag("run-state","—");$("run-meta").replaceChildren(node("span","市场规模 —"),node("span","场景 —"),node("span","时间策略 —"));
    $("symbol-select").replaceChildren(node("option","—"));$("symbol-select").disabled=true;
    $("basis-select").disabled=true;$("series-refresh").disabled=true;
    $("cancel-btn").disabled=true;$("handoff-btn").disabled=true;$("evaluate-btn").disabled=true;
    $("evaluate-btn").dataset.busy="";$("failure-note").hidden=true;
    keyValues("config-info",[["市场模型","—"],["历史模式","—"],["参赛方式","—"]]);
    showProgress(null);showResources(null);showQuotes(null);resetSeries();
    $("evaluation-result").className="evaluation-empty";text("evaluation-result","尚未执行独立评估。");
  }
  function choose(id){
    if(id===selected&&current)return;
    selection.abort();selection=new AbortController();seriesRequest.abort();seriesRequest=new AbortController();
    hideSession();selected=id;evaluation=null;latestQuotes=0;lastResourceRead=0;seriesBusy=false;
    resetRun();const r=runs.find(v=>v.run_id===id);if(r)showRun(r);
    renderRuns();refresh();
  }
  function showProgress(p){
    tag("progress-phase",label(p?.phase),p?.stale?"warn":"neutral");
    text("progress-note",!p||p.sample_seq==null?"尚无已提交窗口样本。":p.stale?"上次样本已过期；显示留存计数。":"工作进程提交后采样；不代表独立评分完成。");
    for(const [id,count,total] of [["history",p?.history_completed,p?.history_planned],["market",p?.market_completed,p?.market_planned],["decision",p?.decisions_completed,p?.decisions_planned]]){
      const valid=Number.isInteger(count)&&Number.isInteger(total)&&total>=0&&count>=0&&count<=total;
      text(id+"-progress",valid?count+" / "+total:"—");
      const meter=$(id+"-meter");meter.hidden=!(valid&&total>0);
      if(!meter.hidden){meter.max=total;meter.value=count;}
      else meter.removeAttribute("value");
    }
    text("sample-time",Number.isFinite(p?.elapsed_ms)?"执行时间 "+seconds(p.elapsed_ms/1000)+" · 样本 "+num(p.sample_seq):"—");
  }
  function showResources(r){
    text("rss-value",mib(r?.current?.rss_bytes));text("cpu-value",seconds(r?.current?.cpu_seconds??r?.last_recorded?.cpu_seconds));
    text("disk-value",mib(r?.workspace_bytes));text("peak-rss",mib(r?.last_recorded?.peak_rss_bytes));text("peak-disk",mib(r?.last_recorded?.peak_workspace_bytes));
  }
  function showQuotes(snapshot){
    if(!snapshot){
      text("quotes-clock","—");emptyTable("quotes-body",6,"暂无实际行情快照");return;
    }
    text("quotes-clock","窗口 "+snapshot.market_window+" / 720 · Tick "+snapshot.logical_tick);
    const body=$("quotes-body");body.replaceChildren();
    const quoteLevel=level=>Array.isArray(level)?num(level[0])+" / "+num(level[1]):"—";
    for(const q of snapshot.quotes){
      const tr=row(["",q.last_trade_tick===null?"—":num(q.last_price_ticks),quoteLevel(q.best_bid),quoteLevel(q.best_ask),num(q.cumulative_volume),q.trading_halted?"停牌":"正常"]);
      const b=node("button",q.instrument_id,"symbol-link");b.type="button";b.addEventListener("click",()=>{$("symbol-select").value=q.instrument_id;resetSeries();loadSeries(true);});
      tr.firstElementChild.append(b);body.append(tr);
    }
  }
  function resetSeries(){
    seriesRequest.abort();seriesRequest=new AbortController();seriesBusy=false;
    chartRows=[];seriesCursor=0;seriesKey="";
    text("series-value","—");tag("series-verify","未读取");text("series-caption","等待实际市场数据");
    text("series-count","0 条");emptyTable("series-body",6,"暂无数据");drawChart();
  }
  $("basis-select").addEventListener("change",()=>{resetSeries();loadSeries(true);});
  $("symbol-select").addEventListener("change",()=>{resetSeries();loadSeries(true);});
  $("series-refresh").addEventListener("click",()=>{resetSeries();loadSeries(true);});
  async function loadSeries(force=false){
    if(!token||!selected||!current||seriesBusy||$("symbol-select").disabled)return;
    const symbol=$("symbol-select").value,basis=$("basis-select").value;
    const key=selected+"/"+symbol+"/"+basis;
    if(!force&&seriesKey===key&&basis==="prehistory-traded"&&seriesCursor===120)return;
    if(!force&&seriesKey===key&&basis==="intraday-quotes"&&latestQuotes<=seriesCursor)return;
    if(seriesKey!==key){resetSeries();seriesKey=key;}
    const ctrl=seriesRequest;seriesBusy=true;
    try{
      let result;
      for(let page=0;page<6;page++){
        result=await api(path("/economic-series")+"?"+new URLSearchParams({symbol,basis,after:String(seriesCursor),limit:"128"}),{signal:ctrl.signal});
        if(ctrl.signal.aborted||seriesKey!==key)return;
        if(result.status!=="available")break;
        chartRows.push(...(basis==="prehistory-traded"?result.bars:result.quotes));
        if(result.next_cursor<=seriesCursor)break;
        seriesCursor=result.next_cursor;
        if(!result.has_more)break;
      }
      if(!result)return;
      tag("series-verify",result.verification==="report-digest-matched"?"报告摘要吻合":"未独立认证",result.verification==="report-digest-matched"?"good":"neutral");
      text("series-caption",result.status==="unsupported"?"此运行模式未提供该序列":result.status==="not-ready"?"等待实际数据":chartRows.length+" / "+result.planned_points+" 点");
      text("series-label",symbol+"  ·  "+(basis==="prehistory-traded"?"真实成交 OHLC / ticks":"公开最近成交快照 / ticks"));
      text("chart-caption",basis==="prehistory-traded"?(result.history_mode==="traded-v1"?"前序交易独立运行，正式市场重置。":"连续交易历史；无成交日保留空缺。"):"每个行情窗口的公开快照（参赛下单前）。非 K 线；无最近成交不绘制。");
      renderSeries(basis);
    }catch(err){if(!ctrl.signal.aborted){text("series-caption",errorText(err,"行情读取"));tag("series-verify","读取失败","bad");}}
    finally{if(seriesRequest===ctrl)seriesBusy=false;}
  }
  function renderSeries(basis){
    const history=basis==="prehistory-traded";
    const headers=history?["交易日","开盘","最高","最低","收盘","成交量 / 股"]:["行情窗口","最近成交价","买一","卖一","累计量 / 股","最近成交 Tick"];
    const tr=node("tr");headers.forEach(h=>{const th=node("th",h);th.scope="col";tr.append(th);});
    $("series-head").replaceChildren(tr);
    const body=$("series-body");body.replaceChildren();
    if(!chartRows.length)emptyTable("series-body",6,"暂无数据");
    for(const r of chartRows){
      body.append(history?row([r.day,num(r.open_ticks),num(r.high_ticks),num(r.low_ticks),num(r.close_ticks),num(r.volume)]):
        row([r.market_window,r.quote.last_trade_tick==null?"—":num(r.quote.last_price_ticks),num(r.quote.best_bid?.[0]),num(r.quote.best_ask?.[0]),num(r.quote.cumulative_volume),num(r.quote.last_trade_tick)]));
    }
    const last=chartRows.at(-1);text("series-value",history?num(last?.close_ticks):last?.quote?.last_trade_tick==null?"—":num(last.quote.last_price_ticks));
    text("series-count",chartRows.length+" 条");drawChart();
  }
  function drawChart(){
    const svg=$("chart");svg.replaceChildren();
    const make=(tag,attrs,content)=>{const n=document.createElementNS("http://www.w3.org/2000/svg",tag);Object.entries(attrs).forEach(([k,v])=>n.setAttribute(k,String(v)));if(content!=null)n.textContent=String(content);svg.append(n);return n;};
    const history=$("basis-select").value==="prehistory-traded",W=900,H=310,left=66,right=882,top=24,bottom=270;
    const points=chartRows.map((r,i)=>({x:i,price:history?r.close_ticks:r.quote.last_trade_tick==null?null:r.quote.last_price_ticks,row:r}));
    const prices=history?chartRows.flatMap(r=>[r.low_ticks,r.high_ticks]).filter(Number.isFinite):points.map(p=>p.price).filter(Number.isFinite);
    const count=points.length, steps=5;
    svg.setAttribute("aria-label",count?"实际"+(history?"成交 OHLC":"报价快照")+"序列 "+count+" 点，可查看下方数据表":"暂无实际成交行情");
    let lo=prices.length?Math.min(...prices):0,hi=prices.length?Math.max(...prices):1;
    const pad=Math.max((hi-lo)*.08,1);lo-=pad;hi+=pad;
    const y=value=>bottom-(value-lo)/(hi-lo)*(bottom-top);
    const x=i=>left+(i+.5)/Math.max(count,1)*(right-left);
    for(let i=0;i<=steps;i++){
      const py=top+(bottom-top)*i/steps;
      make("line",{x1:left,y1:py,x2:right,y2:py,class:"chart-grid"});
      if(prices.length)make("text",{x:left-9,y:py+4,class:"chart-axis","text-anchor":"end"},num(hi-(hi-lo)*i/steps));
    }
    for(let i=0;i<=5;i++){
      const px=left+(right-left)*i/5;
      make("line",{x1:px,y1:top,x2:px,y2:bottom,class:"chart-grid"});
      if(count){const idx=Math.min(count-1,Math.round((count-1)*i/5)),r=points[idx].row;
        make("text",{x:px,y:bottom+22,class:"chart-axis","text-anchor":i===0?"start":i===5?"end":"middle"},history?r.day:r.market_window);}
    }
    if(!prices.length){make("text",{x:W/2,y:H/2,class:"chart-empty","text-anchor":"middle"},count?"所选序列没有已成交价格":"暂无已发布行情");return;}
    if(history){
      const width=Math.max(1,Math.min(8,(right-left)/Math.max(count,1)*.65));
      for(const p of points){
        const r=p.row;if(!Number.isFinite(p.price))continue;
        const tone=r.close_ticks>=r.open_ticks?"candle-up":"candle-down",cx=x(p.x);
        make("line",{x1:cx,y1:y(r.low_ticks),x2:cx,y2:y(r.high_ticks),class:tone});
        make("rect",{x:cx-width/2,y:Math.min(y(r.open_ticks),y(r.close_ticks)),width,height:Math.max(1,Math.abs(y(r.open_ticks)-y(r.close_ticks))),class:tone});
      }
    }else{
      let d="",connected=false;
      for(const p of points){
        if(!Number.isFinite(p.price)){connected=false;continue;}
        d+=(connected?" L":" M")+x(p.x)+" "+y(p.price);connected=true;
        if(count<60)make("circle",{cx:x(p.x),cy:y(p.price),r:2,class:"chart-dot"});
      }
      make("path",{d,class:"chart-line"});
    }
  }
  async function refresh(){
    if(!token||pollBusy)return;pollBusy=true;clearTimeout(pollTimer);
    const generation=epoch, life=lifetime;
    try{
      const [health,registered]=await Promise.all([
        api("/control/health",{signal:life.signal}),
        api("/control/runs?limit=1000",{signal:life.signal}),
      ]);
      if(life.signal.aborted)return;
      showHealth(health);runs=registered;renderRuns();renderMatrix();
      if(!selected){
        const first=runs.find(r=>r.config?.kind==="economic-v1");
        if(first)choose(first.run_id);
      }
      if(selected&&tab==="runs"){
        const chosen=selected,ctrl=selection;
        const fromState=current?.state;
        const r=await api(path(),{signal:ctrl.signal});
        if(ctrl.signal.aborted||chosen!==selected)return;
        showRun(r);
        if(fromState!==r.state&&terminal(r.state)){resetSeries();hideSession();lastResourceRead=0;}
        const jobs=[];
        jobs.push(api(path("/economic-progress"),{signal:ctrl.signal}).then(p=>{if(!ctrl.signal.aborted)showProgress(p);})
          .catch(err=>{if(!ctrl.signal.aborted){showProgress(null);text("progress-note",errorText(err,"进度读取"));}}));
        if(Date.now()-lastResourceRead>=10000){
          lastResourceRead=Date.now();
          jobs.push(api(path("/resources"),{signal:ctrl.signal}).then(res=>{if(!ctrl.signal.aborted)showResources(res);})
            .catch(()=>{if(!ctrl.signal.aborted)showResources(null);}));
        }
        if(r.config?.settings?.timing_mode==="paced-intraday"){
          jobs.push(api(path("/economic-market")+"?after_window="+latestQuotes,{signal:ctrl.signal}).then(m=>{
            if(ctrl.signal.aborted)return;
            if(m.snapshot){latestQuotes=m.latest_window;showQuotes(m.snapshot);}
            text("quotes-hint",m.verified_completed_artifact?"报告摘要匹配；此快照不等同于独立语义认证。累计量为运行期累计。":"公开行情快照；累计量包含本次交换的既往交易，非单窗口成交量。");
          }).catch(err=>{if(!ctrl.signal.aborted){text("quotes-hint",errorText(err,"报价读取"));}}));
        }else{text("quotes-hint","此市场节奏未发布正式日内报价快照。");}
        await Promise.all(jobs);
        if(!ctrl.signal.aborted)await loadSeries();
      }
      if(!life.signal.aborted){
        text("last-sync","同步 "+new Date().toLocaleTimeString("zh-CN",{hour12:false}));
        $("status-led").classList.add("online");
      }
    }catch(err){if(!life.signal.aborted&&err.name!=="AbortError"){tag("host-indicator","连接异常","bad");status(errorText(err,"同步控制服务"),false);}}
    finally{
      if(generation===epoch){pollBusy=false;if(token)pollTimer=setTimeout(refresh,document.hidden?15000:5000);}
    }
  }
  $("new-btn").addEventListener("click",()=>{
    if(!token)return;text("create-error",pendingCreate?"上次注册结果不确定；未修改设置时将复用同一请求编号。":"");
    syncForm();$("create-dialog").showModal();
  });
  $("close-create").addEventListener("click",()=>$("create-dialog").close());
  function syncForm(){
    const timing=$("f-timing").value,profile=$("f-profile").value;
    $("f-decision").disabled=timing!=="budgeted";
    if(timing==="budgeted"&&!$("f-decision").value)$("f-decision").value="10";
    $("f-info").disabled=timing==="paced-intraday";
    if(timing==="paced-intraday")$("f-info").checked=true;
    $("f-statements").disabled=!$("f-info").checked;
    if(!$("f-info").checked)$("f-statements").checked=false;
    const days=["pressure","extreme"].includes(profile)?60:30;
    text("create-summary",label(profile)+" · "+days+" 个正式交易日 · "+days*(timing==="paced-intraday"?24:6)+" 行情窗口 / "+days*6+" 决策"+
      (timing==="paced-intraday"&&days===60?" · 日内模式仅支持阶段四及标准规模":""));
  }
  $("create-form").addEventListener("change",syncForm);
  function createPayload(){
    const v=id=>$(id).value,n=id=>Number(v(id));
    const timing=v("f-timing"),profile=v("f-profile");
    if(timing==="paced-intraday"&&!["phase4","standard"].includes(profile))throw new Error("日内模式只支持阶段四和标准规模。");
    if(!Number.isSafeInteger(n("f-seed"))||n("f-seed")<0)throw new Error("请输入可精确表示的非负整数种子（最大 2⁵³−1）。");
    return {label:v("f-label").trim()||null,settings:{
      seed:n("f-seed"),profile,scenario:v("f-scenario"),world_model:v("f-model"),entrant:v("f-entrant"),
      background_group_traders:n("f-group"),maker_depth_multiplier:1,maker_policy:"inventory-v1",liquidity_profile:"notional-v1",
      history_mode:v("f-history"),range_codec:v("f-codec"),timing_mode:timing,
      decision_timeout_seconds:timing==="budgeted"?n("f-decision"):null,
      public_information_http:$("f-info").checked,public_statements_http:$("f-statements").checked,
      max_wall_seconds:v("f-wall")===""?null:n("f-wall"),max_rss_mib:n("f-rss"),max_workspace_mib:n("f-disk"),
      http_ready_timeout_seconds:n("f-ready"),
    }};
  }
  $("create-form").addEventListener("submit",async e=>{
    e.preventDefault();if(!token)return;
    let payload;
    try{payload=createPayload();}catch(err){text("create-error",err.message);return;}
    const serialized=JSON.stringify(payload);
    if(!pendingCreate||pendingCreate.serialized!==serialized)pendingCreate={serialized,id:crypto.randomUUID()};
    const request=pendingCreate,life=lifetime;
    $("create-submit").disabled=true;text("create-error","正在注册…");
    try{
      const created=await api("/control/runs/economic",{method:"POST",body:{...payload,request_id:request.id},signal:life.signal});
      if(life.signal.aborted)return;
      pendingCreate=null;$("create-dialog").close();runs=[created,...runs.filter(r=>r.run_id!==created.run_id)];
      $("state-filter").value="";setTab("runs");choose(created.run_id);status("已注册 · 调度器将自动执行");
    }catch(err){
      if(!life.signal.aborted){text("create-error",errorText(err,"注册实验")+" 未修改设置时重试会使用同一请求编号。");}
    }finally{if(!life.signal.aborted)$("create-submit").disabled=false;}
  });
  $("handoff-btn").addEventListener("click",async ()=>{
    if(!selected||!token)return;const ctrl=selection,id=selected;
    $("handoff-btn").disabled=true;
    try{
      const data=await api(path("/economic-session"),{signal:ctrl.signal});
      if(ctrl.signal.aborted||selected!==id||current?.state!=="running")return;
      const local=new URL(data.url);
      if(local.protocol!=="http:"||local.hostname!=="127.0.0.1"||!local.port||local.username||local.password||local.pathname!=="/"||local.search||local.hash)throw new Error("invalid loopback address");
      sessionInfo=data;$("session-url").value=data.url;$("session-token").value=data.entrant_token;
      $("open-participant").href=new URL("/participant",local).href;$("open-participant").hidden=false;
      $("handoff-detail").hidden=false;status("已显示该实验的临时参赛连接信息");
    }catch(err){if(!ctrl.signal.aborted)status(err.status===400?"参赛会话尚未就绪，请稍后重试。":errorText(err,"参赛接入"));}
    finally{if(!ctrl.signal.aborted)$("handoff-btn").disabled=current?.state!=="running"||current?.config?.settings?.entrant!=="http";}
  });
  $("hide-session").addEventListener("click",hideSession);
  $("copy-session").addEventListener("click",async ()=>{
    if(!sessionInfo)return;
    try{
      await navigator.clipboard.writeText(JSON.stringify({protocol:sessionInfo.protocol,url:sessionInfo.url,entrant_token:sessionInfo.entrant_token}));
      status("已复制临时参赛连接信息 · 请妥善保管剪贴板");
    }catch{status("剪贴板不可用，请手动选中连接地址和参赛凭证。");}
  });
  $("cancel-btn").addEventListener("click",()=>{
    if(!selected||!current||!active(current.state))return;
    cancelTarget=selected;text("cancel-description","将取消 "+(current.label||short(selected))+"。留存已提交证据，但不生成正式成绩。");
    $("cancel-dialog").showModal();
  });
  $("close-cancel").addEventListener("click",()=>$("cancel-dialog").close());
  $("cancel-form").addEventListener("submit",async e=>{
    e.preventDefault();const id=cancelTarget,life=lifetime;
    $("cancel-dialog").close();cancelTarget=null;if(!id||!token)return;
    try{
      const r=await api("/control/runs/"+encodeURIComponent(id)+"/actions",{method:"POST",body:{action:"cancel",request_id:crypto.randomUUID()},signal:life.signal});
      if(life.signal.aborted)return;
      if(selected===id){showRun(r);hideSession();}status("已请求取消实验");refresh();
    }catch(err){if(!life.signal.aborted)status(errorText(err,"取消实验"));}
  });
  function metrics(target,items){
    const div=node("div",null,"metric-strip");
    for(const [name,value,tone] of items){const m=node("div",null,"metric");m.append(node("span",name),node("strong",value,tone));div.append(m);}
    target.append(div);
  }
  function renderEvaluation(result){
    const target=$("evaluation-result");target.className="";target.replaceChildren();
    const independent=result.independent_metrics,l=result.terminal_liquidation;
    target.append(node("p",independent?"独立回放通过 · 正式成绩":"独立回放通过 · 正式指标不可定义","tag "+(independent?"good":"warn")));
    if(independent){
      metrics(target,[["账面总收益",pct(independent.total_return),independent.total_return>=0?"good":"bad"],
        ["最大回撤",pct(independent.maximum_drawdown)],["周期波动率（非年化）",pct(independent.period_volatility)],
        ["下行偏差",pct(independent.downside_deviation)],["正收益周期占比",pct(independent.positive_period_ratio)]]);
      target.append(node("p","正式权益样本 "+num(independent.observation_count)+" · 初始权益 "+num(independent.initial_equity_minor)+" / 期末权益 "+num(independent.final_equity_minor)+"（货币最小单位）","eval-note"));
    }
    if(l){
      metrics(target,[["全额即时清算收益",pct(l.full_liquidation_return)],["持仓价值可执行比例",pct(l.marked_inventory_executable_fraction)],
        ["剩余持仓账面值",num(l.residual_marked_value_minor)]]);
      target.append(node("p",l.fully_executable?"终端深度支持全额即时清算。":"终端深度不能支持全额清算；全额清算收益留空，不将剩余持仓归零。","eval-note"));
    }
    const storage=result.worker_reported_storage??{};
    target.append(node("p","留存证据 "+short(result.state_fingerprint)+" · 数据库 "+short(result.database_sha256)+" · 持久操作 "+num(storage.durable_submit_cancel_actions)+" · 工作进程报告（非独立资源认证）","eval-note"));
  }
  $("evaluate-btn").addEventListener("click",async ()=>{
    if(current?.state!=="completed"||!selected)return;const id=selected,ctrl=selection;
    if(evaluation?.id===id){renderEvaluation(evaluation.data);return;}
    $("evaluate-btn").disabled=true;$("evaluate-btn").dataset.busy="1";
    $("evaluation-result").className="evaluation-empty";text("evaluation-result","正在独立回放留存证据… 该操作可能需要时间。");
    try{
      const data=await api(path("/economic-evaluation"),{signal:ctrl.signal,timeout:900000});
      if(ctrl.signal.aborted)return;
      evaluation={id,data};renderEvaluation(data);status("独立回放已返回结果");
    }catch(err){if(!ctrl.signal.aborted)text("evaluation-result",errorText(err,"独立评估"));}
    finally{if(!ctrl.signal.aborted){$("evaluate-btn").dataset.busy="";$("evaluate-btn").disabled=current?.state!=="completed";}}
  });
  const matrixRuns=()=>runs.filter(r=>r.config?.kind==="economic-matrix-v1");
  function renderMatrix(){
    const rows=matrixRuns();const table=$("matrix-groups");
    const retained=new Set(rows.filter(r=>terminal(r.state)).map(r=>r.run_id));
    for(const id of matrixSelected)if(!retained.has(id))matrixSelected.delete(id);
    const plan=rows.find(r=>matrixSelected.has(r.run_id))?.config.plan_sha256;
    const taken=new Set(rows.filter(r=>matrixSelected.has(r.run_id)).flatMap(r=>r.config.selected_trial_ids??[]));
    const focused=document.activeElement?.dataset.matrixId;
    const scroll=table.parentElement.parentElement.scrollTop;
    table.replaceChildren();
    if(!rows.length)emptyTable("matrix-groups",6,"暂无注册的矩阵实验组");
    for(const r of rows){
      const c=r.config,checked=matrixSelected.has(r.run_id);
      const tr=row(["",r.label||short(r.run_id),short(c.plan_sha256),num(c.selected_trial_ids?.length),label(r.state),""]);
      const box=node("input");box.type="checkbox";box.checked=checked;box.dataset.matrixId=r.run_id;
      box.setAttribute("aria-label","选择实验组 "+(r.label||short(r.run_id)));
      box.disabled=matrixBusy||!terminal(r.state)||(!checked&&((plan&&plan!==c.plan_sha256)||(c.selected_trial_ids??[]).some(x=>taken.has(x))||matrixSelected.size>=160));
      box.addEventListener("change",()=>{if(box.checked)matrixSelected.add(r.run_id);else matrixSelected.delete(r.run_id);matrixResult=null;renderMatrix();});
      tr.firstElementChild.append(box);
      const details=node("button","查看","subtle");details.type="button";
      details.setAttribute("aria-label","查看实验组进度 "+(r.label||short(r.run_id)));
      details.addEventListener("click",()=>loadMatrixStatus(r.run_id));
      tr.lastElementChild.append(details);table.append(tr);if(focused===r.run_id&&!box.disabled)box.focus({preventScroll:true});
    }
    table.parentElement.parentElement.scrollTop=scroll;
    text("matrix-selection",matrixSelected.size+" 组选中 · 同计划 / 不重叠");
    $("matrix-eval").disabled=matrixSelected.size===0||matrixBusy;
    if(!matrixResult&&!matrixBusy){
      const empty=node("div",null,"empty-report");empty.append(node("h3","等待独立验证"),node("p","选中同计划的不重叠终态组。失败与缺失仍计入可靠性，不生成综合排名。"));
      $("matrix-report").replaceChildren(empty);
    }
  }
  async function loadMatrixStatus(id){
    const target=$("matrix-group-status"),life=lifetime;
    target.hidden=false;target.replaceChildren(node("p","正在读取该组工作进程报告…"));
    target.dataset.groupId=id;
    try{
      const report=await api("/control/runs/"+encodeURIComponent(id)+"/economic-matrix-status",{signal:life.signal});
      if(life.signal.aborted||target.dataset.groupId!==id)return;
      target.replaceChildren(node("h3","组进度 · "+short(id)),
        node("p","工作进程报告（非独立评分） · "+label(report.control_state)+" · 选择 "+num(report.selected_trials)+" / "+num(report.planned_trials)+" 试验","eval-note"));
      const counts=report.worker_reported_counts??{};
      metrics(target,["reported_scored","reported_unscored","reported_failed","pending","running","publishing","missing"].map(k=>[label(k),num(counts[k]??0)]));
      dimensionTable(target,"已报告试验记录",["试验标识","状态"],(report.trials??[]).map(r=>[r.trial_id,label(r.status)]));
    }catch(err){if(!life.signal.aborted&&target.dataset.groupId===id)text("matrix-group-status",errorText(err,"读取组进度"));}
  }
  function dimensionTable(target,title,heads,rows){
    const section=node("section",null,"matrix-dimension");section.append(node("h3",title));
    const wrap=node("div",null,"table-wrap");wrap.tabIndex=0;wrap.setAttribute("role","region");wrap.setAttribute("aria-label",title);
    const t=node("table"),head=node("thead"),tr=node("tr");heads.forEach(h=>{const th=node("th",h);th.scope="col";tr.append(th);});head.append(tr);
    const body=node("tbody");for(const r of rows)body.append(row(r));if(!rows.length){const td=node("td","暂无该维证据");td.colSpan=heads.length;const tr=node("tr");tr.append(td);body.append(tr);}
    t.append(head,body);wrap.append(t);section.append(wrap);target.append(section);
  }
  function renderMatrixResult(result){
    const target=$("matrix-report"),d=result.dimensions,c=result.counts;
    target.replaceChildren(node("h3",result.matrix_complete?"计划覆盖完整 · 独立验证":"部分计划覆盖 · 独立验证"),
      node("p","计划 "+short(result.plan_sha256)+" · 选中 "+num(result.claimed_trials)+" / "+num(result.planned_trials)+" 试验。工程证据，不代表正式盲测排名。","eval-note"));
    const counts=["scored","unscored","failed","missing","invalid_evidence"];
    metrics(target,counts.map(k=>[label(k),num(c?.[k]),k==="scored"?"good":(c?.[k]>0?"bad":"")]));
    for(const [key,title] of [["economic_return","01 / 经济收益"],["risk","02 / 风险"],["liquidity","03 / 流动性"]]){
      const rows=(d?.[key]??[]).flatMap(g=>Object.entries(g.metrics??{}).map(([metric,v])=>[
        label(g.scenario),label(g.strategy),label(metric),num(v.defined_count),num(v.missing_or_undefined_count),
        pct(v.sample_summary?.median??v.single_observation),pct(v.sample_summary?.min),pct(v.sample_summary?.max)]));
      dimensionTable(target,title,["场景","策略","指标","已定义","缺失/未定义","中位数/单值","最小","最大"],rows);
    }
    dimensionTable(target,"04 / 运行可靠性",["场景","策略","计划","已评分","失败","缺失","证据无效","评分覆盖率"],
      (d?.operational_reliability??[]).map(g=>[label(g.scenario),label(g.strategy),num(g.planned),
        num(g.all_planned_status_counts?.scored),num(g.all_planned_status_counts?.failed),num(g.all_planned_status_counts?.missing),
        num(g.all_planned_status_counts?.invalid_evidence),pct(g.scored_fraction_of_planned)]));
    dimensionTable(target,"05 / 跨场景稳健性",["策略","参考","完整覆盖","场景中位收益差均值","最差场景中位差","正收益差比例"],
      (d?.cross_scenario_robustness??[]).map(g=>[label(g.strategy),label(g.reference),g.complete_all_scenarios?"是":"否",
        pct(g.mean_of_scenario_median_deltas),pct(g.worst_scenario_median_delta),pct(g.positive_scenario_fraction)]));
    dimensionTable(target,"配对对照 · 同场景同种子差值（策略 − 参考）",
      ["场景","策略","参考","匹配 / 计划","指标","有效配对","未定义/缺失","中位差"],
      (result.contrasts??[]).flatMap(g=>Object.entries(g.metrics??{}).map(([metric,v])=>[
        label(g.scenario),label(g.strategy),label(g.reference),num(g.matched_scored_pairs)+" / "+num(g.expected_pairs),
        label(metric),num(v.defined_pairs),num(v.undefined_or_missing_pairs),pct(v.cross_seed_summary?.median)])));
  }
  $("matrix-eval").addEventListener("click",async ()=>{
    if(matrixBusy||!matrixSelected.size)return;
    const ids=[...matrixSelected].sort(),key=ids.join(",");
    if(matrixResult?.key===key){renderMatrixResult(matrixResult.data);return;}
    matrixBusy=true;renderMatrix();text("matrix-report","正在独立验证选中组；可能需要较长时间，不会自动重复请求。");
    const life=lifetime;
    try{
      const data=await api("/control/runs/economic-matrix/evaluate",{method:"POST",body:{run_ids:ids},signal:life.signal,timeout:1800000});
      if(life.signal.aborted)return;
      matrixResult={key,data};renderMatrixResult(data);status("基准矩阵独立验证已返回");
    }catch(err){if(!life.signal.aborted){text("matrix-report",errorText(err,"基准比较"));matrixResult={key:"",data:null};}}
    finally{if(!life.signal.aborted){matrixBusy=false;renderMatrix();}}
  });
  resetRun();
  $("login-dialog").showModal();
})();
