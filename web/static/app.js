// Cek Buzzer: frontend (tanpa framework, tanpa build step).

const $ = (sel, root = document) => root.querySelector(sel);
const nf = new Intl.NumberFormat("id-ID");
const cf = new Intl.NumberFormat("id-ID", { notation: "compact", maximumFractionDigits: 1 });
const DAYS = ["Sen", "Sel", "Rab", "Kam", "Jum", "Sab", "Min"];
const SVGNS = "http://www.w3.org/2000/svg";

const state = { platforms: [], selected: null, demo: [], model: null, multi: {}, lastResult: null };

// ---------------------------------------------------------------- helpers
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k === "style") node.style.cssText = v; // lewat CSSOM: diizinkan oleh Content-Security-Policy
    else if (k.startsWith("on")) node.addEventListener(k.slice(2), v);
    else node.setAttribute(k, v === true ? "" : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return node;
}
function svg(tag, attrs = {}, ...children) {
  const node = document.createElementNS(SVGNS, tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== null && v !== undefined) node.setAttribute(k, v);
  for (const c of children.flat()) if (c) node.append(c instanceof Node ? c : document.createTextNode(String(c)));
  return node;
}
const safeUrl = (u) => (typeof u === "string" && /^https?:\/\//i.test(u) ? u : null);
const fmt = (n) => (n === null || n === undefined ? "–" : nf.format(n));
const fmtC = (n) => (n === null || n === undefined ? "–" : n >= 10000 ? cf.format(n) : nf.format(n));
const pct = (x) => `${Math.round(x * 100)}%`;
function fmtDate(iso, withTime = true) {
  const d = new Date(iso);
  if (isNaN(d)) return "–";
  const tz = $("#tz").value;
  const opts = withTime
    ? { day: "numeric", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit", timeZone: tz }
    : { day: "numeric", month: "short", year: "numeric", timeZone: tz };
  return new Intl.DateTimeFormat("id-ID", opts).format(d);
}

// ---------------------------------------------------------------- tooltip
const tip = $("#tooltip");
function showTip(evt, html) {
  tip.replaceChildren(...html);
  tip.hidden = false;
  const r = evt.currentTarget?.getBoundingClientRect?.();
  let x = evt.clientX ?? (r ? r.left + r.width / 2 : 0);
  let y = evt.clientY ?? (r ? r.top : 0);
  const w = tip.offsetWidth, hgt = tip.offsetHeight;
  x = Math.min(Math.max(8, x - w / 2), window.innerWidth - w - 8);
  y = y - hgt - 12 < 8 ? y + 18 : y - hgt - 12;
  tip.style.left = `${x}px`;
  tip.style.top = `${y}px`;
}
const hideTip = () => { tip.hidden = true; };
window.addEventListener("scroll", hideTip, { passive: true });

// ---------------------------------------------------------------- charts
function niceMax(v) {
  if (v <= 4) return Math.max(1, Math.ceil(v));
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= v) return m * p;
  return 10 * p;
}
function roundedTopBar(x, y, w, h, r = 4) {
  if (h <= 0) return "";
  r = Math.min(r, w / 2, h);
  return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
}

/** Bar chart satu seri. values: number[], labels: string[] */
// Lebar viewBox mengikuti lebar tampilan agar teks grafik tetap ~11px di layar.
function chartWidth(wide) {
  const vw = Math.min(window.innerWidth, 1080);
  if (vw <= 820) return Math.max(300, vw - 80);
  return wide ? 1000 : 480;
}

function barChart({ values, labels, tipText, labelEvery = 1, height = 180, highlight = [], wide = false }) {
  const W = chartWidth(wide), H = height, m = { l: 34, r: 6, t: 8, b: 22 };
  const iw = W - m.l - m.r, ih = H - m.t - m.b;
  const max = niceMax(Math.max(...values, 0));
  const n = values.length, step = iw / n, gap = Math.min(2, step * 0.2), bw = Math.max(1, step - gap);
  // Lewati label otomatis bila tidak muat (perkiraan 6,2px per karakter).
  const longest = Math.max(...labels.map((l) => String(l).length));
  labelEvery = Math.max(labelEvery, Math.ceil((longest * 6.2 + 6) / step));
  const root = svg("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img" });
  const grid = svg("g", { class: "grid" });
  for (let i = 0; i <= 4; i++) {
    const v = (max / 4) * i, y = m.t + ih - (v / max) * ih;
    grid.append(svg("line", { x1: m.l, x2: W - m.r, y1: y, y2: y }));
    if (i % 2 === 0 || max <= 4) {
      grid.append(svg("text", { x: m.l - 6, y: y + 3.5, "text-anchor": "end" }, Number.isInteger(v) ? fmt(v) : v.toFixed(1)));
    }
  }
  root.append(grid);
  const bars = svg("g");
  values.forEach((v, i) => {
    const x = m.l + i * step + gap / 2, h = (v / max) * ih, y = m.t + ih - h;
    const hit = svg("rect", { class: "hit", x: m.l + i * step, y: m.t, width: step, height: ih, tabindex: 0,
      "aria-label": `${labels[i]}: ${v}` });
    const bar = svg("path", { class: "bar" + (highlight.length && !highlight.includes(i) ? " dim" : ""), d: roundedTopBar(x, y, bw, h) });
    const on = (e) => { bar.classList.add("hover"); showTip(e, tipText(i)); };
    const off = () => { bar.classList.remove("hover"); hideTip(); };
    hit.addEventListener("mousemove", on); hit.addEventListener("focus", on);
    hit.addEventListener("mouseleave", off); hit.addEventListener("blur", off);
    bars.append(bar, hit);
    if (i % labelEvery === 0) {
      root.append(svg("text", { x: m.l + i * step + step / 2, y: H - 6, "text-anchor": "middle" }, labels[i]));
    }
  });
  root.append(svg("line", { class: "axis", x1: m.l, x2: W - m.r, y1: m.t + ih, y2: m.t + ih, stroke: "var(--border)" }));
  root.append(bars);
  return root;
}

