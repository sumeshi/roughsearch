"use strict";
const $ = selector => document.querySelector(selector);
const input = $("#query"), mode = $("#mode"), category = $("#category"), fuzzy = $("#fuzzy");
const examples = ["認証", "にんしょう", "ninshou", "にんsh", "さとうたろう", "パイソン", "ログインできない"];
const kinds = {exact:"単語一致", prefix:"前方一致", reading:"読み一致", reading_prefix:"読みの前方一致",
  variant:"表記ゆれ", variant_prefix:"表記ゆれ・前方", phrase:"フレーズ", partial:"部分一致", fuzzy:"あいまい一致"};
const icons = {"ガイド":"book","リファレンス":"code","FAQ":"question","連絡先":"person"};
const mobile = window.matchMedia("(max-width:560px)");
let historyKeys = [null], data, selected, timer, controller, moment = 0, copyTimeout;

function node(tag, text, cls) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (cls) element.className = cls;
  return element;
}
function icon(id) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns,"svg"), use = document.createElementNS(ns,"use");
  svg.classList.add(id);
  use.setAttribute("href","#"+id);
  svg.append(use);
  return svg;
}
function chips(target, labels) {
  target.replaceChildren(...labels.map(label => {
    const button = node("button", label);
    button.onclick = () => {
      input.value = label;
      if (target.id === "examples") {
        category.value = "";
        mode.value = "prefix";
        fuzzy.checked = false;
      }
      schedule(0);
      input.focus();
    };
    return button;
  }));
}

