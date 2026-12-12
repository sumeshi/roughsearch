"use strict";

// The server and the static build share the same UI and token tuples.
// Only the native development server has an /analyze or /search route.
let runtime,
  worker,
  ready,
  counter = 0;
const jobs = new Map();
const packed = document.getElementById("packed-runtime");
const sentence = $("#sentence"),
  rows = $("#rows"),
  engineButton = $("#engine");
let current = [],
  split = 0,
  label = "surface",
  activeColor = "",
  analysisController,
  debounce,
  noticeTimer;

function loading(message, failed = false) {
  $("#loading").hidden = false;
  $("#message").textContent = message;
  $("#retry").hidden = !failed;
  $("#loading progress").hidden = failed;
}

function toBlob(id, type) {
  const data = document.getElementById(id).textContent;
  const bytes = Uint8Array.fromBase64
    ? Uint8Array.fromBase64(data)
    : Uint8Array.from(atob(data), (c) => c.charCodeAt(0));
  return new Blob([bytes], { type });
}

function startWorker() {
  if (ready) return ready;
  engineButton.disabled = true;
  engineButton.textContent = "Wasm 準備中";
  loading("ブラウザに辞書を読み込んでいます");
  $("#loading progress").value = 0;
  ready = new Promise((resolve, reject) => {
    const script = packed
      ? URL.createObjectURL(toBlob("packed-worker", "text/javascript"))
      : "worker.js";
    worker = new Worker(script, { type: "module" });
    if (packed) URL.revokeObjectURL(script);
    worker.onerror = (event) => {
      const error = new Error(event.message || "WebAssembly worker failed");
      if (!engineButton.classList.contains("online")) {
        reject(error);
        return;
      }
      for (const job of jobs.values()) job.reject(error);
      jobs.clear();
      engineButton.classList.remove("online");
      engineButton.textContent = "Wasm 停止";
      worker.terminate();
      ready = undefined;
      loading("解析処理が停止しました。", true);
    };
    worker.onmessage = ({ data }) => {
      if (data.kind === "progress") {
        $("#loading progress").value = data.value;
        $("#message").textContent = "辞書を読み込み中　" + Math.round(data.value * 100) + "%";
      } else if (data.kind === "ready") {
        $("#loading").hidden = true;
        engineButton.textContent = "WebAssembly で実行中";
        engineButton.classList.add("online");
        resolve();
      } else if (data.id === undefined) {
        reject(new Error(data.error));
      } else {
        const job = jobs.get(data.id);
        if (!job) return;
        jobs.delete(data.id);
        if (data.error) job.reject(new Error(data.error));
        else job.resolve(data.result);
      }
    };
    let bundle;
    if (packed) {
      bundle = {
        wasm: toBlob("packed-wasm", "application/wasm").arrayBuffer(),
        parts: runtime.dictionary.map(({ file }) => toBlob(file, "application/octet-stream")),
      };
      bundle.wasm.then(
        (wasm) =>
          worker.postMessage({ kind: "load", runtime, packed: { wasm, parts: bundle.parts } }, [
            wasm,
          ]),
        reject,
      );
    } else {
      worker.postMessage({ kind: "load", runtime });
    }
  }).catch((error) => {
    console.error(error);
    worker?.terminate();
    ready = undefined;
    loading("辞書を読み込めませんでした。", true);
    engineButton.textContent = "Wasm 読み込み失敗";
    throw error;
  });
  return ready;
}

async function requestData(kind, params, signal) {
  if (!runtime) throw new Error("Not initialized");
  if (!runtime.dictionary) {
    const url = kind === "find" ? "find?" + new URLSearchParams({ q: params.get("q") }) : kind;
    const response =
      kind === "search"
        ? await fetch(kind + "?" + params, { signal })
        : await fetch(url, { method: "POST", body: params.get("text"), signal });
    if (!response.ok) throw new Error("Local server failed");
    return response.json();
  }
  await startWorker();
  signal?.throwIfAborted();
  const id = ++counter;
  return new Promise((resolve, reject) => {
    jobs.set(id, { resolve, reject });
    worker.postMessage({ id, kind, params: Object.fromEntries(params) });
  });
}

