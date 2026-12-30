// The bulk files cover all videos. Only retention needs a per-video request.
const detailCache = new Map();
function detail(key) {
  if (!detailCache.has(key)) {
    const request = demo
      ? Promise.resolve(sampleDetail(key, data))
      : fetchReport(data.detailPath + key + ".json");
    detailCache.set(key, request);
    request.catch(() => {
      if (detailCache.get(key) === request) detailCache.delete(key);
    });
  }
  return detailCache.get(key);
}
function youtubeLink(id) {
  const link = element("a");
  link.href = "https://www.youtube.com/watch?v=" + encodeURIComponent(id);
  link.target = "_blank";
  link.rel = "noopener noreferrer";
  return link;
}

$("compare").onclick = () => {
  fields = fields === overview ? comparison : overview;
  showColumns();
};

async function showColumns() {
  const comparing = fields === comparison;
  $("compare").setAttribute("aria-pressed", comparing);
  if (!Object.hasOwn(fields, sort)) {
    sort = "views";
    direction = -1;
    pageIndex = 0;
  }
  drawColumns();
  drawRows();
  const status = $("comparisonStatus");
  status.hidden = !comparing;
  if (!comparing) return;
  const report = data;
  status.textContent = "Loading traffic sources and end screens…";
  const [sources, screens] = await Promise.allSettled([detail("sources"), detail("screens")]);
  if (data !== report || fields !== comparison) return;
  for (const item of data.items) {
    const source = sources.value?.[item.id];
    item.searchCtr = source?.[5]?.ctr;
    item.browseCtr = source?.[3]?.ctr;
    item.suggestedCtr = source?.[7]?.ctr;
    item.endCtr = screens.value?.[item.id]?.all?.ctr;
  }
  const errors = [sources, screens].filter((r) => r.status === "rejected").map((r) => r.reason.message);
  status.textContent = errors.length
    ? errors.join(" ")
    : "Browse includes Home and other feeds. End CTR covers all end screen elements. Select a title for details.";
  drawRows();
}

const sourceNames = {
  0: "Direct or unknown",
  1: "Advertising",
  3: "Browse features",
  4: "Channel pages",
  5: "YouTube search",
  7: "Suggested videos",
  8: "Other YouTube features",
  9: "External",
  11: "Cards and annotations",
  14: "Playlists",
  17: "Notifications",
  18: "Playlist pages",
  20: "End screens",
  23: "Stories",
  24: "Shorts feed",
  25: "Product pages",
  26: "Hashtags",
  27: "Sound pages",
  28: "Live redirects",
  29: "Podcasts",
  30: "Remixes",
  31: "Vertical live feed",
  32: "Related Shorts links",
  34: "Watch With",
};
const elementNames = {
  all: "All elements",
  501: "Video",
  502: "Playlist",
  503: "Website",
  504: "Channel",
  505: "Subscribe",
  506: "Associated",
  507: "Crowdfunding",
  508: "Merchandise",
  509: "Recent upload",
  510: "Best for viewer",
};

function showRates(host, rates, screens) {
  const entries = Object.entries(rates || {}).filter(
    ([key]) => key !== "what-to-watch" && key !== "all",
  );
  if (!entries.length) {
    host.append(element("p", "No reported impressions for this video."));
    return;
  }
  entries.sort((a, b) => b[1].impressions - a[1].impressions);
  const max = Math.max(...Object.values(rates).map((row) => row.ctr), 1);
  function rateLine(name, row, subset = false) {
    const line = element("div", null, subset ? "rate subset" : "rate");
    const counts =
      (screens ? format("views", row.clicks) + " / " : "") + format("views", row.impressions);
    const bar = element("i");
    bar.style.setProperty("--amount", (100 * row.ctr) / max + "%");
    line.append(
      element("span", name),
      element("small", counts),
      element("b", format("ctr", row.ctr)),
      bar,
    );
    host.append(line);
  }
  host.append(
    element("p", screens ? "Clicks / element impressions" : "Impressions and click-through rate"),
  );
  if (screens) rateLine(elementNames.all, rates.all);
  for (const [key, row] of entries) {
    rateLine((screens ? elementNames : sourceNames)[key] || "Type " + key, row);
    if (key === "3" && rates["what-to-watch"]) rateLine("What to watch", rates["what-to-watch"], true);
  }
  if (!screens && rates[3])
    host.append(element("p", "Browse includes Home, subscriptions and other feeds."));
}

