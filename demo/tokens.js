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
const modeLabels = ["短単位", "中単位", "長単位"];
const modeColors = ["coral", "teal", "violet"];
let current = [],
  chosen,
  label = "pos",
  activeColor = "",
  sequence = 0,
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
    const response = await fetch(kind + "?" + params, { signal });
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

function inspect(token, button, modeIndex) {
  chosen = { token, modeIndex };
  rows.querySelectorAll(".token").forEach((el) => el.setAttribute("aria-pressed", el === button));
  const panel = $("#inspect");
  const word = node("strong", token.surface);
  const title = node("div", undefined, "selection");
  title.append(
    node("small", "モード " + "ABC"[modeIndex] + "　[" + token.start + ":" + token.end + "]"),
    word,
  );
  const pos = token.pos + (token.subpos && token.subpos !== "*" ? " · " + token.subpos : "");
  const fields = [
    ["品詞", pos],
    ["原形", token.lemma],
    ["正規化形", token.normalized],
    ["読み", token.reading],
    ["ローマ字", token.romaji],
  ];
  panel.replaceChildren(
    title,
    ...fields.map(([label, value]) => {
      const entry = node("div");
      entry.append(node("small", label), node("span", value));
      return entry;
    }),
  );
  panel.hidden = false;
}

function emphasize() {
  rows
    .querySelectorAll(".token")
    .forEach((el) =>
      el.classList.toggle("dim", !!activeColor && el.dataset.category !== activeColor),
    );
  $("#legend")
    .querySelectorAll("button")
    .forEach((el) => el.setAttribute("aria-pressed", el.textContent === activeColor));
}

async function copyLine(line, button) {
  const text = line.map((t) => t.surface).join(" ");
  try {
    await navigator.clipboard.writeText(text);
    $("#notice").textContent = "分かち書きをコピーしました";
    clearTimeout(noticeTimer);
    noticeTimer = setTimeout(() => ($("#notice").textContent = ""), 1900);
  } catch {
    const fallback = node("textarea");
    fallback.value = text;
    fallback.readOnly = true;
    fallback.setAttribute("aria-label", "分かち書き");
    $("#notice").replaceChildren(fallback);
    fallback.select();
    fallback.onblur = () => {
      fallback.remove();
      button.focus();
    };
  }
}

function draw(tokens, length) {
  if (tokens) current = tokens.map((line) => line.map(annotate));
  const grouped = $("#color-by").value === "mode";
  $(".colors").hidden = !current[0]?.length;
  rows.replaceChildren();
  $("#legend").replaceChildren();
  $("#inspect").hidden = true;
  if (!current[0]?.length) {
    rows.append(node("p", "文章を入力するか、例文を選んでください。", "empty"));
    return;
  }
  const legend = new Map();
  const longest = current[2].reduce((best, t) =>
    t.end - t.start > best.end - best.start ? t : best,
  );
  const pick =
    chosen && current[chosen.modeIndex]?.includes(chosen.token)
      ? chosen
      : { token: longest, modeIndex: 2 };
  let initial;
  current.forEach((line, i) => {
    const row = node("section", undefined, "mode-row");
    const heading = node("div", undefined, "mode-name " + modeColors[i]);
    const name = node("div");
    name.append(node("strong", modeLabels[i]), node("small", line.length + " 語"));
    heading.append(node("b", "ABC"[i]), name);
    const track = node("div", undefined, "track");
    track.style.setProperty("--length", length);
    // Equal columns align source positions across A, B, and C. Wrap long
    // text and narrow screens without breaking individual words apart.
    if (length <= 20 && label === "pos") track.classList.add("aligned");
    for (const t of line) {
      const color = grouped ? modeColors[i] : t.color;
      const category = grouped ? "ABC"[i] + " " + modeLabels[i] : t.category;
      legend.set(category, color);
      const button = node("button", undefined, "token " + color);
      button.style.gridColumn = t.start + 1 + " / " + (t.end + 1);
      button.dataset.category = category;
      button.title = t.surface + "　" + t.reading + "　" + t.category;
      button.append(
        node("strong", t.surface),
        node("small", label === "pos" ? t.category : t[label]),
      );
      button.onclick = () => inspect(t, button, i);
      track.append(button);
      if (pick.token === t && i === pick.modeIndex) initial = button;
    }
    const copy = node("button", undefined, "copy-line");
    copy.append(icon("copy"));
    copy.title = "モード " + "ABC"[i] + " の分かち書きをコピー";
    copy.setAttribute("aria-label", copy.title);
    copy.onclick = () => copyLine(line, copy);
    row.append(heading, track, copy);
    rows.append(row);
  });
  for (const [category, color] of legend) {
    const key = node("button", category, color);
    key.title = category + "を強調";
    key.onclick = () => {
      activeColor = activeColor === category ? "" : category;
      emphasize();
    };
    $("#legend").append(key);
  }
  if (!legend.has(activeColor)) activeColor = "";
  emphasize();
  inspect(pick.token, initial, pick.modeIndex);
}

