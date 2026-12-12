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
    const response =
      kind === "analyze"
        ? await fetch(kind, { method: "POST", body: params.get("text"), signal })
        : await fetch(kind + "?" + params, { signal });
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

function draw() {
  dismiss();
  const line = current[split] || [];
  const byPos = $("#color-by").value === "pos";
  const legend = $("#legend");
  legend.hidden = !byPos || !line.length;
  legend.replaceChildren();
  $("#count").value = current.length ? line.length.toLocaleString("ja-JP") : "–";
  $("#copy-output").disabled = !line.length;
  if (!current.length) return;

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
