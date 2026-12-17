const $ = (id) => document.getElementById(id);
const demo = typeof sampleReport === "function";
const dayMS = 86400000;
const periodButtons = document.querySelectorAll("button[data-period]");
let period = String(config.days);
let customRange = config.start ? { start: config.start, end: config.end } : null;
function dayCount(start, end) {
  return (Date.parse(end) - Date.parse(start)) / dayMS + 1;
}
function duration(n) {
  return n === 1 ? "1 day" : n + " days";
}
const overview = {
  title: "Title · details",
  views: "Views",
  engaged: "Engaged views",
  hours: "Watch hours",
  ctr: "CTR",
  newCtr: "New CTR",
  perK: "Subs / 1K",
};
const comparison = {
  title: "Title · details",
  views: "Views",
  searchCtr: "Search CTR",
  browseCtr: "Browse CTR",
  suggestedCtr: "Suggested CTR",
  endCtr: "End CTR",
  perK: "Subs / 1K",
};
let fields = overview;
const colors = [
  "var(--accent)",
  "var(--blue)",
  "var(--red)",
  "var(--purple)",
  "var(--green)",
  "var(--muted)",
];
const selected = new Set(["views", "engaged"]);
const perPage = 10;
let data,
  days,
  dates,
  types,
  chart,
  currentType = "",
  sort = "views",
  direction = -1,
  pageIndex = 0;

function element(tag, text, cls) {
  const el = document.createElement(tag);
  if (text != null) el.textContent = text;
  if (cls) el.className = cls;
  return el;
}
function svg(tag, attrs, parent) {
  const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  parent.append(el);
  return el;
}
function icon(name, parent) {
  const image = svg("svg", { "aria-hidden": true }, parent);
  svg("use", { href: "#" + name }, image);
}
function format(key, value) {
  if (value == null) return "—";
  if (key === "ctr" || key.endsWith("Ctr")) return value.toFixed(2) + "%";
  const places = key === "hours" || key === "perK" ? 2 : 0;
  return value.toLocaleString("en-US", {
    minimumFractionDigits: places,
    maximumFractionDigits: places,
  });
}
function shortNumber(n) {
  return n.toLocaleString("en-US", { notation: "compact", maximumFractionDigits: 1 });
}
function dateLabel(date, year = false) {
  return new Date(date).toLocaleDateString("en-US", {
    timeZone: "UTC",
    month: "short",
    day: "numeric",
    year: year ? "numeric" : undefined,
  });
}
function bindChoice(setting, attribute) {
  const root = document.documentElement.dataset;
  const buttons = [...document.querySelectorAll(`button[data-${attribute}]`)];
  const key = "castlestudio." + setting;
  function select(value) {
    root[setting] = value;
    for (const button of buttons) {
      button.setAttribute("aria-pressed", button.dataset[attribute] === value);
    }
  }

  let initial = root[setting];
  try {
    const saved = localStorage.getItem(key);
    if (buttons.some((button) => button.dataset[attribute] === saved)) initial = saved;
  } catch {
    // The offline demo also works without browser storage.
  }
  select(initial);
  for (const button of buttons) {
    button.onclick = () => {
      select(button.dataset[attribute]);
      try {
        localStorage.setItem(key, root[setting]);
      } catch {
        // Keep the choice for this page only.
      }
    };
  }
}
bindChoice("skin", "theme");
bindChoice("mode", "mode");

