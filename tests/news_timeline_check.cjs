"use strict";
// 주가 기록의 소식 시간표: 공개 1시간 뒤 이 종목·KOSDAQ, 급락 구간, 차트 점 연결, 아직 값이 없는 오늘 기사, 폰 아래 메뉴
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
      const rows = page.locator("#rec-news li");
      // 오늘: 공개한 지 1시간이 안 된 기사는 언제 값이 나오는지
      await page.locator('#rec-news [data-news="2901"]').waitFor();
      assert.match(await page.locator("#rec-news").innerText(), /10\/29 소식 2건[\s\S]*09:25[\s\S]*오늘 나온 기사[\s\S]*검증통신[\s\S]*6분 전[\s\S]*54분 뒤 나옴/);
      assert.match(await page.locator('#rec-news [data-news="2902"]').innerText(), /07:10[\s\S]*10시에 나옴/, "장 시작 전 기사는 10시까지 잼");
      // 급등락 구간은 작은 것도 소식 사이에 최신부터 한 줄씩. 차트 아래 목록은 없음
      assert.match((await rows.allInnerTexts()).join("|"), /^09:25[^|]*\|09:03[^|]*하락 구간 ~09:05[^|]*\|09:01[^|]*~09:03[^|]*\|09:00[^|]*하락 구간 ~09:01[^|]*−3\.10%[^|]*\|07:10/);
      assert.equal(await page.locator("#rec-chart .timeline").count(), 0);
      // 가까이 붙은 구간의 차트 글자가 겹치지 않음
      await page.locator("#rec-chart .ev-tag").nth(2).waitFor();
      const tg = await page.locator("#rec-chart .ev-tag").evaluateAll((els) => els.map((el) => { const r = el.getBoundingClientRect(); return { l: r.left, r: r.right, t: r.top, b: r.bottom }; }));
      tg.forEach((p, i) => tg.slice(i + 1).forEach((q) => assert.ok(p.r <= q.l || q.r <= p.l || p.b <= q.t || q.b <= p.t, `차트 글자 겹침 ${JSON.stringify([p, q])}`)));
      // 날짜별 등락: 폰은 없고(소식은 맨 아래), 넓은 화면은 왼쪽. 표시마다 뜻이 화면에 적혀 있음
      const days = page.locator("#rec-days"), day = (d) => days.locator(`[data-pick="${d}"]`);
      const at = await page.evaluate(() => Object.fromEntries(["#rec-chart", ".rec-left .rec-legend", "#rec-days", "#rec-news", "#rec-day", "#rec-side", ".b-seg"].map((q) => { const r = document.querySelector(q).getBoundingClientRect(); return [q, { x: r.x, y: r.y }]; })));
      if (width <= 720) assert.ok(await days.isHidden() && at["#rec-chart"].y < at[".rec-left .rec-legend"].y && ["#rec-day", "#rec-side", ".b-seg"].every((q) => at[q].y <= at["#rec-news"].y), JSON.stringify(at));
      else assert.ok(at["#rec-days"].x < at["#rec-chart"].x && at["#rec-chart"].x < at["#rec-news"].x, JSON.stringify(at));
      assert.match(await page.locator(".rec-left .rec-legend").innerText(), /자사 보도자료[\s\S]*주요 공시[\s\S]*외부 기사/);
      assert.equal(await days.locator("[aria-current]").getAttribute("data-pick"), "2026-10-29");
      assert.equal(await days.locator("[data-pick]").count(), 22, "날짜별 등락은 최근 한 달(거래일 22일)만");
      const jump = (d) => page.locator("[data-jump]").evaluate((el, v) => { el.value = v; el.dispatchEvent(new Event("change", { bubbles: true })); }, d);
      const old = await page.locator("[data-jump]").getAttribute("min");      // 한 달보다 오래된 날을 골라도 그대로 열림
      await jump(old);
      await page.waitForFunction(() => !document.querySelector("#rec-days [aria-current]"));
      assert.equal(await days.locator('[data-pick]:not([tabindex="-1"])').count(), 1);
      await jump("2026-10-29");
      await page.waitForFunction(() => document.querySelector("#rec-days [aria-current]"));
      assert.equal(await day("2026-10-29").locator(".dy-k").getAttribute("aria-label"), "자사 보도자료 2건");
      // 누르거나 화살표로 날짜를 옮기고, 소식 없는 날은 가까운 소식으로 이어 줌
      if (width <= 720) for (const _ of [1, 2]) await page.locator('#rec-head [data-step="-1"]').click();
      else {
        await day("2026-10-28").click();
        await page.keyboard.press("ArrowDown");
        await page.waitForFunction(() => document.activeElement?.dataset.pick === "2026-10-27" && document.activeElement.getAttribute("aria-current"));
      }
      assert.match(await page.locator("#rec-news").innerText(), /10\/27 소식 없음[\s\S]*가까운 날 소식/);
      await page.locator("#rec-news .near [data-pick]").first().click();
      await page.locator("#rec-news [data-news]").first().waitFor();
      // 지난 날: 최신부터, 급락 구간은 같은 줄에. 종목과 KOSDAQ은 빼지 않고 따로
      await page.locator("[data-jump]").evaluate((el) => { el.value = "2026-10-22"; el.dispatchEvent(new Event("change", { bubbles: true })); });
      await page.locator('#rec-news [data-news="2001"]').waitFor();
      assert.equal(await rows.count(), 2);
      assert.match(await rows.nth(1).innerText(), /10:05[\s\S]*광학미러 공급 계약 체결[\s\S]*검증일보 외 7건[\s\S]*1시간 뒤 −2\.\d\d%\s*KOSDAQ \+0\.\d\d%/);
      assert.match(await rows.nth(0).innerText(), /10:20[\s\S]*급락 구간 ~10:50[\s\S]*−2\.10%/);
      assert.doesNotMatch(await page.locator("#rec-news").innerText(), /같은 시간 KOSDAQ/);
      // 숫자·테마는 접지 않고 늘 보임
      assert.equal(await page.locator("#rec-side").isVisible() && await page.locator("#rec-bento .b-seg").isVisible(), true);
      assert.equal(await page.locator("[data-more]").count(), 0);
      assert.doesNotMatch(await page.locator("#rec-news").innerText(), /평소|영향/, "평소 폭은 뉴스 목록에만");
      assert.equal(await rows.nth(1).locator("a.tt").getAttribute("target"), "_blank", "제목은 원문을 새 창으로");
      // 주가 기록이 없던 때의 소식을 '다음 장 뒤 나옴'으로 쓰지 않음
      await page.evaluate(() => { location.hash = "#/pr"; });
      await page.locator("#art-list button[data-id]").first().waitFor();
      if (width <= 720 && await page.locator("#pr-close").count()) await page.locator("#pr-close").click();
      await page.locator("#art-cond").click(); await page.locator('#art-pop button[data-ck="range"][data-cv="all"]').click(); await page.keyboard.press("Escape");
      assert.match(await page.locator('#art-list button[data-id="2903"] .al-rx').innerText(), /^자료 없음$/);
      await page.evaluate(() => { location.hash = "#/"; });
      await page.locator("[data-jump]").waitFor();
      await page.locator("[data-jump]").evaluate((el) => { el.value = "2026-10-22"; el.dispatchEvent(new Event("change", { bubbles: true })); });
      // 폰: 시세 줄과 날짜 줄이 카드 안에 한 줄씩 (네 자리 값·애프터마켓·'오늘' 단추가 다 있을 때)
      if (width <= 720) for (const w of [390, 360]) {
        await page.setViewportSize({ width: w, height });
        const box = await page.evaluate(() => {
          document.querySelector(".rh-p b").textContent = "+13.53%";
          if (!document.querySelector(".rh-after")) document.querySelector(".rh-r").insertAdjacentHTML("beforeend", '<span class="rh-after"></span>');
          document.querySelector(".rh-after").innerHTML = "애프터마켓 <b>10,520원</b> −0.38% −40원 · 20:00";
          const r = (q) => document.querySelector(q).getBoundingClientRect();
          return { card: r(".rh-box").right, kq: r(".rh-kq").right, more: r(".rh-more").right, gap: Math.abs(r(".rh-more").top - r(".rh-today").top) };
        });
        assert.ok(box.kq <= box.card + 1 && box.more <= box.card + 1 && box.gap < 6, `폰 ${w}: ${JSON.stringify(box)}`);
      }
      await page.setViewportSize({ width, height });
      // 날짜별 등락: 조금 움직인 날도 오르면 빨강, 내리면 파랑 (글자와 배경 모두)
      const plain = await page.locator("#rec-days .tint").evaluateAll((xs) => xs.filter((x) => /^[+−](?!0\.00%)/.test(x.textContent)).filter((x) => { const c = getComputedStyle(x); return [c.color, c.backgroundColor].some((k) => { const [r, , b] = k.match(/[\d.]+/g).map(Number); return (x.textContent[0] === "+") !== (r > b); }); }).map((x) => x.textContent));
      assert.deepEqual(plain, [], "색이 없는 날");
      // 차트 ↔ 표: 같은 자리에서 바꾸고, 줄을 누르면 그날 소식. 좁은 화면은 시세·수급으로 나눔
      const wide = width >= 1240, table = page.locator("#rec-table"), trs = table.locator("tbody tr"), heads = () => table.locator("thead th").evaluateAll((xs) => xs.map((x) => x.textContent.replace(/[▾↕]/g, "")));
      await page.locator('[data-mode="table"]').click();
      assert.deepEqual([await page.locator("#rec-chart").isVisible(), await page.locator("#rec-days").isVisible(), await page.locator('[data-range="1d"]').isVisible()], [false, false, false]);
      assert.equal(await page.locator('[data-range][aria-pressed="true"]').getAttribute("data-range"), "1m");
      assert.deepEqual(await heads(), wide ? ["날짜", "종가", "등락", "KOSDAQ", "시가", "고가", "저가", "거래량", "외국인", "기관", "개인"] : ["날짜", "종가", "등락", "거래량"]);
      assert.deepEqual(await table.locator("thead .g").allInnerTexts().then((xs) => xs.map((x) => x.replace(/[▾↕\s]/g, ""))), wide ? ["시가", "거래량"] : [], "묶음 구분선");
      assert.equal(await table.locator('[aria-current="date"]').innerText(), "10/22 목");
      await trs.first().locator("td").nth(1).click();
      await page.locator('#rec-news [data-news="2901"]').waitFor();
      await page.waitForFunction(() => { const r = document.querySelector("#rec-news h3, #rec-news .tml-h").getBoundingClientRect(); return r.top >= 0 && r.top < innerHeight * 2 / 3; });
      const nums = (k) => trs.locator(`td:nth-child(${k})`).evaluateAll((xs) => xs.map((x) => Math.abs(parseFloat(x.textContent.replace(/[,+−%]/g, "")) || 0)));
      for (const [key, col] of [["change", 3], ["volume", wide ? 8 : 4]]) {
        await table.locator(`[data-tsort="${key}"]`).click();
        const v = await nums(col);
        assert.deepEqual(v, [...v].sort((a, b) => b - a), key);
      }
      // 오르면 빨강, 내리면 파랑 글자
      const odd = await table.locator("tbody td").evaluateAll((xs) => xs.filter((x) => /^[+−](?!0\.00%)/.test(x.textContent)).map((x) => [x.textContent, getComputedStyle(x.firstElementChild).color]).filter(([t, c]) => { const [r, , b] = c.match(/[\d.]+/g).map(Number); return (t[0] === "+") !== (r > b); }));
      assert.deepEqual(odd, [], "부호와 글자색");
      assert.equal(await page.evaluate(() => document.activeElement.dataset.tsort), "volume", "정렬한 뒤에도 초점이 남음");
      await table.locator('[data-tsort="date"]').click();
      if (wide) {
        await page.locator("[data-big]").check();
        assert.ok((await nums(3)).every((v) => v >= 2));
        await page.locator("[data-big]").uncheck();
      } else {
        await page.locator('[data-flow="1"]').click();
        assert.deepEqual(await heads(), ["날짜", "등락", "외국인", "기관", "개인"]);
        await page.locator('[data-flow="0"]').click();
      }
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
      await page.locator('[data-mode="chart"]').click();
      assert.equal(await page.locator('[data-range][aria-pressed="true"]').getAttribute("data-range"), "1d", "표를 보고 오면 보던 기간 그대로");
      await page.locator('[data-mode="table"]').click();
      // 자세한 표: 메뉴 대신 표의 링크로, 보던 기간 그대로 갔다가 표로 돌아옴
      await page.locator('[data-range="3m"]').click();
      await table.locator(".dt-all").click();
      await page.locator(".days-table").waitFor();
      assert.equal(await page.locator('[data-drange][aria-pressed="true"]').getAttribute("data-drange"), "3m");
      assert.equal(await page.locator('.tabs [data-route="dash"]').getAttribute("aria-current"), "page");
      await page.locator(".days-back").click();
      await table.locator("tbody tr").first().waitFor();
      await page.locator('[data-mode="chart"]').click(); await page.locator('[data-range="1d"]').click();
      await page.locator("[data-jump]").evaluate((el) => { el.value = "2026-10-22"; el.dispatchEvent(new Event("change", { bubbles: true })); });
      // 줄 ↔ 차트 점
      await page.locator('#rec-chart .nw-mk[data-ids~="2001"]').waitFor();
      if (width > 720) await rows.nth(1).hover(); else await rows.nth(1).locator("time").click();
      await page.locator('#rec-chart .nw-mk.hot[data-ids~="2001"]').waitFor();
      // 폰: 메뉴 네 칸이 아래에, 검색은 눌러야 나옴
      const tabs = page.locator(".tabs :is(a, button):visible");
      assert.deepEqual(await tabs.allInnerTexts(), width > 720 ? ["주가 기록", "뉴스"] : ["주가 기록", "뉴스", "검색"]);
      if (width <= 720) {
        assert.ok((await tabs.first().boundingBox()).y > height - 80);
        assert.equal(await page.locator("#gsearch-q").isVisible(), false);
        await tabs.nth(2).click();
        assert.equal(await page.locator("#gsearch-q").evaluate((el) => el === document.activeElement), true);
        await tabs.nth(1).click();
        await page.locator("#art-list button[data-id]").first().waitFor();
        assert.equal(await page.locator("#gsearch-q").isVisible(), false);
        await tabs.nth(0).click();
        await page.locator('#rec-news [data-news]').first().waitFor();
      }
      await rows.locator("a.tr").first().click();
      await page.waitForFunction(() => /^#\/pr\/\d+$/.test(location.hash));
      await page.locator("#pr-detail .fact").waitFor();
      // 기사를 빠르게 바꿔 누르면 나중에 누른 기사가 남음 (먼저 것의 1분봉이 늦게 와도)
      if (width > 900) {
        await page.locator('#art-list button[data-id="2003"]').click();
        await page.locator("#pr-detail .pr-title", { hasText: "반도체 장비용" }).waitFor();
        await page.evaluate(() => { const real = crypto.subtle.decrypt.bind(crypto.subtle); let n = 0;
          crypto.subtle.decrypt = async (...x) => { if (n++ < 2) await new Promise((done) => setTimeout(done, 700)); return real(...x); }; });
        await page.locator('#art-list button[data-id="2002"]').click();
        await page.locator('#art-list button[data-id="2001"]').click();
        await page.waitForTimeout(1800);
        assert.match(await page.locator("#pr-detail .pr-title").innerText(), /광학미러/);
      }
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth), 0);
      assert.deepEqual(errors, []);
      await page.close();
    }));
    console.log("소식 시간표 확인 통과");
  } finally {
    await browser.close(); await new Promise((done) => server.close(done)); await fs.rm(dir, { recursive: true, force: true });
  }
}
main().catch((e) => { console.error(e); process.exitCode = 1; });
