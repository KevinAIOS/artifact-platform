const assert = require("assert");
const VIEWS = require("./views.js");

const datedA = {
  name: "春天穿搭",
  reference: "art://spring",
  id: "spring",
  ontology: { start: "2026-11-02", end: "2026-11-08" },
};
const datedB = {
  name: "增长号A",
  reference: "art://growth-a",
  id: "growth-a",
  ontology: { start: "2026-11-06", end: "2026-11-18" },
};
const undated = { name: "界面烟测直接建", reference: "art://ui-smoke", id: "ui-smoke" };

function trackOf(html) {
  const m = html.match(/<div class="tl-track">([\s\S]*?)<\/div>/);
  return m ? m[1] : "";
}
function undatedBlock(html) {
  const m = html.match(/<div class="tl-undated">[\s\S]*$/);
  return m ? m[0] : "";
}
function segs(html) {
  return [...html.matchAll(/<(?:a|div) class="tl-seg([^"]*)" style="left:([^"]+)%;width:([^"]+)%" title="([^"]*)"[^>]*>([\s\S]*?)<\/(?:a|div)>/g)]
    .map((m) => ({ cls: m[1].trim(), left: Number(m[2]), width: Number(m[3]), title: m[4].replace(/&quot;/g, '"'), inner: m[5] }));
}

// (a) mixed list
const mixedView = { name: "对象时间轴", brick: "timeline", reference: "view://smoke-timeline" };
const mixed = VIEWS.renderTimeline(mixedView, [datedA, datedB, undated]);
assert(mixed.includes("暂无对象") === false, "mixed is not empty");
assert(mixed.includes("未标日期"), "mixed has 未标日期 label");
assert(mixed.includes("不画在时间轴上"), "mixed has short note");
assert(mixed.includes('class="tl-axis"') || mixed.includes("tl-axis"), "mixed has date axis");
const track = trackOf(mixed);
const und = undatedBlock(mixed);
assert(track.includes("春天穿搭"), "dated A on axis track");
assert(track.includes("增长号A"), "dated B on axis track");
assert(!track.includes("界面烟测直接建"), "undated is NOT on the dated track");
assert(und.includes("界面烟测直接建"), "undated is under 未标日期");
assert(und.includes("tl-undated-chip"), "undated rendered as chips");
assert(!und.includes('style="left:'), "undated chips are not given a fake left%");
console.log("ok (a) mixed timeline: dated on axis, undated only under 未标日期");

const par = VIEWS.renderParallel({ name: "对象并行图", brick: "parallel" }, [datedA, datedB, undated]);
assert(par.includes("未标日期"), "parallel mixed has 未标日期");
assert(par.includes("春天穿搭") && par.includes("增长号A"), "parallel dated lanes present");
const laneNames = [...par.matchAll(/class="parallel-lane"[^>]*>[\s\S]*?class="parallel-label">([^<]*)/g)].map((m) => m[1]);
assert(laneNames.includes("春天穿搭") && laneNames.includes("增长号A"), "dated items are parallel lanes: " + laneNames.join(","));
assert(!laneNames.includes("界面烟测直接建"), "undated is not a dated-axis lane: " + laneNames.join(","));
assert(undatedBlock(par).includes("界面烟测直接建"), "undated parallel chip under 未标日期");
assert(undatedBlock(par).includes("tl-undated-chip"), "undated parallel is a chip, not a positioned bar");
assert(par.includes("tl-axis"), "parallel mixed still has date axis for dated lanes");
console.log("ok (a2) mixed parallel: undated not on dated axis");

const empty = VIEWS.renderTimeline(mixedView, []);
assert(empty.includes("暂无对象"), "empty bind");
console.log("ok empty bind");

const allUndated = VIEWS.renderTimeline(mixedView, [undated, { name: "另一个无日期" }]);
assert(allUndated.includes("按店内顺序（对象暂无日期）"), "all-undated note");
assert(!allUndated.includes("tl-axis"), "all-undated has no date axis");
assert(!allUndated.includes("未标日期"), "all-undated does not use the split 未标日期 track");
console.log("ok all-undated keeps store-order track, no axis");

// (b) narrow dated segment
const longBar = { name: "长条", ontology: { start: "2026-11-01", end: "2026-11-30" } };
const shortBar = { name: "短条", ontology: { start: "2026-11-03", end: "2026-11-04" } };
const narrowHtml = VIEWS.renderTimeline({ name: "窄条", brick: "timeline" }, [longBar, shortBar]);
const allSegs = segs(narrowHtml);
const shortSeg = allSegs.find((s) => s.title.includes("短条"));
const longSeg = allSegs.find((s) => s.title.includes("长条"));
assert(shortSeg, "short seg present");
assert(longSeg, "long seg present");
assert(shortSeg.width < VIEWS.NARROW_SEG_PCT, "short width under threshold, got " + shortSeg.width);
assert(shortSeg.title.includes("11-03") && shortSeg.title.includes("11-04"), "title still has the range: " + shortSeg.title);
assert(!shortSeg.inner.includes("tl-seg-date"), "narrow seg has no in-bar date text");
assert(longSeg.inner.includes("tl-seg-date") || longSeg.width >= VIEWS.NARROW_SEG_PCT, "wide seg may show date");
console.log("ok (b) narrow bar hides in-bar date, title keeps range", shortSeg.title, "width=" + shortSeg.width);

console.log("all timeline/parallel smoke passed");
