const _anxinFetch = window.fetch.bind(window);
window.fetch = (url, opts = {}) => {
  const meta = document.querySelector('meta[name="anxin-token"]');
  const headers = new Headers(opts.headers || {});
  if (meta && !headers.has("X-Anxin-Token")) headers.set("X-Anxin-Token", meta.getAttribute("content") || "");
  return _anxinFetch(url, { ...opts, headers });
};
/* 药相安 · 家庭健康顾问团（前端）
   一个原则：屏幕上出现的每个数字，都能在后端找到出处。
   没有数据的地方写「档案里没有」，不拿占位符糊弄。 */

const $ = (s) => document.querySelector(s);
const $$ = (s) => Array.from(document.querySelectorAll(s));
const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => (
  { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const icon = (n, size = 16) => `<svg class="ic" width="${size}" height="${size}"><use href="#i-${n}"/></svg>`;
const STANCE = { agree: ["agree", "可以"], caution: ["caution", "谨慎"], alert: ["alert", "先别"] };
const RISK_CN = { low: "低", medium: "中", high: "高" };
const INS_ICON = { risk: "pulse", lab: "pulse", diet: "bowl", sleep: "moon", mood: "heart", info: "compass" };

const state = {
  profile: null, summary: null, today: null, insights: [], agents: [],
  sessionId: "", attach: [], busy: false, care: false, reminders: null, focus: "",
  mode: "team", xlSid: "", xlBusy: false, queue: [],
  showThinking: localStorage.getItem("anxin_think") !== "0",
};

/* ---------------------------------------------------------------- 工具 */
function toast(msg, kind = "warn", ms = 2400) {
  if (typeof kind === "number") { ms = kind; kind = "warn"; }
  const el = $("#toast");
  if (!el) return;
  const icons = { warn: "!", ok: "✓", bad: "×" };
  const k = icons[kind] ? kind : "warn";
  el.className = k;
  el.innerHTML = `<span class="ti">${icons[k]}</span><span>${esc(msg)}</span>`;
  el.classList.remove("show", "hide");
  void el.offsetWidth;
  el.classList.add("show");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => {
    el.classList.remove("show");
    el.classList.add("hide");
  }, ms);
}


async function api(path, opts) {
  let lastErr = null;
  for (let i = 0; i < 2; i++) {
    let r;
    try {
      r = await fetch(path, opts);
    } catch (e) {
      lastErr = e;
      if (i === 0) { await new Promise((res) => setTimeout(res, 700)); continue; }
      throw new Error("后台没响应，等两秒再点一次；还不行就刷新页面");
    }
    const t = await r.text();
    let data = {};
    try { data = t ? JSON.parse(t) : {}; } catch { data = { detail: t }; }
    if (r.status === 401) throw new Error("登录状态过期，刷新页面再试");
    if (!r.ok) throw new Error(data.detail || data.message || ("HTTP " + r.status));
    return data;
  }
  throw lastErr || new Error("请求失败");
}

function mdLite(text) {
  const lines = esc(text || "").split(/\n/);
  let html = "", inUl = false;
  for (const raw of lines) {
    const line = raw.trim();
    if (!line) { if (inUl) { html += "</ul>"; inUl = false; } continue; }
    if (/^[-*]\s+/.test(line)) {
      if (!inUl) { html += "<ul>"; inUl = true; }
      html += "<li>" + line.replace(/^[-*]\s+/, "") + "</li>";
    } else {
      if (inUl) { html += "</ul>"; inUl = false; }
      html += "<p>" + line + "</p>";
    }
  }
  if (inUl) html += "</ul>";
  return html.replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
}

function fmtWhen(s) {
  if (!s) return "";
  const t = String(s);
  const m = t.match(/^(\d{4})-(\d{2})-(\d{2})/);
  if (!m) return t.slice(0, 10);
  const d = new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
  const now = new Date();
  const diff = Math.round((new Date(now.getFullYear(), now.getMonth(), now.getDate())
    - new Date(d.getFullYear(), d.getMonth(), d.getDate())) / 86400000);
  if (diff === 0) return "今天";
  if (diff === 1) return "昨天";
  if (diff > 1 && diff < 7) return diff + " 天前";
  return `${Number(m[2])}/${Number(m[3])}`;
}

const KIND_CN = { mood: "心情", preference: "偏好", event: "经历", metric: "指标",
  family: "家人", plan: "计划", med: "用药" };

/* 「我记得的事」只放关于这个人的事；每轮会诊的问答留在会话里，不往这儿堆 */
function realMemories(list) {
  return (list || []).filter((m) => m && m.text && m.source !== "team"
    && !String(m.text).startsWith("他说「")).slice(-3).reverse();
}

function sparkline(values) {
  const w = 62, h = 22, min = Math.min(...values), max = Math.max(...values);
  const span = Math.max(1, max - min);
  const pts = values.map((v, i) => {
    const x = (i / Math.max(1, values.length - 1)) * (w - 2) + 1;
    const y = h - 2 - ((v - min) / span) * (h - 6);
    return x.toFixed(1) + "," + y.toFixed(1);
  }).join(" ");
  return `<svg width="${w}" height="${h}" style="overflow:visible"><polyline points="${pts}"
    fill="none" stroke="#B42318" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/>
    <circle cx="${pts.split(" ").pop().split(",")[0]}" cy="${pts.split(" ").pop().split(",")[1]}" r="2.2" fill="#B42318"/></svg>`;
}

function hourGreet() {
  const h = new Date().getHours();
  if (h < 6) return "这么晚还没睡";
  if (h < 11) return "早上好";
  if (h < 13) return "中午好";
  if (h < 18) return "下午好";
  return "晚上好";
}

/* ---------------------------------------------------------------- 首屏数据 */
async function boot() {
  bindUI();
  initCtxInsight();
  initHistory();
  try {
    const [prof, ag] = await Promise.all([
      api("/api/profile").catch(() => ({})),
      api("/api/team/agents").catch(() => ({ agents: [] })),
    ]);
    state.agents = ag.agents || [];
    applyProfile(prof);
    await refreshSide();
    const params = new URLSearchParams(location.search);
    const firstTime = !(state.profile && state.profile.onboarded);
    if (params.get("care")) setCare(true);
    if (params.get("seed") && !(state.profile && state.profile.onboarded)) {
      await api("/api/profile/seed", { method: "POST" });
      applyProfile(await api("/api/profile"));
      await refreshSide();
    }
    splashThen(async () => {
      if (params.get("still") || params.get("zone")) return;
      if (params.get("demo")) {
        await api("/api/profile/seed", { method: "POST" });
        applyProfile(await api("/api/profile"));
        document.body.classList.remove("gate");
        await refreshSide();
        renderWelcome();
        return;
      }
      if (!state.profile || !state.profile.onboarded) {
        document.body.classList.add("gate");
        openOnboard(0);
        return;
      }
      if (!params.get("p")) {
        try {
          const pr = await api("/api/profiles?t=" + Date.now());
          if (pr && pr.items && pr.items.length > 1) { openProfilePicker(pr); return; }
        } catch (e) {}
      }
      if (!restoreHist()) renderWelcome();
      watchHist();
      const q0 = params.get("q");
      if (q0) setTimeout(() => send(q0), 300);
      if (params.get("ctx")) setTimeout(() => openContextInsight(), 700);
      if (params.get("report")) setTimeout(() => openReport(), 800);
      if (params.get("tools")) setTimeout(() => openTools(), 700);

    }, firstTime);
    if (params.get("zone")) setTimeout(() => openZone(), 200);
    if (params.get("sheet") === "profile") setTimeout(() => openProfile(), 400);
    if (params.get("sheet") === "plugins") setTimeout(() => openPlugins(), 400);
    if (params.get("sheet") === "lib") setTimeout(() => openLibrary(), 400);
    if (params.get("sheet") === "law") setTimeout(() => openDisclaimer(), 400);
    if (params.get("sheet") === "api") setTimeout(() => openApi(), 400);
    if (params.get("tour")) setTimeout(() => startTour(), 600);
    if (params.get("theme") === "dark") applyTheme(true);
    if (params.get("theme") === "light") applyTheme(false);
    if (params.get("toast")) setTimeout(() => toast("还有没填的", "warn", 9000), 700);
    if (params.get("mem")) setTimeout(() => openGlobalMemory(), 600);
    if (params.get("trend")) setTimeout(() => openTrend(params.get("trend")), 500);
    if (params.get("sheet") === "tokens") setTimeout(() => openTokenStats(), 500);
    if (params.get("exit")) setTimeout(() => openExit(), 600);
    if (params.get("sched")) setTimeout(() => openSchedulePlugin(), 300);
    if (params.get("agent")) setTimeout(() => switchChat("agent", params.get("agent")), 400);
    if (params.get("splash") === "hold") return;
    const focusId = params.get("focus");
    if (focusId) enterFocus(focusId);
    if (location.hash === "#reminders") setTimeout(() => openReminders(), 300);
    if (location.hash === "#xiaolan") setTimeout(() => switchChat("xl"), 400);
    const demoQ = params.get("q");
    if (params.get("still")) {
      await renderStill();
    } else if (params.get("onboard")) {
      openOnboard(Number(params.get("onboard")) || 0);
    }
  } catch (e) {
    renderWelcome();
    toast("后端还没启动：" + e.message, 4000);
  }
}

function applyProfile(data) {
  if (data && data.profile) {
    state.profile = data.profile;
    state.summary = data.summary || {};
  }
}

async function refreshSide() {
  const [today, ins, rem] = await Promise.all([
    api("/api/team/today").catch(() => null),
    api("/api/team/insights").catch(() => ({ insights: [] })),
    api("/api/reminders").catch(() => null),
  ]);
  state.today = today;
  state.insights = ins.insights || [];
  state.reminders = rem;
  renderPerson(); renderToday(); renderQuick();
  renderAgents(); renderInsights(); renderMemory(); renderFamily();
  renderCareRail();
}

/* ---------------------------------------------------------------- 左栏 */
let _careTimer = null;

function careHeroItems() {
  const t = state.today || {};
  const p = state.profile || {};
  const ab = t.abnormal || [];
  const items = [];
  (ab || []).forEach((x) => {
    const low = String(x.text || "").includes("偏低");
    items.push({ tag: "化验", name: x.name, value: x.value, unit: x.unit || "",
                 note: String(x.text || ""), tone: low ? "low" : "high" });
  });
  if (p.labs && p.labs.GLU != null && !(ab || []).some((x) => String(x.name || "").includes("血糖"))) {
    items.push({ tag: "化验", name: "空腹血糖", value: p.labs.GLU, unit: "mmol/L", note: "参考 3.9-6.1", tone: "ok" });
  }
  const v = (t.vitals && t.vitals.latest) || {};
  if (v.sbp) items.push({ tag: "血压", name: "最近一次", value: `${v.sbp}/${v.dbp || "?"}`, unit: "mmHg", note: String(v.at || "").slice(5, 16), tone: Number(v.sbp) >= 150 ? "high" : "ok" });
  const sl = (p.lifestyle || {}).sleep;
  if (sl) items.push({ tag: "睡眠", name: "昨晚", value: sl, unit: "", note: "起夜和入睡情况", tone: "ok" });
  if (t.n_high) items.push({ tag: "用药", name: "高风险条目", value: t.n_high, unit: "条", note: "见右下洞察", tone: "high" });
  if (t.days_since_labs != null) items.push({ tag: "复查", name: "距上次体检", value: t.days_since_labs, unit: "天", note: "超过 90 天建议复查", tone: t.days_since_labs > 90 ? "high" : "ok" });
  return items;
}

let _heroFirst = true;

function renderCareRail() {
  const rail = $("#careRail");
  if (!rail) return;
  const p = state.profile || {};
  const tags = [];
  (p.conditions || []).slice(0, 3).forEach((c) => tags.push(`<span class="cr-tag">${esc(c)}</span>`));
  (p.allergies || []).slice(0, 2).forEach((a) => tags.push(`<span class="cr-tag warn">过敏 ${esc(a)}</span>`));
  const labs = state.profile && state.profile.labs || {};
  const ab = (state.today && state.today.abnormal) || [];
  const labOrder = [["K", "钾", "血钾"], ["NA", "钠", "血钠"], ["HB", "白", "血红蛋白"], ["PLT", "板", "血小板"],
                    ["ALB", "白", "白蛋白"], ["HB A1C", "糖", "糖化血红蛋白"], ["SCR", "酐", "血肌酐"], ["ALT", "酶", "丙氨酸氨基转移酶"]];
  const cards = [];
  ab.forEach((x) => {
    const low = String(x.text || "").includes("偏低");
    cards.push(`<div class="cr-lab ${low ? "low" : "high"}"><div class="cl-hd"><b>${esc(String(x.name || "").slice(-1))}</b><span>${esc(x.name)}</span></div>
      <div class="cl-v">${esc(String(x.value))}<small>${esc(x.unit || "")}</small></div>
      <div class="cl-n">${esc(String(x.text || "").split("（")[0])}</div></div>`);
  });
  if (labs.GLU != null && !ab.some((x) => String(x.name || "").includes("血糖"))) {
    cards.push(`<div class="cr-lab ok"><div class="cl-hd"><b>糖</b><span>空腹血糖</span></div>
      <div class="cl-v">${esc(String(labs.GLU))}<small>mmol/L</small></div><div class="cl-n">参考 3.9-6.1</div></div>`);
  }
  rail.innerHTML = `
    <div class="cr-card">
      <div class="cr-person"><span class="cr-ava">${esc((p.name || "未").slice(-1))}</span>
        <div><b>${esc(p.name || "还没有建档")}</b><span>${p.age ? p.age + " 岁" : ""}${p.sex ? " · " + (p.sex === "F" ? "女" : "男") : ""}</span></div></div>
      <div class="cr-tags">${tags.join("") || '<span class="cr-tag">档案待补</span>'}</div>
    </div>
    <div class="cr-hero" id="crHero"></div>
    <div class="cr-card">
      <div class="cr-title">指标</div>
      <div class="cr-lab-grid">${cards.join("") || '<div class="cr-empty">还没有化验记录</div>'}</div>
    </div>
    <div class="cr-card">
      <div class="cr-title">快捷</div>
      <div class="cr-links">
        <button data-cr="profile">档案</button><button data-cr="vitals">指标</button>
        <button data-cr="memory">记忆</button><button data-cr="remind">提醒</button>
      </div>
    </div>`;
  rail.querySelectorAll("[data-cr]").forEach((b) => {
    b.onclick = () => {
      const k = b.dataset.cr;
      if (k === "profile") openProfile();
      else if (k === "vitals") openVitals();
      else if (k === "memory") openGlobalMemory();
      else openSchedulePlugin();
    };
  });
  const items = careHeroItems();
  let i = 0;
  const paint = () => {
    const hero = $("#crHero");
    if (!hero || !items.length) return;
    const it = items[i % items.length];
    const drawHero = () => {
      paintRotVars(hero, it.name, it.tone === "low" ? ["#B45309", "#FFFBEB", "#FDE68A"] : it.tone === "high" ? ["#B91C1C", "#FEF2F2", "#FECACA"] : ["#0F766E", "#F0FDF4", "#BBF7D0"]);
      hero.innerHTML = `<div class="ch-tag">${esc(it.tag)}</div>
        <div class="ch-name">${esc(it.name)}</div>
        <div class="ch-v">${esc(String(it.value))}<small>${esc(it.unit || "")}</small></div>
        <div class="ch-n">${esc(it.note || "")}</div>`;
    };
    if (_heroFirst) { drawHero(); _heroFirst = false; }
    else flipSwap(hero, drawHero, { axis: "rotateX" });
    i += 1;
  };
  paint();
  if (_careTimer) clearInterval(_careTimer);
  _careTimer = setInterval(paint, 3800);
}

function renderPerson() {
  const p = state.profile || {};
  const s = state.summary || {};
  const tags = [];
  const conds = p.conditions || [];
  conds.slice(0, 4).forEach((c) => tags.push(`<span class="tag">${esc(c)}</span>`));
  if (conds.length > 4) tags.push(`<span class="tag">+${conds.length - 4}</span>`);
  (p.allergies || []).forEach((a) => tags.push(`<span class="tag warn">过敏 ${esc(a)}</span>`));
  if (!tags.length) tags.push(`<span class="tag">档案待补</span>`);
  const initials = (p.name || "未").slice(-1);
  $("#personCard").innerHTML = `
    <div class="person">
      <div class="person-ava">${esc(initials)}</div>
      <div style="min-width:0">
        <div class="person-name">${esc(p.name || "还没有建档")}</div>
        <div class="person-meta">${p.age ? p.age + " 岁 · " : ""}${s.bmi ? "BMI " + s.bmi + " · " : ""}${(p.meds || []).length} 种药在吃</div>
      </div>
    </div>
    <div class="person-tags">${tags.join("")}</div>`;
}

function vitalsIn(days) {
  const p = state.profile || {};
  const cut = Date.now() - days * 86400000;
  return (p.vitals || []).filter((v) => {
    const ts = new Date(String(v.at || "").replace(" ", "T")).getTime();
    return Number.isFinite(ts) && ts >= cut;
  });
}

function shortNum(v) {
  v = Number(v) || 0;
  if (v >= 1000) return (v / 1000).toFixed(1).replace(/\.0$/, "") + "k";
  if (v >= 100) return String(Math.round(v));
  return String(Math.round(v * 10) / 10);
}

/* ---------------------------------------------------------------- 图表
   两条规矩：柱子是内联 SVG 现场画的，一张图、一个 canvas 都不用；
   先量容器的实际宽度再画，所以窄屏、暗色、极简模式（html.care{zoom:1.12}）放大之后
   字还是原尺寸，不会被 viewBox 拉糊。颜色全走 CSS 类，暗色模式换变量就行，图不用重画。 */

const LIVE = [];        // 弹层里挂着的「宽度一变就重画」的活件，关弹层时一起收掉

function clearLive() {
  LIVE.forEach((x) => { try { x.stop(); } catch (e) {} });
  LIVE.splice(0, LIVE.length);
}

/* 纵轴顶端要落在整数刻度上：0/40/80/120/160，而不是 42.7/85.3 这种读不出来的数 */
function niceTop(max, div) {
  const v = Number(max) > 0 ? Number(max) : 1;
  const raw = v / div;
  const mag = Math.pow(10, Math.floor(Math.log10(raw) || 0));
  const ladder = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10];
  let step = 10 * mag;
  for (let i = 0; i < ladder.length; i++) {
    if (raw <= ladder[i] * mag * 1.0001) { step = ladder[i] * mag; break; }
  }
  const top = Math.ceil((v * 1.01) / step) * step;
  return top > 0 ? top : step;
}

/* 只认宽度：画完高度会变，认高度就成了自己触发自己 */
function mountLive(host, build) {
  if (!host) return;
  let lastW = 0, timer = 0, ro = null;
  const run = () => {
    const w = Math.round(host.clientWidth);
    if (w < 140) return;
    lastW = w;
    host.innerHTML = build(w);
  };
  const kick = () => { clearTimeout(timer); timer = setTimeout(run, 50); };
  run();
  if (typeof ResizeObserver !== "undefined") {
    ro = new ResizeObserver(() => {
      const w = Math.round(host.clientWidth);
      if (!w || Math.abs(w - lastW) < 4) return;
      kick();
    });
    ro.observe(host);
  }
  LIVE.push({ stop: () => { if (ro) ro.disconnect(); clearTimeout(timer); } });
}

/* 单系列柱状图：体重 */
function svgDayBars(W, o) {
  const H = o.h || 250, padL = 40, padR = 14, padT = 22, padB = 30;
  const N = Math.max(1, o.days || 30);
  const series = o.series || [];
  const plotW = Math.max(80, W - padL - padR), plotH = H - padT - padB;
  const maxH = 12;
  const baseY = padT + plotH;
  const step = plotW / N;
  const bw = Math.max(3, Math.min(step * 0.55, 16));
  const y = (v) => baseY - Math.min(maxH, v) / maxH * plotH;
  let svg = `<svg class="bc-svg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}">`;
  for (let g = 0; g <= 4; g++) {
    const val = maxH * g / 4, gy = y(val);
    svg += `<line class="bc-grid" x1="${padL}" y1="${gy.toFixed(1)}" x2="${(W - padR).toFixed(1)}" y2="${gy.toFixed(1)}"/>`;
    svg += `<text class="bc-tick" x="${padL - 6}" y="${(gy + 3.4).toFixed(1)}" text-anchor="end">${val}</text>`;
  }
  svg += `<rect x="${padL}" y="${y(9).toFixed(1)}" width="${plotW.toFixed(1)}" height="${(y(7) - y(9)).toFixed(1)}" fill="#10B981" opacity=".06"/>`;
  series.forEach((pt) => {
    const cx = padL + (pt.day - 0.5) * step;
    const h = plotH * Math.min(maxH, pt.value) / maxH;
    const color = pt.value < 7 ? "#D97706" : (pt.value > 9 ? "#2563EB" : "#0F766E");
    svg += `<rect class="bc-bar" x="${(cx - bw / 2).toFixed(1)}" y="${(baseY - h).toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(1, h).toFixed(1)}" rx="3" fill="${color}"><title>${pt.key}：${pt.value} 小时</title></rect>`;
    if (series.length <= 10) svg += `<text class="bc-val" x="${cx.toFixed(1)}" y="${(baseY - h - 4).toFixed(1)}" text-anchor="middle">${pt.value}</text>`;
  });
  const labeled = new Set();
  for (let d = 1; d <= N; d += (N > 14 ? 5 : 1)) {
    const cx = padL + (d - 0.5) * step;
    labeled.add(d);
    svg += `<text class="bc-xlab" x="${cx.toFixed(1)}" y="${(baseY + 16).toFixed(1)}" text-anchor="middle">${d}</text>`;
  }
  if (!labeled.has(N)) {
    const cx = padL + (N - 0.5) * step;
    svg += `<text class="bc-xlab" x="${cx.toFixed(1)}" y="${(baseY + 16).toFixed(1)}" text-anchor="middle">${N}</text>`;
  }
  svg += `</svg>`;
  return svg;
}

function svgBars(W, items, o) {
  o = o || {};
  const H = o.h || 228;
  const unit = o.unit || "";
  const hasSub = items.some((it) => it.sub);
  const padL = 42, padR = 10, padT = 28, padB = hasSub ? 42 : 28;
  const plotW = Math.max(60, W - padL - padR);
  const plotH = Math.max(56, H - padT - padB);
  const n = Math.max(1, items.length);
  let peak = 0;
  items.forEach((it) => { peak = Math.max(peak, Number(it.value) || 0); });
  const top = niceTop(peak, 4);
  const baseY = padT + plotH;
  const step = plotW / n;
  const bw = Math.max(4, Math.min(step * 0.56, 46));
  const every = Math.max(1, Math.ceil((n * 32) / plotW));
  const x2 = (W - padR).toFixed(1);

  let grid = "";
  for (let i = 0; i <= 4; i++) {
    const gy = baseY - (plotH * i) / 4;
    grid += `<line class="bc-grid" x1="${padL}" y1="${gy.toFixed(1)}" x2="${x2}" y2="${gy.toFixed(1)}"/>`
      + `<text class="bc-tick" x="${padL - 6}" y="${(gy + 3.4).toFixed(1)}" text-anchor="end">${shortNum((top * i) / 4)}</text>`;
  }

  let bars = "";
  items.forEach((it, i) => {
    const v = Number(it.value) || 0;
    const x = padL + step * i + (step - bw) / 2;
    const h = plotH * (v / top);
    const y = baseY - h;
    const cls = it.cls || "bc-wt";
    const tip = `${it.label}${it.sub ? " " + it.sub : ""}：${shortNum(v)}${unit}${it.note ? "（" + it.note + "）" : ""}`;
    bars += `<rect class="bc-bar ${cls}" x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(0.8, h).toFixed(1)}" rx="3"><title>${esc(tip)}</title></rect>`;
    if (v > 0 && n <= 16) {
      bars += `<text class="bc-val ${cls}" x="${(x + bw / 2).toFixed(1)}" y="${(y - 5).toFixed(1)}" text-anchor="middle">${shortNum(v)}</text>`;
    }
    if (i % every === 0) {
      bars += `<text class="bc-xlab" x="${(x + bw / 2).toFixed(1)}" y="${(baseY + 15).toFixed(1)}" text-anchor="middle">${esc(it.label)}</text>`;
      if (it.sub) bars += `<text class="bc-xsub" x="${(x + bw / 2).toFixed(1)}" y="${(baseY + 27).toFixed(1)}" text-anchor="middle">${esc(it.sub)}</text>`;
    }
  });

  return `<svg class="bc-svg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${esc(o.title || "趋势")}">
    <line class="bc-axis" x1="${padL}" y1="${baseY}" x2="${x2}" y2="${baseY}"/>${grid}${bars}</svg>`;
}

/* 分组柱状图：高压一支、低压一支，日期在下、刻度在左、数在柱顶 */
function svgGrouped(W, rows, series, o) {
  o = o || {};
  const H = o.h || 232;
  const unit = o.unit || "";
  const padL = 42, padR = 10, padT = 30, padB = 30;
  const plotW = Math.max(60, W - padL - padR);
  const plotH = Math.max(56, H - padT - padB);
  const n = Math.max(1, rows.length);
  let peak = 0;
  rows.forEach((r) => series.forEach((s) => { peak = Math.max(peak, Number(r[s.key]) || 0); }));
  const top = niceTop(peak, 4);
  const baseY = padT + plotH;
  const step = plotW / n;
  const bw = Math.max(3, Math.min(step * 0.34, 34));
  const gap = Math.min(5, Math.max(3, bw * 0.16));
  const groupW = bw * series.length + gap * (series.length - 1);
  const every = Math.max(1, Math.ceil((n * 32) / plotW));
  const x2 = (W - padR).toFixed(1);

  let grid = "";
  for (let i = 0; i <= 4; i++) {
    const gy = baseY - (plotH * i) / 4;
    grid += `<line class="bc-grid" x1="${padL}" y1="${gy.toFixed(1)}" x2="${x2}" y2="${gy.toFixed(1)}"/>`
      + `<text class="bc-tick" x="${padL - 6}" y="${(gy + 3.4).toFixed(1)}" text-anchor="end">${shortNum((top * i) / 4)}</text>`;
  }

  let bars = "";
  rows.forEach((r, i) => {
    const cx = padL + step * i + step / 2;
    series.forEach((s, si) => {
      const v = Number(r[s.key]) || 0;
      const x = cx - groupW / 2 + si * (bw + gap);
      const h = plotH * (v / top);
      const y = baseY - h;
      const tip = `${r.label}${r.note ? "（" + r.note + "）" : ""} ${s.label}：${shortNum(v)}${unit}`;
      bars += `<rect class="bc-bar ${s.cls}" x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(0.8, h).toFixed(1)}" rx="2"><title>${esc(tip)}</title></rect>`;
      if (v > 0 && n <= 10) {
        bars += `<text class="bc-val ${s.cls}" x="${(x + bw / 2).toFixed(1)}" y="${(y - 5).toFixed(1)}" text-anchor="middle">${shortNum(v)}</text>`;
      }
    });
    if (i % every === 0) {
      bars += `<text class="bc-xlab" x="${cx.toFixed(1)}" y="${(baseY + 15).toFixed(1)}" text-anchor="middle">${esc(r.label)}</text>`;
      if (r.sub) bars += `<text class="bc-xsub" x="${cx.toFixed(1)}" y="${(baseY + 27).toFixed(1)}" text-anchor="middle">${esc(r.sub)}</text>`;
    }
  });

  return `<svg class="bc-svg" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${esc(o.title || "趋势")}">
    <line class="bc-axis" x1="${padL}" y1="${baseY}" x2="${x2}" y2="${baseY}"/>${grid}${bars}</svg>`;
}