function annotate([surface, lemma, normalized, pos, subpos, reading, romaji, start, end]) {
  const category = ["固有名詞", "識別子"].includes(subpos) ? subpos : pos;
  const colors = {
    固有名詞: "violet",
    名詞: "blue",
    識別子: "teal",
    動詞: "coral",
    助詞: "gold",
    助動詞: "mint",
    形容詞: "pink",
    形状詞: "pink",
    副詞: "teal",
  };
  return {
    surface,
    lemma,
    normalized,
    pos,
    subpos,
    reading,
    romaji,
    start,
    end,
    category,
    color: colors[category] || "gray",
  };
}

const tooltip = $("#inspect");
let inspected;

function dismiss() {
  inspected?.classList.remove("active");
  inspected?.removeAttribute("aria-describedby");
  inspected = null;
  tooltip.hidden = true;
}

function inspect(el) {
  dismiss();
  if (!el) return;
  inspected = el;
  const t = current[split][el.dataset.index];
  el.classList.add("active");
  el.setAttribute("aria-describedby", tooltip.id);
  const heading = node("div");
  heading.append(node("strong", t.surface), node("small", "[" + t.start + ":" + t.end + "]"));
  const fields = [
    ["品詞", [t.pos, t.subpos].filter((value) => value && value !== "*").join(" · ")],
    ["原形", t.lemma],
    ["正規化形", t.normalized],
    ["読み", t.reading],
    ["ローマ字", t.romaji],
  ];
  const match = shaded.get(el);
  if (match)
    fields.unshift(["一致スコア", (kinds[match.kind] || match.kind) + " · " + match.score]);
  tooltip.replaceChildren(
    heading,
    ...fields.map(([key, value]) => {
      const row = node("div");
      row.append(node("small", key), node("span", value));
      return row;
    }),
  );
  tooltip.hidden = false;
  const rect = el.getBoundingClientRect();
  const x = rect.left + (rect.width - tooltip.offsetWidth) / 2;
  const above = rect.top - tooltip.offsetHeight - 10;
  tooltip.style.left = Math.max(8, Math.min(x, innerWidth - tooltip.offsetWidth - 8)) + "px";
  tooltip.style.top =
    Math.max(
      8,
      above > 8 ? above : Math.min(rect.bottom + 10, innerHeight - tooltip.offsetHeight - 8),
    ) + "px";
}

rows.onpointerover = (e) => {
  if (e.pointerType === "mouse") inspect(e.target.closest(".token"));
};
rows.onpointerleave = (e) => {
  if (e.pointerType === "mouse") dismiss();
};
rows.onclick = (e) => {
  const el = e.target.closest(".token");
  if (el) inspect(el);
};
rows.addEventListener("focusin", (e) => {
  const el = e.target.closest(".token");
  rows.querySelector('[tabindex="0"]').tabIndex = -1;
  el.tabIndex = 0;
  inspect(el);
});
rows.addEventListener("focusout", dismiss);
rows.onkeydown = (e) => {
  const el = e.target;
  if (e.key === " " || e.key === "Enter") {
    e.preventDefault();
    inspect(el);
    return;
  }
  if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
  e.preventDefault();
  const next = e.key === "ArrowRight" ? el.nextElementSibling : el.previousElementSibling;
  if (next) next.focus();
};
document.addEventListener("pointerdown", (e) => {
  if (!e.target.closest(".token")) dismiss();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") dismiss();
});
window.addEventListener("scroll", () => {
  if (inspected?.matches(":focus-visible")) {
    const rect = inspected.getBoundingClientRect();
    if (rect.bottom > 0 && rect.top < innerHeight) {
      inspect(inspected);
      return;
    }
  }
  dismiss();
});
window.addEventListener("resize", dismiss);

function emphasize() {
  for (const el of rows.children) {
    el.classList.toggle(
      "dim",
      !!activeColor && current[split][el.dataset.index].category !== activeColor,
    );
  }
  for (const el of $("#legend").children) {
    el.setAttribute("aria-pressed", el.textContent === activeColor);
  }
}

