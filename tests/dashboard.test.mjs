// Optional dashboard test (needs Node + `npm i jsdom`). Mocks Firebase and drives dashboard/index.html.
// Run:  node tests/dashboard.test.mjs
import fs from "fs";
import path from "path";
import { fileURLToPath } from "url";
import { createRequire } from "module";
const require = createRequire(import.meta.url);
let JSDOM;
try { ({ JSDOM } = require("jsdom")); } catch { ({ JSDOM } = require(process.env.JSDOM_PATH || "/tmp/jt/node_modules/jsdom")); }

const dir = path.dirname(fileURLToPath(import.meta.url));
const html = fs.readFileSync(path.join(dir, "..", "dashboard", "index.html"), "utf8");
const moduleScript = html.match(/<script type="module">([\s\S]*?)<\/script>/)[1]
  .replace(/^\s*import .*$/gm, "");                              // imports are replaced by mocks below
const bodyHtml = html.replace(/<script[\s\S]*?<\/script>/g, "");

const dom = new JSDOM(bodyHtml, { runScripts: "outside-only", pretendToBeVisual: true, url: "file:///dashboard/index.html" });
const w = dom.window;
const logs = []; w.console.log = (...a) => logs.push(a.join(" ")); w.console.error = () => {};

// ---------- mocks ----------
const listeners = {}; const unsubbed = []; let chartUpdates = 0; let chartObj = null;
w.initializeApp = () => ({});
w.getDatabase = () => ({});
w.ref = (_db, p) => ({ path: p });
w.limitToLast = () => ({});
w.query = (r) => ({ path: r.path });
w.onValue = (r, ok, bad) => { (listeners[r.path] ||= []).push({ ok, bad }); return () => unsubbed.push(r.path); };
w.Chart = function (_ctx, cfg) { chartObj = cfg; this.data = cfg.data; this.update = () => { chartUpdates++; }; };
w.HTMLCanvasElement.prototype.getContext = () => ({});
const emit = (p, val, rows) => listeners[p].forEach((l) => l.ok({
  val: () => val, key: val?.k,
  forEach: (cb) => (rows || []).forEach((r) => cb({ key: r.k, val: () => r })),
}));
const fail = (p, code) => listeners[p].forEach((l) => l.bad({ code }));

w.eval(moduleScript);

const $ = (id) => w.document.getElementById(id);
const now = () => Date.now() / 1000;
let n = 0;
const ok = (c, m) => { n++; if (!c) { console.error("FAIL:", m); process.exit(1); } console.log("PASS ", m); };
const base = (o = {}) => ({ last_updated: now(), entries: 1, exits: 0, inside: 1, counter_1: 0, counter_2: 0,
  queue_alert: false, queue_alert_1: false, queue_alert_2: false, recommendation: "No action needed",
  shelf_stock: 3, shelf_baseline: 5, stock_status: "OK", low_stock_alert: false,
  dwell_avg_counter1: 1.5, dwell_avg_counter2: 2.5, dwell_avg_shelf: 3.5, fps: 12, ...o });

// 1 loading + connecting
ok(w.document.body.classList.contains("loading"), "shows loading state before first data");
ok($("connText").textContent.includes("Connecting"), "pill says connecting");

// 2 connected but no data
emit(".info/connected", true);
ok($("connText").textContent.includes("waiting for edge device"), "connected but no data -> clear message");

// 3 first live update
emit("store_data", base());
ok(!w.document.body.classList.contains("loading"), "loading state removed after first data");
ok($("entries").textContent === "1" && $("c1").textContent === "0", "first update rendered");
ok($("connText").textContent === "LIVE" && $("conn").className.includes("live"), "pill LIVE");

// 4 consecutive updates change the DOM each time
for (let i = 2; i <= 6; i++) {
  emit("store_data", base({ entries: i, counter_1: i % 3 }));
  ok($("entries").textContent === String(i) && $("c1").textContent === String(i % 3), `consecutive update #${i} reflected`);
}
ok($("footer").textContent.includes("6 updates received"), "update counter = 6");

// 5 queue alert + recommendation
emit("store_data", base({ counter_1: 3, queue_alert: true, queue_alert_1: true, recommendation: "Counter 1 busy - redirect customers to Counter 2" }));
ok($("cardC1").classList.contains("alert") && $("advice").classList.contains("bad"), "queue alert styling on");
ok($("advice").textContent.includes("redirect"), "recommendation shown");
emit("store_data", base({ counter_1: 0 }));
ok(!$("cardC1").classList.contains("alert") && !$("advice").classList.contains("bad"), "queue alert clears");

// 6 stock states
emit("store_data", base({ shelf_stock: 0, stock_status: "OUT", low_stock_alert: true }));
ok($("stockBadge").textContent.includes("OUT OF STOCK") && $("stockbar").classList.contains("show"), "out-of-stock shown");

// 7 deleted/cleared record -> empty state, not stale numbers
emit("store_data", null);
ok($("entries").textContent === "--" && $("advice").textContent.includes("No live detection data"), "deleted data -> empty state");
emit("store_data", base({ entries: 9 }));
ok($("entries").textContent === "9", "recovers after data returns");

// 8 stale detection (edge app stopped)
emit("store_data", base({ last_updated: now() - 45 }));
ok($("conn").className.includes("stale") && $("connText").textContent.includes("not sending"), "stale data detected");

// 9 firebase offline
emit(".info/connected", false);
ok($("connText").textContent.includes("reconnecting"), "offline -> reconnecting message");
emit(".info/connected", true);

// 10 permission denied -> readable error
fail("store_data", "PERMISSION_DENIED");
ok($("errbox").classList.contains("show") && $("errbox").textContent.includes("Rules"), "permission error explained");
ok($("conn").className.includes("err"), "pill shows error");
emit("store_data", base());
ok(!$("errbox").classList.contains("show"), "error clears when data flows again");

// 11 history chart: no duplicates, no redundant redraws
const rows = [1, 2, 3].map((i) => ({ k: "k" + i, last_updated: now() + i, entries: i, counter_1: 0, counter_2: 0, shelf_stock: 3 }));
emit("store_history", null, rows);
ok(chartObj.data.labels.length === 3, "chart has 3 points");
const before = chartUpdates;
emit("store_history", null, rows);
ok(chartUpdates === before && chartObj.data.labels.length === 3, "identical history -> no redraw, no duplicates");
emit("store_history", null, [...rows, { k: "k4", last_updated: now() + 4, entries: 4, counter_1: 0, counter_2: 0, shelf_stock: 3 }]);
ok(chartObj.data.labels.length === 4 && chartUpdates === before + 1, "new history row appended once");

// 12 cleanup on page hide
w.dispatchEvent(new w.Event("pagehide"));
ok(unsubbed.length === 3, "all 3 listeners removed on pagehide (no leaks)");

console.log(`\nDASHBOARD TESTS PASSED (${n} checks)`);
process.exit(0);
