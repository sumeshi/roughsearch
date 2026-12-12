// This module is used by the static site only. All user text stays in this worker.
import init, { Dictionary } from "./engine/roughsearch.js";

let engine, documents, version;
const pageSize = 5;

async function load(runtime, packed) {
  documents = runtime.documents;
  version = runtime.version;
  if (packed) {
    await init({ module_or_path: packed.wasm });
  } else {
    await init();
  }
  const dictionary = Dictionary.start();
  const total = runtime.dictionary.reduce((sum, block) => sum + block.size, 0);
  const cacheName = "roughsearch-core-20260116";
  const cache = !packed && self.caches ? await caches.open(cacheName).catch(() => null) : null;
  try {
    let received = 0;
    for (const { file, size } of runtime.dictionary) {
      const url = "./engine/" + file;
      const cached = cache && (await cache.match(url));
      const response = packed
        ? new Response(packed.parts.shift())
        : cached || (await fetch(url, { cache: "force-cache" }));
      if (!response.ok) throw new Error("Dictionary download failed");
      const copy = !cached && cache ? response.clone() : null;
      const reader = response.body.pipeThrough(new DecompressionStream("gzip")).getReader();
      while (true) {
        const chunk = await reader.read();
        if (chunk.done) break;
        dictionary.append(chunk.value);
      }
      if (copy) await cache.put(url, copy).catch(() => {});
      received += size;
      postMessage({ kind: "progress", value: received / total });
    }
    engine = dictionary.finish();
  } catch (error) {
    // A partial response should not break future retries.
    if (cache) await caches.delete(cacheName).catch(() => {});
    throw error;
  }
  postMessage({ kind: "ready" });
}

function findMatches({ q, text }) {
  const matcher = engine.compile(q, "prefix", false);
  try {
    const [, reasons] = JSON.parse(matcher.inspect(text));
    return { matches: reasons.map(([, kind, , , start, end, score]) => [kind, start, end, score]) };
  } finally {
    matcher.free();
  }
}

function search({ q, mode, fuzzy, category, cursor }) {
  const start = performance.now();
  const matcher = engine.compile(q, mode, fuzzy === "1");
  const results = [],
    facets = {};
  try {
    for (const [id, [group, title, body]] of documents.entries()) {
      const [score, reasons] = JSON.parse(matcher.inspect(title + "\n" + body));
      if (!score) continue;
      facets[group] = (facets[group] || 0) + 1;
      if (category && group !== category) continue;
      // Our direct matcher sees one string. Project its code point ranges
      // back onto the two displayed fields, including multi-line phrases.
      const matches = [];
      const length = Array.from(title).length;
      for (const [, kind, term, , start, end] of reasons) {
        for (const [field, text, offset] of [
          ["title", title, 0],
          ["body", body, length + 1],
        ]) {
          const points = Array.from(text);
          const a = Math.max(0, start - offset),
            b = Math.min(points.length, end - offset);
          if (a < b)
            matches.push({
              field,
              kind,
              term,
              start: a,
              end: b,
              text: points.slice(a, b).join(""),
            });
        }
      }
      const term = matches[0]?.text || "";
      results.push({ id, score, title, body, category: group, matches, term });
    }
  } finally {
    matcher.free();
  }
  if (category) facets[category] ??= 0;
  results.sort((a, b) => b.score - a.score || a.id - b.id);
  const offset = Number(cursor || 0),
    next = offset + pageSize;
  const hits = results.slice(offset, next);
  for (const hit of hits) {
    const tokens = JSON.parse(engine.analyze(hit.term))[2];
    hit.reading = tokens.map((t) => t[5]).join("");
    hit.roman = tokens.map((t) => t[6]).join("");
  }
  return {
    version,
    count: documents.length,
    total: results.length,
    facets,
    hits,
    suggestions: [...new Set(results.map((item) => item.term).filter(Boolean))].slice(0, 4),
    ms: Number((performance.now() - start).toFixed(2)),
    cursor: next < results.length ? String(next) : null,
  };
}

self.onmessage = async ({ data }) => {
  const { id, kind, params } = data;
  try {
    if (kind === "load") {
      await load(data.runtime, data.packed);
      return;
    }
    let result;
    if (kind === "analyze") result = { tokens: JSON.parse(engine.analyze(params.text)) };
    else if (kind === "find") result = findMatches(params);
    else result = search(params);
    postMessage({ id, result });
  } catch (error) {
    postMessage({ id, error: String(error) });
  }
};
