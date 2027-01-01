/* 汇讯 · 财经新闻雷达 — 前端逻辑 */
(() => {
  "use strict";

  const $ = (sel) => document.querySelector(sel);

  const todayISO = () => {
    const d = new Date();
    const parts = new Intl.DateTimeFormat("en-CA", {
      timeZone: "Asia/Shanghai", year: "numeric", month: "2-digit", day: "2-digit",
    }).formatToParts(d).reduce((o, x) => (o[x.type] = x.value, o), {});
    return `${parts.year}-${parts.month}-${parts.day}`;
  };
  const monthOf = (date) => date.slice(0, 7);
  const monthLabel = (month) => {
    const [year, m] = month.split("-").map(Number);
    return `${year}年${m}月`;
  };

  const state = {
    market: "",
    impact: "",
    q: "",
    sort: "popular",
    date: todayISO(),
    month: monthOf(todayISO()),
    industry: null,
    windowStart: null,
    windowEnd: null,
    visibleLimit: 50,
    analysisMode: null,
    summaryConfigured: false,
    generating: false,
    feedRequestSeq: 0,
    summaryKind: null,
  };

  /* ---------- 工具 ---------- */
  const esc = (s) =>
    (s ?? "").toString().replace(/[&<>"']/g, (c) => (
      { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
    ));

  const fmtTime = (iso) => {
    if (!iso) return "";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return "";
    const now = Date.now();
    const diff = now - d.getTime();
    if (diff < 60_000) return "刚刚";
    if (diff < 3600_000) return `${Math.floor(diff / 60_000)}分钟前`;
    if (diff < 86_400_000) return `${Math.floor(diff / 3600_000)}小时前`;
    return d.toLocaleString("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
  };

  const sentLabel = { positive: "利好", negative: "利空", neutral: "中性", mixed: "分歧" };
  const sentCls = { positive: "positive", negative: "negative", neutral: "neutral", mixed: "mixed" };
  const impLabel = { high: "高影响", medium: "中影响", low: "低影响", none: "" };
  const impCls = { high: "high", medium: "medium", low: "low", none: "" };

  const escapeRegExp = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");

  function highlightTitle(title, analysis) {
    if (!analysis) return esc(title);
    const terms = [
      ...(analysis.companies || []).flatMap((c) => [c.name, c.symbol, c.ticker]),
      analysis.industry,
      ...(analysis.secondary_industries || []),
    ].filter((x) => x && x.length > 1);
    const unique = [...new Set(terms.map((x) => x.trim()))].sort((a, b) => b.length - a.length);
    if (!unique.length) return esc(title);
    const regex = new RegExp(`(${unique.map(escapeRegExp).join("|")})`, "gi");
    let out = "";
    let last = 0;
    for (const match of title.matchAll(regex)) {
      const start = match.index;
      out += esc(title.slice(last, start));
      const term = match[0];
      const isIndustry = [analysis.industry, ...(analysis.secondary_industries || [])]
        .filter(Boolean).some((x) => x.toLowerCase() === term.toLowerCase());
      out += `<mark class="subject-highlight ${isIndustry ? "subject-industry" : "subject-company"}">${esc(term)}</mark>`;
      last = start + term.length;
    }
    return out + esc(title.slice(last));
  }

  /* ---------- 渲染 ---------- */
  function renderCard(n) {
    const a = n.analysis;
    const id = n.id;

    const markets = (n.market_tags || []).map((m) =>
      `<span class="tag mkt-${m}">${m}</span>`).join("");
    const ind = a?.industry ? `<span class="badge ind">${esc(a.industry)}</span>` : "";
    const sentiment = a?.sentiment
      ? `<span class="badge sent-${sentCls[a.sentiment] || "neutral"}">${sentLabel[a.sentiment] || a.sentiment}</span>` : "";
    const impact = a?.impact && a.impact !== "none"
      ? `<span class="badge imp-${a.impact}">${impLabel[a.impact]}</span>` : "";

    let analysisHtml = "";
    if (a && (a.summary_zh || a.companies?.length)) {
      const cos = (a.companies || []).slice(0, 5)
        .map((c) => `<span class="ai-co">${esc(c.symbol || c.ticker || c.name)}</span>`).join("");
      analysisHtml = `
        <div class="analysis">
          ${a.summary_zh ? `<p class="ai-summary">💡 ${esc(a.summary_zh)}</p>` : ""}
          ${a.headline_impact ? `<p class="ai-impact">${esc(a.headline_impact)}</p>` : ""}
          ${cos ? `<div class="ai-companies">${cos}</div>` : ""}
        </div>`;
    } else if (n.analysis_status === "failed") {
      analysisHtml = `<div class="analysis"><p class="ai-summary ai-failed">分析失败：${esc(n.analysis_error || "等待重试")}</p></div>`;
    } else if (!a && state.analysisMode === "ready") {
      analysisHtml = `<div class="analysis"><p class="ai-summary ai-pending">${n.analysis_status === "queued" ? "已排队分析" : "待分析"}</p></div>`;
    }

    return `
      <article class="card impact-${impCls[a?.impact] || ""}" data-news-id="${esc(id)}">
        <h3 class="card-title">${n.url
          ? `<a href="${esc(n.url)}" target="_blank" rel="noopener">${highlightTitle(n.title, a)}</a>`
          : highlightTitle(n.title, a)}</h3>
        ${n.summary ? `<p class="card-summary">${esc(n.summary)}</p>` : ""}
        <div class="card-meta">
          ${impact}${sentiment}${ind}
          <span class="time">${fmtTime(n.published_at)}</span>
          ${markets}
          ${n.source ? `<span class="source">${esc(n.source)}</span>` : ""}
          ${n.source_count > 1 ? `<span class="source">${n.source_count} 个来源</span>` : ""}
        </div>
        ${analysisHtml}
      </article>`;
  }

  function feedParams(limit = 50, offset = 0) {
    const params = new URLSearchParams({ limit: String(limit), offset: String(offset) });
    if (state.market) params.set("market", state.market);
    if (state.impact) params.set("impact", state.impact);
    if (state.q) params.set("q", state.q);
    if (state.industry) params.set("industry", state.industry);
    params.set("date", state.date);
    if (state.windowStart) params.set("start", state.windowStart);
    if (state.windowEnd) params.set("end", state.windowEnd);
    params.set("sort", state.sort);
    return params;
  }

  function captureFeedAnchor() {
    const cards = [...document.querySelectorAll("#feed .card[data-news-id]")];
    const visible = cards.find((card) => card.getBoundingClientRect().bottom > 0);
    if (!visible) return null;
    return { id: visible.dataset.newsId, top: visible.getBoundingClientRect().top };
  }

  function restoreFeedAnchor(anchor) {
    if (!anchor) return;
    const card = [...document.querySelectorAll("#feed .card[data-news-id]")]
      .find((item) => item.dataset.newsId === anchor.id);
    if (!card) return;
    const delta = card.getBoundingClientRect().top - anchor.top;
    if (Math.abs(delta) > 1) window.scrollBy(0, delta);
  }

  function hasFilters() {
    return Boolean(state.market || state.impact || state.q || state.industry ||
      state.windowStart || state.date !== todayISO());
  }

  async function loadFeed({ reset = false, background = false } = {}) {
    if (reset) state.visibleLimit = 50;
    const requestSeq = ++state.feedRequestSeq;
    const more = $("#load-more");
    more.disabled = true;
    $("#reset-filters").classList.toggle("hidden", !hasFilters());
    if (reset) {
      $("#feed").replaceChildren();
      $("#feed-empty").classList.add("hidden");
      more.classList.add("hidden");
    }
    try {
      // A new article or an impact score can move cards across page boundaries.
      // Re-read the visible range in server order instead of appending duplicates.
      const items = [];
      let total = 0;
      do {
        const limit = Math.min(200, state.visibleLimit - items.length);
        const r = await fetch(`/api/news?${feedParams(limit, items.length)}`);
        if (!r.ok) throw new Error("加载失败");
        const data = await r.json();
        if (requestSeq !== state.feedRequestSeq) return;
        total = data.total;
        items.push(...data.items);
        if (data.items.length < limit) break;
      } while (items.length < Math.min(total, state.visibleLimit));
      const anchor = reset ? null : captureFeedAnchor();
      const unique = new Map(items.map((n) => [n.id, n]));
      $("#feed").innerHTML = [...unique.values()].map(renderCard).join("");
      more.classList.toggle("hidden", unique.size >= total);
      const empty = $("#feed-empty");
      empty.textContent = hasFilters()
        ? "没有符合条件的新闻。可重置筛选，或在日历中选择有数字的日期。"
        : "今天暂无新闻。可点击顶部抓取按钮，或在日历中选择有数字的日期。";
      empty.classList.toggle("hidden", unique.size > 0);
      restoreFeedAnchor(anchor);
    } catch (e) {
      if (requestSeq !== state.feedRequestSeq || background) return;
      $("#feed-empty").textContent = "加载失败，请刷新重试";
      $("#feed-empty").classList.remove("hidden");
    } finally {
      if (requestSeq === state.feedRequestSeq) more.disabled = false;
    }
  }

  let feedTimer;
  function refreshFeed() {
    clearTimeout(feedTimer);
    feedTimer = setTimeout(() => loadFeed({ background: true }), 150);
  }

  /* ---------- 行业 ---------- */
  async function loadIndustries() {
    try {
      const params = new URLSearchParams({ date: state.date });
      if (state.market) params.set("market", state.market);
      const r = await fetch(`/api/industries?${params}`);
      const data = await r.json();
      const ul = $("#industry-list");
      ul.innerHTML = (data.items || []).map((x) =>
        `<li><button type="button" class="industry-item${((!state.industry && x.name === "全部") || state.industry === x.name) ? " active" : ""}"
             data-ind="${esc(x.name)}">
           <span>${esc(x.name)}</span><span class="industry-cnt">${x.count}</span>
         </button></li>`).join("");
    } catch (e) { /* 忽略 */ }
  }

  /* ---------- 日历 ---------- */
  function shiftMonth(month, delta) {
    const [year, value] = month.split("-").map(Number);
    const d = new Date(Date.UTC(year, value - 1 + delta, 1));
    return `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, "0")}`;
  }

  async function loadCalendar() {
    try {
      const params = new URLSearchParams({ month: state.month });
      if (state.market) params.set("market", state.market);
      const r = await fetch(`/api/calendar?${params}`);
      const data = await r.json();
      const dayMap = new Map((data.days || []).map((x) => [x.date, x]));
      const [year, month] = state.month.split("-").map(Number);
      const first = new Date(year, month - 1, 1);
      const daysInMonth = new Date(year, month, 0).getDate();
      const leading = (first.getDay() + 6) % 7;
      const cells = [];
      for (let i = 0; i < leading; i += 1) cells.push(`<span class="calendar-blank"></span>`);
      for (let day = 1; day <= daysInMonth; day += 1) {
        const date = `${state.month}-${String(day).padStart(2, "0")}`;
        const info = dayMap.get(date) || { count: 0, analyzed: 0 };
        const unavailable = date < data.min_date || date > data.max_date;
        cells.push(`
          <button class="calendar-day${state.date === date ? " selected" : ""}${unavailable ? " disabled" : ""}"
                  data-date="${date}" ${unavailable ? "disabled" : ""}>
            <span class="calendar-date-number">${day}</span>
            ${info.count ? `<span class="calendar-count">${info.count}</span>` : ""}
          </button>`);
      }
      $("#calendar-title").textContent = monthLabel(state.month);
      $("#calendar-grid").innerHTML = cells.join("");
      // 导航边界始终以真实的上海本月为准，而不是当前选中的日期月份。
      const currentMonth = monthOf(todayISO());
      $("#calendar-prev").disabled = state.month <= shiftMonth(currentMonth, -1);
      $("#calendar-next").disabled = state.month >= currentMonth;
    } catch (e) {
      $("#calendar-grid").innerHTML = `<div class="calendar-error">日历加载失败</div>`;
    }
  }

  function selectDate(date) {
    state.date = date;
    state.month = monthOf(date);
    state.windowStart = null;
    state.windowEnd = null;
    loadCalendar();
    loadFeed({ reset: true });
    loadIndustries();
    loadHot();
  }

  /* ---------- 热点 + 简报 ---------- */
  async function loadHot() {
    try {
      const r = await fetch(`/api/hot?date=${encodeURIComponent(state.date)}`);
      if (!r.ok) throw new Error("热点加载失败");
      const data = await r.json();
      const tl = data.timeline || [];
      const el = $("#hot-chart");
      if (!tl.length) { el.innerHTML = `<div class="hot-empty">暂无数据</div>`; updateHotWindow(); return; }
      const max = Math.max(...tl.map((x) => x.count), 1);
      el.innerHTML = tl.map((x) =>
        `<button class="hot-item${state.windowStart === x.start ? " active" : ""}" type="button" aria-pressed="${state.windowStart === x.start}" aria-label="${esc(x.label)}，${x.count}条新闻，待分析${x.pending || 0}条" data-start="${esc(x.start || "")}" data-end="${esc(x.end || "")}" title="${esc(x.label)}-${esc(x.end ? x.end.slice(11, 16) : "")} · ${x.count}条（待分析 ${x.pending || 0}，失败 ${x.failed || 0}）"><span class="hot-bar${x.count ? "" : " zero"}" style="height:${x.count ? Math.max(4, (x.count / max) * 100) : 2}%"></span><span class="hot-label">${esc((x.label || "").slice(0, 2))}</span></button>`
      ).join("");
      updateHotWindow();
    } catch (e) { /* 忽略 */ }
  }

  function updateHotWindow() {
    const el = $("#hot-window");
    if (!el) return;
    if (!state.windowStart || !state.windowEnd) {
      el.innerHTML = "";
      return;
    }
    const start = state.windowStart.slice(11, 16);
    const end = state.windowEnd.slice(11, 16);
    el.innerHTML = `<span>当前时段：${esc(start)}-${esc(end)}</span><button type="button" class="hot-clear" title="清除时间段筛选">清除</button>`;
  }

  function summaryKey(item) {
    return `${item.kind || ""}|${item.period_start || ""}|${item.period_end || ""}`;
  }

  function summaryStatusLabel(status) {
    return { generating: "生成中", success: "成功", failed: "失败", pending: "等待中" }[status] || status || "未知";
  }

  // Render the small Markdown subset produced by the summarizer. Escape first,
  // then add only known tags so model output can never inject arbitrary HTML.
  function inlineMarkdown(value) {
    let html = esc(value || "");
    html = html.replace(/`([^`]+)`/g, '<code>$1</code>');
    html = html.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    html = html.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g,
      '<a class="summary-link" href="$2" target="_blank" rel="noopener">$1</a>');
    return html;
  }

  function renderMarkdown(markdown) {
    const lines = String(markdown || "").replace(/\r/g, "").split("\n");
    const out = [];
    let listType = null;
    const closeList = () => {
      if (listType) out.push(`</${listType}>`);
      listType = null;
    };
    for (const rawLine of lines) {
      const line = rawLine.trim();
      if (!line) { closeList(); continue; }
      let match = line.match(/^###\s+(.+)$/);
      if (match) {
        closeList();
        const title = match[1].trim();
        out.push(`<h3 class="summary-industry">${inlineMarkdown(title)}</h3>`);
        continue;
      }
      match = line.match(/^##\s+(.+)$/);
      if (match) {
        closeList();
        const title = match[1].trim();
        const cls = title.includes("风险") ? "summary-section summary-risk" : "summary-section";
        out.push(`<h2 class="${cls}">${inlineMarkdown(title)}</h2>`);
        continue;
      }
      match = line.match(/^[-*]\s+(.+)$/);
      if (match) {
        if (listType !== "ul") { closeList(); out.push("<ul>"); listType = "ul"; }
        out.push(`<li>${inlineMarkdown(match[1])}</li>`);
        continue;
      }
      match = line.match(/^\d+[.)]\s+(.+)$/);
      if (match) {
        if (listType !== "ol") { closeList(); out.push("<ol>"); listType = "ol"; }
        out.push(`<li>${inlineMarkdown(match[1])}</li>`);
        continue;
      }
      if (line.startsWith("> ")) {
        closeList();
        out.push(`<blockquote>${inlineMarkdown(line.slice(2))}</blockquote>`);
        continue;
      }
      closeList();
      out.push(`<p>${inlineMarkdown(line)}</p>`);
    }
    closeList();
    return out.join("");
  }

  function setFetchState(text, kind = "") {
    const el = $("#fetch-state");
    if (!el) return;
    el.textContent = text || "";
    el.className = `fetch-state ${kind}`.trim();
  }

  const kindLabels = { daily: "昨日总结", intraday: "午间总结", evening: "晚间总结" };

  function updateSummaryAction() {
    const btn = $("#btn-summary");
    btn.disabled = state.generating || !state.summaryConfigured || !state.summaryKind;
    btn.textContent = state.generating ? "生成中…" : "生成" + (kindLabels[state.summaryKind] || "简报");
    $("#summary-note").textContent = state.summaryConfigured
      ? "仅生成所选栏目的当前时段，独立于日历和筛选。调用模型可能收费。"
      : state.analysisMode === "disabled" ? "AI 已关闭，仍可阅读已有简报。"
      : "生成简报需要在 .env 配置 CHATANYWHERE_API_KEY 并重启服务。";
  }

  let summaryRequest = 0;
  async function loadSummaries() {
    const seq = ++summaryRequest;
    try {
      const r = await fetch("/api/summaries?limit=8");
      if (!r.ok) throw new Error("简报加载失败");
      const data = await r.json();
      if (seq !== summaryRequest) return;
      const items = data.items || [];
      const itemMap = new Map(items.map((item) => [summaryKey(item), item]));
      const runs = data.runs || [];
      const kinds = ["daily", "intraday", "evening"];

      const latestByKind = new Map();
      for (const run of runs) {
        if (!latestByKind.has(run.kind)) latestByKind.set(run.kind, run);
      }
      if (!state.summaryKind) {
        state.summaryKind = ["evening", "intraday", "daily"].find((kind) => latestByKind.has(kind)) || "daily";
      }
      updateSummaryAction();
      $("#summary-tabs").innerHTML = kinds.map((kind) => {
        const run = latestByKind.get(kind);
        const status = run ? ` · ${summaryStatusLabel(run.status)}` : "";
        return `<button class="summary-tab${state.summaryKind === kind ? " active" : ""}" type="button" role="tab" aria-selected="${state.summaryKind === kind}" data-kind="${kind}">${kindLabels[kind]}<small>${esc(status)}</small></button>`;
      }).join("");

      const run = latestByKind.get(state.summaryKind);
      let html = "";
      if (run) {
        const key = summaryKey(run);
        const summary = itemMap.get(key);
        const periodStart = run.period_start_local || run.period_start || summary?.period_start_local || summary?.period_start || "";
        const periodEnd = run.period_end_local || run.period_end || summary?.period_end_local || summary?.period_end || "";
        const updated = run.updated_at_local || run.updated_at || summary?.created_at_local || summary?.created_at || "";
        const retry = run.status === "failed" && state.summaryConfigured && !state.generating
          ? `<button type="button" class="summary-retry" data-kind="${esc(run.kind)}" title="重试${esc(run.group_name || "简报")}">重试</button>`
          : "";
        const content = run.status === "generating"
          ? `<div class="summary-placeholder"><span class="summary-spinner"></span>正在生成内容…</div>`
          : (run.status === "success" && summary?.content ? `<div class="summary-content">${renderMarkdown(summary.content)}</div>` : "");
        const kicker = { daily: "DAILY BRIEF", intraday: "INTRADAY BRIEF", evening: "EVENING BRIEF" }[run.kind] || "BRIEF";
        html = `<article class="summary-item status-${esc(run.status)}">
          <div class="summary-head"><div><div class="s-title">${esc(run.group_name || "财经简报")}</div><div class="s-kicker">${esc(kicker)}</div></div><span class="summary-status">${esc(summaryStatusLabel(run.status))}</span></div>
          <div class="s-time">${esc(periodStart)} → ${esc(periodEnd)}</div>
          <div class="s-created">${updated ? `更新时间 ${esc(updated)}` : ""}</div>
          ${content}
          ${run.status === "failed" ? `<div class="summary-error">${esc(run.error || "生成失败")}</div>${retry}` : ""}
        </article>`;
      } else {
        html = `<div class="summary-empty-state"><div class="summary-empty-icon">◌</div><strong>${esc(kindLabels[state.summaryKind])}</strong><span>这个时间窗口还没有生成简报</span></div>`;
      }
      $("#summary-list").innerHTML = html;
    } catch (e) {
      if (seq === summaryRequest) $("#summary-list").textContent = "简报加载失败，请刷新重试";
    }
  }

  const modeLabels = { missing_key: "未配置 AI", disabled: "AI 已关闭", manual: "后台分析已关闭" };

  function showCollection(data) {
    const mode = modeLabels[data.analysis_mode || state.analysisMode];
    const suffix = mode ? ` · ${mode}` : (data.analysis_started ? " · 已提交分析" : "");
    const prefix = data.source ? `${data.source} · ` : "";
    const count = `新增 ${data.inserted || 0} 条`;
    if (data.collection_status === "failed") {
      setFetchState(`${prefix}抓取失败，请查看服务日志`, "failed");
    } else if (data.collection_status === "disabled") {
      setFetchState("未启用新闻源" + suffix);
    } else if (data.collection_status === "partial") {
      setFetchState(`${prefix}部分抓取失败，${count}${suffix}`, "failed");
    } else {
      setFetchState(prefix + count + suffix, "success");
    }
  }

  async function loadCollectionStatus() {
    try {
      const r = await fetch("/api/collect/status");
      if (!r.ok) throw new Error("状态读取失败");
      const data = await r.json();
      state.analysisMode = data.analysis_mode;
      state.summaryConfigured = data.summary_configured;
      const analyze = state.analysisMode === "ready";
      const btn = $("#btn-analyze");
      btn.textContent = analyze ? "↻ 抓取并分析" : "↻ 抓取新闻";
      btn.title = analyze ? "访问新闻源并处理待分析新闻，可能产生模型费用" : "从已启用的新闻源抓取新闻";
      btn.disabled = false;
      const status = data.auto_running ? "自动采集已开启" :
        data.collection_running ? "正在抓取" : "自动采集未开启";
      const mode = modeLabels[state.analysisMode];
      setFetchState(mode ? `${status} · ${mode}` : status);
    } catch (e) {
      setFetchState("状态读取失败，请刷新重试", "failed");
    }
  }

  /* ---------- SSE 实时流 ---------- */
  function connectEvents() {
    const es = new EventSource("/api/events");
    es.onopen = () => { setStatus(true); };
    es.onerror = () => { setStatus(false); };
    es.addEventListener("news", () => { loadCalendar(); refreshFeed(); loadIndustries(); loadHot(); });
    es.addEventListener("analysis", () => {
      refreshFeed();
      loadIndustries(); loadHot(); loadSummaries();
    });
    es.addEventListener("summary", () => { loadSummaries(); });
    es.addEventListener("collection", (event) => {
      let data = {};
      try { data = JSON.parse(event.data || "{}"); } catch (e) { /* 忽略格式异常 */ }
      showCollection(data);
      loadCalendar(); refreshFeed(); loadIndustries(); loadHot();
    });
  }
  function setStatus(live) {
    const dot = $(".dot");
    dot.classList.toggle("live", live);
    dot.classList.toggle("dead", !live);
    $("#status-text").textContent = live ? "实时" : "重连中…";
  }

  /* ---------- 事件绑定 ---------- */
  $("#f-market").addEventListener("change", (e) => {
    state.market = e.target.value;
    state.industry = null;
    state.windowStart = null;
    state.windowEnd = null;
    loadHot();
    loadCalendar();
    loadFeed({ reset: true });
    loadIndustries();
  });
  $("#f-impact").addEventListener("change", (e) => { state.impact = e.target.value; loadFeed({ reset: true }); });
  let qTimer;
  $("#f-q").addEventListener("input", (e) => {
    clearTimeout(qTimer);
    qTimer = setTimeout(() => { state.q = e.target.value.trim(); loadFeed({ reset: true }); }, 300);
  });
  $("#industry-list").addEventListener("click", (e) => {
    const li = e.target.closest(".industry-item");
    if (!li) return;
    state.industry = li.dataset.ind === "全部" || state.industry === li.dataset.ind ? null : li.dataset.ind;
    loadIndustries();
    loadFeed({ reset: true });
  });
  $("#hot-chart").addEventListener("click", (e) => {
    const item = e.target.closest(".hot-item");
    if (!item || !item.dataset.start || !item.dataset.end) return;
    if (state.windowStart === item.dataset.start) {
      state.windowStart = null;
      state.windowEnd = null;
    } else {
      state.windowStart = item.dataset.start;
      state.windowEnd = item.dataset.end;
    }
    loadHot();
    loadFeed({ reset: true });
  });
  $("#hot-window").addEventListener("click", (e) => {
    if (!e.target.closest(".hot-clear")) return;
    state.windowStart = null;
    state.windowEnd = null;
    loadHot();
    loadFeed({ reset: true });
  });
  $("#calendar-grid").addEventListener("click", (e) => {
    const button = e.target.closest(".calendar-day:not(.disabled)");
    if (button) selectDate(button.dataset.date);
  });
  $("#calendar-prev").addEventListener("click", () => {
    state.month = shiftMonth(state.month, -1);
    loadCalendar();
  });
  $("#calendar-next").addEventListener("click", () => {
    state.month = shiftMonth(state.month, 1);
    loadCalendar();
  });
  document.querySelectorAll("button[data-sort]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.sort = btn.dataset.sort;
      document.querySelectorAll("button[data-sort]").forEach((b) => b.classList.toggle("active", b === btn));
      loadFeed({ reset: true });
    });
  });
  $("#load-more").addEventListener("click", () => {
    state.visibleLimit += 50;
    loadFeed();
  });
  $("#reset-filters").addEventListener("click", () => {
    clearTimeout(qTimer);
    state.market = $("#f-market").value = "";
    state.impact = $("#f-impact").value = "";
    state.q = $("#f-q").value = "";
    state.industry = null;
    selectDate(todayISO());
  });

  /* ---------- 手动触发 AI 分析 ---------- */
  $("#btn-analyze").addEventListener("click", async () => {
    const btn = $("#btn-analyze");
    if (btn.disabled) return;
    btn.disabled = true;
    const old = btn.textContent;
    btn.textContent = "抓取中…";
    setFetchState("正在访问新闻源", "running");
    try {
      const r = await fetch("/api/refresh", { method: "POST" });
      if (!r.ok) throw new Error("刷新失败");
      const data = await r.json();
      state.windowStart = null;
      state.windowEnd = null;
      await Promise.all([loadCalendar(), loadFeed({ reset: true }), loadIndustries(), loadHot()]);
      showCollection(data);
    } catch (e) {
      setFetchState("抓取失败，请重试", "failed");
    } finally {
      btn.textContent = old;
      btn.disabled = false;
    }
  });

  async function generateBrief(kind) {
    if (!state.summaryConfigured || !kind || state.generating) return;
    state.generating = true;
    updateSummaryAction();
    const retry = $(".summary-retry");
    if (retry) retry.disabled = true;
    let failed = false;
    try {
      const r = await fetch(`/api/summaries/generate?kind=${encodeURIComponent(kind)}`, { method: "POST" });
      if (!r.ok) failed = true;
    } catch (e) {
      failed = true;
    } finally {
      state.generating = false;
      await loadSummaries();
      updateSummaryAction();
      if (failed) $("#summary-note").textContent = "未能确认生成结果，请先刷新查看。";
    }
  }

  $("#btn-summary").addEventListener("click", () => generateBrief(state.summaryKind));
  $("#summary-list").addEventListener("click", (e) => {
    const retry = e.target.closest(".summary-retry");
    if (retry) generateBrief(retry.dataset.kind);
  });

  $("#summary-tabs").addEventListener("click", (e) => {
    const tab = e.target.closest(".summary-tab");
    if (!tab) return;
    state.summaryKind = tab.dataset.kind;
    loadSummaries();
  });

  const compact = window.matchMedia("(max-width: 700px)");
  const wide = window.matchMedia("(min-width: 1101px)");
  const drawer = $("#summary-drawer");
  const edge = $("#summary-drawer-edge");

  function setDrawer(open) {
    drawer.classList.toggle("open", open);
    edge.setAttribute("aria-expanded", String(open));
    edge.title = open ? "收起每日简报" : "展开每日简报";
    edge.setAttribute("aria-label", edge.title);
    $(".summary-toggle").setAttribute("aria-expanded", String(open));
    $(".summary-drawer-panel").inert = wide.matches && !open;
  }

  function updatePanels() {
    setDrawer(!wide.matches && !compact.matches);
    document.querySelectorAll(".collapsible-panel").forEach((panel) => {
      panel.classList.remove("is-open", "is-closed");
      panel.querySelector(".panel-toggle").setAttribute("aria-expanded", String(!compact.matches));
    });
  }
  compact.addEventListener("change", updatePanels);
  wide.addEventListener("change", updatePanels);
  updatePanels();

  edge.addEventListener("click", () => setDrawer(!drawer.classList.contains("open")));
  $(".summary-toggle").addEventListener("click", () => setDrawer(!drawer.classList.contains("open")));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && wide.matches && drawer.classList.contains("open")) {
      setDrawer(false);
      edge.focus();
    }
  });
  document.querySelectorAll(".collapsible-panel .panel-toggle").forEach((toggle) => {
    toggle.addEventListener("click", () => {
      const panel = toggle.closest(".collapsible-panel");
      const open = toggle.getAttribute("aria-expanded") !== "true";
      panel.classList.toggle("is-open", open);
      panel.classList.toggle("is-closed", !open);
      toggle.setAttribute("aria-expanded", String(open));
    });
  });

  /* ---------- 启动 ---------- */
  (async function init() {
    await loadCollectionStatus();
    await Promise.all([loadCalendar(), loadFeed(), loadIndustries(), loadHot(), loadSummaries()]);
    connectEvents();
    // SSE 是主通道；短轮询作为断线或外部写入时的兜底，时间线仍按 published_at 聚合。
    setInterval(() => { loadHot(); }, 30_000);
    setInterval(() => { loadSummaries(); }, 5 * 60_000);
  })();
})();