function heatmap(matrix) {
  const W = chartWidth(true), cell = Math.min(34, (W - 34) / 24), H = cell * 7 + 22;
  const max = Math.max(1, ...matrix.flat());
  const root = svg("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Peta aktivitas per hari dan jam" });
  matrix.forEach((row, d) => {
    root.append(svg("text", { x: 26, y: d * cell + cell / 2 + 4, "text-anchor": "end" }, DAYS[d]));
    row.forEach((v, hr) => {
      const lvl = v === 0 ? 0 : Math.min(7, 1 + Math.floor((v / max) * 6.999));
      const r = svg("rect", { class: "cell", x: 34 + hr * cell, y: d * cell, width: cell, height: cell, rx: 3,
        fill: `var(--seq-${lvl})`, tabindex: 0, "aria-label": `${DAYS[d]} ${hr}:00, ${v} posting` });
      const on = (e) => { r.classList.add("hover"); showTip(e, [el("b", { text: `${DAYS[d]}, ${String(hr).padStart(2, "0")}.00–${String(hr).padStart(2, "0")}.59` }), el("br"), `${v} posting`]); };
      const off = () => { r.classList.remove("hover"); hideTip(); };
      r.addEventListener("mousemove", on); r.addEventListener("focus", on);
      r.addEventListener("mouseleave", off); r.addEventListener("blur", off);
      root.append(r);
    });
  });
  for (let hr = 0; hr < 24; hr += 3) root.append(svg("text", { x: 34 + hr * cell + cell / 2, y: H - 6, "text-anchor": "middle" }, String(hr).padStart(2, "0")));
  return root;
}

function seqLegend() {
  return el("div", { class: "legend-seq" }, "sedikit",
    el("span", { class: "sw" }, [0, 1, 2, 3, 4, 5, 6, 7].map((i) => el("span", { style: `background:var(--seq-${i})` }))), "banyak");
}

function tableView(headers, rows) {
  return el("details", { class: "table-view" }, el("summary", { text: "Lihat sebagai tabel" }),
    el("table", {}, el("thead", {}, el("tr", {}, headers.map((h) => el("th", { text: h })))),
      el("tbody", {}, rows.map((r) => el("tr", {}, r.map((c) => el("td", { text: c })))))));
}

function hbars(items, nameKey, valueKey, prefix = "") {
  if (!items.length) return el("p", { class: "empty", text: "Tidak ada data." });
  const max = Math.max(...items.map((i) => i[valueKey]));
  return el("div", { class: "hbars" }, items.map((i) => el("div", { class: "hbar" },
    el("span", { class: "name", title: prefix + i[nameKey], text: prefix + i[nameKey] }),
    el("div", { class: "track" }, el("div", { class: "fill", style: `width:${(i[valueKey] / max) * 100}%` })),
    el("span", { class: "num", text: fmt(i[valueKey]) }))));
}

