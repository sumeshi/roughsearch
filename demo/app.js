"use strict";
const $ = (selector) => document.querySelector(selector);
const input = $("#query"),
  mode = $("#mode"),
  author = $("#author"),
  fuzzy = $("#fuzzy");
const browseSize = 10;
const resultSize = 5;
const kinds = {
  exact: "単語一致",
  prefix: "前方一致",
  reading: "読み一致",
  reading_prefix: "読みの前方一致",
  variant: "表記ゆれ",
  variant_prefix: "表記ゆれ・前方",
  phrase: "フレーズ",
  partial: "部分一致",
  fuzzy: "あいまい一致",
};
const mobile = window.matchMedia("(max-width:560px)");
let historyKeys = [null],
  data,
  selected,
  timer,
  controller;

function node(tag, text, cls) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (cls) element.className = cls;
  return element;
}
function bookLink(link, title) {
  const source = runtime.sources[title];
  link.href = source.url;
  link.querySelector("span").textContent = source.author + "『" + title + "』";
  link.title = "青空文庫の図書カードを開く";
}
function chips(target, labels) {
  target.replaceChildren(
    ...labels.map((label) => {
      const button = node("button", label);
      button.onclick = () => {
        input.value = label;
        updateQuery(0);
        input.focus({ preventScroll: true });
      };
      return button;
    }),
  );
}

// Rust offsets count Unicode code points. JS slice() on a string uses UTF-16.
function marked(hit) {
  const parent = node("span", undefined, "excerpt"),
    text = Array.from(hit.body);
  let cursor = 0;
  for (const m of hit.matches) {
    if (m.end <= cursor) continue;
    parent.append(
      text.slice(cursor, m.start).join(""),
      node("mark", text.slice(Math.max(cursor, m.start), m.end).join("")),
    );
    cursor = m.end;
  }
  parent.append(text.slice(cursor).join(""));
  return parent;
}
function describe(hit) {
  return kinds[hit.matches[0]?.kind] || "一致";
}
function choose(hit) {
  selected = hit;
  $(".inline-detail")?.remove();
  const card = $("#detail");
  card.replaceChildren();
  if (!hit) return;
  const term = node("div", undefined, "term");
  term.append(node("strong", hit.term), node("span", describe(hit), "badge"));
  const items = node("dl");
  bookLink($("#hit-source"), hit.title);
  for (const [label, value] of [
    ["読み", hit.reading],
    ["ローマ字", hit.roman],
    ["一致箇所", new Set(hit.matches.map((m) => m.start + ":" + m.end)).size + " か所"],
    ["スコア", hit.score.toFixed(3)],
  ]) {
    items.append(
      node("dt", label),
      node("dd", value, ["ローマ字", "スコア"].includes(label) ? "roman" : ""),
    );
  }
  card.append(term, items);
  for (const row of document.querySelectorAll(".hit")) {
    const current = row.dataset.id === String(hit.id);
    row.setAttribute("aria-pressed", current);
    if (current && mobile.matches) {
      row.after(node("div", [hit.term, hit.reading, hit.roman].join("  ·  "), "inline-detail"));
    }
  }
}
function render(result) {
  data = result;
  const browsing = !input.value.trim();
  $("#doc-label").textContent = browsing ? "小説の一節" : "小説の検索結果";
  $("#doc-count").textContent = result.total + " 件";
  $("aside").hidden = browsing || !result.hits.length;
  $(".time").hidden = result.ms == null;
  $("#total").textContent = result.total;
  $("#ms").textContent = result.ms == null ? "" : result.ms.toFixed(2) + " ms";
  const rows = $("#hits");
  rows.replaceChildren();
  const authorName = author.value;
  author.replaceChildren(
    new Option("すべての作家", ""),
    ...Object.entries(result.facets).map(
      ([name, count]) => new Option(name + " (" + count + ")", name),
    ),
  );
  author.value = authorName;
  chips($("#suggestions"), result.suggestions);
  $(".suggest").hidden = !result.suggestions.length;
  if (!result.hits.length) {
    rows.append(node("p", "一致する一節がありません。検索語や条件を変えてください。", "empty"));
  }
  const top = result.hits[0]?.score || 1;
  result.hits.forEach((hit) => {
    const row = node("button", undefined, "hit");
    row.dataset.id = hit.id;
    if (browsing) {
      row.classList.add("browse");
      row.append(
        node("span", hit.author, "label"),
        node("strong", hit.title),
        node("span", hit.body, "preview"),
        node("span", "解析する", "open-label"),
      );
      row.onclick = () => openDocument(hit);
      rows.append(row);
      return;
    }
    const content = node("span", undefined, "content");
    content.append(
      node("span", hit.author + "　·　" + describe(hit), "label"),
      node("strong", hit.title),
      marked(hit),
    );
    const score = node("span", hit.score.toFixed(2), "score");
    score.setAttribute("aria-label", "スコア " + hit.score.toFixed(2));
    const meter = node("span", undefined, "meter"),
      fill = node("span");
    fill.style.width = Math.min(100, (hit.score / top) * 100) + "%";
    meter.append(fill);
    score.append(meter);
    row.append(content, score);
    row.onclick = () => choose(hit);
    rows.append(row);
  });
  choose(browsing ? null : result.hits[0]);
  const start = (browsing ? browseSize : resultSize) * (historyKeys.length - 1);
  $(".paging").hidden = !start && !result.cursor;
  $("#prev").disabled = !start;
  $("#next").disabled = !result.cursor;
  $("#range").textContent = start + 1 + "–" + (start + result.hits.length) + " / " + result.total;
}
// Static builds use the same code for precomputed examples and live Wasm
// results. The offsets refer directly to the text opened in the editor.
function firstTerm([, , reasons]) {
  return reasons?.[0]?.[3] || "";
}

