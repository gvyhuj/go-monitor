// 1회용: 미리 만든 사이트를 열어 사진을 찍고, 넘침·잘림을 세고, 표의 숫자를 일별 자료와 맞춰 봄. 바깥 주소(실시간 중계 등)는 모두 막음
const http = require("http"), fs = require("fs"), path = require("path"), { chromium } = require("playwright-core");
const plan = JSON.parse(fs.readFileSync("preview_plan.json")), root = path.resolve("preview_site"), log = [];
const TYPE = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".png": "image/png", ".woff2": "font/woff2" };
(async () => {
  const s = http.createServer((q, r) => { const p = new URL(q.url, "http://x").pathname, f = path.join(root, p === "/" ? "index.html" : p);
    try { const b = fs.readFileSync(f); r.writeHead(200, { "Content-Type": TYPE[path.extname(f)] || "application/octet-stream" }); r.end(b); } catch (_) { r.writeHead(404); r.end(); } });
  await new Promise((d) => s.listen(0, "127.0.0.1", d));
  const base = `http://127.0.0.1:${s.address().port}/`, b = await chromium.launch(process.env.CHROME ? { executablePath: process.env.CHROME } : { channel: "chrome" });
  await Promise.all([["pc", 1440, 900, "light"], ["pc1280", 1280, 800, "light"], ["mid", 1000, 800, "light"], ["pcdark", 1440, 900, "dark"], ["phone", 390, 844, "light"], ["small", 360, 740, "light"], ["dark", 390, 844, "dark"]].map(async ([n, w, h, colorScheme]) => {
    const c = await b.newContext({ viewport: { width: w, height: h }, colorScheme, reducedMotion: "reduce", hasTouch: w < 700 });
    await c.route((u) => !u.href.startsWith(base), (r) => r.abort());
    const p = await c.newPage(), phone = w < 700, wide = w >= 1240; p.setDefaultTimeout(15000); p.on("pageerror", (e) => log.push([n, "오류", e.message]));
    const shot = async (name, full) => {
      await p.mouse.move(w / 2, 1); await p.waitForTimeout(700);
      log.push([n, name, await p.evaluate(() => { const vis = (e) => e.checkVisibility(), cut = (q) => [...document.querySelectorAll(q)].filter((e) => vis(e) && e.scrollWidth > e.clientWidth + 1 && getComputedStyle(e).display !== "inline").length;
        const t = document.querySelector("#rec-table table"), m = document.querySelector(".rec-main");
        return { 넘침: document.documentElement.scrollWidth - innerWidth, 잘림: cut(".tml .tt, .tml small, .rec-top button, .rh-box span, #rec-days button, #rec-table td, #rec-table th, .fact dd, .rs-kv dd, .rs-inv b"),
          표넘침: t && vis(t) ? Math.round(t.getBoundingClientRect().right - m.getBoundingClientRect().right) : null, 줄: t && vis(t) ? t.tBodies[0].rows.length : null,
          큰글씨겹침: (() => { const a = [...document.querySelectorAll(".rh-r, .rh-kq, .rh-l")].filter(vis).map((e) => e.getBoundingClientRect()); return a.some((x, i) => a.some((y, j) => i < j && x.right > y.left + 1 && y.right > x.left + 1 && x.bottom > y.top + 1 && y.bottom > x.top + 1)); })() }; })]);
      await p.screenshot({ path: `preview_out/${n}_${name}.jpg`, type: "jpeg", quality: 60, fullPage: !!full });
    };
    const step = async (name, fn) => { try { await fn(); } catch (e) { log.push([n, name, "실패", e.message.slice(0, 300)]); } };
    const t0 = Date.now();
    await p.goto(base + "#/"); await p.getByPlaceholder("비밀번호", { exact: true }).fill(plan.pw); await p.getByRole("button", { name: "들어가기", exact: true }).click();
    await p.locator("#rec-news").waitFor(); log.push([n, "로그인 뒤 첫 화면 ms", Date.now() - t0]);
    await step("home", () => shot("home", phone));
    if (n === "pc" || n === "phone") await step("busy", async () => { await p.locator("[data-jump]").evaluate((el, v) => { el.value = v; el.dispatchEvent(new Event("change", { bubbles: true })); }, plan.busy[0]); await shot("busy", phone); });
    await step("table", async () => {
      await p.locator('[data-mode="table"]').click(); await shot("table", phone);
      if (!wide) { await p.locator('[data-flow="1"]').click(); await shot("flow", phone); await p.locator('[data-flow="0"]').click(); }
    });
    if (wide) await step("비교", async () => {      // 전체 기간 표 = 일별 자료 (맨 위 날은 실시간 값을 쓰므로 뺌)
      await p.locator('[data-range="all"]').click(); const t1 = Date.now(); await p.locator("#rec-table tbody tr").last().waitFor(); const ms = Date.now() - t1;
      const got = await p.locator("#rec-table tbody tr").evaluateAll((xs) => xs.map((x) => [x.dataset.pick, ...[...x.cells].slice(2).map((c) => c.textContent.trim())]));
      const num = (v) => (v === "-" ? null : +v.replace(/[,+%]/g, "").replace("−", "-")), r2 = (v) => (v == null ? null : v * 100), by = Object.fromEntries(plan.days.map((x) => [x.date, x])); let bad = 0, blank = {};
      const K = ["close", "change", "kosdaq", "open", "high", "low", "volume", "foreign", "organ", "individual"];
      for (const [d, ...v] of got.slice(1)) v.forEach((t, i) => { const x = by[d], want = i === 1 || i === 2 ? r2(x[K[i]]) : x[K[i]] ?? null, g = num(t); if (t === "-") blank[K[i]] = (blank[K[i]] || 0) + 1; if ((g == null) !== (want == null) || (g != null && Math.abs(g - want) > (i === 1 || i === 2 ? 0.0051 : 0.51))) bad++; });
      log.push([n, "표와 일별 자료", { 표줄: got.length, 자료: plan.days.length, 다른칸: bad, 빈칸: blank, ms }]); await shot("all");
      await p.locator('[data-tsort="change"]').click(); await shot("bychange"); await p.locator('[data-tsort="date"]').click(); await p.locator('[data-range="1m"]').click();
    });
    await step("줄 누르기", async () => { await p.locator("#rec-table tbody tr").nth(4).locator("td").nth(1).click(); await p.waitForTimeout(500);
      log.push([n, "줄 누른 뒤", await p.evaluate(() => ({ 소식위치: Math.round(document.querySelector("#rec-news").getBoundingClientRect().top), 창: innerHeight, 제목: /^\s*\d+\/\d+ 소식/.test(document.querySelector("#rec-news").innerText) }))]); await shot("picked"); });
    if (["pc", "phone", "dark"].includes(n)) {
      await step("days", async () => { await p.locator(".dt-all").click(); await p.locator(".days-table").waitFor(); await shot("days"); await p.locator(".days-back").click(); await p.locator("#rec-table tbody tr").first().waitFor(); log.push([n, "돌아옴", await p.locator("#rec-table").isVisible()]); });
      await step("m3", async () => { await p.locator('[data-mode="chart"]').click(); await p.locator('[data-range="3m"]').click(); await shot("m3", phone); await p.locator("[data-more]").click(); await shot("more", true); });
      await step("list", async () => { await p.goto(base + "#/pr"); await p.locator("#art-list button[data-id]").first().waitFor(); await shot("list"); });
    }
    await c.close();
  }));
  await b.close(); s.close();
})().catch((e) => log.push(["전체 실패", e.message])).finally(() => { fs.writeFileSync("preview_out/shots.json", JSON.stringify(log).replace(/\],\[/g, "],\n[")); process.exit(0); });
