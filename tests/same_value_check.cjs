// 같은 날의 같은 값은 어느 화면에서 봐도 같은 숫자: 가격·등락·KOSDAQ·고가·저가·소식 건수 (2026-12-25)
// Usage: node tests/same_value_check.cjs
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");
const { execFileSync } = require("node:child_process");
const { chromium } = require("playwright");

async function main() {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "go-same-value-")), root = path.join(dir, "site");
  execFileSync(process.env.PYTHON || "python3", [path.join(__dirname, "fixtures", "news_page_site.py"), root],
    { stdio: "inherit", env: { ...process.env, GO_FIXTURE_LIVE_DAY: "1" } });
  const server = http.createServer(async (req, res) => {
    try {
      const p = new URL(req.url, "http://x").pathname, f = path.join(root, p.endsWith("/") ? `${p}index.html` : p);
      const body = await fs.readFile(f);
      res.writeHead(200, { "Content-Type": { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css" }[path.extname(f)] || "application/octet-stream" });
      res.end(body);
    } catch (_) { res.writeHead(404); res.end(); }
  });
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const browser = await chromium.launch();
  const failed = [];
  const check = async (name, f) => { try { await f(); } catch (e) { failed.push(name); console.error(`✗ ${name}\n${e.message}\n`); } };
  try {
    const page = await browser.newPage({ reducedMotion: "reduce" });
    // 현재가 11,000원인데 마지막 1분봉은 10,900원 (1분봉은 1분마다라 늘 조금 늦음)
    const live = { at: "2026-10-29T09:41", stale: false, quote: { price: 11000, change: 800, rate: 7.84, open: 10200, high: 11050, low: 10150, volume: 99, base: 10200 },
      kosdaq: { price: 900, change: -11, rate: -1.23 }, bars: [{ t: "2026-10-29T09:41", o: 10900, h: 10900, l: 10900, c: 10900, v: 1 }], kosdaq_bars: [] };
    await page.route("https://go-relay.test.workers.dev/**", (r) => r.fulfill({ status: 200, headers: { "access-control-allow-origin": "*", "access-control-allow-headers": "*" }, json: live }));
    // 10/22 보도자료와 같은 내용을 한 매체가 다음 날(10/23) 실은 것으로
    await page.addInitScript(() => { const parse = JSON.parse; JSON.parse = (...a) => {
      const v = parse(...a), x = v && Array.isArray(v.items) && v.items.find((i) => i.id === "2001" && i.related);
      if (x) Object.assign(x.related[x.related.length - 1], { ts: "2026-10-23T09:30", url: "https://example.org/next" });
      return v; }; });
    await page.clock.install({ time: new Date("2026-10-29T09:41:20+09:00") });
    await page.goto(`http://127.0.0.1:${server.address().port}/#/`);
    await page.getByPlaceholder("비밀번호", { exact: true }).fill("public-site-password");
    await page.getByRole("button", { name: "들어가기", exact: true }).click();
    await page.locator(".rh-p", { hasText: "11,000" }).waitFor();
    const text = async (q) => (await page.locator(q).first().innerText()).replace(/\s+/g, " ").trim();
    const goDay = async (d) => { await page.evaluate((x) => { const j = document.querySelector("[data-jump]"); j.value = x; j.dispatchEvent(new Event("change", { bubbles: true })); }, d); };
    const modal = async (d) => {
      await page.evaluate((x) => { const b = document.createElement("button"); b.dataset.daychart = x; document.body.append(b); b.click(); b.remove(); }, d);
      await page.locator(".dm-sub").waitFor(); const t = await text(".dm-sub"); await page.keyboard.press("Escape"); return t; };

    await check("뉴스의 '그날 주가' 창 = 첫 화면 (가격·등락·기준가·최고·최저)", async () => {
      const nums = (t) => t.match(/[\d,]+원|[+−][\d.]+%/g);
      const head = nums(await text(".rh-s")), m = nums(await modal("2026-10-29"));      // 머리: 기준가 가격 최고(원,%) 최저(원,%)
      assert.deepEqual(m, [head[0], head[1], "+7.84%", head[3], head[5]]);
    });
    await check("장중 하루 창 = 첫 화면", async () => {
      await page.locator("[data-head].is-click").click({ position: { x: 400, y: 6 } });
      await page.locator("#drawer-body .facts").waitFor();
      const t = await text("#drawer-body");
      await page.keyboard.press("Escape");
      assert.match(t, /\+7\.84%[\s\S]*기준가 10,200원[\s\S]*11,000원[\s\S]*장중 최고 · 최저 \+8\.33% · −0\.49%/);
    });
    await check("가격은 그대로고 KOSDAQ만 바뀌어도 차트 아래 숫자 = 첫 화면 머리", async () => {
      await page.locator('.rec-tabs [data-range="1m"]').click();
      await page.locator(".rec-day-head").waitFor();
      live.kosdaq = { price: 905, change: -6, rate: -0.66 };
      await page.clock.runFor(16000);
      await page.waitForFunction(() => document.querySelector(".rh-kq").textContent.includes("0.66"));
      await page.waitForTimeout(300);
      assert.match(await text(".rec-day-head"), /KOSDAQ −0\.66%/);
      assert.match(await text(".rc-info"), /905\.00 −0\.66%/);
    });
    // 소식 건수: 일별 표 = 소식 칸 = 차트 아래, 눌러서 간 뉴스 목록에도 그 기사가 있음
    await page.evaluate(() => { location.hash = "#/days"; });
    await page.locator("#days-body tr").first().waitFor();
    const table = Object.fromEntries(await page.locator("#days-body tr").evaluateAll((xs) => xs.map((x) => [x.cells[0].innerText, [10, 12, 11].map((i) => +x.cells[i].innerText || 0)])));
    assert.deepEqual([table["2026-10-22"], table["2026-10-23"]], [[7, 0, 0], [1, 0, 0]]);
    for (const d of ["2026-10-22", "2026-10-23"]) {
      await page.evaluate(() => { location.hash = "#/"; });
      await page.locator("#rec-head [data-jump]").waitFor();
      await goDay(d);
      await page.locator('.rec-tabs [data-range="1m"]').click();
      await goDay(d);
      await check(`${d} 소식 칸 건수 = 일별 표`, async () => assert.deepEqual((await text("#q-news")).match(/\d+/g).map(Number), table[d]));
      await check(`${d} 소식 칸에 기사가 빠짐없이 모두`, async () => assert.equal(await page.locator("#q-news-list .tn-item").count(), table[d].reduce((x, y) => x + y)));
      await check(`${d} 차트 아래 건수 = 일별 표`, async () => assert.match(await text(".rc-info"), new RegExp(`보도자료 ${table[d][0]}$`)));
      await check(`${d} 건수를 누르면 그 기사가 목록에`, async () => {
        await page.locator('#q-news [data-go="pr"]').click();
        await page.locator("#art-list li").first().waitFor();
        await page.waitForFunction(() => !document.querySelector("#art-list .loading"));
        assert.equal(await page.locator('#art-list button[data-id="2001"]').count(), 1);
      });
    }
    // 날짜를 골라 뉴스로 오면 늘 기사 그래프부터 (겹쳐 보기는 [← 전체 기사 보기]를 눌렀을 때만)
    for (const [d, go, id] of [["2026-10-21", "ext", "2004"], ["2026-10-15", "disc", "d20261015000901"], ["2026-10-15", "pr", "2003"]]) {
      await check(`${d} ${go}를 누르면 그 구분의 기사 그래프`, async () => {
        await page.evaluate(() => { location.hash = "#/"; });
        await page.locator("#rec-head [data-jump]").waitFor();
        await goDay(d);
        await page.locator(`#q-news [data-go="${go}"]`).click();
        await page.locator("#pr-close").waitFor({ timeout: 3000 });
        assert.equal(await page.locator('#art-list button[aria-current="true"]').getAttribute("data-id"), id);
        assert.equal(await page.locator(`#art-cat button[data-v="${go}"]`).getAttribute("aria-pressed"), "true");
      });
    }
    await check("탭을 바꾸면 맨 위 기사, 전체 기사 보기를 누르면 겹쳐 보기 (조건을 바꿔도 그대로)", async () => {
      await page.locator("#art-day button").click({ timeout: 3000 });
      await page.locator('#art-cat button[data-v="ext"]').click();
      await page.locator("#pr-close").waitFor({ timeout: 3000 });
      assert.equal(await page.locator("#art-list button").first().getAttribute("aria-current"), "true");
      await page.locator("#pr-close").click();
      await page.locator("#pr-detail .rx-ov").waitFor();
      await page.locator("#art-q").fill("충북");
      assert.equal(await page.locator("#pr-close").count(), 0);
      await page.locator("#art-q").fill("");
      await page.locator('#art-cat button[data-v="pr"]').click();
      await page.locator("#pr-close").waitFor({ timeout: 3000 });
    });
  } finally { await browser.close(); server.close(); await fs.rm(dir, { recursive: true, force: true }); }
  if (failed.length) throw new Error(`${failed.length}곳이 어긋남`);
  console.log("같은 값 검증 통과: 가격·등락·KOSDAQ·최고·최저·소식 건수가 화면마다 같음");
}
main().catch((e) => { console.error(e.message); process.exit(1); });
