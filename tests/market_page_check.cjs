// 시황(텔레그램) 화면: 가상 글로 만든 암호화 사이트에서 달·채널 고르기와 펼쳐 보기
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const fsSync = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const os = require("node:os");
const { execFileSync } = require("node:child_process");
const { chromium } = require("playwright");

(async () => {
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "market-page-"));
  const root = path.join(dir, "site"), password = "public-site-password";
  const venv = path.join(__dirname, "../.venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
  execFileSync(process.env.PYTHON || (fsSync.existsSync(venv) ? venv : "python3"), [path.join(__dirname, "fixtures/news_page_site.py"), root]);
  const server = http.createServer(async (req, res) => {
    try {
      const p = new URL(req.url, "http://localhost").pathname;
      const filename = path.join(root, p === "/" ? "index.html" : p);
      if (!filename.startsWith(root + path.sep)) throw new Error("invalid path");
      const body = await fs.readFile(filename);
      res.writeHead(200, { "Content-Type": ({ ".html": "text/html", ".css": "text/css", ".js": "text/javascript" })[path.extname(filename)] || "application/octet-stream" });
      res.end(body);
    } catch (_) { res.writeHead(404); res.end(); }
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const browser = await chromium.launch(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {});
  try {
    for (const width of [1280, 390]) {
      const page = await browser.newPage({ viewport: { width, height: 900 } });
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      await page.goto(`http://127.0.0.1:${server.address().port}/#/market`);
      await page.getByPlaceholder("비밀번호", { exact: true }).fill(password);
      await page.getByRole("button", { name: "들어가기", exact: true }).click();
      await page.locator(".mk-item").first().waitFor();
      assert.equal(await page.locator(".mk-item").count(), 2, "가장 최근 달(10월) 글 두 개");
      assert.match(await page.locator(".mk-list").innerText(), /검증증권 홍길동 방산 검증 리포트/, "리포트는 파일 이름을 한 줄로");
      assert.doesNotMatch(await page.locator("#mk-out").innerText(), /예전 채널 글|shStrategy/, "지금 받지 않는 채널 글은 안 보임");
      await page.locator(".mk-item summary").first().click();
      assert.match(await page.locator(".mk-body").first().innerText(), /검증 지수 반등/, "시황 본문 펼치기");
      assert.equal(await page.locator('.mk-item a[href="https://t.me/hedgecat0301/101"]').count(), 1, "원문 링크");
      await page.locator('[data-ch="report_figure_by_offset"]').click();
      await page.waitForFunction(() => document.querySelectorAll(".mk-item").length === 1);
      await page.locator('[data-ch="all"]').click();
      await page.locator("#mk-month").selectOption("2026-09");
      await page.waitForFunction(() => document.querySelector(".mk-list") && document.querySelector(".mk-list").innerText.includes("9월 마감"));
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, "가로 넘침 없음");
      assert.equal(await page.locator('.tabs a[data-route="market"][aria-current="page"]').count(), 1);
      if (width === 390) await page.screenshot({ path: process.env.SHOT || path.join(dir, "m.png") });
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log("시황 화면 검증 통과: PC·모바일 달·채널 고르기 / 본문 펼치기 / 원문 링크 / 리포트 파일 이름");
  } finally {
    await browser.close(); await new Promise((r) => server.close(r)); await fs.rm(dir, { recursive: true, force: true });
  }
})().catch((e) => { console.error(e); process.exitCode = 1; });