async function copyText(text, message) {
  clearTimeout(noticeTimer);
  try {
    await navigator.clipboard.writeText(text);
    $("#notice").textContent = message;
    noticeTimer = setTimeout(() => ($("#notice").textContent = ""), 1900);
  } catch {
    const fallback = node("textarea");
    fallback.value = text;
    fallback.readOnly = true;
    fallback.setAttribute("aria-label", "コピーするテキスト");
    $("#notice").replaceChildren(fallback);
    fallback.select();
    fallback.onblur = () => fallback.remove();
  }
}

// Search the whole source once. All three split modes share code point offsets,
// even when one match crosses several tokens or covers part of a compound.
const findInput = $("#find");
const shaded = new Map();
let finding, findTimer;

function strength(score) {
  // 16 is an exact match. Keep lower tiers legible even for partial matches.
  return 0.25 + 0.75 * Math.sqrt(Math.min(score / 16, 1));
}

function paintMatches() {
  dismiss();
  for (const el of shaded.keys()) {
    el.style.removeProperty("--strength");
    el.classList.remove("match", "selected-match");
  }
  shaded.clear();
  const weights = $("#weights");
  weights.replaceChildren();
  weights.hidden = true;
  const ranges = finding?.ranges;
  rows.classList.toggle("filtering", !!ranges);
  $("#find-prev").hidden = $("#find-next").hidden = !ranges?.length;
  const count = $("#find-count");
  if (!ranges) {
    count.value = finding?.status || "";
    return;
  }

  count.value = ranges.length + " 件";
  const line = current[split];
  const scores = new Map();
  let first = 0;
  for (const match of ranges) {
    while (first < line.length && line[first].end <= match.start) first++;
    match.first = first;
    match.last = first;
    scores.set(match.kind, match.score);
    for (let j = first; j < line.length && line[j].start < match.end; j++) {
      const el = rows.children[j];
      match.last = j;
      if (shaded.get(el)?.score >= match.score) continue;
      shaded.set(el, match);
      el.classList.add("match");
      el.style.setProperty("--strength", strength(match.score));
    }
  }
  if (finding.active >= 0) selectRange(finding.active);
  if (scores.size) {
    weights.append(node("span", "一致スコア"));
    for (const [kind, score] of [...scores].sort((a, b) => b[1] - a[1])) {
      const key = node("span", kinds[kind] || kind);
      key.style.setProperty("--strength", strength(score));
      key.append(node("b", String(score)));
      weights.append(key);
    }
    weights.hidden = false;
  }
}

function setRanges(matches) {
  // Several query terms can describe the same span. Count it once.
  const unique = new Map();
  for (const [kind, start, end, score] of matches) {
    const key = start + ":" + end;
    if (unique.get(key)?.score >= score) continue;
    unique.set(key, { kind, start, end, score: Number(score.toFixed(2)) });
  }
  finding.ranges = [...unique.values()];
  paintMatches();
}

function refreshFind() {
  const text = sentence.value;
  const q = findInput.value.trimStart();
  const original = text === runtime.examples[0].text;
  $("#find-examples").hidden = !!findInput.value || !original;
  $("#find-clear").hidden = !findInput.value;
  if (current.length && finding?.q === q && finding.text === text && !finding.failed) {
    paintMatches();
    return;
  }

  clearTimeout(findTimer);
  finding?.controller.abort();
  finding = undefined;
  if (!q || !current.length) {
    paintMatches();
    return;
  }
  finding = { q, text, controller: new AbortController(), status: "検索中…", active: -1 };
  if (!current[split].length) return setRanges([]);
  if (original && Object.hasOwn(runtime.findExamples, q)) {
    return setRanges(runtime.findExamples[q]);
  }
  paintMatches();
  const { signal } = finding.controller;
  findTimer = setTimeout(async () => {
    try {
      const result = await requestData("find", new URLSearchParams({ q, text }), signal);
      if (!signal.aborted) setRanges(result.matches);
    } catch {
      if (signal.aborted) return;
      finding.status = "検索できません";
      finding.failed = true;
      paintMatches();
    }
  }, 100);
}