function askFor(kind) {
  const p = state.profile || {};
  const today = state.today || {};
  const who = `${p.name || "老人"}，${p.age || "?"} 岁`;
  const meds = (p.meds || []).map((m) => m.raw).filter(Boolean);
  const medTxt = meds.length
    ? `正在吃 ${meds.length} 种药：${meds.slice(0, 4).join("、")}${meds.length > 4 ? " 等" : ""}`
    : "还没录药";
  const bps = (p.vitals || []).filter((v) => v.sbp);
  const lastBp = bps.length ? `${bps[bps.length - 1].sbp}/${bps[bps.length - 1].dbp}` : "";
  const conds = (p.conditions || []).join("、") || "没说";
  if (kind === "bp") {
    const vals = bps.slice(-3).map((v) => `${String(v.at || "").slice(5, 10)} ${v.sbp}/${v.dbp}`).join("，");
    return `${who}，基础病：${conds}，${medTxt}。最近三次血压：${vals || "还没记录"}。早上偏高、活动后也不降，这种情况要紧吗？今天先做什么？`;
  }
  if (kind === "sleep") {
    const sl = (p.lifestyle || {}).sleep || "";
    const extra = sl.includes("起夜") ? "" : "，夜里起夜三四次";
    return `${who}，基础病：${conds}，${medTxt}。睡眠：${sl || "没说"}${extra}，白天没精神，最近一次血压 ${lastBp || "没记"}。利尿药和助眠药都可能影响睡眠，这种情况要紧吗？需不需要找医生调整？今天先做什么？`;
  }
  if (kind === "lab") {
    const ab = (today.abnormal || []).map((x) => `${x.name} ${x.value}${x.unit}（${x.text.split("（")[0]}）`).join("，");
    return `${who}，基础病：${conds}，${medTxt}。化验结果：${ab || "档案里没有化验"}。这些异常要紧吗？今天需要去医院，还是先观察？`;
  }
  if (kind === "risk") {
    const risks = (state.insights || []).filter((i) => i.tone === "warn").map((i) => i.title).join("；");
    return `${who}，基础病：${conds}，${medTxt}。规则库提示的高风险：${risks || "没有"}。最要紧的是哪一条，今天先处理什么？`;
  }
  return `${who}，基础病：${conds}，${medTxt}。上次体检：${String(p.labs_at || "").slice(0, 10) || "没有记录"}。现在该复查哪些项目？`;
}

const TREND_META = {
  bp: { title: "血压趋势", ask: "这段时间的血压记录在这里，早上偏高，我该怎么调整？" },
  sleep: { title: "睡眠", ask: "最近睡不好，夜里起夜三四次，白天没精神，怎么办？" },
  lab: { title: "化验指标", ask: "血钾偏低，饮食和用药上要注意什么？" },
  risk: { title: "用药风险", ask: "药单里的高风险，最要紧的是哪一条？" },
  labs_time: { title: "复查", ask: "上次体检过去挺久了，现在该复查哪些项目？" },
};

async function renderReportViewer() {
  const box = $("#trendBody");
  if (!box) return;
  box.innerHTML = `
    <div class="rep-bar">
      <label class="send rep-up">上传体检报告<input type="file" id="repFile" accept=".pdf,image/*" hidden></label>
      <span class="rep-hint">PDF 或照片，存在本机</span>
    </div>
    <div class="rep-list" id="repList"></div>
    <div class="rep-viewer" id="repViewer"><div class="rep-empty">还没有体检报告。<br>上传 PDF 或拍一张体检单，就能在这里直接看。</div></div>
    <div class="rep-analysis hidden" id="repAnalysis"></div>`;
  const input = $("#repFile");
  input.onchange = async (e) => {
    const f = e.target.files && e.target.files[0];
    if (!f) return;
    const isPdf = /\.pdf$/i.test(f.name || "");
    const fd = new FormData();
    fd.append("file", f);
    try {
      if (isPdf) {
        toast("正在解析 PDF…");
        const r = await fetch("/api/reports/import?question=" + encodeURIComponent("结合以前的体检，给我综合分析这次报告"), {
          method: "POST", body: fd,
        });
        const d = await r.json();
        if (!r.ok || !d.ok) throw new Error(d.detail || "解析失败");
        toast(`已解析 ${d.panel.length} 项，正在更新档案`, "ok", 2600);
        showReport({ id: d.report.id, name: d.report.name, ext: ".pdf",
          url: "/api/reports/file/" + d.report.id + ".pdf" });
        renderReportAnalysis(d);
        await reloadProfile();
        await refreshSide();
        loadReportList();
      } else {
        toast("正在上传…");
        const r = await fetch("/api/reports/upload", { method: "POST", body: fd });
        const d = await r.json();
        if (!r.ok) throw new Error(d.detail || "上传失败");
        toast("已保存");
        showReport({ id: d.report.id, name: d.report.name, ext: d.report.ext, url: d.url });
        loadReportList();
      }
    } catch (err) {
      toast("没上传成功：" + err.message);
    }
    e.target.value = "";
  };
  loadReportList();
}

async function loadReportList() {
  const list = $("#repList");
  if (!list) return;
  try {
    const d = await api("/api/reports/list");
    const rows = d.reports || [];
    if (!rows.length) { list.innerHTML = ""; return; }
    list.innerHTML = rows.map((r) => `<button class="rep-item" data-id="${esc(r.id)}" data-ext="${esc(r.ext)}">
      <span class="ri-ic">${r.ext === ".pdf" ? "PDF" : "IMG"}</span>
      <span class="ri-body"><b>${esc(r.name)}</b><i>${esc(r.at)}</i></span></button>`).join("");
    if (rows[0] && new URLSearchParams(location.search).get("openreport")) {
      const r0 = rows[0];
      showReport({ id: r0.id, name: r0.name, ext: r0.ext, url: "/api/reports/file/" + r0.id + r0.ext });
    }
    list.querySelectorAll(".rep-item").forEach((b) => {
      b.onclick = () => showReport({ id: b.dataset.id, name: b.textContent.trim(), ext: b.dataset.ext,
        url: "/api/reports/file/" + b.dataset.id + b.dataset.ext });
    });
  } catch (e) { list.innerHTML = ""; }
}

function showReport(r) {
  const box = $("#repViewer");
  if (!box) return;
  if ((r.ext || "").toLowerCase() === ".pdf") {
    box.innerHTML = `<iframe class="rep-frame" src="${esc(r.url)}#toolbar=1&navpanes=0" title="体检报告"></iframe>`;
  } else {
    box.innerHTML = `<img class="rep-img" src="${esc(r.url)}" alt="体检报告">`;
  }
}

function renderReportAnalysis(d) {
  const box = $("#repAnalysis");
  if (!box) return;
  const ab = (d.abnormal || []).map((x) => {
    const low = String(x.text || "").includes("偏低");
    return `<span class="ra-chip ${low ? "low" : "high"}">${esc(x.name)} ${esc(String(x.value))}${esc(x.unit || "")}</span>`;
  }).join("");
  const chg = (d.changes || []).slice(0, 8).map((c) =>
    `<tr><td>${esc(c.name)}</td><td>${esc(String(c.prev))}</td><td>${esc(String(c.now))}</td>
      <td class="${c.delta > 0 ? "up" : c.delta < 0 ? "down" : ""}">${c.delta > 0 ? "+" : ""}${esc(String(c.delta))}</td></tr>`).join("");
  box.classList.remove("hidden");
  box.innerHTML = `
    <div class="ra-hd"><div><b>${esc(d.date)} 的报告解读</b>
      <span>共识别 ${Number(d.panel ? d.panel.length : 0)} 项 · ${d.updated_current ? "已更新为最新体检" : "已存入历史，当前仍以更新的报告为准"}</span></div>
      <span class="ra-badge">AI 已读</span></div>
    ${ab ? `<div class="ra-chips">${ab}</div>` : `<div class="ra-ok">这次没有明显超出参考区间的项目</div>`}
    ${chg ? `<div class="ra-sub">和上一次比</div><table class="ra-table"><thead><tr><th>项目</th><th>上次</th><th>这次</th><th>变化</th></tr></thead><tbody>${chg}</tbody></table>` : ""}
    <div class="ra-text">${esc(d.analysis || "").replace(/\n/g, "<br>")}</div>
    <div class="ra-foot">报告原文已存档；解读只基于报告数值，不替代医生面诊。
      <button class="ghost-btn" id="raTrend" style="margin-left:8px">看化验趋势</button></div>`;
  const tb = $("#raTrend");
  if (tb) tb.onclick = () => openTrend("lab");
}

function openDeviceSheet() {
  openSheet("链接设备", "先接设备，再看细节", `<div class="law">
    <b>接入后能多看到什么</b><br>入睡与醒来时间、深睡/浅睡/快速眼动时长、夜间醒来次数、睡眠规律性。<br><br>
    <b>目前支持</b><br>Apple 健康、华为运动健康、小米运动健康、OPPO/一加健康（导出后导入）。<br><br>
    <b>现在没有设备也能用</b><br>直接跟助手说「今天睡了几个小时」，会按天记下来，先画出时长趋势；等设备接好再补细节。
  </div>`, "");
}

function openTrend(kind) {
  const meta = TREND_META[kind] || { title: "趋势", ask: "" };
  const p = state.profile || {};

  const spanText = (days) => (days <= 1 ? "近 24 小时" : `近 ${days} 天`);
  const dayLabel = (at, days) => {
    const s = String(at || "");
    return days <= 1 ? (s.slice(11, 16) || s.slice(5, 10)) : s.slice(5, 10);
  };
  const noteOf = (rows, days) => {
    if (!rows.length) return "";
    const last = rows[rows.length - 1];
    return `${spanText(days)} · ${rows.length} 次记录，最近一次 ${String(last.at || "").slice(5, 16)}`;
  };

  const render = (days, tab) => {
    clearLive();
    let body = "", mount = null;

    if (kind === "bp") {
      // 日视图：同一天不同时间各画一根；周/月视图：每天只画最后一次
      const src = vitalsIn(days).filter((v) => Number(v.sbp));
      let picked;
      if (days <= 1) {
        picked = src.slice().sort((a, b) => String(a.at || "").localeCompare(String(b.at || "")));
      } else {
        const byDay = new Map();
        src.forEach((v) => {
          const key = String(v.at || "").slice(0, 10);
          const prev = byDay.get(key);
          if (!prev || String(v.at || "") >= String(prev.at || "")) byDay.set(key, v);
        });
        picked = Array.from(byDay.values())
          .sort((a, b) => String(a.at || "").localeCompare(String(b.at || "")));
      }
      const rows = picked.map((v) => ({
        label: dayLabel(v.at, days),
        sbp: Number(v.sbp) || 0,
        dbp: Number(v.dbp) || 0,
        note: v.note || "",
        at: String(v.at || ""),
      }));
      if (rows.length) {
        body = `<div class="bc-card">
            <div class="bc-card-hd"><b>高压 / 低压</b><span>mmHg</span></div>
            <div class="bc-host" id="bcHost"></div>
            <div class="bc-legend">
              <span><i class="bc-sbp"></i>高压</span>
              <span><i class="bc-dbp"></i>低压</span>
            </div>
            <div class="bc-note">${esc(noteOf(rows, days))}</div>
          </div>`;
        mount = () => mountLive($("#bcHost"), (W) => svgGrouped(W, rows, [
          { key: "sbp", cls: "bc-sbp", label: "高压" },
          { key: "dbp", cls: "bc-dbp", label: "低压" },
        ], { h: 236, unit: " mmHg", title: "血压趋势" }));
      } else {
        body = `<div class="bc-empty"><b>${esc(spanText(days))}还没有血压记录</b>
          <span>左栏点「记指标」补一条，柱子就会长出来</span></div>`;
      }
    } else if (kind === "sleep") {
      const log = (p.sleep_log || []).filter((x) => x && x.at && Number(x.hours) > 0);
      const byDay = {};
      log.forEach((x) => { byDay[String(x.at).slice(0, 10)] = Number(x.hours); });
      const todayKey = new Date().toISOString().slice(0, 10);
      const txt = (p.lifestyle || {}).sleep || "";
      const mh = txt.match(/([0-9]+(?:\.[0-9]+)?)/);
      if (mh && byDay[todayKey] == null) byDay[todayKey] = Number(mh[1]);
      const series = [];
      for (let i = days - 1; i >= 0; i--) {
        const dt = new Date(Date.now() - i * 86400000);
        const key = dt.toISOString().slice(0, 10);
        if (byDay[key] != null) series.push({ day: dt.getDate(), value: byDay[key], key });
      }
      const avg = series.length ? series.reduce((a, b) => a + b.value, 0) / series.length : 0;
      body = `<div class="sleep-hd">
          <div class="sleep-avg"><b>${avg ? avg.toFixed(1) : "—"}<small> 小时</small></b>
            <span>平均睡眠 · ${series.length} 天有记录 · 目标 7-9 小时</span></div>
        </div>
        <button class="sleep-device" id="sleepDevice">
          <span class="sd-ic">${icon("pulse", 16)}</span>
          <span class="sd-txt"><b>链接设备以获取更详细的分析</b><i>手环、手表接入后可看入睡时间、深睡时长与规律性</i></span>
          <span class="sd-go">去链接</span>
        </button>
        <div class="bc-card" style="margin-top:10px">
          <div class="bc-card-hd"><b>每天睡多久</b><span>小时</span></div>
          <div class="bc-host" id="bcHost"></div>
          <div class="bc-note">${series.length ? "柱高为当天记录时长；绿=7-9 小时，黄=不足 7，蓝=超过 9" : "这段时间还没有睡眠记录，跟助手说一句「今天睡了几个小时」就会记上"}</div>
        </div>`;
      mount = () => mountLive($("#bcHost"), (W) => svgDayBars(W, { series, days, h: 250 }));
      setTimeout(() => {
        const b = $("#sleepDevice");
        if (b) b.onclick = openDeviceSheet;
      }, 0);
    } else if (kind === "lab") {
      const hist = (p.labs_history || []).slice(-6);
      const HC = [["K", "血钾", "mmol/L"], ["HB", "血红蛋白", "g/L"], ["PLT", "血小板", "×10⁹/L"],
                  ["SCR", "肌酐", "µmol/L"], ["GLU", "血糖", "mmol/L"], ["HBA1C", "糖化", "%"]];
      const histHtml = hist.length ? `<div class="lab-hist">
        <div class="lh-hd"><b>最近 ${hist.length} 次报告</b><span>点「指标」可看当前值</span></div>
        ${HC.map(([code, name, unit]) => {
          const rows = hist.map((h) => ({ d: String(h.date || "").slice(5), v: Number((h.values || {})[code]) }))
            .filter((x) => Number.isFinite(x.v));
          if (!rows.length) return "";
          const vals = rows.map((x) => x.v), lo = Math.min(...vals), hi = Math.max(...vals);
          const bars = rows.map((x) => {
            const hh = hi === lo ? 55 : 24 + ((x.v - lo) / (hi - lo)) * 70;
            return `<i style="height:${hh}%" title="${esc(x.d)} ${x.v}"></i>`;
          }).join("");
          return `<div class="lh-row"><div class="lh-name"><b>${name}</b><em>${unit}</em></div>
            <div class="lh-bars">${bars}</div>
            <div class="lh-now">${rows[rows.length - 1].v}</div></div>`;
        }).join("")}
        <div class="lh-dates"><span>${esc(String(hist[0].date || "").slice(5))}</span><span>${esc(String(hist[hist.length - 1].date || "").slice(5))}</span></div>
      </div>` : "";
      const ab = (state.today && state.today.abnormal) || [];
      const cards = ab.map((x) => {
        const low = x.text.includes("偏低");
        const high = x.text.includes("偏高");
        const cls = low ? "low" : high ? "high" : "ok";
        const badge = String(x.name || "").slice(-1);
        return `<div class="lab-card ${cls}">
          <div class="lc-top"><span class="lc-badge">${esc(badge)}</span><span class="lc-name">${esc(x.name)}</span></div>
          <div class="lc-val">${esc(String(x.value))}<small>${esc(x.unit || "")}</small></div>
          <div class="lc-note">${esc(x.text)}</div></div>`;
      }).join("");
      const extra = (p.labs && p.labs.GLU != null && !ab.some((x) => x.name.includes("血糖")))
        ? `<div class="lab-card ok"><div class="lc-top"><span class="lc-badge">糖</span><span class="lc-name">空腹血糖</span></div>
           <div class="lc-val">${esc(String(p.labs.GLU))}<small>mmol/L</small></div>
           <div class="lc-note">参考 3.9-6.1</div></div>` : "";
      const notes = {
        "血钾": "参考 3.5-5.3。正在吃呋塞米，利尿会把钾排出去；先把这个数拿给医生看，别自己补钾片。",
        "血钠": "参考 137-147。偏低常和利尿剂、喝水多有关，记一下这几天的饮水量，复诊时告诉医生。",
        "血红蛋白": "参考 130-175。同时在吃两种抗栓药，血红蛋白偏低要先排除慢性出血，让医生看一眼。",
        "血小板": "参考 125-350。抗栓药期间血小板偏低，拔牙、做检查前要先说。",
        "血肌酐": "参考 59-104。肌酐偏高说明肾的过滤能力下降，很多药要按肾功能减量，交由医生调整。",
        "丙氨酸氨基转移酶": "参考 9-50。肝酶偏高，近期别加新的保健品，把药单带给医生。",
        "糖化血红蛋白": "参考 4-6。反映近三个月平均血糖，偏高说明这段时间控制得不够稳。",
        "白蛋白": "参考 40-55。白蛋白偏低常和吃得少、营养不够有关，营养师可以跟进。",
      };
      const secs = ab.slice(0, 3).map((x) => `<div class="lab-sec">
        <div class="ls-k">${esc(x.name)} · 参考 ${esc((x.text.match(/参考\s*([\d.\-]+)/) || [])[1] || "—")}</div>
        <div class="ls-big">${esc(x.name)} ${esc(String(x.value))}${esc(x.unit || "")}<span class="ls-tag">${esc(x.text.split("（")[0])}</span></div>
        <div class="ls-p">${esc(notes[x.name] || "把这一项记下来，复诊时给医生看。")}</div></div>`).join("");
      body = `${histHtml}<div class="lab-grid">${cards}${extra}</div>
        ${secs ? `<div class="lab-secs">${secs}</div>` : `<div class="trend-empty">档案里还没有化验记录</div>`}`;
    } else if (kind === "risk") {
      const rows = (state.insights || []).filter((i) => i.tone === "warn");
      body = `<div class="trend-list">${rows.map((i) =>
        `<div class="mrow"><span>${esc(i.title)} · ${esc(i.text)}</span></div>`).join("") || "没有高风险"}</div>`;
    } else {
      body = `<div class="trend-big">${esc(String(p.labs_at || "还没记录").slice(0, 10))}</div>`;
    }

    $("#trendBody").innerHTML = body;
    if (mount) mount();
    $$("#trendTabs button").forEach((b) => b.classList.toggle("on", b.dataset.d === tab));
  };

  const showTabs = (kind === "bp" || kind === "sleep");
  openSheet(meta.title, "", `
    ${showTabs ? `<div class="trend-tabs" id="trendTabs">
      <button data-d="1">日</button><button data-d="7">周</button><button data-d="30" class="on">月</button>
    </div>` : ""}
    <div id="trendBody"></div>
    <div class="trend-ask"><button class="send" id="trendAsk">拿去问顾问团</button></div>`, "");
  if (showTabs) {
    $$("#trendTabs button").forEach((b) => b.onclick = () => render(Number(b.dataset.d), b.dataset.d));
    render(30, "30");
  } else if (kind === "labs_time") {
    renderReportViewer();
  } else {
    render(30, "30");
  }
  $("#trendAsk").onclick = () => {
    closeSheet();
    switchChat("team");
    const inp = $("#input");
    if (inp) { inp.value = askFor(kind); inp.focus(); inp.dispatchEvent(new Event("input")); }
  };
}

const METRIC_COLORS = {
  "血钾": ["#B45309", "#FFFBEB", "#FDE68A"],
  "血钠": ["#1D4ED8", "#EFF6FF", "#BFDBFE"],
  "血红蛋白": ["#B91C1C", "#FEF2F2", "#FECACA"],
  "血小板": ["#7C3AED", "#F5F3FF", "#DDD6FE"],
  "白蛋白": ["#0F766E", "#F0FDFA", "#99F6E4"],
  "糖化血红蛋白": ["#6D28D9", "#F5F3FF", "#DDD6FE"],
  "血肌酐": ["#C2410C", "#FFF7ED", "#FED7AA"],
  "丙氨酸氨基转移酶": ["#92400E", "#FEFCE8", "#FEF08A"],
  "空腹血糖": ["#15803D", "#F0FDF4", "#BBF7D0"],
  "血压": ["#B91C1C", "#FEF2F2", "#FECACA"],
  "睡眠": ["#4338CA", "#EEF2FF", "#C7D2FE"],
  "用药风险": ["#B42318", "#FEF2F2", "#FECACA"],
  "复查": ["#0369A1", "#F0F9FF", "#BAE6FD"],
};

function metricColor(name, fallback) {
  const key = Object.keys(METRIC_COLORS).find((k) => String(name || "").includes(k));
  return (key && METRIC_COLORS[key]) || fallback || ["#0F766E", "#F0FDF4", "#BBF7D0"];
}

function paintRotVars(el, name, fallback) {
  const [fg, bg, line] = metricColor(name, fallback);
  el.style.setProperty("--rot", fg);
  el.style.setProperty("--rot-bg", bg);
  el.style.setProperty("--rot-line", line);
  return fg;
}

function flipSwap(el, render, opts) {
  if (!el) return;
  const reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (reduce) { render(); return; }
  const axis = (opts && opts.axis) || "rotateX";
  el.style.transition = "transform .22s cubic-bezier(.55,.06,.68,.19), opacity .2s ease-in";
  el.style.transform = axis + "(-90deg)";
  el.style.opacity = ".15";
  setTimeout(() => {
    render();
    el.style.transition = "none";
    el.style.transform = axis + "(90deg)";
    void el.offsetWidth;
    el.style.transition = "transform .34s cubic-bezier(.22,.61,.36,1), opacity .3s ease-out";
    el.style.transform = axis + "(0deg)";
    el.style.opacity = "1";
  }, 210);
}

let _labRotTimer = null;

function startLabRot(items) {
  if (_labRotTimer) { clearInterval(_labRotTimer); _labRotTimer = null; }
  const box = $("#labRot");
  if (!box || !items || !items.length) return;
  let i = 0;
  const draw = (el) => {
    const x = items[i % items.length];
    el.className = "ctx ctx-rot";
    paintRotVars(el, x.name, x.tone === "ok" ? ["#15803D", "#F0FDF4", "#BBF7D0"] : ["#B45309", "#FFFBEB", "#FDE68A"]);
    el.innerHTML = `<div class="k">${esc(x.name)} · ${x.tone === "ok" ? "参考" : "偏低/高"}</div>
      <div class="v">${esc(String(x.value))}<small>${esc(x.unit || "")}</small></div>
      <div class="rot-note">${esc(x.note || "")}</div>`;
    i += 1;
  };
  const firstEl = $("#labRot");
  if (firstEl) draw(firstEl);
  const paint = () => {
    const el = $("#labRot");
    if (!el) return;
    flipSwap(el, () => draw(el));
  };
  _labRotTimer = setInterval(paint, 4000);
}

function renderToday() {
  const t = state.today || {};
  const p = state.profile || {};
  const cards = [];
  const labsAll = (t.abnormal || []).map((x) => ({
    name: x.name, value: x.value, unit: x.unit || "",
    note: String(x.text || ""), tone: String(x.text || "").includes("偏低") ? "warm" : "hot",
  }));
  const glu = (p.labs || {}).GLU;
  if (glu != null && !labsAll.some((x) => String(x.name).includes("血糖"))) {
    labsAll.push({ name: "空腹血糖", value: glu, unit: "mmol/L", note: "参考 3.9-6.1", tone: "ok" });
  }
  if (labsAll.length) {
    cards.push(`<div class="ctx ctx-rot ${labsAll[0].tone === "ok" ? "" : labsAll[0].tone}" id="labRot" data-trend="lab"></div>`);
  }
  if (t.n_high) {
    cards.push(`<div class="ctx hot" data-trend="risk"><div class="k">用药高风险</div><div class="v">${t.n_high}<small>条</small></div></div>`);
  }
  const v = (t.vitals && t.vitals.latest) || {};
  if (v.sbp) {
    const hi = Number(v.sbp) >= 150;
    const spark = (t.vitals.recent || []).filter((x) => x.sbp).map((x) => Number(x.sbp));
    cards.push(`<div class="ctx ${hi ? "hot" : ""}" data-trend="bp" style="grid-column:span 2">
      <div class="k">血压 · 最近一次</div>
      <div style="display:flex;align-items:flex-end;gap:8px">
        <div class="v">${esc(v.sbp)}<small>/${esc(v.dbp || "?")} mmHg</small></div>
        ${spark.length > 2 ? sparkline(spark) : ""}
      </div>
      <div style="font-size:10.5px;color:var(--muted);margin-top:1px">${esc(String(v.at || "").slice(5, 16))}${v.note ? " · " + esc(v.note) : ""}</div>
    </div>`);
  }

  const sleep = (p.lifestyle || {}).sleep || "";
  if (sleep) {
    const h = (sleep.match(/(\d+(?:\.\d+)?)\s*(?:个)?小时/) || [])[1];
    cards.push(h
      ? `<div class="ctx" data-trend="sleep"><div class="k">睡眠</div><div class="v">${esc(h)}<small>小时</small></div></div>`
      : `<div class="ctx"><div class="k">睡眠</div><div class="v" style="font-size:12.5px;line-height:1.4">${esc(sleep.slice(0, 10))}</div></div>`);
  }
  if (t.days_since_labs != null) {
    cards.push(`<div class="ctx ${t.days_since_labs > 90 ? "warm" : ""}" data-trend="labs_time"><div class="k">距上次体检</div>
      <div class="v">${t.days_since_labs}<small>天</small></div></div>`);
  }
  if (!cards.length) cards.push(`<div class="ctx"><div class="k">档案</div><div class="v" style="font-size:13px">还没填</div></div>`);
  $("#ctxGrid").innerHTML = cards.join("");
  startLabRot(labsAll);
  $("#ctxGrid").onclick = (e) => {
    const c = e.target.closest("[data-trend]");
    if (c) openTrend(c.dataset.trend);
  };
  $("#ctxDate").textContent = (t.date || "").slice(5) + " " + (t.weekday || "");
  $("#topDate").textContent = (t.date || "") + " " + (t.weekday || "");

  const list = (t.slots || []).filter((s) => s.n > 0);
  const nowMin = new Date().getHours() * 60 + new Date().getMinutes();
  const mins = (s) => { const [h, mm] = String(s.time || "0:0").split(":").map(Number); return h * 60 + (mm || 0); };
  const next = list.find((s) => mins(s) >= nowMin) || list[0];
  $("#doseList").innerHTML = next ? (() => {
    const names = (next.items || []).map((x) => String(x).split(/\s+/)[0]).filter(Boolean);
    const shown = names.slice(0, 2).join("、") + (names.length > 2 ? ` 等 ${names.length} 种` : "");
    return `<button class="next-dose" id="nextDose">
      <span class="nd-t">${esc(next.time)}</span>
      <span class="nd-b"><b>${esc(next.label)}</b><span>${esc(shown)}</span></span>
      <span class="nd-go">查看 →</span></button>`;
  })() : "";
  const nd = $("#nextDose");
  if (nd) nd.onclick = openSchedulePlugin;
  const n = (t.n_meds || 0);
  $("#headSub").textContent = `${visibleAgents().length} 位顾问`;
}