// Rust offsets count Unicode code points. JS slice() on a string uses UTF-16.
function marked(hit, field, tag, cls) {
  const parent = node(tag, undefined, cls), text = Array.from(hit[field]);
  let cursor = 0;
  for (const m of hit.matches.filter(m => m.field === field)) {
    if (m.end <= cursor) continue;
    parent.append(text.slice(cursor,m.start).join(""),node("mark",text.slice(Math.max(cursor,m.start),m.end).join("")));
    cursor = m.end;
  }
  parent.append(text.slice(cursor).join(""));
  return parent;
}
function describe(hit) {
  const main = hit.matches.find(m=>m.field==="title") || hit.matches[0];
  return kinds[main?.kind] || "一致";
}
function choose(hit) {
  selected = hit;
  $(".inline-detail")?.remove();
  const card = $("#detail");
  card.replaceChildren();
  if (!hit) {
    card.append(node("p","検索結果を選択すると表示されます。","empty"));
    return;
  }
  const term = node("div",undefined,"term");
  term.append(node("strong",hit.term),node("span",describe(hit),"badge"));
  const items = node("dl");
  const fields = [...new Set(hit.matches.map(m => m.field==="title"?"タイトル":"本文"))].join("、");
  for (const [label,value] of [["読み",hit.reading],["ローマ字",hit.roman],["一致箇所",fields],["スコア",hit.score.toFixed(3)]]) {
    items.append(node("dt", label), node("dd",value,["ローマ字","スコア"].includes(label)?"roman":""));
  }
  card.append(term,items);
  for (const row of document.querySelectorAll(".hit")) {
    const current = row.dataset.id===String(hit.id);
    row.setAttribute("aria-pressed",current);
    if (current && mobile.matches) {
      row.after(node("div",[hit.term,hit.reading,hit.roman].join("  ·  "),"inline-detail"));
    }
  }
}
function render(result) {
  data = result;
  $("#version").textContent = "v"+result.version;
  $("#size").textContent = result.count;
  $("#total").textContent = result.total;
  $("#ms").textContent = result.ms.toFixed(2)+" ms";
  const rows = $("#hits");
  rows.replaceChildren();
  const categoryName = category.value;
  category.replaceChildren(new Option("すべて",""),...Object.entries(result.facets)
    .map(([name,count])=>new Option(name+" ("+count+")",name)));
  category.value = categoryName;
  chips($("#suggestions"), result.suggestions);
  if (!result.suggestions.length) $("#suggestions").textContent="候補なし";
  if (!result.hits.length) {
    rows.append(node("p",input.value.trim()?"一致する文書がありません。検索語や条件を変えてください。":"検索語を入力するか、入力例を選んでください。","empty"));
  }
  const top = result.hits[0]?.score || 1;
  result.hits.forEach(hit => {
    const row = node("button", undefined, "hit");
    row.dataset.id = hit.id;
    const content = node("span",undefined,"content");
    content.append(node("span",hit.category+"　·　"+describe(hit),"label"),
      marked(hit,"title","strong"),marked(hit,"body","span","excerpt"));
    const score = node("span",hit.score.toFixed(2),"score");
    score.setAttribute("aria-label","スコア "+hit.score.toFixed(2));
    const meter = node("span",undefined,"meter"), fill = node("span");
    fill.style.width = Math.min(100,hit.score/top*100)+"%";
    meter.append(fill);
    score.append(meter);
    row.append(icon(icons[hit.category] || "file"),content,score);
    row.onclick = () => { choose(hit); sample(); };
    rows.append(row);
  });
  choose(result.hits[0]);
  const start = 5*(historyKeys.length-1);
  $(".paging").hidden = !start && !result.cursor;
  $("#prev").disabled = !start;
  $("#next").disabled = !result.cursor;
  $("#range").textContent = (start+1)+"–"+(start+result.hits.length)+" / "+result.total;
}
function sample() {
  const code = $("#python");
  if (runtime.dictionary) {
    const text = selected ? selected.title + "\n" + selected.body : "";
    code.replaceChildren(node("b","import"), " roughsearch ", node("b","as"), " rs\n\n",
      "query = rs.compile(\n    ",node("i",JSON.stringify(input.value)),
      ",\n    mode=",node("i",JSON.stringify(mode.value)),fuzzy.checked?",\n    fuzzy=True,":",",
      "\n)\ntext = ",node("i",JSON.stringify(text)), "\nquery.score(text)");
    return;
  }
  code.replaceChildren(node("b","import")," roughsearch ",node("b","as")," rs\n\nindex = rs.Index()\n");
  const hit = selected;
  if (hit) {
    code.append("index.add(1, ",node("i",JSON.stringify(hit.body)),",\n    title=",node("i",JSON.stringify(hit.title)));
    if (category.value) code.append(",\n    metadata={\"category\": ",node("i",JSON.stringify(category.value)),"}");
    code.append(")\n");
  }
  code.append("hits = index.search(\n    ",node("i",JSON.stringify(input.value)),",\n    mode=",node("i",JSON.stringify(mode.value)),",");
  if (category.value) code.append("\n    filters={\"category\": ",node("i",JSON.stringify(category.value)),"},");
  if (fuzzy.checked) code.append("\n    fuzzy=True,");
  code.append("\n)");
}
function schedule(delay=100, paging=false) {
  clearTimeout(timer);
  controller?.abort();
  const key = ++moment;
  if (!paging) historyKeys=[null];
  fuzzy.disabled = mode.value==="phrase";
  if (fuzzy.disabled) fuzzy.checked=false;
  $("#clear").style.visibility = input.value?"visible":"hidden";
  $("#prev").disabled = $("#next").disabled = true;
  document.querySelectorAll("#examples button").forEach(b=>b.setAttribute("aria-pressed",b.textContent===input.value));
  timer=setTimeout(async ()=>{
    controller=new AbortController();
    const params=new URLSearchParams({q:input.value,mode:mode.value,category:category.value,fuzzy:fuzzy.checked?"1":"0"});
    if (historyKeys.at(-1)) params.set("cursor",historyKeys.at(-1));
    try {
      const result = await requestData("search",params,controller.signal);
      if (key!==moment) return;
      render(result);
      sample();
    } catch(error) {
      if (key!==moment || error.name==="AbortError") return;
      render({version:data?.version||"",count:data?.count||0,hits:[],total:0,ms:0,facets:{},suggestions:[]});
      $("#hits").replaceChildren(node("p","検索できませんでした。条件とサーバーの状態を確認してください。","empty"));
      $(".paging").hidden=true;
    }
  },delay);
}
chips($("#examples"),examples);
$("#next").onclick = () => {historyKeys.push(data.cursor);schedule(0,true)};
$("#prev").onclick = () => {historyKeys.pop();schedule(0,true)};
$("#clear").onclick = () => {input.value="";category.value="";schedule(0);input.focus()};
$("#help").onclick = () => $("dialog").showModal();
$("dialog button").onclick = () => $("dialog").close();
$("#copy-python").onclick = async () => {
  try {
    await navigator.clipboard.writeText($("#python").textContent);
    $("#copy-python").textContent="コピーしました";
  } catch {
    window.getSelection().selectAllChildren($("#python"));
    $("#copy-python").textContent="選択しました";
  }
  clearTimeout(copyTimeout);
  copyTimeout=setTimeout(()=>$("#copy-python").replaceChildren(icon("copy")),1600);
};
$("form").onsubmit = e => {e.preventDefault();schedule(0)};
input.oninput = () => schedule();
[mode,category,fuzzy].forEach(el=>el.onchange=()=>schedule(0));
mobile.addEventListener("change",()=>choose(selected));
