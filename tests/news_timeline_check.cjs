"use strict";
// 오늘 소식 칸 순서, 차트 글자 겹침, 삭제한 기능, 기사 빠르게 바꿔 누르기
const assert = require("node:assert/strict");
const fs = require("node:fs/promises"), fsSync = require("node:fs"), http = require("node:http"), os = require("node:os"), path = require("node:path");
const { execFileSync } = require("node:child_process");
const { chromium } = require("playwright");
const MIME = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css" };

async function main() {
  const venv = path.join(__dirname, "..", ".venv", "bin", "python");
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "go-timeline-")), root = path.join(dir, "site");
  execFileSync(fsSync.existsSync(venv) ? venv : "python3", [path.join(__dirname, "fixtures", "news_page_site.py"), root],
    { stdio: "inherit", env: { ...process.env, GO_FIXTURE_LIVE_DAY: "1" } });
  const server = http.createServer(async (q, r) => {
    const p = new URL(q.url, "http://x").pathname, file = path.join(root, p.endsWith("/") ? p + "index.html" : p);
    try { const body = await fs.readFile(file); r.writeHead(200, { "Content-Type": MIME[path.extname(file)] || "application/octet-stream" }); r.end(body); }
    catch (_) { r.writeHead(404); r.end(); }
  });
  await new Promise((done) => server.listen(0, "127.0.0.1", done));
  const browser = await chromium.launch();
  try {
    await Promise.all([[1280, 900], [390, 844]].map(async ([width, height]) => {
      const page = await browser.newPage({ viewport: { width, height }, reducedMotion: "reduce" }), errors = [];
      page.setDefaultTimeout(8000);
      page.on("pageerror", (e) => errors.push(e.message));
      await page.clock.setFixedTime(new Date("2026-10-29T09:31:00+09:00"));
      await page.goto(`http://127.0.0.1:${server.address().port}/#/`);
      await page.getByPlaceholder("비밀번호", { exact: true }).fill("public-site-password");
      await page.getByRole("button", { name: "들어가기", exact: true }).click();
      // 오늘 소식 칸은 최신이 맨 위
      await page.locator('#q-news-list [data-open="2901"]').waitFor();
      assert.deepEqual(await page.locator("#q-news-list .tn-item .muted").allInnerTexts(), ["09:25", "07:10"]);
      // 가까이 붙은 구간의 차트 글자가 겹치지 않음
      await page.locator("#rec-chart .ev-tag").nth(2).waitFor();
      const tg = await page.locator("#rec-chart .ev-tag").evaluateAll((els) => els.map((el) => { const r = el.getBoundingClientRect(); return { l: r.left, r: r.right, t: r.top, b: r.bottom }; }));
      tg.forEach((p, i) => tg.slice(i + 1).forEach((q) => assert.ok(p.r <= q.l || q.r <= p.l || p.b <= q.t || q.b <= p.t, `차트 글자 겹침 ${JSON.stringify([p, q])}`)));
      // 넓은 화면은 차트·주요 숫자·소식·테마가 스크롤 없이 한 화면에, 겹치거나 넘치지 않게
      if (width > 980) for (const [w, h] of [[1280, 760], [1440, 780], [1920, 950]]) {
        await page.setViewportSize({ width: w, height: h });
        const b = await page.evaluate(() => ({ doc: document.documentElement.scrollHeight - innerHeight, side: document.documentElement.scrollWidth - innerWidth,
          low: Math.max(...[".rec-card", ".t-news", ".b-seg"].map((q) => document.querySelector(q).getBoundingClientRect().bottom)) - innerHeight,
          gap: document.querySelector(".t-news").getBoundingClientRect().left - document.querySelector(".rec-card").getBoundingClientRect().right }));
        assert.ok(b.doc <= 0 && b.side <= 0 && b.low <= 0 && b.gap > 0, `${w}×${h}: ${JSON.stringify(b)}`);
      }
      await page.setViewportSize({ width, height });
      // 삭제한 기능이 돌아오지 않음
      assert.equal(await page.getByText(/AI에게|엑셀/).count(), 0);
      await page.evaluate(() => { location.hash = "#/days"; });
      await page.locator("#days-body tr").first().waitFor();
      assert.equal(await page.getByText(/엑셀|내려받기/).count(), 0);
      await page.evaluate(() => { location.hash = "#/pr"; });
      await page.locator('#art-list button[data-id="2003"]').waitFor();
      assert.equal(await page.getByText(/AI에게|엑셀/).count(), 0);
      // 기사를 빠르게 바꿔 누르면 나중에 누른 기사가 남음 (먼저 것의 1분봉이 늦게 와도)
      await page.locator('#art-list button[data-id="2003"]').click();
      await page.locator("#pr-detail .pr-title", { hasText: "반도체 장비용" }).waitFor();
      await page.evaluate(() => { const real = crypto.subtle.decrypt.bind(crypto.subtle); let n = 0;
        crypto.subtle.decrypt = async (...x) => { if (n++ < 2) await new Promise((done) => setTimeout(done, 700)); return real(...x); }; });
      await page.locator('#art-list button[data-id="2002"]').click();
      await page.locator('#art-list button[data-id="2001"]').click();
      await page.waitForTimeout(1800);
      assert.match(await page.locator("#pr-detail .pr-title").innerText(), /광학미러/);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
      assert.deepEqual(errors, []);
      await page.close();
    }));
    console.log("소식 확인 통과");
  } finally {
    await browser.close(); await new Promise((done) => server.close(done)); await fs.rm(dir, { recursive: true, force: true });
  }
}
main().catch((e) => { console.error(e); process.exitCode = 1; });
