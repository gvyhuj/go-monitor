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
    // 기사가 많은 날(14건): 4건 + '외 10건', 한 줄씩 넘어가고 마우스를 올리면 멈춤. 차트 높이는 그대로
    {
      const page = await browser.newPage({ viewport: { width: 1440, height: 850 } });
      page.setDefaultTimeout(8000);
      await page.clock.setFixedTime(new Date("2026-10-29T09:31:00+09:00"));
      await page.addInitScript(() => { const parse = JSON.parse; JSON.parse = (...x) => {
        const v = parse(...x), a = v && Array.isArray(v.items) && v.items.find((i) => i.id === "2901");
        if (a) for (let i = 0; i < 12; i++) v.items.push({ ...a, id: `x${i}` });
        const ev = v && v.intraday && v.intraday.events, e = ev && ev.find((x) => x.event_type !== "daily");
        if (e) for (let i = 0; ev.filter((x) => x.event_type !== "daily").length < 7; i++) ev.push({ ...e, id: 900 + i, peak_return_5m: 0.2 + i / 100, direction: "up" });
        return v; }; });
      await page.goto(`http://127.0.0.1:${server.address().port}/#/`);
      await page.getByPlaceholder("비밀번호", { exact: true }).fill("public-site-password");
      await page.getByRole("button", { name: "들어가기", exact: true }).click();
      await page.locator("#rec-chart .day-chart canvas").first().waitFor();
      await page.locator('#q-news-list [data-open="x0"]').waitFor();
      const seen = () => page.evaluate(() => { const r = document.querySelector(".tn-roll"), b = r.getBoundingClientRect();
        return [...r.children].filter((x) => { const y = x.getBoundingClientRect(); return y.top >= b.top - 1 && y.bottom <= b.bottom + 1; }).map((x) => x.dataset.open); });
      const first = await seen();
      assert.equal(first.length, 4);
      assert.equal(await page.locator("#q-news-list .tn-more").innerText(), "외 10건 →");
      assert.ok(await page.locator("#rec-chart .day-chart").evaluate((x) => x.offsetHeight) >= 300);
      // 급등·급락 7건: 4건 + '3건 더' → 목록 창에 7건 모두, 차트·소식 자리는 그대로, 바깥을 누르면 닫히고 줄을 누르면 자세히
      const spot = () => page.evaluate(() => ["#rec-chart .day-chart", "#q-news-card"].map((q) => document.querySelector(q).getBoundingClientRect().top));
      const before = await spot(), more = page.locator(".mv-more summary");
      assert.equal(await page.locator(".moves > .mv").count(), 4);
      assert.equal(await more.innerText(), "3건 더");
      await more.click();
      assert.equal(await page.locator(".mv-list .mv:visible").count(), 7);
      assert.deepEqual(await spot(), before);
      await page.mouse.click(5, 400);
      assert.equal(await page.locator(".mv-list .mv:visible").count(), 0);
      await more.click();
      await page.locator(".mv-list .mv").nth(1).click();
      await page.locator("#drawer.open").waitFor();
      assert.equal(await page.locator(".mv-list .mv:visible").count(), 0);
      await page.keyboard.press("Escape");
      await page.mouse.move(5, 400);
      await page.waitForFunction((id) => document.querySelector(".tn-roll").firstElementChild.dataset.open !== id, first[0]);
      assert.deepEqual((await seen()).slice(0, 3), first.slice(1));
      // 한 줄이 툭 올라가지 않고 1초 넘게 천천히 움직임 (끊겨 보이던 것, 2026-12-26)
      const slide = await page.evaluate(() => new Promise((done) => {
        const roll = document.querySelector(".tn-roll"), el = roll.children[1], y0 = el.getBoundingClientRect().top, end = performance.now() + 9000; let from = 0;
        (function look(now) { const y = y0 - el.getBoundingClientRect().top;
          if (!from && y > 0.2) from = now;
          if (y > 28.8 || now > end) return done({ ms: Math.round(now - from), y }); requestAnimationFrame(look); })(performance.now()); }));
      assert.ok(slide.ms > 1000 && slide.ms < 2000 && Math.abs(slide.y - 29) < 1, JSON.stringify(slide));
      await page.locator(".tn-roll").hover();
      await page.waitForTimeout(1800);
      const held = await seen();
      await page.waitForTimeout(4500);
      assert.deepEqual(await seen(), held);
      // 날짜를 옮겨 소식 건수가 바뀌어도(숫자가 커졌다 돌아오는 효과) 숫자는 제자리·제 모양
      await page.locator('[data-step="-1"]').click();
      await page.locator("#q-news b.mv-pop").first().waitFor();
      await page.waitForTimeout(500);
      const nums = await page.locator("#q-news b").evaluateAll((xs) => xs.map((x) => [getComputedStyle(x).position, x.getBoundingClientRect().width < 60]));
      assert.deepEqual(nums, nums.map(() => ["static", true]));
      // 소식 칸의 빈 곳을 누르면 뉴스 화면으로: 그날 소식이 있는 구분을 연 채로. 소식이 없는 날이면 날짜를 거르지 않은 전체 목록 (2026-12-26)
      const toNews = async () => {
        const at = await page.evaluate(() => ({ day: document.querySelector("#q-news-label").textContent.replace(" 소식", ""), n: Object.fromEntries([...document.querySelectorAll("#q-news [data-go]")].map((x) => [x.dataset.go, +x.querySelector("b").textContent])) }));
        const cat = ["pr", "ext", "disc"].find((k) => at.n[k]), nb = await page.locator("#q-news-card").boundingBox();
        await page.mouse.click(nb.x + 60, nb.y + nb.height - 14);
        await page.locator(`[data-v="${cat || "pr"}"][aria-pressed="true"]`).waitFor();
        assert.match(await page.evaluate(() => location.hash), /^#\/pr/);
        const chip = await page.locator("#art-day").innerText();
        assert.equal(chip.includes("소식만"), !!cat, `${JSON.stringify(at)} ${chip}`);
        return cat;
      };
      const none = await toNews();
      await page.goBack();
      await page.locator('[data-step="1"]').click();
      await page.locator("#q-news-list .tn-item").first().waitFor();
      const some = await toNews();
      assert.ok(!none && some, "소식 없는 날과 있는 날을 모두 확인");
      await page.close();
    }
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
      // 넓은 화면: 소식이 차트 바로 아래, 좁은 화면: 맨 아래. 급등·급락 줄은 없고 차트 위 동그라미를 누르면 자세히
      const pos = await page.evaluate(() => { const r = (q) => document.querySelector(q).getBoundingClientRect();
        return { news: r("#q-news-card").top, chart: r("#rec-chart").bottom, side: r("#rec-side").bottom }; });
      if (width > 980) assert.ok(pos.news >= pos.chart - 1 && pos.news - pos.chart < 20 && pos.news < pos.side, JSON.stringify(pos));
      else assert.ok(pos.news > pos.side, JSON.stringify(pos));
      assert.equal(await page.getByText("구간 움직임").count(), 0);
      await page.locator("#rec-chart .ev-tag").first().click();
      await page.locator("#drawer.open .d-title").waitFor();
      await page.keyboard.press("Escape");
      // 차트 바로 위 줄의 급등·급락 = 차트 위 동그라미, 시각 순, 누르면 자세히
      const nums = async (q) => (await page.locator(q).allInnerTexts()).sort();
      assert.deepEqual(await nums("#rec-chart .mv b"), await nums("#rec-chart .ev-tag"));
      const at = await page.locator("#rec-chart .mv .muted").allInnerTexts();
      assert.deepEqual(at, [...at].sort());
      const over = await page.evaluate(() => { const b = document.querySelector(".rec-left").getBoundingClientRect().right;
        return [...document.querySelectorAll(".mv, .kq-switch")].filter((x) => x.getBoundingClientRect().right > b + 1).length; });
      assert.equal(over, 0);
      await page.locator("#rec-chart .mv").first().click();
      await page.locator("#drawer.open .d-title").waitFor();
      await page.keyboard.press("Escape");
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
