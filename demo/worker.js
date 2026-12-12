// This module is used by the static site only. All user text stays in this worker.
import init, { Dictionary } from "./engine/roughsearch.js";

let engine, documents;

async function load(runtime, packed) {
  documents = runtime.documents;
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

function findMatches({ q, text, mode, fuzzy }) {
  const matcher = engine.compile(q, mode, fuzzy === "1");
  try {
    const [, reasons] = JSON.parse(matcher.inspect(text));
    return { matches: reasons.map(([, kind, , , start, end, score]) => [kind, start, end, score]) };
  } finally {
    matcher.free();
  }
}

function search({ q, mode, fuzzy }) {
  const start = performance.now();
  const matcher = engine.compile(q, mode, fuzzy === "1");
  const results = [];
  try {
    for (const [id, [, title, body]] of documents.entries()) {
      const [score, reasons] = JSON.parse(matcher.inspect(title + "\n" + body));
      if (!score) continue;
      const term = reasons[0]?.[3] || "";
      const tokens = JSON.parse(engine.analyze(term))[2];
      const reading = tokens.map((t) => t[5]).join("");
      const roman = tokens.map((t) => t[6]).join("");
      results.push([id, score, reasons, reading, roman]);
    }
  } finally {
    matcher.free();
  }
  return { results, ms: performance.now() - start };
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
