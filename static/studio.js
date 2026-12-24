"use strict";
const $ = id => document.getElementById(id);
const paths = {
  studio:"M3 4h7v7H3z M14 4h7v7h-7z M3 15h7v6H3z M14 15h7v6h-7z",
  library:"M3 7v12q0 2 2 2h14q2 0 2-2V7z M6 3h12 M10 11l5 3-5 3z",
  help:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0 M9 9a3 3 0 1 1 4.5 2.6Q12 12.4 12 14 M12 17v.2",
  upload:"M12 16V3m-5 5 5-5 5 5 M3 15v4q0 2 2 2h14q2 0 2-2v-4",
  link:"M10 13a5 5 0 0 0 7 .1l4-4a5 5 0 0 0-7-7l-2 2 M14 11a5 5 0 0 0-7-.1l-4 4a5 5 0 0 0 7 7l2-2",
  stack:"m12 3 10 5-10 5L2 8z M2 12l10 5 10-5 M2 16l10 5 10-5",
  clock:"M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0 M12 6v6l4 2",
  frame:"M7 2h10q2 0 2 2v16q0 2-2 2H7q-2 0-2-2V4q0-2 2-2z M11 18h2",
  cc:"M4 4h16q2 0 2 2v12q0 2-2 2H4q-2 0-2-2V6q0-2 2-2z M10 10a2.6 3.1 0 1 0 0 4 M18 10a2.6 3.1 0 1 0 0 4",
  down:"m6 9 6 6 6-6",arrow:"M4 12h16m-6-6 6 6-6 6",
  download:"M12 3v13m-5-5 5 5 5-5 M3 16v3q0 2 2 2h14q2 0 2-2v-3",
  play:"M6.5 4q0-1.5 1.5-.6l13 7.7q1.5.9 0 1.8L8 20.6q-1.5.9-1.5-.6Z",
  x:"M6 6l12 12M6 18 18 6",folder:"M2 5q0-1 1-1h6l2 3h10q1 0 1 1v11q0 1-1 1H3q-1 0-1-1Z M2 10h20",
  copy:"M9 9h12v12H9z M15 5V3H3v12h2"
};
function icon(key) {
  return '<svg aria-hidden="true" viewBox="0 0 24 24" stroke="currentColor" fill="'+
    (key==="play"?"currentColor":"none")+'" stroke-width="'+(key==="play"?0:1.85)+
    '" stroke-linecap="round" stroke-linejoin="round"><path d="'+paths[key]+'"/></svg>';
}
document.querySelectorAll("[data-i]").forEach(el=>el.outerHTML=icon(el.dataset.i));
let items=[],current=null,timer,toastTimer,upload,job={},dismissed="";
const isLibrary=()=>location.hash==="#library";
function message(text) {
  clearTimeout(toastTimer);
  (document.querySelector("dialog[open]")||document.body).append($("toast"));
  $("toast").textContent=text;
  $("toast").hidden=false;
  toastTimer=setTimeout(()=>$("toast").hidden=true,3500);
}
async function api(path,body) {
  const response=await fetch("/api/"+path,body?{method:"POST",headers:{"X-Punchcut":"1"},body}:{});
  const data=await response.json().catch(()=>({error:"The local app is unavailable. Reopen Punchcut."}));
  if(!response.ok || data.error)throw Error(data.error||"Try again.");
  return data;
}
function duration(sec) {
  let t=Math.round(sec);
  return Math.floor(t/60)+":"+String(t%60).padStart(2,"0");
}
function display() {
  const lib=isLibrary();
  document.body.classList.toggle("library",lib);
  $("create").hidden=lib;
  $("studio").classList.toggle("active",!lib);
  $("library").classList.toggle("active",lib);
  $("filters").hidden=$("folder").hidden=!lib;
  $("more").hidden=lib||!items.length;
  const batch=lib?$("batch").value:"";
  $("getBatch").hidden=!batch;
  $("getBatch").href="/batch/"+batch;
  let rows=items;
  if(lib){
    let q=$("search").value.toLowerCase().trim();
    rows=rows.filter(r=>(!batch||r.batch===batch)&&[r.title,r.source,r.description].join(" ").toLowerCase().includes(q));
  }else if(job.done && job.batch!==dismissed){
    rows=rows.filter(r=>r.batch===job.batch);
  }else rows=rows.slice(0,4);
  $("heading").textContent=lib?"Clip library":job.done&&job.batch!==dismissed?"Your clips":"Recent clips";
  const grid=$("grid");
  grid.replaceChildren();
  if(!rows.length) {
    const empty=document.createElement("div");
    empty.className="empty";
    empty.textContent=lib&&items.length?"No matches. Try a different search.":"Your finished clips will appear here.";
    grid.append(empty);
  }
  for(const item of rows){
    const card=document.createElement("article");
    card.className="card";
    card.innerHTML='<button class="cover"><img loading="lazy" alt=""><b>'+icon("play")+
      '</b><span></span></button><div class="row"><button class="name"></button><a class="plain" download>'+icon("download")+'</a></div>';
    const cover=card.querySelector(".cover"), name=card.querySelector(".name"), a=card.querySelector("a");
    cover.querySelector("img").src="/poster/"+item.id;
    cover.querySelector("span").textContent=duration(item.duration);
    cover.setAttribute("aria-label","Preview "+item.title);
    cover.onclick=name.onclick=()=>preview(item);
    name.textContent=name.title=item.title;
    a.href="/clip/"+item.id+"?download";
    a.title="Download "+item.title;
    a.setAttribute("aria-label",a.title);
    grid.append(card);
  }
}
async function refresh() {
  items=await api("library");
  const before=$("batch").value;
  $("batch").replaceChildren(new Option("All videos",""));
  const seen=new Set();
  for(const row of items){
    if(seen.has(row.batch))continue;
    seen.add(row.batch);
    const label=row.batch==="original"?"Original clips":row.source+" · "+new Date(row.created*1000).toLocaleString();
    $("batch").add(new Option(label,row.batch));
  }
  if(seen.has(before))$("batch").value=before;
  display();
}
window.onhashchange=()=>{display();window.scrollTo(0,0)};
$("search").oninput=$("batch").onchange=display;
$("folder").onclick=()=>api("folder",{}).catch(e=>message(e.message));
$("help").onclick=()=>$("guide").showModal();
document.querySelectorAll(".close").forEach(btn=>btn.onclick=()=>btn.closest("dialog").close());
document.querySelectorAll("dialog").forEach(d=>d.addEventListener("click",e=>{
  if(e.target===d&&!d.matches(":hover"))d.close();
}));
function preview(row) {
  current=row;
  $("title").value=row.title;
  $("description").value=row.description;
  $("details").textContent=duration(row.duration)+" · "+row.source;
  $("download").href="/clip/"+row.id+"?download";
  $("player").poster="/poster/"+row.id;
  $("player").src="/clip/"+row.id;
  $("detail").showModal();
  $("player").play().catch(()=>{});
}
$("detail").onclose=()=>{$("player").pause();$("player").removeAttribute("src");$("player").load()};
$("copy").onclick=async()=>{
  try{
    await navigator.clipboard.writeText($("title").value+"\n\n"+$("description").value);
    message("Post copied");
  }catch{message("Clipboard unavailable. Select the text to copy it.")}
};
$("metadata").onsubmit=async e=>{
  e.preventDefault();
  try{await api("edit/"+current.id,new FormData(e.target));await refresh();message("Changes saved")}
  catch(err){message(err.message)}
};
for(let n=1;n<=12;n++)$("count").add(new Option(n+" clip"+(n===1?"":"s"),n));
const settings=["count","length","frame","captions"];
function updateSettings(){
  for(const key of settings){
    const el=$(key);
    let text=el.selectedOptions[0].text;
    if(key==="captions"&&el.value==="file")text=$("subs").files[0]?.name||text;
    $(key+"Text").textContent=text;
    el.title=text;
    localStorage.setItem(key,el.value==="file"?"auto":el.value);
  }
}
for(const key of settings){
  const el=$(key);
  if(localStorage.getItem(key))el.value=localStorage.getItem(key);
  el.onchange=()=>{
    if(key==="captions"&&el.value==="file"){
      $("subs").value="";
      $("subs").click();
    }
    updateSettings();
  };
}
$("subs").onchange=updateSettings;
$("subs").oncancel=()=>{$("captions").value="auto";updateSettings()};
updateSettings();
$("link").onclick=()=>$("urlBox").showModal();
$("upload").onclick=()=>$("video").click();
$("video").onchange=()=>{start($("video").files[0]);$("video").value=""};
$("urlForm").onsubmit=e=>{e.preventDefault();$("urlBox").close();start(null,$("url").value.trim())};
for(const type of ["dragover","drop"])document.addEventListener(type,e=>e.preventDefault());
$("drop").ondragover=()=>$("drop").classList.add("over");
$("drop").ondragleave=()=>$("drop").classList.remove("over");
$("drop").ondrop=e=>{
  $("drop").classList.remove("over");
  if(e.dataTransfer.files.length===1)start(e.dataTransfer.files[0]);
  else message("Drop one video at a time");
};
function progress(info){
  const busy=info.state==="working";
  const visible=!!info.state&&info.batch!==dismissed;
  $("ready").hidden=visible;
  $("progress").hidden=!visible;
  for(const key of settings)$(key).disabled=busy;
  if(!visible)return;
  $("source").textContent=info.name;
  $("label").textContent=info.label;
  $("cancel").hidden=!busy;
  $("again").hidden=busy;
  $("zip").hidden=busy||!info.done;
  $("zip").href="/batch/"+info.batch;
  const bar=document.querySelector("progress");
  bar.hidden=!busy;bar.value=info.progress||0;
  $("note").textContent=busy?"Processing locally · "+bar.value+"%":info.state==="complete"?
    (info.subtitles?"Post text uses the supplied subtitles.":"No subtitles found. Edit the suggested post text below."):"";
}
function start(file,url){
  if(upload||job.state==="working")return;
  if(!url&&!file)return;
  if(file?.size>=8*1024**3)return message("Choose a file smaller than 8 GB");
  const fd=new FormData();
  for(const key of settings)fd.append(key,$(key).value);
  if($("captions").value==="file"){
    if(!$("subs").files.length)return message("Add subtitles or select From source");
    fd.append("subs",$("subs").files[0]);
  }
  if(file)fd.append("video",file);
  else fd.append("url",url);
  clearTimeout(timer);
  const pending={state:"working",batch:"pending",label:"Importing video",name:file?.name||"Video link"};
  progress(pending);
  const req=upload=new XMLHttpRequest();
  req.open("POST","/api/job");
  req.setRequestHeader("X-Punchcut","1");
  req.responseType="json";
  req.upload.onprogress=e=>{if(e.lengthComputable)progress({...pending,progress:Math.round(e.loaded/e.total*100)})};
  req.onloadend=()=>{
    upload=null;
    if(req.status!==202){
      progress(job);
      message(req.response?.error||"Import interrupted.");
    }else{
      $("url").value="";
      $("subs").value="";
      if($("captions").value==="file")$("captions").value="auto";
      updateSettings();
    }
    poll();
  };
  req.send(fd);
}
$("cancel").onclick=()=>{if(upload)upload.abort();else api("cancel",{}).catch(e=>message(e.message))};
$("again").onclick=()=>{dismissed=job.batch;progress(job);display()};
async function poll(){
  clearTimeout(timer);
  try{
    const next=await api("job");
    if(upload)return;
    const changed=job.batch!==next.batch||job.done!==next.done;
    job=next;
    progress(job);
    if(changed||!items.length)await refresh();
    if(job.state==="working")timer=setTimeout(poll,1250);
  }catch{
    message("Reconnecting to Punchcut…");
    timer=setTimeout(poll,3000);
  }
}
poll();