// ---------------------------------------------------------------- render: result
const STATUS = {
  normal: ["✓", "Normal"], waspada: ["!", "Waspada"], mencurigakan: ["!!", "Mencurigakan"], na: ["–", "Tidak tersedia"],
};
const VERDICT_ICON = { high: "!!", review: "!", weak: "?", low: "✓" };
const statusTag = (s) => el("span", { class: `st ${s}` }, el("i", { text: STATUS[s][0], "aria-hidden": "true" }), STATUS[s][1]);

function profileCard(r) {
  const p = r.profile;
  const avatarUrl = safeUrl(p.avatar_url);
  const initial = (p.display_name || p.username || "?").trim()[0]?.toUpperCase() || "?";
  const avatar = avatarUrl
    ? el("img", { class: "avatar", src: avatarUrl, alt: "", referrerpolicy: "no-referrer", onerror: (e) => e.target.replaceWith(el("div", { class: "avatar", text: initial })) })
    : el("div", { class: "avatar", text: initial });
  const link = safeUrl(p.url);
  const h = r.habits || {};
  return el("section", { class: "card" },
    el("div", { class: "profile-head" }, avatar,
      el("div", {},
        el("p", { class: "profile-name", text: p.display_name || p.username }),
        el("div", { class: "profile-handle" }, link ? el("a", { href: link, target: "_blank", rel: "noopener noreferrer", text: `@${p.username}` }) : `@${p.username}`),
        el("div", { class: "badges" },
          el("span", { class: "badge", text: r.platform_label || r.platform }),
          el("span", { class: "badge" + (r.source.official ? " official" : ""), text: r.source.label }),
          p.verified ? el("span", { class: "badge", text: "Terverifikasi" }) : null,
          r.cached ? el("span", { class: "badge", text: "dari cache" }) : null))),
    p.bio ? el("p", { class: "bio", text: p.bio }) : null,
    el("div", { class: "stats" },
      stat("Follower", fmtC(p.followers)), stat("Following", fmtC(p.following)),
      stat("Posting dianalisis", fmt(h.n_posts || 0)),
      stat("Akun dibuat", p.created_at ? fmtDate(p.created_at, false) : "–")));
}
const stat = (k, v) => el("div", { class: "stat" }, el("div", { class: "k", text: k }), el("div", { class: "v", text: v, title: v }));

// Model probabilistik tidak pernah 100% yakin: tampilkan 1–99.
const scoreText = (p) => String(Math.min(99, Math.max(1, Math.round(p * 100))));