function selectRange(index) {
  rows.querySelectorAll(".selected-match").forEach((el) => el.classList.remove("selected-match"));
  finding.active = index;
  $("#find-count").value = index + 1 + " / " + finding.ranges.length;
  const { first, last } = finding.ranges[index];
  for (let j = first; j <= last; j++) rows.children[j]?.classList.add("selected-match");
}

function moveMatch(step) {
  const n = finding?.ranges?.length;
  if (!n) return;
  const base = finding.active < 0 && step < 0 ? 0 : finding.active;
  dismiss();
  selectRange((base + step + n) % n);
  const index = finding.ranges[finding.active].first;
  rows.children[index]?.scrollIntoView({ block: "nearest" });
}

function setFind(value) {
  findInput.value = value;
  findInput.focus();
  refreshFind();
}

function initFind() {
  for (const q of Object.keys(runtime.findExamples)) {
    const button = node("button", q);
    button.onclick = () => setFind(q);
    $("#find-examples").append(button);
  }
  findInput.oninput = refreshFind;
  findInput.onkeydown = (e) => {
    if (e.isComposing) return;
    if (e.key === "Enter") {
      e.preventDefault();
      moveMatch(e.shiftKey ? -1 : 1);
    } else if (e.key === "Escape") setFind("");
  };
  $("#find-clear").onclick = () => setFind("");
  $("#find-next").onclick = () => moveMatch(1);
  $("#find-prev").onclick = () => moveMatch(-1);
}

function draw() {
  dismiss();
  const line = current[split] || [];
  const byPos = $("#color-by").value === "pos";
  const legend = $("#legend");
  legend.hidden = !byPos || !line.length;
  legend.replaceChildren();
  $("#count").value = current.length ? line.length.toLocaleString("ja-JP") : "–";
  $("#copy-output").disabled = !line.length;
  if (!current.length) return refreshFind();

  // Offsets are Unicode code points. Retain spaces and line breaks between tokens.
  const points = Array.from(sentence.value);
  const fragment = document.createDocumentFragment();
  const categories = new Map();
  let last = 0;
  line.forEach((t, index) => {
    if (last < t.start) fragment.append(points.slice(last, t.start).join(""));
    const el = node("span", t[label], "token");
    el.dataset.index = index;
    el.tabIndex = index ? -1 : 0;
    el.setAttribute("role", "button");
    if (byPos) {
      el.classList.add(t.color);
      categories.set(t.category, t.color);
    }
    fragment.append(el);
    last = t.end;
  });
  if (last < points.length) fragment.append(points.slice(last).join(""));
  rows.replaceChildren(fragment);
  rows.classList.toggle("by-token", !byPos);
  for (const [category, color] of categories) {
    const key = node("button", category, color);
    key.title = category + "を強調";
    key.onclick = () => {
      activeColor = activeColor === category ? "" : category;
      emphasize();
    };
    legend.append(key);
  }
  if (!categories.has(activeColor)) activeColor = "";
  if (byPos && line.length) emphasize();
  refreshFind();
}

function analyze() {
  analysisController?.abort();
  clearTimeout(debounce);
  const text = sentence.value;
  const length = Array.from(text).length;
  $("#length").value = length.toLocaleString("ja-JP");
  $("#source").hidden = text !== runtime.examples[0].text;
  $("#erase").disabled = $("#copy-input").disabled = !length;
  const example = runtime.examples.find((e) => e.text === text);
  if (length > runtime.maxCharacters) {
    current = [];
    draw();
    rows.replaceChildren(
      node(
        "p",
        runtime.maxCharacters.toLocaleString("ja-JP") + " 文字以内で入力してください。",
        "empty",
      ),
    );
    return;
  }
  if (!text.trim() || example) {
    current = example ? example.tokens.map((line) => line.map(annotate)) : [[], [], []];
    draw();
    return;
  }

  current = [];
  draw();
  rows.replaceChildren(node("p", "解析中…", "empty"));
  analysisController = new AbortController();
  const { signal } = analysisController;
  debounce = setTimeout(async () => {
    try {
      const result = await requestData("analyze", new URLSearchParams({ text }), signal);
      if (signal.aborted) return;
      current = result.tokens.map((line) => line.map(annotate));
      draw();
    } catch {
      if (!signal.aborted) rows.replaceChildren(node("p", "解析できませんでした。", "empty"));
    }
  }, 100);
}