// Missing days split a line into segments. They are never plotted as zero.
function dayPosition(index) {
  return days === 1 ? 0.5 : index / (days - 1);
}
function series(key, max, width, height, left = 0, top = 0) {
  const segments = [];
  let points = [];
  for (const [i, date] of dates.entries()) {
    const value = data.daily[date]?.[key];
    if (value == null) {
      points = [];
      continue;
    }
    if (!points.length) segments.push(points);
    points.push([left + dayPosition(i) * width, top + height * (1 - value / max)]);
  }
  return segments;
}
function line(plot, segments, color, base, fill, weight) {
  for (const points of segments) {
    const [x, y] = points[0];
    const end = points.at(-1)[0];
    if (points.length === 1) {
      svg("circle", { cx: x, cy: y, r: 3, fill: color }, plot);
      continue;
    }
    const path = "M" + points.map((p) => p.join(",")).join(" L");
    if (fill) svg("path", { d: `${path} L${end} ${base} H${x} Z`, fill }, plot);
    svg(
      "path",
      {
        d: path,
        stroke: color,
        fill: "none",
        "stroke-width": weight,
        "stroke-linecap": "round",
        "stroke-linejoin": "round",
      },
      plot,
    );
  }
}
function drawCards() {
  const metrics = $("metrics");
  metrics.replaceChildren();
  const specs = [
    ["views", "eye", 0],
    ["engaged", "play", 1],
    ["hours", "clock", 3],
    ["ctr", "click", 2],
  ];
  for (const [key, symbol, color] of specs) {
    const card = element("div", null, "panel stat");
    card.style.setProperty("--series", colors[color]);
    const crown = svg("svg", { class: "crown", "aria-hidden": true }, card);
    svg("use", { href: "#tower-crown" }, crown);
    const head = element("div", null, "label");
    icon(symbol, head);
    head.append(key === "ctr" ? "Thumbnail CTR" : overview[key]);
    const amount = element("strong", format(key, data.total[key]));
    const detail = element("div", null, "change");
    card.append(head, amount, detail);
    if (key === "ctr") {
      detail.append("New viewers ", element("b", format("newCtr", data.total.newCtr)));
    } else {
      const prior = data.previous?.[key];
      if (prior > 0) {
        const pct = (100 * (data.total[key] - prior)) / prior;
        detail.append(
          element(
            "b",
            (pct > 0 ? "↑ " : pct < 0 ? "↓ " : "") + Math.abs(pct).toFixed(1) + "%",
            pct < 0 ? "negative" : "",
          ),
          `vs prior ${duration(days)}`,
        );
      } else {
        detail.textContent = period === "lifetime" ? "Since channel creation" : "No prior comparison";
      }
      if (amount.textContent.length <= 8) {
        const spark = svg("svg", { viewBox: "0 0 94 44", class: "spark", "aria-hidden": true }, card);
        const max = Math.max(1, ...Object.values(data.daily).map((row) => row[key]));
        line(
          spark,
          series(key, max, 90, 34, 2, 4),
          "currentColor",
          40,
          "color-mix(in srgb, currentColor 9%, transparent)",
          1.7,
        );
      }
    }
    metrics.append(card);
  }
}
function drawTrend() {
  if (!data || $("report").hidden) return;
  const plot = $("plot");
  const w = plot.clientWidth,
    h = plot.clientHeight,
    left = 43,
    top = 10,
    width = w - left - 12,
    height = h - top - 29;
  if (width <= 0) return;
  plot.replaceChildren();
  hidePoint();
  const values = Object.values(data.daily).flatMap((row) => [...selected].map((key) => row[key]));
  if (!values.length) {
    svg("text", { x: w / 2, y: h / 2, "text-anchor": "middle" }, plot).textContent =
      "Daily data unavailable";
    chart = null;
    return;
  }
  const rough = Math.max(1, Math.max(...values) / 4);
  const unit = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]
    .map((n) => n * unit)
    .find((n) => n >= rough && Number.isInteger(n));
  const max = 4 * step;
  for (let i = 0; i <= 4; i++) {
    const y = top + height * (1 - i / 4);
    svg(
      "line",
      {
        x1: left,
        y1: y,
        x2: left + width,
        y2: y,
        stroke: "var(--frame)",
        "stroke-dasharray": i ? "3 5" : "none",
      },
      plot,
    );
    svg("text", { x: left - 10, y: y + 4, "text-anchor": "end" }, plot).textContent = shortNumber(
      step * i,
    );
  }
  const longRange = days > 365;
  const ticks = Math.min(days - 1, Math.max(1, Math.floor(width / (longRange ? 105 : 85))), 6);
  for (let i = 0; i <= ticks; i++) {
    const index = ticks ? Math.round((i * (days - 1)) / ticks) : 0;
    const x = left + width * dayPosition(index);
    const last = ticks > 0 && i === ticks;
    svg(
      "text",
      { x: last ? w : x, y: h - 3, "text-anchor": last ? "end" : "middle" },
      plot,
    ).textContent = longRange
      ? new Date(dates[index]).toLocaleDateString("en-US", {
          month: "short",
          year: "numeric",
          timeZone: "UTC",
        })
      : dateLabel(dates[index]);
  }
  const defs = svg("defs", {}, plot);
  for (const key of ["views", "engaged"]) {
    if (!selected.has(key)) continue;
    const c = colors[key === "views" ? 0 : 1];
    const gradient = svg("linearGradient", { id: key + "Fill", x1: 0, x2: 0, y1: 0, y2: 1 }, defs);
    svg("stop", { offset: "0%", "stop-color": c, "stop-opacity": 0.25 }, gradient);
    svg("stop", { offset: "100%", "stop-color": c, "stop-opacity": 0.01 }, gradient);
    line(plot, series(key, max, width, height, left, top), c, top + height, `url(#${key}Fill)`, 2.5);
    const last = data.daily[dates.at(-1)]?.[key];
    if (last != null)
      svg(
        "circle",
        {
          cx: left + width * dayPosition(days - 1),
          cy: top + height * (1 - last / max),
          fill: c,
          r: 3.7,
          stroke: "var(--panel)",
          "stroke-width": 1.5,
        },
        plot,
      );
  }
  chart = { left, width, index: days - 1 };
}
function showPoint(index) {
  if (!chart) return;
  const i = (chart.index = Math.min(days - 1, Math.max(0, index)));
  const x = chart.left + chart.width * dayPosition(i);
  const row = data.daily[dates[i]];
  const tip = $("tip");
  tip.textContent =
    dateLabel(dates[i], true) +
    "\n" +
    ["views", "engaged", "hours"].map((k) => overview[k] + "  " + format(k, row?.[k])).join("\n");
  $("point").hidden = tip.hidden = false;
  $("point").style.left = x + "px";
  tip.style.left =
    Math.max(
      0,
      x + tip.offsetWidth + 15 > chart.width + chart.left ? x - tip.offsetWidth - 10 : x + 10,
    ) + "px";
}
function hidePoint() {
  $("point").hidden = $("tip").hidden = true;
}
$("trend").onpointermove = (event) => {
  if (chart)
    showPoint(
      Math.round(
        ((event.clientX - $("trend").getBoundingClientRect().left - chart.left) * (days - 1)) /
          chart.width,
      ),
    );
};
$("trend").onpointerleave = hidePoint;
$("trend").onfocus = () => showPoint(days - 1);
$("trend").onblur = hidePoint;
$("trend").onkeydown = (event) => {
  if (event.key === "Escape") hidePoint();
  if (chart && ["ArrowRight", "ArrowLeft"].includes(event.key)) {
    event.preventDefault();
    showPoint(chart.index + (event.key === "ArrowRight" ? 1 : -1));
  }
};
new ResizeObserver(drawTrend).observe($("trend"));
for (const button of document.querySelectorAll("[data-series]")) {
  button.onclick = () => {
    const k = button.dataset.series;
    if (selected.has(k)) {
      if (selected.size === 1) selected.add(k === "views" ? "engaged" : "views");
      selected.delete(k);
    } else selected.add(k);
    for (const b of document.querySelectorAll("[data-series]"))
      b.setAttribute("aria-pressed", selected.has(b.dataset.series));
    drawTrend();
  };
}