function scoreCard(r) {
  const s = r.score, prob = s.probability;
  const lvl = s.level;
  return el("section", { class: "card score-card" },
    el("h2", { text: "Skor buzzer" }),
    el("div", { class: "score-top" },
      el("div", { class: "score-num" }, scoreText(prob), el("small", { text: "%" })),
      el("div", { class: "score-cap", text: "kemiripan pola dengan akun buzzer" })),
    el("div", { class: `verdict lvl-${lvl}` }, el("span", { class: "vicon", "aria-hidden": "true", text: VERDICT_ICON[lvl] }), s.label),
    el("div", { class: "meter", role: "meter", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": Math.round(prob * 100), "aria-label": "Skor buzzer" },
      el("span", { class: "needle", style: `left:${prob * 100}%` }),
      el("span", { class: "thr", style: `left:${s.threshold * 100}%`, text: `▲ ambang ${Math.round(s.threshold * 100)}%` })),
    el("div", { class: "meter-labels" }, el("span", { text: "pengguna biasa" }), el("span", { text: "buzzer" })),
    el("div", { class: "confidence" }, "Keyakinan hasil: ", el("span", { class: "pill", text: r.confidence.level }),
      el("ul", {}, r.confidence.reasons.map((x) => el("li", { text: x })))),
    el("div", { class: "actions" },
      el("button", { class: "btn small", type: "button", onclick: () => copyLink(r) }, "Salin tautan"),
      el("button", { class: "btn small", type: "button", onclick: () => downloadJson(r) }, "Unduh JSON"),
      el("button", { class: "btn small", type: "button", onclick: () => window.print() }, "Cetak")));
}

function reasonsCard(r) {
  const flagged = r.indicators.filter((i) => i.status === "mencurigakan" || i.status === "waspada")
    .sort((a, b) => (a.status === b.status ? (b.z || 0) - (a.z || 0) : a.status === "mencurigakan" ? -1 : 1));
  return el("section", { class: "card" },
    el("h2", { text: "Sinyal yang paling menonjol" }),
    el("p", { class: "sub", text: "Dibandingkan dengan sebaran nilai pada akun pengguna biasa." }),
    flagged.length
      ? el("ul", { class: "reasons" }, flagged.slice(0, 6).map((i) => el("li", {}, el("span", { class: "ri" }, statusTag(i.status)),
        el("span", {}, el("b", { text: `${i.label}: ${i.value}. ` }), i.explanation))))
      : el("p", { class: "muted", text: "Tidak ada sinyal yang menonjol: semua indikator berada dalam rentang pengguna biasa." }));
}

function indicatorsCard(r) {
  const grid = el("div", { class: "ind-grid" });
  let mode = "all";
  const draw = () => {
    const order = { mencurigakan: 0, waspada: 1, normal: 2, na: 3 };
    const items = [...r.indicators].sort((a, b) => order[a.status] - order[b.status])
      .filter((i) => mode === "all" || i.status === "mencurigakan" || i.status === "waspada");
    grid.replaceChildren(...(items.length ? items.map((i) => el("div", { class: `ind ${i.status}` },
      el("div", { class: "ind-top" }, el("span", { class: "ind-label", text: i.label }), el("span", { class: "ind-val", text: i.value })),
      statusTag(i.status), el("div", { class: "ind-exp", text: i.explanation })))
      : [el("p", { class: "empty", text: "Tidak ada indikator yang menonjol." })]));
  };
  const seg = el("div", { class: "seg", role: "group", "aria-label": "Filter indikator" });
  [["all", "Semua"], ["flag", "Menonjol saja"]].forEach(([k, label]) => {
    const b = el("button", { type: "button", class: k === mode ? "on" : "", "aria-pressed": String(k === mode), text: label, onclick: () => {
      mode = k; seg.querySelectorAll("button").forEach((x) => { x.classList.toggle("on", x === b); x.setAttribute("aria-pressed", String(x === b)); }); draw();
    } });
    seg.append(b);
  });
  draw();
  return el("section", { class: "card" },
    el("div", { class: "ind-head" }, el("div", {}, el("h2", { text: "Indikator profil & kebiasaan" }),
      el("p", { class: "sub", text: "Waspada = lebih ekstrem dari 90% pengguna biasa; Mencurigakan = lebih ekstrem dari 97%." })), seg),
    grid);
}

function habitsCard(r) {
  const h = r.habits;
  if (!h || !h.n_posts) {
    return el("section", { class: "card" }, el("h2", { text: "Kebiasaan posting" }), el("p", { class: "empty", text: "Tidak ada posting yang bisa dianalisis." }));
  }
  const busiest = h.busiest_hours.map((x) => `${String(x).padStart(2, "0")}.00`).join(", ");
  const statsRow = el("div", { class: "stats" },
    stat("Rentang data", `${nf.format(h.span_days)} hari`), stat("Posting / hari", nf.format(h.posts_per_day)),
    stat("Porsi repost", pct(h.repost_ratio)), stat("Rata-rata like", h.avg_likes === null ? "–" : fmtC(h.avg_likes)));

  const hourChart = barChart({ values: h.hours, labels: h.hours.map((_, i) => String(i).padStart(2, "0")), labelEvery: 3,
    highlight: [], tipText: (i) => [el("b", { text: `${String(i).padStart(2, "0")}.00–${String(i).padStart(2, "0")}.59` }), el("br"), `${h.hours[i]} posting`] });
  const intervalChart = barChart({ values: h.intervals.map((x) => x.count), labels: h.intervals.map((x) => x.label.replace(" mnt", "m").replace(" jam", "j").replace(" hari", "h").replace("30 m–2j", "30m–2j")), labelEvery: 1, height: 190,
    tipText: (i) => [el("b", { text: h.intervals[i].label }), el("br"), `${h.intervals[i].count} jeda`] });
  const tl = h.timeline;
  const timelineChart = barChart({ values: tl.map((x) => x.count), labels: tl.map((x) => x.date.slice(5).split("-").reverse().join("/")),
    labelEvery: Math.max(1, Math.ceil(tl.length / (window.innerWidth > 820 ? 14 : 6))), height: 160, wide: true,
    tipText: (i) => [el("b", { text: fmtDate(tl[i].date + "T12:00:00", false) }), el("br"), `${tl[i].count} posting`] });

  return el("section", { class: "card" },
    el("h2", { text: "Kebiasaan posting" }),
    el("p", { class: "sub", text: `${fmt(h.n_posts)} posting, ${fmtDate(h.first_post, false)} – ${fmtDate(h.last_post, false)} (zona waktu ${r.timezone}).` }),
    statsRow,
    el("div", { class: "chart-grid", style: "margin-top:18px" },
      el("div", {}, el("h3", { class: "chart-title", text: "Jam aktif" }), hourChart,
        el("p", { class: "chart-note", text: `Paling aktif sekitar pukul ${busiest}.` }),
        tableView(["Jam", "Posting"], h.hours.map((v, i) => [`${String(i).padStart(2, "0")}.00`, v]))),
      el("div", {}, el("h3", { class: "chart-title", text: "Jeda antar posting" }), intervalChart,
        el("p", { class: "chart-note", text: "Buzzer cenderung bergerombol (banyak jeda sangat pendek) di jam tayang tertentu." }),
        tableView(["Jeda", "Jumlah"], h.intervals.map((x) => [x.label, x.count]))),
      el("div", { class: "wide" }, el("h3", { class: "chart-title", text: "Peta aktivitas: hari × jam" }), heatmap(h.weekday_hours), seqLegend()),
      el("div", { class: "wide" }, el("h3", { class: "chart-title", text: "Aktivitas harian" }), timelineChart,
        tableView(["Tanggal", "Posting"], tl.filter((x) => x.count).map((x) => [x.date, x.count]))),
      el("div", {}, el("h3", { class: "chart-title", text: "Hashtag terbanyak" }), hbars(h.top_hashtags, "tag", "count", "#")),
      el("div", {}, el("h3", { class: "chart-title", text: "Teks yang diulang" }),
        h.duplicates.length ? h.duplicates.map((d) => el("p", { class: "dup" }, el("b", { text: `${d.count}× ` }), d.text))
          : el("p", { class: "empty", text: "Tidak ada teks yang diposting berulang." }))));
}

function coordinationCard(r) {
  const c = r.coordination;
  if (!c || !c.available) return null;
  return el("section", { class: "card" },
    el("h2", { text: "Teks yang sama di akun lain" }),
    el("p", { class: "sub", text: c.note || "" }),
    c.matches && c.matches.length
      ? c.matches.map((m) => el("div", { class: "coord-item" },
        el("div", {}, el("b", { text: `${m.distinct_accounts} akun lain ` }), "memposting teks yang sama: ", el("i", { text: `"${m.text.slice(0, 160)}"` })),
        el("ul", {}, m.others.slice(0, 6).map((o) => el("li", {},
          safeUrl(o.url) ? el("a", { href: o.url, target: "_blank", rel: "noopener noreferrer", text: `@${o.username}` }) : `@${o.username}`,
          o.minutes_apart !== null ? ` (selisih ${fmt(o.minutes_apart)} menit)` : "")))))
      : el("p", { class: "muted", text: `Dari ${c.checked || 0} teks yang dicek, tidak ada yang sama persis di akun lain.` }));
}

function postsCard(r) {
  if (!r.recent_posts.length) return null;
  return el("section", { class: "card" },
    el("h2", { text: "Posting terbaru" }),
    el("div", { class: "posts" }, r.recent_posts.map((p) => {
      const link = safeUrl(p.url);
      return el("div", { class: "post" },
        el("div", { class: "post-meta" }, el("span", { text: fmtDate(p.created_at) }), p.is_repost ? el("span", { class: "tag-repost", text: "Repost" }) : null,
          link ? el("a", { href: link, target: "_blank", rel: "noopener noreferrer", text: "Buka" }) : null),
        el("div", { class: "post-text", text: p.text || "(tanpa teks)" }),
        el("div", { class: "post-stats" },
          p.likes !== null ? el("span", { text: `♥ ${fmtC(p.likes)}` }) : null,
          p.replies !== null ? el("span", { text: `💬 ${fmtC(p.replies)}` }) : null,
          p.reposts !== null ? el("span", { text: `↻ ${fmtC(p.reposts)}` }) : null,
          p.views !== null ? el("span", { text: `👁 ${fmtC(p.views)}` }) : null));
    })));
}

function sourceCard(r) {
  return el("section", { class: "card" },
    el("h2", { text: "Sumber data" }),
    el("ul", { class: "source-list" }, (r.attempts || []).map((a) => el("li", {},
      el("b", { text: a.source }), `: ${a.status === "ok" ? "berhasil" : a.status === "skipped" ? "dilewati" : "gagal"}, ${a.message}`))),
    r.notes && r.notes.length ? el("ul", { class: "notes" }, r.notes.map((n) => el("li", { text: n }))) : null,
    el("p", { class: "chart-note", text: `Diambil ${fmtDate(r.fetched_at)}.` }));
}

function renderResult(r) {
  state.lastResult = r;
  const box = $("#result");
  const parts = [el("div", { class: "top-grid" }, profileCard(r), scoreCard(r)),
    reasonsCard(r), indicatorsCard(r), habitsCard(r), coordinationCard(r), postsCard(r), sourceCard(r)];
  box.replaceChildren(...parts.filter(Boolean));
  box.hidden = false;
}

// ---------------------------------------------------------------- render: status/errors
function setStatus(kind, title, text, attempts) {
  const box = $("#status");
  if (!kind) return box.replaceChildren();
  if (kind === "loading") {
    return box.replaceChildren(el("div", { class: "loading" }, el("span", { class: "spinner" }), title));
  }
  box.replaceChildren(el("div", { class: `alert ${kind}` }, el("span", { class: "icon", "aria-hidden": "true", text: kind === "error" ? "!" : "i" }),
    el("div", {}, el("h3", { text: title }), el("p", { text }),
      attempts && attempts.length ? el("details", {}, el("summary", { text: "Detail sumber data" }),
        el("ul", {}, attempts.map((a) => el("li", { text: `${a.source}: ${a.status === "skipped" ? "dilewati" : a.status === "ok" ? "berhasil" : "gagal"}, ${a.message}` })))) : null)));
}

const ERROR_TITLES = {
  not_found: "Akun tidak ditemukan", private: "Akun privat", unsupported: "Akun tidak bisa dibaca sumber ini",
  not_configured: "Sumber data belum diatur", rate_limited: "Batas permintaan tercapai", auth: "API key bermasalah",
  invalid: "Input belum benar", upstream: "Gagal mengambil data", internal: "Kesalahan di server",
};

// ---------------------------------------------------------------- platform chips
function platformHint() {
  const hint = $("#platform-hint");
  const p = state.platforms.find((x) => x.id === state.selected);
  hint.classList.remove("warn");
  if (state.selected === "all") {
    const n = state.platforms.filter((x) => x.available && x.id !== "demo").length;
    hint.textContent = n ? `Akan dicek di ${n} platform yang sudah tersambung.` : "Belum ada platform yang tersambung. Isi API key dulu.";
    if (!n) hint.classList.add("warn");
  } else if (p && !p.available) {
    hint.textContent = `${p.label} belum tersambung (API key belum diisi). Pakai tab "Unggah data" atau akun demo.`;
    hint.classList.add("warn");
  } else if (p) {
    const src = p.sources.find((s) => s.configured);
    hint.textContent = p.id === "demo" ? "Akun contoh buatan untuk mencoba." : `Sumber: ${src.label}${src.official ? " (resmi)" : ""}.`;
  }
  $("#demo-row").hidden = state.selected !== "demo" && state.platforms.some((x) => x.available && x.id !== "demo");
  $("#q").placeholder = state.selected === "demo" ? "contoh: buzzer_kampanye" : "username atau tempel link profil";
}

function selectPlatform(id) {
  state.selected = id;
  document.querySelectorAll("#platform-chips .chip").forEach((c) => c.setAttribute("aria-checked", String(c.dataset.id === id)));
  platformHint();
}

function renderChips() {
  const box = $("#platform-chips");
  const chips = state.platforms.map((p) => el("button", { type: "button", class: "chip", role: "radio", "data-id": p.id, "aria-checked": "false",
    title: p.available ? "Tersambung" : "API key belum diisi", onclick: () => selectPlatform(p.id) },
    el("span", { class: "dot" + (p.available ? " on" : ""), "aria-hidden": "true" }), p.label));
  chips.splice(chips.length - 1, 0, el("button", { type: "button", class: "chip", role: "radio", "data-id": "all", "aria-checked": "false",
    onclick: () => selectPlatform("all") }, "Semua platform"));
  box.replaceChildren(...chips);
  $("#demo-chips").replaceChildren(...state.demo.map((d) => el("button", { type: "button", class: "chip", title: d.description,
    onclick: () => { selectPlatform("demo"); $("#q").value = d.username; run(); } }, d.username)));
}

// ---------------------------------------------------------------- API calls
const API_TIMEOUT_MS = 100000; // sedikit di atas batas analisis di server (90 detik)
async function api(url, opts = {}) {
  let res;
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), API_TIMEOUT_MS);
  try {
    res = await fetch(url, { ...opts, signal: ctrl.signal });
  } catch (e) {
    const message = e && e.name === "AbortError"
      ? "Server terlalu lama merespons. Coba lagi sebentar lagi."
      : "Tidak bisa menghubungi server. Periksa koneksi.";
    return { ok: false, data: { error: { kind: "upstream", message } } };
  } finally {
    clearTimeout(timer);
  }
  let data = null;
  try { data = await res.json(); } catch { data = { error: { kind: "upstream", message: `Respons server tidak valid (HTTP ${res.status}).` } }; }
  return { ok: res.ok, data };
}