const QUICK = [
  ["药", "这些药能一起吃吗", "pharmacist"],
  ["晕", "最近老头晕，起夜也多", "chronic"],
  ["吃", "胃口不好，该吃点什么", "nutrition"],
  ["睡", "晚上睡不好，心里闷", "companion"],
];

function renderQuick() {
  $("#quickAsk").innerHTML = QUICK.map(([tag, q]) => `
    <button data-q="${esc(q)}"><span>${tag}</span>${esc(q)}</button>`).join("");
  $$("#quickAsk button").forEach((b) => b.onclick = () => send(b.dataset.q));
}

/* ---------------------------------------------------------------- 右栏 */
function visibleAgents() {
  return (state.agents || []).filter((a) => !(a.id === "companion" && state.plugins && !state.plugins.xl));
}

function renderAgents() {
  const list = visibleAgents();
  $("#agentList").innerHTML = list.map((a) => `
    <button class="agent-row" data-aid="${a.id}">
      <span class="avatar ${a.id === "companion" ? "photo" : ""}" style="background:${a.accent}14;color:${a.accent}">${a.id === "companion" ? '<img src="/assets/pet_states/normal.png" alt="">' : icon(a.icon, 15)}</span>
      <span><span class="nm">${esc(a.name)}</span><br><span class="rl">${esc(a.title)}</span></span>
      <span class="st">${a.id === "advisor" ? "去会诊 →" : "单独问 →"}</span>
    </button>`).join("");
  $$("#agentList .agent-row").forEach((b) => {
    b.onclick = () => {
      if (b.dataset.aid === "advisor") switchChat("team");
      else if (b.dataset.aid === "companion") openZone();
      else switchChat("agent", b.dataset.aid);
    };
  });
  setWho(visibleAgents());
}

function setWho(list) {
  const box = $("#teamAvatars");
  if (!box) return;
  const arr = (list || []).filter(Boolean);
  box.innerHTML = arr.map((a) => a.id === "companion"
    ? `<span class="avatar photo" title="${esc(a.name)}"><img src="/assets/pet_states/normal.png" alt=""></span>`
    : `<span class="avatar" title="${esc(a.name)}" style="background:${a.accent}18;color:${a.accent}">${icon(a.icon, 13)}</span>`).join("");
  box.style.display = arr.length ? "" : "none";
}

function renderInsights() {
  const list = state.insights || [];
  $("#insightList").innerHTML = list.length ? list.map((i) => `
    <div class="insight ${i.tone || ""}">
      <div class="it">${icon(INS_ICON[i.kind] || "compass", 13)}${esc(i.title)}</div>
      <div class="ix">${esc(i.text)}${i.detail ? " · " + esc(String(i.detail).slice(0, 46)) : ""}</div>
    </div>`).join("") : `<div class="ix" style="color:var(--muted);font-size:12px">还没有洞察</div>`;
  $("#insightAt").textContent = "刚刚";
}

function renderMemory() {
  const mem = realMemories(state.profile && state.profile.memory);
  $("#memList").innerHTML = mem.length ? mem.map((m) => `
    <div class="mem"><span class="when">${esc(fmtWhen(m.at))}</span>
      <span class="txt"><i class="mtag">${esc(KIND_CN[m.kind] || "记录")}</i>${esc(m.text)}</span>
      <button class="del" data-mid="${esc(m.id)}" title="忘掉">${icon("close", 11)}</button></div>`).join("")
    : `<div style="font-size:12px;color:var(--muted)">还没记住什么</div>`;
  $$("#memList .del").forEach((b) => b.onclick = async () => {
    await api("/api/profile/memory/" + b.dataset.mid, { method: "DELETE" });
    await reloadProfile();
    toast("已忘掉这条");
  });
}

function renderFamily() {
  const p = state.profile || {};
  const fam = (p.family || [])[0];
  $("#familyBox").innerHTML = fam
    ? `<div class="family"><span class="avatar" style="background:var(--brand-soft);color:var(--brand)">${icon("user", 15)}</span>
        <span><span class="nm">${esc(fam.name || "家人")}</span><br><span class="rl">${esc(fam.relation || "家属")}</span></span></div>`
    : `<div style="font-size:12px;color:var(--muted)">还没填家人。填了才能把每日报告发给他。</div>`;
  const st = $("#syncState");
  const rem = state.reminders || {};
  const hook = rem.config && rem.config.webhook;
  st.className = "sync-state" + (hook ? " ok" : "");
  st.querySelector("span").textContent = hook ? "企业微信已接通，可发报告" : "企业微信未配置";
}

/* ---------------------------------------------------------------- 对话留存 */
function histKey(kind) {
  const pid = (state.profile && state.profile.id) || "default";
  return `anxin_hist_${pid}_${kind}`;
}

function trimHist(html) {
  if (html.length < 500000) return html;
  const box = document.createElement("div");
  box.innerHTML = html;
  while (box.innerHTML.length > 400000 && box.children.length > 1) box.firstElementChild.remove();
  return box.innerHTML;
}

function saveHist() {
  try {
    localStorage.setItem(histKey("team"), trimHist($("#stream").innerHTML));
    localStorage.setItem(histKey("xl"), trimHist($("#xlStream").innerHTML));
  } catch (e) { /* 存不下就算了，不影响聊天 */ }
}

function restoreHist() {
  let any = false;
  try {
    const t = localStorage.getItem(histKey("team"));
    if (t && t.trim()) { $("#stream").innerHTML = t; any = true; }
    const x = localStorage.getItem(histKey("xl"));
    if (x && x.trim()) { $("#xlStream").innerHTML = x; $("#xlStream").dataset.loaded = "1"; }
  } catch (e) {}
  const box = $("#stream");
  box.scrollTop = box.scrollHeight;
  return any;
}

/* ---------------------------------------------------------------- 新手教程 */
const TOUR_STEPS = [
  ["#stream", "会诊区", "哪儿不舒服、在吃什么药，直接说一句就行。顾问团会按问题决定谁来看。"],
  ["#input", "也能拍照和传文件", "药盒、体检单拍一张；或者用左边的回形针传文字。说不清药名就照药盒念。"],
  ["#agentList", "这些人分别管什么", "点首席健康管家回顾问团；点别的名字，只和他一个人聊。"],
  ["#doseList", "下一次用药", "这里显示下一顿该吃什么，点开就是整张时间表，能拖动、改时间。"],
  ["#btnPlugins", "插件", "小安、用药提醒、每日报告都在这里开关。"],
  ["#btnApi", "接口", "想换模型或接自己的 API，在这里填地址、Key 和模型名。"],
  ["#btnCare", "极简模式", "字不够大就开这个，整页会放大。"],
];

function startTour() {
  let i = 0;
  const hl = document.createElement("div");
  hl.className = "tour-hl";
  const tip = document.createElement("div");
  tip.className = "tour-tip";
  document.body.appendChild(hl);
  document.body.appendChild(tip);

  const finish = () => {
    hl.remove();
    tip.remove();
    try { localStorage.setItem(`anxin_tour_${(state.profile && state.profile.id) || "default"}`, "1"); } catch (e) {}
  };

  const show = () => {
    const [sel, title, text] = TOUR_STEPS[i];
    const el = document.querySelector(sel);
    if (!el) { i += 1; return i < TOUR_STEPS.length ? show() : finish(); }
    el.scrollIntoView({ block: "center", behavior: "smooth" });
    requestAnimationFrame(() => {
      const r = el.getBoundingClientRect();
      hl.style.left = (r.left - 8) + "px";
      hl.style.top = (r.top - 8) + "px";
      hl.style.width = (r.width + 16) + "px";
      hl.style.height = (r.height + 16) + "px";
      const below = r.bottom + 14;
      tip.style.left = Math.max(12, Math.min(window.innerWidth - 340, r.left)) + "px";
      tip.style.top = (below + 210 < window.innerHeight ? below : Math.max(12, r.top - 210)) + "px";
    });
    tip.innerHTML = `<div class="tt">${esc(title)}</div><p>${esc(text)}</p>
      <div class="tf"><span>${i + 1} / ${TOUR_STEPS.length}</span><span class="grow"></span>
      <button class="ghost-btn" id="tourSkip">跳过</button>
      <button class="send" id="tourNext">${i === TOUR_STEPS.length - 1 ? "开始用" : "下一步"}</button></div>`;
    $("#tourSkip").onclick = finish;
    $("#tourNext").onclick = () => { i += 1; if (i >= TOUR_STEPS.length) finish(); else show(); };
  };
  show();
}

function maybeTour() {
  try {
    const key = `anxin_tour_${(state.profile && state.profile.id) || "default"}`;
    if (localStorage.getItem(key)) return;
    if (localStorage.getItem("anxin_tour")) return;
    setTimeout(startTour, 400);
  } catch (e) {}
}

/* ---------------------------------------------------------------- 欢迎区 */
function renderWelcome() {
  const p = state.profile || {};
  const name = p.name || "";
  $("#stream").innerHTML = `
    <div class="welcome">
      <div class="eyebrow">药相安 · 家庭健康顾问团</div>
      <h2>${esc(hourGreet())}${name ? "，" + esc(name) : ""}<br>今天想聊点什么？</h2>
      <div class="sugs">
        <button data-q="我这几天老是头晕，晚上起夜三四次，是不是药吃错了？"><b>头晕、起夜多</b>是不是药的问题</button>
        <button data-q="这些药能不能一起吃？饭前还是饭后？"><b>药怎么吃</b>有没有冲突</button>
        <button data-q="我胃口不好，血压血糖都不太稳，该吃点什么？"><b>吃什么</b>把指标吃稳一点</button>
        <button data-q="白天一个人在家，心里闷，晚上也睡不好"><b>心里闷</b>找个人说说话</button>
      </div>
    </div>`;
  $$("#stream .sugs button").forEach((b) => b.onclick = () => send(b.dataset.q));
}

/* ---------------------------------------------------------------- 送出一条 */
function addThought(teamEl, d) {
  const ul = teamEl.querySelector(".live-steps");
  const btn = teamEl.querySelector(".live");
  if (!ul) return;
  const name = ((state.lastAgents || []).find((a) => a.id === d.agent) || {}).short || "顾问";
  (d.steps || []).slice(0, 2).forEach((s) => {
    const li = document.createElement("li");
    li.innerHTML = `<b>${esc(name)}</b> ${esc(String(s).slice(0, 60))}`;
    ul.appendChild(li);
  });
  const total = (state.lastAgents || []).length || 5;
  const nEl = btn && btn.querySelector(".live-n");
  if (nEl) nEl.textContent = `${Math.min(ul.children.length, total)}/${total}`;
  if (btn && !btn.dataset.bound) {
    btn.dataset.bound = "1";
    btn.onclick = () => {
      const wrap = teamEl.querySelector(".live-steps-wrap");
      if (wrap) wrap.classList.toggle("hidden");
    };
  }
}

function pushXiaoan(text) {
  const el = document.createElement("div");
  el.className = "msg msg-plain";
  el.innerHTML = `<div class="bubble-plain xiaoan"><span class="adv-tag xiaoan-tag">小安</span>${esc(text).replace(/\n/g, "<br>")}</div>`;
  $("#stream").appendChild(el);
  scrollBottom();
}

const TTS_VOICES = [
  ["zh-CN-XiaoxiaoNeural", "晓晓 · 温和女声", "最像家里人，语速慢"],
  ["zh-CN-XiaoyiNeural", "晓伊 · 活泼女声", "轻快一点，适合日常"],
  ["zh-CN-YunxiNeural", "云希 · 青年男声", "清爽，不像播报"],
  ["zh-CN-YunjianNeural", "云健 · 沉稳男声", "低沉，适合讲结论"],
  ["zh-CN-YunyangNeural", "云扬 · 新闻男声", "字正腔圆，稍正式"],
  ["zh-CN-liaoning-XiaobeiNeural", "晓北 · 东北女声", "有地方味，亲切"],
];

function ttsVoice() {
  return localStorage.getItem("anxin_tts_voice") || "zh-CN-XiaoxiaoNeural";
}

let _ttsAudio = null;

async function speakText(text) {
  const spoken = humanVoiceText(text);
  if (!spoken) return;
  try {
    if (_ttsAudio) { _ttsAudio.pause(); _ttsAudio = null; }
    const resp = await fetch("/api/tts", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text: spoken.slice(0, 560), voice: ttsVoice() }),
    });
    if (!resp.ok) throw new Error("tts " + resp.status);
    const blob = await resp.blob();
    _ttsAudio = new Audio(URL.createObjectURL(blob));
    _ttsAudio.play().catch(() => {});
  } catch (e) {
    // 离线或接口失败：退回系统语音
    try {
      const u = new SpeechSynthesisUtterance(spoken.slice(0, 520));
      u.lang = "zh-CN"; u.rate = 0.86;
      speechSynthesis.cancel(); speechSynthesis.speak(u);
    } catch (err) {}
  }
}

function openVoicePicker() {
  const cur = ttsVoice();
  openSheet("语音音色", "神经网络音色，比系统 TTS 自然", `
    <div class="asr-list">${TTS_VOICES.map(([k, n, d]) => `<label class="asr-row">
      <input type="radio" name="tts" value="${k}" ${cur === k ? "checked" : ""}>
      <span class="asr-body"><b>${n}</b><span>${d}</span></span></label>`).join("")}</div>
    <div style="display:flex;gap:8px;margin-top:12px">
      <button class="ghost-btn" id="ttsDemo">试听</button>
      <button class="send" id="ttsSave">用这个</button>
    </div>
    <div class="note" style="margin-top:8px">需要联网；断网会自动退回系统语音。</div>`, "");
  $("#ttsDemo").onclick = () => {
    const v = (document.querySelector('input[name="tts"]:checked') || {}).value || cur;
    localStorage.setItem("anxin_tts_voice", v);
    speakText("王大爷，今天血压一百三十，比昨天稳一点。药按时吃，别自己加量，有不舒服就告诉我。");
    
  };
  $("#ttsSave").onclick = () => {
    const v = (document.querySelector('input[name="tts"]:checked') || {}).value || cur;
    localStorage.setItem("anxin_tts_voice", v);
    closeSheet(); toast("音色已换");
  };
}

