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
    offset: 0,
    hasMore: true,
    feedItems: new Map(),
    feedOrder: [],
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
    } else if (!a) {
      analysisHtml = `<div class="analysis"><p class="ai-summary ai-pending">AI 分析中…</p></div>`;
    }

    return `
      <article class="card impact-${impCls[a?.impact] || ""}" data-news-id="${esc(id)}">
        <h3 class="card-title"><a href="${esc(n.url) || "#"}" target="_blank" rel="noopener">${highlightTitle(n.title, a)}</a></h3>
        ${n.summary ? `<p class="card-summary">${esc(n.summary)}</p>` : ""}
        <div class="card-meta">
          ${impact}${sentiment}${ind}
          <span class="time">${fmtTime(n.published_at)}</span>
          ${markets}
          ${n.source ? `<span class="source">${esc(n.source)}</span>` : ""}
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

  function mergeFeedItems(items) {
    const incomingIds = new Set();
    for (const item of items) {
      incomingIds.add(String(item.id));
      const id = String(item.id);
      if (!state.feedItems.has(id)) state.feedOrder.unshift(id);
      state.feedItems.set(id, item);
    }
    return incomingIds;
  }

  async function loadFeed({ reset = false } = {}) {
    if (reset) {
      state.offset = 0;
      state.hasMore = true;
      state.feedItems.clear();
      state.feedOrder = [];
      $("#feed").innerHTML = "";
    }
    if (!state.hasMore) return;
    const requestSeq = ++state.feedRequestSeq;
    const params = feedParams(50, state.offset);

    try {
      const r = await fetch(`/api/news?${params}`);
      const data = await r.json();
      if (requestSeq !== state.feedRequestSeq) return;
      const items = data.items || [];
      mergeFeedItems(items);
      const html = items.map(renderCard).join("");
      $("#feed").insertAdjacentHTML("beforeend", html);
      state.offset += items.length;
      state.hasMore = items.length >= 50;
      $("#load-more").classList.toggle("hidden", !state.hasMore);
      $("#feed-empty").classList.toggle("hidden", items.length > 0 || state.offset > 0);
    } catch (e) {
      $("#feed-empty").textContent = "加载失败，请刷新重试";
      $("#feed-empty").classList.remove("hidden");
    }
  }

  async function refreshFeedIncremental(newsIds = []) {
    const anchor = captureFeedAnchor();
    const requestSeq = ++state.feedRequestSeq;
    try {
      const r = await fetch(`/api/news?${feedParams(50, 0)}`);
      if (!r.ok) return;
      const data = await r.json();
      if (requestSeq !== state.feedRequestSeq) return;
      const items = data.items || [];
      const incomingIds = mergeFeedItems(items);
      const feed = $("#feed");
      const existing = new Set([...feed.querySelectorAll(".card[data-news-id]")]
        .map((card) => card.dataset.newsId));
      for (const item of items) {
        const id = String(item.id);
        const card = [...feed.querySelectorAll(".card[data-news-id]")]
          .find((node) => node.dataset.newsId === id);
        if (card) card.outerHTML = renderCard(item);
      }
      const newItems = items.filter((item) => !existing.has(String(item.id)));
      for (let i = newItems.length - 1; i >= 0; i -= 1) {
        feed.insertAdjacentHTML("afterbegin", renderCard(newItems[i]));
      }
      const firstPageIds = new Set(items.map((item) => String(item.id)));
      const visibleIds = new Set([...feed.querySelectorAll(".card[data-news-id]")]
        .map((card) => card.dataset.newsId));
      const detailItems = await Promise.all([...new Set(newsIds.map(String))]
        .filter((id) => visibleIds.has(id) && !firstPageIds.has(id))
        .map(async (id) => {
          try {
            const detail = await fetch(`/api/news/${encodeURIComponent(id)}`);
            return detail.ok ? await detail.json() : null;
          } catch (e) { return null; }
        }));
      for (const item of detailItems.filter(Boolean)) {
        const id = String(item.id);
        state.feedItems.set(id, item);
        const card = [...feed.querySelectorAll(".card[data-news-id]")]
          .find((node) => node.dataset.newsId === id);
        if (card) card.outerHTML = renderCard(item);
      }
      if (!items.length && !state.feedOrder.length) $("#feed-empty").classList.remove("hidden");
      else $("#feed-empty").classList.add("hidden");
      // Keep the pagination cursor for already loaded pages; background updates
      // must not make the user's current list jump or lose older items.
      void incomingIds;
      restoreFeedAnchor(anchor);
    } catch (e) { /* background refresh is best effort */ }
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
        `<li class="industry-item${((!state.industry && x.name === "全部") || state.industry === x.name) ? " active" : ""}"
             data-ind="${esc(x.name)}">
           <span>${esc(x.name)}</span><span class="industry-cnt">${x.count}</span>
         </li>`).join("");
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

  async function loadSummaries() {
    try {
      const r = await fetch("/api/summaries?limit=8");
      if (!r.ok) throw new Error("简报加载失败");
      const data = await r.json();
      const items = data.items || [];
      const itemMap = new Map(items.map((item) => [summaryKey(item), item]));
      const runs = data.runs || [];
      const kinds = ["daily", "intraday", "evening"];
      const kindLabels = { daily: "昨日总结", intraday: "午间总结", evening: "晚间总结" };
      const latestByKind = new Map();
      for (const run of runs) {
        if (!latestByKind.has(run.kind)) latestByKind.set(run.kind, run);
      }
      if (!state.summaryKind || !latestByKind.has(state.summaryKind)) {
        state.summaryKind = ["evening", "intraday", "daily"].find((kind) => latestByKind.has(kind)) || "evening";
      }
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
        const retry = run.status === "failed"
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
    } catch (e) { /* 忽略 */ }
  }

  async function loadCollectionStatus() {
    setFetchState("后台自动抓取中…", "running");
    try {
      const r = await fetch("/api/collect/status");
      if (!r.ok) throw new Error("采集失败");
      const data = await r.json();
      if (data.auto_running || data.collection_running) {
        setFetchState("后台自动抓取中…", "running");
      } else if (data.collection_status === "failed") {
        setFetchState("自动抓取失败", "failed");
      } else {
        setFetchState("自动任务正常，等待下一轮", "success");
      }
    } catch (e) {
      setFetchState("自动任务状态读取失败", "failed");
    }
  }

  async function adminFetch(url, options = {}) {
    // Kept as a small compatibility wrapper for existing call sites. All
    // operations are public in the current deployment and never prompt.
    return fetch(url, options);
  }

  /* ---------- SSE 实时流 ---------- */
  function connectEvents() {
    const es = new EventSource("/api/events");
    es.onopen = () => { setStatus(true); };
    es.onerror = () => { setStatus(false); };
    es.addEventListener("news", () => { loadCalendar(); refreshFeedIncremental(); loadIndustries(); loadHot(); });
    es.addEventListener("analysis", (event) => {
      let data = {};
      try { data = JSON.parse(event.data || "{}"); } catch (e) { /* 忽略格式异常 */ }
      refreshFeedIncremental(data.news_ids || []);
      loadIndustries(); loadHot(); loadSummaries();
    });
    es.addEventListener("summary", () => { loadSummaries(); });
    es.addEventListener("collection", (event) => {
      let data = {};
      try { data = JSON.parse(event.data || "{}"); } catch (e) { /* 忽略格式异常 */ }
      if (data.collection_status === "failed") {
        setFetchState("自动抓取失败", "failed");
      } else if (data.collection_status === "partial") {
        const filteredText = data.skipped_old ? `，过滤旧闻 ${data.skipped_old} 条` : "";
        setFetchState(`部分抓取失败，新增 ${data.inserted || 0} 条${filteredText}`, "failed");
      } else {
        const analysisText = data.analysis_running ? "，后台分析中" : "";
        const filteredText = data.skipped_old ? `，过滤旧闻 ${data.skipped_old} 条` : "";
        setFetchState(`自动抓取完成，新增 ${data.inserted || 0} 条${filteredText}${analysisText}`, "success");
      }
      loadCalendar();
      refreshFeedIncremental();
      loadIndustries();
      loadHot();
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
    state.windowStart = null;
    state.windowEnd = null;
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
  document.querySelectorAll(".sort-btn").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.sort = btn.dataset.sort;
      document.querySelectorAll(".sort-btn").forEach((b) => b.classList.toggle("active", b === btn));
      loadFeed({ reset: true });
    });
  });
  $("#load-more").addEventListener("click", () => loadFeed());

  /* ---------- 手动触发 AI 分析 ---------- */
  $("#btn-analyze").addEventListener("click", async () => {
    const btn = $("#btn-analyze");
    if (btn.disabled) return;
    btn.disabled = true;
    const old = btn.textContent;
    btn.textContent = "抓取并分析中…";
    try {
      const r = await adminFetch("/api/refresh", { method: "POST" });
      if (!r.ok) throw new Error("刷新失败");
      const data = await r.json();
      state.windowStart = null;
      state.windowEnd = null;
      await Promise.all([loadCalendar(), loadFeed({ reset: true }), loadIndustries(), loadHot()]);
      if (data.collection_status === "failed") {
        btn.textContent = `抓取失败（${(data.collector_errors || []).length} 个来源）`;
      } else if (data.collection_status === "partial") {
        btn.textContent = `部分失败：已抓取 ${data.inserted || 0} 条${data.skipped_old ? `，过滤旧闻 ${data.skipped_old} 条` : ""}`;
      } else if (data.analysis_started || data.analysis_running) {
        btn.textContent = `已抓取 ${data.inserted || 0} 条，今日新闻后台分析中`;
      } else {
        btn.textContent = `已抓取 ${data.inserted || 0} 条`;
      }
      setFetchState("分析已启动", "running");
      setTimeout(() => { btn.textContent = old; }, 3000);
    } catch (e) {
      btn.textContent = "失败，请重试";
      setTimeout(() => { btn.textContent = old; }, 3000);
    } finally {
      btn.disabled = false;
    }
  });

  $("#btn-summary").addEventListener("click", async () => {
    const btn = $("#btn-summary");
    if (btn.disabled) return;
    btn.disabled = true;
    const old = btn.textContent;
    btn.textContent = "生成中…";
    try {
      const r = await adminFetch("/api/summaries/generate", { method: "POST" });
      if (!r.ok) throw new Error("简报生成失败");
      const data = await r.json();
      await loadSummaries();
      const failed = (data.items || []).filter((x) => x.status === "failed").length;
      btn.textContent = failed ? `${failed} 个窗口失败` : "简报已更新";
    } catch (e) {
      btn.textContent = "生成失败";
    } finally {
      setTimeout(() => { btn.textContent = old; btn.disabled = false; }, 3000);
    }
  });

  $("#summary-list").addEventListener("click", async (e) => {
    const retry = e.target.closest(".summary-retry");
    if (!retry || retry.disabled) return;
    retry.disabled = true;
    retry.textContent = "生成中…";
    try {
      const r = await adminFetch(`/api/summaries/generate?kind=${encodeURIComponent(retry.dataset.kind)}`, { method: "POST" });
      if (!r.ok) throw new Error("简报生成失败");
      await loadSummaries();
    } catch (error) {
      retry.disabled = false;
      retry.textContent = "重试失败";
    }
  });

  $("#summary-tabs").addEventListener("click", (e) => {
    const tab = e.target.closest(".summary-tab");
    if (!tab) return;
    state.summaryKind = tab.dataset.kind;
    loadSummaries();
  });

  $("#summary-drawer-edge").addEventListener("click", () => {
    $("#summary-drawer").classList.toggle("open");
  });

  document.querySelectorAll(".panel-toggle[data-collapse-target]").forEach((toggle) => {
    toggle.addEventListener("click", () => {
      const target = document.getElementById(toggle.dataset.collapseTarget);
      if (!target) return;
      const summaryDrawer = toggle.closest(".summary-drawer");
      const owner = toggle.closest(".collapsible-panel");
      if (summaryDrawer) {
        const open = !summaryDrawer.classList.contains("open");
        summaryDrawer.classList.toggle("open", open);
        toggle.setAttribute("aria-expanded", String(open));
      } else if (owner) {
        const open = !owner.classList.contains("is-open");
        owner.classList.toggle("is-open", open);
        toggle.setAttribute("aria-expanded", String(open));
      }
    });
  });

  /* ---------- 启动 ---------- */
  (async function init() {
    await Promise.all([loadCalendar(), loadFeed(), loadIndustries(), loadHot(), loadSummaries()]);
    connectEvents();
    loadCollectionStatus();
    // SSE 是主通道；短轮询作为断线或外部写入时的兜底，时间线仍按 published_at 聚合。
    setInterval(() => { loadHot(); }, 30_000);
    setInterval(() => { loadSummaries(); }, 5 * 60_000);
  })();
})();
