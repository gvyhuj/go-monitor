const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname, "../web/app.js"), "utf8");
const card = source.slice(source.indexOf("  function dayCardHtml("), source.indexOf("  function renderRules("));
const context = {
  dayChange: () => -0.03, isDaily: (event) => event.event_type === "daily", kindOf: () => "하락",
  tierTag: () => "", dayLabel: () => "10월 23일", sgnCls: () => "down-t", pct: (value) => `${value * 100}%`,
  liveFor: () => null, hhmm: (timestamp) => timestamp.slice(11, 16),
  measureList: () => "",
  esc: (value) => String(value).replaceAll("<", "&lt;").replaceAll(">", "&gt;")
};
vm.createContext(context);
vm.runInContext(card, context);
const data = { date: "2026-10-23", prev_close: 100, bars: [{ t: "2026-10-23T14:25", c: 97 }], events: [
  { id: 1, event_type: "daily", direction: "down", start_ts: "2026-10-23T09:00", peak_ts: "2026-10-23T09:09", peak_return_5m: -0.03 },
  { id: 2, event_type: "intraday", direction: "down", start_ts: "2026-10-23T09:00", peak_ts: "2026-10-23T09:09", peak_return_5m: -0.03 }
] };
for (const html of [context.dayCardHtml(data, [], true)]) {
  assert.equal(html.includes("need-cause"), false);
  assert.equal(html.includes("원인 미입력"), false);
}
assert.doesNotMatch(context.dayCardHtml(data, [], true), /data-id="2"/);      // 장중 급등·급락은 줄로 나열하지 않음 (차트 위 표시로만)
data.events.forEach((event) => { event.cause_headline = "확인한 원인 <안전하게 표시>"; });
const opened = context.dayCardHtml(data, [], true);
// 현재 UI는 원인 본문을 하루 상세에서만 표시한다. 카드에는 상세로 가는 버튼과 차트를 유지한다.
assert.doesNotMatch(opened, /ai-memo|확인한 원인/);
assert.match(opened, /data-id="1"/);
assert.match(opened, /class="day-chart"/);
console.log("일별 카드 검증 통과: 원인 미입력 배지 없음, 원인은 상세에서 확인");
