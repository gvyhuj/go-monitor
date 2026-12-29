// 일별 표: 장중(오늘 일봉이 아직 없을 때) 오늘 줄이 일별 표를 바로 열어도 나옴 — 차트 화면을 거쳐 왔을 때만 보이던 문제 (2026-11-17)
// Usage: node tests/days_live_row_check.cjs
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");
const { execFileSync } = require("node:child_process");
const { chromium } = require("playwright");

async function main() {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "go-days-live-"));
  const build = (name, minutes, env = {}) => {
    const out = path.join(dir, name);
    execFileSync(process.env.PYTHON || "python3", [path.join(__dirname, "fixtures", "news_page_site.py"), out],
      { stdio: "inherit", env: { ...process.env, GO_FIXTURE_LIVE_DAY: "1", GO_FIXTURE_LIVE_MINUTES: String(minutes), ...env } });
    return out;
  };
  const sites = [build("a", 31), build("b", 41)];      // b: 그 뒤 10분 더 쌓인 다음 판
  let root = sites[0];
  const server = http.createServer(async (req, res) => {
    try {
      const p = decodeURIComponent(new URL(req.url, "http://x").pathname);
      const f = path.resolve(root, `.${p}${p.endsWith("/") ? "index.html" : ""}`);
      if (!f.startsWith(root + path.sep)) throw new Error("path");
      const body = await fs.readFile(f);
      res.writeHead(200, { "Content-Type": { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css" }[path.extname(f)] || "application/octet-stream" });
      res.end(body);
    } catch (_) { res.writeHead(404); res.end(); }
  });
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const browser = await chromium.launch();
  try {
    const page = await browser.newPage();
    await page.clock.install({ time: new Date("2026-10-29T09:31:00+09:00") });
    await page.goto(`http://127.0.0.1:${server.address().port}/#/days`);      // 차트 화면을 거치지 않고 바로
    await page.getByPlaceholder("비밀번호", { exact: true }).fill("public-site-password");
    await page.getByRole("button", { name: "들어가기", exact: true }).click();
    await page.locator("#days-body tr").first().waitFor();
    const first = await page.locator("#days-body tr").first().locator("td").first().innerText();
    assert.equal(first, "2026-10-29", "일별 표를 바로 열어도 장중 오늘 줄이 맨 위에");
    // 열어 둔 채로 다음 판이 올라오면 오늘 줄이 저절로 새 값 (종가 칸)
    const close = () => page.locator("#days-body tr").first().locator("td").nth(3).innerText();
    const before = await close();
    root = sites[1];
    await page.clock.runFor(95000);           // 새 판 확인(60초) + 오늘 줄 갱신(30초)
    await page.waitForFunction((b) => document.querySelector("#days-body tr td:nth-child(4)")?.textContent !== b, before, { timeout: 10000 });
    assert.notEqual(await close(), before);
    // 현재가(15초)가 1분봉(1분)보다 먼저 바뀌어도 오늘 줄은 첫 화면의 큰 가격과 같음 (2026-12-23)
    const p2 = await browser.newPage();
    await p2.route("https://go-relay.test.workers.dev/**", (r) => r.fulfill({ status: 200, headers: { "access-control-allow-origin": "*", "access-control-allow-headers": "*" },
      json: { at: "2026-10-29T09:41", stale: false, quote: { price: 11000, change: 800, rate: 7.84, open: 10200, high: 11000, low: 10200, volume: 99, value: 9912000000, base: 10200 },
        kosdaq: { price: 900, change: -11, rate: -1.23 }, bars: [{ t: "2026-10-29T09:41", o: 10900, h: 10900, l: 10900, c: 10900, v: 1 }], kosdaq_bars: [] } }));
    await p2.clock.setFixedTime(new Date("2026-10-29T09:41:20+09:00"));
    await p2.goto(`http://127.0.0.1:${server.address().port}/#/`);
    await p2.getByPlaceholder("비밀번호", { exact: true }).fill("public-site-password");
    await p2.getByRole("button", { name: "들어가기", exact: true }).click();
    await p2.locator(".rh-p", { hasText: "11,000" }).waitFor();
    const head = await p2.evaluate(() => [document.querySelector(".rh-p b").textContent]);
    await p2.evaluate(() => { location.hash = "#/days"; });
    await p2.locator("#days-body tr").first().waitFor();
    const td = await p2.locator("#days-body tr").first().locator("td").allInnerTexts();
    assert.deepEqual([td[0], td[3], td[4], td[6]], ["2026-10-29", "11,000", ...head, "99.1"]);
    // 기간 평균은 장이 끝난 날만: 아직 쌓이는 중인 오늘 거래량(99주)이 평균을 끌어내리지 않음
    const [avgVol, want] = await p2.evaluate(() => { const n = (c) => +c.textContent.replace(/,/g, ""), v = [...document.querySelectorAll("#days-body tr")].slice(1).map((r) => n(r.cells[5]));
      return [n(document.querySelector("#days-avg tr").cells[2]), Math.round(v.reduce((a, b) => a + b, 0) / v.length)]; });
    assert.equal(avgVol, want);
    assert.equal(td[1], "11,000", "고가가 현재가보다 낮지 않음");
    // 장중 외국인·기관은 추정치라고 적어 보이고, 기간 평균에는 넣지 않음 (2026-12-28)
    assert.deepEqual([td[7], td[8], td[9]].map((t) => t.replace(/\s+/g, " ")), ["추정 +8,000", "추정 -1,200", "-"]);
    assert.doesNotMatch(await p2.locator("#days-avg").innerText(), /8,000|추정/);
    // 아래로 내려도 제목 줄은 화면 맨 위에 남고, 좌우로 밀면 칸과 함께 움직임 (2026-12-28)
    for (const [w, h] of [[1440, 500], [390, 600]]) {
      await p2.setViewportSize({ width: w, height: h });
      const look = async (y, x) => { await p2.evaluate(([top, left]) => { scrollTo(0, top); document.querySelector(".days-wrap").scrollLeft = left; }, [y, x]); await p2.waitForTimeout(150);
        return p2.evaluate(() => {
          const seen = [...document.querySelectorAll(".days-card th")].filter((t) => /^종가|^거래량/.test(t.textContent)).map((t) => [t, t.getBoundingClientRect()])
            .filter(([t, r]) => { const e = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2); return e && t.contains(e); });
          const td = document.querySelector("#days-body tr").cells;
          return seen.map(([t, r]) => { const c = td[t.cellIndex].getBoundingClientRect(); return { top: Math.round(r.top), off: Math.abs(r.left - c.left) + Math.abs(r.right - c.right) }; });
        }); };
      const y = await p2.evaluate(() => scrollY + document.querySelector("#days-body").getBoundingClientRect().top + 150);
      for (const x of w < 500 ? [0, 200] : [0]) {
        const got = await look(y, x);
        assert.ok(got.length && got.every((g) => g.top === 0 && g.off < 2), `${w}px ${x}: 제목 줄이 고정되지 않거나 칸과 어긋남 ${JSON.stringify(got)}`);
      }
      assert.ok((await look(0, 0)).every((g) => g.off < 2));
    }
    // 제목을 누르면 그 칸 기준으로 큰 값부터, 한 번 더 누르면 작은 값부터. 빈칸(-)은 늘 맨 뒤 (2026-12-28)
    await p2.setViewportSize({ width: 1440, height: 500 });
    await p2.evaluate(() => scrollTo(0, 0));
    const col = (i) => p2.evaluate((n) => [...document.querySelectorAll("#days-body tr:not(.day-more)")].map((r) => r.cells[n].textContent.trim()), i);
    const nums = (list) => list.map((t) => (t === "-" ? null : parseFloat(t.replace(/[,%+]/g, "").replace("−", "-")) || 0));
    const ordered = (list, dir) => { const v = nums(list), k = v.filter((n) => n != null); return v.slice(0, k.length).every((n, i) => n != null && (!i || dir * (n - v[i - 1]) >= 0)); };
    const headOf = (t) => p2.locator(".days-wrap thead th", { hasText: t }), widths = () => p2.evaluate(() => [...document.querySelectorAll(".days-wrap thead th")].map((t) => Math.round(t.getBoundingClientRect().width)));
    const dates = await col(0), wide = await widths();
    for (const [name, i] of [["고가", 1], ["등락", 4], ["거래량", 5], ["보도자료", 10], ["주요 공시", 12]]) {
      await p2.locator(".days-head th", { hasText: name }).click();
      assert.ok(ordered(await col(i), -1), `${name}: 큰 값부터가 아님`);
      assert.equal(await headOf(name).getAttribute("aria-sort"), "descending");
      await p2.locator(".days-head th", { hasText: name }).click();
      assert.ok(ordered(await col(i), 1), `${name}: 작은 값부터가 아님`);
      assert.equal(await headOf(name).getAttribute("aria-sort"), "ascending");
      await p2.locator(".days-head th", { hasText: name }).click();      // 세 번째는 처음 순서(최신 날짜부터)로 (2026-12-29)
      assert.deepEqual(await col(0), dates, `${name}: 세 번 눌러도 처음 순서로 안 돌아감`);
      assert.equal(await headOf(name).getAttribute("aria-sort"), null);
      assert.equal(await headOf("날짜").getAttribute("aria-sort"), "descending");
    }
    assert.deepEqual(await widths(), wide, "정렬 표시 때문에 칸이 움직이지 않음");
    // 내려 둔 채 고정된 제목을 누르면 정렬한 표의 처음부터 보임
    await p2.evaluate(() => scrollTo(0, 600));
    await p2.locator(".days-head th", { hasText: "등락" }).click();
    assert.ok(await p2.evaluate(() => { const r = document.querySelector("#days-avg tr").getBoundingClientRect(); return r.top >= 0 && r.top < 200; }), "정렬 뒤 맨 윗줄이 보임");
    await p2.locator(".days-head th", { hasText: "날짜" }).click();
    assert.deepEqual(await col(0), dates);
    await p2.locator(".days-head th", { hasText: "날짜" }).click();
    assert.deepEqual(await col(0), [...dates].reverse());
    await p2.locator(".days-head th", { hasText: "날짜" }).click();
    assert.deepEqual(await col(0), dates);
    // 폰: 제목 줄 위에서 밀어도 표가 옆으로 넘어가고, 고정된 제목을 눌러 정렬도 됨 (2026-12-28: 고정한 제목이 손가락을 가로막았음)
    const p3 = await (await browser.newContext({ viewport: { width: 390, height: 700 }, hasTouch: true, isMobile: true })).newPage(), wrong = [];
    await p3.clock.setFixedTime(new Date("2026-10-29T09:41:20+09:00"));
    await p3.goto(`http://127.0.0.1:${server.address().port}/#/days`);
    await p3.getByPlaceholder("비밀번호", { exact: true }).fill("public-site-password");
    await p3.getByRole("button", { name: "들어가기", exact: true }).click();
    await p3.locator("#days-body tr").first().waitFor();
    const cdp = await p3.context().newCDPSession(p3), touch = (type, x, y) => cdp.send("Input.dispatchTouchEvent", { type, touchPoints: x == null ? [] : [{ x, y }] });
    for (const top of [0, 500]) for (const where of ["#days-body tr:nth-child(4)", ".days-head > div"]) {
      await p3.evaluate((t) => { document.querySelector(".days-wrap").scrollLeft = 0; scrollTo(0, t); }, top);
      const y = where.startsWith("#") && top ? 300 : await p3.evaluate((q) => { const r = document.querySelector(q).getBoundingClientRect(); return r.top + r.height / 2; }, where);
      await touch("touchStart", 300, y);
      for (let i = 1; i <= 10; i++) await touch("touchMove", 300 - i * 15, y);
      await touch("touchEnd");
      const moved = await p3.waitForFunction(() => document.querySelector(".days-wrap").scrollLeft > 80, null, { timeout: 1500 }).catch(() => null);
      if (!moved) wrong.push(`${top}px 내린 곳 ${where}: 옆으로 안 밀림`);
    }
    await p3.waitForTimeout(800);      // 민 표가 관성으로 움직이는 동안 누르면 멈추기만 함 (폰도 같음)
    await p3.evaluate(() => { document.querySelector(".days-wrap").scrollLeft = 0; scrollTo(0, 500); });
    await p3.waitForTimeout(200);
    const at = await p3.evaluate(() => { const r = [...document.querySelectorAll(".days-head th")].find((t) => t.textContent.startsWith("종가")).getBoundingClientRect(); return [r.right - 15, r.top + 15]; });
    await p3.touchscreen.tap(...at);
    if (await p3.locator(".days-wrap thead th", { hasText: "종가" }).getAttribute("aria-sort") !== "descending") wrong.push("고정된 제목을 눌러도 정렬 안 됨");
    if (await p3.locator(".day-more").count()) wrong.push("제목 아래 가려진 날짜가 눌림");
    // 아이폰은 날짜 칸이 좁아 기간 버튼(1주~전체)과 한 줄에 끼면서 버튼이 눌려 안 보였음
    await p3.addStyleTag({ content: ".rec-period input { min-width: 0 !important; width: 90px !important; flex: none !important; }" });
    const tabs = await p3.evaluate(() => { const t = document.querySelector(".rec-top .rec-tabs"); return [t.clientWidth, t.scrollWidth]; });
    if (tabs[0] < tabs[1]) wrong.push(`기간 버튼이 잘림 ${tabs}`);
    assert.deepEqual(wrong, []);
    // 30분 단일가 매매: 1분봉이 전부 빈 봉이어도 거래량·고가·저가는 현재가 자료의 값 (2026-12-29: 거래량 0, 고가는 전날 종가로 나옴)
    for (const [name, t] of [["open", "09:41:20"], ["close", "15:41:00"]]) {      // 장중, 그리고 장 마감 뒤 일봉이 쌓이기 전
      root = build(name, 41, { GO_FIXTURE_LIVE_CALL: name });
      const p4 = await browser.newPage();
      await p4.clock.setFixedTime(new Date(`2026-10-29T${t}+09:00`));
      await p4.goto(`http://127.0.0.1:${server.address().port}/#/days`);
      await p4.getByPlaceholder("비밀번호", { exact: true }).fill("public-site-password");
      await p4.getByRole("button", { name: "들어가기", exact: true }).click();
      await p4.locator("#days-body tr").first().waitFor();
      const c = await p4.locator("#days-body tr").first().locator("td").allInnerTexts();
      assert.deepEqual([c[1], c[2], c[3], c[5], c[6]], ["10,150", "9,900", "10,000", "121,575", "17.7"], name);
    }
    console.log("일별 표 장중 오늘 줄 검증 통과: 바로 열어도 보임 · 열어 둔 동안 저절로 새 값 · 제목 줄 고정 · 제목 눌러 정렬");
  } finally { await browser.close(); server.close(); await fs.rm(dir, { recursive: true, force: true }); }
}
main().catch((e) => { console.error(e); process.exit(1); });