function drawFormats() {
  const entries = [...types.values()].filter((f) => f.total);
  const sum = entries.reduce((acc, f) => acc + f.total.views, 0);
  const segments = [];
  let position = 0;
  $("formats").replaceChildren();
  for (const f of entries) {
    const fraction = sum ? (f.total.views / sum) * 100 : 0;
    const end = position + fraction;
    if (fraction > 0) {
      const gap = Math.min(0.38, fraction * 0.1);
      segments.push(`${f.color} ${position}% ${end - gap}%`, `var(--panel) ${end - gap}% ${end}%`);
    }
    position = end;
    const row = element("div", null, "fmt");
    row.style.setProperty("--series", f.color);
    row.append(
      element("i"),
      element("span", f.name),
      element("b", format("views", f.total.views)),
      element("small", sum ? fraction.toFixed(1) + "%" : "—"),
    );
    $("formats").append(row);
  }
  if (!entries.length) $("formats").textContent = "Breakdown unavailable";
  $("donut").style.background = sum ? `conic-gradient(${segments.join(",")})` : "var(--line)";
  $("sum").textContent = entries.length ? shortNumber(sum) : "—";
  $("donut").title = "Sum of views reported by format. This can differ from the channel total.";
}

function tabs() {
  $("tabs").replaceChildren();
  for (const f of [{ key: "", name: "All" }, ...types.values()]) {
    const button = element("button", f.name);
    button.setAttribute("aria-pressed", currentType === f.key);
    button.onclick = () => {
      currentType = f.key;
      for (const b of $("tabs").children) b.setAttribute("aria-pressed", b === button);
      pageIndex = 0;
      drawRows();
    };
    $("tabs").append(button);
  }
}
function drawColumns() {
  $("columns").replaceChildren();
  for (const [key, name] of Object.entries(fields)) {
    const header = element("th");
    header.scope = "col";
    header.dataset.sort = key;
    const button = element("button", name);
    button.onclick = () => {
      direction = sort === key ? -direction : key === "title" ? 1 : -1;
      sort = key;
      pageIndex = 0;
      drawRows();
    };
    if (key === "perK") button.title = "Subscribers gained per 1,000 views";
    if (key === "endCtr") button.title = "Clicks per 100 end screen element impressions";
    if (key === "browseCtr") button.title = "Includes multiple feeds such as Home and Subscriptions";
    header.append(button);
    $("columns").append(header);
  }
}
function drawRows() {
  const q = $("searchTitles").value.trim().toLowerCase();
  const matching = data.items.filter(
    (row) => (!currentType || row.kind === currentType) && row.title.toLowerCase().includes(q),
  );
  matching.sort((a, b) => {
    const x = a[sort],
      y = b[sort];
    if (x == null || y == null) return Number(x == null) - Number(y == null);
    return direction * (sort === "title" ? x.localeCompare(y) : x - y);
  });
  for (const th of $("columns").children) {
    const key = th.dataset.sort,
      active = key === sort;
    th.setAttribute("aria-sort", active ? (direction === 1 ? "ascending" : "descending") : "none");
    th.firstChild.textContent = fields[key] + (active ? (direction === 1 ? " ↑" : " ↓") : "");
  }
  const first = pageIndex * perPage;
  const rows = matching.slice(first, first + perPage);
  const metrics = Object.keys(fields).slice(1);
  const group = currentType ? types.get(currentType) : { name: "Channel", total: data.total };
  $("subtotal").replaceChildren();
  if (group?.total && !q && fields === overview) {
    const row = element("tr");
    row.append(element("td", group.name + " total"));
    for (const k of metrics) row.append(element("td", format(k, group.total[k])));
    $("subtotal").append(row);
  }
  $("results").replaceChildren();
  for (const item of rows) {
    const tr = element("tr");
    const td = element("td");
    const title = element("div");
    const type = types.get(item.kind);
    const badge = element("em");
    badge.style.setProperty("--series", type.color);
    badge.title = type.name;
    badge.setAttribute("aria-label", type.name);
    icon({ SHORTS: "short", POSTS: "post", VIDEO_ON_DEMAND: "film" }[item.kind] || "play", badge);
    title.append(badge);
    const label = element("span", item.title);
    if (item.kind === "POSTS") title.append(label);
    else {
      const button = element("button", null, "videoTitle");
      button.append(label);
      button.title = "View video details";
      button.setAttribute("aria-haspopup", "dialog");
      button.onclick = () => openVideo(item);
      title.append(button);
      if (!demo && item.id) {
        const link = youtubeLink(item.id);
        link.setAttribute("aria-label", "Watch " + item.title + " on YouTube");
        icon("link", link);
        title.append(link);
      }
    }
    td.append(title);
    tr.append(td);
    for (const k of metrics) tr.append(element("td", format(k, item[k])));
    $("results").append(tr);
  }
  if (!rows.length) {
    const td = element(
      "td",
      q ? "No titles match your search." : "No items for this selection.",
      "empty",
    );
    td.colSpan = metrics.length + 1;
    const row = element("tr");
    row.append(td);
    $("results").append(row);
  }
  $("count").textContent = matching.length
    ? `${first + 1}–${first + rows.length} of ${matching.length}`
    : "0 items";
  $("prev").disabled = !pageIndex;
  $("next").disabled = first + perPage >= matching.length;
}
$("prev").onclick = () => {
  pageIndex--;
  drawRows();
};
$("next").onclick = () => {
  pageIndex++;
  drawRows();
};
$("searchTitles").oninput = () => {
  pageIndex = 0;
  drawRows();
};

