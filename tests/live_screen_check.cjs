// 장중에 열어 둔 주가 기록: 새 시세가 모든 칸에 함께 반영, 끊겨도 소식 유지, 장이 열리면 오늘로, 좁은 폰에서 단추가 안 넘침 (2026-12-23)
const assert = require("node:assert/strict"), fs = require("node:fs/promises"), http = require("node:http"), os = require("node:os"), path = require("node:path");
const { execFileSync } = require("node:child_process");
const { chromium } = require("playwright");
const MIME = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css" };

async function main() {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "go-live-"));
  const build = (name, env) => {
    execFileSync(process.env.PYTHON || "python3", [path.join(__dirname, "fixtures", "news_page_site.py"), path.join(dir, name)], { stdio: "inherit", env: { ...process.env, ...env } });
    return path.join(dir, name);
  };
  const before = build("before", {}), live = build("live", { GO_FIXTURE_LIVE_DAY: "1" });
  const servers = [], browser = await chromium.launch();
  const open = async (site, time, viewport = { width: 1440, height: 900 }) => {
    const s = { root: site, price: 11000 };
    const server = http.createServer(async (q, r) => {
      const p = new URL(q.url, "http://x").pathname, file = path.join(s.root, p.endsWith("/") ? p + "index.html" : p);
      try { const body = await fs.readFile(file); r.writeHead(200, { "Content-Type": MIME[path.extname(file)] || "application/octet-stream" }); r.end(body); } catch (_) { r.writeHead(404); r.end(); }
    });
    await new Promise((done) => server.listen(0, "127.0.0.1", done)); servers.push(server);
    const page = s.page = await browser.newPage({ viewport, reducedMotion: "reduce" });
    page.setDefaultTimeout(8000);
    await page.route("https://go-relay.test.workers.dev/**", (r) => r.fulfill({ status: 200, headers: { "access-control-allow-origin": "*", "access-control-allow-headers": "*" },
      json: { at: "2026-10-29T09:31", stale: false, quote: { price: s.price, change: s.price - 10200, rate: (s.price / 10200 - 1) * 100, open: 10200, high: s.price, low: 10200, volume: 99000, base: 10200 },
        kosdaq: { price: 900, change: -11, rate: -1.23 }, bars: [{ t: "2026-10-29T09:31", o: 10900, h: 10900, l: 10900, c: 10900, v: 1 }], kosdaq_bars: [] } }));
    await page.clock.install({ time: new Date(time) });
    await page.goto(`http://127.0.0.1:${server.address().port}/#/`);
    await page.getByPlaceholder("비밀번호", { exact: true }).fill("public-site-password");
    await page.getByRole("button", { name: "들어가기", exact: true }).click();
    await page.locator("[data-jump]").waitFor();
    s.run = async (sec) => { for (let i = 0; i < sec; i += 10) { await page.clock.runFor(10000); await page.waitForTimeout(40); } };
    return s;
  };
  const has = (page, sel, text) => page.locator(sel, { hasText: text }).first().waitFor();
  const checks = {
    async "새 시세가 모든 칸에"() {
      const s = await open(live, "2026-10-29T09:31:20+09:00"), { page } = s;
      await has(page, ".rh-p", "11,000");
      s.price = 11500; await s.run(40);
      await has(page, ".rh-p", "11,500");
      await has(page, ".rs-kv", /고가\s*11,500/);
      await page.locator('[data-range="1m"]').click();
      await page.locator(".rc-svg .dl-hit").last().click();      // 기간 차트에서 오늘을 눌러 그날 차트로
      s.price = 11700; await s.run(40);
      await has(page, ".rec-day-head", "+14.71%");
      await has(page, ".rh-s", /장중 최고 11,700원/);      // 머리와 주요 숫자가 같은 값
      await has(page, ".rs-kv", /고가\s*11,700/);
      await page.locator(".rh-p").click();      // 하루 분석 창: 지금이 오늘 최고면 장중 최고도 같은 값
      await page.locator("#drawer-body .facts").waitFor();
      const [now, , high] = await page.locator("#drawer-body .facts dd").allInnerTexts();
      assert.equal(high.split(" · ")[0].trim(), now.trim());
    },
    async "끊겨도 소식 유지"() {
      const s = await open(live, "2026-10-29T09:31:20+09:00"), { page } = s;
      const count = async () => (await page.locator("#q-news b").allInnerTexts()).map(Number).reduce((a, b) => a + b, 0);
      await page.locator('#q-news-list [data-open="2901"]').waitFor();
      const was = await count();
      await page.route("**/d/**", (r) => r.abort());
      await s.run(130);
      assert.ok(was > 0); assert.equal(await count(), was);
    },
    async "장이 열리면 오늘로"() {
      const s = await open(before, "2026-10-29T08:50:00+09:00"), { page } = s;
      await has(page, ".rh-date", "10월 28일");
      s.root = live; await page.clock.fastForward(41 * 60000); await s.run(100);
      await has(page, ".rh-date", "10월 29일");
      await has(page, ".rh-p", "11,000");
    },
    async "360px 단추"() {
      const { page } = await open(live, "2026-10-29T09:31:20+09:00", { width: 360, height: 740 });
      await page.locator(".kq-switch").waitFor();
      const [bar, box] = await page.evaluate(() => [".kq-switch", ".rec-card"].map((q) => document.querySelector(q).getBoundingClientRect().right));
      assert.ok(bar <= box + 0.5, `단추 ${bar} > 칸 ${box}`);
    },
  };
  const failed = [];
  try {
    await Promise.all(Object.entries(checks).map(([name, fn]) => fn().catch((e) => failed.push(`${name}: ${String(e.message).split("\n")[0]}`))));
  } finally { await browser.close(); servers.forEach((x) => x.close()); await fs.rm(dir, { recursive: true, force: true }); }
  assert.deepEqual(failed, []);
  console.log("장중 화면 검증 통과: 새 시세가 모든 칸에 · 끊겨도 소식 유지 · 장이 열리면 오늘로 · 360px 단추");
}
main().catch((e) => { console.error(e); process.exit(1); });