function humanVoiceText(text) {
  let t = String(text || "");
  t = t.replace(/```[\s\S]*?```/g, " ");
  t = t.replace(/[*#`>_]/g, "");
  t = t.replace(/^\s*[-•·]\s*/gm, "");
  t = t.replace(/\n{2,}/g, "。");
  t = t.replace(/\n/g, "，");
  t = t.replace(/[：:]\s*/g, "，");
  t = t.replace(/（[^）]*）/g, "");
  t = t.replace(/[“”"']/g, "");
  t = t.replace(/。{2,}/g, "。");
  t = t.replace(/，{2,}/g, "，");
  return t.replace(/\s+/g, " ").trim();
}

function pushAdvisor(text) {
  const el = document.createElement("div");
  el.className = "msg msg-plain";
  el.innerHTML = `<div class="bubble-plain advisor"><span class="adv-tag">顾问团</span>${esc(text).replace(/\n/g, "<br>")}</div>`;
  $("#stream").appendChild(el);
  scrollBottom();
}

function pushPlain(text) {
  const el = document.createElement("div");
  el.className = "msg msg-plain";
  el.innerHTML = `<div class="bubble-plain">${esc(text).replace(/\n/g, "<br>")}</div>`;
  $("#stream").appendChild(el);
  scrollBottom();
}

function pushUserImage(src) {
  const w = $("#stream .welcome");
  if (w) w.remove();
  const el = document.createElement("div");
  el.className = "msg msg-user";
  el.innerHTML = `<div class="bubble-user bubble-img"><img src="${src}" alt="发来的图片"></div>`;
  $("#stream").appendChild(el);
  scrollBottom();
}

function pushUser(text) {
  if (window.__skipEcho) { window.__skipEcho = false; return; }
  const w = $("#stream .welcome");
  if (w) w.remove();
  const el = document.createElement("div");
  el.className = "msg msg-user";
  el.innerHTML = `<div class="bubble-user">${esc(text)}</div>`;
  $("#stream").appendChild(el);
  scrollBottom();
}

function scrollBottom() {
  const s = $("#stream");
  s.scrollTop = s.scrollHeight;
}

function buildConsult(plan) {
  state.lastAgents = plan.agents || [];
  const el = document.createElement("div");
  el.className = "team";
  const agents = plan.agents || [];
  el.innerHTML = `
    <div class="team-hd">
      <div class="avatars">${agents.map((a) => `<span class="avatar" style="background:${a.accent}18;color:${a.accent}">${icon(a.icon, 14)}</span>`).join("")}</div>
      <div class="hd-main"><div class="tt">${plan.solo ? "直接回答" : "顾问团会诊"} · ${agents.length} 位</div>
        <div class="ts"><span>${plan.solo ? "由他一个人回答" : "各科独立给出结论后投票"}</span>${plan.model ? `<span class="head-chip">${esc(plan.model)}</span>` : ""}</div></div>
      <div class="grow"></div>
      <button class="live" type="button"><i></i><span class="live-t">在看</span><span class="live-n">0/${agents.length}</span></button>
    </div>
    <div class="live-steps-wrap hidden"><ul class="live-steps"></ul></div>
    <div class="consult-now"><span class="typing"><i></i><i></i><i></i></span>
      <span id="nowText">顾问团在看…</span></div>
    <div class="opinions hidden"></div>`;
  const box = el.querySelector(".opinions");
  agents.forEach((a) => {
    const row = document.createElement("div");
    row.className = "opinion";
    row.dataset.aid = a.id;
    row.innerHTML = `
      <div class="opinion-row">
        <span class="avatar" style="background:${a.accent}14;color:${a.accent}">${icon(a.icon, 15)}</span>
        <div class="op-body">
          <div class="op-top"><span class="op-name">${esc(a.name)}</span>
            <span class="op-role">${esc(a.title)}</span></div>
          <div class="op-headline" style="color:var(--muted);font-weight:400;font-size:12.5px">${esc(a.why || "正在看…")}</div>
          <div class="skeleton" style="width:72%;margin-top:7px"></div>
          <div class="skeleton" style="width:46%;margin-top:5px"></div>
        </div>
      </div>`;
    box.appendChild(row);
  });
  return el;
}

function fillOpinion(teamEl, op) {
  const row = teamEl.querySelector(`.opinion[data-aid="${op.agent}"]`);
  const now = teamEl.querySelector("#nowText");
  if (now) now.textContent = `${op.short || op.name} 看完了`;
  if (!row) return;
  const [cls, label] = STANCE[op.stance] || STANCE.caution;
  row.innerHTML = `
    <div class="opinion-row">
      <span class="avatar" style="background:${op.accent || "#0F766E"}14;color:${op.accent || "#0F766E"}">${icon(op.icon || "compass", 15)}</span>
      <div class="op-body">
        <div class="op-top"><span class="op-name">${esc(op.name)}</span>
          <span class="op-role">${esc(op.title || "")}</span>
          <span class="stance ${cls}">${label}</span></div>
        <div class="op-headline">${esc(op.headline)}</div>
        ${(op.points || []).length ? `<ul class="op-points">${op.points.map((p) => `<li>${esc(p)}</li>`).join("")}</ul>` : ""}
        ${(op.actions || []).length ? `<div class="op-act">${op.actions.map((a) => `<span>${esc(a)}</span>`).join("")}</div>` : ""}
        ${(op.steps || []).length ? `<details class="op-think" ${state.showThinking ? "open" : ""}>
          <summary>思考过程 · ${op.steps.length} 步</summary>
          <ol>${op.steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ol>
          <div class="think-meta"><span class="model-chip">${esc(op.model || "模型")}</span>
            <span>${op.source === "model" ? "模型会诊" : "规则兜底"}</span>
            ${op.ms ? `<span>${(op.ms / 1000).toFixed(1)}s</span>` : ""}</div>
        </details>` : ""}
        <div class="op-meta">${op.source === "model" ? "模型会诊" : "规则兜底"}${op.ms ? " · " + (op.ms / 1000).toFixed(1) + "s" : ""}${op.degraded ? " · 已降级" : ""}</div>
      </div>
    </div>`;
}

function renderThought(teamEl, data) {
  const row = teamEl.querySelector(`.opinion[data-aid="${data.agent}"]`);
  if (!row) return;
  const steps = data.steps || [];
  const a = (state.agents || []).find((x) => x.id === data.agent) || {};
  row.innerHTML = `
    <div class="opinion-row">
      <span class="avatar" style="background:${a.accent || "#0F766E"}14;color:${a.accent || "#0F766E"}">${icon(a.icon || "compass", 15)}</span>
      <div class="op-body">
        <div class="op-top"><span class="op-name">${esc(a.name || "")}</span>
          <span class="op-role">${esc(a.title || "")}</span>
          <span class="stance thinking">在看</span></div>
        <ul class="live-steps">${steps.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>
      </div>
    </div>`;
}

function setThinking(on) {
  state.showThinking = !!on;
  localStorage.setItem("anxin_think", on ? "1" : "0");
  $("#btnThink").classList.toggle("is-on", !!on);
  $$("#stream .op-think").forEach((d) => { d.open = !!on; });
}

async function renderStill() {
  const q = new URLSearchParams(location.search).get("q") || "";
  const d = await api("/api/team/demo" + (q ? "?question=" + encodeURIComponent(q) : ""), { method: "POST" });
  const stream = $("#stream");
  stream.innerHTML = "";
  const team = buildConsult(d.plan);
  stream.appendChild(team);
  (d.opinions || []).forEach((o) => fillOpinion(team, o));
  renderVote(team, d.vote);
  renderFinal(team, { ...d.final, model: d.plan.model || "" }, q);
  const live = team.querySelector(".live");
  if (live) live.remove();
  const now = team.querySelector(".consult-now");
  if (now) now.remove();
  const ts = team.querySelector(".ts");
  if (ts) ts.textContent = d.final.solo
    ? `由${d.final.solo_name || "他"}一个人回答`
    : `${d.final.n_agents} 位顾问 · 各科独立给出结论后投票`;
}

function renderVote(teamEl, v) {
  const t = v.tally || {};
  const total = Math.max(1, v.total || 1);
  const seg = [["agree", "#047857", "可以"], ["caution", "#B45309", "谨慎"], ["alert", "#B42318", "先别"]];
  const el = document.createElement("div");
  el.className = "vote hidden";
  el.innerHTML = `
    <div class="vote-top"><span class="risk-dot risk-${v.risk}"></span>
      <b>投票 · ${esc(v.consensus)}</b>
      <span style="color:var(--muted)">风险${RISK_CN[v.risk] || ""} · 平均把握 ${Math.round((v.avg_confidence || 0) * 100)}%</span></div>
    <div class="vote-bar">${seg.map(([k, c]) => t[k] ? `<i style="flex:${t[k]} 1 0;background:${c}"></i>` : "").join("")}</div>
    <div class="vote-legend">${seg.map(([k, c, n]) => `<span><i style="background:${c}"></i>${n} ${t[k] || 0}</span>`).join("")}</div>
    ${(v.dissent || []).length ? `<div class="dissent">不完全一致：${v.dissent.map((d) => esc((d.short || d.name) + "担心「" + d.headline + "」")).join("；")}</div>` : ""}`;
  teamEl.appendChild(el);
}

function typeText(el, text, done) {
  el.textContent = "";
  el.classList.add("typing");
  let i = 0;
  const caret = document.createElement("span");
  caret.className = "typing-caret";
  const finish = () => {
    clearTimeout(el._t);
    el.classList.remove("typing");
    el.innerHTML = mdLite(text);
    if (done) done();
  };
  el._finish = finish;
  const step = () => {
    i = Math.min(text.length, i + 2);
    el.textContent = text.slice(0, i);
    if (i >= text.length) { finish(); return; }
    el._t = setTimeout(step, 26);
  };
  step();
}

function typeInto(el, text, speed, done) {
  el.textContent = "";
  let i = 0;
  const step = () => {
    i = Math.min(text.length, i + 2);
    el.textContent = text.slice(0, i);
    if (i >= text.length) { if (done) done(); return; }
    el._t = setTimeout(step, speed);
  };
  el._finish = () => { clearTimeout(el._t); el.textContent = text; if (done) done(); };
  step();
}

function renderRichBody(box, text) {
  const lines = String(text || "").split(/\n+/).map((x) => x.trim()).filter(Boolean);
  let ul = null;
  lines.forEach((ln) => {
    const item = ln.replace(/^[-·•]\s*/, "");
    if (ln !== item && item) {
      if (!ul) { ul = document.createElement("ul"); ul.className = "rich-list"; box.appendChild(ul); }
      const li = document.createElement("li");
      li.innerHTML = mdLite(item);
      ul.appendChild(li);
    } else {
      ul = null;
      const p = document.createElement("p");
      p.innerHTML = mdLite(ln);
      box.appendChild(p);
    }
  });
}

function renderFinal(teamEl, f, question) {
  const el = document.createElement("div");
  el.className = "final rich";
  const solo = f.solo;
  const text = String(f.text || "").trim();
  const m = text.match(/^([\s\S]{6,90}?[。！？])/);
  let head = m ? m[1] : text.slice(0, 90);
  let rest = m ? text.slice(m[0].length).trim() : text.slice(head.length).trim();

  el.innerHTML = `
    <div class="rich-head">
      <span class="rich-ico">${icon("spark", 14)}</span>
      <span class="rich-title">${solo ? "回答" : "会诊结论"}</span>
      <span class="rich-chips">
        <i>${solo ? esc(f.solo_name || "") : (f.n_agents || 0) + " 位顾问"}</i>
        ${f.model ? `<i>${esc(f.model)}</i>` : ""}
        <i>${f.minutes || "—"} 分钟</i>
      </span>
    </div>
    <div class="rich-lead"></div>
    <div class="rich-body"></div>
    <div class="rich-acts">
      <button class="mini-btn" data-act="remember">${icon("plus", 12)}记住这条</button>
      <button class="mini-btn" data-act="report">${icon("file", 12)}生成今日报告</button>
      <button class="mini-btn" data-act="share">${icon("share", 12)}发给孩子</button>
      <button class="proc-btn" id="richSkip" style="margin-left:2px">显示全文</button>
    </div>`;

  const lead = el.querySelector(".rich-lead");
  const body = el.querySelector(".rich-body");
  const skip = el.querySelector("#richSkip");
  skip.onclick = () => {
    lead._finish && lead._finish();
    body.innerHTML = "";
    renderRichBody(body, rest);
    skip.remove();
  };
  typeInto(lead, head, 24, () => {
    renderRichBody(body, rest);
    skip.remove();
    if (state.plugins && state.plugins.voice) speakText(f.text);
  });

  const box = teamEl.querySelector(".opinions");
  const vote = teamEl.querySelector(".vote");
  if (box && (f.n_agents || 0) > 1) {
    const btn = document.createElement("button");
    btn.className = "proc-btn";
    btn.innerHTML = `${icon("compass", 12)}他们是怎么讨论的 <span class="n">${f.n_agents} 位</span>`;
    btn.onclick = () => {
      const willShow = box.classList.contains("hidden");
      box.classList.toggle("hidden", !willShow);
      if (vote) vote.classList.toggle("hidden", !willShow);
      const n = btn.querySelector(".n");
      if (n) n.textContent = willShow ? "收起" : "展开";
    };
    el.querySelector(".rich-acts").appendChild(btn);
  }
  el.querySelector('[data-act="remember"]').onclick = () => openMemory(f.text.slice(0, 120));
  el.querySelector('[data-act="report"]').onclick = () => openReport();
  el.querySelector('[data-act="share"]').onclick = () => sendReport();
  teamEl.appendChild(el);
}


function appendSys(text) {  const el = document.createElement("div");
  el.className = "msg msg-sys";
  el.textContent = text;
  $("#stream").appendChild(el);
  scrollBottom();
}

async function reloadProfile() {
  const d = await api("/api/profile");
  applyProfile(d);
  renderPerson(); renderMemory(); renderFamily(); renderToday();
}

/* ---------------------------------------------------------------- 输入框 */
function resizeInput() {
  const t = $("#input");
  t.style.height = "auto";
  t.style.height = Math.min(140, Math.max(44, t.scrollHeight)) + "px";
}

function clearAttach() {
  state.attach = [];
  $("#attachChips").classList.add("hidden");
  $("#attachChips").innerHTML = "";
}

function renderAttach() {
  const box = $("#attachChips");
  if (!state.attach.length) { box.classList.add("hidden"); return; }
  box.classList.remove("hidden");
  box.innerHTML = state.attach.map((m, i) => `<span class="chip">${esc(m.raw || m)}<button data-i="${i}">×</button></span>`).join("");
  box.querySelectorAll("button").forEach((b) => b.onclick = () => {
    state.attach.splice(Number(b.dataset.i), 1); renderAttach();
  });
}

/* ---------------------------------------------------------------- 点顾问：直接切到他的对话 */
function enterAgentChat(aid) {
  switchChat("agent", aid);
}

/* ---------------------------------------------------------------- 报告 */
async function openReport() {
  openSheet("今日健康报告", "直接看，不用另存",
    `<div class="rep-bar"><span class="rep-hint" id="repStatus">正在生成 PDF…</span><span style="flex:1"></span>
       <button class="mini-btn hidden" id="repRetry">重试</button></div>
     <div class="rep-viewer" id="repBox"><div class="rep-empty">正在生成今天的报告…</div></div>`,
    `<div class="grow"></div><button class="ghost-btn" id="repSend">${icon("share", 13)}发给孩子</button>
     <a class="ghost-btn" id="repOpen" target="_blank" style="text-decoration:none">${icon("file", 13)}新窗口打开</a>`);
  const box = $("#repBox");
  const status = $("#repStatus");
  const retry = $("#repRetry");
  const showPdf = (name) => {
    const url = "/api/report/file/" + encodeURIComponent(name);
    box.innerHTML = `<iframe class="rep-frame" src="${url}#toolbar=1&navpanes=0" title="今日健康报告"></iframe>`;
    const open = $("#repOpen");
    if (open) open.href = url;
    if (status) status.textContent = "已生成 · " + name;
    if (retry) retry.classList.add("hidden");
  };
  const fail = (msg) => {
    box.innerHTML = `<div class="rep-empty">生成失败：${esc(msg)}<br><button class="send" id="repRetry2" style="margin-top:12px">再试一次</button></div>`;
    const b = $("#repRetry2");
    if (b) b.onclick = () => load(3);
  };
  const load = async (tries) => {
    if (status) status.textContent = "正在生成 PDF…";
    if (retry) retry.classList.add("hidden");
    try {
      const out = await api("/api/report/daily");
      if (out && out.ok && out.name) { showPdf(out.name); return; }
      fail((out && out.detail) || "未知原因");
    } catch (e) {
      if (tries > 1) {
        if (status) status.textContent = "后台没响应，正在重试…";
        setTimeout(() => load(tries - 1), 2000);
        return;
      }
      // 再给一次机会：先看最近生成的一份，别让页面空着
      try {
        const last = await api("/api/report/latest");
        if (last && last.ok && last.name) {
          showPdf(last.name);
          if (status) status.textContent = "这次没生成成功，先看最近一份 · " + last.name;
          return;
        }
      } catch (e2) {}
      fail(e.message || String(e));
    }
  };
  const send = $("#repSend");
  if (send) send.onclick = () => sendReport();
  if (retry) retry.onclick = () => load(3);
  load(3);
}

function scrollStream() {
  const s = $("#stream");
  if (s) s.scrollTop = s.scrollHeight;
}

const TOOL_CMDS = [
  [/^\/提醒\s*(\d{1,2}[:：]\d{2})\s*(.*)$/, (m) => ({ name: "create_reminder", args: { time: m[1].replace("：", ":"), label: "用药", meds: m[2] ? [m[2]] : ["按医嘱服药"] } })],
  [/^\/打开\s*(用药提醒|提醒)/, () => ({ name: "open_page", args: { page: "schedule" } })],
  [/^\/打开\s*(情感陪伴|小安)/, () => ({ name: "open_page", args: { page: "companion" } })],
  [/^\/打开\s*(记忆|全局记忆)/, () => ({ name: "open_page", args: { page: "memory" } })],
  [/^\/打开\s*(插件)/, () => ({ name: "open_page", args: { page: "plugins" } })],
  [/^\/报告/, () => ({ name: "send_report", args: {} })],
  [/^\/导出/, () => ({ name: "export_profile", args: {} })],
  [/^\/通知\s*(.+)$/, (m) => ({ name: "notify", args: { title: "药相安", text: m[1] } })],
  [/^\/记忆\s*(.+)$/, (m) => ({ name: "memory_search", args: { q: m[1] } })],
  [/^\/?(清除|清空|删掉)(所有)?(全局)?记忆$/, () => ({ name: "clear_memory", args: {} })],
  [/^忘掉(之前|所有|这些).*(记忆|说的)?$/, () => ({ name: "clear_memory", args: {} })],
  [/^\/打开应用\s*(微信|记事本|计算器|资源管理器|浏览器|edge)/i, (m) => {
    const map = { "微信": "wechat", "记事本": "notepad", "计算器": "calculator", "资源管理器": "explorer", "浏览器": "edge", "edge": "edge" };
    return { name: "open_app", args: { app: map[m[1].toLowerCase()] || "notepad" } };
  }],
  [/^(打开|跳到)(用药提醒|情感陪伴|全局记忆|记忆)$/, (m) => {
    const map = { "用药提醒": "schedule", "情感陪伴": "companion", "全局记忆": "memory", "记忆": "memory" };
    return { name: "open_page", args: { page: map[m[2]] } };
  }],
  [/^(生成|发送|发).{0,4}(每日)?报告$/, () => ({ name: "send_report", args: {} })],
];

function _cnNum(s) {
  const m = { "零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10 };
  if (/^[0-9.]+$/.test(s)) return parseFloat(s);
  if (s === "半") return 0.5;
  if (s.includes("十")) {
    const [a, b] = s.split("十");
    return (a ? m[a] || 0 : 1) * 10 + (b ? (b === "半" ? 0.5 : m[b] || 0) : 0);
  }
  let v = 0;
  for (const ch of s) v = m[ch] != null ? m[ch] : v;
  return v;
}

function detectMetric(text) {
  const s = String(text || "");
  const sleep = s.match(/(?:昨天|昨晚|今天|今早)?[^，。；]{0,6}?睡(?:了|着)?\s*([0-9]+(?:\.[0-9]+)?|[零一二两三四五六七八九十]+)\s*(?:个)?\s*(半)?\s*小时/);
  if (sleep) {
    const h = _cnNum(sleep[1]) + (sleep[2] ? 0.5 : 0);
    if (h > 0 && h < 24) return { name: "record_metric", args: { sleep: `${h} 小时` }, label: `睡眠 ${h} 小时` };
  }
  const bp = s.match(/(?:血压|高压)\s*([0-9]{2,3})\s*[\/／比]\s*([0-9]{2,3})/);
  if (bp) return { name: "record_metric", args: { sbp: Number(bp[1]), dbp: Number(bp[2]) }, label: `血压 ${bp[1]}/${bp[2]}` };
  const wt = s.match(/(?:体重|称了)[^0-9]{0,4}([0-9]+(?:\.[0-9]+)?)\s*(?:公斤|kg|千克)/i);
  if (wt) return { name: "record_metric", args: { weight: Number(wt[1]) }, label: `体重 ${wt[1]} 公斤` };
  return null;
}

function matchToolCommand(text) {
  const s = String(text || "").trim();
  if (!s) return null;
  for (const [re, fn] of TOOL_CMDS) {
    const m = s.match(re);
    if (m) return fn(m);
  }
  if (s === "/工具" || s === "工具") return { name: "_panel" };
  return null;
}

function toolCard(name, label, detail, ok = true) {
  const el = document.createElement("div");
  el.className = "tool-card " + (ok ? "" : "bad");
  el.innerHTML = `<span class="tc-ic">${icon(ok ? "compass" : "alert", 14)}</span>
    <div class="tc-body"><b>${esc(label || name)}</b><span>${esc(detail || "")}</span></div>
    <span class="tc-tag">Agent 工具</span>`;
  $("#stream").appendChild(el);
  scrollStream();
}

async function runTool(cmd) {
  if (!cmd || cmd.name === "_panel") { openTools(); return; }
  toolCard(cmd.name, "正在执行 " + cmd.name, JSON.stringify(cmd.args || {}));
  try {
    const out = await api("/api/tools/run", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: cmd.name, args: cmd.args || {} }),
    });
    const r = out.result || {};
    if (cmd.name === "open_page") {
      if (r.open_page === "schedule") openSchedulePlugin();
      else if (r.open_page === "companion") openZone();
      else if (r.open_page === "memory") openGlobalMemory();
      else if (r.open_page === "plugins") openPlugins();
      else openReport();
    }
    toolCard(cmd.name, "完成：" + (r.open_page || r.reminder?.time || r.file || r.opened || r.notified || "已执行"),
      Object.keys(r).length ? JSON.stringify(r).slice(0, 160) : "", true);
  } catch (e) {
    toolCard(cmd.name, "没执行成功", e.message || String(e), false);
  }
}

async function openTools() {
  let list = [];
  try { list = (await api("/api/tools")).tools || []; } catch (e) {}
  const rows = list.map((t) => `<div class="tool-row">
      <div><b>${esc(t.label)}</b><span>${esc(t.desc)}</span></div>
      <button class="ghost-btn mk" data-tool="${esc(t.name)}">运行</button>
    </div>`).join("");
  openSheet("Agent 工具", "命令、自动化、跨应用联动", `
    ${rows || '<div class="note">工具没加载出来</div>'}
    <div class="note" style="margin-top:10px">也可以在对话里直接发命令：<code>/提醒 08:00 络活喜 5mg</code>、<code>/打开 用药提醒</code>、<code>/报告</code>、<code>/打开应用 微信</code>、<code>/记忆 血压</code>。</div>`, "");
  $$("#sheetBody .mk").forEach((b) => {
    b.onclick = async () => {
      const name = b.dataset.tool;
      closeSheet();
      if (name === "create_reminder") return runTool({ name, args: { time: "08:00", label: "用药", meds: ["按医嘱服药"] } });
      if (name === "open_app") return runTool({ name, args: { app: "wechat" } });
      if (name === "memory_search") return runTool({ name, args: { q: "血压" } });
      if (name === "notify") return runTool({ name, args: { title: "药相安", text: "该吃药了" } });
      runTool({ name, args: {} });
    };
  });
}

async function send(text, opts = {}) {
  text = String(text || "").trim();
  if (!text) return;
  try {
    const route = await api("/api/agent/dispatch", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    });
    if (route.route === "xiaoan") {
      const inp2 = $("#input");
      if (inp2) inp2.value = "";
      pushUser(text);
      pushXiaoan(route.answer || "我在听着，你慢慢说。");
      return;
    }
    if (route.route === "profile" || route.route === "general" || route.route === "refuse") {
      const inp1 = $("#input");
      if (inp1) inp1.value = "";
      pushUser(text);
      pushPlain(route.answer || "这个问题我一时答不上来。");
      return;
    }
    if (route.route === "action") {
      const inp0 = $("#input");
      if (inp0) inp0.value = "";
      pushUser(text);
      const r = route.result || {};
      let detail = route.reason || "已执行";
      if (route.ok === false) detail = route.detail || "没执行成功";
      if (r.recorded) {
      const label = { sleep: "睡眠", bp: "血压", weight: "体重", glu: "血糖" };
      detail = "已记入档案：" + Object.entries(r.recorded).map(([k, v]) => {
        let name = label[k] || k;
        if (k === "sleep" && /^\d{2,3}\/\d{2,3}$/.test(String(v))) name = "血压";
        return `${name} ${v}`;
      }).join(" · ");
    }
      toolCard(route.tool || "action", detail, "", route.ok !== false);
      if (route.ok !== false && route.tool === "record_metric") {
        try {
          const fu = await api("/api/agent/followup", { method: "POST", headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ tool: route.tool, args: route.args || {}, result: r }) });
          if (fu.answer) pushAdvisor(fu.answer);
        } catch (e) {}
      }
      if (route.tool === "open_page" && r.open_page) {
        if (r.open_page === "schedule") openSchedulePlugin();
        else if (r.open_page === "companion") openZone();
        else if (r.open_page === "memory") openGlobalMemory();
        else if (r.open_page === "plugins") openPlugins();
        else openReport();
      }
      if (route.tool === "record_metric" || route.tool === "clear_memory") {
        try { const d = await api("/api/profile"); applyProfile(d); await refreshSide(); } catch (e) {}
      }
      return;
    }
  } catch (e) { /* 调度层不可用时退回顾问团 */ }
  if (state.mode === "xl") return xlSend(text);
  if (state.busy) {
    state.queue.push({ text, opts });
    const q = $("#input");
    if (q) { q.value = ""; q.style.height = "auto"; }
    renderQueue();
    toast("已排队，等这一轮说完");
    return;
  }
  state.busy = true;
  const btn = $("#btnSend");
  if (btn) btn.classList.add("loading");
  const inp = $("#input");
  if (inp) { inp.value = ""; inp.style.height = "auto"; }
  pushUser(text);
  let team = null;
  const handle = (type, d) => {
    if (!d) return;
    if (d.session_id) {
      state.sessionId = d.session_id;
      try { localStorage.setItem("anxin_sid_" + ((state.profile && state.profile.id) || "p") + "_team", d.session_id); } catch (e) {}
    }
    if (type === "plan") {
      team = buildConsult(d);
      $("#stream").appendChild(team);
      scrollStream();
    } else if (type === "agent" && team) {
      fillOpinion(team, d);
    } else if (type === "vote" && team) {
      renderVote(team, d);
    } else if (type === "thought" && team) {
      addThought(team, d);
    } else if (type === "final" && team) {
      renderFinal(team, d, text);
      scrollStream();
    } else if (type === "error") {
      appendSys(d.message || "这一轮没给出意见");
    }
  };
  try {
    let r;
    for (let attempt = 0; attempt < 2; attempt++) {
      try {
        r = await fetch("/api/team/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ message: text, session_id: state.sessionId || "",
            force: opts.force || (state.focus ? [state.focus] : []) }),
        });
        break;
      } catch (err) {
        if (attempt === 1) throw new Error("后台没响应，等两秒再发一次；还不行就刷新页面");
        await new Promise((res) => setTimeout(res, 800));
      }
    }
    if (!r.ok) throw new Error(r.status === 401 ? "登录状态过期，刷新页面再试" : ("HTTP " + r.status));
    const reader = r.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      const parts = buf.split("\n\n");
      buf = parts.pop();
      parts.forEach((chunk) => {
        const ev = chunk.split("\n").find((l) => l.startsWith("event: "));
        const line = chunk.split("\n").find((l) => l.startsWith("data: "));
        if (!line) return;
        try { handle(ev ? ev.slice(7).trim() : "", JSON.parse(line.slice(6))); } catch (e) {}
      });
    }
  } catch (e) {
    appendSys("这条没发出去：" + (e && e.message ? e.message : e));
    toast("没连上顾问团，重试一次", "bad");
  } finally {
    state.busy = false;
    if (btn) btn.classList.remove("loading");
    renderQueue();
    if (state.queue.length) {
      const next = state.queue.shift();
      renderQueue();
      setTimeout(() => send(next.text, next.opts), 200);
    }
  }
}

function renderQueue() {
  const bar = $("#queueBar");
  if (!bar) return;
  if (!state.queue.length) { bar.classList.add("hidden"); bar.innerHTML = ""; return; }
  bar.classList.remove("hidden");
  bar.innerHTML = `<span class="q-label">排队 ${state.queue.length} 条</span>` +
    state.queue.map((q, i) => `<span class="q-item">${esc(q.text.slice(0, 18))}${q.text.length > 18 ? "…" : ""}
      <button data-i="${i}" aria-label="取消">×</button></span>`).join("");
  bar.querySelectorAll("button").forEach((b) => {
    b.onclick = () => { state.queue.splice(Number(b.dataset.i), 1); renderQueue(); };
  });
}

async function sendReport() {
  try {
    toast("正在生成并发送…", 4000);
    const out = await api("/api/report/send", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ webhook: "" }),
    });
    if (out.ok) toast("已发到家庭群，附 PDF 文件");
    else openSheet("发送没有成功", "通常是企业微信机器人还没配好。",
      `<div class="note">${esc(out.detail || "未知原因")}</div>
       <div class="field" style="margin-top:12px"><label>企业微信群机器人 webhook</label>
         <input type="text" id="hookIn" placeholder="https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=…" value="${esc((state.reminders && state.reminders.config && state.reminders.config.webhook) || "")}"></div>
       <div class="note">在企业微信群里「添加群机器人」，把 webhook 粘进来。</div>`,
      `<div class="grow"></div><button class="send" id="hookSave" style="height:38px;padding:0 16px">保存并重发</button>`);
    if ($("#hookSave")) $("#hookSave").onclick = async () => {
      const hook = $("#hookIn").value.trim();
      const cfg = (state.reminders && state.reminders.config) || {};
      await api("/api/reminders", { method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...cfg, webhook: hook }) });
      closeSheet();
      state.reminders = await api("/api/reminders");
      renderFamily();
      sendReport();
    };
  } catch (e) { toast("发送失败：" + e.message); }
}

/* ---------------------------------------------------------------- 弹层 */
function openSheet(title, sub, body, foot) {
  clearLive();
  $("#sheetTitle").textContent = title;
  $("#sheetSub").textContent = sub || "";
  $("#sheetSub").style.display = sub ? "" : "none";
  $("#sheetBody").innerHTML = body || "";
  $("#sheetFoot").innerHTML = foot || "";
  $("#sheetMask").classList.add("show");
}
function closeSheet() { clearLive(); $("#sheetMask").classList.remove("show"); }

/* ---------------------------------------------------------------- 建档 */
const OB = { step: 0, data: { medsRaw: "" } };
const CONDS = ["高血压", "2 型糖尿病", "冠心病", "慢性肾脏病", "高血脂", "脑梗", "关节炎", "失眠", "慢阻肺", "骨质疏松"];

function openOnboard(step) {
  const gating = !(state.profile && state.profile.onboarded);
  if (gating) document.body.classList.add("gate");
  OB.step = step || 0;
  $("#onboardMask").classList.add("show");
  renderOnboard();
}

function renderOnboard() {
  const s = OB.step;
  $("#obSteps").innerHTML = [0, 1, 2, 3, 4].map((i) => `<i class="${i <= s ? "on" : ""}"></i>`).join("");
  $("#obBack").style.visibility = s ? "visible" : "hidden";
  $("#obNext").textContent = s === 4 ? "开始用" : "下一步";
  if ($("#obStepLabel")) $("#obStepLabel").textContent = String(s + 1).padStart(2, "0") + " / 05";
  const d = OB.data;
  const titles = ["先认识一下", "身体的老毛病", "现在在吃什么药", "体检单（可以跳过）", "日子是怎么过的"];
  const subs = ["", "", "", "", ""];
  $("#obTitle").textContent = titles[s];
  $("#obSub").textContent = subs[s];
  const body = $("#obBody");

  const seedDemo = async () => {
    const btn = $("#obDemo");
    if (btn) btn.disabled = true;
    try {
      await api("/api/profile/seed", { method: "POST" });
      const d2 = await api("/api/profile");
      applyProfile(d2);
      document.body.classList.remove("gate");
      closeOnboard();
      await refreshSide();
      renderWelcome();
      toast("已载入演示档案：78 岁，6 种药");
    } catch (e) {
      toast("演示档案没载入：" + (e && e.message ? e.message : e) + "，刷新页面再试", "bad", 6000);
    } finally {
      if (btn) btn.disabled = false;
    }
  };
  if (s === 0) {
    body.innerHTML = `
      <div class="grid2">
        <div class="field"><label>怎么称呼</label><input type="text" id="obName" value="${esc(d.name || "")}" placeholder="例：王德福"></div>
        <div class="field"><label>年龄</label><input type="number" id="obAge" value="${d.age || ""}" placeholder="例：78"></div>
        <div class="field"><label>性别</label>
          <select id="obSex"><option value="M"${d.sex !== "F" ? " selected" : ""}>男</option><option value="F"${d.sex === "F" ? " selected" : ""}>女</option></select></div>
        <div class="field"><label>体重（公斤）</label><input type="number" id="obWeight" value="${d.weight_kg || ""}" placeholder="例：58"></div>
        <div class="field"><label>身高（厘米）</label><input type="number" id="obHeight" value="${d.height_cm || ""}" placeholder="例：168"></div>
        <div class="field"><label>住在哪</label><input type="text" id="obCity" value="${esc(d.city || "")}" placeholder="例：上海"></div>
      </div>
      <div class="ob-agree">
        <label><input type="checkbox" id="obAgree"${d.agree ? " checked" : ""}>
        我已阅读并同意 <a data-legal="terms">《药相安 MedCompanion 注册与用户使用协议》</a></label>
      </div>
      <div class="ob-demo-row">
        <button class="ghost-btn" id="obDemo">${icon("spark", 15)}用演示病例填</button>
        <span>不想一项项填，先用王德福的演示档案看看</span>
      </div>
`;
    const demoBtn0 = $("#obDemo");
    if (demoBtn0) demoBtn0.onclick = seedDemo;
  } else if (s === 1) {
    body.innerHTML = `
      <div class="field"><label>有哪些老毛病</label>
        <div class="pick" id="obConds">${CONDS.map((c) => `<button data-c="${c}" class="${(d.conditions || []).includes(c) ? "on" : ""}">${c}</button>`).join("")}
        <button data-c="无" class="${(d.conditions || []).includes("无") ? "on" : ""}">无</button>
        <button class="pick-add" id="obCondAdd">＋</button></div></div>
      <div class="cond-new hidden" id="obCondNewBox">
        <input type="text" id="obCondNew" placeholder="例：痛风">
        <button class="ghost-btn" id="obCondOk">加</button></div>
      <div class="field"><label>对什么药过敏</label>
        <input type="text" id="obAllergy" value="${esc((d.allergies || []).join("、"))}" placeholder="例：阿司匹林、青霉素"></div>
      <div class="field"><label>还查出过什么</label>
        <input type="text" id="obOther" value="${esc(d.otherCondition || "")}" placeholder="例：支架术后、甲状腺结节"></div>
`;
    const bindCond = (b) => b.onclick = () => {
      const isNone = b.dataset.c === "无";
      if (isNone && !b.classList.contains("on")) {
        body.querySelectorAll("#obConds button[data-c]").forEach((x) => x.classList.remove("on"));
      } else if (!isNone) {
        const w = body.querySelector('#obConds button[data-c="无"]');
        if (w) w.classList.remove("on");
      }
      b.classList.toggle("on");
    };
    body.querySelectorAll("#obConds button[data-c]").forEach(bindCond);
    $("#obCondAdd").onclick = () => {
      const box = $("#obCondNewBox");
      box.classList.toggle("hidden");
      if (!box.classList.contains("hidden")) $("#obCondNew").focus();
    };
    const addCond = () => {
      const v = ($("#obCondNew").value || "").trim();
      if (!v) return;
      const w = body.querySelector('#obConds button[data-c="无"]');
      if (w) w.classList.remove("on");
      let btn = body.querySelector(`#obConds button[data-c="${v}"]`);
      if (!btn) {
        btn = document.createElement("button");
        btn.dataset.c = v;
        btn.textContent = v;
        body.querySelector("#obConds button.pick-add").before(btn);
        bindCond(btn);
      }
      btn.classList.add("on");
      $("#obCondNew").value = "";
      $("#obCondNewBox").classList.add("hidden");
    };
    $("#obCondOk").onclick = addCond;
    $("#obCondNew").onkeydown = (e) => { if (e.key === "Enter") { e.preventDefault(); addCond(); } };
  } else if (s === 2) {
    body.innerHTML = `
      <div class="field"><label>正在吃的药</label>
        <textarea id="obMeds" style="min-height:120px" placeholder="例：络活喜 5mg 每日一次&#10;拜阿司匹灵 100mg 每日一次&#10;格华止 500mg 每日两次">${esc(d.medsRaw || "")}</textarea></div>
      <button class="ghost-btn" id="obShot" style="width:100%;justify-content:center;padding:11px">${icon("camera", 15)}拍药单，我来认</button>
      <div id="obOcr" class="note" style="margin-top:10px"></div>`;
    $("#obShot").onclick = () => {
      const f = $("#fileInput");
      if (f) { f.value = ""; f.click(); }
      else toast("照片入口没加载出来，刷新一次页面", "bad");
    };
  } else if (s === 3) {
    body.innerHTML = `
      <div class="field"><label>体检单上的化验</label>
        <textarea id="obLabs" style="min-height:96px" placeholder="例：血钾 3.1 mmol/L&#10;血肌酐 200 μmol/L&#10;糖化血红蛋白 6.4 %">${esc(d.labsRaw || "")}</textarea></div>
      <div class="grid2">
        <button class="ghost-btn" id="obLabShot" style="justify-content:center;padding:11px">${icon("camera", 15)}拍体检单，我来认</button>
        <button class="ghost-btn" id="obLabSkip" style="justify-content:center;padding:11px">${icon("check", 15)}没有，跳过</button>
      </div>
      <div id="obLabOut" class="note" style="margin-top:10px">${(d.labs && Object.keys(d.labs).length) ? "已认出 " + Object.keys(d.labs).length + " 项化验" : ""}</div>`;
    $("#obLabShot").onclick = () => {
      const inp = document.createElement("input");
      inp.type = "file"; inp.accept = "image/*";
      inp.onchange = () => uploadLabs(inp.files[0]);
      inp.click();
    };
    $("#obLabSkip").onclick = () => { OB.step = 4; renderOnboard(); };
  } else {
    body.innerHTML = `
      <div class="grid2">
        <div class="field"><label>口味</label>
          <select id="obSalt"><option value="淡">清淡</option><option value="一般"${d.salt === "一般" ? " selected" : ""}>一般</option><option value="偏咸，爱吃咸菜"${d.salt && d.salt.includes("咸") ? " selected" : ""}>偏咸，爱吃咸菜</option></select></div>
        <div class="field"><label>活动量</label>
          <select id="obEx"><option value="每天出门走走">每天出门走走</option><option value="偶尔下楼"${d.exercise === "偶尔下楼" ? " selected" : ""}>偶尔下楼</option><option value="几乎不出门"${d.exercise === "几乎不出门" ? " selected" : ""}>几乎不出门</option></select></div>
      </div>
      <div class="field"><label>睡眠</label><input type="text" id="obSleep" value="${esc(d.sleep || "")}" placeholder="例：夜里起夜 3 次，睡 5 小时"></div>
      <div class="field"><label>心情（他自己怎么说）</label><input type="text" id="obMood" value="${esc(d.mood || "")}" placeholder="例：说没用了，白天没人说话"></div>
      <div class="field"><label>他最想做到的事</label><input type="text" id="obGoals" value="${esc((d.goals || []).join("、"))}" placeholder="例：别再跌倒、血糖稳住"></div>
      <div class="grid2">
        <div class="field"><label>家人称呼</label><input type="text" id="obFamName" value="${esc(d.famName || "")}" placeholder="例：王琳"></div>
        <div class="field"><label>关系</label><input type="text" id="obFamRel" value="${esc(d.famRel || "女儿")}" placeholder="女儿"></div>
      </div>
`;
  }
}