function display(report) {
  data = report;
  days = dayCount(data.start, data.end);
  dates = Array.from({ length: days }, (_, i) =>
    new Date(Date.parse(data.start) + dayMS * i).toISOString().slice(0, 10),
  );
  const keys = ["VIDEO_ON_DEMAND", "SHORTS", "POSTS", "LIVE_STREAM", "STORY", "UNSPECIFIED"];
  const order = (k) => (keys.includes(k) ? keys.indexOf(k) : keys.length);
  types = new Map(
    data.formats
      .sort((a, b) => order(a.key) - order(b.key))
      .map((f) => [f.key, { ...f, color: colors[order(f.key) % colors.length] }]),
  );
  if (!types.has(currentType)) currentType = "";
  pageIndex = 0;
  $("topPeriod").textContent =
    period === "lifetime"
      ? "Lifetime"
      : period === "custom"
        ? "Custom · " + duration(days)
        : "Last " + duration(days);
  $("dates").textContent =
    days === 1
      ? dateLabel(data.start, true)
      : dateLabel(data.start, data.start.slice(0, 4) !== data.end.slice(0, 4)) +
        " – " +
        dateLabel(data.end, true);
  $("channel").textContent = data.channel;
  $("demo").hidden = !demo && !data.localThrough;
  if (data.localThrough) {
    $("demo").textContent = "Local";
    $("demo").title = "Synced through " + data.localThrough + ". Run castlestudio sync to update.";
    $("refresh").title = "Reload local history";
  }
  $("status").hidden = true;
  $("report").hidden = false;
  $("notes").textContent = [...data.warnings, data.ctrMessage].filter(Boolean).join("\n");
  $("notes").hidden = !$("notes").textContent;
  $("footer").textContent = demo
    ? "Fictional data for exploring CastleStudio."
    : "Dates use Pacific time. A dash means no value is available. " +
      (config.locked
        ? "New CTR comes from your Studio CSV."
        : "New CTR requires a filtered Studio export via --new-viewers-csv.");
  drawCards();
  drawTrend();
  drawFormats();
  tabs();
  detailCache.clear();
  showColumns();
}
async function fetchReport(path) {
  const res = await fetch(path, { headers: { "X-CastleStudio": "dashboard" } });
  const result = await res.json();
  if (!res.ok) throw new Error(result.error || "Report unavailable. Refresh the dashboard.");
  return result;
}
async function load() {
  $("refresh").disabled = true;
  $("dates").textContent = "";
  for (const button of periodButtons) {
    button.setAttribute("aria-pressed", button.dataset.period === period);
    button.disabled = true;
  }
  $("report").hidden = true;
  $("status").hidden = false;
  $("status").textContent = "Loading analytics and daily Reach reports…";
  try {
    const range = period === "custom" ? customRange : null;
    if (demo) display(sampleReport(period, range));
    else {
      const query = range ? "?" + new URLSearchParams(range) : "";
      display(await fetchReport(period + ".json" + query));
    }
  } catch (error) {
    $("status").hidden = false;
    $("report").hidden = true;
    $("dates").textContent = "";
    $("status").textContent =
      error instanceof TypeError
        ? "Cannot load the report. Check that the dashboard is still running in your terminal."
        : error.message;
    const retry = element("button", "Try again");
    retry.onclick = load;
    $("status").append(retry);
  } finally {
    for (const button of periodButtons) button.disabled = config.locked;
    $("refresh").disabled = false;
  }
}
const startInput = $("rangeStart");
const endInput = $("rangeEnd");
function validateRange() {
  const count = dayCount(startInput.value, endInput.value);
  endInput.setCustomValidity(count < 1 ? "Choose an end date on or after the start date." : "");
  $("rangeCount").textContent =
    startInput.validity.valid && endInput.validity.valid ? duration(count) : "";
}
function chooseRange() {
  const current = customRange || data;
  for (const input of [startInput, endInput]) {
    input.max = demo ? demoEnd : config.maxDate;
    if (demo) input.min = demoStart;
  }
  startInput.value = current?.start || "";
  endInput.value = current?.end || "";
  validateRange();
  $("customRange").showModal();
}
$("rangeForm").oninput = validateRange;
$("cancelRange").onclick = () => $("customRange").close();
$("rangeForm").onsubmit = (event) => {
  event.preventDefault();
  const start = startInput.value;
  const end = endInput.value;
  $("customRange").close();
  if (
    period === "custom" &&
    !$("report").hidden &&
    start === customRange.start &&
    end === customRange.end
  )
    return;
  customRange = { start, end };
  period = "custom";
  load();
};
for (const button of periodButtons) {
  button.onclick = () => {
    if (button.dataset.period === "custom") return chooseRange();
    if (period === button.dataset.period) return;
    period = button.dataset.period;
    load();
  };
}
$("refresh").onclick = load;
$("refresh").hidden = demo;
$("demo").hidden = !demo;
