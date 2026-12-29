// 단기과열종목(3거래일 단일가매매) 지정: 시작일~종료일에 사이트를 처음 열면 안내 팝업
// Usage: node tests/single_price_popup_check.cjs
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");
const { execFileSync } = require("node:child_process");
const { chromium } = require("playwright");

async function main() {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "go-single-"));
  const build = (kind) => {
    const out = path.join(dir, kind);
    execFileSync(process.env.PYTHON || "python3", [path.join(__dirname, "fixtures", "news_page_site.py"), out],
      { stdio: "inherit", env: { ...process.env, GO_FIXTURE_SINGLE: kind } });
    return out;
  };
  let root = build("1");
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
    const open = async (at, viewport) => {
      const page = await (await browser.newContext({ viewport })).newPage();
      await page.clock.setFixedTime(new Date(`${at}+09:00`));
      await page.goto(`http://127.0.0.1:${server.address().port}/#/`);
      await page.getByPlaceholder("비밀번호", { exact: true }).fill("public-site-password");
      await page.getByRole("button", { name: "들어가기", exact: true }).click();
      await page.locator(".rh-p").waitFor();
      await page.waitForTimeout(500);
      return page;
    };
    const pop = (page) => page.locator("dialog.disc-pop[open]");
    for (const [at, want] of [
      ["2026-10-27T10:00:00", null],                                        // 지정예고만 나온 날
      ["2026-10-28T21:00:00", null],                                        // 지정 공시가 나온 저녁: 아직 시작 전
      ["2026-10-29T00:10:00", ["10월 29일 (목)", "11월 2일 (월)"]],          // 시작일
      ["2026-11-01T10:00:00", ["10월 29일 (목)", "11월 2일 (월)"]],          // 사이에 낀 주말
      ["2026-11-02T21:00:00", ["10월 29일 (목)", "11월 2일 (월)"]],          // 종료일 (연장 공시는 다음 날부터)
      ["2026-11-03T09:00:00", ["11월 3일 (화)", "11월 5일 (목)"]],           // 연장
      ["2026-11-06T09:00:00", null],                                        // 끝난 다음 날
      ["2026-12-31T10:00:00", ["12월 29일 (화)", "1월 4일 (월)"]],           // 연말 휴장·새해 첫날은 거래일로 세지 않음
      ["2027-01-05T09:00:00", null],
    ]) {
      const page = await open(at, { width: 1280, height: 800 });
      if (!want) assert.equal(await pop(page).count(), 0, `${at}: 뜨면 안 됨`);
      else {
        assert.equal(await pop(page).count(), 1, `${at}: 떠야 함`);
        const text = await pop(page).innerText();
        for (const w of [...want, `단기과열종목(3거래일 단일가매매) ${at.startsWith("2026-11-03") ? "지정 연장" : "지정"}`]) assert.ok(text.includes(w), `${at}: ${w} 없음\n${text}`);
      }
      // 원문을 읽어 둔 공시(10/28)는 그 내용 그대로, 못 읽은 공시는 제목·기간만
      if (want) assert.equal(/시장조치 내용\s+원문에서 읽은 <시장조치>\s+투자유의사항\s+첫째 유의사항\s+둘째 유의사항/.test(await pop(page).innerText()), want[0] === "10월 29일 (목)", at);
      assert.equal(await page.locator("#single-bar button").isVisible(), !!want, `${at}: 안내 줄`);
      await page.context().close();
    }
    // 한 번 본 사람에게는 새로고침해도, 다음 날 새로 접속해도 다시 안 뜸. 연장 공시는 새 안내라 한 번 더 뜸
    const page = await open("2026-10-29T10:00:00", { width: 390, height: 800 });
    if (process.env.SHOT) await page.screenshot({ path: process.env.SHOT });
    const box = await pop(page).boundingBox();
    assert.ok(box.x >= 0 && box.x + box.width <= 390, "폰 화면 안에 들어감");
    await pop(page).getByRole("button", { name: "확인", exact: true }).click();
    assert.equal(await pop(page).count(), 0);
    // 안내 줄은 주가 기록·일별 표·뉴스 어디로 가도 그대로 있고, 누르면 팝업이 다시 뜸
    const bar = page.locator("#single-bar button");
    for (const h of ["#/pr", "#/days", "#/"]) {
      await page.evaluate((x) => { location.hash = x; }, h);
      await page.waitForTimeout(500);
      assert.match(await bar.innerText(), /단기과열종목\(3거래일 단일가매매\) 지정\s+10\/29 ~ 11\/2/, h);
      assert.equal(await pop(page).count(), 0, `${h}: 메뉴를 옮겨도 다시 안 뜸`);
      if (process.env.SHOT) await page.screenshot({ path: process.env.SHOT.replace(".png", `-${h.slice(2) || "home"}.png`) });
      await bar.click();
      assert.equal(await pop(page).count(), 1, `${h}: 누르면 다시 보임`);
      await pop(page).getByRole("button", { name: "확인", exact: true }).click();
    }
    await page.reload();
    await page.locator(".rh-p").waitFor();
    await page.waitForTimeout(500);
    assert.equal(await pop(page).count(), 0, "새로고침에는 다시 안 뜸");
    const again = await page.context().newPage();
    for (const [at, n] of [["2026-10-30T11:00:00", 0], ["2026-11-03T09:00:00", 1], ["2026-11-04T09:00:00", 0]]) {
      await again.clock.setFixedTime(new Date(`${at}+09:00`));
      await again.goto("about:blank");
      await again.goto(page.url());
      await again.locator(".rh-p").waitFor();
      await again.waitForTimeout(500);
      assert.equal(await pop(again).count(), n, `다시 접속 ${at}`);
    }
    // 임시 공휴일(10/30)이 생기면 코드를 고치지 않아도 종료일·연장 종료일이 하루씩 밀림
    root = build("holiday");
    const late = await open("2026-11-02T10:00:00", { width: 1280, height: 800 });
    const text = await pop(late).innerText();
    for (const w of ["10월 29일 (목)", "11월 3일 (화)"]) assert.ok(text.includes(w), `임시 공휴일: ${w} 없음\n${text}`);
    console.log("단기과열 안내 팝업 검증 통과: 시작일~종료일·연장·연말 휴장·처음 한 번만");
  } finally { await browser.close(); server.close(); await fs.rm(dir, { recursive: true, force: true }); }
}
main().catch((e) => { console.error(e); process.exit(1); });