function onboardingMissing(s) {
  const d = OB.data;
  const miss = [];
  if (s === 0) {
    if (!d.name) miss.push("obName");
    if (!d.age) miss.push("obAge");
    if (!d.weight_kg) miss.push("obWeight");
    if (!d.height_cm) miss.push("obHeight");
    if (!d.city) miss.push("obCity");
  } else if (s === 1) {
    if (!(d.conditions || []).length && !(d.allergies || []).length && !String(d.otherCondition || "").trim()) miss.push("obConds");
  } else if (s === 2) {
    if (!String(d.medsRaw || "").trim()) miss.push("obMeds");
  } else if (s === 4) {
    if (!String(d.sleep || "").trim()) miss.push("obSleep");
    if (!String(d.famName || "").trim()) miss.push("obFamName");
  }
  return miss;
}

function markMissing(ids) {
  $$("#obBody .need").forEach((el) => el.classList.remove("need"));
  ids.forEach((id) => {
    const el = $("#" + id);
    if (el) el.classList.add("need");
  });
}

function collectOnboard() {
  const s = OB.step, d = OB.data;
  if (s === 0) {
    d.name = $("#obName") ? $("#obName").value.trim() : d.name;
    d.age = $("#obAge") && $("#obAge").value ? Number($("#obAge").value) : d.age;
    d.sex = $("#obSex") ? $("#obSex").value : d.sex;
    d.weight_kg = $("#obWeight") && $("#obWeight").value ? Number($("#obWeight").value) : d.weight_kg;
    d.height_cm = $("#obHeight") && $("#obHeight").value ? Number($("#obHeight").value) : d.height_cm;
    d.city = $("#obCity") ? $("#obCity").value.trim() : d.city;
  } else if (s === 1) {
    d.conditions = $$("#obConds button.on").map((b) => b.dataset.c);
    d.allergies = ($("#obAllergy").value || "").split(/[、,，;；\s]+/).filter(Boolean);
  } else if (s === 2) {
    d.medsRaw = $("#obMeds") ? $("#obMeds").value : d.medsRaw;
  } else if (s === 3) {
    const raw = $("#obLabs") ? $("#obLabs").value : (d.labsRaw || "");
    d.labsRaw = raw;
  } else if (s === 4) {
    d.salt = $("#obSalt").value; d.exercise = $("#obEx").value;
    d.sleep = $("#obSleep").value.trim(); d.mood = $("#obMood").value.trim();
    d.goals = ($("#obGoals").value || "").split(/[、,，;；]+/).filter(Boolean);
    d.famName = $("#obFamName").value.trim(); d.famRel = $("#obFamRel").value.trim();
  }
}

/* 建档完成后，把同一份病人和药单写进旧页的草稿，排班插件才和主界面一致 */
async function syncScheduleDraft(patch, meds) {
  const labs = patch.labs || {};
  const payload = {
    patient: {
      name: patch.name || "未命名患者", age: patch.age, sex: patch.sex,
      weight_kg: patch.weight_kg, scr_umol: labs.SCR || null,
      comorbidities: patch.conditions || [], symptoms: [], frail: false,
    },
    meds: (meds || []).map((m) => ({ raw: m.raw, duration_weeks: null, indication: "", source: "hospital" })),
    report: { text: "", labs: Object.entries(labs).map(([code, value]) => ({ code, value })) },
    allergies: patch.allergies || [], adr_history: [],
  };
  try {
    await api("/api/draft", {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ payload, saved_case_id: "" }),
    });
  } catch (e) { /* 草稿同步失败不影响建档 */ }
}

async function saveOnboard() {
  const d = OB.data;
  const meds = String(d.medsRaw || "").split(/\n/).map((x) => x.trim()).filter(Boolean)
    .map((raw) => ({ raw, freq: "", since: "", indication: "" }));
  const patch = {
    name: d.name || "", age: d.age || null, sex: d.sex || "M",
    weight_kg: d.weight_kg || null, height_cm: d.height_cm || null, city: d.city || "",
    conditions: d.conditions || [], allergies: d.allergies || [], meds,
    lifestyle: { salt: d.salt || "", sleep: d.sleep || "", exercise: d.exercise || "", mood: d.mood || "" },
    labs: d.labs || parseLabsText(d.labsRaw || ""),
    labs_at: (d.labs && Object.keys(d.labs).length) || parseLabsText(d.labsRaw || "")
      ? new Date().toISOString().slice(0, 10) : "",
    goals: d.goals || [],
    family: d.famName ? [{ name: d.famName, relation: d.famRel || "家属", webhook: "" }] : [],
    onboarded: true,
  };
  await api("/api/profile", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(patch) });
  await syncScheduleDraft(patch, meds);
  document.body.classList.remove("gate");
  const prof = await api("/api/profile");
  applyProfile(prof);
  closeOnboard();
  await refreshSide();
  renderWelcome();
  $("#stream").innerHTML = "";
  maybeTour();
  renderWelcome();
  toast("建档好了。" + (d.name ? d.name + "，有事随时说。" : "有事随时说。"), 3200);

}

function closeOnboard() {
  $("#onboardMask").classList.remove("show");
  if (state.profile && state.profile.onboarded) document.body.classList.remove("gate");
}

/* ---------------------------------------------------------------- 记忆 / 档案 / 提醒 */
function openMemory(prefill) {
  openSheet("记一条", "",
    `<div class="field"><label>记什么</label><textarea id="memText" placeholder="例如：他说咸菜吃不下饭，减盐要慢慢来">${esc(prefill || "")}</textarea></div>
     <div class="field"><label>哪一类</label>
       <select id="memKind">
         <option value="event">发生的事</option><option value="preference">他的偏好</option>
         <option value="mood">情绪</option><option value="metric">指标</option><option value="plan">计划</option>
       </select></div>`,
    `<div class="grow"></div><button class="send" id="memSave" style="height:38px;padding:0 16px">记下</button>`);
  $("#memSave").onclick = async () => {
    const text = $("#memText").value.trim();
    if (!text) return;
    await api("/api/profile/memory", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, kind: $("#memKind").value }) });
    closeSheet();
    await reloadProfile();
    toast("记下了");
  };
}

function openVitals() {
  const p = state.profile || {};
  const v = (state.today && state.today.vitals && state.today.vitals.latest) || {};
  const labs = p.labs || {};
  const labDefs = [["K", "血钾", "mmol/L"], ["NA", "血钠", "mmol/L"], ["HB", "血红蛋白", "g/L"],
                   ["PLT", "血小板", "×10⁹/L"], ["SCR", "肌酐", "µmol/L"], ["HBA1C", "糖化血红蛋白", "%"]];
  const abnormal = labDefs.filter(([k]) => labs[k] != null).map(([k, n, u]) => {
    const val = Number(labs[k]);
    const low = (k === "K" && val < 3.5) || (k === "NA" && val < 137) || (k === "HB" && val < 120) || (k === "PLT" && val < 125);
    const high = (k === "SCR" && val > 104) || (k === "HBA1C" && val > 6.5);
    return { n, v: val, u, tone: low ? "低" : high ? "高" : "" };
  });
  const sleep = (p.sleep_log && p.sleep_log.length) ? p.sleep_log[p.sleep_log.length - 1].hours : "";
  const nowHtml = `
    <div class="vn-head">现在的指标</div>
    <div class="vn-grid">
      <div class="vn-item"><span>血压</span><b>${v.sbp ? `${v.sbp}/${v.dbp || "?"}` : "—"}</b><em>${v.sbp ? String(v.at || "").slice(5, 16) : "还没记录"}</em></div>
      <div class="vn-item"><span>血糖</span><b>${v.glu || "—"}</b><em>mmol/L</em></div>
      <div class="vn-item"><span>体重</span><b>${v.weight || p.weight_kg || "—"}</b><em>kg</em></div>
      <div class="vn-item"><span>睡眠</span><b>${sleep || "—"}</b><em>${sleep ? "小时" : "还没记录"}</em></div>
    </div>
    ${abnormal.length ? `<div class="vn-lab">${abnormal.map((x) => `<span class="${x.tone === "低" ? "low" : x.tone === "高" ? "high" : ""}">${x.n} ${x.v} ${x.u}${x.tone ? " · " + x.tone : ""}</span>`).join("")}</div>` : ""}
    <div class="vn-divider"><span>再记一条</span></div>`;
  openSheet("指标", "先看现在的，再补新的", nowHtml + `
     <div class="grid3">
       <div class="field"><label>高压（mmHg）</label><input type="number" id="vSbp" value="${v.sbp || ""}" placeholder="130"></div>
       <div class="field"><label>低压（mmHg）</label><input type="number" id="vDbp" value="${v.dbp || ""}" placeholder="80"></div>
       <div class="field"><label>血糖（mmol/L）</label><input type="number" id="vGlu" value="" placeholder="6.4"></div>
     </div>
     <div class="grid2">
       <div class="field"><label>体重（kg）</label><input type="number" id="vWeight" value="${p.weight_kg || ""}" placeholder="57.8"></div>
       <div class="field"><label>备注</label><input type="text" id="vNote" value="" placeholder="早上没吃药量的"></div>
     </div>`,
    `<div class="grow"></div><button class="send" id="vSave" style="height:44px;padding:0 20px">记下</button>`);
  $("#vSave").onclick = async () => {
    const body = {
      sbp: Number($("#vSbp").value) || 0, dbp: Number($("#vDbp").value) || 0,
      glu: Number($("#vGlu").value) || 0, weight: Number($("#vWeight").value) || 0,
      note: $("#vNote").value.trim(),
    };
    if (!body.sbp && !body.glu && !body.weight) { toast("至少填一项"); return; }
    await api("/api/profile/vitals", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    closeSheet();
    await refreshSide();
    toast("记下了");
  };
}

function openProfile() {
  const p = state.profile || {};
  const life = p.lifestyle || {};
  openSheet("档案", "",
    `<div class="grid2">
       <div class="field"><label>称呼</label><input type="text" id="pfName" value="${esc(p.name || "")}"></div>
       <div class="field"><label>年龄</label><input type="number" id="pfAge" value="${p.age || ""}"></div>
       <div class="field"><label>体重 kg</label><input type="number" id="pfWeight" value="${p.weight_kg || ""}"></div>
       <div class="field"><label>身高 cm</label><input type="number" id="pfHeight" value="${p.height_cm || ""}"></div>
     </div>
     <div class="field"><label>老毛病</label><input type="text" id="pfConds" value="${esc((p.conditions || []).join("、"))}"></div>
     <div class="field"><label>过敏史</label><input type="text" id="pfAllergy" value="${esc((p.allergies || []).join("、"))}"></div>
     <div class="field"><label>正在吃的药</label><textarea id="pfMeds" style="min-height:96px">${esc((p.meds || []).map((m) => m.raw).join("\n"))}</textarea></div>
     <div class="grid2">
       <div class="field"><label>睡眠</label><input type="text" id="pfSleep" value="${esc(life.sleep || "")}"></div>
       <div class="field"><label>心情</label><input type="text" id="pfMood" value="${esc(life.mood || "")}"></div>
     </div>
     <div class="field"><label>家人</label><input type="text" id="pfFam" value="${esc((p.family || []).map((f) => (f.relation || "") + " " + (f.name || "")).join("、"))}" placeholder="女儿 王琳"></div>`,
    `<div class="grow"></div>
     <button class="ghost-btn" id="pfOnboard">重新建档</button>
     <button class="ghost-btn" id="pfRemind">群提醒设置</button>
     <button class="ghost-btn" id="pfReset">清空档案</button>
     <button class="send" id="pfSave" style="height:38px;padding:0 16px">保存</button>`);
  $("#pfSave").onclick = async () => {
    const fam = $("#pfFam").value.trim();
    const famRow = fam ? [{ name: fam.replace(/^(女儿|儿子|老伴|儿媳|女婿)\s*/, "") || fam,
      relation: (fam.match(/^(女儿|儿子|老伴|儿媳|女婿)/) || [])[1] || "家属", webhook: "" }] : [];
    await api("/api/profile", { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify({
      name: $("#pfName").value.trim(), age: Number($("#pfAge").value) || null,
      weight_kg: Number($("#pfWeight").value) || null, height_cm: Number($("#pfHeight").value) || null,
      conditions: $("#pfConds").value.split(/[、,，;；]+/).filter(Boolean),
      allergies: $("#pfAllergy").value.split(/[、,，;；]+/).filter(Boolean),
      meds: $("#pfMeds").value.split(/\n/).map((x) => x.trim()).filter(Boolean).map((raw) => ({ raw })),
      lifestyle: { sleep: $("#pfSleep").value.trim(), mood: $("#pfMood").value.trim() },
      family: famRow, onboarded: true,
    }) });
    closeSheet();
    await reloadProfile(); await refreshSide();
    renderWelcome();
    toast("档案已更新");
  };
  $("#pfRemind").onclick = () => { closeSheet(); openReminders(); };
  $("#pfOnboard").onclick = () => { closeSheet(); openOnboard(0); };
  $("#pfReset").onclick = async () => {
    if (!confirm("清空档案？记忆也会一起清掉。")) return;
    await api("/api/profile/reset", { method: "POST" });
    try { await api("/api/draft", { method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ payload: { patient: {}, meds: [], report: {}, allergies: [], adr_history: [] }, saved_case_id: "" }) }); } catch (e) {}
    closeSheet(); location.reload();
  };
}

async function syncDraftFromProfile() {
  const p = state.profile || {};
  const meds = (p.meds || []).map((m) => ({ raw: ((m.raw || "") + " " + (m.freq || "")).trim() }));
  if (!meds.length) return;
  const payload = {
    patient: { name: p.name || "", age: p.age, sex: p.sex, weight_kg: p.weight_kg,
      scr_umol: (p.labs || {}).SCR || null, comorbidities: p.conditions || [], symptoms: [], frail: false },
    meds, report: { text: "", labs: [] }, allergies: p.allergies || [], adr_history: [],
  };
  try {
    await api("/api/draft", { method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ payload, saved_case_id: "" }) });
  } catch (e) {}
}

async function openSchedulePlugin() {
  const view = $("#schedView");
  const frame = $("#schedFrame");
  await syncDraftFromProfile();
  view.classList.remove("hidden");
  const url = "/classic?view=home&plugin=1&v=20261129d" + (state.care ? "&care=1" : "");
  if (frame.dataset.loaded !== "1") {
    frame.src = url;
    frame.dataset.loaded = "1";
  } else {
    frame.src = url + "&t=" + Date.now();
  }
  document.body.style.overflow = "hidden";
}

function closeSchedulePlugin() {
  $("#schedView").classList.add("hidden");
  document.body.style.overflow = "";
}

async function openReminders() {
  const cfg = (state.reminders && state.reminders.config) || {};
  const slots = ((state.today && state.today.slots) || []).filter((s) => s.n > 0);
  const rows = slots.length ? slots : [{ time: "08:00", label: "早餐后", items: [] }];
  const existing = {};
  (cfg.reminders || []).forEach((r) => { existing[r.time] = r; });
  openSheet("用药提醒", "",
    `<div class="field"><label>企业微信群机器人 webhook</label>
       <input type="text" id="rmHook" value="${esc(cfg.webhook || "")}" placeholder="https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=…"></div>
     <div class="field"><label>提醒时间（按你的用药表）</label><div id="rmRows">
       ${rows.map((s) => `<label style="display:flex;align-items:center;gap:8px;font-size:13px;padding:4px 0">
         <input type="checkbox" data-time="${esc(s.time)}" ${existing[s.time] ? "checked" : "checked"} style="width:auto">
         <b style="font-variant-numeric:tabular-nums">${esc(s.time)}</b>
         <span style="color:var(--muted)">${esc(s.label)} · ${(s.items || []).length || s.n || 0} 种药</span></label>`).join("")}
     </div></div>
     <div class="field"><label style="display:flex;gap:8px;align-items:center"><input type="checkbox" id="rmOpen" ${cfg.open_wechat ? "checked" : ""} style="width:auto">到点顺便把微信窗口打开</label></div>
`,
    `<div class="grow"></div><button class="ghost-btn" id="rmTest">发一条试试</button>
     <button class="send" id="rmSave" style="height:38px;padding:0 16px">保存</button>`);
  $("#rmSave").onclick = async () => {
    const times = $$("#rmRows input[type=checkbox]:checked").map((c) => c.dataset.time);
    const rows2 = times.map((t) => {
      const s = rows.find((x) => x.time === t) || {};
      return { time: t, label: s.label || "", meds: (s.items || []).slice(0, 20), enabled: true };
    });
    const out = await api("/api/reminders", { method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ enabled: true, webhook: $("#rmHook").value.trim(),
        open_wechat: $("#rmOpen").checked, patient: (state.profile || {}).name || "", reminders: rows2 }) });
    state.reminders = out;
    renderFamily();
    toast(out.status && out.status.next ? "提醒已开，下一次 " + out.status.next : "已保存");
    closeSheet();
  };
  $("#rmTest").onclick = async () => {
    const hook = $("#rmHook").value.trim();
    const out = await api("/api/reminders/test", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ webhook: hook, enabled: true, reminders: [], open_wechat: false, patient: "" }) });
    toast(out.ok ? "已发到群里" : "没发出去：" + out.detail, 3600);
  };
}

async function sendChatImage(file) {
  if (!String(file.type || "").startsWith("image/")) { toast("请选一张图片"); return; }
  const dataUrl = await new Promise((res) => {
    const fr = new FileReader();
    fr.onload = () => res(String(fr.result || ""));
    fr.readAsDataURL(file);
  });
  pushUserImage(dataUrl);
  toast("正在读图…");
  try {
    const out = await api("/api/chat/image", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ image_base64: dataUrl }) });
    if (!out.ok) throw new Error(out.message || "读图失败");
    const desc = String(out.description || "").trim();
    if (!desc) { pushPlain("这张图我没看清，能换一张或说一句图里是什么吗？"); return; }
    window.__skipEcho = true;
    await send("我发了一张图片，图里是：" + desc);
  } catch (e) {
    pushPlain("这张图没读出来：" + (e.message || e) + "。可以直接说图里有什么。");
  }
}

function openAsrSheet() {
  const cur = localStorage.getItem("anxin_asr") || "browser";
  const opts = [
    ["browser", "浏览器内置识别", "免密钥，Chrome/Edge 直接可用；句子短，适合问药", "推荐"],
    ["whisper_local", "本地 Whisper", "whisper.cpp / faster-whisper，离线、隐私最好，要装模型", ""],
    ["whisper_api", "云端 Whisper API", "OpenAI 兼容接口，按分钟计费，中文效果稳", ""],
    ["xunfei", "讯飞 / 阿里云 ASR", "国内低延迟，需要账号和密钥", ""],
  ];
  openSheet("语音输入", "选一条识别路径", `
    <div class="asr-list">${opts.map(([k, n, d, tag]) => `<label class="asr-row">
      <input type="radio" name="asr" value="${k}" ${cur === k ? "checked" : ""}>
      <span class="asr-body"><b>${n}${tag ? `<i class="asr-tag">${tag}</i>` : ""}</b><span>${d}</span></span></label>`).join("")}</div>
    <div class="note" style="margin-top:8px">当前版本会先用浏览器内置识别；选其它方案会记住，等配置好密钥/模型再切过去。</div>
    <div style="margin-top:12px;text-align:right"><button class="send" id="asrStart">开始说话</button></div>`, "");
  $("#asrStart").onclick = () => {
    const v = (document.querySelector('input[name="asr"]:checked') || {}).value || "browser";
    localStorage.setItem("anxin_asr", v);
    closeSheet();
    startSpeech(v);
  };
}

function startSpeech(mode) {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (mode !== "browser") {
    toast("这条路径还没接密钥，先用浏览器识别");
  }
  if (!SR) {
    toast("这个浏览器不支持语音识别，换 Chrome/Edge，或先接 Whisper");
    return;
  }
  const rec = new SR();
  rec.lang = "zh-CN";
  rec.interimResults = false;
  rec.maxAlternatives = 1;
  const inp = $("#input");
  const oldPlaceholder = inp.placeholder;
  inp.placeholder = "在听…说完会自动填进输入框";
  toast("在听，说完会自动填进来");
  rec.onresult = (ev) => {
    const text = Array.from(ev.results).map((r) => r[0].transcript).join("");
    inp.value = (inp.value ? inp.value + " " : "") + text;
    inp.dispatchEvent(new Event("input"));
    inp.focus();
  };
  rec.onerror = (ev) => toast("没听清：" + (ev.error || "unknown"));
  rec.onend = () => { inp.placeholder = oldPlaceholder || "说说今天哪儿不舒服，或者问我该注意什么…"; };
  try { rec.start(); } catch (e) { toast("麦克风没打开：" + e.message); }
}

function handleDoc(file) {
  if (!file) return;
  if (String(file.type || "").startsWith("image/")) { handleFile(file); return; }
  if (file.size > 2 * 1024 * 1024) { toast("文件太大，2 MB 以内"); return; }
  const r = new FileReader();
  r.onload = () => {
    const text = String(r.result || "").slice(0, 20000).trim();
    if (!text) { toast("这个文件是空的"); return; }
    const box = $("#input");
    box.value = (box.value ? box.value + "\n" : "") + text.slice(0, 6000);
    box.style.height = "auto";
    box.style.height = Math.min(160, box.scrollHeight) + "px";
    box.focus();
    toast("已放进输入框，可以直接发");
  };
  r.onerror = () => toast("读不了这个文件");
  r.readAsText(file);
}

/* ---------------------------------------------------------------- 图片识别 */
async function handleFile(file) {
  if (!file) return;
  const box = $("#attachChips");
  box.classList.remove("hidden");
  box.innerHTML = `<span class="chip">正在认这张图…</span>`;
  const b64 = await new Promise((res, rej) => {
    const fr = new FileReader();
    fr.onload = () => res(fr.result);
    fr.onerror = rej;
    fr.readAsDataURL(file);
  });
  try {
    const out = await api("/api/ocr", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ image_base64: b64, kind: "meds" }) });
    if (!out.ok) { box.innerHTML = `<span class="chip">${esc(out.message || "没认出来")}</span>`; return; }
    state.attach = (out.meds || []).map((m) => ({ raw: m.raw }));
    renderAttach();
    if (!state.attach.length) toast("这张图里没认出药名，可以手打");
    else toast("认出 " + state.attach.length + " 种药，确认后发送");
  } catch (e) {
    box.innerHTML = `<span class="chip">识别失败：${esc(e.message)}</span>`;
  }
}

/* 极简模式：team.css 里的规则全挂在 html.care 上（含 zoom:1.12），
   但原来脚本只给 body 加了类，那批规则一条都没生效。
   统一走 setCare，html 和 body 一起挂；图表与导图都是量宽度现画的，放大后不会错位。 */
function setCare(on) {
  state.care = !!on;
  document.body.classList.toggle("care", state.care);
  document.documentElement.classList.toggle("care", state.care);
  const btn = $("#btnCare");
  if (btn) {
    btn.classList.toggle("is-on", state.care);
    btn.innerHTML = state.care
      ? '<span class="dot"></span>退出极简'
      : '<span class="dot"></span>极简模式';
    btn.setAttribute("aria-pressed", state.care ? "true" : "false");
  }
  if (state.care) {
    buildCareMenu();
    toast("极简模式：字更大，只留最常用的", "ok", 2000);
  }
}

/* ---------------------------------------------------------------- 绑定 */
function watchHist() {
  const save = () => { clearTimeout(watchHist._t); watchHist._t = setTimeout(saveHist, 600); };
  ["#stream", "#xlStream"].forEach((sel) => {
    const el = $(sel);
    if (!el || !window.MutationObserver) return;
    new MutationObserver(save).observe(el, { childList: true, subtree: true, characterData: true });
  });
}

