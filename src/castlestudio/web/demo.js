// Fictional data only. This file is omitted from the live dashboard.
function sampleReport(days) {
  const end = Date.UTC(2026, 11, 14);
  const iso = (i) => new Date(end - (days - i - 1) * 86400000).toISOString().slice(0, 10);
  const names = { VIDEO_ON_DEMAND: "Videos", SHORTS: "Shorts", POSTS: "Posts" };
  const pattern = [
    835, 1098, 976, 1160, 1490, 1120, 867, 917, 1310, 1480, 1360, 1694, 1450, 1144, 939, 1250, 1620,
    1325, 1476, 1980, 2695, 2223, 1568, 1213, 1480, 1899, 1714, 2080,
  ];
  const daily = {};
  const total = { views: 0, engaged: 0, hours: 0, ctr: 5.84, newCtr: 4.26 };
  for (let i = 0; i < days; i++) {
    const n = 90 - days + i;
    const views =
      n >= 62
        ? pattern[n - 62]
        : Math.round(810 + 245 * Math.sin(n * 0.8) + 146 * Math.sin(n * 0.34) + n * 5);
    const engaged = Math.round(views * (0.53 + 0.096 * Math.sin(n * 0.844)));
    const hours = Math.round(engaged * (0.08 + 0.024 * Math.cos(n * 0.74)) * 60) / 60;
    const day = (daily[iso(i)] = { views, engaged, hours });
    for (const key of Object.keys(day)) total[key] += day[key];
  }
  const previous = {
    views: Math.round(total.views / 1.184),
    engaged: Math.round(total.engaged / 1.127),
    hours: total.hours / 1.216,
  };
  const items = [];
  const formats = [];
  function group(key, views, engaged, hours, ctr, titles, weights) {
    formats.push({ key, name: names[key], total: { views, engaged, hours, ctr } });
    let offset = 0;
    for (const [i, title] of titles.entries()) {
      const part = (value) =>
        Math.round((value * (offset + weights[i])) / 100) - Math.round((value * offset) / 100);
      const rate = ctr == null ? null : ctr + 1.2 - 0.55 * i;
      items.push({
        kind: key,
        id: null,
        title,
        views: part(views),
        engaged: part(engaged),
        hours: part(hours * 60) / 60,
        ctr: rate,
        newCtr: rate == null ? null : rate * 0.73,
      });
      offset += weights[i];
    }
  }
  const v = Math.round(total.views * 0.634),
    s = Math.round(total.views * 0.322);
  const e = Math.round(total.engaged * 0.721),
    t = Math.round(total.engaged * 0.265);
  group(
    "VIDEO_ON_DEMAND",
    v,
    e,
    total.hours * 0.962,
    6.17,
    [
      "Building the Northern Keep · A full castle tour",
      "A working drawbridge in 500 bricks",
      "Inside the medieval market square",
      "How I built the curtain wall",
      "A forest path to the old gate",
      "The great hall, one arch at a time",
      "Designing the west tower",
      "A tiny blacksmith’s workshop",
    ],
    [40, 21, 14, 9, 7, 5, 3, 1],
  );
  group(
    "SHORTS",
    s,
    t,
    total.hours * 0.035,
    4.24,
    [
      "A secret passage under the gatehouse",
      "The smallest room in the fortress",
      "Three ways to build a stone arch",
      "Building a tiny oak tree",
      "The drawbridge in motion",
    ],
    [49, 23, 15, 8, 5],
  );
  group(
    "POSTS",
    total.views - v - s,
    total.engaged - e - t,
    total.hours * 0.003,
    null,
    ["Which roof should I build next?", "A new tower for the inner courtyard"],
    [61, 39],
  );
  return {
    channel: "Brick Citadel",
    start: iso(0),
    end: iso(days - 1),
    total,
    previous,
    daily,
    formats,
    items,
    warnings: [],
  };
}