function setBusy(form, busy) {
  const btn = form.querySelector("button[type=submit]");
  btn.disabled = busy;
  btn.classList.toggle("busy", busy);
}

const URL_RE = /(instagram|tiktok|x|twitter|youtube|youtu|threads)\.(com|net|be)/i;
function detectPlatform(text) {
  const m = text.match(URL_RE);
  if (!m) return null;
  const host = m[1].toLowerCase();
  return { instagram: "instagram", tiktok: "tiktok", x: "x", twitter: "x", youtube: "youtube", youtu: "youtube", threads: "threads" }[host];
}

async function analyzeOne(platform, q, refresh = false) {
  const params = new URLSearchParams({ platform, username: q, tz: $("#tz").value });
  if (refresh) params.set("refresh", "1");
  return api(`/api/analyze?${params}`);
}

async function run(refresh = false) {
  const form = $("#search-form");
  const q = $("#q").value.trim();
  if (!q) return $("#q").focus();
  const detected = detectPlatform(q);
  if (detected && state.selected !== detected) selectPlatform(detected);
  $("#result").hidden = true;
  $("#multi").hidden = true;
  setBusy(form, true);

  if (state.selected === "all") {
    await runAll(q, refresh);
  } else {
    setStatus("loading", "Mengambil data dan menganalisis kebiasaan akun …");
    const { ok, data } = await analyzeOne(state.selected, q, refresh);
    if (ok) {
      setStatus(null);
      renderResult(data);
      history.replaceState(null, "", `?p=${encodeURIComponent(state.selected)}&u=${encodeURIComponent(q)}`);
    } else {
      const e = data.error || {};
      setStatus("error", ERROR_TITLES[e.kind] || "Terjadi kesalahan", e.message || "Coba lagi.", data.attempts);
    }
  }
  setBusy(form, false);
}

