const $ = s => document.querySelector(s);
const names = {bilibili:"哔哩哔哩",xiaohongshu:"小红书",douyin:"抖音",zhihu:"知乎",web:"网页",link:"链接"};
const views = {all:"我的收藏",unread:"未读",starred:"星标",notes:"有标注",archived:"已归档"};
let cards=[], view="all", selected="", timer;
let layout=localStorage.getItem("card-layout")==="list"?"list":"grid";
let sort=localStorage.getItem("card-sort")||"new";
const drafts=new Map();
let libraryScroll=0;
const icons={all:"▦",unread:"◷",starred:"☆",notes:"✎",archived:"▤"};
function closeMenu(){
  document.body.classList.remove("menu-open");
  $("#menu").setAttribute("aria-expanded","false");
}
function closeReader(){
  const id=selected;
  selected=""; render();
  $(".layout").scrollTop=libraryScroll;
  [...document.querySelectorAll(".card")].find(b=>b.dataset.key===id)?.focus({preventScroll:true});
}
function el(tag,content,cls) {
  const node=document.createElement(tag);
  if(content != null) node.textContent=content;
  if(cls) node.className=cls;
  return node;
}
function notice(s) {
  $("#toast").textContent=s; $("#toast").hidden=false;
  clearTimeout(timer);timer=setTimeout(()=>$("#toast").hidden=true,4500);
}
function button(label, action, cls) {
  const b=el("button",label,cls);
  b.onclick=async()=>{try{await action();}catch(e){notice(e.message);}};
  return b;
}
async function api(path,data) {
  const res=await fetch(path,data===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(data)});
  if(!res.ok) throw Error((await res.json()).error || "本地库请求失败");
  return res.json();
}
async function load(id=selected) { cards=await api("/api/cards"); selected=id; render(); }
function tags(card) {return card.tags.split(/[,，、\n]/).map(t=>t.trim()).filter(Boolean);}
function matches(c) {
  if(view==="archived" ? !c.archived : c.archived) return false;
  if(view==="unread" && c.is_read || view==="starred" && !c.starred || view==="notes" && !c.notes.length) return false;
  if(view.startsWith("folder/") && c.folder!==view.slice(7)) return false;
  if(view.startsWith("tag/") && !tags(c).includes(view.slice(4))) return false;
  const q=$("#search").value.trim().toLowerCase();
  return [c.record.title,c.record.author,c.record.body,c.url,c.folder,c.tags,...c.notes.flatMap(n=>[n.quote,n.comment])].join(" ").toLowerCase().includes(q);
}
function render() {
  const nav=$("#nav");nav.replaceChildren();
  function navItem(id,label,count){
    const b=button("",()=>{view=id;selected="";closeMenu();render();},view===id?"on":"");
    b.append(el("span",icons[id]||(id.startsWith("folder/")?"▱":"#"),"navicon"),el("span",label));
    if(count!==undefined)b.append(el("small",count,"navcount"));
    if(view===id)b.setAttribute("aria-current","page");
    nav.append(b);
  }
  const active=cards.filter(c=>!c.archived);
  const counts={all:active.length,unread:active.filter(c=>!c.is_read).length,
    starred:active.filter(c=>c.starred).length,notes:active.filter(c=>c.notes.length).length,
    archived:cards.length-active.length};
  Object.entries(views).forEach(([id,label])=>navItem(id,label,counts[id]));
  for(const [heading,prefix,values] of [["收藏夹","folder/",active.map(c=>c.folder)],["标签","tag/",active.flatMap(tags)]]) {
    const options=[...new Set(values.filter(Boolean))].sort();
    if(options.length) nav.append(el("small",heading,"group-title"));
    options.forEach(v=>navItem(prefix+v,v));
  }
  const title=views[view]||view.slice(view.indexOf("/")+1);
  $("#sectionTitle").textContent=title;$("#location").textContent=title;
  const list=cards.filter(matches);
  if(sort==="old")list.reverse();
  if(sort==="title")list.sort((a,b)=>a.record.title.localeCompare(b.record.title,"zh-CN"));
  $("#sort").value=sort;
  $("#count").textContent=list.length+" 条收藏";
  const container=$("#list");container.className=layout;container.replaceChildren();
  $("#grid").setAttribute("aria-pressed",layout==="grid");
  $("#compact").setAttribute("aria-pressed",layout==="list");
  if(!list.some(c=>c.id===selected))selected="";
  for(const c of list){
    const d=c.record;
    const b=button("",()=>{
      libraryScroll=$(".layout").scrollTop;
      selected=c.id;render();$(".layout").scrollTop=0;$("#back").focus();
    },"card");
    b.dataset.key=c.id;
    const cover=el("div",null,"cover "+d.platform);
    const fallback=el("span",names[d.platform],"cover-label");
    cover.append(fallback);
    if(c.media.length){
      const img=el("img");img.alt="";img.loading="lazy";img.referrerPolicy="no-referrer";
      img.onerror=()=>img.remove();img.src=c.media[0];cover.append(img);
    }
    const info=el("div",null,"cardinfo");
    const title=d.platform==="douyin" && d.title===d.author+"的作品 "+d.id ? d.author+"的作品" : d.title;
    const excerpt=d.body.replace(/https?:\/\/[^\s，。]+/g,"").trim();
    info.append(el("small",names[d.platform]+(d.author?"　·　"+d.author:""),"source"),
      el("strong",title||"无标题收藏"));
    if(excerpt&&d.title!==d.body)info.append(el("p",excerpt,"excerpt"));
    const foot=el("div",null,"cardfoot");foot.append(el("span",c.created.slice(0,10).replaceAll("-",".")));
    foot.append(el("span",[c.starred?"★":"",c.notes.length?c.notes.length+" 条标注":"",c.is_read?"已读":"未读"].filter(Boolean).join(" · ")));
    info.append(foot);b.append(cover,info);container.append(b);
  }
  if(!list.length)container.append(el("p",$("#search").value?"当前列表没有匹配项，试试其他关键词。":"这里还没有收藏。","empty"));
  const opened=list.find(c=>c.id===selected);
  $(".listing").hidden=!!opened;$("#reader").hidden=!opened;
  reader(opened);
}

