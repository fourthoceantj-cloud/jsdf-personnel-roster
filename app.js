"use strict";
let AP=null, ORG=null, tab="org", shown=100, detail=null;
const $=id=>document.getElementById(id);
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
// row: [date,name,rankIdx,branchIdx,catIdx,kindIdx,positionKey,newPosition,previous,sourceIdx,rankGroupIdx]
const R=r=>({date:r[0],name:r[1],rank:AP.dict.rank[r[2]],branch:AP.dict.branch[r[3]],cat:AP.dict.category[r[4]],kind:AP.dict.kind[r[5]],pos:r[6],newPos:r[7],prev:r[8],src:AP.dict.source[r[9]],rankGroup:AP.dict.rankGroup[r[10]]});
let rows=[];
function keywords(){return $("q").value.trim().split(/\s+/).filter(Boolean)}
function matchText(text,kws){return kws.every(k=>text.includes(k))}
function filtered(){
  const kws=keywords(),br=$("branch").value,cat=$("category").value,ym=$("ym").value,prev=$("prev").checked;
  return rows.filter(r=>{
    if(br&&r.branch!==br)return false;
    if(cat&&r.cat!==cat)return false;
    if(ym&&!r.date.startsWith(ym))return false;
    if(kws.length){const t=r.name+" "+r.pos+" "+r.newPos+" "+r.rank+" "+r.branch+(prev?" "+r.prev:"");if(!matchText(t,kws))return false}
    return true});
}
function card(r){
  return `<article class="card"><div class="pos"><span class="badge">${esc(r.branch)}</span><span class="badge">${esc(r.cat)}</span><span class="badge">${esc(r.kind)}</span> ${esc(r.date)}付</div>
  <div class="name" data-person="${esc(r.name)}">${esc(r.name)} <small>${esc(r.rank)}</small></div>
  <div class="detail"><span class="poslink" data-position="${esc(r.pos)}">${esc(r.newPos)}</span>${r.prev?`<br>前職：${esc(r.prev)}`:""}<br><a href="${esc(r.src)}" target="_blank" rel="noopener">原文PDF</a></div></article>`;
}
function bindLinks(){
  document.querySelectorAll("[data-person]").forEach(e=>e.onclick=()=>{detail={type:"person",key:e.dataset.person};render()});
  document.querySelectorAll("[data-position]").forEach(e=>e.onclick=()=>{detail={type:"position",key:e.dataset.position};render()});
}
function updateBlock(){
  return `<div class="update-row">
    <a class="update-btn" href="https://github.com/fourthoceantj-cloud/jsdf-personnel-roster/actions/workflows/update.yml" target="_blank" rel="noopener">人事発令の確認・更新（管理者用）</a>
    <span class="update-note">毎週月曜 09:00（JST）に自動取込します。手動実行できるのはリポジトリ管理者のみです。</span>
  </div>`;
}
function renderAppointments(){
  const list=filtered();
  $("main").innerHTML=`<p class="count">${list.length.toLocaleString()}件（新しい順）</p><div class="grid">${list.slice(0,shown).map(card).join("")}</div>`+
    (list.length>shown?`<button class="more" id="more">さらに表示</button>`:"")+updateBlock();
  const m=$("more"); if(m)m.onclick=()=>{shown+=200;render()};
  bindLinks();
}
function renderPersons(){
  const list=filtered(),map=new Map();
  for(const r of list){if(!map.has(r.name))map.set(r.name,{name:r.name,latest:r,count:0});map.get(r.name).count++}
  const persons=[...map.values()].sort((a,b)=>b.latest.date.localeCompare(a.latest.date));
  $("main").innerHTML=`<p class="count">${persons.length.toLocaleString()}名</p><div class="grid">${persons.slice(0,shown).map(p=>card(p.latest).replace("</article>",`<div class="detail">収録発令 ${p.count}件（氏名クリックで経歴）</div></article>`)).join("")}</div>`+
    (persons.length>shown?`<button class="more" id="more">さらに表示</button>`:"");
  const m=$("more"); if(m)m.onclick=()=>{shown+=200;render()};
  bindLinks();
}
function positionSummaries(list){
  const map=new Map();
  for(const r of list){ // rows are newest first
    if(!map.has(r.pos))map.set(r.pos,{pos:r.pos,branch:r.branch,count:0,holder:null,departed:false,latest:r});
    const s=map.get(r.pos);s.count++;
    if(!s.holder&&r.kind==="就任")s.holder=r;
  }
  for(const s of map.values()){
    if(s.holder&&s.latest.kind==="退職"&&s.latest.date>=s.holder.date)s.departed=true;
  }
  return [...map.values()].sort((a,b)=>a.pos.localeCompare(b.pos,"ja"));
}
function renderPositions(){
  const list=filtered(),sums=positionSummaries(list);
  $("main").innerHTML=`<p class="count">${sums.length.toLocaleString()}役職（現在の就任者は収録範囲内の最新就任発令から判定）</p><div class="grid">${sums.slice(0,shown).map(s=>`
    <article class="card"><div class="pos"><span class="badge">${esc(s.branch)}</span> 歴代発令 ${s.count}件</div>
    <div class="name poslink" data-position="${esc(s.pos)}" style="font-size:16px">${esc(s.pos)}</div>
    <div class="detail">${s.holder?`現在の就任者：<b class="poslink" data-person="${esc(s.holder.name)}">${esc(s.holder.name)}</b>（${esc(s.holder.rank)}、${esc(s.holder.date)}付）${s.departed?' <span class="departed">※その後退職発令あり</span>':""}`:"就任者は未収録（空席とは限りません）"}</div></article>`).join("")}</div>`+
    (sums.length>shown?`<button class="more" id="more">さらに表示</button>`:"");
  const m=$("more"); if(m)m.onclick=()=>{shown+=200;render()};
  bindLinks();
}
function renderPerson(name){
  const list=rows.filter(r=>r.name===name).slice().reverse();
  $("main").innerHTML=`<button class="more" id="back">← 一覧に戻る</button><h2>${esc(name)}</h2><p class="count">経歴タイムライン（古い順、${list.length}件）</p>
  <div class="timeline">${list.map(r=>`<div class="item"><div class="date">${esc(r.date)}付 ／ ${esc(r.branch)} ／ ${esc(r.cat)} ／ ${esc(r.kind)}</div>
  <div><b>${esc(r.rank)}</b>　<span class="poslink" data-position="${esc(r.pos)}">${esc(r.newPos)}</span></div>
  ${r.prev?`<div class="holder">前職：${esc(r.prev)}</div>`:""}<div class="holder"><a href="${esc(r.src)}" target="_blank" rel="noopener">原文PDF</a></div></div>`).join("")}</div>`;
  $("back").onclick=()=>{detail=null;render()}; bindLinks();
}
function renderPosition(pos){
  const list=rows.filter(r=>r.pos===pos);
  const sums=positionSummaries(list),s=sums[0];
  $("main").innerHTML=`<button class="more" id="back">← 一覧に戻る</button><h2>${esc(pos)}</h2>
  <p class="count">${s&&s.holder?`現在の就任者：${esc(s.holder.name)}（${esc(s.holder.rank)}、${esc(s.holder.date)}付）${s.departed?" ※その後退職発令あり":""}`:"就任者は未収録（空席とは限りません）"} ／ 発令履歴 ${list.length}件（新しい順）</p>
  <div class="grid">${list.map(card).join("")}</div>`;
  $("back").onclick=()=>{detail=null;render()}; bindLinks();
}
function renderOrg(){
  const kws=keywords(),br=$("branch").value;
  const nodes=ORG.nodes,byKey=new Map(nodes.map(n=>[n.key,n])),children=new Map();
  for(const n of nodes){if(!children.has(n.parentKey))children.set(n.parentKey,[]);children.get(n.parentKey).push(n)}
  const visible=new Set();
  if(kws.length||br){
    for(const n of nodes){
      const t=n.name+" "+(n.commanderTitle||"")+" "+(n.holder?n.holder.name:"");
      if((!br||n.branch===br)&&matchText(t,kws)){let cur=n;while(cur){visible.add(cur.key);cur=byKey.get(cur.parentKey)}}}
  }
  const renderNode=(n,depth)=>{
    if((kws.length||br)&&!visible.has(n.key))return "";
    const kids=(children.get(n.key)||[]);
    const open=depth<2||kws.length>0;
    const holder=n.holder?` <span class="holder">— ${esc(n.commanderTitle||"長")}：<b data-person="${esc(n.holder.name)}">${esc(n.holder.name)}</b>（${esc(n.holder.rank)}、${esc(n.holder.sinceDate)}付）${n.holder.departed?' <span class="departed">※その後退職発令あり</span>':""}</span>`
      :(n.commanderTitle?` <span class="holder">— ${esc(n.commanderTitle)}：未収録</span>`:"");
    return `<li>${kids.length?`<span class="toggle">${open?"▾":"▸"}</span>`:'<span class="toggle">・</span>'}<b>${esc(n.name)}</b>${holder}
      ${kids.length?`<ul ${open?"":'style="display:none"'}>${kids.map(k=>renderNode(k,depth+1)).join("")}</ul>`:""}</li>`;
  };
  const roots=children.get("")||[];
  $("main").innerHTML=`<p class="count"><button id="expandAll" type="button">全て展開</button> <button id="collapseAll" type="button">全て折りたたむ</button></p><div class="tree"><ul style="border:0;padding-left:0">${roots.map(n=>renderNode(n,0)).join("")}</ul></div>
  <p class="count">組織ツリー ${nodes.length}組織（統合作戦司令部・各幕僚監部は班・室まで、水上艦隊・潜水艦隊は所属艦艇まで。各組織の長は収録範囲内の最新就任発令から照合、照合できない場合は「未収録」）</p>
  <p class="note">${esc(ORG.asOf||"")}</p>`;
  document.querySelectorAll(".toggle").forEach(e=>e.onclick=()=>{const ul=e.parentElement.querySelector(":scope > ul");if(ul){const h=ul.style.display==="none";ul.style.display=h?"":"none";e.textContent=h?"▾":"▸"}});
  const setAll=open=>{document.querySelectorAll(".tree li > ul").forEach(ul=>ul.style.display=open?"":"none");document.querySelectorAll(".tree .toggle").forEach(e=>{if(e.parentElement.querySelector(":scope > ul"))e.textContent=open?"▾":"▸"})};
  $("expandAll").onclick=()=>setAll(true);$("collapseAll").onclick=()=>setAll(false);
  bindLinks();
}
function render(){
  if(detail&&detail.type==="person")return renderPerson(detail.key);
  if(detail&&detail.type==="position")return renderPosition(detail.key);
  if(tab==="appointments")renderAppointments();
  else if(tab==="persons")renderPersons();
  else if(tab==="positions")renderPositions();
  else renderOrg();
}
async function init(){
  [AP,ORG]=await Promise.all([fetch("data/appointments.json",{cache:"no-store"}).then(r=>r.json()),fetch("data/org.json",{cache:"no-store"}).then(r=>r.json())]);
  rows=AP.rows.map(R);
  $("meta").textContent=`収録 ${AP.meta.total.toLocaleString()}件 ／ ${AP.meta.persons.toLocaleString()}名 ／ 発令PDF ${AP.meta.documents}文書 ／ ${AP.meta.earliest}〜${AP.meta.latest}付`+(AP.meta.updatedAt?` ／ 最終更新 ${AP.meta.updatedAt}`:"");
  const rg=$("range"); if(rg)rg.textContent=`${AP.meta.earliest}〜${AP.meta.latest}付`;
  for(const b of AP.dict.branch)$("branch").insertAdjacentHTML("beforeend",`<option>${esc(b)}</option>`);
  for(const c of AP.dict.category)$("category").insertAdjacentHTML("beforeend",`<option>${esc(c)}</option>`);
  document.querySelectorAll("#tabs button").forEach(b=>b.onclick=()=>{tab=b.dataset.tab;detail=null;shown=100;
    document.querySelectorAll("#tabs button").forEach(x=>x.classList.toggle("active",x===b));render()});
  for(const id of ["q","branch","category","ym","prev"])$(id).addEventListener("input",()=>{detail=null;shown=100;render()});
  render();
}
init().catch(e=>{$("main").innerHTML=`<p class="loading">データの読み込みに失敗しました：${esc(e.message)}</p>`});