function bindUI() {
  document.addEventListener("input", (e) => {
    const el = e.target;
    if (el && el.classList && el.classList.contains("need")) el.classList.remove("need");
  });
  $("#btnSend").onclick = () => send($("#input").value);
  $("#input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send($("#input").value); }
  });
  $("#input").addEventListener("input", resizeInput);
  $("#btnPhoto").onclick = () => $("#fileInput").click();
  $("#btnChatImg").onclick = () => $("#chatImgInput").click();
  $("#chatImgInput").onchange = (e) => { const f = e.target.files && e.target.files[0]; if (f) sendChatImage(f); e.target.value = ""; };
  $("#btnVoice").onclick = openAsrSheet;
  $("#btnFile").onclick = () => $("#docInput").click();
  $("#docInput").onchange = (e) => { handleDoc(e.target.files[0]); e.target.value = ""; };
  $("#fileInput").onchange = (e) => { handleFile(e.target.files[0]); e.target.value = ""; };
  $("#btnReport").onclick = () => openReport();
  $("#btnThink").classList.toggle("is-on", state.showThinking);
  $("#btnThink").onclick = () => setThinking(!state.showThinking);
  $("#schedBack").onclick = closeSchedulePlugin;
  $("#btnPreview").onclick = () => openReport();
  $("#btnSendReport").onclick = () => sendReport();
  $("#btnProfile").onclick = () => openProfile();
  $("#btnRemind").onclick = openSchedulePlugin;
  $("#btnAddMem").onclick = () => openMemory("");
  $("#btnVital").onclick = () => openVitals();
  $("#btnDevice").onclick = () => openSheet("从设备读取", "", `<div class="law">该功能正在开发中，可以配套支持的外接采样设备使用</div>`, "");
  $("#btnSeed").onclick = async () => {
    await api("/api/profile/seed", { method: "POST" });
    const d = await api("/api/profile");
    applyProfile(d);
    await refreshSide();
    $("#stream").innerHTML = ""; renderWelcome();
    toast("演示档案已载入");
  };
  $("#btnPlugins").onclick = openPlugins;
  $("#btnCtx").onclick = openContextInsight;
$("#btnTheme").onclick = () => applyTheme(!document.documentElement.classList.contains("dark"));
$("#btnExit").onclick = openExit;
$("#btnMem").onclick = openGlobalMemory;
initTheme();
$("#btnApi").onclick = openApi;
$("#lnkLib").onclick = openLibrary;
$("#lnkLaw").onclick = openDisclaimer;
$("#lnkVer").onclick = openChangelog;
loadPlugins();
applyPlugins();

$("#btnCare").onclick = async () => {
    setCare(!state.care);
    try {
      await api("/api/profile", { method: "PUT", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ preferences: { care_mode: state.care } }) });
    } catch {}
  };
  $("#sheetClose").onclick = closeSheet;
  $("#sheetMask").onclick = (e) => { if (e.target.id === "sheetMask") closeSheet(); };
  const gating = !(state.profile && state.profile.onboarded);
  const x = $("#sheetClose"); if (x) x.style.display = gating ? "none" : "";
  const xo = $("#obClose"); if (xo) xo.style.display = gating ? "none" : "";
  const skip = $("#obSkip"); if (skip) skip.style.display = gating ? "none" : "";
  $("#obClose").onclick = () => { if (!gating) closeOnboard(); };
  $("#obSkip").onclick = () => { if (!gating) { closeOnboard(); renderWelcome(); } };
  $("#obBack").onclick = () => { collectOnboard(); OB.step = Math.max(0, OB.step - 1); renderOnboard(); };
  $$("#obBody [data-legal]").forEach((a) => {
  });
  $("#obNext").onclick = async () => {
    collectOnboard();
    if (OB.step === 0) {
      const ag = $("#obAgree");
      if (ag && !ag.checked) { toast("先勾选同意注册与用户使用协议"); return; }
      OB.data.agree = true;
    }
    const miss = onboardingMissing(OB.step);
    if (miss.length) {
      markMissing(miss);
      toast("还有没填的");
      return;
    }
    markMissing([]);
    if (OB.step < 4) { OB.step++; renderOnboard(); return; }
    try { await saveOnboard(); } catch (e) { toast("保存失败：" + e.message); }
  };
  $$(".mobile-nav button").forEach((b) => b.onclick = () => {
    $$(".mobile-nav button").forEach((x) => x.classList.remove("on"));
    b.classList.add("on");
    const k = b.dataset.mob;
    if (k === "chat") { closeSheet(); return; }
    if (k === "companion") { closeSheet(); openZone(); return; }
    if (k === "team") openSheet("顾问团", "", `<div class="agent-list">${$("#agentList").innerHTML}</div>`, "");
    if (k === "today") openSheet("今日上下文", "", `<div class="ctx-grid">${$("#ctxGrid").innerHTML}</div>
      <div style="margin-top:12px" class="dose-list">${$("#doseList").innerHTML}</div>
      <div style="margin-top:14px">${$("#insightList").innerHTML}</div>`, "");
    if (k === "me") openProfile();
    if (k === "team") $$("#sheetBody .agent-row").forEach((x) => x.onclick = () => { closeSheet(); enterAgentChat(x.dataset.aid); });
  });
}

document.addEventListener("click", (e) => {
  const a = e.target.closest && e.target.closest("[data-legal]");
  if (!a) return;
  e.preventDefault();
  openLegal();
});

function openLegal() {
const terms = `<div class="legal">
    <p>生效日期：2026-11-30</p>
    <p><b>重要提示：</b>请用户在注册、登录或使用本软件前，仔细阅读并充分理解本协议全部内容。用户勾选同意、点击确认或实际使用本软件，即视为已阅读、理解并同意本协议。如用户不同意本协议任何内容，应停止注册或使用。</p>
    <b>第一条 定义与解释</b>
    <p>1.1 「本软件」指「药相安 MedCompanion」及其后续版本、相关页面、功能模块与本地服务。</p>
    <p>1.2 「健康相关信息」指用户在注册、建档、记录、对话或使用功能过程中填写、上传或形成的与健康、用药、指标、生活方式等相关的信息，包括但不限于称呼、年龄、性别、体重、身高、居住地区、用药记录、指标记录及对话记录。</p>
    <p>1.3 「本机」指用户用于安装或运行本软件的终端设备。除本协议另有说明或用户主动触发外，本软件默认在本机保存档案、记忆与对话记录。</p>
    <p>1.4 本协议构成用户与开发者之间就本软件服务达成的完整约定。</p>
    <b>第二条 服务性质与非医疗定位</b>
    <p>2.1 本软件系健康顾问类信息工具，不是医生，亦不具有医疗机构、执业医师、执业药师或护士的法律地位，不能代替医疗诊断、医疗治疗或专业医疗判断。</p>
    <p>2.2 本软件提供的用药整理、相互作用提示、指标解读与生活建议等功能，仅用于帮助用户理解和记录健康相关信息，不构成诊断、处方、治疗方案、急救指导或任何形式的医疗意见，亦不能替代执业医师、药师或护士的专业判断。</p>
    <p>2.3 本软件展示、整理、提示或生成的全部内容，均仅供用户参考和记录使用，不得作为医疗决策的唯一依据或最终依据。任何停药、换药、加量、减量、更换品种或其他用药方案变更的决定，均必须由执业医师或药师作出。</p>
    <p>2.4 如用户或他人出现黑便、呕血、意识不清、胸痛、呼吸困难、跌倒撞头、突然一边手脚没劲或说话含糊、肚子剧痛难忍等情况，应立即拨打 120 或前往急诊，不得等待本软件回复，不得以本软件内容替代紧急医疗处置。本软件不提供急救服务，亦不承担急救指导职能。</p>
    <b>第三条 用户信息与使用</b>
    <p>3.1 用户应保证所填写信息真实、准确、完整，并及时更新。用户使用昵称或其他标识的，不得侵害他人姓名权、名誉权、隐私权或其他合法权益。</p>
    <p>3.2 用户填写的信息仅用于建立用户档案、展示记录、生成健康信息提示、改进本地功能及实现本协议约定服务。未经用户另行同意，不得将上述信息用于出售、与健康服务无关的营销或其他超出约定目的的处理。</p>
    <p>3.3 健康相关信息中部分内容在特定情形下可能构成敏感个人信息。本软件应以显著方式告知用户处理目的、方式、范围及必要性，并依法取得同意；建议就健康相关个人信息的处理设置独立勾选或单独告知，不得以默认勾选方式取得同意。</p>
    <p>3.4 用户不应在注册信息或对话中填写身份证号、银行卡号、详细住址、账号密码等与健康服务无关的敏感信息。</p>
    <p>3.5 未满 18 周岁的用户，应在监护人陪同与同意下使用本软件；如本软件不允许未满 18 周岁用户注册，应在注册页面明确提示并阻止注册。</p>
    <b>第四条 同意机制</b>
    <p>4.1 注册页面应展示本协议的链接或全文入口，供用户在勾选前查阅。相关同意选项不得默认勾选。</p>
    <p>4.2 用户勾选「我已阅读并同意《药相安 MedCompanion 注册与用户使用协议》」并点击「下一步」的，视为用户已阅读、理解并同意本协议，并同意按照本协议处理其填写的信息。</p>
    <p>4.3 本协议应至少显著载明：本软件不是医生，不能代替医疗；本软件内容不构成诊断、处方、治疗方案或急救指导；模型输出可能出错或过时，规则库可能存在覆盖不到的情形；用户应将本软件结论视为「去问医生前的一张清单」，而非最终答案；使用本软件做出的任何健康决定，风险由用户自行承担，但依法不得排除或限制的责任除外。</p>
    <p>4.4 用户删除档案的，本软件应在功能正常实现的前提下删除对应本地记忆与档案信息。用户撤回同意的，不影响撤回前基于同意已进行的处理，但本软件可据此限制或停止相应功能。</p>
    <b>第五条 用户资格与账号安全</b>
    <p>5.1 用户确认已年满 18 周岁，具备完全民事行为能力；未满法定年龄的，应在监护人陪同与同意下使用。</p>
    <p>5.2 用户应妥善保管账号、设备及访问凭证，并对账号下的操作负责。发现未经授权使用或账号异常的，应及时告知开发者，并采取必要措施。</p>
    <b>第六条 使用规范</b>
    <p>6.1 用户承诺遵守法律法规，不得发布、上传或传播违法、侵权、诽谤、色情、暴力、虚假、危害国家安全或违反社会公序良俗的内容。</p>
    <p>6.2 用户不得侵害他人知识产权、商业秘密、名誉权、隐私权、个人信息权益或其他合法权益。</p>
    <p>6.3 用户不得以爬虫、外挂、病毒、恶意代码等技术手段干扰本软件运行，不得未经授权访问、复制、修改、传播本软件数据或系统。</p>
    <b>第七条 内容与知识产权</b>
    <p>7.1 本软件的代码、界面、商标、文字、图片、图表及其他内容（用户上传内容除外）归开发者或相关权利人所有，受法律保护。</p>
    <p>7.2 用户上传的档案、药单、记忆、记录等内容仍归用户所有。为提供、运营、展示及技术改进服务，用户授权开发者在必要范围内处理该等内容；该授权仅限于实现本协议约定服务之目的。</p>
    <p>7.3 用户保证对其上传内容拥有合法权利或已取得必要授权。因用户上传内容引发纠纷、投诉或索赔的，由用户依法承担相应责任。</p>
    <b>第八条 隐私与个人信息保护</b>
    <p>8.1 在现有产品架构下，本软件默认在本机保存档案、记忆与对话记录，不主动上传云端；仅在用户主动配置模型服务或企业微信推送时，相关文本方发往对应服务。用户应知悉并自行阅读该等第三方服务的隐私政策或处理规则。</p>
    <p>8.2 本软件不收集、不出售用户健康数据；除实现功能所必需、用户主动触发或法律法规另有要求外，不向第三方提供用户健康相关信息。</p>
    <p>8.3 本软件应采取与风险程度相适应的安全措施，保护用户信息免遭未经授权访问、泄露、篡改或丢失。但用户知悉，任何技术措施均不能保证绝对安全。</p>
    <p>8.4 在适用法律允许的范围内，用户有权依法查阅、更正、删除其个人信息，撤回同意或注销档案。用户可通过本软件页面功能或开发者公布的联系方式行使相关权利。</p>
    <p>8.5 用户删除档案的，本软件应删除对应本地记忆与档案信息；法律法规另有要求或技术上存在备份的，按届时页面告知及适用法律处理。</p>
    <b>第九条 免责声明与责任限制</b>
    <p>9.1 本软件按「现状」提供，不对绝对连续、无错误、无中断或完全满足特定需求作出担保。</p>
    <p>9.2 本软件模型输出可能存在错误、遗漏、延迟或过时信息；规则库可能存在覆盖范围限制、更新滞后或未涵盖的个体情形。本软件不保证相关内容在任何时点均准确、完整、及时或适用于特定用户。</p>
    <p>9.3 因网络故障、系统维护、攻击、政府管制、自然灾害或其他不可抗力导致的中断、延迟或数据丢失，开发者不承担赔偿责任，但应尽力减少影响。</p>
    <p>9.4 本软件可能包含第三方链接、第三方模型服务或第三方内容，开发者不对其真实性、准确性、合法性或安全性负责，用户应自行判断并承担相应风险。</p>
    <p>9.5 在适用法律允许的最大范围内，用户基于本软件内容作出的健康相关决定及其后果由用户自行承担；但本条不排除依法不得排除或限制的责任。</p>
    <b>第十条 协议变更与终止</b>
    <p>10.1 开发者可根据业务调整、技术变化或法律要求修订本协议，并通过软件内公告、弹窗或其他合理方式公布。修订后继续使用本软件的，视为接受修订内容；如用户不同意，应停止使用。</p>
    <p>10.2 用户违反本协议或法律法规的，开发者可删除相关内容、限制功能、暂停或终止账号，并保留依法追究责任的权利。</p>
    <b>第十一条 通知与送达</b>
    <p>11.1 本软件可通过页面公告、弹窗、站内消息、推送或其他合理方式向用户发送通知。该等通知自发送或展示之日起视为送达。</p>
    <b>第十二条 法律适用与争议解决</b>
    <p>12.1 本协议适用中华人民共和国法律。</p>
    <p>12.2 因本协议引起的争议，双方应先友好协商；协商不成的，任何一方可向开发者所在地有管辖权的人民法院提起诉讼。</p>
    <b>第十三条 其他</b>
    <p>13.1 本协议关于医疗免责、紧急医疗处置及责任限制的约定，与第二条、第九条具有同等效力。</p>
    <p>13.2 本协议部分条款被认定无效或不可执行的，不影响其他条款的效力。</p>
    <p>13.3 本协议标题仅为便于阅读，不影响条款解释。</p>
  </div>`;
  openSheet("药相安 MedCompanion 注册与用户使用协议", "注册前请阅读", terms, "");
}

/* ---------------------------------------------------------------- 入场动画 */
function splashThen(done, firstTime) {
  const tips = firstTime
    ? ["正在准备…"]
    : ["正在打开今天的上下文…", "顾问团在等你"];
  const el = $("#splashTip");
  let i = 0;
  const timer = setInterval(() => { i = (i + 1) % tips.length; el.textContent = tips[i]; }, 780);
  let finished = false;
  const finish = () => {
    if (finished) return;
    finished = true;
    clearInterval(timer);
    $("#splash").classList.add("gone");
    setTimeout(() => { if (done) done(); }, 140);
  };
  setTimeout(finish, firstTime ? 2400 : 1000);
}

/* ---------------------------------------------------------------- 体检单识别 */
const LAB_CODES = {
  "血钾": "K", "钾": "K", "血钠": "NA", "钠": "NA", "血钙": "CA", "钙": "CA",
  "血肌酐": "SCR", "肌酐": "SCR", "尿素氮": "BUN", "尿素": "BUN", "尿酸": "UA",
  "血红蛋白": "HB", "白细胞": "WBC", "血小板": "PLT", "白蛋白": "ALB",
  "糖化血红蛋白": "HBA1C", "空腹血糖": "GLU", "血糖": "GLU", "葡萄糖": "GLU",
  "谷丙转氨酶": "ALT", "丙氨酸氨基转移酶": "ALT", "谷草转氨酶": "AST",
  "总胆红素": "TBIL", "低密度脂蛋白": "LDL", "甘油三酯": "TG", "INR": "INR",
  "肌酸激酶": "CK", "促甲状腺激素": "TSH",
};
const LAB_CN = { K: "血钾", NA: "血钠", CA: "血钙", SCR: "血肌酐", BUN: "尿素氮", UA: "尿酸",
  HB: "血红蛋白", WBC: "白细胞", PLT: "血小板", ALB: "白蛋白", HBA1C: "糖化血红蛋白",
  GLU: "空腹血糖", ALT: "谷丙转氨酶", AST: "谷草转氨酶", TBIL: "总胆红素",
  LDL: "低密度脂蛋白", TG: "甘油三酯", INR: "INR", CK: "肌酸激酶", TSH: "促甲状腺激素" };

function mapLabs(rows) {
  const out = {};
  (rows || []).forEach((r) => { if (r && r.code) out[r.code] = r.value; });
  return out;
}

function parseLabsText(text) {
  const out = {};
  String(text || "").split(/\n/).forEach((line) => {
    const m = line.match(/^\s*([\u4e00-\u9fa5A-Za-z\-]{2,12})\s*[:：]?\s*(\d+(?:\.\d+)?)/);
    if (!m) return;
    let code = LAB_CODES[m[1]];
    if (!code) {
      const key = Object.keys(LAB_CODES).find((k) => m[1].includes(k));
      code = key ? LAB_CODES[key] : "";
    }
    if (code) out[code] = Number(m[2]);
  });
  return out;
}

function fileToB64(file) {
  return new Promise((res, rej) => {
    const fr = new FileReader();
    fr.onload = () => res(fr.result);
    fr.onerror = rej;
    fr.readAsDataURL(file);
  });
}

async function uploadLabs(file) {
  if (!file) return;
  const box = $("#obLabOut");
  if (box) box.textContent = "正在认这张体检单…";
  try {
    const b64 = await fileToB64(file);
    const out = await api("/api/ocr", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ image_base64: b64, kind: "labs" }),
    });
    if (!out.ok) { if (box) box.textContent = out.message || "这张没认出来，可以手动填。"; return; }
    OB.data.labs = mapLabs(out.labs || []);
    const n = Object.keys(OB.data.labs).length;
    if (box) box.innerHTML = n
      ? "已认出 " + n + " 项：" + Object.entries(OB.data.labs)
          .map(([k, v]) => esc((LAB_CN[k] || k) + " " + v)).join("、")
      : "没认出化验项，可以手动填。";
  } catch (e) {
    if (box) box.textContent = "识别失败：" + e.message;
  }
}

/* ---------------------------------------------------------------- 情感陪伴专区 */
function zbAdd(who, text, alert) {
  const el = document.createElement("div");
  el.className = "zb " + who + (alert ? " alert" : "");
  el.textContent = text;
  $("#zstream").appendChild(el);
  $("#zstream").scrollTop = $("#zstream").scrollHeight;
  return el;
}

function renderMood(s) {
  const rows = (s.rows || []).slice(-14);
  $("#moodBars").innerHTML = rows.length
    ? rows.map((r) => `<i class="s${r.score}" style="height:${Math.max(8, (r.score / 5) * 100)}%"
         title="${esc(String(r.at || "").slice(5))} · ${r.score} 分"></i>`).join("")
    : `<div style="font-size:11.5px;color:var(--muted-2)">还没有记录</div>`;
  $("#moodAvg").textContent = s.avg ? "平均 " + s.avg + " 分" : "";
}

function renderZmem(rows) {
  const list = realMemories(rows).slice(0, 5);
  $("#zmem").innerHTML = list.length
    ? list.map((m) => `<div class="row">${esc(m.text)}<small>${esc(fmtWhen(m.at))}</small></div>`).join("")
    : `<div style="font-size:12px;color:var(--muted)">聊过的事会记在这里</div>`;
}

function renderZfamily() {
  const fam = ((state.profile || {}).family || [])[0];
  $("#zfamily").innerHTML = fam
    ? `<div class="family"><span class="avatar" style="background:var(--brand-soft);color:var(--brand)">${icon("user", 14)}</span>
        <span><span class="nm">${esc(fam.name || "家人")}</span><br><span class="rl">${esc(fam.relation || "家属")}</span></span></div>
`
    : `<div style="font-size:12px;color:var(--muted)">还没填家人，在「档案」里补上就行。</div>`;
}

async function refreshZone() {
  const d = await api("/api/companion");
  state.companion = d;
  const g = d.greeting || {};
  $("#zstream").innerHTML = "";
  zbAdd("her", g.question || "今天想说什么？");
  renderMood(d.summary || {});
  renderZmem(d.memory || []);
  renderZfamily();
  const tips = g.tips || [];
  $("#zsugs").innerHTML = tips.map((x) => `<button>${esc(x)}</button>`).join("");
  $("#zsugs").querySelectorAll("button").forEach((b) => b.onclick = () => zsend(b.textContent));
}

/* ---------------------------------------------------------------- 插件管理 */
const PLUGINS_KEY = "anxin_plugins";
const DEFAULT_PLUGINS = { xl: true, sched: true, report: true };

function loadPlugins() {
  try {
    state.plugins = { ...DEFAULT_PLUGINS, ...(JSON.parse(localStorage.getItem(PLUGINS_KEY) || "{}")) };
  } catch (e) { state.plugins = { ...DEFAULT_PLUGINS }; }
}

function savePlugins() {
  try { localStorage.setItem(PLUGINS_KEY, JSON.stringify(state.plugins)); } catch (e) {}
}

function applyPlugins() {
  const p = state.plugins || DEFAULT_PLUGINS;
  const show = (sel, on) => { const el = $(sel); if (el) el.classList.toggle("hidden", !on); };
  show("#btnCompanion", p.xl);
  show("#btnDeskpet", p.xl);
  show("#tabXl", p.xl);
  show("#btnRemind", p.sched);
  show("#btnReport", p.report);
  if (!p.xl) {
    if (state.mode === "xl") switchChat("team");
    api("/api/deskpet/stop", { method: "POST" }).catch(() => {});
  }
  if (state.agents && state.agents.length) renderAgents();
}

async function openContextInsight() {
  const hist = (($("#stream") || {}).innerText || "").length;
  const q = ($("#input") || {}).value || "";
  openSheet("上下文洞察", "这轮对话由什么组成", `<div id="ctxBody" class="note">读取中…</div>`, "");
  try {
    const d = await api(`/api/context/insight?q=${encodeURIComponent(q)}&history_chars=${hist}`);
    renderCtxInsight(d);
  } catch (e) {
    $("#ctxBody").innerHTML = `<div class="note">读取失败：${esc(e.message || e)}</div>`;
  }
}

function renderCtxInsight(d) {
  const max = Math.max(...d.sections.map((s) => s.tokens), 1);
  const pct = ((d.used / d.window) * 100).toFixed(1);
  const rows = d.sections.map((s) => `
    <div class="ctx-row" data-k="${s.key}">
      <div class="ctx-hd"><b>${esc(s.label)}</b><span>${s.chars} 字 · ${s.tokens} tok</span></div>
      <div class="ctx-bar"><i style="width:${Math.max(2, s.tokens / max * 100).toFixed(1)}%"></i></div>
      <pre class="ctx-pv hidden">${esc(s.preview)}</pre>
    </div>`).join("");
  $("#ctxBody").innerHTML = `
    <div class="ctx-top"><b>${d.used.toLocaleString()}</b><span>估算 tokens · 占 64k 窗口 ${pct}%</span></div>
    <div class="ctx-total"><i style="width:${Math.min(100, Number(pct))}%"></i></div>
    <div class="ctx-list">${rows}</div>
    <div class="note" style="margin-top:10px">中文按 1 字 1 tok、英文按 4 字符 1 tok 估算，只作上下文占用参考。</div>`;
  $$("#ctxBody .ctx-row").forEach((r) => {
    r.onclick = () => {
      const pv = r.querySelector(".ctx-pv");
      if (pv) pv.classList.toggle("hidden");
    };
  });
}

const PLUGIN_FEATURES = {
  xl: () => openZone(),
  sched: () => openSchedulePlugin(),
  report: () => openReport(),
  voice: () => openVoicePicker(),
  checklist: () => openChecklist(),
  weekly: () => openWeekly(),
  mood: () => openMoodQuick(),
  tokens: () => openTokenStats(),
  context: () => openContextInsight(),
  automation: () => openAutomation(),
  memory: () => openGlobalMemory(),
};

async function openWeekly() {
  let p = {};
  try { const d = await api("/api/profile"); p = d.profile || d; } catch (e) {}
  const since = Date.now() - 7 * 86400000;
  const vit = (p.vitals || []).filter((v) => { const t = Date.parse(String(v.at || "").replace(/-/g, "/")); return t && t >= since; });
  const sleep = (p.sleep_log || []).filter((v) => { const t = Date.parse(String(v.at || "").replace(/-/g, "/")); return t && t >= since; });
  const avg = (arr, k) => arr.length ? (arr.reduce((a, b) => a + Number(b[k] || 0), 0) / arr.length).toFixed(1) : "—";
  const rows = [
    ["血压记录", vit.filter((v) => v.sbp).length + " 次", vit.filter((v) => v.sbp).slice(-3).map((v) => `${v.sbp}/${v.dbp || "?"}`).join("、") || "—"],
    ["睡眠", sleep.length ? avg(sleep, "hours") + " 小时/晚" : "—", sleep.slice(-3).map((v) => `${v.hours}h`).join("、") || "—"],
    ["体重", vit.filter((v) => v.weight).length ? avg(vit.filter((v) => v.weight), "weight") + " kg" : "—", ""],
    ["在吃药", (p.meds || []).length + " 种", (p.meds || []).slice(0, 6).map((m) => m.raw).join("、")],
    ["记忆", (p.memory || []).length + " 条", ""],
  ];
  openSheet("家人周报", "最近 7 天，一页给子女看", `
    <table class="wk"><thead><tr><th>项目</th><th>这一周</th><th>最近</th></tr></thead>
    <tbody>${rows.map((r) => `<tr><td>${esc(r[0])}</td><td><b>${esc(r[1])}</b></td><td>${esc(r[2] || "—")}</td></tr>`).join("")}</tbody></table>
    <div class="note" style="margin-top:10px">${esc(p.name || "")} · ${esc(String(p.age || ""))} 岁 · 生成于 ${new Date().toLocaleString("zh-CN")}</div>
    <div style="margin-top:12px;text-align:right"><button class="send" id="wkPrint">打印 / 存 PDF</button></div>`, "");
  $("#wkPrint").onclick = () => window.print();
}

async function openMoodQuick() {
  openSheet("心情日记", "记一句，过一阵能看出变化", `
    <div class="note">今天心里怎么样？</div>
    <div style="display:flex;gap:8px;margin-top:12px">
      ${[1,2,3,4,5].map((n) => `<button class="ghost-btn mood-btn" data-score="${n}" style="flex:1">${["很差","不太好","一般","还行","挺好"][n-1]}</button>`).join("")}
    </div>
    <input id="moodNote" class="field" placeholder="想补一句也可以（可不填）" style="margin-top:12px;width:100%">
  `, "");
  $$(".mood-btn").forEach((b) => { b.onclick = async () => {
    try {
      await api("/api/companion/mood", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ score: Number(b.dataset.score), note: ($("#moodNote") || {}).value || "" }) });
      closeSheet(); toast("记下了");
    } catch (e) { toast("没记上：" + (e.message || e)); }
  }; });
}