function bodyWithMarks(c) {
  const node=el("div",null,"body"), body=Array.from(c.record.body);
  let at=0;
  for(const n of [...c.notes].sort((a,b)=>a.start-b.start)){
    const end=n.start+Array.from(n.quote).length;
    if(!n.quote||end<=at||body.slice(n.start,end).join("")!==n.quote)continue;
    node.append(body.slice(at,Math.max(n.start,at)).join(""),el("mark",body.slice(Math.max(n.start,at),end).join("")));
    at=end;
  }
  node.append(body.slice(at).join(""));return node;
}
function reader(c){
  const r=$("#reader");r.replaceChildren();if(!c)return;
  const back=button("‹　返回收藏",closeReader,"back");back.id="back";
  r.append(back);
  const d=c.record;
  async function edit(field,value){await api("/api/edit",{id:c.id,field,value});await load();}
  r.append(el("div",[names[d.platform],d.author,c.created.slice(0,10)].filter(Boolean).join("  /  "),"meta"),
    el("h2",d.title||"无标题收藏"));
  const tools=el("div",null,"tools"), original=el("a","打开原文 ↗");original.href=d.url;original.target="_blank";original.rel="noreferrer";
  tools.append(original,button(c.starred?"取消星标":"星标",()=>edit("starred",!c.starred)),
    button(c.is_read?"标为未读":"标为已读",()=>edit("is_read",!c.is_read)),button(c.archived?"移回收藏":"归档",()=>edit("archived",!c.archived)),
    button("导出 Markdown",()=>exportMd(c)));r.append(tools);
  const group=el("details");group.append(el("summary","收藏夹与标签"));
  for(const [field,title] of [["folder","收藏夹"],["tags","标签（用逗号分隔）"]]){
    const l=el("label",title), input=el("input");input.value=c[field];l.append(input);
    group.append(l,button("保存"+(field==="folder"?"收藏夹":"标签"),()=>edit(field,input.value)));
  }
  r.append(group);
  const body=bodyWithMarks(c);
  if(d.capture_error)r.append(el("p","正文待补全（"+d.capture_error+"）。在 Chrome 打开原文，能阅读后用拾页扩展保存，即可补到这张卡。","empty"));
  else if(!d.body)r.append(el("p",d.platform==="link"?"仅保存了原链接。":d.kind==="question"?"该问题没有补充说明。":"作品没有配文。","empty"));
  r.append(body);
  const media=el("div",null,"media");
  c.media.forEach((src,i)=>{const a=el("a"),img=el("img");a.href=src;a.target="_blank";a.rel="noreferrer";img.src=src;img.referrerPolicy="no-referrer";img.alt="作品图片 "+(i+1);a.append(img);media.append(a);});
  r.append(media);
  const form=el("section",null,"note-entry"), comment=el("textarea"), quote=el("blockquote");
  const draft=drafts.get(c.id)||{text:"",start:0,comment:""};
  let {text,start}=draft;
  comment.value=draft.comment;quote.hidden=!text;quote.textContent=text;
  function storeDraft(){drafts.set(c.id,{text,start,comment:comment.value});}
  comment.oninput=storeDraft;
  comment.placeholder="写下阅读笔记，也可以先选中正文添加高亮";comment.setAttribute("aria-label","阅读笔记");
  function selection(){
    const s=getSelection();if(!s.rangeCount||s.isCollapsed)return;
    const range=s.getRangeAt(0);if(!body.contains(range.commonAncestorContainer))return;
    const before=range.cloneRange();before.selectNodeContents(body);before.setEnd(range.startContainer,range.startOffset);
    start=Array.from(before.toString()).length;text=range.toString();quote.textContent=text;quote.hidden=false;storeDraft();
  }
  body.onmouseup=selection;body.onkeyup=selection;body.ontouchend=()=>setTimeout(selection,0);
  form.append(el("h3","标注与笔记"),quote,comment,button("保存标注或笔记",async()=>{
    await api("/api/note",{id:c.id,quote:text,start,comment:comment.value});drafts.delete(c.id);await load();notice("已保存");}));
  for(const n of c.notes){const block=el("blockquote",[n.quote,n.comment].filter(Boolean).join("\n"));form.append(block);}
  r.append(form);
}
function exportMd(c){
  const d=c.record;
  const content=["# "+(d.title||"收藏"),d.url,d.author,c.tags,d.body,...d.images.map(i=>"![]("+i+")"),...c.notes.map(n=>[n.quote?"> "+n.quote:"",n.comment].filter(Boolean).join("\n\n"))].filter(Boolean).join("\n\n");
  const url=URL.createObjectURL(new Blob([content],{type:"text/markdown;charset=utf-8"}));
  const a=el("a");a.href=url;a.download=(d.title||"收藏").replace(/[\\/:*?"<>|]/g,"_").slice(0,75)+".md";a.click();setTimeout(()=>URL.revokeObjectURL(url),2000);
}
async function openSaved(id){view="all";$("#search").value="";await load(id);if(cards.find(c=>c.id===id)?.archived){view="archived";selected=id;render();}}
async function capture(mode){
  const input=$("#share");if(!input.reportValidity())return;
  const controls=$("#dialog").querySelectorAll("button");controls.forEach(b=>b.disabled=true);$("#status").textContent="正在收藏…";
  try{const res=await api("/api/"+mode,{text:input.value});await openSaved(res.id);$("#dialog").close();input.value="";notice(cards.find(c=>c.id===res.id)?.record.capture_error?"已保存链接，全文待补":"已收藏");}
  catch(e){$("#status").textContent=e.message;}
  finally{controls.forEach(b=>b.disabled=false);}
}
$("#add").onclick=()=>{closeMenu();$("#status").textContent="";$("#dialog").showModal();$("#share").focus();};
$("#cancel").onclick=()=>$("#dialog").close();
$("#capture").onsubmit=e=>{e.preventDefault();capture("save");};$("#link").onclick=()=>capture("link");
$("#search").oninput=()=>{selected="";render();};
$("#sort").onchange=e=>{sort=e.target.value;localStorage.setItem("card-sort",sort);render();};
for(const [id,mode] of [["grid","grid"],["compact","list"]]){
  $("#"+id).onclick=()=>{layout=mode;localStorage.setItem("card-layout",mode);render();};
}
$("#menu").onclick=()=>{$("#menu").setAttribute("aria-expanded",document.body.classList.toggle("menu-open"));};
document.addEventListener("keydown",e=>{
  if(e.key!=="Escape"||$("#dialog").open)return;
  if(document.body.classList.contains("menu-open"))closeMenu();
  else if(selected)closeReader();
});
$("#imp").onclick=()=>$("#file").click();
$("#file").onchange=async e=>{try{const file=e.target.files[0];if(file){const res=await api("/api/import",JSON.parse(await file.text()));await openSaved(res.id);notice("已导入");}}catch(err){notice(err.message);}finally{e.target.value="";}};
document.addEventListener("keydown",e=>{if((e.metaKey||e.ctrlKey)&&e.key==="k"){e.preventDefault();$("#search").focus();}});
window.addEventListener("focus",()=>{if(!selected&&!$("#dialog").open)load().catch(e=>notice(e.message));});
load().catch(e=>notice(e.message));
