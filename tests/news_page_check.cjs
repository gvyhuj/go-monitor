// News page (뉴스 반응 merged into the list): one set of filters, reaction values in the list,
// one chart on the right — overview of the listed articles, or the selected article with the others and median overlaid.
// Usage: node tests/news_page_check.cjs [SITE_DIR]   (without SITE_DIR a synthetic site is built by tests/fixtures/news_page_site.py)
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const fsSync = require("node:fs");
const http = require("node:http");
const os = require("node:os");
const path = require("node:path");
const { execFileSync } = require("node:child_process");
const { chromium } = require("playwright");

const PASSWORD = "public-site-password";

function python() {
  if (process.env.PYTHON) return process.env.PYTHON;
  const venv = path.join(__dirname, "..", ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
  return fsSync.existsSync(venv) ? venv : "python3";
}

async function siteRoot() {
  if (process.argv[2]) return { root: path.resolve(process.argv[2]), cleanup: async () => {} };
  const dir = await fs.mkdtemp(path.join(os.tmpdir(), "go-news-page-"));
  const root = path.join(dir, "site");
  execFileSync(python(), [path.join(__dirname, "fixtures", "news_page_site.py"), root], { stdio: "inherit" });
  return { root, cleanup: () => fs.rm(dir, { recursive: true, force: true }) };
}

async function main() {
  const { root, cleanup } = await siteRoot();
  const server = http.createServer(async (request, response) => {
    try {
      const pathname = decodeURIComponent(new URL(request.url, "http://localhost").pathname);
      const filename = path.resolve(root, `.${pathname}${pathname.endsWith("/") ? "index.html" : ""}`);
      if (!filename.startsWith(root + path.sep)) throw new Error("잘못된 경로");
      const mime = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css" };
      const body = await fs.readFile(filename);     // 먼저 읽음: 폴더 등 실패면 404 (머리글을 두 번 쓰지 않게)
      response.writeHead(200, { "Content-Type": mime[path.extname(filename)] || "application/octet-stream" });
      response.end(body);
    } catch (_) { response.writeHead(404); response.end(); }
  });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const base = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch(process.env.PW_CHANNEL ? { channel: process.env.PW_CHANNEL } : {});
  try {
    for (const [width, height] of [[1280, 900], [390, 844]]) {
      const page = await browser.newPage({ viewport: { width, height }, reducedMotion: "reduce" });   // 움직임 없이 값 검사 (움직임은 아래 따로)
      await page.addInitScript(() => { const parse = JSON.parse; JSON.parse = (...a) => { const v = parse(...a), r = v && Array.isArray(v.items) && v.items.find((x) => x.id === "2001" && x.event_id); if (r) window.__eid = r.event_id; return v; }; });
      await page.addInitScript(() => { window.__opened = []; window.open = (u) => { window.__opened.push(u); return null; }; });   // GitHub 창 대신 주소만 기록
      await page.clock.setFixedTime(new Date("2026-10-29T12:00:00+09:00"));   // '최근 1년' 조건 기준
      const errors = [];
      page.on("pageerror", (error) => errors.push(error.message));
      await page.goto(`${base}/#/pr`);
      await page.getByPlaceholder("비밀번호", { exact: true }).fill(PASSWORD);
      await page.getByRole("button", { name: "들어가기", exact: true }).click();
      const list = page.locator("#art-list button[data-id]");
      await list.first().waitFor();

      // 뉴스 기본 진입: 가장 최근 보도자료가 선택되고 상세가 열림 (PC·모바일).
      await page.locator("#pr-close").waitFor();
      assert.equal(await page.evaluate(() => location.hash), "#/pr/2001");
      assert.equal(await page.locator('#art-list button[aria-current="true"]').getAttribute("data-id"), "2001");
      assert.match(await page.locator("#pr-detail").innerText(), /광학미러 공급 계약 체결/);
      if (width > 700) {
        const row = page.locator('#art-list button[data-id="2002"]');
        const before = await row.boundingBox();
        await row.hover();
        assert.deepEqual(await row.boundingBox(), before, "기사 hover로 위치·크기가 바뀌지 않음");
        assert.equal(await row.evaluate((el) => getComputedStyle(el).boxShadow), "none");
        assert.equal(await page.locator('#art-list button[data-id="2001"]').getAttribute("aria-current"), "true");
        await page.mouse.move(0, 0);
      }
      await page.locator("#pr-close").click();
      assert.equal(await page.evaluate(() => location.hash), "#/pr");

      // One page: no separate 뉴스 반응 view; '회사 발표' articles are in 자사 보도자료.
      assert.deepEqual(await page.locator(".view-seg a").allInnerTexts(), ["목록", "대시보드"]);
      // README 탭 없음, 맨 아래 출처 문구·로그아웃 없음
      assert.deepEqual(await page.locator(".tabs a").allInnerTexts(), ["주가 기록", "뉴스"]);
      assert.equal((await page.locator("#foot").innerText()).trim(), "");
      assert.deepEqual((await list.evaluateAll((xs) => xs.map((x) => x.dataset.id))).sort(), ["2001", "2002", "2003"]);
      // 목록 숫자는 기본 +60분, 겹쳐 보기의 +30분을 누르면 목록도 +30분으로
      assert.match(await page.locator('#art-list button[data-id="2001"] .al-rx').innerText(), /^−2\.\d\d%\s*\+60분$/);
      await page.locator('#pr-detail .rx-ov-tools button[data-h="30"]').click();
      assert.match(await page.locator('#art-list button[data-id="2001"] .al-rx').innerText(), /^−1\.\d\d%\s*\+30분$/);
      await page.locator('#pr-detail .rx-ov-tools button[data-h="60"]').click();

      // Nothing selected: the right side is the overview of exactly the listed articles (median line).
      await page.locator("#pr-detail .rx-ov").waitFor();
      assert.match(await page.locator("#rx-n").innerText(), /대상 3건/);
      assert.ok(await page.locator("#rx-plot .rx-avg").count() > 0, "중앙값 선");
      assert.match(await page.locator("#rx-cards").innerText(), /\+60분 중앙값/);
      assert.doesNotMatch(await page.locator("#rx-cards").innerText(), /오른 \/ 내린|평균/);
      assert.equal(await page.locator("#rx-vskq").count(), 0, "KOSDAQ 빼고 보기 없음");

      // Sorting by reaction and the conditions apply to the list and the overview together.
      assert.deepEqual(await page.locator("#art-sort option").allInnerTexts(), ["최신순", "많이 오른 순", "많이 내린 순"]);
      await page.locator("#art-sort").selectOption("down");
      assert.equal(await list.first().getAttribute("data-id"), "2001");
      await page.locator("#art-sort").selectOption("up");
      assert.equal(await list.first().getAttribute("data-id"), "2002");
      await page.locator("#art-cond").click();
      assert.deepEqual(await page.locator('#art-pop button[data-ck="range"]').allInnerTexts(), ["전체", "3달", "6달", "1년", "직접 고르기"]);
      // 위 요약 칸은 조건을 따라감 (기본 1년, 이름도 1년)
      assert.match(await page.locator("#pr-score").innerText(), /기준\s*최근 1년\s*자사 보도자료 · 2025-10-29 ~ 2026-10-29[\s\S]*한 달 평균[\s\S]*한 건당 실린 매체[\s\S]*전체\s*3건\s*매체 기사 합계 10개/);
      await page.locator('#art-pop button[data-ck="mode"][data-cv="late"]').click();
      assert.equal(await list.count(), 0);
      assert.match(await page.locator("#pr-score").innerText(), /15시 이후[\s\S]*전체\s*0건/);
      // 기간을 3달·직접 고르기로 바꾸면 이름과 숫자가 따라감
      await page.locator('#art-pop button[data-ck="mode"][data-cv="all"]').click();
      await page.locator('#art-pop button[data-ck="range"][data-cv="92"]').click();
      assert.match(await page.locator("#pr-score").innerText(), /기준\s*최근 3달\s*자사 보도자료 · 2026-07-29 ~ 2026-10-29[\s\S]*전체\s*3건/);
      await page.locator('#art-pop button[data-ck="range"][data-cv="custom"]').click();
      await page.locator("#art-from").fill("2026-10-16"); await page.locator("#art-from").dispatchEvent("change");
      await page.locator("#art-to").fill("2026-10-22"); await page.locator("#art-to").dispatchEvent("change");
      assert.match(await page.locator("#pr-score").innerText(), /기준\s*직접 고른 기간\s*자사 보도자료 · 2026-10-16 ~ 2026-10-22[\s\S]*전체\s*2건/);
      await page.locator('#art-pop button[data-ck="range"][data-cv="365"]').click();
      await page.locator('#art-pop button[data-ck="mode"][data-cv="all"]').click();
      assert.equal(await list.count(), 3);
      await page.keyboard.press("Escape");
      assert.equal(await page.locator("#art-pop").isHidden(), true, "Esc로 조건 창 닫힘");
      await page.locator("#art-sort").selectOption("time");

      // 고르면 오른쪽에 그 기사의 공개 뒤 1시간만 (이 종목·KOSDAQ, 다른 기사·중앙값·전후 5거래일 없음, 2026-11-16)
      await page.locator('#art-list button[data-id="2001"]').click();
      await page.locator("#pr-detail .pr-title").filter({ hasText: "광학미러 공급 계약 체결" }).waitFor();
      assert.equal(await page.evaluate(() => location.hash), "#/pr/2001");
      assert.equal(await page.locator('#art-list button[data-id="2001"]').getAttribute("aria-current"), "true");
      assert.equal(await page.locator("#pr-detail [data-rxr], #rx-cmp").count(), 0);
      await page.locator("#pr-detail .rx-chart canvas").first().waitFor();
      assert.equal(await page.locator("#pr-close").innerText(), "← 전체 기사 보기");
      assert.equal(await page.getByText("AI에게").count(), 0, "AI에게 묻기는 없음");
      assert.equal(await page.locator("#rx-tab-note").innerText(), "", "공개 직후 탭 아래 안내 문장 없음");
      assert.match(await page.locator("#pr-cards").innerText(), /\+30분[\s\S]*\+60분[\s\S]*시장 대비 \+60분/);
      assert.doesNotMatch(await page.locator("#pr-cards").innerText(), /중앙값/);
      assert.doesNotMatch(await page.locator("#pr-cards").innerText(), /KOSDAQ/, "코스닥 값은 '코스닥과 비교' 표에만");
      assert.match(await page.locator("#pr-detail .obs-fold > summary", { hasText: "코스닥과 비교" }).first().innerText(), /코스닥과 비교/);
      // '수정' 메뉴: 여러 개 고르기·기사 등록·고른 기사의 목록에서 삭제
      assert.equal(await page.locator(".art-more > summary").innerText(), "수정 ▾");
      assert.equal(await page.locator(".art-more-menu #art-hide").textContent(), "목록에서 삭제");
      assert.deepEqual(await page.evaluate(() => [...document.querySelectorAll("#pr-cards small, #pr-cards strong")]
        .filter((e) => e.scrollWidth > e.clientWidth + 1 || e.getBoundingClientRect().right > e.parentElement.getBoundingClientRect().right + 1).map((e) => e.textContent)), [], "카드 글자가 잘리지 않음");
      // 접는 항목 없음: 유사 사건 칸도 없앰 (2026-11-16)
      assert.deepEqual(await page.locator("#pr-detail .obs-folds > .obs-fold").count(), 0);
      assert.equal(await page.locator("#pr-detail").getByText("유사 사건").count(), 0);
      // 관련 기사는 그래프 아래에 항상 펼쳐지고 제목은 원문으로 연결.
      const related = page.locator("#related-articles");
      assert.equal(await related.isVisible(), true);
      assert.deepEqual(await page.locator("#pr-detail").evaluate((el) => {
        const s = getComputedStyle(el);
        return [s.maxHeight, s.overflowY, s.position];
      }), ["none", "visible", "static"], "상세 내부 스크롤 없이 페이지 전체로 읽음");
      assert.equal(await related.locator("li").count(), 8);
      assert.equal(await page.locator("#related-articles-title").innerText(), "관련 기사 8개");
      assert.equal(await page.locator("#pr-detail .pr-meta").count(), 0, "기사의 언론사·공개 시각·기사 열기 줄 제거");
      assert.equal(await page.locator(".pr-detail-actions .pr-daychart").count(), 1);
      assert.equal(await page.locator(".pr-detail-actions #pr-close").count(), 1);
      assert.equal(await page.locator(".obs-cta").count(), 0);
      assert.match(await page.locator('#art-list button[data-id="2001"]').innerText(), /같은 내용 기사 8개/);
      assert.equal(await related.locator("xpath=ancestor::details").count(), 0);
      assert.equal(await related.locator("li").count(), await page.locator("#outlets-pop .outlet-list li").count());
      assert.deepEqual(await related.locator("li a").evaluateAll((xs) => xs.map((a) => [a.getAttribute("href"), a.target])),
        await page.locator("#outlets-pop .outlet-list li a").evaluateAll((xs) => xs.map((a) => [a.getAttribute("href"), a.target])));
      // 날짜·언론사와 행의 여백까지 하나의 원문 링크로 동작.
      const firstRow = related.locator("li").first();
      assert.equal(await firstRow.locator("a .related-article-meta").count(), 1);
      assert.equal(await firstRow.evaluate((li) => Math.round(li.clientWidth - li.querySelector("a").getBoundingClientRect().width)), 0);
      await page.context().route("https://example.org/**", (route) => route.fulfill({ status: 200, body: "test article" }));
      for (const link of [firstRow.locator(".related-article-meta"), page.locator("#pr-detail .pr-title a")]) {
        const popupPromise = page.waitForEvent("popup");
        await link.click();
        const articlePopup = await popupPromise;
        await articlePopup.waitForLoadState();
        assert.equal(articlePopup.url(), "https://example.org/2001");
        await articlePopup.close();
      }
      // '수정' 메뉴 → 실은 매체 · 같은 내용 합치기 팝업
      if (width > 700) {
        await page.locator(".art-more > summary").click();
        await page.locator("#art-outlets").click();
        await page.locator("#outlets-pop .outlet-list li").first().waitFor();
        assert.match(await page.locator("#outlets-pop").innerText(), /이 기사를 실은 매체 · 같은 내용 합치기[\s\S]*검증일보/);
        assert.equal(await page.locator(".art-more").evaluate((x) => x.open), false, "메뉴는 닫힘");
        await page.keyboard.press("Escape");
        assert.equal(await page.locator("#outlets-pop").isVisible(), false);
        // 수정·엑셀로는 조건·정렬과 같은 높이, 오른쪽 끝
        const hs = await page.evaluate(() => ["#art-cond", "#art-sort", ".art-more > summary"].map((q) => Math.round((q === "#art-sort" ? document.querySelector(q).closest("label") : document.querySelector(q)).getBoundingClientRect().height)));
        assert.ok(Math.max(...hs) - Math.min(...hs) <= 1, `높이 ${hs}`);
        const right = await page.evaluate(() => { const c = document.querySelector("#art-cat").closest(".controls").getBoundingClientRect().right; return c - document.querySelector(".art-more").getBoundingClientRect().right; });
        assert.ok(right < 2, `수정 메뉴가 오른쪽 끝 (${right}px)`);
      }

      // Old 뉴스 반응 links open the same article in the list.
      await page.locator("#pr-close").click();
      assert.equal(await page.evaluate(() => location.hash), "#/pr");
      await page.locator("#pr-detail .rx-ov").waitFor();
      // 겹쳐 보기: 중앙값·평균 문장 없음, 목록에 마우스를 올리면 그 기사 선 강조 + 제목
      assert.doesNotMatch(await page.locator("#rx-sum").innerText(), /중앙값|오른 \d/);
      await page.locator('#art-list button[data-id="2002"]').hover();
      assert.equal(await page.locator('#rx-plot g.rx-g.is-hot').getAttribute("data-id"), "2002");
      assert.match(await page.locator("#rx-hover").innerText(), /3분기 실적 설명회 개최/);
      await page.mouse.move(5, 5);
      assert.equal(await page.locator('#rx-plot g.rx-g.is-hot').count(), 0);
      // 전체로 간 뒤: 설명은 접혀 있고, '← 방금 본 기사'로 돌아감
      assert.equal(await page.locator("#rx-sum details.rx-sum-more").evaluate((x) => x.open), false);
      assert.match(await page.locator("#rx-sum details.rx-sum-more > summary").innerText(), /계산 기준 자세히 보기/);
      assert.match(await page.locator(".pr-back-title").innerText(), /광학미러 공급 계약 체결/);
      await page.locator("#pr-back").click();
      await page.locator("#pr-detail .pr-title").filter({ hasText: "광학미러 공급 계약 체결" }).waitFor();
      assert.equal(await page.evaluate(() => location.hash), "#/pr/2001");
      await page.locator("#pr-close").click();
      await page.locator("#pr-detail .rx-ov").waitFor();
      const eid = await page.evaluate(() => window.__eid);
      assert.match(eid, /^ne-[0-9a-f]+$/);
      await page.goto(`${base}/#/react/event/${eid}`);
      await page.locator("#pr-detail .pr-title").filter({ hasText: "광학미러 공급 계약 체결" }).waitFor();
      assert.equal(await page.evaluate(() => location.hash), "#/pr/2001");
      await page.goto(`${base}/#/react`);
      await page.locator("#pr-close").waitFor();
      assert.equal(await page.evaluate(() => location.hash), "#/pr/2001");

      // 시각 고치기는 수정 메뉴에서 동작하고, 카드 3개는 줄을 꽉 채움.
      await page.goto(`${base}/#/pr/2003`);
      await page.locator("#pr-detail .pr-title").filter({ hasText: "반도체 장비용 렌즈 수주" }).waitFor();
      assert.equal(await page.locator("#pr-detail .pr-meta").count(), 0);
      assert.match(await page.locator("#pr-detail .intraday-box .vb-head").innerText(), /13:10 공개부터/, "머리 글과 그래프 기준 시각이 같음");
      assert.equal(await page.locator(".art-more-menu [data-time-open]").textContent(), "시각 고치기");
      await page.locator(".art-more > summary").click();
      await page.locator(".art-more-menu [data-time-open]").click();
      assert.equal(await page.locator("#pr-detail [data-time-form]").isVisible(), true);
      assert.equal(await page.locator(".art-more").evaluate((el) => el.open), false);
      await page.locator("#pr-detail [data-time-form]").evaluate((el) => el.hidden = true);
      await page.locator(".pr-detail-actions .pr-daychart").click();
      await page.waitForFunction(() => !document.querySelector("#day-modal").hidden);
      // 1일 차트에 마우스를 올리면 시각·시세·거래량 말풍선 (거래량 칸에는 숫자 눈금 없음, 2026-11-16)
      const dayBox = await page.locator("#day-modal canvas").first().boundingBox();
      await page.mouse.move(dayBox.x + dayBox.width * 0.3, dayBox.y + 60);
      await page.locator("#day-modal .pv-tip:not([hidden])").waitFor();
      assert.match(await page.locator("#day-modal .pv-tip").innerText(), /^\d\d:\d\d\n시세 [\d,]+원[\s\S]*거래량 [\d,]+/);
      await page.keyboard.press("Escape");
      assert.equal(await page.locator("#day-modal").isVisible(), false);
      await page.locator("#pr-cards > div").first().waitFor();
      const cardGap = await page.evaluate(() => { const g = document.querySelector("#pr-cards"), c = [...g.children];
        return g.getBoundingClientRect().right - Math.max(...c.map((x) => x.getBoundingClientRect().right)); });
      assert.ok(cardGap < 2, `카드 오른쪽 빈 공간 ${cardGap}px`);
      const cardH = await page.evaluate(() => document.querySelector("#pr-cards > div").getBoundingClientRect().height);
      assert.ok(cardH < (width > 700 ? 45 : 64), `카드 높이 ${cardH}px (넓으면 한 줄, 좁으면 이름 위·값 아래)`);
      const hs = await page.evaluate(() => [...document.querySelectorAll("#pr-cards > div")].map((x) => Math.round(x.getBoundingClientRect().height)));
      assert.equal(new Set(hs).size, 1, `카드 높이가 모두 같음 ${hs}`);
      // 선행 공시: 이름이 보이고, 누르면 팝업으로 공시 내용
      assert.match(await page.locator("#pr-detail .lead-disc").innerText(), /선행 공시\s*단일판매ㆍ공급계약체결[\s\S]*13:02 접수 · 기사보다 8분 먼저/);
      await page.locator("#lead-disc-open").click();
      const pop = page.locator("#disc-pop");
      await pop.waitFor();
      assert.match(await pop.innerText(), /단일판매ㆍ공급계약체결[\s\S]*접수[\s\S]*13:02[\s\S]*DART에서 원문 보기/);
      await page.keyboard.press("Escape");
      assert.equal(await pop.isVisible(), false, "Esc로 팝업 닫힘");
      assert.equal(await page.evaluate(() => location.hash), "#/pr/2003", "팝업은 기사 화면을 떠나지 않음");
      // 공시 화면: 제목을 누르면 원문. 따로 있던 'DART에서 원문 보기' 링크는 없음 (2026-12-29)
      await page.goto(`${base}/#/pr/d20261015000901`);
      const discTitle = page.locator("#pr-detail .pr-title", { hasText: "단일판매ㆍ공급계약체결" });
      await discTitle.waitFor();
      assert.deepEqual(await discTitle.locator("a").evaluateAll((e) => e.map((x) => [x.href, x.target])),
        [["https://dart.fss.or.kr/dsaf001/main.do?rcpNo=20261015000901", "_blank"]]);
      assert.equal(await page.locator("#pr-detail .pr-meta a").count(), 0);
      assert.match(await page.locator("#pr-detail .pr-meta").innerText(), /13:02 접수/);
      // 차트 버튼은 기사처럼 오른쪽 위에: 제출인·날짜 글 길이에 따라 자리가 달라지지 않게 (2026-12-29)
      assert.equal(await page.locator(".pr-detail-actions .pr-daychart").count(), 1);
      assert.equal(await page.locator(".pr-detail-actions #pr-close").count(), 1);

      // 일별 표: 위 카드 줄 없이 고른 기간 한 줄 + 표 (기간 요약 카드·순매수 합계 줄은 뺌, 2026-12-25)
      await page.goto(`${base}/#/days`);
      await page.locator("#days-body tr").first().waitFor();
      assert.equal(await page.locator("#hero").isHidden(), true);
      assert.doesNotMatch(await page.locator(".days-card").innerText(), /거래일/, "거래일 수는 안 적음");
      assert.doesNotMatch(await page.locator("#view").innerText(), /기간 최고|시장 대비|기간 소식|순매수 합계|평균 거래량/);
      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), 0);
      assert.equal(await page.getByText("엑셀").count(), 0, "일별 표에 엑셀 없음");
      // 일별 표 조절 줄: 기간 탭·등락 고르기의 세로 가운데가 맞음 (기간 탭만 위로 뜨던 문제, 2026-11-17)
      if (width > 700) {
        const mids = await page.evaluate(() => [".rec-top .rec-tabs button", ".rec-top .dash-seg a"]
          .map((q) => { const r = document.querySelector(q).getBoundingClientRect(); return Math.round(r.top + r.height / 2); }));
        assert.ok(Math.max(...mids) - Math.min(...mids) <= 1, `세로 가운데 ${mids.join(", ")}`);
      }
      // [차트][일별 표]는 따로 한 줄을 쓰지 않고 기간 버튼 줄 왼쪽 끝에. 두 화면에서 같은 자리라 마우스를 옮기지 않고 오감 (2026-12-26)
      const segAt = async () => { await page.locator(".dash-seg").waitFor(); return page.evaluate(() => { const r = document.querySelector(".dash-seg").getBoundingClientRect(), t = document.querySelector(".rec-top .rec-tabs").getBoundingClientRect(), c = document.querySelector(".rec-card").getBoundingClientRect();
        return { at: [Math.round(r.left), Math.round(r.top)], card: Math.round(c.top), row: r.top < t.bottom && t.top < r.bottom && r.right <= t.left, tabs: innerWidth > 700 ? Math.round(t.right) : 0, end: Math.round(r.left - c.left) < 30, first: document.querySelector("main .wrap").firstElementChild.firstElementChild.getBoundingClientRect().top >= c.top - 1 }; }); };
      const onTable = await segAt();
      assert.ok(onTable.row && onTable.end && onTable.first, JSON.stringify(onTable));
      // 고른 기간의 날짜는 늘 같은 버튼 안에 보이고 그 자리에서 고침. '기간 지정'·등락 고르기는 없음 (2026-12-26)
      // 화면이 바뀌는 효과의 이름은 한 곳에만 (둘이면 효과가 안 나옴)
      const barAt = () => page.evaluate(() => { const b = (q) => document.querySelector(q).getBoundingClientRect(), t = b(".rec-top .rec-tabs"), p = b(".rec-period"), g = b(".dash-seg"), h = document.documentElement; h.classList.add("vt");
        const names = [...document.querySelectorAll(".rec-top *")].map((x) => getComputedStyle(x).viewTransitionName).filter((x) => x !== "none").sort(); h.classList.remove("vt");
        return { one: p.left >= g.right && p.right <= t.left && p.top < t.bottom && t.top < p.bottom, names, size: [Math.round(p.width), Math.round(p.height), Math.round(b(".rec-top").height)], over: h.scrollWidth - h.clientWidth }; });
      // 폰: 기간 버튼 줄과 날짜 줄의 양 끝이 카드 안쪽 끝과 맞음
      const edges = () => page.evaluate(() => { const r = (x) => x.getBoundingClientRect(), t = r(document.querySelector(".rec-top")), p = r(document.querySelector(".rec-period"));
        return [r(document.querySelector(".dash-seg")).left - t.left, t.right - r([...document.querySelectorAll(".rec-top .rec-tabs button")].pop()).right, p.left - t.left, t.right - p.right].map((x) => Math.round(Math.abs(x))); });
      const flush = async (name) => { if (width <= 700) { const e = await edges(); assert.ok(e.every((x) => x <= 1), `${name} 양 끝 ${e}`); } };
      await flush("일별 표");
      const dates = () => page.locator(".rec-period input").evaluateAll((e) => e.map((x) => x.value));
      const bar = await barAt();
      if (width > 700) assert.ok(bar.one, JSON.stringify(bar));
      assert.deepEqual([bar.names, bar.over], [["range-date", "range-on", "view-on"], 0]);
      assert.equal(await page.getByText(/기간 지정|오른 날|내린 날|기준 \(%\)/).count(), 0);
      assert.deepEqual(await dates(), ["2026-09-21", "2026-10-28"]);
      // 연도부터 한 자씩 쳐도 도중에(0002년 등) 날짜가 뒤바뀌거나 지워지지 않고, 모양·크기도 그대로
      const from = page.locator('.rec-period [data-period="from"]');
      await from.focus();
      await page.keyboard.type("10012026");
      assert.deepEqual(await dates(), ["2026-10-01", "2026-10-28"]);
      assert.equal(await page.locator("#days-body tr").last().locator(".day-tg").innerText(), "2026-10-01");
      assert.match(await page.locator("#days-avg").innerText(), /^고른 기간 평균/);
      assert.equal(await page.locator('.rec-tabs [aria-pressed="true"]').count(), 0, "직접 고르면 기간 버튼은 꺼짐");
      assert.deepEqual((await barAt()).size, bar.size, "날짜를 고쳐도 같은 모양");
      // 시작이 끝보다 늦으면 칸을 떠날 때 순서만 바로잡음
      await from.fill("2026-10-28"); await page.locator('.rec-period [data-period="to"]').fill("2026-10-20");
      assert.equal(await page.locator("#days-body tr").last().locator(".day-tg").innerText(), "2026-10-20");
      await page.locator('.rec-period [data-period="to"]').blur();
      assert.deepEqual(await dates(), ["2026-10-20", "2026-10-28"]);
      await page.locator('[data-drange="all"]').click();
      assert.deepEqual(await dates(), ["2026-09-21", "2026-10-28"]);
      await page.getByRole("tab", { name: "차트" }).click();
      await page.locator("#rec-chart").waitFor();
      // 기간 차트에서 날짜를 누르면 그 자리가 그날 1분 차트로 바뀌고, 돌아가기 버튼으로 되돌아옴 (2026-12-27)
      await page.locator('[data-range="1w"]').click();
      assert.equal(await page.locator(".rc-day, .rec-day-head").count(), 0, "누르기 전에는 기간 차트만");
      assert.equal(await page.evaluate(() => [...document.querySelectorAll(".rc-svg .dl-ax")].find((t) => /^\d\d\.\d\d$/.test(t.textContent)).getBoundingClientRect().left < document.querySelector(".rc-svg").getBoundingClientRect().left), false, "차트 첫 날짜 글자가 잘림");
      const week = await dates();
      for (const i of [1, 2]) {
        const b = await page.locator(".dl-hit").nth(i).boundingBox(); await page.mouse.click(b.x + b.width / 2, b.y + b.height / 2);
        await page.locator("#rec-chart :is(.rc-day, .day-nochart)").waitFor();
        assert.equal(await page.locator(".rc-svg").count(), 0, "기간 차트 자리를 그날 차트가 씀");
        assert.match((await page.locator(".rec-day-head").innerText()).replace(/\s+/g, " "), /1주 차트로 .*1분 차트 .*KOSDAQ .*거래량 [\d,]+주/);
        assert.deepEqual(await dates(), week, "보던 기간은 그대로");
        assert.equal(await page.locator('[data-range="1w"]').getAttribute("aria-pressed"), "true");
        const day = await page.locator(".rec-day-head h3").innerText();
        await page.locator('[data-step="-1"]').click();             // 화살표로 옆 날짜
        assert.notEqual(await page.locator(".rec-day-head h3").innerText(), day);
        await page.locator("[data-back]").click();
        await page.locator(".rc-svg").waitFor();
        assert.equal(await page.locator(".rc-day, .rec-day-head").count(), 0);
      }
      // 누르지 않고 마우스만 올려도 그날 숫자가 모두 나오고, 화면은 움직이지 않음 (2026-12-27)
      await page.mouse.move(2, 2);
      const under = () => page.evaluate(() => ["#rec-chart", "#q-news-card"].map((q) => { const r = document.querySelector(q).getBoundingClientRect(); return [r.top, r.bottom].map(Math.round); }));
      const still = await under(), first = await page.locator(".rc-svg .dl-hit").first().boundingBox();
      await page.mouse.move(first.x + first.width / 2, first.y + first.height / 2);
      const tip = (await page.locator(".rc-hover").innerText()).replace(/\s+/g, " ");
      assert.match(tip, /10월 22일 \(목\) ?종가 [\d,]+원 [+−][\d.]+% ?KOSDAQ [\d.]+ [+−][\d.]+% ?거래량 [\d,]+주 ?소식 \d/);
      assert.deepEqual(await under(), still, "마우스를 올리면 자리가 움직임");
      for (const w of [1440, 1241, 1101, 981, 800]) {
        await page.setViewportSize({ width: w, height: 900 }); await page.waitForTimeout(400);
        const h = await page.locator(".rc-svg .dl-hit").first().boundingBox(); await page.mouse.move(2, 2); await page.mouse.move(h.x + h.width / 2, h.y + h.height / 2 + 5);
        assert.ok(await page.evaluate(() => { const r = (q) => document.querySelector(q).getBoundingClientRect(), t = r(".rc-hover"), p = r(".rc-period"); return t.height > 0 && t.height < 30 && t.left > (getComputedStyle(document.querySelector(".rc-period")).visibility === "hidden" ? r("#rec-chart").left - 1 : p.right) && t.right <= r("#rec-chart").right + 1; }), `폭 ${w}에서 숫자 줄이 넘침`);
      }
      await page.mouse.move(2, 2);
      assert.equal(await page.locator(".rc-hover").innerText(), "");
      await page.setViewportSize({ width, height }); await page.waitForTimeout(400);
      await page.locator('[data-range="1d"]').click();
      assert.deepEqual(await segAt(), onTable, "차트와 일별 표에서 버튼 자리가 다름");
      await flush("차트");
      await page.getByRole("tab", { name: "일별 표" }).click();
      await page.locator("#days-body tr").first().waitFor();
      assert.equal(await page.locator('.dash-seg [aria-pressed="true"]').getAttribute("aria-label"), "일별 표");
      await page.waitForFunction(() => !document.documentElement.classList.contains("vt"));
      // 숫자 칸은 제목 칸과 같은 오른쪽 끝에 맞춤 (날짜만 왼쪽)
      assert.deepEqual(await page.evaluate(() => {
        const ths = [...document.querySelectorAll(".days-wrap thead th")], tds = [...document.querySelectorAll("#days-body tr:first-child td")];
        return ths.slice(1).map((th, i) => { const c = document.createRange(); c.selectNodeContents(tds[i + 1]); const t = c.getBoundingClientRect(), h = document.createRange(); h.selectNodeContents(th);
          return !tds[i + 1].textContent.trim() || Math.abs(t.right - h.getBoundingClientRect().right) < 2; }).filter((ok) => !ok).length;
      }), 0, "숫자와 제목의 오른쪽 끝이 다름");
      // 제목은 한 줄: 외국인·기관·개인 옆에 작은 (순매수), KOSDAQ 자리에는 거래대금 (2026-12-25)
      assert.equal(await page.locator(".days-wrap thead tr").count(), 1);
      assert.deepEqual(await page.locator(".days-wrap thead th").allTextContents(), ["날짜", "고가", "저가", "종가", "등락", "거래량", "거래대금 (억)",
        "외국인 (순매수)", "기관 (순매수)", "개인 (순매수)", "보도자료", "외부 기사", "주요 공시"]);
      assert.equal(await page.locator("#days-body tr").first().locator("td").nth(6).innerText(), "391.7");
      // 표 첫 줄은 고른 기간의 하루 평균: 기간을 바꾸면 이름과 숫자도 그 기간 것 (소식도 평균 건수, 2026-12-25)
      const avgOf = () => page.evaluate(() => {
        const num = (s) => (/\d/.test(s) ? parseFloat(s.replace("−", "-").replace(/[,%+]/g, "")) : null), rows = [...document.querySelectorAll("#days-body tr")];
        const want = [4, 5, 6, 7, 8, 9, 10, 11, 12].map((i) => {
          let v = rows.map((r) => num(r.cells[i].textContent)); if (i > 9) v = v.map((n) => n || 0);
          v = v.filter((n) => n != null).map((n) => (i === 4 ? Math.abs(n) : n)); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null; });
        const cs = [...document.querySelectorAll("#days-avg td")], got = cs.slice(1).map((c) => num(c.textContent.replace("±", "")));
        return { name: cs[0].textContent, text: cs.slice(1).map((c) => c.textContent), bad: want.map((w, i) => [w, got[i]]).filter(([w, g], i) => (w == null ? g != null : g == null || Math.abs(w - g) > (i === 1 || (i > 2 && i < 6) ? 0.51 : 0.06))) }; });
      const avgAll = await avgOf();
      assert.equal(avgAll.name, "전체 평균");
      assert.deepEqual(avgAll.bad, [], "평균 줄이 아래 날짜들의 평균과 다름");
      await page.locator('[data-drange="1w"]').click();
      const avg1w = await avgOf();
      assert.equal(avg1w.name, "1주 평균");
      assert.deepEqual(avg1w.bad, []);
      assert.notDeepEqual(avg1w.text, avgAll.text);
      await page.locator('[data-drange="all"]').click();
      // 날짜를 누르면 주식 화면으로 가지 않고 바로 아래가 펼쳐짐: 투자자별 매수량·매도량, 증권사 창구 (2026-12-25)
      // 날짜 줄은 한 줄 건너 옅은 회색. 줄을 펼쳐도 다른 줄의 색은 그대로 (2026-12-26)
      const tint = () => page.evaluate(() => [...document.querySelectorAll("#days-body > tr:not(.day-more)")].map((r) => getComputedStyle(r.cells[1]).backgroundColor));
      const tints = await tint();
      assert.ok(tints.length > 2 && tints[0] !== tints[1] && tints.every((x, i) => x === tints[i % 2]), String(tints.slice(0, 4)));
      const tg = page.locator('.day-tg[data-day="2026-10-23"]'), more = page.locator("#days-body .day-more"), at = page.url();
      // 누른 줄 아래만 바뀜: 표를 통째로 다시 그리면 휴대폰에서 화면이 맨 위로 올라감 (2026-12-25)
      await tg.evaluate((el) => { el.kept = true; });
      const spot = () => tg.evaluate((el) => [Math.round(scrollY), Math.round(el.getBoundingClientRect().top), el.kept]);
      await tg.scrollIntoViewIfNeeded();
      const spotBefore = await spot();
      await tg.click();
      assert.deepEqual(await spot(), spotBefore, "날짜를 눌러도 화면은 그 자리");
      assert.equal(page.url(), at);
      assert.equal(await tg.getAttribute("aria-expanded"), "true");
      const cells = (q) => more.locator(q).evaluateAll((xs) => xs.map((r) => [...r.cells].map((c) => c.textContent)));
      assert.deepEqual(await cells("section:first-child tr"), [["투자자", "매수량", "매도량", "순매수"], ["외국인", "98,420 (25.2억)", "34,489 (8.8억)", "+63,931"],
        ["기관", "9,870 (2.5억)", "4,548 (1.2억)", "+5,322"], ["연기금", "9,870 (2.5억)", "4,548 (1.2억)", "+5,322"], ["개인", "131,217 (33.6억)", "199,818 (51.1억)", "−68,601"]]);
      assert.match(await more.innerText(), /매수 상위[\s\S]*가나증권\s*61,204[\s\S]*매도 상위[\s\S]*다라증권\s*58,902/);
      const extra = () => more.first().locator(".day-ex > div").evaluateAll((xs) => xs.map((x) => [...x.children].map((c) => c.textContent)));
      assert.deepEqual(await extra(), [["공매도", "8,182", "거래량의 3.4% · 평균 25,533원"], ["신용잔고", "331,300", "전날보다 −4,200 · 비율 2.1%"],
        ["프로그램 순매수", "+7,736", "매수 45,725 · 매도 37,989"], ["외국인 보유 비율", "4.35%", "전날보다 +0.35%p"]]);
      const fit = await more.locator("td > div").evaluate((el) => { const w = el.closest(".table-wrap"); w.scrollLeft = 200; const a = el.getBoundingClientRect(), b = w.getBoundingClientRect(); w.scrollLeft = 0; return [Math.round(a.left - b.left), Math.round(a.right - b.right)]; });
      assert.deepEqual(fit, [0, 0], "표를 옆으로 밀어도 펼친 칸은 화면 폭 그대로");
      await page.locator('.day-tg[data-day="2026-10-22"]').click();
      assert.equal(await more.count(), 2);
      assert.deepEqual(await tint(), tints, "펼쳐도 줄 색은 그대로");
      assert.match(await more.last().innerText(), /(매수량·매도량 기록이 없|장이 끝난 뒤)[\s\S]*공매도\s*–/);
      await page.locator('.day-tg[data-day="2026-10-22"]').click();
      await tg.click();
      assert.equal(await more.count(), 0);
      // 보도자료·외부 기사 칸은 묶음 수가 아니라 기사 수 (10/22 광학미러 계약 묶음 = 매체 8곳 기사 8개, 2026-11-16)
      const row1022 = page.locator("#days-body tr", { hasText: "2026-10-22" });
      assert.equal(await row1022.locator("td").nth(-3).innerText(), "8");
      // 주요 숫자의 기간 수익률: 네이버처럼 'N개월 수익률' + ▲/▼
      await page.goto(`${base}/#/`);
      await page.locator(".rs-ret").waitFor();
      assert.deepEqual(await page.locator(".rs-ret small").allInnerTexts(), ["1개월 수익률", "3개월 수익률", "1년 수익률"]);
      assert.match(await page.locator(".rs-ret b").first().innerText(), /^[▲▼]\s?\d+\.\d\d%$|^0\.00%$|^-$/);
      assert.match(await page.locator(".rs-ret > div").first().getAttribute("title"), /종가 [\d,]+원 → .* [\d,]+원/);

      // 주가 기록 1일 차트: 날짜는 달력에서만 (키보드로 숫자를 넣어도 바뀌지 않음)
      await page.goto(`${base}/#/`);
      const jump = page.locator("[data-jump]");
      await jump.waitFor();
      // 머리 박스: 장중 최고·최저는 가격과 %, '종목이 시장보다' 문구 없음
      assert.match(await page.locator("#rec-head .rh-box").innerText(), /장중 최고 [\d,]+원 \([+−-]?\d+\.\d\d%\) \/ 최저 [\d,]+원 \(/);
      assert.doesNotMatch(await page.locator("#rec-head .rh-box").innerText(), /종목이 시장보다/);
      // 최고·최저 가격과 %는 같은 색 (오르면 빨강·내리면 파랑, 같으면 기본색)
      assert.deepEqual(await page.locator("#rec-head .rh-s span").evaluateAll((xs) => xs.map((x) => /원 \(/.test(x.textContent))), [true, true]);
      // 주가 기록 맨 위 박스: 시간외 문구처럼 긴 글도 박스 안에서 줄바꿈 (모바일 넘침 방지)
      const head = await page.evaluate(() => {
        const s = document.querySelector(".rh-s"), k = document.querySelector(".rh-kq small:last-child"), box = document.querySelector(".rh-box");
        s.textContent = "기준가 10,740원 → 시간외 포함 최종가 10,150원 · 장중 최고 −0.09% / 최저 −6.98% · 매우 긴 설명 문구 시험";
        if (k) k.textContent = "종목이 시장보다 −5.49%p · 시간외 포함 최종가 기준 비교";
        const r = box.getBoundingClientRect();
        return [...box.querySelectorAll("*")].map((x) => x.getBoundingClientRect().right - r.right).reduce((m, v) => Math.max(m, v), -1e9);
      });
      assert.ok(head <= 1, `박스 밖으로 ${head}px 넘침`);
      const before = await jump.inputValue();
      await jump.focus();
      await page.keyboard.type("20261001");
      assert.equal(await jump.inputValue(), before, "숫자 입력 막힘");

      // 분류 변경은 수정 메뉴에만 표시하고, 기존 요청 동작을 유지한다.
      for (const [id, kind, label] of [["2001", "ext", "외부 기사로 바꾸기"], ["2004", "pr", "자사 보도자료로 바꾸기"]]) {
        await page.goto(`${base}/#/pr/${id}`);
        const change = page.locator(`.art-more-menu [data-kind="${kind}"]`);
        await change.waitFor({ state: "attached" });
        assert.equal(await page.locator("#pr-detail [data-kind]").count(), 0);
        assert.equal(await change.textContent(), label);
        await page.locator(".art-more > summary").click();
        await change.click();
        await page.waitForFunction(() => document.querySelector("#art-fix-msg")?.textContent.length > 0);
        assert.equal(await change.isDisabled(), true);
        assert.doesNotMatch(await page.locator("#art-fix-msg").getAttribute("class"), /err/);
      }

      assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), 0);
      assert.deepEqual(errors, []);
      await page.close();
    }
    // 주가 기록 1일 차트: 30초마다 새 자료를 확인하지만, 바뀐 게 없으면 다시 그리지 않음 (깜빡임 없음)
    {
      const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
      await page.clock.install({ time: new Date("2026-10-29T12:00:00+09:00") });
      const errors = [];
      page.on("pageerror", (error) => errors.push(error.message));
      await page.goto(`${base}/#/`);
      await page.getByPlaceholder("비밀번호", { exact: true }).fill(PASSWORD);
      await page.getByRole("button", { name: "들어가기", exact: true }).click();
      await page.locator("#rec-head .rh-box").waitFor();
      await page.locator('.rec-tabs button[data-range="1d"]').click();
      await page.locator("#rec-chart :is(.rc-day, .day-nochart)").waitFor();
      await page.evaluate(() => {
        window.__chart = document.querySelector("#rec-chart :is(.rc-day, .day-nochart)"); window.__seen = [];
        new MutationObserver(() => { if (document.querySelector("#rec-chart .loading")) window.__seen.push("loading"); })
          .observe(document.querySelector("#rec-chart"), { subtree: true, childList: true });
      });
      await page.clock.fastForward(31000);
      await page.waitForTimeout(300);
      await page.clock.fastForward(31000);
      await page.waitForTimeout(300);
      assert.ok(await page.evaluate(() => document.querySelector("#rec-chart :is(.rc-day, .day-nochart)") === window.__chart), "같은 자료인데 1일 차트를 다시 그림");
      assert.deepEqual(await page.evaluate(() => window.__seen), [], "'불러오는 중'이 다시 나옴");
      assert.deepEqual(errors, []);
      await page.close();
    }
    // 주가 기록: 아래 칸은 네이버 테마 등락 (네이버 값 그대로), 누르면 그날 오른·내린 종목과 편입 이유
    {
      const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
      await page.clock.setFixedTime(new Date("2026-10-29T12:00:00+09:00"));
      const errors = [];
      page.on("pageerror", (error) => errors.push(error.message));
      await page.goto(`${base}/#/`);
      await page.getByPlaceholder("비밀번호", { exact: true }).fill(PASSWORD);
      await page.getByRole("button", { name: "들어가기", exact: true }).click();
      const seg = page.locator("#rec-bento .b-seg");
      await seg.locator(".seg-chip").first().waitFor();
      // 테마 등락은 오른쪽 '주요 숫자' 안에 (PER·PBR 자리). 아래 따로 있던 줄은 없음
      assert.equal(await page.locator("#rec-side .b-seg").count(), 1);
      assert.equal(await seg.count(), 1);
      assert.doesNotMatch(await page.locator("#rec-side").innerText(), /PER|PBR/);
      assert.match(await seg.innerText(), /10\/28 테마 등락\s*네이버 테마[\s\S]*방위산업\/전쟁 및 테러\s*\+0\.80%[\s\S]*우주항공산업\s*−2\.40%/);
      assert.doesNotMatch(await seg.innerText(), /WICS|반도체/);
      await seg.getByRole("button", { name: /우주항공산업/ }).click();
      const pop = page.locator("#ind-modal");
      await pop.locator("#ind-body .ind-rate").waitFor();
      assert.match(await pop.innerText(), /10\/28 우주항공산업[\s\S]*−2\.40%[\s\S]*네이버 테마 '우주항공산업\(누리호\/인공위성 등\)'[\s\S]*오른 종목 3 · 내린 종목 15 · 전체 20[\s\S]*검증위성\s*\+3\.10%[\s\S]*검증방산\s*−4\.20%/);
      assert.doesNotMatch(await pop.innerText(), /넣은 이유/);
      assert.equal(await pop.getByRole("link", { name: /네이버에서 보기/ }).getAttribute("href"), "https://stock.naver.com/market/stock/kr/theme/1?no=7");
      await page.keyboard.press("Escape");
      // 하루 창: 업종(WICS) 비교 종목 대신 그날 네이버 테마 등락 (업종 몫 계산은 하지 않음)
      await page.locator("[data-head].is-click").first().click();
      const rel = page.locator("#drawer-body [data-ev-rel]");
      await rel.locator(".rel").waitFor();
      assert.match(await rel.innerText(), /그날 테마 등락[\s\S]*방위산업\/전쟁 및 테러[\s\S]*\+0\.80%[\s\S]*우주항공산업[\s\S]*−2\.40%/);
      assert.doesNotMatch(await page.locator("#drawer-body").innerText(), /사업 분야별 비교 종목|업종/);
      assert.equal(await rel.getByRole("link", { name: /우주항공산업/ }).getAttribute("href"), "https://stock.naver.com/market/stock/kr/theme/1?no=7");
      if (process.env.SHOT_DIR) { await page.waitForTimeout(800); await page.screenshot({ path: path.join(process.env.SHOT_DIR, "day-theme-drawer.png") }); }
      await page.keyboard.press("Escape");
      // 테마 기록 전 날: WICS로 채우지 않고 '-' + '기록 전' (마우스를 올리면 이유), 눌러도 링크는 있음
      await page.locator('.rec-tabs button[data-range="1d"]').click();
      await page.locator('[data-step="-1"]').first().click();
      await page.locator('[data-step="-1"]').first().click();
      await page.waitForFunction(() => /10\/26 테마 등락/.test(document.querySelector("#rec-bento .b-seg").innerText));
      assert.match(await seg.innerText(), /기록 전[\s\S]*방위산업\/전쟁 및 테러\s*-[\s\S]*우주항공산업\s*-/);
      assert.match(await seg.locator("[title*='10/27부터']").first().getAttribute("title"), /지난 기록을 주지 않아 10\/27부터/);
      await seg.getByRole("button", { name: /우주항공산업/ }).click();
      assert.match(await pop.innerText(), /이 날은 테마 기록이 없습니다[\s\S]*네이버에서 보기/);
      assert.deepEqual(errors, []);
      await page.close();
    }
    // 실시간 중계: 장중이면 15초마다 중계에 묻고(들어가는 값 머리말), 머리 가격·'실시간' 표시가 바뀜. 중계가 안 되면 정기 자료 그대로
    {
      const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
      await page.clock.install({ time: new Date("2026-10-28T10:05:10+09:00") });
      // 위 '갱신' 표시가 바뀔 때마다 기록 (새로고침 직후 '갱신 (정기 시각)'이 잠깐 보였다 '실시간'으로 바뀌는지 보려고)
      await page.addInitScript(() => { window.__engine = []; new MutationObserver(() => { const e = document.querySelector("#engine"); if (e && window.__engine[window.__engine.length - 1] !== e.textContent.trim()) window.__engine.push(e.textContent.trim()); }).observe(document, { subtree: true, childList: true, characterData: true }); });
      const errors = [], seen = [];
      page.on("pageerror", (error) => errors.push(error.message));
      let fail = false, livePrice = 12345, stale = false;
      await page.addInitScript(() => {
        window.__feedback = [];
        new MutationObserver((records) => records.forEach((r) => {
          for (const cls of ["quote-received", "quote-changed"]) {
            if (r.target.classList.contains(cls) && !(r.oldValue || "").split(" ").includes(cls)) window.__feedback.push(cls);
          }
        })).observe(document, { subtree: true, attributes: true, attributeFilter: ["class"], attributeOldValue: true });
      });
      await page.route("https://go-relay.test.workers.dev/live", (route) => {
        seen.push(route.request().headers()["x-go-auth"]);
        if (fail) return route.fulfill({ status: 502, body: "{}", headers: { "access-control-allow-origin": "*" } });
        return route.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": "*" },
          body: JSON.stringify({ at: "2026-10-28T10:05", stale, quote: { price: livePrice, change: 345, rate: 2.88, open: 12000, high: 12400, low: 11990, base: 12000, volume: 4321, value: 53000000 },
            kosdaq: { price: 812.34, change: 4.1, rate: 0.51 }, bars: [{ t: "2026-10-28T10:05", o: 12300, h: 12345, l: 12300, c: 12345, v: 9 }],
            kosdaq_bars: [{ t: "2026-10-28T10:05", c: 812.34 }] }) });
      });
      await page.goto(`${base}/#/`);
      await page.getByPlaceholder("비밀번호", { exact: true }).fill(PASSWORD);
      await page.getByRole("button", { name: "들어가기", exact: true }).click();
      await page.locator("#q-price").waitFor({ state: "attached" });
      // 새로고침 직후 정기 실행 때의 지난 값(예: 10:18)이 1초 보였다가 바뀌지 않게: 처음 그릴 때부터 실시간 값
      await page.locator("#rec-head .rh-p").waitFor();
      assert.equal(await page.locator("#rec-chart .day-legend").count(), 0, "1분 차트 위 줄(시각·가격·1분 거래량) 없음");
      const eng = await page.evaluate(() => window.__engine.filter(Boolean));
      assert.ok(!eng.some((x) => /갱신/.test(x)), `실시간 전에 '갱신 …'이 잠깐 보이지 않음: ${JSON.stringify(eng)}`);
      // 새로고침 직후 15초를 기다리지 않고 바로 실시간 값 (예전엔 첫 15초 동안 정기 실행 시각의 값이 보였음)
      await page.clock.runFor(1000);
      await page.waitForFunction(() => document.querySelector("#q-price").textContent.includes("12,345"), null, { timeout: 3000 });
      // 메인 화면 큰 가격도 실시간 값으로 (예전엔 새로고침해야 바뀌었음)
      await page.waitForFunction(() => (document.querySelector("#rec-head .rh-p") || {}).textContent?.includes("12,345"), null, { timeout: 3000 });
      await page.evaluate(() => { window.__feedback = []; });
      await page.clock.runFor(15000);
      await page.waitForFunction(() => window.__feedback.includes("quote-received"));
      assert.equal(await page.locator("#rec-chart .record-chart-entry").count(), 0, "실시간 갱신에는 차트 진입 효과 없음");
      assert.ok(!(await page.evaluate(() => window.__feedback)).includes("quote-changed"), "같은 가격이면 갱신 점만 반응");
      assert.match(await page.locator("#q-change").textContent(), /345[\s\S]*2\.88%[\s\S]*10:05 기준/);
      assert.match(await page.locator("#engine").textContent(), /실시간 10:05/);
      assert.ok(seen.length >= 1 && seen.every((x) => x === "RELAY-AUTH"), "들어가는 값 머리말");
      livePrice = 12346;
      await page.evaluate(() => { window.__feedback = []; });
      await page.clock.runFor(15000);
      await page.waitForFunction(() => window.__feedback.includes("quote-changed"));
      await page.clock.runFor(700);
      assert.match(await page.locator("#rec-head .rh-p").textContent(), /12,346/);
      stale = true; livePrice = 12345;
      await page.evaluate(() => { window.__feedback = []; });
      await page.clock.runFor(15000);
      await page.waitForFunction(() => document.querySelector("#q-price").textContent.includes("12,345"));
      assert.deepEqual(await page.evaluate(() => window.__feedback), [], "오래된 응답이면 성공·변동 효과 없음");
      fail = true;                                     // 중계가 안 되면: 화면은 마지막 값 그대로, 오류 없음
      await page.clock.runFor(16000);
      assert.match(await page.locator("#q-price").textContent(), /12,345/);
      assert.deepEqual(await page.evaluate(() => window.__feedback), [], "실패하면 성공 효과 없음");
      // 30초마다 도는 정기 자료 갱신이 '실시간 10:05'를 '갱신 (정기 실행 시각)'으로 덮어 시각이 왔다 갔다 하지 않음 (실시간 값이 2분 안이면)
      await page.clock.runFor(15000);
      assert.match(await page.locator("#engine").textContent(), /실시간 10:05/);
      assert.deepEqual(errors, []);
      await page.close();
    }
    // 첫 화면은 실시간 값을 기다리지 않음: 중계 답이 3초 걸려도 큰 가격(정기 자료)이 바로 보이고, 답이 오면 바뀜
    {
      const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
      await page.clock.setFixedTime(new Date("2026-10-28T10:05:10+09:00"));
      await page.route("https://go-relay.test.workers.dev/live", async (route) => { await new Promise((r) => setTimeout(r, 3000));
        route.fulfill({ status: 200, contentType: "application/json", headers: { "access-control-allow-origin": "*" },
          body: JSON.stringify({ at: "2026-10-28T10:05", quote: { price: 12345, change: 345, rate: 2.88 }, kosdaq: { price: 812, change: 4, rate: 0.5 },
            bars: [{ t: "2026-10-28T10:05", o: 12300, h: 12345, l: 12300, c: 12345, v: 9 }], kosdaq_bars: [] }) }); });
      await page.goto(`${base}/#/`);
      await page.getByPlaceholder("비밀번호", { exact: true }).fill(PASSWORD);
      const t0 = Date.now();
      await page.getByRole("button", { name: "들어가기", exact: true }).click();
      await page.locator("#rec-head .rh-p").waitFor();
      const ms = Date.now() - t0;
      assert.ok(ms < 1500, `큰 가격이 ${ms}ms 만에 보임 (중계 3초를 기다리지 않음)`);
      assert.doesNotMatch(await page.locator("#rec-head .rh-p").textContent(), /12,345/);
      await page.waitForFunction(() => document.querySelector("#rec-head .rh-p").textContent.includes("12,345"), null, { timeout: 6000 });
      await page.close();
    }
    // 휴대폰: 네이버 테마 링크는 모바일 증권 주소 (PC 주소는 휴대폰에서 네이버 모바일 증권 첫 화면으로 넘어감)
    {
      const page = await browser.newPage({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true,
        userAgent: "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1" });
      await page.clock.setFixedTime(new Date("2026-10-29T12:00:00+09:00"));
      await page.goto(`${base}/#/`);
      await page.getByPlaceholder("비밀번호", { exact: true }).fill(PASSWORD);
      await page.getByRole("button", { name: "들어가기", exact: true }).click();
      const seg = page.locator("#rec-bento .b-seg");
      await seg.locator(".seg-chip").first().waitFor();
      await seg.getByRole("button", { name: /우주항공산업/ }).click();
      const pop = page.locator("#ind-modal");
      await pop.locator("#ind-body .ind-rate").waitFor();
      assert.equal(await pop.getByRole("link", { name: /네이버에서 보기/ }).getAttribute("href"), "https://m.stock.naver.com/domestic/home/theme/7");
      await page.close();
    }
    // 움직임: 기사 열기(떠오르기·제목 옮겨 가기), 겹쳐 보기 선 그리기, 기간 숫자 올라가기 — 끝나면 값은 그대로
    {
      const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
      await page.clock.setFixedTime(new Date("2026-10-29T12:00:00+09:00"));
      const errors = [];
      page.on("pageerror", (error) => errors.push(error.message));
      await page.goto(`${base}/#/pr`);
      await page.getByPlaceholder("비밀번호", { exact: true }).fill(PASSWORD);
      await page.getByRole("button", { name: "들어가기", exact: true }).click();
      await page.locator("#pr-close").click();
      await page.locator("#pr-detail .rx-ov").waitFor();
      assert.equal(await page.locator("#rx-plot.mv-draw").count(), 1, "겹쳐 보기 선 그리기");
      // 조건을 바꿀 때마다 위 요약 숫자가 올라감 (처음 한 번만이 아니라)
      for (const cv of ["all", "92"]) {
        await page.locator("#art-cond").click();
        await page.locator(`#art-pop button[data-ck="range"][data-cv="${cv}"]`).click();
        const seen = new Set();
        for (let i = 0; i < 8; i++) { seen.add(await page.locator('#pr-score b[data-key="sc-pr-month"]').textContent()); await page.waitForTimeout(40); }
        assert.ok(seen.size > 1, `기간 ${cv}: 숫자가 바뀌며 올라감 ${[...seen]}`);
        await page.keyboard.press("Escape");
      }
      await page.locator('#art-list button[data-id="2001"]').click();
      await page.locator("#pr-detail .pr-title").waitFor();
      assert.equal(await page.locator("#pr-detail.mv-in").count(), 1, "기사 상세 떠오르기");
      assert.equal(await page.locator("#pr-detail .pr-title").evaluate((el) => el.getAnimations().length), 0, "제목 옮겨 가기 효과는 뺌");
      await page.locator("#pr-detail .rx-chart.mv-reveal").waitFor();
      assert.equal(await page.locator("#pr-detail").evaluate((el) => getComputedStyle(el).position), "static", "오른쪽 상세도 페이지와 함께 스크롤");
      // 오른쪽 상세 위에서 휠을 돌리면 바로 페이지가 내려감.
      await page.locator("#pr-detail .rx-chart").hover();
      const scrollBefore = await page.evaluate(() => window.scrollY);
      await page.mouse.wheel(0, 400);
      await page.waitForFunction((before) => window.scrollY > before, scrollBefore);
      assert.equal(await page.locator("#pr-detail").evaluate((el) => el.scrollTop), 0);
      assert.notEqual(await page.locator("#pr-detail").evaluate((el) => getComputedStyle(el).overscrollBehaviorY), "contain");
      // 주가 기록: 최초 진입과 기간 선택에만 효과. 날짜 이동·자동 갱신은 반복하지 않고 숫자 효과 유지.
      await page.evaluate(() => {
        window.__recordEntries = [];
        document.addEventListener("animationstart", (ev) => {
          if (ev.animationName === "record-chart-entry") window.__recordEntries.push(ev.animationName);
        });
      });
      await page.goto(`${base}/#/day/2026-10-22`);
      await page.locator("#rec-head .rh-box").waitFor();
      await page.waitForFunction(() => window.__recordEntries.length > 0);
      assert.deepEqual(await page.evaluate(() => window.__recordEntries), ["record-chart-entry"]);
      for (const range of ["1w", "1m", "3m", "1y", "all"]) {
        const before = await page.evaluate(() => window.__recordEntries.length);
        await page.locator(`.rec-tabs button[data-range="${range}"]`).click();
        await page.locator("#rec-chart .rc-line").waitFor();
        await page.waitForFunction((n) => window.__recordEntries.length === n + 1, before);
      }
      await page.locator('[data-period="from"]').fill("2026-10-01");
      await page.locator('[data-period="from"]').blur();
      await page.waitForFunction(() => window.__recordEntries.length === 7);
      assert.equal((await page.locator("#rec-chart .rc-period").innerText()).replace(/\s+/g, " ").replace(/^\S+ /, ""), "이 기간", "날짜는 위 버튼에만");
      // 기간을 고른 직후, 효과가 시작되기도 전에 다른 다시 그리기(크기 변화 등)가 차트를 갈아 끼워도 효과는 한 번 나와야 함
      // (다시 그리기 예약 → 기간 클릭 → 화면이 한 번도 그려지지 않은 채 예약 시각이 지남)
      await page.evaluate(() => {
        window.dispatchEvent(new Event("resize"));
        document.querySelector('.rec-tabs button[data-range="1m"]').click();
        const end = performance.now() + 300;
        while (performance.now() < end);
      });
      await page.waitForFunction(() => window.__recordEntries.length === 8);
      await page.evaluate(() => window.dispatchEvent(new Event("resize")));
      await page.waitForTimeout(350);
      assert.equal(await page.evaluate(() => window.__recordEntries.length), 8, "크기 변경에는 효과 반복 없음");
      await page.locator('.rec-tabs button[data-range="1d"]').click();
      await page.locator("#rec-chart :is(.rc-day, .day-nochart)").waitFor();
      assert.equal(await page.locator("#rec-chart .mv-reveal").count(), 0, "1일 차트 나타나기 없음");
      await page.locator('[data-jump]').evaluate((el) => { el.value = "2026-10-22"; el.dispatchEvent(new Event("change", { bubbles: true })); });
      await page.waitForFunction(() => document.querySelector("#rec-head [data-key='rh-price']"));
      assert.ok(await page.locator("#rec-head [data-key='rh-price']").evaluate((el) => el.closest(".rh-box") !== null));
      const prices = new Set();
      for (let i = 0; i < 8; i++) { prices.add(await page.locator("#rec-head [data-key='rh-price']").textContent()); await page.waitForTimeout(40); }
      assert.ok(prices.size > 1, "날짜 이동 시 가격 Count-up 유지");
      await page.locator("#rec-chart .rc-day").waitFor();
      assert.equal(await page.locator("#rec-chart .record-chart-entry").count(), 0);
      assert.equal(await page.locator("#rec-chart .rc-day").evaluate((el) => getComputedStyle(el).animationName), "none", "날짜 이동에는 Fade 없음");
      assert.deepEqual(await page.locator(".rec-period input").evaluateAll((e) => e.map((x) => x.value)), ["2026-10-22", "2026-10-22"], "1일은 그날 날짜");
      assert.equal(await page.evaluate(() => window.__recordEntries.length), 8, "1일 전환과 날짜 이동에는 효과 반복 없음");
      // 뉴스 대시보드: 위 숫자 올라가기, 작은 추이선·월별 추이 선 그리기
      await page.goto(`${base}/#/pivot`);
      await page.locator("#dash-kpi [data-count]").first().waitFor();
      assert.equal(await page.locator("#dash-kpi [data-count]").count(), 5);
      await page.locator("#dash-month.mv-reveal .dl-line").first().waitFor({ state: "attached" });
      // 폰 스크롤처럼 높이만 바뀌는 resize에는 다시 그리지 않음 (월별 추이 움직임이 두 번 나오던 문제)
      await page.evaluate(() => { window.__svg = document.querySelector("#dash-month svg"); window.dispatchEvent(new Event("resize")); });
      await page.waitForTimeout(400);
      assert.ok(await page.evaluate(() => document.querySelector("#dash-month svg") === window.__svg), "같은 폭이면 다시 그리지 않음");
      assert.equal(await page.locator("#dash-month svg").evaluate((el) => getComputedStyle(el).animationName), "none", "추이 그래프에 페이드가 겹치지 않음");
      // 상위 언론사·자주 쓴 기자: 막대가 왼쪽에서 자라고 건수가 올라감
      await page.locator("#dash-office.mv-grow .dash-row .bar").first().waitFor({ state: "attached" });
      assert.ok(await page.locator("#dash-office .dash-row .bar").first().evaluate((el) => el.getAnimations().length > 0), "막대 자라기");
      assert.ok(await page.locator("#dash-office .ct b[data-count]").count() > 0);
      // 기자명이 없는 기사는 기자 자리에 '-' (대시보드 목록·검색 결과)
      assert.match(await page.locator("#dash-list li").first().innerText(), / · - · /);
      await page.locator("#dash-reporter .dash-row", { hasText: "홍길동" }).click();
      assert.match(await page.locator("#dash-list").innerText(), /3분기 실적 설명회 개최[\s\S]* · 홍길동 기자 · /);
      assert.doesNotMatch(await page.locator("#dash-list").innerText(), / · - · /);
      await page.goto(`${base}/#/search/${encodeURIComponent("렌즈 수주")}`);
      assert.match(await page.locator("#search-out li", { hasText: "반도체 장비용 렌즈 수주" }).first().innerText(), / · -(\s|$)/);
      await page.goto(`${base}/#/days`);
      await page.locator("#days-body tr").first().waitFor();
      assert.deepEqual(errors, []);
      await page.close();
    }
    console.log("뉴스 화면 검증 통과: 조건·정렬 한 곳 · 목록 반응 · 겹쳐 보기 ↔ 기사 그래프 · 기록 입력 · 예전 주소 · 모바일");
  } finally {
    await browser.close();
    await new Promise((resolve) => server.close(resolve));
    await cleanup();
  }
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