function documentHit(row) {
  const [id, score, reasons = [], reading, roman] = row;
  const [author, title, body] = runtime.documents[id];
  const matches = reasons.map(([, kind, , , start, end]) => ({ kind, start, end }));
  return { id, score, title, body, author, matches, term: firstTerm(row), reading, roman };
}

function documentPage(results, ms) {
  const size = input.value.trim() ? resultSize : browseSize;
  const facets = {};
  const hits = [];
  for (const row of results) {
    const group = runtime.documents[row[0]][0];
    facets[group] = (facets[group] || 0) + 1;
    if (!author.value || group === author.value) hits.push(row);
  }
  if (author.value) facets[author.value] ??= 0;
  const start = Number(historyKeys.at(-1));
  if (input.value.trim()) hits.sort(([idA, scoreA], [idB, scoreB]) => scoreB - scoreA || idA - idB);
  return {
    hits: hits.slice(start, start + size).map(documentHit),
    total: hits.length,
    ms,
    facets,
    suggestions: [...new Set(hits.map(firstTerm).filter(Boolean))].slice(0, 4),
    cursor: start + size < hits.length ? String(start + size) : null,
  };
}

function queryOptions() {
  return { q: input.value.trimStart(), mode: mode.value, fuzzy: fuzzy.checked ? "1" : "0" };
}

function isDefaultQuery({ mode, fuzzy }) {
  return mode === "prefix" && fuzzy === "0";
}

let lastSearch;
async function documentsFor(options, signal) {
  if (!options.q) return documentPage(runtime.documents.map((_, i) => [i]));
  const params = new URLSearchParams(options);
  if (!runtime.dictionary) {
    params.set("author", author.value);
    if (historyKeys.at(-1)) params.set("cursor", historyKeys.at(-1));
    return requestData("search", params, signal);
  }
  if (isDefaultQuery(options) && Object.hasOwn(runtime.documentExamples, options.q))
    return documentPage(runtime.documentExamples[options.q]);
  const key = params.toString();
  if (lastSearch?.key !== key) {
    const result = await requestData("search", params, signal);
    signal.throwIfAborted();
    lastSearch = { key, ...result };
  }
  return documentPage(lastSearch.results, lastSearch.ms);
}

function scheduleDocuments(delay = 100, paging = false) {
  clearTimeout(timer);
  controller?.abort();
  if (!paging) historyKeys = [null];
  fuzzy.disabled = mode.value === "phrase";
  if (fuzzy.disabled) fuzzy.checked = false;
  const options = queryOptions();
  $("#clear").hidden = !input.value;
  $("#examples").hidden = !!options.q;
  $(".find-nav").hidden = !options.q;
  $("#prev").disabled = $("#next").disabled = true;
  $("#doc-count").textContent = "…";
  $("#search").setAttribute("aria-busy", "true");
  timer = setTimeout(async () => {
    controller = new AbortController();
    const { signal } = controller;
    try {
      const result = await documentsFor(options, signal);
      if (signal.aborted) return;
      render(result);
    } catch {
      if (signal.aborted) return;
      render({ total: 0, ms: null, facets: {}, hits: [], suggestions: [] });
      $("#hits").replaceChildren(node("p", "文書を検索できませんでした。", "empty"));
      $(".paging").hidden = true;
    } finally {
      if (!signal.aborted) $("#search").removeAttribute("aria-busy");
    }
  }, delay);
}

function updateQuery(delay = 100) {
  scheduleDocuments(delay);
  refreshFind();
}

// Do not start a large dictionary download for an unfinished IME syllable.
// Some browsers send one last input event after compositionend. Both paths
// use the same debounced callback.
function onCommittedInput(element, update, cancel) {
  let composing = false;
  element.addEventListener("compositionstart", () => {
    composing = true;
    cancel();
  });
  element.addEventListener("compositionend", () => {
    composing = false;
    update();
  });
  element.oninput = (event) => {
    if (composing || event.isComposing) cancel();
    else update();
  };
}

function initSearch() {
  chips($("#examples"), runtime.queries);
  onCommittedInput(input, () => updateQuery(), () => {
    clearTimeout(timer);
    controller?.abort();
    clearTimeout(findTimer);
    finding?.controller.abort();
    finding = undefined;
    $("#search").removeAttribute("aria-busy");
  });
  input.onkeydown = (e) => {
    if (e.isComposing) return;
    if (e.key === "Enter") {
      e.preventDefault();
      moveMatch(e.shiftKey ? -1 : 1);
    } else if (e.key === "Escape") {
      e.preventDefault();
      $("#clear").click();
    }
  };
  $("#find-next").onclick = () => moveMatch(1);
  $("#find-prev").onclick = () => moveMatch(-1);
  $("#next").onclick = () => {
    historyKeys.push(data.cursor);
    scheduleDocuments(0, true);
  };
  $("#prev").onclick = () => {
    historyKeys.pop();
    scheduleDocuments(0, true);
  };
  $("#clear").onclick = () => {
    input.value = "";
    author.value = "";
    updateQuery(0);
    input.focus();
  };
  $("#open-document").onclick = () => openDocument(selected);
  mode.onchange = fuzzy.onchange = () => updateQuery(0);
  author.onchange = () => scheduleDocuments(0);
  mobile.addEventListener("change", () => choose(selected));
  scheduleDocuments(0);
}