function refreshLabels() {
  document
    .querySelectorAll(".annotations button")
    .forEach((el) => el.setAttribute("aria-pressed", el.dataset.label === label));
  rows.querySelectorAll(".track").forEach((track, i) => {
    track.classList.toggle("aligned", Array.from(sentence.value).length <= 20 && label === "pos");
    track.querySelectorAll(".token small").forEach((el, j) => {
      const t = current[i][j];
      el.textContent = label === "pos" ? t.category : t[label];
    });
  });
}

function analyze() {
  const key = ++sequence;
  clearTimeout(debounce);
  const text = sentence.value;
  const length = Array.from(text).length;
  $("#length").value = length + " / 500";
  $("#erase").hidden = !length;
  const example = runtime.examples.find((e) => e.text === text);
  $("#presets")
    .querySelectorAll("button")
    .forEach((el) => el.setAttribute("aria-pressed", el.textContent === example?.label));
  chosen = undefined;
  if (
    !text.trim() ||
    (example && runtime.dictionary && !engineButton.classList.contains("online"))
  ) {
    draw(example?.tokens || [], length);
    return;
  }
  if (runtime.dictionary && !engineButton.classList.contains("online")) {
    $(".colors").hidden = true;
    $("#inspect").hidden = true;
    rows.replaceChildren(node("p", "辞書の準備ができたら自動で解析します。", "empty"));
  }
  debounce = setTimeout(async () => {
    try {
      const result = await requestData("analyze", new URLSearchParams({ text }));
      if (key === sequence) draw(result.tokens, length);
    } catch {
      if (key !== sequence) return;
      rows.replaceChildren(node("p", "解析できませんでした。", "empty"));
      $(".colors").hidden = true;
      $("#inspect").hidden = true;
    }
  }, 80);
}

function switchTab() {
  const search = location.hash === "#search";
  $("#tokens").hidden = search;
  $("#search").hidden = !search;
  document.title = (search ? "文書検索" : "トークンの可視化") + " · roughsearch";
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
  for (const e of runtime.examples) {
    const button = node("button", e.label);
    button.onclick = () => {
      sentence.value = e.text;
      analyze();
    };
    $("#presets").append(button);
  }
  $("#color-by").onchange = () => {
    activeColor = "";
    draw(null, Array.from(sentence.value).length);
  };
  sentence.oninput = analyze;
  $("#erase").onclick = () => {
    sentence.value = "";
    sentence.focus();
    analyze();
  };
  document.querySelectorAll(".annotations button").forEach((button) => {
    button.onclick = () => {
      label = button.dataset.label;
      refreshLabels();
    };
  });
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
      "例文は事前に解析済みです。自由入力と文書検索では SudachiDict Core を読み込み、ブラウザ内で処理します。入力は送信されません。検索には rs.compile() と同じ照合処理を使います。";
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