function showNext(host, views) {
  const rows = Object.entries(views || {}).sort((a, b) => b[1] - a[1]);
  if (!rows.length) {
    host.append(element("p", "No attributed follow-on views on this channel."));
    return;
  }
  host.append(
    element(
      "p",
      "Views on this channel attributed to this video’s end screen. A viewer can generate multiple views.",
    ),
  );
  for (const [id, count] of rows) {
    const row = element("div", null, "destination");
    const target = data.items.find((item) => item.id === id);
    const name = demo ? element("span") : youtubeLink(id);
    name.textContent = target?.title || id;
    row.append(name, element("b", format("views", count) + (count === 1 ? " view" : " views")));
    host.append(row);
  }
}

function showRetention(host, points) {
  if (!points.length) {
    host.append(element("p", "YouTube returned no retention data for this video and period."));
    return;
  }
  const plot = element("div", null, "retPlot");
  const frame = element("div", null, "retFrame");
  const labels = element("div", null, "retLabels");
  for (const y of ["1.0", "0.5", "0.0"]) labels.append(element("span", y));
  const axis = element("div", null, "retAxis");
  for (const x of ["0%", "25%", "50%", "75%", "100%"]) axis.append(element("span", x));
  frame.append(labels, plot, axis);
  const line = svg(
    "svg",
    { viewBox: "0 0 1000 100", preserveAspectRatio: "none", "aria-hidden": true },
    plot,
  );
  const path = points.map(([x, y], i) => (i ? "L" : "M") + 1000 * x + " " + 100 * (1 - y)).join(" ");
  svg(
    "path",
    {
      d: path,
      stroke: "var(--blue)",
      "stroke-width": 2.5,
      "vector-effect": "non-scaling-stroke",
      fill: "none",
    },
    line,
  );
  const cursor = element("i");
  plot.append(cursor);
  const readout = element("div", null, "readout");
  plot.tabIndex = 0;
  plot.setAttribute("role", "slider");
  plot.setAttribute("aria-label", "Video progress. Use the arrow keys to inspect relative retention.");
  plot.setAttribute("aria-valuemin", 0);
  plot.setAttribute("aria-valuemax", points.length - 1);
  let index;
  function select(i) {
    index = Math.max(0, Math.min(points.length - 1, i));
    const [x, y] = points[index];
    cursor.style.left = 100 * x + "%";
    cursor.style.setProperty("--height", 100 * (1 - y) + "%");
    const position = Number((100 * x).toFixed(2)) + "% of video";
    const text =
      y.toFixed(2) + (y === 0.5 ? " · At median" : y > 0.5 ? " · Above median" : " · Below median");
    readout.replaceChildren(element("span", position), element("b", text));
    plot.setAttribute("aria-valuenow", index);
    plot.setAttribute("aria-valuetext", position + ", " + text);
  }
  function nearest(x) {
    select(
      points.reduce((best, p, i) => (Math.abs(p[0] - x) < Math.abs(points[best][0] - x) ? i : best), 0),
    );
  }
  plot.onpointermove = plot.onpointerdown = (event) => {
    const box = plot.getBoundingClientRect();
    nearest((event.clientX - box.left) / box.width);
  };
  plot.onkeydown = (e) => {
    const to = {
      ArrowLeft: index - 1,
      ArrowRight: index + 1,
      ArrowUp: index + 1,
      ArrowDown: index - 1,
      Home: 0,
      End: points.length - 1,
    };
    if (Object.hasOwn(to, e.key)) {
      e.preventDefault();
      select(to[e.key]);
    }
  };
  host.append(frame, readout);
  nearest(0.5);
}

let activeVideo;
$("dismiss").onclick = () => $("video").close();
$("video").onclose = () => {
  activeVideo = null;
};
function openVideo(item) {
  activeVideo = item;
  $("videoMeta").textContent =
    (demo ? "Demo · " : "") +
    types.get(item.kind).name +
    " · " +
    $("topPeriod").textContent +
    " · " +
    $("dates").textContent;
  $("videoTitle").textContent = item.title;
  $("growth").replaceChildren();
  for (const [key, label] of [
    ["views", "Views"],
    ["gained", "Subscribers gained"],
    ["perK", "Subs / 1K views"],
    ["ctr", "Thumbnail CTR"],
  ]) {
    const cell = element("div");
    cell.append(element("span", label), element("strong", format(key, item[key])));
    $("growth").append(cell);
  }
  async function section(id, draw) {
    const host = $(id);
    host.textContent = "Loading…";
    const retention = id === "retention";
    try {
      const payload = await detail(retention ? "retention-" + data.items.indexOf(item) : id);
      if (activeVideo !== item) return;
      host.replaceChildren();
      draw(host, retention ? payload : payload[item.id]);
    } catch (error) {
      if (activeVideo === item) host.textContent = error.message;
    }
  }
  section("retention", showRetention);
  section("sources", (host, rows) => showRates(host, rows, false));
  section("screens", (host, rows) => showRates(host, rows, true));
  section("destinations", showNext);
  $("video").showModal();
  $("video").scrollTop = 0;
}