async function runAll(q, refresh) {
  const targets = state.platforms.filter((p) => p.available && p.id !== "demo");
  if (!targets.length) {
    setStatus("error", "Belum ada platform yang tersambung", "Isi API key di file .env (lihat PANDUAN_API.md), atau coba akun demo.");
    return;
  }
  setStatus("loading", `Mengecek @${q} di ${targets.length} platform …`);
  const box = $("#multi");
  state.multi = {};
  const cards = {};
  box.replaceChildren(...targets.map((p) => {
    cards[p.id] = el("button", { type: "button", class: "multi-card", disabled: true },
      el("div", { class: "mc-top" }, el("span", { text: p.label })), el("div", { class: "mc-val", text: "…" }), el("div", { class: "mc-sub", text: "memeriksa" }));
    return cards[p.id];
  }));
  box.hidden = false;
  let shown = false;
  await Promise.all(targets.map(async (p) => {
    const { ok, data } = await analyzeOne(p.id, q, refresh);
    const card = cards[p.id];
    if (ok) {
      state.multi[p.id] = data;
      card.disabled = false;
      card.querySelector(".mc-val").textContent = `${scoreText(data.score.probability)}%`;
      card.querySelector(".mc-sub").textContent = data.score.label;
      card.onclick = () => { box.querySelectorAll(".multi-card").forEach((c) => c.classList.toggle("active", c === card)); renderResult(data); };
      if (!shown) { shown = true; card.classList.add("active"); setStatus(null); renderResult(data); }
    } else {
      card.querySelector(".mc-val").textContent = "–";
      card.querySelector(".mc-sub").textContent = data.error?.message || "gagal";
    }
  }));
  if (!shown) setStatus("info", "Akun tidak ditemukan di platform mana pun", "Periksa ejaan username, atau pilih satu platform untuk melihat detail kesalahannya.");
}