function openAutomation() {
  let cfg = {};
  try { cfg = JSON.parse(localStorage.getItem("anxin_automation") || "{}"); } catch (e) {}
  const rows = [
    ["daily_report", "每天 21:00 生成日报", "打开时补跑，错过不追"],
    ["weekly_report", "每周日 20:00 家人周报", "把一周指标与用药整理成一页"],
    ["memory_digest", "每天 22:00 记忆摘要", "把当天事件压成三条事实"],
    ["cleanup", "每天 03:00 清理过期会话", "只删 30 天前的会话"],
  ];
  openSheet("自动化任务", "在本机保存开关；页面开着时按时间触发", `
    <div class="asr-list">${rows.map(([k, n, d]) => `<label class="asr-row">
      <input type="checkbox" data-auto="${k}" ${cfg[k] ? "checked" : ""}>
      <span class="asr-body"><b>${n}</b><span>${d}</span></span></label>`).join("")}</div>
    <div style="display:flex;gap:8px;margin-top:12px">
      <button class="ghost-btn" id="autoRunReport">立即生成日报</button>
      <button class="ghost-btn" id="autoRunClean">立即清理旧会话</button>
    </div>`, "");
  $$("#sheetBody input[data-auto]").forEach((el) => {
    el.onchange = () => {
      cfg[el.dataset.auto] = el.checked;
      localStorage.setItem("anxin_automation", JSON.stringify(cfg));
      toast(el.checked ? "已排期" : "已暂停");
    };
  });
  $("#autoRunReport").onclick = () => { closeSheet(); setTimeout(() => openReport(), 60); };
  $("#autoRunClean").onclick = async () => {
    try { const r = await api("/api/sessions/cleanup", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" }); toast("已清理 " + (r.removed || 0) + " 个旧会话"); }
    catch (e) { toast("清理失败：" + (e.message || e)); }
  };
}

function openPlugins() {
  const installed = [["xl", "小安", "heart", "点桌宠也能进来"], ["sched", "用药提醒", "bell", "拖药、改时间"],
                     ["report", "每日报告", "file", "每天一份 PDF"]];
  const market = [
    ["voice", "语音播报", "把结论念出来", "volume"],
    ["checklist", "复诊清单", "一页带去诊室", "list"],
    ["weekly", "家人周报", "每周发一次", "users"],
    ["mood", "心情日记", "记一句，过一阵看", "smile"],
    ["tokens", "Token 用量", "每个 Agent 花了多少", "pulse"],
    ["context", "上下文洞察", "这轮对话由什么组成", "brain"],
    ["automation", "自动化任务", "定时报告、提醒与清理", "clock"],
    ["memory", "记忆回顾", "按相关性看长期记忆", "archive"],
  ];
  const row = (k, n, d, ic, on, cls) => `<div class="plug-row plug-open ${cls || ""}" data-open="${k}">
    <span class="pic">${icon(ic, 15)}</span><span class="pn">${n}</span>
    <span class="pd">${d}</span><span style="flex:1"></span>
    <button class="sw ${on ? "on" : ""}" data-k="${k}" aria-label="${n}"></button></div>`;
  const rows = installed.map(([k, n, ic, d]) => row(k, n, d, ic, !!state.plugins[k])).join("");

  let customs = [];
  try { customs = JSON.parse(localStorage.getItem("anxin_custom_plugins") || "[]"); } catch (e) {}
  const customRows = customs.map((n) => `<div class="plug-row"><span class="pic">${icon("grid", 15)}</span>
    <span class="pn">${esc(n)}</span><span class="pd">自定义</span><span style="flex:1"></span>
    <button class="sw on" data-custom="${esc(n)}" aria-label="${esc(n)}"></button></div>`).join("");

  const marketRows = market.map(([k, n, d, ic]) => row(k, n, d, ic, !!state.plugins[k], "market")).join("");

  openSheet("插件", "", `
    <div class="plug-bar">
      <button class="ghost-btn" id="plugImport"><svg class="ic" width="13" height="13"><use href="#i-plus"/></svg>导入插件</button>
      <span class="pd">按名字，或把文件夹拖进来</span>
    </div>
    <div class="plug-drop hidden" id="plugDrop">把插件文件夹拖到这里</div>
    <div class="mk-title">已启用</div>${rows}${customRows}
    <div class="mk-title" style="margin-top:14px">插件市场</div>${marketRows}
    <div class="plug-foot"><a id="plugDoc">自定义插件说明</a></div>`, "");

  $("#plugImport").onclick = () => {
    const box = $("#plugDrop");
    box.classList.remove("hidden");
    box.innerHTML = `<input id="plugName" placeholder="例：my-plugin"><button class="ghost-btn" id="plugAdd">导入</button>`;
    $("#plugAdd").onclick = () => addCustomPlugin($("#plugName").value);
    $("#plugName").onkeydown = (e) => { if (e.key === "Enter") addCustomPlugin($("#plugName").value); };
    $("#plugName").focus();
  };
  const drop = $("#plugDrop");
  drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
  drop.addEventListener("dragleave", () => drop.classList.remove("over"));
  drop.addEventListener("drop", (e) => {
    e.preventDefault();
    drop.classList.remove("over");
    let name = "";
    try {
      const it = e.dataTransfer.items && e.dataTransfer.items[0];
      const entry = it && it.webkitGetAsEntry && it.webkitGetAsEntry();
      name = (entry && entry.name) || (e.dataTransfer.files[0] && e.dataTransfer.files[0].name) || "";
    } catch (err) {}
    addCustomPlugin(name);
  });
  $("#plugDoc").onclick = openPluginDoc;

  $$("#sheetBody .sw").forEach((b) => {
    b.onclick = (e) => {
      e.stopPropagation();
      if (b.dataset.custom) {
        const n = b.dataset.custom;
        const list = JSON.parse(localStorage.getItem("anxin_custom_plugins") || "[]").filter((x) => x !== n);
        localStorage.setItem("anxin_custom_plugins", JSON.stringify(list));
        toast("已移除");
        openPlugins();
        return;
      }
      const k = b.dataset.k;
      state.plugins[k] = !state.plugins[k];
      b.classList.toggle("on", state.plugins[k]);
      savePlugins();
      applyPlugins();
      toast(state.plugins[k] ? "已打开" : "已关闭");
    };
  });
  $$("#sheetBody .plug-open").forEach((r) => {
    r.onclick = () => {
      const k = r.dataset.open;
      if (!state.plugins[k]) { toast("先把开关打开"); return; }
      const fn = PLUGIN_FEATURES[k];
      if (fn) { closeSheet(); setTimeout(fn, 60); }
    };
  });
}

function addCustomPlugin(raw) {
  const name = String(raw || "").trim();
  if (!name) { toast("先写一个名字"); return; }
  let list = [];
  try { list = JSON.parse(localStorage.getItem("anxin_custom_plugins") || "[]"); } catch (e) {}
  if (list.includes(name)) { toast("已经装过了"); return; }
  list.push(name);
  localStorage.setItem("anxin_custom_plugins", JSON.stringify(list));
  toast("已导入 " + name, "ok");
  openPlugins();
}

function openPluginDoc() {
  openSheet("自定义插件说明", "", `<div class="law">
    <b>目录结构</b><br><code>my-plugin/</code><br>&nbsp;&nbsp;<code>plugin.json</code><br>
    &nbsp;&nbsp;<code>index.js</code>（可选）<br><br>
    <b>plugin.json</b><pre>{
  "name": "my-plugin",
  "version": "0.1.0",
  "title": "我的插件",
  "entry": "index.js",
  "permissions": ["profile:read", "chat:read"]
}</pre>
    <b>可用权限</b><br>profile:read 读档案 · chat:read 读对话 · memory:write 写记忆 ·
    report:write 生成报告 · notice:post 发通知<br><br>
    <b>注册方式</b><br>把文件夹拖进「导入插件」，或在输入框里写插件名；
    名称会记在本机，卸载时点开关即可移除。
  </div>`, "");
}

function openChecklist() {
  const p2 = state.profile || {};
  const meds = (p2.meds || []).map((m) => (m.raw || "").trim()).filter(Boolean);
  const conds = (p2.conditions || []).join("、");
  const high = (state.insights || []).filter((i) => i.tone === "warn").map((i) => i.title + "：" + i.text);
  openSheet("复诊清单", "", `<div class="law">
    <b>现在吃什么</b><br>${meds.map(esc).join("<br>") || "还没录"}</div>
    <div class="law" style="margin-top:10px"><b>基础病</b><br>${esc(conds) || "还没录"}</div>
    <div class="law" style="margin-top:10px"><b>要问医生</b><br>${high.map(esc).join("<br>") || "—"}</div>`, "");
}

function openLibrary() {
  const items = [
    ["药品说明书", "国家药品监督管理局，2024"],
    ["Beers 标准　2023", "美国老年医学会（AGS）"],
    ["STOPP/START 第 3 版", "2023，老年人不适当用药筛查"],
    ["KDIGO 2024", "慢性肾脏病评估与管理"],
    ["中国高血压防治指南", "2024"],
    ["中国 2 型糖尿病防治指南", "2024"],
    ["老年综合评估技术规范", "2017"],
    ["跌倒风险筛查与干预", "WHO，2017"],
  ];
  openSheet("资料库", "", `<div class="lib">${items.map(([a, b]) =>
    `<div><b>${a}</b>　${b}</div>`).join("")}</div>`, "");
}

function openDisclaimer() {
  openSheet("声明", "", `<div class="law">本工具为家庭用药与日常照护提供信息参考，不构成诊断、处方或治疗方案，不能替代执业医师的面诊与判断。药物是否调整、如何调整，由医生决定。<br><br>
出现胸痛、呼吸困难、意识不清、黑便或呕血、跌倒受伤、突然说不清话，请立即就医或拨打 120。</div>`, "");
}

/* ---------------------------------------------------------------- 白天 / 黑夜 */
const THEME_KEY = "anxin_theme";

function applyTheme(dark) {
  document.documentElement.classList.toggle("dark", !!dark);
  try { localStorage.setItem(THEME_KEY, dark ? "dark" : "light"); } catch (e) {}
}

function initTheme() {
  let saved = "";
  try { saved = localStorage.getItem(THEME_KEY) || ""; } catch (e) {}
  // 默认白天；只有用户自己切过黑夜才记黑夜
  const dark = saved === "dark";
  applyTheme(dark);
}

/* ---------------------------------------------------------------- 退出 */
function openExit() {
  openSheet("退出", "", `
    <div class="exit-row" id="exitApp"><b>退出应用</b><span>关闭这个页面</span></div>
    <div class="exit-row" id="exitLogout"><b>退出登录</b><span>切换其他档案，或者新建一份</span></div>`, "");
  $("#exitApp").onclick = async () => {
    try { await api("/api/deskpet/stop", { method: "POST" }); } catch (e) {}
    window.close();
    setTimeout(() => toast("浏览器不让脚本关闭，直接关掉这个标签页就行", "ok"), 300);
  };
  $("#exitLogout").onclick = () => { closeSheet(); openLogoutPicker(); };
}

async function openLogoutPicker() {
  let d = { items: [] };
  try { d = await api("/api/profiles?t=" + Date.now()); } catch (e) {}
  const rows = (d.items || []).map((p) => `<div class="pick-row" data-id="${esc(p.id)}">
    <div class="pn">${esc(p.name || "未命名")}</div>
    <div class="pm">${p.age ? esc(String(p.age)) + " 岁" : ""}</div>
    <span style="flex:1"></span><span class="pm">${esc((p.updated || "").slice(0, 10))}</span></div>`).join("");
  openSheet("切换档案", "", `${rows}<div class="exit-row" id="newProfile"><b>新建一份档案</b></div>`, "");
  $$("#sheetBody .pick-row").forEach((r) => r.onclick = async () => {
    await api("/api/profiles/switch", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: r.dataset.id }) });
    location.href = location.pathname + "?p=" + encodeURIComponent(r.dataset.id);
  });
  $("#newProfile").onclick = async () => {
    await api("/api/profiles/create", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ name: "" }) });
    location.href = location.pathname;
  };
}

/* ---------------------------------------------------------------- 全局记忆：放射状导图
   中心圆是管家，五个分支圆是五位顾问，分支外挂该类最近的三条记忆。
   节点就是普通 div + border-radius:50%，连线是画完之后读节点坐标现算的贝塞尔路径，
   不预渲染、不截图，所以窗口一窄一宽它自己就跟着重排。 */
const MEM_CATS = [
  ["药师", /药|剂量|相互作用|副作用|过敏|停|吃错/],
  ["营养师", /吃|盐|咸|饭|营养|钾|血糖|体重|胃口|喝/],
  ["康复师", /跌|摔|走|腿|锻炼|起夜|平衡|膝|扶/],
  ["慢性疾病管理师", /血压|血糖|肌酐|化验|复诊|指标|体检|糖化|血钾/],
  ["小安", /心情|孤单|闷|睡|害怕|女儿|儿子|孩子|没人|说话/],
];
/* 七个字塞不进 d=94 的圆，这一类手动断成两行 */
const MEM_BR_LABEL = { "慢性疾病管理师": "慢性疾病<br>管理师" };

function memLabel(text) {
  let s = String(text || "").replace(/^说过/, "").replace(/[「」“”"'《》]/g, "").trim();
  s = s.split(/[，。；、,.;!?！？：:]/)[0].replace(/\s+/g, "");
  return s.length > 7 ? s.slice(0, 7) + "…" : s;
}

/* 小圆里两行放得下：四字 2+2，七字 4+3，比在中间硬截好看 */
function memTwoLines(s) {
  const t = String(s || "");
  if (t.length <= 3) return `<span>${esc(t)}</span>`;
  const cut = Math.ceil(t.length / 2);
  return `<span>${esc(t.slice(0, cut))}</span><span>${esc(t.slice(cut))}</span>`;
}

function openGlobalMemory() {
  const mem = (((state.profile || {}).memory) || []).filter((m) => m && m.text);
  const groups = MEM_CATS.map(([name, re]) => ({ name, items: mem.filter((m) => re.test(m.text)) }));
  const last = mem.slice(-1)[0];
  const filled = groups.filter((g) => g.items.length).length;

  openSheet("全局记忆和规则", "", `
    <div class="mm-stats">
      <div class="mmc"><b>${mem.length}</b><span>记忆总数</span></div>
      <div class="mmc"><b>${filled}</b><span>有内容的分类</span></div>
      <div class="mmc"><b>${last ? esc(fmtWhen(last.at)) : "—"}</b><span>最近更新</span></div>
    </div>
    <div class="mm-tools"><button class="mini-btn" id="memClear">清除所有记忆</button></div>
    <div class="mrad" id="mrad"></div>
    <div class="mm-detail" id="mmDetail"></div>`, "");

  const mc = $("#memClear");
  if (mc) mc.onclick = async () => {
    if (!confirm("清除所有记忆和规则？档案本身会保留。")) return;
    try {
      const out = await api("/api/profile/memory", { method: "DELETE" });
      toast(`已清除 ${out.cleared || 0} 条记忆`);
      const d = await api("/api/profile");
      applyProfile(d);
      closeSheet();
      await refreshSide();
      openGlobalMemory();
    } catch (e) { toast("没清掉：" + e.message); }
  };

  const sel = { name: "全部", text: "" };
  const detail = (name, text) => {
    sel.name = name;
    sel.text = text || "";
    const box = $("#mmDetail");
    if (!box) return;
    if (text) {
      box.innerHTML = `<div class="mm-t">${esc(name)}</div><div class="mrow"><span>${esc(text)}</span></div>`;
      return;
    }
    const g = groups.find((x) => x.name === name);
    const items = name === "全部" ? mem : (g ? g.items : []);
    const rows = items.slice().reverse().slice(0, 12).map((m) =>
      `<div class="mrow"><span class="w">${esc(fmtWhen(m.at))}</span><span>${esc(m.text)}</span></div>`).join("");
    box.innerHTML = `<div class="mm-t">${esc(name === "全部" ? "Agent 记住的规则" : name)} · ${items.length} 条</div>`
      + (rows || `<div class="mrow"><span>这一类还没有记下什么</span></div>`);
  };

  drawMindMap($("#mrad"), groups, mem.length, { detail, sel: () => sel });
  detail("全部");
}

function attachMapZoom(host) {
  const stage = host.querySelector(".mrad-stage");
  if (!stage) return;
  const st = host._zoom || (host._zoom = { scale: 1, tx: 0, ty: 0 });
  const apply = () => { stage.style.transform = `translate(${st.tx}px,${st.ty}px) scale(${st.scale})`; };
  stage.style.transformOrigin = "0 0";
  apply();
  if (!host.dataset.zoomBound) {
    host.dataset.zoomBound = "1";
    host.addEventListener("wheel", (e) => {
      e.preventDefault();
      const r = host.getBoundingClientRect();
      const mx = e.clientX - r.left, my = e.clientY - r.top;
      const next = Math.min(2, Math.max(0.55, st.scale * (e.deltaY < 0 ? 1.1 : 0.9)));
      st.tx = mx - (mx - st.tx) * (next / st.scale);
      st.ty = my - (my - st.ty) * (next / st.scale);
      st.scale = next;
      apply();
    }, { passive: false });
    let drag = null;
    host.addEventListener("pointerdown", (e) => {
      if (e.target.closest(".mrad-node") || e.target.closest(".mrad-zoom")) return;
      drag = { x: e.clientX, y: e.clientY, tx: st.tx, ty: st.ty };
      host.setPointerCapture(e.pointerId);
    });
    host.addEventListener("pointermove", (e) => {
      if (!drag) return;
      st.tx = drag.tx + e.clientX - drag.x;
      st.ty = drag.ty + e.clientY - drag.y;
      apply();
    });
    host.addEventListener("pointerup", () => { drag = null; });
  }
  let zoom = host.querySelector(".mrad-zoom");
  if (!zoom) {
    zoom = document.createElement("div");
    zoom.className = "mrad-zoom";
    zoom.innerHTML = `<button data-z="in">＋</button><button data-z="out">－</button><button data-z="reset">复位</button>`;
    host.appendChild(zoom);
    zoom.onclick = (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      if (b.dataset.z === "in") st.scale = Math.min(2, st.scale * 1.2);
      else if (b.dataset.z === "out") st.scale = Math.max(0.55, st.scale / 1.2);
      else { st.scale = 1; st.tx = 0; st.ty = 0; }
      apply();
    };
  }
}

function drawMindMap(host, groups, total, api) {
  if (!host) return;

  const draw = () => {
    const availW = Math.round(host.clientWidth);
    if (availW < 140) return;

    /* 三档尺寸：弹层越窄，圆越小；再窄就把环压扁，靠 maxRx 兜住不出横向滚动 */
    const tier = availW >= 560 ? 0 : (availW >= 430 ? 1 : 2);
    const narrow = tier > 0;
    const G = [
      { root: 112, br: 92, sm: 66, rx: 186, ry: 142, gap: 20 },
      { root: 92, br: 76, sm: 56, rx: 148, ry: 118, gap: 14 },
      { root: 88, br: 64, sm: 50, rx: 148, ry: 78, gap: 10 },
    ][tier];
    const rRoot = G.root / 2, rBr = G.br / 2, rSm = G.sm / 2;
    const out = rBr + G.gap + rSm;          // 分支圆心推到小圆心的距离
    const pad = 10;
    const n = groups.length;
    /* 弹层一窄就把环压扁到刚好放得下，不拿横向滚动糊过去 */
    const maxRx = availW / 2 - pad - rBr - G.gap - rSm * 2;
    const rx = Math.max(56, Math.min(G.rx, maxRx));
    const ry = Math.max(G.ry * Math.min(1, rx / G.rx), rRoot + rBr + 14);

    const branches = [];
    const subs = [];
    groups.forEach((g, i) => {
      const a = -Math.PI / 2 + (i * 2 * Math.PI) / n;
      branches.push({ i, name: g.name, count: g.items.length,
        x: Math.cos(a) * rx, y: Math.sin(a) * ry });
      const picks = g.items.slice(-3).reverse();   // 一类最多挂三个，取最近的
      picks.forEach((m, k) => {
        const da = (k - (picks.length - 1) / 2) * 0.42;   // 约 ±24°，三个小圆不叠
        const ang = a + da;
        subs.push({ i, k, m,
          x: Math.cos(ang) * (rx + out),
          y: Math.sin(ang) * (ry + out) });
      });
    });

    let minX = -rRoot, maxX = rRoot, minY = -rRoot, maxY = rRoot;
    branches.forEach((b) => {
      minX = Math.min(minX, b.x - rBr); maxX = Math.max(maxX, b.x + rBr);
      minY = Math.min(minY, b.y - rBr); maxY = Math.max(maxY, b.y + rBr);
    });
    subs.forEach((s) => {
      minX = Math.min(minX, s.x - rSm); maxX = Math.max(maxX, s.x + rSm);
      minY = Math.min(minY, s.y - rSm); maxY = Math.max(maxY, s.y + rSm);
    });

    const stageW = Math.max(availW, Math.ceil(maxX - minX) + pad * 2);
    const stageH = Math.ceil(maxY - minY) + pad * 2;
    /* 按包围盒的中点对中，不是按圆心：分支不是正圆排布，中线会偏 */
    const cx = stageW / 2 - (minX + maxX) / 2;
    const cy = stageH / 2 - (minY + maxY) / 2;
    const px = (v) => Math.round(cx + v);
    const py = (v) => Math.round(cy + v);
    const sz = (d) => `width:${d}px;height:${d}px`;

    let html = `<div class="mrad-stage" style="width:${stageW}px;height:${stageH}px">`
      + `<svg class="mrad-lines" width="${stageW}" height="${stageH}" viewBox="0 0 ${stageW} ${stageH}"></svg>`
      + `<div class="mrad-node root" data-k="root" style="left:${px(-rRoot)}px;top:${py(-rRoot)}px;${sz(G.root)}">`
      + `<b>首席健康管家</b><i>${total} 条记忆</i></div>`;

    branches.forEach((b) => {
      const label = MEM_BR_LABEL[b.name] || esc(b.name);
      html += `<div class="mrad-node branch c${b.i}" data-k="b${b.i}" data-gi="${b.i}"
        title="${esc(b.name)} · ${b.count} 条"
        style="left:${px(b.x - rBr)}px;top:${py(b.y - rBr)}px;${sz(G.br)}">`
        + `<b>${label}</b><i>${b.count ? b.count + " 条" : "还没有"}</i></div>`;
    });
    subs.forEach((s) => {
      html += `<div class="mrad-node sub c${s.i}" data-k="s${s.i}-${s.k}" data-gi="${s.i}"
        data-text="${esc(s.m.text)}" title="${esc(s.m.text)}"
        style="left:${px(s.x - rSm)}px;top:${py(s.y - rSm)}px;${sz(G.sm)}">${memTwoLines(memLabel(s.m.text))}</div>`;
    });
    html += `</div>`;
    host.classList.toggle("is-narrow", narrow);
    host.classList.toggle("is-tiny", tier === 2);
    host.innerHTML = html;
    attachMapZoom(host);

    /* 节点已经在 DOM 里了，这时候才读坐标画线 */
    const stage = host.querySelector(".mrad-stage");
    const svg = host.querySelector(".mrad-lines");
    const nodes = Array.from(stage.querySelectorAll(".mrad-node"));
    const boxOf = (el) => {
      const w = el.offsetWidth, h = el.offsetHeight;
      return { x: el.offsetLeft + w / 2, y: el.offsetTop + h / 2, r: Math.min(w, h) / 2 - 1 };
    };
    const at = new Map();
    nodes.forEach((el) => at.set(el.dataset.k, boxOf(el)));
    const rootBox = at.get("root");

    const curve = (p1, p2) => {
      const dx = p2.x - p1.x, dy = p2.y - p1.y;
      if (Math.abs(dx) >= Math.abs(dy)) {
        const mx = p1.x + dx * 0.5;
        return `M${p1.x.toFixed(1)},${p1.y.toFixed(1)} C ${mx.toFixed(1)},${p1.y.toFixed(1)} ${mx.toFixed(1)},${p2.y.toFixed(1)} ${p2.x.toFixed(1)},${p2.y.toFixed(1)}`;
      }
      const my = p1.y + dy * 0.5;
      return `M${p1.x.toFixed(1)},${p1.y.toFixed(1)} C ${p1.x.toFixed(1)},${my.toFixed(1)} ${p2.x.toFixed(1)},${my.toFixed(1)} ${p2.x.toFixed(1)},${p2.y.toFixed(1)}`;
    };
    const edge = (a, b) => {
      const dx = b.x - a.x, dy = b.y - a.y;
      const d = Math.hypot(dx, dy) || 1;
      const ux = dx / d, uy = dy / d;
      return [{ x: a.x + ux * (a.r + 3), y: a.y + uy * (a.r + 3) },
        { x: b.x - ux * (b.r + 3), y: b.y - uy * (b.r + 3) }];
    };

    let paths = "";
    branches.forEach((b) => {
      const bb = at.get(`b${b.i}`);
      if (!rootBox || !bb) return;
      const p = edge(rootBox, bb);
      paths += `<path class="mrad-l lv1 c${b.i}" d="${curve(p[0], p[1])}"/>`;
    });
    subs.forEach((s) => {
      const sb = at.get(`s${s.i}-${s.k}`);
      const pb = at.get(`b${s.i}`);
      if (!sb || !pb) return;
      const p = edge(pb, sb);
      paths += `<path class="mrad-l lv2 c${s.i}" d="${curve(p[0], p[1])}"/>`;
    });
    svg.innerHTML = paths;

    const applySel = () => {
      const cur = api.sel();
      nodes.forEach((el) => {
        const gi = Number(el.dataset.gi);
        const name = groups[gi] ? groups[gi].name : "";
        const on = el.dataset.k === "root"
          ? (cur.name === "全部" && !cur.text)
          : (cur.text ? el.dataset.text === cur.text : name === cur.name);
        el.classList.toggle("on", !!on);
      });
    };
    nodes.forEach((el) => {
      el.onclick = () => {
        const k = el.dataset.k;
        const gi = Number(el.dataset.gi);
        const name = groups[gi] ? groups[gi].name : "全部";
        if (k === "root") api.detail("全部");
        else if (k.charAt(0) === "b") api.detail(name);
        else api.detail(name, el.dataset.text);
        applySel();
      };
    });
    applySel();
  };

  draw();

  let timer = 0, lastW = Math.round(host.clientWidth), ro = null;
  if (typeof ResizeObserver !== "undefined") {
    ro = new ResizeObserver(() => {
      const w = Math.round(host.clientWidth);
      if (!w || Math.abs(w - lastW) < 4) return;
      lastW = w;
      clearTimeout(timer);
      timer = setTimeout(draw, 60);
    });
    ro.observe(host);
  }
  LIVE.push({ stop: () => { if (ro) ro.disconnect(); clearTimeout(timer); } });
}

/* ---------------------------------------------------------------- Token 用量 *//* ---------------------------------------------------------------- Token 用量 *//* ---------------------------------------------------------------- Token 用量 */
const TAG_CN = { advisor: "首席健康管家", pharmacist: "药师", nutrition: "营养师", rehab: "康复师",
  chronic: "慢性疾病管理师", companion: "小安", compose: "成稿", chat: "其他" };

async function openTokenStats() {
  let d = { rows: [], total: 0, calls: 0 };
  try { d = await api("/api/llm/tokens"); } catch (e) {}
  const rows = (d.rows || []).filter((r) => r.total > 0);
  const max = Math.max(1, ...rows.map((r) => r.total));
  const body = rows.length ? rows.map((r) => `
    <div class="tk-row">
      <div class="tk-top"><span>${esc(TAG_CN[r.tag] || (String(r.tag).startsWith("spec_") ? "专科药师 · " + String(r.tag).slice(5) : r.tag))}</span>
        <span class="tk-n">${r.total.toLocaleString()} tokens · ${r.calls} 次</span></div>
      <div class="tk-bar"><i style="width:${Math.round(r.total / max * 100)}%"></i></div>
      <div class="tk-sub">输入 ${r.prompt.toLocaleString()} · 输出 ${r.completion.toLocaleString()}</div>
    </div>`).join("") : `<div class="mrow"><span>还没有调用</span></div>`;
  openSheet("Token 用量", "", `
    <div class="mm-stats"><div class="mmc"><b>${(d.total || 0).toLocaleString()}</b><span>总 tokens</span></div>
      <div class="mmc"><b>${d.calls || 0}</b><span>调用次数</span></div></div>
    <div class="tk-list">${body}</div>`, "");
}

/* ---------------------------------------------------------------- 版本日志 *//* ---------------------------------------------------------------- 版本日志 */
function openChangelog() {
  openSheet("版本更新", "", `<div class="changelog">
    <div class="ver"><h4>v2.1.0 · 2026-11-29</h4>
      会诊按问题分诊：专业问题只请对应顾问，说不清归属才组队；结论改成卡片，先给一句结论，再给要点，逐字出来；
      顾问讨论和投票收进「他们是怎么讨论的」；对话区可以切到小安，点桌宠也进这一格；
      顶栏加插件管理（小安 / 用药提醒 / 每日报告）与接口面板；左下角接口可换提供方、模型；
      左栏改成下一次用药；小安换成表情立绘；页脚加资料库与声明。</div>
    <div class="ver"><h4>v2.0.0 · 2026-11-20</h4>
      从单机用药审查升级成家庭健康顾问团：健康顾问、药师、营养师、康复师、慢病管理和小安；
      会诊意见、加权投票、健康画像、每日报告与家人同步。</div>
    <div class="ver"><h4>v1.0.0 · 2026-11-02</h4>
      用药审查：药名识别、438 种药的知识库、31 条不适当用药规则、122 组相互作用、按肾功能与年龄给剂量建议。</div>
  </div>`, "");
}

/* ---------------------------------------------------------------- 选择档案 */
function openProfilePicker(d) {
  const rows = (d.items || []).map((p) => `<div class="pick-row" data-id="${esc(p.id)}">
    <div class="pn">${esc(p.name || "未命名")}</div>
    <div class="pm">${p.age ? esc(String(p.age)) + " 岁" : ""}</div>
    <span style="flex:1"></span><span class="pm">${esc((p.updated || "").slice(0, 10))}</span></div>`).join("");
  openSheet("选择档案", "", rows, "");
  $$("#sheetBody .pick-row").forEach((r) => r.onclick = async () => {
    try {
      await api("/api/profiles/switch", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: r.dataset.id }) });
      location.href = location.pathname + "?p=" + encodeURIComponent(r.dataset.id);
    } catch (e) { toast("打不开这个档案"); }
  });
}