function buttonGroup(selector, choose) {
  const buttons = document.querySelectorAll(selector + " button");
  buttons.forEach((button, index) => {
    button.onclick = () => {
      buttons.forEach((el) => el.setAttribute("aria-pressed", el === button));
      choose(button, index);
      draw();
    };
  });
}

function switchTab() {
  dismiss();
  const search = location.hash === "#search";
  $("#tokens").hidden = search;
  $("#search").hidden = !search;
  document.title = (search ? "文書検索" : "Tokenizer") + " · roughsearch";
  document.querySelectorAll(".tabs a").forEach((a) => {
    if (a.hash === (search ? "#search" : "#tokens")) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
  if (search && !data) {
    if (runtime.documents) $("#size").textContent = runtime.documents.length;
    schedule(0);
  }
  window.scrollTo(0, 0);
}

async function boot() {
  runtime = packed ? JSON.parse(packed.textContent) : await (await fetch("runtime.json")).json();
  $("#version").textContent = "v" + runtime.version;
  initFind();
  sentence.value = runtime.examples[0].text;
  const presets = $("#presets");
  runtime.examples.forEach((example, index) => presets.add(new Option(example.label, index)));
  presets.onchange = () => {
    sentence.value = runtime.examples[presets.value].text;
    presets.value = "";
    analyze();
  };
  $("#color-by").onchange = draw;
  sentence.oninput = analyze;
  $("#erase").onclick = () => {
    sentence.value = "";
    sentence.focus();
    analyze();
  };
  $("#copy-input").onclick = () => copyText(sentence.value, "入力文をコピーしました");
  $("#copy-output").onclick = () =>
    copyText(current[split].map((t) => t[label]).join(" "), "分かち書きをコピーしました");
  buttonGroup(".modes", (_, index) => (split = index));
  buttonGroup(".annotations", (button) => (label = button.dataset.label));
  if (runtime.dictionary) {
    const size = Math.ceil(runtime.dictionary.reduce((n, p) => n + p.size, 0) / 2 ** 20);
    engineButton.textContent = packed
      ? "WebAssembly を起動"
      : "Wasm を起動 · 初回 " + size + " MiB";
    engineButton.disabled = false;
    engineButton.title = packed
      ? "辞書はこのファイルに含まれています"
      : "自由入力や文書検索でも自動で起動し、初回に辞書をダウンロードします。";
    $("#engine-help").textContent =
      "例文と検索例は事前に解析済みです。その他の入力や文書検索では SudachiDict Core を読み込み、ブラウザ内で処理します。入力は送信されません。検索には rs.compile() と同じ照合処理を使います。";
    $("#licenses").hidden = false;
    if (packed)
      $("#licenses").href = URL.createObjectURL(
        new Blob([$("#legal").textContent], { type: "text/plain;charset=utf-8" }),
      );
    engineButton.onclick = $("#retry").onclick = async () => {
      try {
        await startWorker();
        if ($("#search").hidden) analyze();
        else schedule(0);
      } catch {
        /* retry is available in the status panel */
      }
    };
  } else {
    engineButton.textContent = "Python · ローカル実行";
    engineButton.classList.add("online");
    $("#engine-help").textContent =
      "ローカルの Python サーバーで解析し、文書検索には rs.Index() を使います。";
  }
  window.addEventListener("hashchange", switchTab);
  analyze();
  switchTab();
}

boot().catch((error) => {
  console.error(error);
  loading("デモを開始できませんでした。", true);
  $("#retry").onclick = () => location.reload();
});