// ---------------------------------------------------------------- actions
function copyLink(r) {
  const url = `${location.origin}/?p=${encodeURIComponent(r.platform)}&u=${encodeURIComponent(r.profile.username)}`;
  navigator.clipboard?.writeText(url).then(() => setStatus("info", "Tautan disalin", url), () => setStatus("info", "Salin tautan ini", url));
}
function downloadJson(r) {
  const blob = new Blob([JSON.stringify(r, null, 2)], { type: "application/json" });
  const a = el("a", { href: URL.createObjectURL(blob), download: `cek-buzzer-${r.platform}-${r.profile.username}.json` });
  document.body.append(a); a.click(); a.remove();
}

// ---------------------------------------------------------------- upload
function csvTemplate(e) {
  e.preventDefault();
  const rows = [
    "created_at,text,is_repost,likes,replies,reposts",
    '2026-11-01 08:15,"Pagi ini macet parah di Sudirman",false,12,3,0',
    '2026-11-01 19:40,"Program ini terbukti membawa manfaat nyata #dukungprogram",false,40,1,9',
    '2026-11-02 07:05,"RT @berita: harga beras naik lagi",true,0,0,0',
  ].join("\n");
  const a = el("a", { href: URL.createObjectURL(new Blob([rows], { type: "text/csv" })), download: "contoh-posting.csv" });
  document.body.append(a); a.click(); a.remove();
}

