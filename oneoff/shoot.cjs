// 1회용: 미리 만든 사이트를 PC·폰으로 열어 사진을 찍고 넘침·잘림을 셈. 바깥 주소(실시간 중계 등)는 모두 막음
const http = require("http"), fs = require("fs"), path = require("path"), { chromium } = require("playwright-core");
const plan = JSON.parse(fs.readFileSync("preview_plan.json")), root = path.resolve("preview_site"), log = [];
const TYPE = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".png": "image/png", ".woff2": "font/woff2" };
(async () => {
  const s = http.createServer((q, r) => { const p = new URL(q.url, "http://x").pathname, f = path.join(root, p === "/" ? "index.html" : p);
    try { const b = fs.readFileSync(f); r.writeHead(200, { "Content-Type": TYPE[path.extname(f)] || "application/octet-stream" }); r.end(b); } catch (_) { r.writeHead(404); r.end(); } });
  await new Promise((d) => s.listen(0, "127.0.0.1", d));
  const base = `http://127.0.0.1:${s.address().port}/`, b = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : { channel: "chrome" });
  await Promise.all([["pc", 1440, 900, "light"], ["phone", 390, 844, "light"], ["dark", 390, 844, "dark"], ["small", 360, 740, "light"], ["mid", 375, 812, "light"], ["pcdark", 1440, 900, "dark"]].map(async ([n, w, h, colorScheme]) => {
    const c = await b.newContext({ viewport: { width: w, height: h }, colorScheme, reducedMotion: "reduce", hasTouch: w < 700 });
    await c.route((u) => !u.href.startsWith(base), (r) => r.abort());
    const p = await c.newPage(); p.setDefaultTimeout(15000); p.on("pageerror", (e) => log.push([n, "오류", e.message]));
    const shot = async (name, full) => {
      await p.mouse.move(w / 2, 1); await p.waitForTimeout(900);
      const o = await p.evaluate(() => ({ 넘침: document.documentElement.scrollWidth - innerWidth,
        잘림: [...document.querySelectorAll(".tml .tt, .tml small, .al-rx, #pr-cards strong, #pr-cards small, .fact dd, .rs-kv dd, .rs-inv b")].filter((e) => e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).display !== "inline").length,
        겹침: [...document.querySelectorAll(".art-list button[data-id]")].filter((x) => { const t = x.querySelector(".t"), r = x.querySelector(".al-rx"); if (!t || !r) return false;
          const g = document.createRange(); g.selectNodeContents(t); const a = g.getBoundingClientRect(), z = r.getBoundingClientRect(); return a.right > z.left + 1 && a.top < z.bottom && a.bottom > z.top; }).length,
        줄: document.querySelectorAll(".tml li, .art-list button[data-id]").length }));
      log.push([n, name, o]); await p.screenshot({ path: `preview_out/${n}_${name}.jpg`, type: "jpeg", quality: 62, fullPage: !!full });
    };
    const step = async (name, fn) => { try { await fn(); } catch (e) { log.push([n, name, "실패", e.message.slice(0, 300)]); } };
    const t0 = Date.now();
    await p.goto(base + "#/"); await p.getByPlaceholder("비밀번호", { exact: true }).fill(plan.pw); await p.getByRole("button", { name: "들어가기", exact: true }).click();
    await p.locator("#rec-news").waitFor(); log.push([n, "로그인 뒤 첫 화면 ms", Date.now() - t0]);
    await step("home", () => shot("home", w < 700));
    if (n !== "pc" && n !== "phone") { await step("list", async () => { await p.goto(base + "#/pr"); await p.locator("#art-list button[data-id]").first().waitFor(); await shot("list"); }); await step("busy0", async () => { await p.goto(base + "#/"); await p.locator("[data-jump]").waitFor();
      await p.locator("[data-jump]").evaluate((el, v) => { el.value = v; el.dispatchEvent(new Event("change", { bubbles: true })); }, plan.busy[0]); await shot("busy0", w < 700); }); await c.close(); return; }
    for (const [i, d] of plan.busy.entries()) await step("busy" + i, async () => {
      await p.locator("[data-jump]").evaluate((el, v) => { el.value = v; el.dispatchEvent(new Event("change", { bubbles: true })); }, d); await shot("busy" + i, n !== "pc"); });
    await step("list", async () => { await p.goto(base + "#/pr"); await p.locator("#art-list button[data-id]").first().waitFor(); await shot("list"); });
    await step("ext", async () => { await p.goto(base + "#/pr"); if (n === "phone" && await p.locator("#pr-close").count()) await p.locator("#pr-close").click();
      await p.locator("#art-cat button", { hasText: "외부 기사" }).click(); await shot("ext"); });
    for (const [i, [k, id]] of Object.entries(plan.pick).entries()) await step("detail " + k, async () => {
      await p.goto(base + "#/pr/" + id); await p.locator("#pr-detail .fact").waitFor(); log.push([n, "detail" + i, k]); await shot("detail" + i, n !== "pc" && i < 2); });
    await step("days", async () => { await p.goto(base + "#/days"); await p.locator(".days-table").waitFor(); await shot("days"); });
    await step("pivot", async () => { await p.goto(base + "#/pivot"); await p.locator("#dash-kpi b").first().waitFor(); await shot("pivot"); });
    await step("drawer", async () => { await p.goto(base + "#/"); await p.locator(".rh-more").click(); await shot("drawer"); });
    await c.close();
  }));
  await b.close(); s.close();
})().catch((e) => log.push(["전체 실패", e.message])).finally(() => { fs.writeFileSync("preview_out/shots.json", JSON.stringify(log, null, 1)); process.exit(0); });
