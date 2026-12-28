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
  const build = (name, minutes) => {
    const out = path.join(dir, name);
    execFileSync(process.env.PYTHON || "python3", [path.join(__dirname, "fixtures", "news_page_site.py"), out],
      { stdio: "inherit", env: { ...process.env, GO_FIXTURE_LIVE_DAY: "1", GO_FIXTURE_LIVE_MINUTES: String(minutes) } });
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
    console.log("일별 표 장중 오늘 줄 검증 통과: 바로 열어도 보임 · 열어 둔 동안 저절로 새 값 · 제목 줄 고정 · 제목 눌러 정렬");
  } finally { await browser.close(); server.close(); await fs.rm(dir, { recursive: true, force: true }); }
}
main().catch((e) => { console.error(e); process.exit(1); });