/* ---------------------------------------------------------------- 接口设置 */
async function openApi() {
  let d = null;
  try { d = await api("/api/settings/llm"); } catch (e) { d = null; }
  if (!d) { toast("没读到当前配置"); return; }
  const provs = d.providers || [];
  const cur = d.status || {};
  const active = provs.find((p) => p.name === d.active) || provs[0] || {};
  const opts = provs.map((p) =>
    `<option value="${esc(p.name)}" ${p.name === d.active ? "selected" : ""}>${esc(p.label)}</option>`).join("");

  openSheet("接口", "", `
    <div class="field"><label>提供方</label><select id="apiProv">${opts}</select></div>
    <div class="field"><label>Base URL</label><input id="apiBase" value="${esc(active.base_url || "")}"></div>
    <div class="field"><label>API Key</label>
      <input id="apiKey" type="password" placeholder="${active.has_key ? "已保存" : "sk-…"}"></div>
    <div class="grid2">
      <div class="field"><label>文本模型</label><input id="apiText" value="${esc(active.text_model || "")}"></div>
      <div class="field"><label>视觉模型</label><input id="apiVision" value="${esc(active.vision_model || "")}"></div>
    </div>`,
    `<button class="ghost-btn" id="apiTest">测试</button><div class="grow"></div>
     <button class="send" id="apiSave" style="height:38px;padding:0 16px">保存</button>`);

  const byName = Object.fromEntries(provs.map((p) => [p.name, p]));
  $("#apiProv").onchange = () => {
    const p = byName[$("#apiProv").value];
    if (!p) return;
    $("#apiBase").value = p.base_url || "";
    $("#apiText").value = p.text_model || "";
    $("#apiVision").value = p.vision_model || "";
    $("#apiKey").placeholder = p.has_key ? "已保存" : "sk-…";
  };
  $("#apiTest").onclick = async () => {
    $("#apiTest").disabled = true;
    try {
      const r = await api("/api/settings/llm/test", { method: "POST" });
      toast(r.ok ? `通了 · ${r.ms || 0} ms` : "没通，检查 Key 和地址");
    } catch (e) { toast("没通"); }
    $("#apiTest").disabled = false;
  };
  $("#apiSave").onclick = async () => {
    const body = {
      provider: $("#apiProv").value,
      base_url: $("#apiBase").value.trim(),
      text_model: $("#apiText").value.trim(),
      vision_model: $("#apiVision").value.trim(),
      api_key: $("#apiKey").value,
    };
    try {
      await api("/api/settings/llm", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      toast("已保存");
      closeSheet();
    } catch (e) { toast("保存失败"); }
  };
}

/* ---------------------------------------------------------------- 小安对话窗口 */
const XL_FACES = ["normal", "shy", "note", "drink", "cheer", "confused", "cat"];

function xlFaceFor(text, alert) {
  if (alert) return "confused";
  if (/记下|记住|写下来/.test(text)) return "note";
  if (/喝|水/.test(text)) return "drink";
  if (/谢谢|真好|开心|不错/.test(text)) return "cheer";
  return XL_FACES[Math.floor(Math.random() * XL_FACES.length)];
}

function xlBubble(who, text, face, alert) {
  const box = $("#xlStream");
  const el = document.createElement("div");
  el.className = "xl-msg " + who + (alert ? " alert" : "");
  const avatar = who === "her"
    ? `<img src="/assets/pet_states/${face || "normal"}.png" alt="">`
    : "";
  el.innerHTML = `${avatar}<div class="xl-bubble">${esc(text)}</div>`;
  box.appendChild(el);
  box.scrollTop = box.scrollHeight;
  return el;
}

const XL_ANIM = ["normal", "wave", "tablet", "shy", "note", "drink", "cheer", "confused", "cat", "sleep", "lie"];
let xlFaceTimer = null;

function startXlFace() {
  stopXlFace();
  let i = 0;
  xlFaceTimer = setInterval(() => {
    if (state.mode !== "xl") return;
    i = (i + 1) % XL_ANIM.length;
    const el = $("#xlFace");
    if (!el) return;
    el.src = `/assets/pet_states/${XL_ANIM[i]}.png`;
    el.classList.remove("pop");
    void el.offsetWidth;
    el.classList.add("pop");
  }, 3600);
}

function stopXlFace() {
  if (xlFaceTimer) clearInterval(xlFaceTimer);
  xlFaceTimer = null;
}

function switchChat(mode, aid) {
  if (mode === "agent") {
    const a = (state.agents || []).find((x) => x.id === aid);
    if (!a) return;
    state.mode = "team";
    state.focus = aid;
    state.agentTab = aid;
    const tab = $("#tabAgent");
    tab.classList.remove("hidden");
    tab.textContent = a.short || a.name;
    tab.classList.add("on");
    $("#tabTeam").classList.remove("on");
    const _tx = $("#tabXl"); if (_tx) _tx.classList.remove("on");
    $("#stream").classList.remove("hidden");
    $("#xlView").classList.add("hidden");
    $("#chatTitle").textContent = a.name;
    $("#headSub").textContent = `${a.title} · 单独对话`;
    $("#input").placeholder = `想跟${a.name}说什么…`;
    $("#btnThink").classList.remove("hidden");
    $("#focusBar") && $("#focusBar").classList.add("hidden");
    setWho(visibleAgents());
    $("#input").focus();
    return;
  }

  state.mode = mode;
  state.focus = "";
  state.agentTab = "";
  const xl = mode === "xl";
  $("#tabAgent").classList.add("hidden");
  setWho(xl ? [] : visibleAgents());
  $("#tabTeam").classList.toggle("on", !xl);
  const _tx2 = $("#tabXl"); if (_tx2) _tx2.classList.toggle("on", xl);
  $("#stream").classList.toggle("hidden", xl);
  $("#xlView").classList.toggle("hidden", !xl);
  $("#chatTitle").textContent = xl ? "小安" : "健康顾问团";
  $("#headSub").textContent = xl ? "情感陪伴与心理支持" : `${visibleAgents().length} 位顾问`;
  $("#input").placeholder = xl ? "今天想说什么？" : "说说今天哪儿不舒服，或者问我该注意什么…";
  $("#btnThink").classList.toggle("hidden", xl);
  if (xl) startXlFace(); else stopXlFace();
  if (xl && !$("#xlStream").dataset.loaded) loadXl();
}

async function loadXl() {
  $("#xlStream").dataset.loaded = "1";
  try {
    const d = await api("/api/companion");
    const g = d.greeting || {};
    $("#xlState").textContent = "在听";
    xlBubble("her", g.question || "今天想说什么？", "wave");
    $("#xlSugs").innerHTML = (g.tips || []).map((x) => `<button>${esc(x)}</button>`).join("");
    $("#xlSugs").querySelectorAll("button").forEach((b) => b.onclick = () => xlSend(b.textContent));
  } catch (e) {
    xlBubble("her", "我这边没连上，等一下再试。", "confused");
  }
}

async function xlSend(text) {
  text = String(text || "").trim();
  if (!text || state.xlBusy) return;
  state.xlBusy = true;
  $("#btnSend").disabled = true;
  $("#btnSend").classList.add("loading");
  xlBubble("me", text);
  $("#input").value = "";
  $("#xlState").textContent = "正在想…";
  const typing = xlBubble("her", "…", "confused");
  try {
    const out = await api("/api/companion/chat", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, session_id: state.xlSid || "" }),
    });
    state.xlSid = out.session_id || state.xlSid;
    typing.remove();
    const face = xlFaceFor(out.text || "", out.alert);
    xlBubble("her", out.text || "我在听。", face, out.alert);
    $("#xlFace").src = `/assets/pet_states/${face}.png`;
    $("#xlState").textContent = out.alert ? "有点担心你" : "在听";
  } catch (e) {
    typing.remove();
    xlBubble("her", "我这边一时没连上，你再说一遍好吗？", "confused");
    $("#xlState").textContent = "没连上";
  } finally {
    state.xlBusy = false;
    $("#btnSend").disabled = false;
    $("#btnSend").classList.remove("loading");
  }
}

async function openZone() {
  $("#zone").classList.remove("hidden");
  document.body.style.overflow = "hidden";
  try { await refreshZone(); } catch (e) { zbAdd("her", "我这边没连上，等一下再试。"); }
  setTimeout(() => $("#zinput") && $("#zinput").focus(), 200);
}

function closeZone() {
  $("#zone").classList.add("hidden");
  document.body.style.overflow = "";
}

async function zsend(text) {
  text = String(text || "").trim();
  if (!text || state.zBusy) return;
  state.zBusy = true;
  $("#zsend").disabled = true;
  $("#zsend").classList.add("loading");
  zbAdd("me", text);
  $("#zinput").value = "";
  const typing = document.createElement("div");
  typing.className = "zb her";
  typing.innerHTML = `<span class="typing"><i></i><i></i><i></i></span>`;
  $("#zstream").appendChild(typing);
  $("#zstream").scrollTop = $("#zstream").scrollHeight;
  try {
    const out = await api("/api/companion/chat", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: text, session_id: state.companionSid || "" }),
    });
    state.companionSid = out.session_id || state.companionSid;
    typing.remove();
    zbAdd("her", out.text || "我在听。", out.alert);
  } catch (e) {
    typing.remove();
    zbAdd("her", "我这边一时没连上，你再说一遍好吗？");
  } finally {
    state.zBusy = false;
    $("#zsend").disabled = false;
    $("#zsend").classList.remove("loading");
  }
}

async function saveMood(score) {
  const note = ($("#moodNote").value || "").trim();
  try {
    const d = await api("/api/companion/mood", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ score, note }),
    });
    renderMood(d.summary || {});
    $("#moodNote").value = "";
    $$("#moodRow button").forEach((b) => b.classList.toggle("on", Number(b.dataset.s) === score));
    toast(score >= 4 ? "记下了，今天还不错" : "记下了，难受的时候随时叫我");
  } catch (e) { toast("没记上：" + e.message); }
}

async function startDeskpet() {
  try {
    const out = await api("/api/deskpet/start", { method: "POST" });
    toast(out.already ? "小安已经在桌面上了" : "小安去桌面了，看屏幕右下角");
  } catch (e) {
    toast("桌宠没起来：" + e.message);
  }
}

async function toggleCare() {
  setCare(!state.care);
  const frame = $("#schedFrame");
  if (frame && frame.contentWindow) {
    try { frame.contentWindow.postMessage({ type: "care", on: state.care }, "*"); } catch (e) {}
  }
  try {
    await api("/api/profile", {
      method: "PUT", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ preferences: { care_mode: state.care } }),
    });
  } catch {}
}

/* ---------------------------------------------------------------- 绑定（专区与桌宠） */
function bindZone() {
  $("#tabTeam").onclick = () => switchChat("team");
  const _tx3 = $("#tabXl"); if (_tx3) _tx3.onclick = () => switchChat("xl");
  $("#tabAgent").onclick = () => state.agentTab && switchChat("agent", state.agentTab);
  $("#btnCompanion").onclick = openZone;
  $("#zoneBack").onclick = closeZone;
  $("#btnDeskpet").onclick = startDeskpet;
  $("#zoneCare").onclick = toggleCare;
  $("#petTalk").onclick = () => { $("#zinput").focus(); zbAdd("her", "我在呢，想说什么都行。"); };
  $("#petQuiet").onclick = () => {
    closeZone();
    toast("小安在桌面右下角，点它就能说话");
    startDeskpet();
  };
  $("#moodRow").querySelectorAll("button").forEach((b) => {
    b.onclick = () => {
      $$("#moodRow button").forEach((x) => x.classList.remove("on"));
      b.classList.add("on");
      saveMood(Number(b.dataset.s));
    };
  });
  $("#moodSave").onclick = () => {
    const on = $("#moodRow button.on");
    saveMood(on ? Number(on.dataset.s) : 3);
  };
  $("#zsend").onclick = () => zsend($("#zinput").value);
  $("#zinput").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); zsend($("#zinput").value); }
  });
  $("#zinput").addEventListener("input", () => {
    const t = $("#zinput");
    t.style.height = "auto";
    t.style.height = Math.min(110, Math.max(42, t.scrollHeight)) + "px";
  });
}

document.addEventListener("DOMContentLoaded", () => { bindZone(); });

function buildCareMenu() {
  if ($("#careMenu")) return;
  const el = document.createElement("div");
  el.id = "careMenu";
  el.className = "care-menu";
  el.innerHTML = `
    <button data-a="profile"><svg width="22" height="22"><use href="#i-user"/></svg><span>档案</span></button>
    <button data-a="vitals"><svg width="22" height="22"><use href="#i-pulse"/></svg><span>指标</span></button>
    <button data-a="memory"><svg width="22" height="22"><use href="#i-brain"/></svg><span>记忆</span></button>
    <button data-a="meds"><svg width="22" height="22"><use href="#i-pill"/></svg><span>用药助手</span></button>`;
  document.body.appendChild(el);
  el.onclick = (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.a === "profile") openProfile();
    else if (b.dataset.a === "vitals") openVitals();
    else if (b.dataset.a === "memory") openGlobalMemory();
    else openReminders();
  };
}

/* ---------------------------------------------------------------- 新会话 */
function newChat() {
  state.sessionId = "";
  state.queue = [];
  state.busy = false;
  try { localStorage.removeItem(histKey("team")); } catch (e) {}
  const s = $("#stream");
  if (s) s.innerHTML = "";
  renderWelcome();
  const inp = $("#input");
  if (inp) { inp.value = ""; inp.focus(); }
  toast("已开新会话", "ok", 1500);
}

/* ---------------------------------------------------------------- 历史会话 */
function histTitle(q) {
  const t = String(q || "").trim()
    .replace(/^(请问|帮我看下|帮我看看)[，,：:\s]*/, "")
    .replace(/[，。！？、,.!?；;：:\s]+$/, "");
  return t.slice(0, 16);
}

const _histTitles = {};

async function histTitleFor(sid) {
  if (_histTitles[sid]) return _histTitles[sid];
  try {
    const d = await api("/api/session/" + encodeURIComponent(sid));
    const msgs = d.messages || [];
    let q = (msgs.find((m) => m.role === "user") || {}).content || "";
    if (!q && (d.turns || []).length) q = String(d.turns[0].case || "");
    const last = msgs.length ? String(msgs[msgs.length - 1].content || "") : "";
    const out = {
      title: histTitle(q) || "空会话",
      last: last.slice(0, 60),
      turns: Math.max(1, Math.round(msgs.length / 2)),
    };
    _histTitles[sid] = out;
    return out;
  } catch (e) {
    return { title: "空会话", last: "", turns: 0 };
  }
}

async function openHistory() {
  const mask = $("#histMask"), list = $("#histList");
  if (!mask || !list) return;
  mask.classList.remove("hidden");
  list.innerHTML = `<div class="hist-empty">加载中…</div>`;
  try {
    const pid = (state.profile && state.profile.id) || "";
    const d = await api("/api/sessions?profile_id=" + encodeURIComponent(pid));
    const rows = d.sessions || [];
    if (!rows.length) {
      list.innerHTML = `<div class="hist-empty">还没有历史会话</div>`;
      return;
    }
    list.innerHTML = rows.map((r) => `
      <div class="hist-row" data-sid="${esc(r.sid)}" data-at="${esc(r.updated_at || "")}">
        <div class="t"><b data-title="${r.title ? "1" : "0"}">${esc(r.title || "读取中…")}</b>
          <span>${esc(r.last || "")}</span></div>
        <em>${esc(r.updated_at || "")} · ${r.turns || 0} 轮</em>
        <button class="hist-del" data-del="${esc(r.sid)}" title="删除">删</button>
      </div>`).join("");
    list.querySelectorAll(".hist-row").forEach((row) => {
      row.onclick = (e) => {
        if (e.target.closest(".hist-del")) return;
        loadSession(row.dataset.sid);
      };
      const b = row.querySelector("b[data-title]");
      if (b && b.dataset.title === "0") {
        histTitleFor(row.dataset.sid).then((info) => {
          b.textContent = info.title;
          const span = row.querySelector(".t span");
          if (span && !span.textContent) span.textContent = info.last;
          const em = row.querySelector("em");
          if (em && info.turns) em.textContent = `${row.dataset.at || ""} · ${info.turns} 轮`;
        });
      }
    });
    list.querySelectorAll(".hist-del").forEach((b) => {
      b.onclick = async (e) => {
        e.stopPropagation();
        try { await api("/api/session/" + encodeURIComponent(b.dataset.del), { method: "DELETE" }); } catch (err) {}
        delete _histTitles[b.dataset.del];
        openHistory();
      };
    });
  } catch (e) {
    list.innerHTML = `<div class="hist-empty">读不到会话列表</div>`;
  }
}

async function loadSession(sid) {
  try {
    const d = await api("/api/session/" + encodeURIComponent(sid));
    const msgs = d.messages || [];
    state.sessionId = sid;
    $("#stream").innerHTML = "";
    if (!msgs.length) renderWelcome();
    msgs.forEach((m) => {
      const c = String(m.content || "").slice(0, 1600);
      if (!c) return;
      if (m.role === "user") pushUser(c);
      else pushAdvisor(c);
    });
    $("#histMask").classList.add("hidden");
    scrollBottom();
    toast("已回到这段会话", "ok", 1600);
  } catch (e) {
    toast("这段会话读不出来");
  }
}

function initHistory() {
  const btn = $("#btnHistory"), mask = $("#histMask");
  if (!btn || !mask) return;
  btn.onclick = openHistory;
  const x = $("#histClose");
  if (x) x.onclick = () => mask.classList.add("hidden");
  mask.addEventListener("click", (e) => { if (e.target === mask) mask.classList.add("hidden"); });
  const nc = $("#btnNewChat");
  if (nc) nc.onclick = newChat;
  if (location.hash === "#hist") openHistory();
}

/* ---------------------------------------------------------------- 上下文洞察 */
function ctxNum(n) { return Number(n || 0).toLocaleString("zh-CN"); }

function ctxDur(sec) {
  if (!sec) return "—";
  if (sec < 60) return Math.round(sec) + "s";
  const h = Math.floor(sec / 3600), m = Math.round((sec % 3600) / 60);
  return h ? `${h}h${m}m` : `${m}m`;
}

function ctxDonut(el, parts) {
  const total = parts.reduce((a, b) => a + b.v, 0) || 1;
  let acc = 0;
  el.style.background = `conic-gradient(${parts.map((p) => {
    const from = (acc / total) * 100; acc += p.v; const to = (acc / total) * 100;
    return `${p.c} ${from}% ${to}%`;
  }).join(",")})`;
}

function ctxLegend(el, parts) {
  el.innerHTML = parts.map((p) =>
    `<div><i style="background:${p.c}"></i>${esc(p.n)}<b>${p.t}</b></div>`).join("");
}

async function refreshCtxInsight() {
  const dash = $("#ctxDash");
  if (!dash || dash.classList.contains("hidden")) return;
  try {
    const d = await api("/api/context-insight");
    const s = d.stats || {};
    const cost = (d.cost && d.cost.total) || 0;
    $("#cdSub").textContent = `实时 · ${s.last_model || "本机"}`;
    const kpis = [
      ["全部会话", ctxNum(d.sessions), "本机保存"],
      ["Token 消耗", ctxNum(s.total_tokens), `${ctxNum(s.calls)} 次调用`],
      ["预估费用", "¥" + Number(cost).toFixed(2), "命中 / 未命中 / 输出估算"],
      ["缓存命中", s.hit_rate == null ? "—" : Math.round(s.hit_rate * 100) + "%",
        `${ctxNum(s.cache_hit)} / ${ctxNum((s.cache_hit || 0) + (s.cache_miss || 0))}`],
      ["模型调用", ctxNum(s.calls), `失败 ${ctxNum(s.errors)}`],
      ["活跃时长", ctxDur(d.uptime_sec), "本次启动"],
    ];
    $("#cdKpis").innerHTML = kpis.map(([n, v, sub]) =>
      `<div class="cd-kpi"><b>${v}</b><span>${n}</span><i>${sub}</i></div>`).join("");

    const days = d.days || [];
    const maxTok = Math.max(1, ...days.map((x) => x.tokens));
    $("#cdBars").innerHTML = days.map((x) =>
      `<div class="cd-bar"><u>${x.cost ? "¥" + x.cost.toFixed(2) : ""}</u>
        <i style="height:${Math.max(2, (x.tokens / maxTok) * 100)}%"></i>
        <em>${String(x.date).slice(5)}</em></div>`).join("");
    $("#cdDaysSub").textContent = `${ctxNum(days.reduce((a, b) => a + b.tokens, 0))} tokens`;

    const heat = d.heatmap || [];
    const maxH = Math.max(1, ...heat.flat());
    $("#cdHeat").innerHTML = heat.map((row) => row.map((v) =>
      `<i style="opacity:${(0.06 + 0.9 * (v / maxH)).toFixed(2)}" title="${v} 次"></i>`).join("")).join("");

    const tokParts = [
      { n: "命中 prompt", v: s.cache_hit || 0, c: "#10B981", t: ctxNum(s.cache_hit) },
      { n: "未命中 prompt", v: s.cache_miss || 0, c: "#0F766E", t: ctxNum(s.cache_miss) },
      { n: "补全", v: s.completion_tokens || 0, c: "#F59E0B", t: ctxNum(s.completion_tokens) },
    ];
    ctxDonut($("#cdDonutTok"), tokParts);
    ctxLegend($("#cdLegTok"), tokParts);
    $("#cdTokTotal").textContent = ctxNum(s.total_tokens) + " tokens";

    const tags = (d.by_tag || []).slice(0, 6);
    const palette = ["#0F766E", "#10B981", "#F59E0B", "#6366F1", "#EC4899", "#94A3B8"];
    const timeParts = tags.map((t, i) => ({
      n: t.tag, v: t.ms || 0, t: ctxDur((t.ms || 0) / 1000), c: palette[i % palette.length],
    }));
    if (timeParts.length) {
      ctxDonut($("#cdDonutTime"), timeParts);
      ctxLegend($("#cdLegTime"), timeParts);
    }

    $("#cdTags").innerHTML = (d.by_tag || []).slice(0, 8).map((t) =>
      `<div class="cd-item"><span>${esc(t.tag)}</span><b>${ctxNum(t.total)}</b>
        <i>${t.hit_rate == null ? "—" : Math.round(t.hit_rate * 100) + "%"}</i></div>`).join("");

    const tools = d.tools || {};
    $("#cdToolTotal").textContent = ctxNum(tools.calls) + " 次";
    const toolRows = Object.entries(tools.by_tool || {}).slice(0, 8).map(([n, c]) =>
      `<div class="cd-item"><span>${esc(n)}</span><b>×${ctxNum(c)}</b><i></i></div>`).join("");
    $("#cdTools").innerHTML = toolRows || `<div class="cd-item"><span>本轮还没有工具调用</span></div>`;
  } catch (e) {
    /* 仪表盘不打断聊天 */
  }
}

function initCtxInsight() {
  const btn = $("#ctxBtn"), dash = $("#ctxDash");
  if (!btn || !dash) return;
  const open = () => { dash.classList.remove("hidden"); refreshCtxInsight(); };
  btn.onclick = open;
  const x = $("#ctxClose");
  if (x) x.onclick = () => dash.classList.add("hidden");
  dash.addEventListener("click", (e) => { if (e.target === dash) dash.classList.add("hidden"); });
  if (location.hash === "#ctx") open();
  setInterval(refreshCtxInsight, 5000);
}



document.addEventListener("DOMContentLoaded", boot);