async function submitUpload(e) {
  e.preventDefault();
  const form = e.currentTarget;
  const fd = new FormData(form);
  fd.set("tz", $("#tz").value);
  $("#result").hidden = true; $("#multi").hidden = true;
  setBusy(form, true);
  setStatus("loading", "Menganalisis file …");
  const { ok, data } = await api("/api/analyze-upload", { method: "POST", body: fd });
  setBusy(form, false);
  if (ok) { setStatus(null); renderResult(data); }
  else setStatus("error", ERROR_TITLES[data.error?.kind] || "Terjadi kesalahan", data.error?.message || "Coba lagi.");
}

// ---------------------------------------------------------------- init
function initTabs() {
  document.querySelectorAll(".tab").forEach((t) => t.addEventListener("click", () => {
    document.querySelectorAll(".tab").forEach((x) => { x.classList.toggle("active", x === t); x.setAttribute("aria-selected", String(x === t)); });
    document.querySelectorAll(".tab-panel").forEach((p) => { p.hidden = p.dataset.panel !== t.dataset.tab; });
  }));
}

async function init() {
  initTabs();
  $("#search-form").addEventListener("submit", (e) => { e.preventDefault(); run(); });
  $("#upload-form").addEventListener("submit", submitUpload);
  $("#csv-template").addEventListener("click", csvTemplate);
  $("#q").addEventListener("input", (e) => { const d = detectPlatform(e.target.value); if (d) selectPlatform(d); });

  const { ok, data } = await api("/api/platforms");
  if (!ok) return setStatus("error", "Server belum siap", data.error?.message || "Muat ulang halaman.");
  state.platforms = data.platforms;
  state.demo = data.demo_accounts;
  state.model = data.model;
  const tzSel = $("#tz");
  if (![...tzSel.options].some((o) => o.value === data.default_timezone)) tzSel.append(el("option", { value: data.default_timezone, text: data.default_timezone }));
  tzSel.value = data.default_timezone;
  renderChips();
  const firstReal = state.platforms.find((p) => p.available && p.id !== "demo");
  if (data.model.data_kind === "synthetic") {
    const b = $("#model-banner");
    b.textContent = "Catatan: model saat ini dilatih dengan data sintetis. Hasil untuk akun sungguhan masih perkiraan kasar sampai model dilatih dengan data berlabel asli.";
    b.hidden = false;
  }

  const params = new URLSearchParams(location.search);
  const p = params.get("p"), u = params.get("u");
  selectPlatform(p && (p === "all" || state.platforms.some((x) => x.id === p)) ? p : firstReal ? firstReal.id : "demo");
  if (u) { $("#q").value = u; run(); }
}

init();
