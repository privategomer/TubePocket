// ==UserScript==
// @name         TubePocket
// @namespace    local.tubearr.pocket
// @version      __VERSION__
// @description  Choose Open TubePocket in Tampermonkey to review authorized videos on this page.
// @match        https://*/*
// @grant        GM_xmlhttpRequest
// @grant        GM_registerMenuCommand
// @grant        GM_info
// @grant        GM_saveTab
// @grant        GM_getTabs
// @grant        GM_getValue
// @grant        GM_setValue
// @grant        GM_addValueChangeListener
// @grant        window.close
// @grant        window.focus
// @connect      127.0.0.1
// @sandbox      DOM
// @noframes
// @run-at       document-idle
// @updateURL    none
// @downloadURL  none
// ==/UserScript==

(() => {
"use strict";
let ready,manual=false;
// A preference per exact hostname lets two tabs update different sites independently.
const panelHost=location.hostname.toLowerCase().replace(/\.$/,"");
const hostKey="dismissedHost:"+panelHost;
const hostDismissed=()=>GM_getValue(hostKey,false)===true;
const closedKey="panelClosedEverywhere";
const closedEverywhere=()=>GM_getValue(closedKey,false)===true;
function preference(){
  const value=GM_getValue("stickyPanel",null);
  return typeof value?.open==="boolean" && ["videos","settings","jobs","completed"].includes(value.section)?value:null;
}
async function activate(requested=false,syncOpen=false){
  const href=location.href;
  if(requested){
    manual=true;
    if(closedEverywhere()) GM_setValue(closedKey,false);
  }
  if(!ready && !requested && (document.hidden || closedEverywhere() || hostDismissed() || !preference())) return;
  ready??=initialize();
  const apply=await ready;
  apply?.(preference(),requested && location.href===href,syncOpen);
}
GM_registerMenuCommand("Open TubePocket",()=>activate(true));
for(const name of ["stickyPanel",hostKey,closedKey]) GM_addValueChangeListener(name,(_key,_old,_value,remote)=>{
  if(remote) activate(false,name==="stickyPanel");
});
document.addEventListener("visibilitychange",()=>{
  if(!document.hidden && preference()) activate();
});
activate();

async function initialize(){
const key = "__LOCAL_KEY__";
if(!/^[a-f0-9]{64}$/.test(key)){
  const notice=document.createElement("button");
  notice.type="button";
  notice.style.cssText="position:fixed;right:18px;bottom:18px;z-index:2147483647;max-width:320px;padding:14px;background:#141922;color:white;border:2px solid #81edce;border-radius:12px;font:14px/1.5 system-ui";
  notice.textContent="TubePocket is unpaired. Replace this template in Tampermonkey with private/TubePocket.user.js from your installation. Click to dismiss.";
  notice.onclick=()=>notice.remove();
  document.body.append(notice);
  return;
}
const providers=__PROVIDERS__;
function matchesHost(host,domain){
  return host===domain || host.endsWith("."+domain);
}
// Only legacy history and saved queue entries use short provider IDs.
const legacyHost = matchesHost(location.hostname,providers.sb);
const webId=id=>/^web[a-f0-9]{61}$/.test(id);
async function digest(value){
  const hash=new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(value)));
  return Array.from(hash,b=>b.toString(16).padStart(2,"0")).join("");
}
function privateWindow(){
  if(typeof GM_info==="undefined") return false;
  // Tampermonkey also sets isIncognito for nondefault Firefox cookie stores.
  // Only a normal container gets the numeric ID from firefox-container-N.
  const id=GM_info.container?.id;
  const container=typeof id==="string" && /^[1-9][0-9]*$/.test(id);
  return id==="firefox-private" || (!!GM_info.isIncognito && !container);
}
// A numeric playlist context identifies the list, not a different public video.
function videoPageURL(value){
  const u=new URL(value);
  if(u.protocol==="https:" && matchesHost(u.hostname,providers.ph) &&
      u.pathname==="/view_video.php" && /^\?viewkey=[a-zA-Z0-9]{4,32}&pkey=[0-9]{1,16}$/.test(u.search))
    u.search=u.search.split("&")[0];
  return u;
}
function xvId(u){
  return matchesHost(u.hostname,providers.xv) &&
    u.pathname.match(/^\/video(?:\.([a-z0-9]+)|(\d+))(?:\/|$)/i)?.slice(1).find(Boolean);
}
function genericVideo(u){
  return /^\/(?:videos?\/|(?:video\.?)?\d{1,16}(?:\/|$)|(?:watch|play)(?:\/|$))/.test(u.pathname) ||
    /^\/video$/.test(u.pathname) && /[?&](?:id|v|video|video_id)=\d+(?:&|$)/.test(u.search);
}
function providerPage(u){
  return !!xvId(u) || (matchesHost(u.hostname,providers.ph) && u.pathname==="/view_video.php" && /^\?viewkey=[a-z0-9]{4,32}$/i.test(u.search)) ||
    (matchesHost(u.hostname,providers.sb) && !!videoId(u.pathname)) ||
    (matchesHost(u.hostname,providers.xh) && /^\/videos\/.+/.test(u.pathname));
}
function publicVideoPage(link){
  return link.protocol==="https:" && (providerPage(link) || genericVideo(link) || link.origin!==location.origin);
}
function playlistPage(u){
  return matchesHost(u.hostname,providers.xv) && /^\/favorite\/\d+(?:\/|$)/.test(u.pathname) ||
    /^\/[a-z0-9]+\/playlist(?:\/|$)/i.test(u.pathname) ||
    /^\/playlists?(?:\/|$)/i.test(u.pathname);
}
function safeRecoveryPage(value){
  try{
    const u=videoPageURL(value);
    const local=u.protocol==="http:" && u.origin===location.origin && ["localhost","127.0.0.1","[::1]"].includes(u.hostname);
    if((u.protocol!=="https:" && !local) || u.username || u.password || (!local && u.port) ||
       // Literal plus separates words in valid video slugs; rejecting it skipped pasted pages.
       value.length>2048 || !/^[A-Za-z0-9/_.~+-]*$/.test(u.pathname) ||
       /\.(?:m3u8|mp4|m4v|webm|mpd|ts|m4s|aac|key|mov|mkv|mp3)(?:[/.]|$)/i.test(u.pathname)) return null;
    if(!local && (!u.hostname.includes(".") || /(?:\.local|\.localhost|\.internal|\.home\.arpa|\.\d+)$/.test(u.hostname))) return null;
    if(/(?:^|\/)(?:token|auth|session|signed|signature|password|bearer|apikey|secret)(?:[/_.-]|$)/i.test(u.pathname)) return null;
    if(providerPage(u) && u.protocol==="https:" && !u.hash &&
        (u.pathname==="/view_video.php" || (!u.href.includes("?") && /^\/videos\/(?:[a-z0-9]{1,24}-){3,}(?:xh[a-z0-9]{4,16}|[0-9]{4,16})\/?$/i.test(u.pathname)))) return u.href;
    if(xvId(u) && !u.href.includes("?") && !u.hash &&
       /^\/video(?:\.[a-z0-9]{1,32}|[0-9]{1,16})\/(?:[a-z0-9]{1,24}[_-]{1,3}){3,}[a-z0-9]{1,24}\/?$/i.test(u.pathname)) return u.href;
    if(u.pathname.split("/").some(part=>/^[A-Za-z0-9_-]{40,}$|^eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\./.test(part))) return null;
    const keys=new Set();
    if(u.href.split("#")[0].includes("?")) for(const pair of u.search.slice(1).split("&")){
      if(!/^(?:(?:id|v|video|video_id|page|part|chapter|episode|season)=[0-9]{1,16}|lang=[a-z]{2,3}(?:-[A-Za-z]{2,4})?)$/.test(pair)) return null;
      const name=pair.split("=")[0];
      if(keys.has(name)) return null;
      keys.add(name);
    }
    u.hash="";
    return u.href;
  }catch{return null;}
}
function pastedPage(link,ext){
  if(ext){
    // Only transient paste validation may strip the media suffix.
    const check=new URL(link);
    check.pathname=link.pathname.slice(0,-ext.length-1);
    return link.protocol==="https:" && link.href.length<=2048 && safeRecoveryPage(check.href) && link.href.split("#")[0];
  }
  const page=safeRecoveryPage(link.href);
  if(page) return page;
  // A word-separated title can trip the opaque-token length guard. Allow
  // just this route for an anonymous read, never for saved source locators.
  if(link.href.length>2048 || link.search ||
     !/^\/videos\/(?:[a-z0-9]{1,24}-){3,}xh[a-z0-9]{4,16}\/?$/i.test(link.pathname)) return null;
  const check=new URL(link);
  check.pathname=link.pathname.replaceAll("-","/");
  if(!safeRecoveryPage(check.href)) return null;
  return link.href.split("#")[0];
}
async function sourceFields(href,original=href){
  const sourcePage=safeRecoveryPage(href);
  const page=videoPageURL(href);
  page.hash="";
  const sourceId="src"+(await digest(page.href+"\n")).slice(0,61);
  if(!sourcePage) return {sourceId,sourceWithheld:true};
  const originalPage=safeRecoveryPage(original);
  if(!originalPage) return {sourceId,sourceWithheld:true};
  return {sourcePage,sourceId,
    ...(originalPage && originalPage!==sourcePage?{originalPage}:{})};
}
async function pageId(href,file="",short){
  const url=videoPageURL(href);
  const old=videoId(url.pathname);
  if(short===undefined) short=url.origin===location.origin?legacyHost:matchesHost(url.hostname,providers.sb);
  if(!file && short && old) return old;
  url.hash="";
  return "web"+(await digest(url.href+"\n"+file)).slice(0,61);
}

function send(data) {
  // Some operations return only receipts. A lost receipt can still mean
  // files changed, so invalidate other panels on uncertain outcomes too.
  const invalidate=["verifyCompleted","finishUpgrades","clearCompleted","deleteSaved","clearHistory",
    "clearPending","forgetPending","cancelQueue","resumeSite","saveReviewDraft","skipRecovery","saveRecovery","resumeTicket","tagCandidate","submit","upgrade"].includes(data.op);
  function changed(){
    if(canSignal) GM_setValue("queueChanged",newPageToken());
  }
  let snapshotChanged=false;
  return new Promise((resolve,reject)=>{
    const fail = () => reject(Object.assign(new Error("Check tubepocket.socket or run /usr/bin/python3 pocket.py start in the TubePocket folder."),{offline:true}));
    GM_xmlhttpRequest({
      method:"POST", url:"http://127.0.0.1:38647/queue", anonymous:true, timeout:data.op==="finishUpgrades"?1350000:["reviewUnverified","verifyCompleted"].includes(data.op)?190000:data.op==="tagCandidate"?1350000:data.op==="inspectCandidate"?55000:data.op==="playlist"?190000:data.budgetMs?data.budgetMs+2000:data.op==="reviewHls"?55000:data.embedded?15000:7000,
      headers:{"Content-Type":"application/json","X-Pocket-Key":key},
      data:JSON.stringify(data), onerror:fail, onabort:fail,
      ontimeout:data.op==="playlist" || data.budgetMs?()=>reject(new DOMException("Review timed out","TimeoutError")):fail,
      onload:r=>{
        try {
          const msg = JSON.parse(r.responseText);
          if (r.status!==200) reject(Object.assign(new Error(msg.error || "Helper refused the request."),{issue:msg.issue}));
          else {
            snapshotChanged=!!msg.jobs && data.op!=="status";
            resolve(msg);
          }
        } catch { fail(); }
      }
    });
  }).finally(()=>{
    // A userscript storage failure must not turn a successful receipt into a retry.
    if(invalidate || snapshotChanged) try{changed();}catch{}
  });
}

const tidy = (s, n = 500) => typeof s === "string" ? Array.from(s.replace(/\s+/g, " ").trim()).slice(0,n).join("") : "";
function heightOf(label) {
  const labelText = String(label || "").trim();
  const size=labelText.match(/^(\d{3,5})[x×](\d{3,4})p?$/i);
  if(size) return Math.min(+size[1],+size[2]);
  const pixels = labelText.match(/(?:^|\D)(?:\d{3,5}[x×])?(\d{3,4})p(?:\d{2})?(?![a-z\d])/i)
    || labelText.match(/^(?:\d{3,5}[x×])?(\d{3,4})$/i);
  if (pixels) return +pixels[1];
  return /\b4K\b/i.test(labelText) ? 2160 : /\b8K\b/i.test(labelText) ? 4320 : 0;
}
function videoId(path) {
  const m = path.match(/^\/([a-z0-9]+)\/(?:video|play|embed)(?:\/|$)/i)
    || path.match(/^\/[a-z0-9]+-([a-z0-9]+)\/playlist\//i);
  return m?.[1] || "";
}
const controls='[data-quality],[data-resolution],[role=menuitemradio],[class*="quality" i] :is(li,button,[data-value])';
const configs="[data-sources],[data-setup],[data-media-definitions],[data-hls],[data-hls-url]";
const preloads='link[rel~="preload" i][href]';
const playlistType=/^(?:application|audio)\/(?:vnd\.apple\.|x-)?mpegurl(?:\s*;|$)/i;
const streamAddress=/^(?:(?:https:)?\/\/|\.{0,2}\/|[^\s?#"']+\.m3u8(?:[?#]|$))/i;
const codec=f=>f.videoCodec||f.codec;
const tie=(a,b)=>Number(!!a.choice)-Number(!!b.choice) || (a.audioRank||0)-(b.audioRank||0);
function ranked(files,fallback=tie){
  files.sort(fallback);
  // Sort only comparable slots. Missing declarations keep their place.
  function order(key,field){
    const groups=new Map();
    files.forEach((f,i)=>{
      const k=key(f);
      if(!k) return;
      if(!groups.has(k)) groups.set(k,[]);
      groups.get(k).push(i);
    });
    for(const slots of groups.values()){
      const sorted=slots.map(i=>files[i]).sort((a,b)=>b[field]-a[field]);
      slots.forEach((i,j)=>files[i]=sorted[j]);
    }
  }
  order(f=>f.fps && f.height,"fps");
  order(f=>f.fps && codec(f) && f.average && [f.height,f.fps,codec(f)].join(),"average");
  return files.sort((a,b)=>(b.height||0)-(a.height||0));
}
const better=(a,b)=>ranked([b,a])[0]===a;
function qualityFiles(map){
  // One player can put each height under a separate key. A playlist
  // labeled "auto" has no height of its own.
  const files=[];
  for(const [label,items] of Object.entries(map)){
    if(!Array.isArray(items) || !/^(?:auto|\d{3,4}p?|[48]k)$/i.test(label)) continue;
    for(const item of items){
      if(item && typeof item==="object") files.push({...item,label:item.label||heightOf(label)});
    }
  }
  return files;
}
function videoAssets(assets){
  // Media libraries also list thumbnails, audio-only renditions and
  // transcodes that aren't ready yet. Keep only identified videos.
  const excluded=/^(?:ads?|audio|preview|storyboard|thumb(?:nail)?)(?:\b|_)/i;
  return assets.filter(a=>a && !a.remote && (a.status==null || a.status===2) &&
    typeof a.type==="string" && /^(?:original|[\w-]+_video)$/i.test(a.type) &&
    !excluded.test(a.type) && !excluded.test(a.display_name))
    .map(a=>({url:a.url,height:a.height,label:a.display_name,sizeBytes:a.size}));
}
// Keep each list in its parent context. Scanning a parsed object again for
// arrays would turn recommendations and ads into additional main videos.
function playerSettings(text,add,addFiles,facts){
  if(!text || text.length>2000000 || !/\b(?:sources|mediaDefinitions|progressive|hls(?:Url|Src)?|encodings|qualities|assets)\b/i.test(text)) return;
  const literal=text.trim().replace(/;$/,"");
  const assignment=literal.match(/^(?:(?:var|let|const)\s+)?([\w$.]+)\s*=\s*/);
  let root;
  try{root=JSON.parse(assignment?literal.slice(assignment[0].length):literal);}
  catch{
    // In mixed scripts read only literal arrays. Never run player code.
    const readLists=(pattern,encodings)=>{
      for(const match of text.matchAll(pattern)){
        let files;
        try{files=JSON.parse(match[1]);}catch{facts.add("Unreadable source list");continue;}
        addFiles(files,encodings);
      }
    };
    readLists(/\b(?:mediaDefinitions|sources)["']?\s*[:=]\s*(\[(?:[^[\]]|\[[^[\]]*\])*\])/g,false);
    readLists(/^[ \t]*(?:(?:var|const|let)\s+)?(?:window\.)?[Ee]ncodings\s*=\s*(\[(?:[^[\]]|\[[^[\]]*\])*\])\s*(?:;|$)/gm,true);
    return;
  }
  const field=assignment?.[1].split(".").pop();
  if(field==="sources" || field==="mediaDefinitions" || /^(?:window\.)?(?:[Ee]ncodings|qualities|media)$/.test(assignment?.[1]))
    root={[field]:root};
  let remaining=3000;
  function visit(node,depth,stream=false,hint,parent){
    if(depth>12 || !node || typeof node!=="object" || node.remote) return;
    const height=node.height||node.quality||node.label||hint;
    for(const [key,value] of Object.entries(node)){
      if(--remaining<0) break;
      if(/^(ads?|related|recommendations|previews?|thumbs?|thumbnails?|fallbackUrls|av1|hevc|h265)$/i.test(key)) continue;
      if(/^[Ee]ncodings$/.test(key) && Array.isArray(value)) addFiles(value,true);
      if(key==="qualities" && value && !value.remote && typeof value==="object" && !Array.isArray(value))
        addFiles(qualityFiles(value));
      if(parent==="media" && key==="assets" && Array.isArray(value)){
        addFiles(videoAssets(value));
        continue;
      }
      const fileList=key==="sources" || key==="mediaDefinitions" || (parent==="files" && key==="progressive");
      if(fileList && Array.isArray(value)) addFiles(value,false,key);
      if(key==="mediaDefinitions") continue;
      if(key==="sources" && !value?.remote && !value?.standard?.remote){
        const entries=value?.standard?.h264;
        if(entries && typeof entries==="object") addFiles([].concat(entries));
      }
      const hlsKey=/^hls(?:Url|Src)?$/i.test(key);
      const keyHeight=Array.isArray(node)?0:heightOf(key);
      if(typeof value==="string"){
        if((hlsKey || stream && (keyHeight || /^(url|src|file|videoUrl|h264|avc1)$/i.test(key))) && streamAddress.test(value))
          add(value,keyHeight||height,"hls",node,"Player settings");
        // A fallback can be a different rendition from the labeled primary.
        else if(stream && key==="fallback" && /^[^?#]+\.m3u8(?:[?#]|$)/i.test(value))
          add(value,0,"hls",node,"Player settings");
      }else if(value && typeof value==="object"){
        visit(value,depth+1,stream||hlsKey,stream?keyHeight||hint:undefined,key);
      }
    }
  }
  visit(root,0);
}
function skipPlayerTemplate(text,offset){
  const template=/\\[\s\S]|`|\$\{/g;
  const expression=/\/\*[\s\S]*?(?:\*\/|$)|\/\/[^\r\n]*|"(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*'|[`{}]/g;
  const depth=[0];
  while(depth.length){
    const current=depth.at(-1);
    const pattern=current?expression:template;
    pattern.lastIndex=offset;
    const match=pattern.exec(text);
    if(!match) return text.length;
    offset=pattern.lastIndex;
    const token=match[0];
    if(current){
      if(token==="`") depth.push(0);
      else if(token==="{") depth[depth.length-1]++;
      else if(token==="}") depth[depth.length-1]--;
    }else if(token==="`") depth.pop();
    else if(token==="${") depth[depth.length-1]=1;
  }
  return offset;
}
// Bind an opaque MP4 only through the player's literal setup. Skip strings
// and comments so a declaration shown as data cannot supply media.
function literalPlayerSetup(text){
  if(!text || text.length>2000000 || !text.includes("VideoPlayer")) return;
  const declarations=/\/\*[\s\S]*?(?:\*\/|$)|\/\/[^\r\n]*|"(?:\\[\s\S]|[^"\\])*"|'(?:\\[\s\S]|[^'\\])*'|`|(?:^|[;\r\n}])\s*(var\s+sources\s*=\s*\[\s*\]\s*;)/g;
  const push=/\s*sources\s*\.\s*push\s*\(\s*\{\s*type\s*:\s*(["'])video\/mp4\1\s*,\s*src\s*:\s*(["'])(https:\/\/[^"'\\\s]+)\2\s*,\s*engine\s*:\s*(["'])html5\4\s*,?\s*\}\s*\)\s*;/y;
  const constructor=/\s*\$_Player\s*=\s*new\s+VideoPlayer\s*\(\s*\{/y;
  const option=/\s*(\w+)\s*:\s*(?:"([^"\\\r\n]*)"|'([^'\\\r\n]*)'|(true|false|sources))\s*([,}])/y;
  for(let match;(match=declarations.exec(text));){
    if(match[0]==="`") declarations.lastIndex=skipPlayerTemplate(text,declarations.lastIndex);
    if(!match[1]) continue;
    let end=match.index+match[0].length;
    const urls=[];
    while(urls.length<16){
      push.lastIndex=end;
      const entry=push.exec(text);
      if(!entry) break;
      urls.push(entry[3]);
      end=push.lastIndex;
    }
    constructor.lastIndex=end;
    if(!urls.length || !constructor.test(text)) continue;
    option.lastIndex=constructor.lastIndex;
    const fields=new Set();
    let bound=false;
    for(let field;fields.size<16 && (field=option.exec(text));){
      const [,key,double,single,bare,separator]=field;
      if(fields.has(key)) break;
      fields.add(key);
      if(key==="sources") bound=bare==="sources";
      if(key==="playerSelector"){
        const selector=double??single;
        if(bound && /^#[a-z][\w-]{0,63}$/i.test(selector)) return {selector,urls};
        break;
      }
      if(separator==="}") break;
    }
  }
}
function listedBytes(value){
  if(typeof value==="number") return Number.isSafeInteger(value) && value>0?value:undefined;
  if(typeof value!=="string" || value.length>40) return;
  const match=value.trim().match(/^(\d+(?:\.\d+)?)\s*(bytes?|[KMGT]i?B|B)?$/i);
  // A lowercase b can mean bits. Avoid treating it as bytes.
  if(!match || match[2]?.endsWith("b") || (!match[2] && match[1].includes("."))) return;
  const unit=(match[2]||"B").toUpperCase();
  const bytes=Math.round(Number(match[1])*(unit.includes("I")?1024:1000)**"BKMGT".indexOf(unit[0]));
  if(Number.isSafeInteger(bytes) && bytes>0) return bytes;
}
function groupFileVersions(variants,activePlayers){
  // Identical heights alone are common across unrelated clips. Require
  // links sharing a stem and an explicit resolution or codec difference.
  const families=new Map(),metadata=[];
  for(const file of variants.values()){
    if(["JSON-LD","Open Graph"].includes(file.via)) metadata.push(file);
    if(file.via!=="Link") continue;
    const {origin,pathname}=new URL(file.url);
    const match=pathname.split("/").pop().match(/^(.+?)[_.-](\d{3,4})p(?:[._-](av1|av01|h264|avc1|hevc|h265|vp9))?\.(mp4|m4v|webm)$/i);
    if(!match || Number(match[2])!==file.height) continue;
    const [,stem,,codec]=match;
    if(codec) file.codec=({av01:"av1",avc1:"h264",h265:"hevc"})[codec.toLowerCase()]||codec.toLowerCase();
    const folder=/^\d{5,}$/.test(stem)?"":pathname.slice(0,pathname.lastIndexOf("/")+1);
    const key=origin+"/"+folder+stem;
    if(!families.has(key)) families.set(key,[]);
    families.get(key).push(file);
  }
  // Some players append a slash and query to the file also named in
  // page metadata. Only group that unique path on a single player.
  if(activePlayers===1 && metadata.length===1){
    const meta=metadata[0],url=new URL(meta.url);
    const matches=[...variants.values()].filter(file=>file.group?.localName==="video" &&
      file.url.split("?")[0]===url.href+"/");
    if(!url.search && matches.length===1 && (!meta.height || meta.height===matches[0].height)){
      meta.group=matches[0].group;
      meta.playerAlias=true;
    }
  }
  for(const links of families.values()){
    if(new Set(links.map(f=>f.height+"/"+(f.codec||""))).size<2) continue;
    const family={versions:true,localName:"a"};
    for(const file of links) file.group=family;
    if(activePlayers<=1 && metadata.length===1 && variants.size===links.length+1 &&
       links.some(f=>f.height===metadata[0].height)) metadata[0].group=family;
  }
}
function primaryMetadata(doc,base,kinds){
  const nodes=[];
  for(const script of doc.querySelectorAll('script[type="application/ld+json"]')){
    if(script.closest('.related,.recommendations,.ad')) continue;
    try{
      for(const data of [].concat(JSON.parse(script.textContent))){
        for(const node of [data].concat(data?.["@graph"]||[]))
          if([].concat(node?.["@type"]).some(kind=>kinds.includes(kind))) nodes.push(node);
      }
    }catch{ /* A malformed block must not hide later metadata. */ }
  }
  const address=node=>node.url || node.mainEntityOfPage?.["@id"] || node.mainEntityOfPage;
  const matches=nodes.filter(node=>{
    const value=address(node);
    if(typeof value!=="string" || !value) return false;
    try{
      const link=new URL(value,base);
      return videoPageURL(link).href.split("#")[0]===videoPageURL(base).href.split("#")[0];
    }catch{return false;}
  });
  if(matches.length===1) return matches[0];
  return nodes.length===1 && !address(nodes[0])?nodes[0]:{};
}
function uniqueName(value){
  const names=new Set([].concat(value).map(v=>tidy(v?.name??v)).filter(Boolean));
  return names.size===1?[...names][0]:"";
}
const keywordsOf=value=>Array.isArray(value)?value:typeof value==="string"?value.split(","):[];
const tagList=tags=>[...new Set(tags.map(t=>tidy(t,100)).filter(Boolean))].slice(0,100);
function videoDate(value){
  const match=typeof value==="string" && /^(\d{4})-(\d\d)-(\d\d)(?:T([01]\d|2[0-3]):[0-5]\d(?::[0-5]\d(?:\.\d{1,6})?)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)?)?$/.exec(value);
  if(!match || !Number(match[1])) return;
  const date=new Date(value.slice(0,10)+"T00:00:00Z");
  if(Number.isFinite(date.getTime()) && date.toISOString().startsWith(value.slice(0,10))) return value;
}
function inspectPage(doc,href,playback,lists=new Map()){
  const player=new Set(),facts=new Set();
  const base = new URL(href);
  // Detached playlist pages have no browsing context of their own.
  let mediaBase=base;
  if(doc===document) mediaBase=doc.baseURI;
  else {
    const declared=doc.querySelector("base[href]");
    if(declared) try{mediaBase=new URL(declared.getAttribute("href"),base);}catch{ /* Keep the page URL for invalid bases. */ }
  }
  const meta = key => tidy(doc.querySelector('meta[property="'+key+'"],meta[name="'+key+'"]')?.content,4000);
  const ld=primaryMetadata(doc,base,["VideoObject"]);
  const title = tidy(doc.title) || meta("og:title") || tidy(ld.name) || tidy(doc.querySelector("h1")?.textContent) || base.hostname;
  const author=uniqueName(ld.author) || uniqueName(ld.creator);
  const keywords = ld.keywords || meta("keywords");
  const stats = [].concat(ld.interactionStatistic || []);
  function count(kind) {
    const stat = stats.find(x=>String(x?.interactionType?.["@type"] || x?.interactionType).includes(kind));
    const v = stat?.userInteractionCount;
    if (v != null && v !== "" && Number.isSafeInteger(+v) && +v>=0) return +v;
  }
  const profiles=Array.from(doc.querySelectorAll('a[rel~="author"],[itemprop="author"] a,[itemprop="author"] [itemprop="name"]'))
    .filter(a=>!a.closest(".related,.recommendations,.ad")).map(a=>a.content||a.textContent);
  const info = {
    title, id:videoId(base.pathname), site:base.hostname,
    headline:tidy(ld.name) || meta("og:title"), description:tidy(ld.description,4000) || meta("og:description") || meta("description"),
    author:author || meta("author") || uniqueName(profiles),
    uploader:uniqueName(ld.uploader) || uniqueName(Array.from(doc.querySelectorAll(
      '[itemprop="uploader"] [itemprop="name"],.userInfoBlock a.bolded,.video-uploader a'))
      .filter(a=>!a.closest(".related,.recommendations,.ad")).map(a=>a.content||a.textContent)),
    uploaded:videoDate(tidy(ld.uploadDate)),
    published:videoDate(tidy(ld.datePublished)) || videoDate(meta("article:published_time")) ||
      videoDate(tidy(doc.querySelector('[itemprop="datePublished"]')?.getAttribute("datetime"))),
    duration:tidy(ld.duration) || meta("video:duration") || tidy(doc.querySelector('[itemprop="duration"]')?.getAttribute("content")),
    tags:tagList([...keywordsOf(keywords),...Array.from(doc.querySelectorAll(
      'meta[property="video:tag"],a[rel~="tag"],.video-detailed-info .tagsWrapper a.isTag'),x=>!x.closest('.ad,.recommendations,.related') && (x.content||x.textContent))]),
    genre:tidy(ld.genre), language:tidy(ld.inLanguage) || tidy(doc.documentElement.lang),
    license:tidy(ld.license).split(/[?#]/)[0],
    views:count("WatchAction"), likes:count("LikeAction"), comments:count("CommentAction"),
    categories:Array.from(doc.querySelectorAll('a[href*="/category/"]'), a=>!a.closest(".ad,.recommendations,.related") && tidy(a.textContent,100)).filter(Boolean).slice(0,20)
  };
  const variants=new Map(),playlists=new Map(),typedPlayers=new Set();
  const skip='aside,[data-ad],.advertisement,.related-videos,.recommendations,[data-preview],.preview,.video-preview,.thumb,.thumbnail,.video-thumb,.video-thumbnail';
  function previewCard(el){
    if(el.closest(skip)) return true;
    const card=el.closest(".video-item,.video-card,[data-video-id]");
    const link=el.closest("a[href]") || card?.querySelector("a[href]");
    if(!link || link.hasAttribute("download") || (!card && !link.querySelector("video"))) return false;
    try{
      const target=new URL(link.getAttribute("href"),mediaBase);
      return (target.origin!==base.origin || target.pathname!==base.pathname) && !/\.(mp4|m4v|webm|m3u8)$/i.test(target.pathname) &&
        (!!videoId(target.pathname) || !!link.querySelector("video:not([controls])"));
    }catch{return false;}
  }
  function option(label){
    const h=heightOf(label);
    if(h && h<=8640 && player.size<20) player.add(h);
  }
  function settings(data){
    return [data.setup,data.sources && "sources="+data.sources,
      data.mediaDefinitions && "mediaDefinitions="+data.mediaDefinitions];
  }
  const endpoints=new Set(),excluded=new Set(),players=[];
  function exclude(src){
    if(!src || typeof src!=="string") return;
    try{excluded.add(new URL(src,mediaBase).href.split("#")[0]);}catch{}
  }
  for(const video of doc.querySelectorAll("video")){
    if(!previewCard(video)){players.push(video);continue;}
    exclude(video.currentSrc);
    for(const el of [video,...video.querySelectorAll("source")]){
      for(const src of [el.getAttribute("src"),el.dataset.src,el.dataset.hls,el.dataset.hlsUrl]) exclude(src);
      for(const config of settings(el.dataset))
        playerSettings(config,exclude,files=>{
          for(const file of files) exclude(file?.videoUrl||file?.file||file?.src||file?.url);
        },new Set());
    }
  }
  const primary=players.length===1?players[0]:null;
  for(const el of doc.querySelectorAll(controls)){
    if(!el.closest("video") && !previewCard(el)) option(el.dataset.quality||el.dataset.resolution||tidy(el.textContent)||el.dataset.value);
  }
  if(player.size) facts.add("Quality controls");
  function add(src,hint,type,group,via,measured=false,size,meta={}) {
    if (!src || typeof src!=="string") return;
    let url;
    try { url = new URL(src,mediaBase); } catch { return; }
    if(url.protocol!=="https:" || url.port || url.username || url.password ||
       !url.hostname.includes(".") || /(?:\.local|\.localhost|\.\d+)$/.test(url.hostname)) return;
    const ext = url.pathname.match(/\.(mp4|webm|m4v)$/i)?.[1].toLowerCase()
      || (type==="video/mp4" ? "mp4" : type==="video/webm" ? "webm" : "");
    if(/(?:^|[/_.-])(?:previews?|thumbs?|thumbnails?)(?:[/_.-]|$)/i.test(url.pathname)) return;
    url.hash="";
    const hls=/\.m3u8$/i.test(url.pathname) || /hls|mpegurl/i.test(type);
    if(excluded.has(url.href) && via!=="Player") return;
    if(hls || /\.mpd$/i.test(url.pathname)){
      facts.add(hls?"HLS":"DASH");
      for(const q of [].concat(hint)) option(q);
      if(hls && !/\.mpd$/i.test(url.pathname)){
        // Only a scalar label attached to this rendition can identify a bare
        // media playlist. A menu, decoded player or list of heights cannot.
        const height=measured || Array.isArray(hint)?0:heightOf(hint);
        const old=playlists.get(url.href);
        if(old && height && height!==old.height) old.height=old.height===0?height:null;
        if(!old && playlists.size<64) playlists.set(url.href,{url:url.href,height,group,
          observed:via==="Playback",preload:via==="Preload"});
      }
      return;
    }
    if(!ext){
      if(group && !group.localName){
        facts.add("Unconfirmed player source");
        for(const q of [].concat(hint)) option(q);
      }
      return;
    }
    const label=heightOf(hint),pixels=label||(meta.inferPathHeight===false?0:heightOf(url.pathname));
    const width=Number(meta.width);
    const height=Number.isInteger(width) && width>0?Math.min(width,pixels):pixels;
    const old = variants.get(url.href);
    const basis=measured?"decoded":label?"label":"filename";
    const sizeBytes=old?.sizeBytes ?? listedBytes(size);
    if(!old || !old.height || (label && old.basis==="filename"))
      variants.set(url.href,{url:url.href,height,ext,via,basis,group:old?.group||group,sizeBytes});
    else if(sizeBytes) old.sizeBytes=sizeBytes;
    const file=variants.get(url.href);
    const fps=Number(meta.frameRate||meta.fps),average=Number(meta.averageBitrate);
    if(fps>0 && fps<=1000) file.fps=fps;
    if(Number.isSafeInteger(average) && average>0) file.average=average;
    const codec=String(meta.codec||meta.codecs||"").toLowerCase().split(/[.,]/)[0];
    if(/^(h264|hevc|av1|vp9|avc1|hvc1|av01|vp09)$/.test(codec))
      file.codec=({avc1:"h264",hvc1:"hevc",av01:"av1",vp09:"vp9"})[codec]||codec;
    if(variants.size>1024) throw new Error("Too many renditions for one player.");
    return old?.group;
  }
  // An empty player and a playing blob can coexist. Only the current URL
  // can inherit a video's measured height, never a separate metadata file.
  let decoded=0,playerNumber=0,activePlayers=0,blob=false;
  for(const v of players){
    const h=v.videoHeight,src=v.currentSrc;
    if(src || v.getAttribute("src") || v.dataset.src || v.matches(configs) ||
       v.querySelector("source[src],source[data-src]")) activePlayers++;
    if(h) decoded=Math.max(decoded,h);
    const kind=/^blob:/i.test(src)?"blob":src?"source set":"no current source";
    if(kind==="blob") blob=true;
    if(++playerNumber<=10) facts.add("Player "+playerNumber+" · "+kind+(h?" · "+h+"p decoded":""));
    if(src) add(src,h,v.getAttribute("type"),v,"Player",!!h,null,{width:v.videoWidth});
  }
  for (const el of [...doc.querySelectorAll('video,video source'),...doc.querySelectorAll('a[href]')]) {
    if(previewCard(el)) continue;
    const hint = ["data-height","data-quality","data-resolution","data-res","res","label","size","title","aria-label"]
      .map(k=>el.getAttribute(k)).find(v=>heightOf(v)) || (el.matches("a") && tidy(el.textContent));
    const quality=el.hasAttribute("download") && /^(?:\d{3,4}p?|[48]k)$/i.test(tidy(el.textContent));
    const group=el.closest("video") || (quality?null:el);
    const size=el.dataset.sizeBytes ?? el.dataset.fileSize ?? el.dataset.filesize;
    const src=el.getAttribute('src') || el.getAttribute('href');
    add(src,hint,el.getAttribute("type"),group,el.matches("a")?"Link":"Player",false,size,el.dataset);
    if(group?.localName==="video") add(el.dataset.src,hint,el.getAttribute("type"),group,"Player",false,src?undefined:size);
  }
  for(const enc of [ld].concat(ld.encoding||[],ld.associatedMedia||[])){
    for(const src of [].concat(enc?.contentUrl||[]))
      add(src,enc?.height?.value || enc?.height,enc?.encodingFormat,null,"JSON-LD",false,enc?.contentSize);
  }
  add(meta("og:video:secure_url")||meta("og:video:url")||meta("og:video"),meta("og:video:height"),meta("og:video:type"),null,"Open Graph");
  for(const el of doc.querySelectorAll("script:not([src]),"+configs)) {
    if(previewCard(el)) continue;
    const data=el.dataset;
    const explicit=data.hlsUrl||data.hls;
    if(explicit && streamAddress.test(explicit))
      add(explicit,data.height||data.quality,"hls",el,"Player settings");
    const addFiles=(files,encodings=false,field)=>{
      const owners=new Set(),list={owner:el.closest("video")};
      for(const f of files){
        if(!f || typeof f!=="object") continue;
        const endpoint=field==="mediaDefinitions" && f.remote===true && sourceListAddress(f,mediaBase);
        if(endpoint && players.length<=1){
          endpoints.add(endpoint);
          if(lists.has(endpoint)) addFiles(lists.get(endpoint));
          continue;
        }
        const label=f.height||f.quality||f.label||(encodings && f.name);
        const type=f.format||f.type;
        const src=f.videoUrl||f.file||f.src||f.url||f.link||(encodings && f.filename);
        if(!f.remote && /hls|mpegurl/i.test(type)){
          facts.add("HLS");
          for(const q of [].concat(label)) option(q);
          add(src,label,type,list,"Player list");
          continue;
        }
        if(f.remote || type && !/^(video\/)?(mp4|m4v|webm)$/i.test(type)){
          facts.add(f.remote?"Remote list not loaded":/hls|mpegurl/i.test(type)?"HLS":/dash/i.test(type)?"DASH":"Other format");
          for(const q of [].concat(label)) option(q);
          continue;
        }
        const owner=add(src,label,type,list,"Player list",false,f.sizeBytes ?? f.fileSize ?? f.filesize ?? f.contentSize,f);
        if(owner && owner!==list) owners.add(owner);
      }
      if(owners.size===1) list.owner=[...owners][0];
    };
    const addSetting=(src,height,type,group,via)=>add(src,height,type,el.closest("video")||group,via);
    for(const config of settings(data))
      playerSettings(config,addSetting,addFiles,facts);
    if(el.localName!=="script") continue;
    const text=el.textContent;
    const scriptType=el.getAttribute("type");
    if(doc===document && (!scriptType || /^(?:module|(?:text|application)\/javascript)$/i.test(scriptType)) &&
       !el.closest(".ad,.related")){
      const setup=literalPlayerSetup(text);
      if(setup){
        const targets=doc.querySelectorAll(setup.selector);
        if(targets.length===1 && !previewCard(targets[0]) && !targets[0].closest(".ad,.related")){
          const target=targets[0];
          const owned=players.filter(video=>video===target || target.contains(video));
          if(owned.length===1 && !owned[0].closest(".ad,.related")){
            const [video]=owned;
            const urls=setup.urls.flatMap(src=>{
              try{
                const url=new URL(src);
                return url.username || url.password || url.port?[]:[url.href];
              }catch{return [];}
            });
            if(!/^https?:/i.test(video.currentSrc) || urls.includes(video.currentSrc)){
              if(new Set(urls).size>1) typedPlayers.add(video);
              for(const url of urls){
                const current=url===video.currentSrc;
                const height=current?video.videoHeight:0;
                add(url,height,"video/mp4",video,"Player list",!!height,null,
                  {width:current?video.videoWidth:0,inferPathHeight:false});
              }
            }
          }
        }
      }
    }
    playerSettings(text,add,addFiles,facts);
    for (const m of text.matchAll(/\bstream_url_(\d{3,4}p?|4k|8k)\s*=\s*['"]([^'"]+)['"]/gi))
      add(m[2].replace(/\\\//g,"/"),m[1],"",null,"Page script");
  }
  // Hints may belong to another player. Never infer their height from it.
  const listed=playlists.size;
  for(const link of doc.querySelectorAll(preloads)){
    if(previewCard(link) || !["","fetch","video"].includes(link.as)) continue;
    const src=link.getAttribute("href");
    const stream=playlistType.test(link.type) || /^[^?#]+\.m3u8(?:[?#]|$)/i.test(src);
    if(stream || (link.as==="video" && !variants.size && !listed && players.length<=1))
      add(src,link.dataset.height,stream?"hls":link.type,stream?null:primary,"Preload");
  }
  if(playlists.size>listed) facts.add("HLS preload link · player unconfirmed");
  const solo=!!primary && !playlists.size && (!variants.size ||
    (blob && [...variants.values()].every(file=>file.via==="Link")));
  let attributed;
  if(playback && (primary || blob)){
    const before=playlists.size;
    const requests=playback(listed,primary).filter(entry=>!excluded.has(entry.name.split("#")[0]));
    if(solo) attributed=attributedRequest(primary,requests);
    for(const {name} of requests){
      if(/^[^?#]+\.m3u8(?:[?#]|$)/i.test(name)) add(name,0,"hls",null,"Playback");
      else if(name===attributed && !variants.size) add(name,0,"",primary,"Playback");
    }
    if(playlists.size>before) facts.add("HLS address seen during playback · player unconfirmed");
  }
  // Group sources from one player. Separate players and distinct links at
  // the same height must never disappear into a quality picker.
  groupFileVersions(variants,activePlayers);
  const groups=new Map();
  for(const {group:source,basis,...file} of variants.values()){
    if(facts.size<20) facts.add(file.via+" · "+(file.height?file.height+"p ("+basis+")":"unknown height"));
    const group=source?.owner||source;
    const files=groups.get(group)||[];
    if(!group && files.some(v=>v.height===file.height)) groups.set(file.url,[file]);
    else {files.push(file); groups.set(group,files);}
  }
  if(!groups.size && info.id && !playlists.size) groups.set(null,[]);
  const playerMax=Math.max(decoded,...player);
  // Keep DOM references out of rows sent to the helper and GM_saveTab.
  const byPlayer=new Map();
  function evidenceFor(owner){
    if(!byPlayer.has(owner)) byPlayer.set(owner,{videos:[],sources:[]});
    return byPlayer.get(owner);
  }
  if(groups.size<=1 && activePlayers<=1){
    const artwork=[].concat(ld.thumbnailUrl||[])[0] || primary?.getAttribute("poster");
    if(typeof artwork==="string" && artwork) try{
      const image=new URL(artwork,base);
      if(image.protocol==="https:" && !image.username && !image.password) info.thumbnail=image.href;
    }catch{}
  }
  const videos=[...groups].map(([group,files])=>{
    const rank=f=>f.via!=="Link"?2:f.codec?1:0;
    ranked(files,(a,b)=>group?.versions?rank(a)-rank(b):0);
    const heights=[...new Set(files.map(f=>f.height).filter(Boolean))];
    const versions=!!group?.versions || (typedPlayers.has(group) && files.length>1) ||
      files.filter(f=>f.height).length>heights.length;
    const row={info:{...info,heights},playerMax,best:files[0],versions,alias:files.find(f=>f.playerAlias)?.url,
      alternates:versions?files.slice(1):heights.slice(1).map(h=>files.find(f=>f.height===h))};
    // A page-wide metadata file can be the only evidence for an empty
    // player. It cannot join a separate group that already owns a file.
    const metadataOnly=!group && groups.size===1 && !playlists.size &&
      files.every(file=>["JSON-LD","Open Graph"].includes(file.via));
    evidenceFor(metadataOnly?primary:group).videos.push(row);
    return row;
  });
  // One player can publish several signed playlists. Count independent
  // owners, not quality labels, empty video placeholders or playback hints.
  const entries=[...playlists.values()];
  const owners=new Set(entries.slice(0,listed).map(({group})=>group?.owner||group));
  const onePlayer=activePlayers===1 || playerNumber===1;
  const lonePreload=!listed && onePlayer && entries.filter(s=>s.preload).length===1;
  const fileOwner=groups.keys().next().value;
  function priority(entry){
    if(entry.observed && entry.url===attributed) return 1;
    if(entry.observed || entry.preload) return 0;
    return primary && (entry.group?.owner||entry.group)===primary?2:1;
  }
  const sources=entries.sort((a,b)=>priority(b)-priority(a)||(b.height||0)-(a.height||0)).map(({url,height,group,observed,preload})=>{
    const owner=group?.owner||group;
    let scope="source";
    if(observed && url===attributed) scope="stream";
    if(!observed && groups.size<=1 && activePlayers<=1){
      if(preload){
        if(lonePreload && (!fileOwner || fileOwner.localName==="a")) scope="stream";
      }else if(owners.size===1){
        if(!groups.size || groups.has(owner) || (groups.has(null) && owner?.localName!=="a")) scope="page";
        else if(onePlayer && fileOwner?.localName==="a" && owner?.localName!=="a") scope="stream";
      }
    }
    const ambiguous=(observed && scope!=="stream") || activePlayers>1 || (preload && (!lonePreload || fileOwner===primary)) ||
      (owners.size>1 && (!primary || owner!==primary));
    const source={url,height,info:{...info},scope,observed,preload,ambiguous,sameFiles:groups.has(owner)};
    evidenceFor(primary && !ambiguous && scope!=="source"?primary:owner).sources.push(source);
    return source;
  });
  if(facts.has("HLS") && !sources.length) facts.add("No usable HLS playlist address");
  return {videos,player,facts,decoded,sources,primary,byPlayer,endpoints,activePlayers,playerNumber,directFiles:variants.size};
}
const box = document.createElement("div");
box.style.cssText = "all:initial!important;position:fixed!important;right:18px!important;bottom:20px!important;z-index:2147483646!important";
const shadow = box.attachShadow({mode:"closed"});
const packed=/*__PANEL__*/`
<style>
* {box-sizing:border-box} :host {
  color-scheme:dark;
  --secondary:12px;--body:13px;--primary:14px;--heading:16px;
  --gap:5px;--space:8px;--compact:5px 8px;--radius:7px;--card-radius:9px;
  --surface:#141922;--well:#0e141e;--card:#1b222e;--control:#30394a;--input:#0c1017;--text:#eff4fc;--bright:#fff;--muted:#c2cee1;--control-edge:#52627b;--border:#384356;--label:#e7eef9;--raised:#202835;--secondary-text:#dae5f6;
  --measure:#9cdcff;--success:#a1f1d2;--pending:#ffe5a8;--danger:#ff959d;--error:var(--fill);
  --outline:1px solid var(--border);--control-outline:1px solid var(--control-edge);
  --action-edge:#879bb7;--selection:#a9d2ff;--action-warning:var(--pending);--focus:#ffdf8d
}
section,button,input,textarea,select,dialog{font:var(--body)/1.45 system-ui,sans-serif;color:var(--text)}
select,option{color-scheme:dark;color:var(--bright);background:var(--raised)}
select{min-width:0;max-width:100%;border:var(--control-outline);border-radius:var(--radius);padding:6px}
select:disabled,option:disabled{color:var(--muted)}
#options .line:has(#patternFields){flex-wrap:wrap}
#embeddingMode{flex:1 1 auto}
section{container-type:inline-size;overflow:auto;scrollbar-gutter:stable;overscroll-behavior:contain;background:var(--surface);border:1px solid #3b4452;border-radius:19px;padding:16px;box-shadow:0 15px 80px #0009}
button{border:0;background:var(--control);border-radius:var(--radius);cursor:pointer;padding:6px 9px;font-weight:650}
button:enabled:hover{filter:brightness(1.14)}
button:disabled{background:var(--well);color:var(--muted);cursor:default}
strong{font-size:var(--body);letter-spacing:-.4px}small,#note{font:var(--secondary)/1.5 system-ui;color:var(--secondary-text);display:block;overflow-wrap:anywhere}
header,.line,.buttons,.item{display:flex;align-items:center;gap:var(--space)}header,.line{justify-content:space-between}
#toggle,#save,.primaryAction{font-size:var(--primary);background:var(--accent);color:#0a3028}
#toggle{box-shadow:0 4px 25px #0006;border:1px solid #74bba8;border-radius:30px;padding:10px 17px}
#toggle{padding:6px 14px 6px 7px;display:flex;align-items:center;gap:var(--space);border-color:var(--accent)}
#toggle canvas{width:32px;height:32px}
#toggle{flex-wrap:wrap;max-width:calc(100vw - 36px)}
#badge{font:700 var(--secondary)/1.35 system-ui;color:#fff;background:#152838;border-radius:var(--radius);padding:var(--compact);font-variant-numeric:tabular-nums}
#jobs,#videoList{display:flex;flex-direction:column}
#entries,#videoContent{flex:none;min-width:0}
.panelArt{flex:1 0 auto;display:flex;flex-direction:column;justify-content:flex-end;padding-top:12px;pointer-events:none}
.panelArt #posterImage{width:auto;max-width:min(100%,410px);max-height:calc(var(--poster-height,410px) - 12px);height:auto;margin:0 auto;flex:none;border-radius:var(--card-radius)}
.loadDetails{font-size:var(--secondary);margin:6px 0 0 25px;padding:var(--compact);color:var(--accent)}
#entries .queuePick,#closePolicy{font:600 var(--secondary) system-ui;border:var(--control-outline);background:var(--raised);color:var(--accent);border-radius:var(--radius);padding:6px 8px;max-width:100%}
#entries .queuePick{display:block;width:117px;margin:7px 0 0}
#entries .queuePick:focus{outline-color:var(--accent)}
#jobs #entries .nextUp{color:var(--accent);font-weight:700}
#jobs #entries .item.recent{background:#202c39;box-shadow:inset 3px 0 var(--accent);padding-inline:10px;border-radius:var(--radius)}
#jobs #entries .item[aria-current=true]{outline:2px solid var(--fill);outline-offset:-2px;border-radius:var(--radius);padding-inline:10px}
#queueSummary{display:flex;align-items:center;justify-content:space-between;gap:8px;height:18px;margin-bottom:6px}
#queueSummary small{min-width:0;white-space:nowrap;text-overflow:ellipsis;overflow:hidden;font-variant-numeric:tabular-nums}
#queueState{flex:1}
#recentText{max-width:40%}
#queueTools{display:grid;grid-template-columns:auto minmax(0,1fr) auto}
#queueTools button{white-space:nowrap;font-size:var(--secondary)}
#queueTools>#resumeSaved{grid-column:3}
#queueTools>#jumpRecent{grid-column:2;justify-self:start;overflow:hidden;text-overflow:ellipsis;max-width:100%}
#queueTools .actionCount{font-variant-numeric:tabular-nums}
#resumeOthers{padding:var(--compact);font-size:var(--secondary);color:var(--accent);white-space:nowrap}
#recentText{color:var(--accent)}
#closePolicy{display:block;width:100%;font-size:var(--body);margin:6px 0}
#closeLabel{display:block;font-size:var(--body);margin:12px 0}
#resumeOthers{margin:0 0 6px}
.quality{margin:7px 0 0 25px;display:flex;align-items:center;gap:var(--space);font-size:var(--secondary);color:var(--secondary-text)}
.quality select{min-width:0;max-width:100%;font:600 var(--secondary) system-ui;background:var(--raised);color:var(--bright);border:var(--control-outline);padding:4px 6px;border-radius:var(--radius)}
#hls select{flex:1 1 170px;min-width:0;max-width:100%;font:inherit;color:inherit;border:var(--control-outline);background:var(--input);padding:6px;border-radius:var(--radius)}
#hlsInfo{white-space:pre-line}
#hls .line{margin:6px 0}
#hls .line:not(:has(>:not([hidden]))){display:none}
#hlsSettings{margin-bottom:8px}
.chooseStream{margin-top:6px}
section.wide #online{white-space:normal;overflow-wrap:anywhere;text-overflow:clip}
section:not(.wide) .queueTitle{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.queueActions{display:flex;flex-direction:column;gap:var(--gap)}
#entries .handle{align-self:center;cursor:grab;touch-action:none;user-select:none;background:transparent;color:var(--edge);padding:6px;font:20px/1 system-ui}
#entries .handle:hover,#entries .handle:focus-visible{background:var(--control);color:var(--accent)}
#entries .handle:active{cursor:grabbing}
#entries [data-drop]{position:relative}
#entries [data-drop]::after{content:"";position:absolute;inset:0 0 auto;height:3px;background:var(--accent)}
#entries [data-drop=end]::after{top:auto;bottom:0}
[popover]{margin:0;inset:auto;padding:5px;border:var(--control-outline);border-radius:var(--card-radius);background:var(--surface);color:var(--text);box-shadow:0 6px 20px #0009;max-width:min(310px,96vw);max-height:45vh;overflow:auto}
[popover] button{display:block;text-align:left;width:100%;background:transparent;font-size:var(--body);overflow-wrap:anywhere}
[popover] button:is(:hover,:focus-visible),[popover] button[aria-pressed=true]{background:var(--control)}
[popover] small{padding:4px 8px}
#rowMenu input{max-width:100%;background:var(--input);border:var(--outline);padding:6px;user-select:text}
#entries .hold{color:var(--accent)}
#jobs .item .queueActions{flex:none}
header strong{display:flex;align-items:center;font-size:var(--heading);white-space:nowrap}
#version{margin-left:4px}
#artShortcut{display:flex;background:transparent;padding:0;margin-right:5px}
#artShortcut:has(canvas[hidden])::before{content:"◈";color:var(--accent);width:25px}
#brandIcon{width:25px;height:25px}
#artChoices{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,108px),1fr));gap:var(--space);margin-top:8px}
#artChoices button{background:#202938;border:1px solid #3a4960;display:flex;align-items:center;justify-content:center;gap:var(--space);flex-wrap:wrap;font-size:var(--secondary);padding:8px 3px}
#artChoices button[aria-pressed=true]{border-color:var(--accent);color:var(--accent);background:#0d1522}
#artChoices canvas{width:32px;height:32px}
#viewPoster{font-size:var(--secondary);padding:var(--compact);margin-block-start:var(--space)}
#viewPoster,#count{color:var(--accent)}
#cleanup{display:flex;align-items:center;flex-wrap:wrap;gap:5px 10px;margin:5px 0}
#prune{font-size:var(--secondary);padding:var(--compact)}
#unreachable{flex:1;min-width:128px}
#artTitle{font-size:var(--primary)}
.row{display:grid;grid-template-columns:1fr 1fr 1fr;gap:var(--space);margin:15px 0 6px}
.row label{font-size:var(--secondary);color:var(--secondary-text)}
input[type=number]{display:block;width:100%;min-width:0;padding:8px;margin-top:5px;background:var(--input);border:var(--outline);border-radius:var(--radius)}
input[type=checkbox]{accent-color:var(--selection);flex:none;width:16px;height:16px;margin:0}
label.item{cursor:pointer;font-size:var(--body);margin:9px 0}.item>div,.item>span{flex:1;min-width:0;overflow-wrap:anywhere}
#videoList,#jobs{overflow:auto;scrollbar-gutter:stable;padding-right:5px}
#results .item,#jobs .item{border-top:1px solid #2c3544;padding:9px 0;margin:0}
#jobs .item{font-size:var(--body)}
#note{background:var(--raised);border-radius:var(--card-radius);padding:10px;margin:12px 0}
#save{flex:1}.line button,.item button{font-size:var(--secondary);padding:var(--compact)}
.buttons{margin-top:12px}.line{margin:12px 0 6px}
#pick{font-weight:600}hr{border:0;border-top:1px solid #374150;margin:15px 0}
[hidden]{display:none!important}
:host{--accent:#a0f3db;--download-accent:#81edce;--track:#243247;--fill:#ffda53;--edge:#90a5be}
#jobs .item{align-items:flex-start;padding:12px 0}
#jobs .item>div{font-weight:600}
#spaceError{color:var(--fill);margin:3px 0 9px}
#jobs .transfer{display:flex;align-items:center;gap:12px;margin:7px 0}
.meter{display:block;flex:1;height:16px;border-radius:5px;background:var(--track);border:1px solid var(--edge);overflow:hidden}
.meter i{display:block;height:100%;background:var(--fill)}
.percent{font:750 var(--heading)/1.2 system-ui;font-variant-numeric:tabular-nums;color:var(--fill)}
@media(forced-colors:active){.meter{border-color:CanvasText;background:Canvas}.meter i{background:Highlight;forced-color-adjust:none}.percent{color:CanvasText}}
#comparisonList small{white-space:pre-line;font-variant-numeric:tabular-nums}
#results{display:grid;grid-template-columns:minmax(0,1fr);gap:var(--space);margin-top:8px}
#results article{min-width:0;padding:10px;border:1px solid #3c495b;background:var(--card);border-radius:var(--card-radius)}
#results article:focus-within{border-color:#7588a4}
#results article.saved{background:#202b3b;border-color:var(--control-edge)}
#results article .item{padding:0;border:0;align-items:flex-start}
#results .item input{margin-top:2px}
#reviewDefaults>details:not([open]){display:none}
#reviewDefaults>details{margin:6px 0 0;padding:8px;background:var(--well);border-radius:var(--radius)}
#waitingTags,.itemTagEditor{border:var(--outline);border-radius:var(--radius);padding:7px 9px}
#waitingTags{margin-bottom:7px}
#waitingSelection{display:flex;align-items:center;flex-wrap:wrap;gap:var(--gap);margin-top:7px}
#waitingSelected{font-variant-numeric:tabular-nums;color:var(--accent)}
.waitingTagLabel{display:flex;align-items:flex-start;gap:var(--space);cursor:pointer;
  margin:6px 0 2px;min-height:22px;line-height:20px;color:var(--label)}
.waitingTagLabel .waitingTagPick{margin-top:2px}
.waitingTagLabel+.effectiveTags{padding-inline-start:calc(16px + var(--space))}
.tagEditor,.routeFields{display:grid;min-width:0;gap:var(--gap);margin-top:7px}
.tagEditor label,.routeFields label{display:grid;gap:var(--gap);min-width:0;font:600 var(--secondary)/1.4 system-ui;color:var(--label)}
.tagEditor textarea,.tagEditor select,.routeFields input{min-width:0;max-width:100%;font:var(--body)/1.45 system-ui;color:var(--text);background:var(--input);border:var(--control-outline);border-radius:var(--radius);padding:var(--compact)}
.tagEditor textarea,.routeFields input{width:100%}
.tagEditor textarea{resize:vertical}
.routeFields input::placeholder{color:var(--muted);opacity:1}

.tagActions button,.routeFields button,.routeRule button,button.routeChoice{font:600 var(--secondary)/1.4 system-ui;padding:var(--compact);border-radius:var(--radius)}
.tagEditor [role=status]:empty{display:none}
.routeFields button{justify-self:start}
.routeRule{display:flex;justify-content:space-between;align-items:center;gap:var(--space);border-top:var(--outline);padding:5px 0}
.routeRule>div{min-width:0;overflow-wrap:anywhere}
.routeRule strong{font-size:var(--secondary)}
.effectiveTags,.routePath{overflow-wrap:anywhere;white-space:pre-wrap}
.itemTagEditor{margin-top:6px;min-width:0}
.tagInput{background:var(--input);border:var(--control-outline);border-radius:var(--radius);padding:6px}
.tagInput:focus-within{border-color:var(--accent)}
.tagInput textarea{display:block;resize:vertical;background:transparent;border:0;padding:4px 2px;outline:none}
.tagInput textarea::placeholder{color:var(--muted);opacity:1}
.effectiveTags fieldset{display:flex;flex-wrap:wrap;gap:var(--gap);min-width:0;margin:0;padding:0;border:0;font:var(--secondary)/1.4 system-ui;color:var(--secondary-text)}
.effectiveTags fieldset:not(:empty){margin-bottom:4px}
.effectiveTags .tagChip{display:flex;align-items:center;max-width:100%;gap:2px;padding-left:8px;border-radius:var(--radius);background:#253447}
.tagText{min-width:0;overflow-wrap:anywhere;user-select:text}
.tagChip button{flex:none;width:24px;height:24px;padding:0;font:17px/1 system-ui;border-radius:var(--radius);background:transparent;color:var(--accent)}
.tagChip button:is(:hover,:focus-visible){background:#475970;color:white}
.reviewSource{display:block;margin:4px 0 0 25px;overflow-wrap:anywhere;font-size:var(--secondary);color:var(--accent)}
.reviewSource span{display:block;color:var(--secondary-text);user-select:text}
.routePath{unicode-bidi:isolate}
.routeChoice{display:block;max-width:100%;text-align:left;margin-top:4px;border:var(--control-outline)}
.routeChoice[aria-pressed=true]{border-color:var(--accent);color:var(--accent)}
.preview{padding:7px 10px;border-left:3px solid var(--accent);background:#0b1019;border-radius:4px;margin:8px 0}
.preview code{display:block;overflow-wrap:anywhere;color:var(--bright);font:var(--body)/1.5 monospace}
.candidatePath{display:block;white-space:pre-wrap;overflow-wrap:anywhere;unicode-bidi:isolate;color:var(--bright);margin:4px 0}
.candidateEntry{display:grid;grid-template-columns:minmax(0,1fr);gap:var(--gap);padding:8px;margin-top:6px;min-width:0;overflow-wrap:anywhere}
.candidateEntry .candidatePath{margin:0;font-size:var(--secondary);user-select:text}
.candidateEntry small:empty{display:none}
.candidateEntry .measurement{color:var(--accent)}
.actionRow{display:flex;flex-wrap:wrap;gap:var(--gap);align-items:center}
.actionRow button{font-size:var(--secondary);padding:var(--compact);border-radius:var(--radius);max-width:100%;overflow-wrap:anywhere}
.candidateActions button{background:transparent;color:var(--accent);padding:3px 4px}
.upgradeDialog{width:min(100% - 24px,var(--panel-width,100%) - 24px,460px);max-height:min(90dvh,var(--panel-height,100dvh) - 24px);overflow:hidden;color:var(--text);background:var(--surface);border:var(--control-outline);border-radius:var(--card-radius);padding:0;overflow-wrap:anywhere}
.upgradeDialog[open]{display:flex;flex-direction:column}
.dialogHeader,.dialogFooter{flex:none;padding:10px 14px}
.dialogHeader{border-bottom:var(--outline)}
.dialogBody{min-height:0;overflow:auto;overscroll-behavior:contain;scrollbar-gutter:stable;padding:0 14px 10px}
.dialogBody :is(input,select,button){scroll-margin:6px}
.dialogFooter{display:grid;gap:var(--gap);border-top:var(--outline)}
.dialogFooter :is(small,[role=status]):empty{display:none}
.dialogWarning{color:var(--fill)}
.upgradeDialog::backdrop{background:#0009}
.upgradeDialog .item{align-items:flex-start}
.resumeDialog code{display:block;overflow-wrap:anywhere}
.resumeDialog .dialogFooter{max-height:38dvh;overflow:auto}
.upgradeDialog fieldset{min-width:0;margin:8px 0;border:var(--outline);border-radius:var(--radius)}
.upgradeDialog .routeGroup select{max-width:100%;width:100%;font:inherit;color:var(--text);background:var(--input);padding:var(--compact)}
.matchPick code,.bulkDialog code{display:block;overflow-wrap:anywhere}
.matchPick{padding:7px 0;border-bottom:var(--outline)}
.upgradeDialog .actionRow{justify-content:flex-end}
.upgradeDialog .primaryAction{font-size:var(--primary)}
.upgradeDialog .candidatePath{font-size:var(--secondary)}
.cleanupResult{white-space:pre-wrap;overflow-wrap:anywhere;unicode-bidi:isolate}
.completedUpgradeResults{margin:5px 0}
.folderOverride,.recheckQuality{margin:4px 0;padding:var(--compact);font-size:var(--secondary);color:var(--accent)}
.preview small:first-child{color:var(--accent);font-weight:600}
.metadata{margin:6px 0 0}
.metadata dl{display:grid;grid-template-columns:auto minmax(0,1fr);gap:6px 10px;align-items:baseline;margin:8px 0 0;font-size:var(--body)}
.metadata dt{font-size:var(--secondary);color:var(--secondary-text)}
.metadata dd{margin:0;overflow-wrap:anywhere;min-width:0}
.metadata button{font:var(--secondary) monospace;color:var(--accent);padding:4px 6px;border-radius:5px}
:focus-visible{outline:2px solid var(--focus);outline-offset:2px}
details>summary{display:block;list-style:none;cursor:pointer;color:var(--label);font-size:var(--body);
  font-weight:650;line-height:1.45;border-radius:var(--radius);overflow-wrap:anywhere;min-height:24px;padding-block:3px}
details>summary::before{content:"";display:inline-block;flex:none;vertical-align:0.12em;
  width:0.45em;height:0.45em;margin-inline:0.2em 0.65em;border:solid currentColor;border-width:2px 2px 0 0;transform:rotate(45deg)}
details[open]>summary::before{transform:rotate(135deg)}
details[open]>summary{color:var(--selection)}
details>summary:focus-visible{outline-offset:-2px}
#patternError{color:var(--fill)}
details{margin-top:10px}#pattern,#copyFallback{width:100%;background:var(--input);color:white;border:var(--outline);border-radius:var(--radius);padding:8px;margin:6px 0}
#copyFallback{resize:vertical;user-select:text}
#progressNotice{display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;padding:5px 7px;margin-bottom:5px;background:#172435;border:1px solid #9ab9df;border-radius:var(--radius)}
#progressText{flex:1 1 150px;color:#ffe5a8;overflow-wrap:anywhere}
#progressNotice button,#requestDownload{padding:var(--compact);font-size:var(--secondary);border:1px solid #9ab9df;color:#fff;background:#234970}
#reviewToolbar{border:var(--outline);border-radius:var(--card-radius);background:var(--card);padding:6px 7px}
#reviewToolbar .actionRow{margin:0}
#reviewToolbar > .actionRow:has(>:not([hidden])){margin-block-start:8px}
#reviewToolbar button{overflow-wrap:anywhere;font-size:var(--secondary);padding:var(--compact)}
#reviewMenus{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:var(--gap)}
#reviewFilterButton{text-align:left;color:var(--accent)}
#reviewFilters button[aria-pressed=true]{color:var(--accent)}
#reviewFilters button[aria-pressed=true]::before{content:"✓ "}
#reviewToolbar #reviewActionButton{font-size:var(--body);border:1px solid var(--action-edge);min-height:24px}
#reviewActionButton:focus{outline:2px solid var(--focus);outline-offset:2px}
#reviewActionButton[aria-expanded=true]{background:var(--selection);color:var(--input);border-color:var(--selection)}
.disclosureMark{display:inline-block;margin-inline-start:6px;width:6px;height:6px;border:solid currentColor;
  border-width:0 2px 2px 0;transform:translateY(-2px) rotate(45deg)}
[aria-expanded=true]>.disclosureMark{transform:translateY(1px) rotate(225deg)}
#reviewActions{width:min(310px,calc(100vw - 12px));padding:8px;max-height:55vh;scroll-padding:6px}
.actionGroup{background:var(--card);border:var(--outline);border-radius:var(--card-radius);
  display:grid;justify-items:start;gap:8px;padding:10px}
.actionGroup+.actionGroup{margin-block-start:8px}
.actionGroup>h2{margin:0;color:var(--accent);font-size:var(--heading);font-weight:700}
.actionGroup>.actionFeedback{padding:0;margin-block-start:-5px}
#reviewActions button.actionButton{font-size:var(--body)}
button.actionButton{min-width:24px;min-height:24px;
  border:1px solid var(--action-edge);background:var(--control);color:var(--bright);font-size:var(--body)}
[popover] .actionButton{width:fit-content;max-width:100%}
button.actionButton:disabled{background:var(--well);color:var(--muted)}
.actionButton[data-action-state="required"]:enabled{border-color:var(--action-warning)}
.actionCount{display:inline-block;min-width:1.75em;text-align:center;padding:0 4px;border-radius:10px;
  color:var(--text);background:var(--well);font-size:var(--secondary);font-variant-numeric:tabular-nums;vertical-align:baseline}
.actionFeedback .actionUnavailable{display:block;font-size:var(--secondary);font-weight:400;color:var(--muted)}
.actionFeedback .actionStatus{display:block;color:var(--muted);font-weight:700;letter-spacing:0;padding:0}
.actionFeedback[data-action-state="required"] .actionStatus,
.actionFeedback[data-action-state="destructive"] .actionStatus{color:var(--action-warning)}
.actionFeedback[data-action-state="running"] .actionStatus,
.actionFeedback[data-action-state="completed"] .actionStatus{color:var(--selection)}
#reviewSelection{gap:2px 8px}
#reviewSelection #showSelected{margin-left:auto;color:var(--accent);background:transparent;padding:3px 6px}
#reviewSelection #exceptionSummary{font-weight:650;color:#ffdf74}
#reviewSelection #count{font-weight:650}
#reviewSelection [role=status]{order:1;flex:1 0 100%}
#reviewToolbar .actionRow small{flex:1;min-width:0}
#bulkProgress:empty{display:none}
#reviewToolbar #bulkProgress,#upgradeStep{white-space:nowrap;text-overflow:ellipsis;overflow:hidden;font-variant-numeric:tabular-nums}
#progressText{flex:1 1 8em;min-width:0}
#progressNotice:not(:has(#progressAction:not([hidden]))) #progressText{white-space:nowrap;text-overflow:ellipsis;overflow:hidden}
#reviewSelection #count{white-space:nowrap;font-variant-numeric:tabular-nums}
#batchInfo{font-variant-numeric:tabular-nums}
#upgradeProgress{margin:8px 0}
#unverifiedNotice{display:flex;align-items:flex-start;gap:5px 8px;padding:5px 7px;margin-bottom:5px;border:1px solid #947343;background:#382d21;border-radius:var(--radius)}
#unverifiedDetails{flex:1;min-width:0;margin:0}
#unverifiedDetails summary,.unverifiedWarning>summary{color:#ffdf74;font-weight:650}
#unverifiedTickets{max-height:7em;overflow:auto;overscroll-behavior:contain}
#unverifiedTickets>details,.unverifiedWarning{margin-top:4px}
#dismissUnverified{flex:none;font-size:var(--secondary);padding:3px 6px}
#jobs .unverifiedWarning small{color:#ffe9c5;overflow-wrap:anywhere}
#jobs #entries .completedRecord{display:block;position:relative}
.completedRecord .queueTitle{padding-inline-end:88px;min-block-size:29px}
.queueMore{margin:0}
.queueMore>summary{position:absolute;inset:9px 9px auto auto;padding:5px 7px;
  background:var(--control);border:1px solid var(--action-edge)}
.queueMore .queueActions{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,142px),1fr));
  gap:var(--space);margin-top:var(--space);border-top:var(--outline);padding-top:var(--space)}
.queueMore .actionEntry{min-width:0}
.queueMore .actionEntry button{width:100%;min-height:30px;text-align:left}
.queueMore .actionFeedback{margin-top:3px}
#upgradeProgress .actionRow{margin-top:6px}
#upgradeProblems>div{max-height:12em;overflow:auto}
#attentionLinks{margin-block:5px}
#attentionLinks .actionRow{margin-block:0}
#attentionEntries article{margin-top:5px;padding:7px;background:var(--card);border-radius:var(--radius);overflow-wrap:anywhere}
.reviewIssue{color:var(--fill)}
#hls.reviewFiltered{display:none}
#events{white-space:pre-wrap;overflow-wrap:anywhere;font:var(--secondary)/1.5 monospace}
#saved,button[aria-pressed=true]{color:var(--accent)}
#jobs small{font-variant-numeric:tabular-nums}
button[aria-pressed=false]:enabled{background:transparent}
button[aria-pressed=true]:enabled{color:var(--selection)}
section.pinned{border-radius:0;box-shadow:0 0 18px #0004}
#version{font-size:var(--secondary);letter-spacing:0;color:var(--muted);margin-left:6px}
header{flex-wrap:wrap;gap:var(--gap)}
.grip{position:absolute;display:flex;align-items:center;justify-content:center;touch-action:none;user-select:none;z-index:1}
.grip::after{content:"";background:#7589a1;border-radius:4px}
.grip:hover::after,.grip:focus-visible::after,.grip.dragging::after{background:var(--accent)}
#resizeX{inset:0 auto 0 0;width:10px;cursor:ew-resize}
#resizeX::after{width:3px;height:50px}
#resizeX.end{right:0;left:auto}
#resizeY{inset:0 10px auto;height:10px;cursor:ns-resize}
#resizeY::after{width:50px;height:3px}
#preferences{flex:1 1 auto;min-height:80px;overflow:auto;scrollbar-gutter:stable;padding-right:4px;scroll-padding-block-start:3rem}
.fixedControls{flex:none;max-height:45%;overflow:auto;scrollbar-gutter:stable;padding-right:4px;margin-bottom:var(--gap)}
#settingsStatus>.line{justify-content:flex-start}
#online,#saved{display:inline;margin:0}
#fixSetting,#checkDestination{flex:none;font-size:var(--secondary);padding:3px 6px}
#settingsGroups>details,.candidateEntry{border:var(--outline);border-radius:var(--card-radius);background:var(--well)}
#settingsGroups>details>summary{padding:8px 10px;background:var(--well)}
#settingsGroups>details>summary small{padding-inline-start:17px;font-weight:400}
#settingsGroups>details[open]>summary{position:sticky;top:0;z-index:1;border-bottom:var(--outline);background:var(--raised)}
#settingsGroups>details[open]>summary small{display:none}
.settingsBody{padding:0 10px 9px}
.settingsBody label:not(.item){display:block;margin:9px 0 0}
.settingsNumbers{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:var(--space);align-items:end}
.settingsBody .advanced{background:var(--card);border:var(--outline);border-radius:var(--radius);padding:6px 8px}
.settingsBody .settingError{color:var(--fill)}

#preferences .settingsBody :is(select,input[type=number],input[type=text]){display:block;width:100%;margin:4px 0 0}
#preferences .settingsBody label:not(.item){color:var(--label)}
#preferences .settingsBody .item{align-items:flex-start}
#preferences .settingsBody .item input{margin-top:2px}
#preferences .settingsBody :is(label,.settingsNumbers)+small{margin-block:3px 7px}
#preferences .settingsBody button{max-width:100%;overflow-wrap:anywhere}
#settingsGroups>details:first-child{margin-top:0}
#filenameSettings>details{border-top:var(--outline);padding-top:7px}
#clearPartials,#clearDebug{margin:4px 0;padding:var(--compact)}
#preferences :is(input,button,select,summary){scroll-margin:8px 6px}
#jobs #entries .queueRecord{border:var(--outline);border-radius:var(--card-radius);background:var(--card);margin:0 0 7px;padding:9px}
.transferDetails{margin-top:4px;min-width:0;overflow-wrap:anywhere}
.transferDetails>summary{font-size:var(--secondary)}
.transferDetails>:not(summary){margin:5px 0 0 12px}
.transferMeasurements:empty{display:none}

#historyControls>summary small{display:inline;margin-left:6px}

header .item{gap:var(--gap);margin:0;color:#d3deef}
#tagline{font-style:italic;color:var(--accent)}
#subtitle{display:flex;align-items:center;gap:var(--gap);justify-content:space-between}
#movePanel{cursor:move;touch-action:none;user-select:none}
#positionMenu,#dismiss,#movePanel{font-size:var(--secondary);padding:5px 7px;white-space:nowrap}
#dismiss{color:var(--accent)}
#debugActive{color:var(--fill);font-size:var(--secondary)}
#debugStatus{margin:6px 0}
#online{margin:0}
nav{display:flex;align-items:stretch;gap:2px;background:#0c111b;padding:4px;border-radius:12px;margin:12px 0}
nav button{flex:1;padding:8px 5px;font-size:var(--secondary);min-width:0}
nav button[aria-pressed=true]{background:#283948}
#statusBar{height:36px;flex:none;display:flex;align-items:center;gap:var(--gap);
  border-top:var(--outline);padding-block-start:var(--gap)}
#statusBar button{min-height:29px;border:1px solid var(--action-edge);padding:3px 7px}
#statusButton{flex:1;min-width:0;display:flex;align-items:center;gap:6px;text-align:left}
#statusIcon{flex:none;width:16px;text-align:center;font-size:var(--primary)}
#statusBar[data-status-tone=error] #statusIcon{color:var(--error)}
#statusBar[data-status-tone=pending] #statusIcon{color:var(--pending)}
#statusBar[data-status-tone=active] #statusIcon{color:var(--measure)}
#statusBar[data-status-tone=success] #statusIcon{color:var(--success)}
#statusMessage{flex:1;min-width:0;font-size:var(--secondary);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;
  font-variant-numeric:tabular-nums}
#statusAnnounce{position:absolute;width:1px;height:1px;overflow:hidden;clip-path:inset(50%);white-space:nowrap}
#listButton{flex:none;white-space:nowrap;font-size:var(--secondary)}
.statusPopover{width:min(360px,calc(var(--panel-width) - 26px));max-width:calc(100vw - 8px);
  overflow:auto;overscroll-behavior:contain;padding:var(--space);scrollbar-gutter:stable}
.statusPopover h2{font-size:var(--heading);margin:0;color:var(--accent)}
.statusPopover button{width:auto;min-height:26px;background:var(--control);border:1px solid var(--action-edge);
  margin-top:var(--gap)}
.statusPopover small{padding:0}
.statusPopover .statusGroup{border-top:var(--outline);padding-block:var(--space);margin-top:var(--gap)}
.statusPopover .statusGroup:first-of-type:empty{display:none}
.statusPopover .statusGroup>small+small{margin-top:var(--gap)}
#statusErrors>div+div,#providerHolds>div+div,#queueMaintenance button:not(:first-child){margin-top:var(--space)}
#providerHolds small{font-variant-numeric:tabular-nums}
#unverifiedNotice button{margin-top:var(--gap)}
#savedReviewActions{margin-bottom:var(--space)}
#savedReviewMessage{flex:1 0 100%;color:var(--pending)}
#savedReviewActions button{flex:auto}
#savedReviewActions #mergeSavedReview{color:var(--accent)}
#savedReviewActions #cancelSavedReview{flex:none;margin-left:auto}
#permission{border:1px solid #42536b;border-radius:var(--card-radius);padding:10px}
#permission input{margin-top:2px}
.saved .prior{color:var(--fill);font-weight:600}
.prior button,.removeFromReview{margin-left:10px;font-size:var(--secondary);padding:3px 7px}
.preview{margin:7px 0 4px 25px;padding:var(--compact)}
.preview summary{display:flex;align-items:baseline;gap:var(--gap) var(--space);font-size:var(--secondary)}
.preview summary::before{margin-inline-end:0}
.preview:not([open]) code{white-space:nowrap;overflow:hidden;text-overflow:ellipsis;min-width:0}
.preview[open] summary{flex-wrap:wrap}
.preview[open] code{width:100%}
.preview code{font-size:var(--secondary)}
.metadata{margin-left:25px}.metadata summary{font-size:var(--secondary)}
.videoCard{margin:8px 0;padding:10px;border:var(--outline);border-radius:var(--card-radius);background:#181f2b;min-width:0}
#results .videoCard .item{align-items:start;border:0;padding:0;font-weight:650}
.videoCard .item input{margin-top:2px}
.videoCard .videoActions{display:flex;align-items:center;gap:10px;margin:7px 0 0 25px;min-width:0}
.videoControls{display:flex;align-items:center;flex-wrap:wrap;gap:4px 10px;min-width:0}
.videoCard .quality,.videoCard .loadDetails,.videoCard .viewVideo{margin:0}
.viewVideo,.viewTabs a{color:var(--accent);font:650 var(--secondary)/1.45 system-ui;text-underline-offset:2px}
.sourceControls{display:flex;align-items:flex-start;flex-direction:column;min-width:0}
.sourceControls :is(.sourceOpen,.viewTabs a),.viewTabs button,#rowMenu button{
  min-width:24px;min-height:24px;max-width:100%;overflow-wrap:anywhere}
.sourceControls :is(.sourceOpen,.viewTabs a){display:inline-flex;align-items:center}
.sourceControls .sourceOpen{margin:0;padding:3px 0}
.sourceControls small{font-weight:400}
.videoThumbnail{flex:none;display:block;padding:0;background:transparent;border-radius:5px;overflow:hidden;width:clamp(64px,calc(23.5cqw - 8px),120px)}
.videoThumbnail img{display:block;width:100%;height:auto}
.viewTabs{display:flex;align-items:center;flex-wrap:wrap;gap:var(--gap);padding:6px 0}
.viewTabs button{font-size:var(--secondary);padding:4px 8px}
.videoCard .videoStatus{margin:6px 0 0 25px}
.videoCard .videoStatus span,.videoCard .prior{display:block}
.videoCard .prior{margin-top:4px}
.videoCard .metadata,.videoCard .preview,.videoCard .videoDiagnostics{margin:6px 0 0;min-width:0;overflow-wrap:anywhere}
.videoCard .metadata,.videoCard .preview{border:var(--outline);border-radius:var(--radius);padding:var(--compact);background:#0f1621}
.videoCard .preview summary{flex-wrap:wrap}
.videoCard .preview summary code{font-weight:400}
.videoCard .routePath{margin-top:5px}
.videoCard .videoDiagnostics dl{margin-top:5px}
section{display:flex;flex-direction:column}
section>*{flex:none}
#reviewPanel,#reviewContent,#queue,#queueContent{display:flex;flex-direction:column;flex:1 1 0;min-height:0}
#reviewPanel,#queue{overflow:hidden}
/* Keep the list's minimum height visible when upper controls need more room. */
#reviewControls,#queueControls{flex:0 1 auto;min-height:0;overflow:auto;overscroll-behavior:contain}
#reviewControls:has(.fixedControls:not([hidden])){scroll-padding-block:var(--gap)}
#completedTools{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr);gap:var(--gap);margin-bottom:7px}
#completedTools>*{font-size:var(--secondary);padding:5px 3px;min-height:30px;overflow-wrap:anywhere}
#completedFilter{color:var(--selection);font-weight:650}
#completedTools>select:not(:has(~ button:not([hidden]))){grid-column:1/-1}
#jobContent{display:flow-root;flex:none;min-width:0}
#openFolderHelp:not([hidden]),#openFolderPath:not([hidden]){max-height:15%;overflow:auto}
#reviewContent #videoList,#queueContent #jobs{flex:1 1 0;min-height:75px}
#videoContent>.line:first-of-type{margin-top:6px}
:is(#folder,#temporaryFolder){width:100%;background:var(--input);color:white;border:var(--outline);border-radius:var(--radius);padding:8px;margin:6px 0}
:is(#folder,#temporaryFolder)[aria-invalid=true]{border-color:var(--danger)}
#limitLabel{font-size:var(--body);margin:5px 0;display:flex;align-items:center;justify-content:space-between;gap:var(--gap);flex-wrap:wrap}
#sourceList{width:100%;min-width:0;overflow:hidden;text-overflow:ellipsis}
#sourceAddress{width:100%}
#report{white-space:pre-line}
#pause[aria-pressed=true]{color:var(--fill);background:var(--control)}
#pause[aria-pressed=false]{background:var(--control)}
#save,#viewQueued{min-height:40px}
#viewQueued{display:flex;flex:1;gap:4px 10px;align-items:center;justify-content:space-between;flex-wrap:wrap;text-align:left;font-size:var(--body)}
#viewQueued>span:last-child{color:var(--accent)}
#events{margin-block:var(--gap) 0}
.buttons,.line{flex-wrap:wrap}
#online,#saved{font-size:var(--secondary)}
section{padding:12px}
/* Keep navigation fixed when the Settings command replaces Show details. */
#subtitle{min-height:28px;margin-top:3px}
#tagline{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
#sizing,#expandSettings{flex:none;color:var(--selection);font-size:var(--secondary);padding:4px 7px;white-space:nowrap}
nav{margin:9px 0;flex-wrap:wrap}
nav button{flex:1 0 auto;padding-inline:4px}
.toolbar{gap:var(--gap);margin:4px 0 7px}
.toolbar:has(#reviewAllVideos:not([hidden])){flex-wrap:wrap}
.toolbar button{flex:1 0 auto;padding-inline:6px;min-height:30px}
#jumpRecent,#batchSize,#helperState,#panelState,.elapsed{color:var(--accent)}
#pendingLine{margin:0 0 7px;border:var(--outline);border-radius:var(--card-radius);padding:8px}
#pendingLine .toolbar{margin-block:6px}
#pendingItems{width:100%;max-height:110px;overflow:auto;overscroll-behavior:contain}
#pendingItems>div{padding:5px 0;border-bottom:1px solid var(--control);overflow-wrap:anywhere}
#dismissActions{width:min(300px,94vw);max-height:60vh}
#warning,#compareNote,.match,.exclusion,#exitPolicy{color:var(--fill)}
#openFolderPath{margin-bottom:7px}
#warning,#compareNote{margin:4px 0}
#batchInfo{display:grid;grid-template-columns:auto minmax(0,1fr);gap:3px 9px;align-items:center}
#saveHelp,#batchInfo:has(#batchSize[hidden]) #destination{grid-column:1/-1}
#batchSize{white-space:nowrap}
#batchInfo:not(:has(>:not([hidden]))){display:none}
/* Scroll expanded controls inside the lower bar so the list retains its own viewport. */
.panelFooter{display:grid;align-content:start;gap:var(--gap);flex:none;
  border-top:var(--outline);padding:var(--gap) 5px 0 0;max-height:min(220px,calc(var(--panel-height)*.28));
  overflow:auto;overscroll-behavior:contain;scrollbar-gutter:stable}
.panelFooter>:is(details,.line,.buttons){margin:0}
#reviewFooter:not(:has(#save:not([hidden]),#requestDownload:not([hidden]),#viewQueued:not([hidden]),#reviewSelection:not([hidden]))){display:none}
section.short{padding:8px}
section.short #tagline{display:none}
section.short nav{margin-block:5px}
section.short #reviewToolbar{padding:4px 6px}
section.short #reviewToolbar>.actionRow:has(>:not([hidden])){margin-block-start:5px}
section.short #videoContent>#detection{margin-top:4px}
section.short #reviewControls>.toolbar button{min-height:26px;padding-block:3px}
section.short :is(#reviewContent #videoList,#queueContent #jobs){min-height:64px}
section.short #settingsGroups>details:not(:first-child){margin-top:5px}
section.short #settingsGroups>details>summary{padding-block:5px}
#destination{grid-column:2;text-align:end;white-space:nowrap;text-overflow:ellipsis;overflow:hidden}
#batchInfo small{min-width:0}
#comparePath{width:100%;background:var(--input);color:inherit;border:var(--control-outline);padding:8px;border-radius:var(--radius)}
#comparisonList .item{font-size:var(--secondary);margin:8px 0}
#comparisonList>div{border-top:1px solid #374150;padding:4px 0}
#comparisonAdd{margin:12px 0}
#comparisonList{margin-top:12px}
#comparisonList span{min-width:0;overflow-wrap:anywhere;flex:1}
#entries .item.waitingRow{display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:3px 6px}
#entries .item.failedRow,#entries .item.transferRow{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:3px 6px}
.transferRow .queueActions{flex-direction:row}
.queueRecord>.full{grid-column:1/-1}
#jobs .figures{display:flex;justify-content:space-between;gap:4px;min-width:0;
  font-variant-numeric:tabular-nums;white-space:nowrap}
#jobs .figures>span{min-width:0;overflow:hidden;text-overflow:ellipsis}
#entries .transferRow .transfer{margin:4px 0}
#save,#batchSize,#jobs .elapsed{--accent:var(--download-accent)}
#jobs .elapsed{color:var(--download-accent)}
.transferRow .transferDetails>summary{color:var(--secondary-text)}
.transferRow .transferDetails>summary>span:last-child{color:var(--accent);font-weight:650}
/* A semantic value keeps its role even inside a card, a dialog or the launcher. */
.videoCard>.item>span,.queueRecord .queueTitle,.upgradeDialog :is(legend,code,strong),
#streamName,.bulkVideo>span,.matchPick>span,#unverifiedTickets summary{color:var(--bright)}
.quality select:enabled,#hls select:enabled,.candidateEntry .measurement,.upgradeCopies>span,#reopenSaved{color:var(--measure)}
[data-tone="title"]{color:var(--bright)!important}
[data-tone="measure"]{color:var(--measure)!important}
[data-tone="success"]{color:var(--success)!important}
[data-tone="pending"]{color:var(--pending)!important}
[data-tone="unavailable"]{color:var(--muted)!important}
[data-tone="error"]{color:var(--error)!important}
:is([data-tone="success"],[data-tone="pending"],[data-tone="error"]),
.settingError,#patternError,.dialogWarning,.reviewIssue,#spaceError{font-weight:650}
.actionButton[data-action-state="destructive"]:enabled,
:is(#rowMenu .remove,#entries [data-queue-focus="removeAttempt"],#clear[data-queue],#cancelQueue,#clearPartials,#clearDebug,#forget,#clearPending,.permanent):enabled{
  color:var(--error);border:1px solid var(--danger)}
.actionFeedback[data-action-state="destructive"] .actionStatus,
.manualCopy:has(:enabled),.bulkRemove,.removalChoice,.dialogWarning,#patternAction{color:var(--error)}
.actionFeedback[data-action-state="completed"] .actionStatus{color:var(--success)}
.dialogWarning:not(:empty),.settingError:not(:empty),#patternError:not(:empty),#spaceError:not(:empty),
[data-tone="error"]:not(:empty){border-inline-start:2px solid var(--danger);padding-inline-start:5px}
[data-tone="error"]:not(:empty)::before,.settingError:not(:empty)::before,.dialogWarning:not(:empty)::before,
#patternError:not(:empty)::before,#spaceError:not(:empty)::before{content:"⚠ ";color:var(--danger)}
[data-tone="symbol"]{color:var(--danger)}
.manualCopy:has(:disabled){color:var(--muted)}
#unverifiedDetails>summary,.unverifiedWarning>summary,#reviewSelection #exceptionSummary,
.saved .prior,.match,.reviewIssue,#exitPolicy,#pendingSummary{color:var(--pending)}
#pendingSummary,.match{font-weight:650}
#unverifiedNotice{border-color:#c39d62}
@container (max-width:390px){
  #completedTools #openFolder{grid-column:1/-1}
  #completedTools:not(:has(#reviewUnverified:not([hidden]),#finishUpgrades:not([hidden]))){
    grid-template-columns:minmax(0,1fr) auto
  }
}
@container (max-width:415px){
  nav span{display:none}
  .row{grid-template-columns:1fr 1fr}
  #jobs #entries .item:is(.recent,[aria-current=true]){padding-inline:5px}
  #entries .hold,#entries .queueActions button{padding-inline:6px}
}
@container (max-width:355px){
  header .item{margin-left:auto;gap:3px}
  header strong{display:grid;grid-template-columns:auto 1fr;line-height:1.15}
  #artShortcut{grid-row:1/3}
  #version{grid-column:2;line-height:1.1;margin-left:0}
  #artShortcut{margin-right:3px}
  #brandIcon{width:21px;height:21px}
  #positionMenu,#dismiss,#movePanel{font-size:var(--secondary);padding-inline:4px}
}
@container (max-width:300px){
  #brandIcon{width:19px;height:19px}
}
@container (max-width:290px){
  nav button{padding-inline:2px}
  nav{display:grid;grid-template-columns:1fr 1fr}
  #entries .item.transferRow{grid-template-columns:minmax(0,1fr)}
}
</style>
<style id="artColors"></style>
<button id="toggle"><canvas id="launcherIcon" width="48" height="48"></canvas>TubePocket<span id="badge" hidden></span></button>
<section hidden aria-label="TubePocket">
<header><strong><button id="artShortcut" title="Artwork and poster" aria-label="Artwork and poster"><canvas id="brandIcon" width="48" height="48" hidden></canvas></button>TubePocket<small id="version" style="display:inline">v__VERSION__</small></strong>
<div class="item">
<input id="dock" type="hidden" value="float">
<button id="movePanel" title="Drag or use arrow keys to move the floating panel" hidden>Move</button>
<button id="positionMenu" popovertarget="positionMenuActions" title="Change panel position">Floating ▾</button>
<button id="dismiss" popovertarget="dismissActions">Panel ▾</button></div></header>
<div id="positionMenuActions" popover role="group" aria-label="Panel position">
<button data-dock="left">Pin left</button><button data-dock="float">Float</button><button data-dock="right">Pin right</button>
</div>
<div id="subtitle"><small id="tagline">Video downloads, simplified.</small>
<input id="wide" type="checkbox" hidden><button id="sizing">Show details</button><button id="expandSettings" hidden>Expand all settings</button></div>
<div id="dismissActions" popover role="group" aria-label="Panel visibility">
<small id="panelState" role="status"></small>
<small>Hiding the panel doesn’t stop downloads. Pause them in Queue.</small>
<small id="exitPolicy"></small>
<button id="close">Minimize to launcher</button>
<button id="dismissHere">Close on this page</button>
<button id="dismissEverywhere">Close everywhere</button>
<button id="dismissDomain" hidden></button>
<small id="panelHelp">Close removes the launcher and stops scanning here. Reopen from Tampermonkey → Open TubePocket.</small>
<button id="exitSettings">Firefox exit settings</button></div>
<button id="debugActive" hidden>Logging this page · Stop</button>
<nav aria-label="TubePocket panels">
<button id="videos">Videos</button><button id="work">Queue</button><button id="done">Completed</button><button id="settings">Settings</button>
</nav>
<div id="savedReviewActions" class="actionRow" hidden>
<small id="savedReviewMessage" role="status"></small>
<button id="mergeSavedReview" hidden>Merge into review</button><button id="replaceSavedReview" hidden>Replace review</button>
<button id="cancelSavedReview">Cancel</button></div>
<div id="upgradeProgress" hidden>
<small id="upgradeStep" role="status"></small>
<div class="actionRow"><button id="skipUpgrade" hidden>Skip video</button><button id="stopUpgrades">Stop queueing</button></div>
</div>
<div id="firstPermission"></div>
<label class="item" id="permission"><input type="checkbox" id="rights" disabled><span>I have permission for automated access and saving the files I choose.<small>Remember on this helper. Reset under Settings → Connection &amp; permissions.</small></span></label>
<div id="reviewPanel">
<div id="reviewContent"><div id="reviewControls">
<div class="line toolbar"><button id="pasteGroup" title="In Firefox, right-click a tab group and copy its links">Paste links</button><button id="collect" aria-describedby="collectHelp">Collect tabs</button><button id="backToPage" hidden>Back to page</button><button id="refreshTabs" hidden>Refresh</button><button id="redetect" title="Check the page and recent playback for stream addresses without fetching media">Redetect</button><button id="scan" hidden>Review again</button><button id="reviewAllVideos" hidden>Review all videos</button></div>
<small id="collectHelp" hidden></small>
<div id="savedReviewDraft" class="fixedControls" hidden>
<small id="reviewDraftStatus" role="status"></small>
<div class="line toolbar"><button id="resumeReviewDraft">Resume review</button><button id="discardReviewDraft">Discard review</button></div>
</div>
<button id="resumeUpgrades" hidden>Review remaining upgrades</button>
<button id="refreshDraftSources" hidden>Recheck selected source qualities</button>
<div id="stoppedReview" class="fixedControls" hidden>
<strong>Review stopped</strong>
<small id="reviewRemaining" role="status"></small>
<div class="line toolbar"><button id="resumeReview">Resume review</button><button id="startOver">Start over</button></div>
</div>
<div id="progressNotice" hidden>
<small id="progressText" role="status"></small>
<button id="progressAction" hidden></button><button id="cancelRequest" hidden>Cancel</button></div>
<div id="reviewToolbar" class="fixedControls" role="group" aria-label="Review controls">
<div id="reviewMenus">
<button id="reviewFilterButton" popovertarget="reviewFilters" disabled>All (0) ▾</button>
<button id="reviewActionButton" popovertarget="reviewActions" aria-expanded="false" aria-controls="reviewActions">Actions<span class="disclosureMark" aria-hidden="true"></span></button></div>
<div id="reviewFilters" popover role="group" aria-label="Filter videos">
<button id="filterAll" aria-pressed="true">All</button><button id="filterUpgrades" aria-pressed="false">Upgrades</button>
<button id="filterCurrent" aria-pressed="false">Up to date</button><button id="filterExceptions" aria-pressed="false">Needs attention</button>
<button id="filterSelected" aria-pressed="false">Selected</button></div>
<div id="reviewActions" popover role="group" aria-label="Review actions">
<div class="actionGroup" role="group" aria-labelledby="actionGroup-quality"><h2 id="actionGroup-quality">Quality &amp; duplicates</h2>
<button id="checkDuplicates" aria-describedby="checkDuplicatesHelp">Check duplicate qualities</button><small id="checkDuplicatesHelp" hidden></small>
<button id="reviewMatches" aria-describedby="reviewMatchesHelp">Review filename matches</button><small id="reviewMatchesHelp" hidden></small>
<button id="bulkUpgrade" aria-describedby="bulkUpgradeHelp">Review upgrades</button><small id="bulkUpgradeHelp" hidden></small>
</div>
<div class="actionGroup" role="group" aria-labelledby="actionGroup-selection"><h2 id="actionGroup-selection">Selection</h2>
<button id="skipMatches" aria-describedby="skipMatchesHelp">Uncheck matches</button><small id="skipMatchesHelp" hidden></small>
</div>
<div class="actionGroup" role="group" aria-labelledby="actionGroup-dismiss"><h2 id="actionGroup-dismiss">Dismiss</h2>
<button id="dismissCurrent" aria-describedby="dismissCurrentHelp">Up-to-date</button><small id="dismissCurrentHelp" hidden></small>
<button id="dismissLow" aria-describedby="dismissLowHelp">Below configured minimum</button><small id="dismissLowHelp" hidden></small>
<button id="dismissQueued" aria-describedby="dismissQueuedHelp">Already queued</button><small id="dismissQueuedHelp" hidden></small>
<button id="dismissUnavailable" aria-describedby="dismissUnavailableHelp">Unavailable</button><small id="dismissUnavailableHelp" hidden></small>
</div>
<div class="actionGroup" role="group" aria-labelledby="actionGroup-editing"><h2 id="actionGroup-editing">Editing</h2>
<button id="editReviewTags" aria-describedby="editReviewTagsHelp">Edit review tags</button><small id="editReviewTagsHelp" hidden></small>
<button id="editFilename" aria-describedby="editFilenameHelp">Filename pattern</button><small id="editFilenameHelp" hidden></small>
<button id="resolveConflicts" aria-describedby="resolveConflictsHelp">Resolve destination conflicts</button><small id="resolveConflictsHelp" hidden></small>
</div>
</div>
<div class="actionRow"><small id="bulkProgress" role="status"></small>
<button id="cancelDuplicateChecks" hidden>Cancel checks</button></div>
<details id="upgradeProblems" hidden><summary></summary><div></div></details>
<details id="bulkProblems" hidden><summary>File check issues</summary><div></div></details>
<div class="actionRow"><small id="dismissalStatus" role="status" hidden></small>
<button id="undoDismissal" hidden>Undo</button><button id="undoMatches" hidden>Undo uncheck</button></div>
<div id="reviewDefaults" role="group" aria-label="Review settings" data-temporary-fold>
<details id="reviewTags" name="reviewEditor" hidden><summary>Edit review tags</summary>
<small id="tagScope"></small>
<div id="reviewTagForm"></div>
</details>
<details id="options" name="reviewEditor"><summary>Filename pattern</summary>
<label><input type="text" aria-label="Filename pattern" aria-describedby="patternHelp patternError patternAction"
  id="pattern" value="{title}" autocomplete="off" spellcheck="false"></label>
<div class="line">
<select id="patternFields" aria-label="Insert field"><option value="">Insert field</option></select>
<button type="button" id="makeOptional">Make optional</button>
</div>
<small id="patternError" role="status" hidden></small>
<small id="patternAction" role="status" hidden></small>
<small id="patternHelp">Select a field and its surrounding punctuation, then choose Make optional. Use {author||uploader||site} for the first available field.</small>
<small id="patternPreview" hidden>Preview <code></code></small>
<label id="limitLabel">Filename length<select id="nameLimit">
<option value="0">Filesystem maximum</option><option value="220">220 bytes</option>
<option value="128">128 bytes</option><option value="64">64 bytes</option></select></label>
<small>The final resolution or collision number can change the saved name.</small>
</details>
</div>
</div>
</div>
<div id="videoList"><div id="videoContent">
<small id="player" hidden></small>
<details id="detection"><summary>Detection details</summary><small id="report"></small>
<small>Playback options can come from menus or streams. A link may be separate from the player.</small></details>
<small id="tabHelp" hidden>Choose Open TubePocket from Tampermonkey in each tab you want to collect.</small>
<div id="pick" class="line" hidden><label class="item"><input id="all" type="checkbox"><span id="allLabel">Select visible</span></label></div>
<small id="compareNote" role="status" hidden></small>
<small id="emptyFilter" role="status" hidden>No videos in this view.</small>
<div id="attentionLinks" hidden>
<div class="actionRow"><button id="copyUrls">Copy URLs</button></div>
<small>These links may contain private information. Copy them before leaving this review.</small>
<textarea id="copyFallback" aria-label="URLs to copy" rows="3" readonly wrap="off" autocomplete="off" spellcheck="false" hidden></textarea>
<small id="copyStatus" role="status"></small></div>
<div id="cleanup" hidden><button id="prune">Close ineligible</button><small id="unreachable"></small></div>
<article id="hls" class="videoCard" hidden>
<small id="hlsPrior" hidden></small>
<label id="streamPick" class="item"><input type="checkbox" id="selectHls" autocomplete="off" disabled><span><span id="streamName"></span><small id="hlsInfo" role="status"></small></span></label>
<div id="hlsView"></div>
<div class="line"><select id="hlsSource" aria-label="Stream quality and host"></select><button id="reviewHls">Check stream</button></div>
<div id="hlsVariants" class="line" hidden><select id="hlsVariant" aria-label="HLS quality and audio"></select>
<button id="checkHls">Check quality</button></div>
<button id="pickPlayback" hidden>Select playback source</button>
<label id="originControl" class="item" hidden><input type="checkbox" id="shareOrigin" autocomplete="off"><span id="originLabel"></span></label>
<small id="originNote" hidden></small>
<button id="hlsSettings" hidden>Open Settings</button>
<button id="hlsDismiss" aria-describedby="hlsInfo" hidden>Dismiss</button>
<div id="hlsDetails"></div><div id="hlsSavedChoices" hidden></div>
</article>
<div id="attentionEntries" hidden></div>
<div id="results" aria-label="Video choices"></div>
</div><div id="videoArt" class="panelArt" aria-hidden="true"></div></div>
</div>
<div id="reviewFooter" class="panelFooter">
<div id="reviewSelection" class="actionRow" hidden>
<small id="count" aria-live="polite"></small><small id="exceptionSummary" role="status" hidden></small>
<button id="showSelected">Show selected</button></div>
<div id="batchInfo"><small id="saveHelp" role="status" hidden></small>
<small id="batchSize" hidden></small><small id="destination" hidden></small></div>
<div class="buttons">
<button id="requestDownload" hidden>Request download</button>
<button id="save" aria-describedby="count exceptionSummary saveHelp" disabled>Download selected</button>
<button id="viewQueued" hidden><span><span id="queuedLabel"></span><small id="queuedSize" hidden></small></span><span>View in Queue</span></button>
</div>
</div>
</div>
<div id="preferences" hidden>
<div id="settingsGroups">
<details id="connection" open>
<summary>Connection &amp; permissions</summary>
<div class="settingsBody">
<div id="settingsPermission"></div>
<small id="helperState"></small>
<small id="location"></small>
<small id="upgradeSupport" hidden>Update the helper and paired userscript for quality checks and upgrades. Upgrades require FFmpeg.</small>
</div></details>
<details id="settingsDownloads"><summary>Video quality &amp; review<small id="settingsDownloadsSummary"></small></summary>
<div class="settingsBody">
<label class="item"><input id="autoHls" type="checkbox"><span>Check the best quality automatically<small>Compare direct files and streams. A visible player may start muted to find a source. Downloads wait for your click.</small></span></label>
<small id="hlsUpgrade" hidden>Update the helper after the queue drains to enable automatic checks and site-name retry.</small>
<label>Minimum video quality (p)<input id="minimum" type="number" min="1" max="8640" value="720" required></label>
<label class="item"><input id="qualityPicker" type="checkbox"><span>Choose quality per video<small>Show file versions for pages with separate links. Automatic reviews always offer the available resolutions.</small></span></label>
<label class="item"><input id="skipSavedPlaylistVideos" type="checkbox" checked disabled><span>Skip previously downloaded playlist videos<small>Uses completed history. Choose Review all videos to check for higher qualities or recheck videos whose saved files you removed.</small></span></label>
<label>Playable unverified files<select id="unverifiedMode" disabled aria-describedby="unverifiedModeHelp">
<option value="off">Do not keep</option>
<option value="separate">Save separately</option>
<option value="completed">Save normally with a warning</option>
</select></label>
<small id="unverifiedModeHelp">Save separately uses the TubePocket Unverified folder. Save normally marks each file in Completed. Both keep originals.</small>
<details class="advanced" id="advancedQuality"><summary>Advanced</summary>
<label>Maximum videos per review<input id="maxReview" type="number" min="1" max="9007199254740991" required></label>
<label>Same-site lookup delay (seconds)<input id="reviewDelayMs" type="number" min="0.25" max="30" step="0.001" required disabled aria-describedby="reviewDelayHelp"></label>
<small id="reviewDelayHelp">Minimum time between page lookups on the same site, including across tabs. The helper adds a random delay of up to 10% (at most 0.25 seconds).</small>
</details>
</div></details>
<details id="settingsFolders"><summary>Folders &amp; filenames<small id="settingsFoldersSummary"></small></summary>
<div class="settingsBody">
<label>Download folder<input type="text" id="folder" placeholder="Follow Firefox" maxlength="4096" autocomplete="off" spellcheck="false" aria-describedby="folderHelp"></label>
<small id="folderHelp">Use a writable path or clear the field to follow Firefox. Queued items keep their folder.</small>
<label>Temporary processing folder<input type="text" id="temporaryFolder" maxlength="4096" placeholder="Use helper default" autocomplete="off" spellcheck="false" aria-describedby="temporaryHelp temporaryStatus"></label>
<small id="temporaryHelp">Leave blank to use the helper’s TMPDIR or /var/tmp. Partial downloads keep their current folder.</small>
<small id="temporaryStatus" role="status"></small>
<div id="filenameSettings"></div>
<details id="tagRoutes" hidden><summary>Route downloads by tag</summary>
<small>Match an exact tag, including case. Use a subfolder of the download folder or an absolute path. Choose between matches on each video.</small>
<div id="routeList"></div>
<div class="routeFields">
<label>Tag<input id="routeTag" type="text" placeholder="travel" autocomplete="off" spellcheck="false"></label>
<label>Folder<input id="routeFolder" type="text" placeholder="Trips or /archive/Trips" autocomplete="off" spellcheck="false" aria-describedby="routeFolderPreview"></label>
<small id="routeFolderPreview" class="routePath" role="status" hidden></small>
<button id="addRoute">Add route</button>
</div>
</details>
</div></details>
<details id="settingsDuplicates"><summary>Duplicates &amp; upgrades<small id="settingsDuplicatesSummary"></small></summary>
<div class="settingsBody">
<div id="comparisonAdd">
<label>Comparison folder<input id="comparePath" type="text" placeholder="~/Videos/Archive" autocomplete="off" spellcheck="false" aria-describedby="comparisonHelp"></label>
<small id="comparisonHelp">Include subfolders for nested libraries. Check metadata to find renamed videos using matching TubePocket JSON files.</small>
<div class="line"><button id="addFolder" aria-describedby="comparisonActionHelp" disabled>+ Add folder</button><button id="refreshFolders" aria-describedby="comparisonActionHelp" disabled>Refresh</button></div>
<small id="comparisonActionHelp" role="status" hidden></small>
</div>
<div id="comparisonList"></div>
<small id="folderState" role="status"></small>
<label class="item"><input type="checkbox" id="removeOlderCopies" disabled><span>Remove older copies after a verified upgrade<small>Confirm each upgrade and choose which copies to remove. Ordinary downloads keep existing files.</small></span></label>
<details class="advanced" id="advancedDuplicates"><summary>Advanced</summary>
<label>File review lifetime (minutes)<input id="fileReviewMinutes" type="number" min="10" max="1440" value="120" required disabled aria-describedby="fileReviewHelp"></label>
<small id="fileReviewHelp">Expired checks stay visible. Recheck the files before approving an upgrade.</small>
<div id="scanBounds" hidden>
<div class="settingsNumbers">
<label>Maximum scan depth<input id="scanDepth" type="number" required disabled></label>
<label>Maximum entries per folder scan<input id="scanEntries" type="number" required disabled></label>
</div>
<small>Each comparison folder has its own limits. The root is depth 0. Skipped entries count toward the entry limit.</small>
</div></details>
</div></details>
<details id="settingsTags"><summary>Tags &amp; metadata<small id="settingsTagsSummary"></small></summary>
<div class="settingsBody">
<label class="item"><input type="checkbox" id="metadata" aria-describedby="metadataHelp" checked><span>Save metadata in a separate JSON file<small id="metadataHelp">Example.mp4 gets a corresponding Example.json. This applies independently of embedded metadata.</small></span></label>
<label>Embedded metadata<select id="embeddingMode" aria-describedby="embeddingHelp"><option value="detailed">Detailed metadata</option><option value="keywords">Keywords only</option><option value="off">Off</option></select></label>
<small id="embeddingHelp">Writes without re-encoding. Embedded tags are visible to anyone who receives the file.</small>
<label class="item"><input type="checkbox" id="exportSource">Include source page URLs in saved JSON and detailed embedded metadata</label>
</div></details>
<details id="settingsPerformance"><summary>Queue &amp; speed<small id="settingsPerformanceSummary"></small></summary>
<div class="settingsBody">
<div class="settingsNumbers">
<label>Simultaneous downloads<input id="parallel" type="number" min="1" max="6" value="2" required></label>
<label>Speed limit (KiB/s)<input id="kib" type="number" min="0" max="1048576" value="0" required aria-describedby="kibHelp"></label>
</div>
<small id="kibHelp">Use 0 for unlimited speed.</small>
<label id="closeLabel">When Firefox closes
<select id="closePolicy" aria-describedby="closeHelp">
<option value="keep">Keep running</option>
<option value="pause">Pause immediately</option>
<option value="finish">Finish active downloads, then pause</option>
</select></label>
<small id="closeHelp">Idle queues exit after 60 seconds. After restarting the helper, review saved choices for fresh links. Partial transfers restart from the beginning.</small>
<button id="clearPartials" disabled aria-describedby="partialSize">Clear partial downloads…</button>
<small id="partialSize"></small>
<details class="advanced" id="advancedSpeed"><summary>Advanced</summary>
<label>Stream segments per video<input id="hlsParallel" type="number" min="1" max="10" value="2" required disabled aria-describedby="hlsParallelHelp"></label>
<small id="hlsParallelHelp">Transfers share the speed limit. Changes apply when a transfer starts.</small>
<label class="item"><input type="checkbox" id="preallocate"><span>Reserve disk space before each download<small>Reserve remaining space for a direct file or one HLS segment at a time. Failed reservations pause the queue. Assembly and embedding may need extra space.</small></span></label>
</details>
</div></details>
<details id="settingsAppearance"><summary>Tabs &amp; appearance<small id="settingsAppearanceSummary"></small></summary>
<div class="settingsBody">
<label class="item"><input type="checkbox" id="sticky"><span>Sticky panel across windows<small>Open Videos on new HTTPS pages unless hidden for that host. Open panels share size and minimization.</small></span></label>
<label class="item"><input type="checkbox" id="closeSaved"><span>Close video tabs after a verified save<small>Keep linked tabs loaded. Tampermonkey may leave the last tab in a window open.</small></span></label>
<label class="item"><input type="checkbox" id="showThumbnails" disabled>Show video thumbnails</label>
<strong id="artTitle" tabindex="-1">Artwork</strong>
<div id="artChoices" role="group" aria-label="Artwork"></div>
<small id="artDecoration" hidden></small>
<button id="viewPoster" hidden>View poster</button><small id="posterMessage" role="status"></small>
</div></details>
<details id="settingsUpdates"><summary>Updates<small id="settingsUpdatesSummary"></small></summary>
<div class="settingsBody">
<small id="updateVersions"></small>
<small id="updateStatus" role="status"></small>
<label class="item"><input id="automaticUpdates" type="checkbox" disabled><span>Automatic stable updates<small>Check GitHub daily and install verified releases when idle. Development builds stay pinned.</small></span></label>
<div class="actionRow"><button id="checkUpdates" disabled>Check now</button>
<button id="applyUpdate" hidden>Install update</button><button id="returnStable" hidden>Return to stable</button></div>
<small id="browserUpdate" hidden>Open TubePocket from Applications. Copy the paired script, replace the entire existing Tampermonkey entry, save and reload your tabs.</small>
<details><summary>Update history</summary><div id="updateHistory"></div></details>
</div></details>
<details id="settingsPrivacy"><summary>Privacy &amp; diagnostics<small id="settingsPrivacySummary"></small></summary>
<div class="settingsBody">
<label class="item"><input id="retryHls" type="checkbox"><span>Retry with the site name after HTTP 412<span id="retrySegment" hidden> or 410</span>
<small>Start without sharing. Retry once if a playlist returns 412<span id="segmentRule" hidden> or its first video segment on the same host returns 410 before any media arrives</span>. Only that host gets the HTTPS site name for subsequent requests for the stream, without a page path or cookies.</small></span></label>
<label class="item"><input type="checkbox" id="diagnostics">Show private helper events in Status</label>
<label class="item"><input type="checkbox" id="debug" disabled><span>Save troubleshooting log for this page<small>Records qualities, choices and results in TubePocket-debug.log beside pocket.py. No uploads, URLs or titles. Recording stops on navigation.</small></span></label>
<small id="debugUpgrade" hidden>Update the helper after the queue drains to enable logging.</small>
<button id="clearDebug" disabled>Clear troubleshooting log</button>
<small id="debugStatus" role="status"></small>
</div></details>
</div>
<div id="poster" class="panelArt" aria-hidden="true"><canvas width="560" height="512" id="posterImage" hidden></canvas></div>
</div>
<div id="settingsStatus" class="panelFooter" hidden>
<div class="line">
<span class="settingsStatusLine"><small id="online" role="status">Connecting…</small> · <small id="saved" role="status">Auto-save</small></span>
<button type="button" id="checkDestination" hidden>Check download folder again</button>
<button type="button" id="fixSetting" hidden>Fix setting</button>
</div>
</div>
<div id="queue" hidden>
<div id="queueContent"><div id="queueControls">
<div id="completedTools" hidden>
<select id="completedFilter" aria-label="Filter completed downloads"></select>
<button id="refreshCompleted">Refresh</button>
<button id="reviewUnverified" hidden>Review unverified</button><button id="finishUpgrades" hidden>Finish upgrades</button><button id="openFolder" hidden disabled aria-describedby="openFolderPath openFolderHelp">Open download folder</button>
</div>
<div class="line toolbar" id="queueTools"><button id="pause">Pause queue</button><button id="jumpRecent" title="Jump to the latest batch" hidden>Show new</button><button id="resumeSaved" class="primaryAction" hidden>Resolve issues</button></div>
<small id="openFolderPath" hidden></small><small id="openFolderHelp" role="status" hidden></small>
<div id="queueSummary"><small id="queueState"></small><small id="recentText" hidden></small></div>
<details id="pendingLine" open hidden>
<summary id="pendingSummary">Saved queue (0)</summary>
<div class="line toolbar">
<button id="reviewPending" aria-describedby="pendingHelp">Open saved choices in Videos</button><select id="pendingPage" aria-label="Saved queue batch" hidden></select>
<button id="clearPending">Forget saved choices…</button>
</div>
<small id="pendingHelp" role="status" hidden></small>
<small>Unfinished downloads need confirmation before they start. Forgetting them keeps current jobs and files.</small>
<div id="pendingItems"></div></details>
<button id="resumeOthers" hidden>Resume others</button>
<details id="waitingTags" hidden><summary>Edit waiting tags</summary>
<small>Select waiting jobs below. Reset restores their tags at queue entry. Approved folders stay fixed.</small>
<div id="waitingSelection" class="tagActions"><button id="waitingAll">Select all</button><button id="waitingNone">Select none</button>
<small id="waitingSelected" role="status"></small></div><div id="waitingTagForm"></div>
</details>
</div>
<div id="jobs"><div id="jobContent"><div id="entries"></div></div><div id="queueArt" class="panelArt" aria-hidden="true"></div></div>
</div>
<div id="rowMenu" popover="manual" role="group" aria-label="Queue actions"></div>
<div id="queueFooter" class="panelFooter" hidden>
<details id="historyControls" hidden>
<summary>Download history<small id="historyCount"></small></summary>
<div class="line" id="historyReviewTools" hidden>
<button id="historyUnverified">Review unverified</button><button id="historyUpgrades">Finish upgrades</button>
</div>
<div class="line" id="savedSources" hidden>
<select id="sourceList" aria-label="Previously saved source page"></select>
<div id="savedSourceControl"></div>
<details id="sourceAddress"><summary>Full source URL</summary><small id="fullSourceAddress"></small></details>
</div>
<div class="line"><select id="period" aria-label="Clear history for"><option value="hour">Last hour</option><option value="day">Last 24 hours</option><option value="all">All time</option></select>
<button id="forget">Clear history</button></div>
<small id="historyScope" hidden>Choose All to clear download history across every filter.</small>
<small>Clears duplicate detection for this period. Saved files stay on disk.</small>
</details>
</div>
</div>
<div id="statusBar">
<button id="statusButton" popovertarget="statusDetails" aria-label="Status" aria-describedby="statusAnnounce" aria-expanded="false" aria-controls="statusDetails">
<span id="statusIcon" aria-hidden="true">ⓘ</span><span id="statusMessage" aria-hidden="true">Open a video or a playlist to start.</span>
<span class="disclosureMark" aria-hidden="true"></span></button>
<button id="listButton" popovertarget="queueMaintenance" aria-expanded="false" aria-controls="queueMaintenance" hidden>List ▾</button>
</div>
<div id="statusAnnounce" role="status" aria-atomic="true"></div>
<div id="statusDetails" class="statusPopover" popover role="group" aria-labelledby="statusHeading" tabindex="0">
<h2 id="statusHeading">Status</h2>
<div class="statusGroup" id="statusProblems">
<small id="warning" hidden></small>
<small id="spaceError" hidden></small>
<div id="statusErrors"></div>
</div>
<div id="providerHolds" class="statusGroup"></div>
<div id="unverifiedNotice" class="statusGroup" hidden>
<details id="unverifiedDetails"><summary id="unverifiedSummary"></summary><div id="unverifiedTickets"></div></details>
<button id="dismissUnverified">Dismiss notice</button>
</div>
<div class="statusGroup" id="statusContext">
<small id="statusQueue"></small>
<small id="statusProgress" hidden></small>
<small id="note"></small>
</div>
<details id="log" class="statusGroup" hidden><summary>Recent helper events</summary><pre id="events"></pre></details>
</div>
<div id="queueMaintenance" class="statusPopover" popover role="group" aria-labelledby="listHeading" tabindex="0">
<h2 id="listHeading">List maintenance</h2>
<div class="statusGroup">
<small id="listEmpty" hidden>No list actions available.</small>
<button id="clear" disabled>Clear completed</button>
<small id="clearHelp" hidden></small>
<button id="cancelQueue" aria-describedby="cancelHelp" hidden>Cancel entire queue…</button>
<small id="cancelHelp" hidden></small>
</div>
</div>
</section>
<div id="resizeX" class="grip" role="separator" aria-label="Resize width" aria-orientation="vertical" tabindex="0" title="Drag to resize width · Double-click to reset" hidden></div>
<div id="resizeY" class="grip" role="separator" aria-label="Resize height" aria-orientation="horizontal" tabindex="0" title="Drag to resize height · Double-click to reset" hidden></div>`/*__END_PANEL__*/;
const stream=new Blob([Uint8Array.from(atob(packed),c=>c.charCodeAt(0))]).stream();
shadow.innerHTML=await new Response(stream.pipeThrough(new DecompressionStream("gzip"))).text();
const $ = id=>shadow.getElementById(id);
const panel=shadow.querySelector("section");
let hlsManual=false,hlsSources=[],hlsOptions=[],hlsReady,hlsRequest,hlsException,hlsError="",hlsRow;
let convertedHlsReview="";
const liveSavedChoices=new Map();
let autoChecked=false,directTouched=false,lastCheck=null,pageInput,reviewKey="",manualStream=false,fixedRendition=false;
const pageOrigin=location.origin;
let sharedPage="";
const notices={};
const actionErrors=new Map();
let savedReview;
let resumeDialog;
function renderNotice(){
  const active=savedReview && (page==="jobs" || page==="videos");
  const notice=notices[page];
  const message=active?savedReview.message:notice?.text||"";
  setText($("note"),message || "");
  $("note").dataset.tone=active?"pending":notice?.tone||"";
  $("note").hidden=!message || active || notice?.tone==="error";
  setText($("savedReviewMessage"),active?message || "":"");
  $("savedReviewActions").hidden=!active;
  renderStatus();
}
function note(message="",target=page,tone=""){
  notices[target]={text:message,tone};
  if(tone==="error" && message){
    const entry=actionErrors.get(message) || {text:message,count:0};
    entry.count++;
    actionErrors.set(message,entry);
  }
  if(target===page) renderNotice();
  else if(tone==="error") renderStatus();
}
function setText(node,text){
  if(node.textContent!==text) node.textContent=text;
}
// The helper owns the countdown and hold revisions. The status label announces
// changes in policy or activity once while the visual countdown follows polls.
const holdLabels={rateLimited:"Rate limited",unavailable:"Site unavailable",refused:"Download refused",
  pageRefused:"Source page refused access",missing:"Checking for a fresh media link"};
const heldJobLabels={rateLimited:"Site cooldown",unavailable:"Site cooldown",refused:"Site cooldown",
  pageRefused:"Site needs review",missing:"Checking source"};
function holdTime(seconds){
  const minutes=Math.floor(seconds/60),rest=seconds%60;
  return [minutes && minutes+"m",rest && rest+"s"].filter(Boolean).join(" ");
}
function holdLabel(hold){
  return hold.reason==="refused" && hold.manual?"Three downloads refused":holdLabels[hold.reason] || "Site on hold";
}
function renderProviderHolds(holds){
  const list=$("providerHolds"), cached=new Map([...list.children].map(row=>[row.dataset.site,row]));
  holds.forEach((hold,index)=>{
    let row=cached.get(hold.site);
    if(!row){
      row=el("div");
      row.dataset.site=hold.site;
      const title=el("small","","pending"), details=el("small"), resume=el("button","Resume site");
      resume.setAttribute("aria-label","Resume site · "+hold.site);
      click(resume,async()=>{
        const current=snapshot?.providerHolds?.find(item=>item.site===hold.site);
        if(!online || !snapshot?.settings.rights || !current?.manual || row.resuming || current.revision!==row.revision) return;
        const popup=$("statusDetails"), focused=shadow.activeElement===resume;
        if(focused) popup.focus({preventScroll:true});
        row.resuming=true;
        resume.disabled=true;
        try{await command({op:"resumeSite",site:current.site,revision:current.revision});}
        finally{
          row.resuming=false;
          renderStatus();
          if(focused && shadow.activeElement===popup && !resume.disabled && resume.checkVisibility())
            resume.focus({preventScroll:true});
        }
      });
      row.append(title,details,resume);
    }
    row.revision=hold.revision;
    const [title,details,resume]=row.children;
    const wait=holdTime(hold.remainingSeconds);
    const recovery=!hold.attempt?"Automatic recovery":hold.reason==="missing"?"Automatic recovery · Attempt "+hold.attempt+" of 4":
      hold.reason==="refused" || hold.reason==="pageRefused"?"Source check · "+hold.attempt+" of 3":
      "Retry "+hold.attempt+" of 4";
    setText(title,hold.site+" · "+holdLabel(hold));
    setText(details,[
      hold.manual?"Manual review required":recovery+(wait?" in "+wait:""),
      hold.manual && wait && "Server wait · "+wait,
      hold.waiting+" waiting",
    ].filter(Boolean).join(" · "));
    resume.hidden=!hold.manual;
    resume.disabled=!online || !snapshot?.settings.rights || row.resuming || !hold.revision;
    if(list.children[index]!==row) list.insertBefore(row,list.children[index] || null);
    cached.delete(hold.site);
  });
  for(const row of cached.values()){
    if(row.contains(shadow.activeElement)) $("statusDetails").focus({preventScroll:true});
    row.remove();
  }
  list.hidden=!holds.length;
}
function renderStatusErrors(){
  const list=$("statusErrors");
  const cached=new Map([...list.children].map(row=>[row.message,row]));
  for(const [message,entry] of actionErrors){
    let row=cached.get(message);
    if(!row){
      row=el("div");
      row.message=message;
      const text=el("small",message,"error"), dismiss=el("button","Dismiss error");
      click(dismiss,()=>{
        actionErrors.delete(message);
        for(const [target,notice] of Object.entries(notices))
          if(notice.tone==="error" && notice.text===message) delete notices[target];
        $("statusDetails").focus({preventScroll:true});
        renderNotice();
      });
      row.append(text,dismiss);
      list.append(row);
    }
    setText(row.firstElementChild,entry.text+(entry.count>1?" · "+entry.count+" occurrences":""));
    cached.delete(message);
  }
  for(const row of cached.values()) row.remove();
  return [...actionErrors.values()];
}
function renderStatus(){
  const warning=$("warning");
  const state=online?snapshot:null;
  const blocked=state?.paused && state.jobs.find(item=>item.spaceError);
  $("spaceError").hidden=!blocked;
  if(blocked) setText($("spaceError"),"#"+blocked.number+" · "+blocked.spaceError+". Resolve the issue, then resume the queue.");
  const errors=renderStatusErrors();
  $("statusProblems").hidden=warning.hidden && !blocked && !errors.length;
  const holds=state?.providerHolds || [];
  renderProviderHolds(holds);
  const diagnostics=!!state?.settings?.diagnostics;
  $("log").hidden=!diagnostics;
  if(!diagnostics) $("log").open=false;
  setText($("events"),diagnostics?(state.events || []).join("\n") || "No recent events":"");
  renderUnverifiedNotices();

  const saved=savedReview && (page==="jobs" || page==="videos");
  const progress=page==="videos" && $("progressText").textContent;
  const reviewProgress=page==="videos" && [progress,...["upgradeStep","bulkProgress"].map(id=>
    !$(id).closest("[hidden]") && $(id).textContent)].filter(Boolean).join(" · ");
  $("statusProgress").hidden=!reviewProgress;
  setText($("statusProgress"),reviewProgress || "");
  const decision=!!(progress && !$("progressAction").hidden);
  const ordinary=notices[page];
  const activity=state?.jobs?.some(item=>!item.retry && !["Queued","Paused"].includes(item.state));
  const attention=state?.queueRecovery && state.attentionCount || 0;
  const required=decision?progress.replace("⚠ ",""):saved && savedReview.message ||
    state?.settings && !state.settings.rights && "Permission needed · See Settings" ||
    attention && attention+(attention===1?" download needs":" downloads need")+" review · See Queue" ||
    state?.pending?.length && "Saved choices need review · See Queue" ||
    !$("unverifiedNotice").hidden && $("unverifiedSummary").textContent;
  const globalError=blocked?"Download storage issue":!warning.hidden && warning.dataset.tone==="error" && warning.textContent;
  const hold=holds.find(item=>item.manual) || holds[0];
  const wait=hold && holdTime(hold.remainingSeconds);
  const errorSummary=errors.length>1?errors.length+" errors · "+errors.at(-1).text:
    errors.length?errors[0].text+(errors[0].count>1?" ("+errors[0].count+" occurrences)":""):"";
  const idle=page==="videos"?"Open a video or a playlist to start.":page==="jobs"?$("statusQueue").textContent || "Queue idle":
    page==="completed"?"Completed downloads":"Settings saved automatically";
  const [tone,label,announcement]=globalError || errorSummary?["error",globalError || errorSummary,globalError || errors.at(-1).text]:
    required?["pending",required,decision?"Review action required":saved?"Reviewing saved choices":required]:
    hold?["pending",hold.site+" · "+(wait && !hold.manual?holdLabel(hold)+" · "+wait:holdLabel(hold))+
      (holds.length>1?" · "+(holds.length-1)+" more":""),hold.site+" · "+holdLabel(hold)+(hold.manual?" · Manual review required":"")]:
    reviewProgress?["active",reviewProgress,"Review in progress"]:
    ordinary?.text && (scanning || busy || submitting) && page==="videos"?["active",ordinary.text,"Review in progress"]:
    activity?["active",$("statusQueue").textContent || "Downloads active","Downloads active"]:
    !warning.hidden?["pending",warning.textContent,warning.textContent]:
    ordinary?.text && ordinary.tone!=="error"?[ordinary.tone || "info",ordinary.text,ordinary.text]:
    ["info",idle,idle];
  const bar=$("statusBar");
  bar.dataset.statusTone=tone;
  setText($("statusIcon"),({error:"⚠",pending:"⚠",active:"↻",success:"✓"})[tone] || "ⓘ");
  setText($("statusMessage"),label);
  setText($("statusAnnounce"),announcement);
}
function el(tag,text="",tone){
  const node=document.createElement(tag);
  node.textContent=text;
  if(tone) node.dataset.tone=tone;
  return node;
}
function click(node,fn) {
  node.addEventListener("click",async evt=>{
    if(!evt.isTrusted) return;
    try { await fn(); } catch(error){ note(error.message,page,"error"); }
  });
}
// Consent belongs to one page. Never sync it with settings, sticky tabs or
// queue submissions. Ignore delayed replies from an earlier recording.
let debugSession,debugSnapshot={},debugCounts={},debugWrites=Promise.resolve(),clearingDebug=false;
// Tickets stay in this document. A matching title or height could belong
// to a different tab, or to an earlier attempt at the same download.
const pageTransfers=new Map();
function trackTransfer(reply,session,context,direct=false,selected=[],previous){
  if(!reply.hlsOutcomes || (direct && !reply.tabDiagnostics)) return;
  for(const ticket of reply.added||[]){
    const fields={...context};
    if(session && session===debugSession){
      fields.attempt=++session.attempt;
      // A multi-file submission numbers its attempts consecutively.
      if(ticket===reply.added[0]) context.attempt=fields.attempt;
      if(reply.tabDiagnostics && reply.watch?.[pageToken]===ticket) session.links.set(ticket,fields.attempt);
    }
    // The source stays in this document, outside all log fields. A queue
    // action can then recheck exactly the submitted stream on this page.
    const job=reply.jobs.find(j=>j.ticket===ticket);
    const address=previous?.address || (direct?selected.find(row=>row.info.id===job?.id)?.best.url:hlsSource()?.url);
    // A review card can submit HLS too. Keep its UI route separate from
    // the media type recorded for this attempt.
    const hls=job?!!job.segments:previous?.hls??!direct;
    pageTransfers.set(ticket,{session,context:fields,direct,hls,address});
  }
}
function observeTransfers(reply){
  if(!pageTransfers.size || suspended || current!==location.href) return;
  const items=new Map([...reply.jobs,...reply.completed].map(item=>[item.ticket,item]));
  for(const [ticket,entry] of pageTransfers){
    const item=items.get(ticket);
    if(!item || item.filename) pageTransfers.delete(ticket);
    if(!item || entry.finished || (!item.retry && !item.filename)) continue;
    entry.finished=true;
    entry.gone=item.directFailure?.status===410;
    if(item.retry && !item.userCancelled && !item.unverifiedPath){
      const message="Download #"+item.number+" failed · "+item.state;
      note(message,"jobs","error");
      note(message,"videos","error");
    }
    if(entry.session && entry.session===debugSession){
      recordDebug(entry.session,(item.segments || item.hlsFailure || entry.hls && !item.directFailure)?"transfer_hls":"transfer_direct",{...entry.context,codec:item.hlsCodec,
        redirects:item.redirects,redirectHostChanged:item.redirectHostChanged,
        retried410:item.retried410,timingRetry:item.timingRetry,measuredWidth:item.measuredWidth,
        ...item.audioEvidence,...item.directFailure,...item.hlsFailure,
        result:item.filename?"saved":"failed",segments:item.segments,segmentsDone:item.segmentsDone,
        resumable:reply.tabDiagnostics && item.retry?item.resumable:undefined,
        hlsParallel:item.hlsParallel,measuredHeight:item.filename?(item.measuredHeight??item.height):item.hlsFailure?.measuredHeight});
    }
  }
}
function debugControls(){
  const available=online && snapshot?.troubleshooting===true;
  $("debug").disabled=clearingDebug || (!available && !debugSession);
  $("debug").checked=!!debugSession;
  $("clearDebug").disabled=clearingDebug || !available;
  $("debugActive").hidden=!debugSession;
  $("debugUpgrade").hidden=!online || available;
  settingsSummaries();
}
function stopDebug(message=""){
  debugSession=null;
  $("debugStatus").textContent=message;
  debugControls();
}
function linkState(){
  if(!canSignal) return "unavailable";
  if(!autoClose()) return "off";
  if(hlsSource()?.observed && hlsSource().url!==playbackMaster) return "unconfirmed";
  return !singleId?"ambiguous":"unlinked";
}
function logDirect(){
  if(snapshot?.tabDiagnostics && mode==="page") recordDebug(debugSession,"select_direct");
}
function directChoices(){
  const choices=[];
  for(const [i,row] of rows.entries()){
    for(const file of [row.best,...(row.alternates||[])]){
      if(!file?.via) continue;
      choices.push({row:i+1,via:file.via,height:file.height>0 && file.height<=8640?file.height:null,
        codec:file.codec||null,selected:!!(row.checked && eligible(row) && chosenFile(row)===file)});
      if(choices.length===16) return choices;
    }
  }
  return choices;
}
function recordDebug(session,event,fields={}){
  if(!session || session!==debugSession || session.href!==location.href) return;
  const data={op:"troubleshoot",approved:true,event,...debugSnapshot,...fields};
  if(snapshot?.tabDiagnostics){
    Object.assign(data,debugCounts);
    if(["start","redetect","submit_direct","select_direct"].includes(event) && mode==="page")
      data.directChoices=directChoices();
    if(["start","redetect","submit_hls","submit_direct"].includes(event)) data.tabLink??=linkState();
  }
  if(snapshot?.hlsRetry){
    data.session=session.id;
    data.step=++session.step;
  }
  debugWrites=debugWrites.then(async()=>{
    if(session!==debugSession || session.href!==location.href) return;
    await send(data);
    if(session===debugSession) $("debugStatus").textContent="Saved locally · 64 KiB limit";
  }).catch(error=>{
    if(session!==debugSession) return;
    const message="Logging stopped. "+error.message;
    stopDebug(message);
    note(message);
  });
}
function debugFailure(error){
  const {reason,status,encoding,tag,attribute,line}=error.issue||{};
  return {result:"failed",reason:reason || (error.offline?"offline":"refused"),status,encoding,tag,attribute,line};
}
function debugSource(height){
  const source=hlsSource();
  return {source:$("hlsSource").selectedIndex+1,height,playback:source.observed,preload:source.preload,
    shareOrigin:sharedPage===location.href || !!selectedOption()?.sharedHosts?.length};
}
function logChoice(event,fields={}){
  if(!debugSession || !snapshot?.hlsRetry) return;
  const option=selectedOption();
  const source=hlsSource()?debugSource(option?.height||hlsSource().height||null):{};
  recordDebug(debugSession,event,{...source,variant:hlsOptions.length?$("hlsVariant").selectedIndex+1:undefined,...fields});
}
click($("debug"),()=>{
  if(!$("debug").checked) return stopDebug("Logging stopped.");
  if(!online || snapshot?.troubleshooting!==true || current!==location.href) return stopDebug();
  debugSession={href:current,id:crypto.getRandomValues(new Uint32Array(1))[0],step:0,attempt:0,links:new Map()};
  debugControls();
  // When automatic review preceded recording, report the visible result
  // and effective sharing decision without replaying any earlier actions.
  const currentCheck=lastCheck && { ...lastCheck,
    retries412:Math.max(lastCheck.retries412||0,selectedOption()?.sharedHosts?.length||0)};
  recordDebug(debugSession,"start",snapshot.hlsRetry?{...currentCheck,autoHls:autoEnabled(),retryHls:retryEnabled()}:{});
  $("clearDebug").scrollIntoView({block:"nearest"});
});
click($("debugActive"),()=>stopDebug("Logging stopped."));
click($("clearDebug"),async()=>{
  if(!confirm("Clear TubePocket-debug.log for all tabs? This stops logging on this page.")) return;
  clearingDebug=true;
  stopDebug();
  try{
    await debugWrites;
    await send({op:"clearTroubleshooting",approved:true});
    $("debugStatus").textContent="Troubleshooting log cleared.";
  }finally{
    clearingDebug=false;
    debugControls();
  }
});
const themes=/*__ART_THEMES__*/{};
const defaultArt="professional", fallbackTagline=$("tagline").textContent;
let artName,posterRequest=0,loadingArt,availableArt=themes,localArtStamp="{}",artRequest=0,artChecked=false;
async function paint(canvas,png,stillCurrent=()=>true){
  // Use the supplied PNG bytes directly. No external image hosts or page requests.
  const buffer=Uint8Array.from(atob(png),c=>c.charCodeAt(0));
  const bitmap=await createImageBitmap(new Blob([buffer],{type:"image/png"}));
  // Restore layout before mounting. Icons can finish decoding during that wait.
  if(shadow.contains(canvas) && stillCurrent()){
    const ctx=canvas.getContext("2d");
    ctx.clearRect(0,0,canvas.width,canvas.height);
    ctx.drawImage(bitmap,0,0,canvas.width,canvas.height);
  }
  bitmap.close();
}
async function previewPoster(){
  const canvas=$("posterImage");
  if(panel.hidden || !artName){
    canvas.hidden=true;
    return;
  }
  // Move one cached canvas between the four tabs. Long lists scroll to a
  // full poster, while a short list can fit it into the remaining space.
  const host=$(page==="videos"?"videoArt":page==="settings"?"poster":"queueArt");
  const height=host.parentElement.clientHeight;
  const spare=page==="settings"?0:height-host.previousElementSibling.offsetHeight;
  host.style.setProperty("--poster-height",(spare>=100?spare:height)+"px");
  if(canvas.parentNode!==host) host.append(canvas);
  canvas.hidden=canvas.dataset.name!==artName;
  if(!canvas.hidden){
    $("posterMessage").textContent="";
    return;
  }
  if(loadingArt===artName) return;
  const request=++posterRequest;
  loadingArt=artName;
  $("posterMessage").textContent="Loading local poster…";
  try{
    const reply=await send({op:"poster",name:artName});
    if(request!==posterRequest) return;
    await paint(canvas,reply.png,()=>request===posterRequest);
    if(request!==posterRequest) return;
    canvas.dataset.name=artName;
    previewPoster();
  }catch{
    if(request===posterRequest) $("posterMessage").textContent="Poster unavailable. Check the updated helper and art folder.";
  }finally{
    if(request===posterRequest) loadingArt=null;
  }
}
function applyArt(value){
  ++posterRequest;
  loadingArt=null;
  artName=Object.hasOwn(availableArt,value)?value:Object.hasOwn(availableArt,defaultArt)?defaultArt:null;
  const theme=artName?availableArt[artName]:null;
  // The page can inspect the host. Keep the palette inside the shadow tree,
  // including dialogs opened after the user selected a theme.
  $("artColors").textContent=theme && [theme.accent,theme.downloadAccent].every(c=>/^#[0-9a-f]{6}$/i.test(c))?
    `section,#toggle,.grip,dialog,#rowMenu{--accent:${theme.accent};--download-accent:${theme.downloadAccent}}`:"";
  $("tagline").textContent=theme?.tagline ?? fallbackTagline;
  $("artDecoration").textContent=theme?.decorativeText ?? "";
  $("artDecoration").hidden=!theme?.decorativeText;
  $("viewPoster").hidden=!theme;
  $("posterMessage").textContent=theme?"":"Using the default appearance. No poster is available.";
  for(const b of shadow.querySelectorAll("[data-art]")) b.setAttribute("aria-pressed",b.dataset.art===artName);
  for(const id of ["launcherIcon","brandIcon"]){
    const icon=$(id).cloneNode(false);
    icon.hidden=!theme;
    $(id).replaceWith(icon);
    if(theme) paint(icon,theme.icon).catch(()=>{icon.hidden=true;});
  }
  previewPoster();
}
function renderArtChoices(){
  $("artChoices").replaceChildren();
  for(const [id,theme] of Object.entries(availableArt)){
    const btn=el("button");
    btn.dataset.art=id;
    const icon=el("canvas");icon.width=icon.height=48;
    icon.setAttribute("aria-hidden","true");
    btn.append(icon,el("span",theme.name));
    $("artChoices").append(btn);
    paint(icon,theme.icon).catch(()=>{icon.hidden=true;});
    click(btn,()=>{
      GM_setValue("artwork",id);
      if(id!==artName) applyArt(id);
    });
  }
}
renderArtChoices();
async function refreshLocalArt(){
  if(!snapshot?.localArtwork || panel.hidden) return;
  const request=++artRequest;
  try{
    const {themes:local}=await send({op:"localThemes"});
    if(request!==artRequest || !local) return;
    artChecked=true;
    const stamp=JSON.stringify(local);
    if(stamp===localArtStamp) return;
    localArtStamp=stamp;
    const focused=shadow.activeElement?.dataset.art;
    // While a replacement is loading the canvas can still cache a different theme.
    const cached=$("posterImage").dataset.name;
    const previous=availableArt[cached];
    availableArt={...local,...themes};
    renderArtChoices();
    if(previous?.posterRevision!==availableArt[cached]?.posterRevision)
      delete $("posterImage").dataset.name;
    applyArt(GM_getValue("artwork",defaultArt));
    if(focused) (Array.from($("artChoices").children).find(b=>b.dataset.art===focused) ||
      $("artChoices").querySelector('[aria-pressed=true]') || $("artTitle")).focus({preventScroll:true});
  }catch{
    // A transient helper outage should not clear a selected local theme.
    if(request===artRequest) artChecked=false;
  }
}
click($("viewPoster"),()=>{$("preferences").scrollTop=$("preferences").scrollHeight;});
click($("artShortcut"),()=>revealSetting("artTitle"));

const scanBounds={scanDepth:"Depth",scanEntries:"Entry"};
const inputs=["closePolicy","minimum","maxReview","parallel","hlsParallel","kib","metadata","pattern","diagnostics","embeddingMode","exportSource","showThumbnails","removeOlderCopies","fileReviewMinutes","unverifiedMode","reviewDelayMs","skipSavedPlaylistVideos","rights","wide","folder","temporaryFolder","nameLimit","dock","preallocate",...Object.keys(scanBounds)];
let rows=[], current="", busy=false, timer, scanning, online=false, polling=false;
let submittingUpgrade=false,inspectingCopies=0,bulkCheck;
let dirty=new Set(), writing=null, saveTimer, page="videos", snapshot, sequence=0;
const settingErrors=new Map();
const settingPaths={
  rights:"Connection & permissions",
  minimum:"Video quality & review → Minimum video quality (p)",
  maxReview:"Video quality & review → Advanced → Maximum videos per review",
  reviewDelayMs:"Video quality & review → Advanced → Same-site lookup delay (seconds)",
  autoHls:"Video quality & review → Check the best quality automatically",
  unverifiedMode:"Video quality & review → Playable unverified files",
  folder:"Folders & filenames → Download folder",
  temporaryFolder:"Folders & filenames → Temporary processing folder",
  pattern:"Folders & filenames → Filename pattern",
  tagRoutes:"Folders & filenames → Route downloads by tag",
  compareFolders:"Duplicates & upgrades",
  compareOptions:"Duplicates & upgrades",
  refreshFolders:"Duplicates & upgrades → Refresh",
  fileReviewMinutes:"Duplicates & upgrades → Advanced → File review lifetime (minutes)",
  scanDepth:"Duplicates & upgrades → Advanced → Maximum scan depth",
  scanEntries:"Duplicates & upgrades → Advanced → Maximum entries per folder scan",
  removeOlderCopies:"Duplicates & upgrades → Remove older copies after a verified upgrade",
  metadata:"Tags & metadata → Save metadata in a separate JSON file",
  embeddingMode:"Tags & metadata → Embedded metadata",
  exportSource:"Tags & metadata → Include source page URLs in saved JSON and detailed embedded metadata",
  parallel:"Queue & speed → Simultaneous downloads",
  kib:"Queue & speed → Speed limit (KiB/s)",
  closePolicy:"Queue & speed → When Firefox closes",
  hlsParallel:"Queue & speed → Advanced → Stream segments per video",
  preallocate:"Queue & speed → Advanced → Reserve disk space before each download",
  showThumbnails:"Tabs & appearance → Show video thumbnails",
  retryHls:"Privacy & diagnostics → Retry with the site name after HTTP 412",
  diagnostics:"Privacy & diagnostics → Show private event log in Queue"
};
function settingPath(name){
  return "Settings → "+settingPaths[name]+(name==="retryHls" && !$("retrySegment").hidden?" or 410":"");
}
let openingFolder=false;
let mode="page", autoStarted=false, mergedReview=false, submitted="", scanTimer;
let stoppedReview;
let playlistIntent="",playlistLookup;
const reviewDraft={write:Promise.resolve()};
const dismissedTabs=new Set(),submittedTabs=new Set();
const excludedTabRow=row=>dismissedTabs.has(row.info.id) || submittedTabs.has(tagKey(row)) || reviewDismissed(row);
// A page stylesheet is reversible even if the site changes its own inline styles.
const pageSpace=document.createElement("style");
const bars=new Set();
function releasePage(){
  pageSpace.remove();
  for(const bar of bars) bar.removeAttribute("data-tubepocket-fixed");
  bars.clear();
}
function reservePage(side,width){
  if(!pageSpace.isConnected){
    for(const bar of document.querySelectorAll("body > *,header,footer,nav,[role=banner]")){
      if(bar===box || bar.hasAttribute("data-tubepocket-fixed")) continue;
      if(getComputedStyle(bar).position==="fixed" && bar.getBoundingClientRect().width>=innerWidth*.9){
        bar.setAttribute("data-tubepocket-fixed","");
        bars.add(bar);
      }
    }
    document.head.append(pageSpace);
  }
  const left=side==="left"?width:0;
  const right=side==="right"?width:0;
  const rules="html:root{box-sizing:border-box!important;min-width:0!important;width:calc(100% - "+width+"px)!important;"+
    "margin-left:"+left+"px!important;margin-right:"+right+"px!important}"+
    "html:root > body{box-sizing:border-box!important;min-width:0!important;width:auto!important}"+
    "html:root > body > :is(main,header,nav,footer,section,div){box-sizing:border-box;min-width:0!important;max-width:100%!important}"+
    "html:root body [data-tubepocket-fixed]{left:"+left+"px!important;right:"+right+"px!important;width:auto!important;box-sizing:border-box!important}";
  if(pageSpace.textContent!==rules) pageSpace.textContent=rules;
}
let sizes={},narrowPanel=false;
const layoutKey="panelPixels";
const isDock=side=>["float","left","right"].includes(side);
function savedSizes(){
  const saved=GM_getValue(layoutKey,{});
  const result={};
  if(isDock(saved?.dock)) result.dock=saved.dock;
  for(const key of ["pinned","floating","height","x","y"]){
    const minimum=key==="x" || key==="y"?0:1;
    if(Number.isSafeInteger(saved?.[key]) && saved[key]>=minimum) result[key]=saved[key];
  }
  return result;
}
function loadSizes(){
  sizes=savedSizes();
  if(sizes.dock) $("dock").value=sizes.dock;
}
function storeSizes(changes){
  // Merge only the fields this gesture changed, including across windows.
  const next={...savedSizes(),...changes};
  for(const [key,size] of Object.entries(changes)) if(size===undefined) delete next[key];
  GM_setValue(layoutKey,next);
  loadSizes();
  placePanel();
}
let placing=false;
GM_addValueChangeListener(layoutKey,(_key,_old,_value,remote)=>{
  if(remote && !placing){loadSizes();placePanel();}
});
loadSizes();
const widthKey=()=>$("dock").value==="float"?"floating":"pinned";
const clamp=(n,low,high)=>Math.max(low,Math.min(n,high));
const choices=shadow.querySelectorAll("button[data-dock]");
function setDock(side){
  $("positionMenuActions").hidePopover();
  if(!isDock(side)) return;
  storeSizes({dock:side});
  autosave("dock");
}
for(const button of choices) click(button,()=>setDock(button.dataset.dock));
function placePanel(){
  if(!box.isConnected || !document.defaultView) return;
  const dock=$("dock").value;
  const visible=!panel.hidden;
  const pinned=dock!=="float" && visible;
  for(const btn of choices) btn.setAttribute("aria-pressed",btn.dataset.dock===dock);
  $("positionMenu").textContent=(dock==="float"?"Floating":"Pinned "+dock)+" ▾";
  panel.classList.toggle("pinned",pinned);
  $("movePanel").hidden=!visible || pinned;
  $("resizeX").hidden=!visible;
  $("resizeX").classList.toggle("end",dock==="left");
  $("resizeY").hidden=!visible || pinned;
  if(!pinned) releasePage();
  const edge=pinned?"0px":"18px";
  let x=dock==="left"?edge:"auto",y="auto";
  let right=dock==="left"?"auto":edge,bottom=pinned?"0px":"20px";
  if(visible){
    const maxWidth=Math.max(1,innerWidth-(pinned?Math.min(360,Math.ceil(innerWidth*.45)):36));
    const maxHeight=Math.max(1,innerHeight-(pinned?0:45));
    function dimension(grip,n,low,high){
      low=Math.min(low,high);
      const size=clamp(Math.round(n),low,high);
      grip.setAttribute("aria-valuemin",low);
      grip.setAttribute("aria-valuemax",high);
      grip.setAttribute("aria-valuenow",size);
      return size;
    }
    const preferred=pinned?Math.min(472,innerWidth*.4):472;
    const w=dimension($("resizeX"),sizes[widthKey()]??preferred,332,maxWidth);
    const h=pinned?maxHeight:dimension($("resizeY"),sizes.height??700,380,maxHeight);
    box.style.setProperty("--panel-width",w+"px");
    box.style.setProperty("--panel-height",h+"px");
    panel.classList.toggle("short",h<=500);
    panel.style.width=w+"px";
    panel.style.height=pinned?"100dvh":h+"px";
    // Leave room for the tagline beside the longer Settings commands.
    const narrow=w<420;
    if(narrow!==narrowPanel){
      narrowPanel=narrow;
      updateFoldCommand();
    }
    if(pinned) reservePage(dock,w);
    else{
      x=clamp(sizes.x??innerWidth-w-18,0,Math.max(0,innerWidth-w))+"px";
      y=clamp(sizes.y??innerHeight-h-20,0,Math.max(0,innerHeight-h))+"px";
      right=bottom="auto";
    }
  }
  box.style.setProperty("left",x,"important");
  box.style.setProperty("right",right,"important");
  box.style.setProperty("top",y,"important");
  box.style.setProperty("bottom",bottom,"important");
  for(const [trigger,popup] of statusPopovers()){
    if(popup.matches(":popover-open")) positionStatusPopover(trigger,popup);
  }
}
window.addEventListener("resize",placePanel);
function enableDrag(handle,adjust,reset,keys){
  let start=null,changes;
  const apply=(initial,delta)=>{
    changes=adjust(initial,delta);
    Object.assign(sizes,changes);
    placePanel();
  };
  handle.onpointerdown=evt=>{
    if(!evt.isTrusted || evt.button!==0 || !evt.isPrimary || placing) return;
    evt.preventDefault();
    handle.setPointerCapture(evt.pointerId);
    handle.classList.add("dragging");
    const rect=panel.getBoundingClientRect();
    start={id:evt.pointerId,point:[evt.clientX,evt.clientY],rect};
    changes=undefined;
    placing=true;
  };
  handle.onpointermove=evt=>{
    if(start?.id!==evt.pointerId) return;
    const delta=[evt.clientX,evt.clientY].map((current,i)=>current-start.point[i]);
    if(delta.some(Boolean) || changes) apply(start.rect,delta);
  };
  handle.onlostpointercapture=evt=>{
    if(start?.id!==evt.pointerId) return;
    start=null;
    placing=false;
    handle.classList.remove("dragging");
    if(changes) storeSizes(changes);
    else {loadSizes();placePanel();}
  };
  handle.ondblclick=evt=>{if(evt.isTrusted) storeSizes(reset());};
  handle.onkeydown=evt=>{
    if(!evt.isTrusted) return;
    const delta={ArrowLeft:[-16,0],ArrowRight:[16,0],ArrowUp:[0,-16],ArrowDown:[0,16]}[evt.key];
    if(!delta || (keys && !keys.includes(evt.key))) return;
    const changes=adjust(panel.getBoundingClientRect(),delta);
    evt.preventDefault();
    storeSizes(changes);
  };
}
function enableResize(grip,axis){
  const horizontal=axis==="x";
  const key=()=>horizontal?widthKey():"height";
  enableDrag(grip,(rect,delta)=>{
    const offset=horizontal?delta[0]:delta[1];
    const direction=horizontal && $("dock").value==="left"?1:-1;
    const before=horizontal?rect.width:rect.height;
    const size=clamp(Math.round(before+direction*offset),Number(grip.getAttribute("aria-valuemin")),Number(grip.getAttribute("aria-valuemax")));
    const changes={[key()]:size};
    // Keep the opposite edge steady when resizing a moved floating panel.
    if($("dock").value==="float" && sizes[axis]!==undefined)
      changes[axis]=Math.max(0,Math.round(rect[axis]+before-size));
    return changes;
  },()=>({[key()]:undefined}),horizontal?["ArrowLeft","ArrowRight"]:["ArrowUp","ArrowDown"]);
}
enableResize($("resizeX"),"x");
enableResize($("resizeY"),"y");
enableDrag($("movePanel"),(rect,[dx,dy])=>({
  x:clamp(Math.round(rect.x+dx),0,Math.max(0,innerWidth-rect.width)),
  y:clamp(Math.round(rect.y+dy),0,Math.max(0,innerHeight-rect.height))
}),()=>({x:undefined,y:undefined}));
function displayState(){
  const state=online && snapshot;
  const jobs=state?.jobs||[],counts=new Map();
  function count(key,n=1){if(n) counts.set(key,(counts.get(key)||0)+n);}
  for(const job of jobs) count(job.userCancelled?"cancelled":job.retry?"failed":job.state==="Paused"?"paused":
    job.state==="Queued"?"waiting":"active");
  count("to review",state?.pending?.length);
  const summary=["active","waiting","paused","failed","cancelled","to review"].filter(label=>counts.has(label))
    .map(label=>counts.get(label)+" "+label).join(" · ");
  const status=state?(state.paused?"Queue paused · ":"")+(summary||"Queue idle"):$("online").textContent;
  for(const id of ["panelState","queueState","statusQueue"]) setText($(id),status);
  $("queueState").hidden=page!=="jobs" || !state;
  $("queueState").title=status;
  const helper=state?.onDemand?"On demand":"Manual startup";
  $("helperState").textContent=state?helper+" · "+status:"Helper status unknown";
  const exit={keep:"Keep downloading until the queue drains.",pause:"Pause transfers and hold waiting items.",
    finish:"Finish active transfers and hold waiting items."};
  $("exitPolicy").textContent=state?"Quit Firefox · "+exit[state.settings.closePolicy]+
    " Idle helper exits after 60s. Unfinished jobs then need review.":"Firefox exit behavior unknown.";
  const problems=state?[scriptMismatch(state) && "Browser update required · See Settings → Updates",
    state.sessionError && "Session not saved · Check private/session.json",
    state.temporaryStorage?.error,state.pendingError && "Queue choices not saved",state.historyError && "History not saved",
    state.destination.error && (state.destination.error.startsWith("Download folder")?
      state.destination.error:"Download folder unavailable · Check "+settingPath("folder")),
    state.browserHold && "Waiting for Firefox",state.paused && page!=="jobs" && "Queue paused",
    $("saved").textContent==="Unsaved" && "Unsaved settings"]:[$("online").title||status];
  const message=problems.filter(Boolean).join(" · ");
  const problem=!state || scriptMismatch(state) || state.sessionError || state.pendingError || state.historyError || state.temporaryStorage?.error || state.destination.error || settingErrors.size;
  $("warning").dataset.tone=problem?"error":"pending";
  $("online").dataset.tone=!state?"error":state.settings.rights?"success":"pending";
  const queueTone=!state?"unavailable":counts.has("failed")?"error":
    state.paused || counts.has("to review") || counts.has("paused")?"pending":"";
  for(const id of ["panelState","queueState","helperState"]) $(id).dataset.tone=queueTone;
  if($("warning").textContent!==message) $("warning").textContent=message;
  $("warning").hidden=!message;
  renderStatus();
}
function panelState() {
  placePanel();
  pageControls();
  panel.classList.toggle("wide",$("wide").checked);
  displayState();
  const slot=page==="settings"?$("settingsPermission"):$("firstPermission");
  if($("permission").parentElement!==slot) slot.append($("permission"));
  $("permission").hidden=page!=="settings" && ($("rights").checked || page!=="videos");
  $("rights").disabled=!online;
  debugControls();
  $("pause").disabled=!online;
  $("closePolicy").disabled=!online || !snapshot?.canStartNow;
  if(!online){$("cancelQueue").disabled=$("clear").disabled=$("clearPartials").disabled=$("forget").disabled=true;}
  $("reviewPanel").hidden=page!=="videos";
  const settings=page==="settings";
  $("settingsStatus").hidden=$("preferences").hidden=!settings;
  settingsFilenameEditor(settings);
  $("queue").hidden=page!=="jobs" && page!=="completed";
  $("pause").hidden=page!=="jobs";
  const completed=page==="completed";
  $("queueFooter").hidden=$("historyControls").hidden=$("completedTools").hidden=!completed;
  $("listButton").hidden=!completed && page!=="jobs";
  $("queueTools").hidden=completed;
  openFolderControls();
  for(const [id,name] of Object.entries({videos:"videos",work:"jobs",done:"completed",settings:"settings"}))
    $(id).setAttribute("aria-pressed",page===name);
  updateFoldCommand();
}
let navigation=0,highlighted;
function switchPanel(name,ticket){
  ++navigation;
  highlighted=ticket;
  menu.hidePopover();
  $("reviewFilters").hidePopover();
  $("reviewActions").hidePopover();
  closeStatusPopovers();
  if((page==="completed")!==(name==="completed"))
    $("queueControls").scrollTop=$("jobs").scrollTop=0;
  page=name;
  renderNotice();
  panelState();
  renderQueue();
  panel.scrollTop=0;
  if(name==="settings") refreshLocalArt();
  if(name==="videos" || name==="settings") compareReview();
  if(name==="videos"){
    selection();
    autoReview();
  }
  previewPoster();
}
function revealSetting(name){
  switchPanel("settings");
  const field=$(name);
  if(!field) return;
  for(let node=field.parentElement;node && node!==$("preferences");node=node.parentElement)
    if(node.tagName==="DETAILS") node.open=true;
  field.focus({preventScroll:true});
  field.scrollIntoView({block:"center",inline:"nearest"});
}
click($("fixSetting"),()=>{
  const name=settingErrors.keys().next().value;
  if(name) revealSetting(name);
});
// Filename pattern opens only after an explicit edit, expansion or validation link.
let videoFilenameOpen=false,settingsFilenameOpen=false;
function settingsFilenameEditor(inSettings){
  const options=$("options"),target=inSettings?$("filenameSettings"):$("reviewDefaults");
  $("sizing").hidden=inSettings;
  $("expandSettings").hidden=!inSettings;
  if(options.parentElement===target) return;
  if(inSettings){
    videoFilenameOpen=options.open;
    options.removeAttribute("name");
  }else{
    settingsFilenameOpen=options.open;
    options.setAttribute("name","reviewEditor");
  }
  options.open=inSettings?settingsFilenameOpen:videoFilenameOpen && !$("reviewTags").open;
  target.append(options);
}
const foldExclusions="[hidden],.reviewFiltered,[data-temporary-fold],dialog,[popover]";
const foldToggleCallbacks=new WeakMap();
function currentFolds(){
  return [...panel.querySelectorAll("details")].filter(fold=>!fold.closest(foldExclusions));
}
function updateFoldCommand(folds=currentFolds()){
  const settings=page==="settings",button=$(settings?"expandSettings":"sizing");
  const expanded=folds.length>0 && folds.every(fold=>fold.open);
  const label=settings?(expanded?"Collapse all settings":"Expand all settings"):
    (expanded?"Hide details":"Show details");
  const caption=narrowPanel?label.split(" ",1)[0]:label;
  if(button.textContent!==caption) button.textContent=caption;
  if(button.title!==label){
    button.title=label;
    button.setAttribute("aria-label",label);
  }
  button.disabled=!folds.length;
}
function toggleCurrentFolds(){
  const folds=currentFolds();
  const open=folds.some(fold=>!fold.open);
  for(const fold of folds){
    if(fold.open===open) continue;
    fold.open=open;
    foldToggleCallbacks.get(fold)?.();
  }
  if(page!=="settings" && $("wide").checked!==open){
    $("wide").checked=open;
    autosave("wide");
  }
  updateFoldCommand(folds);
}
panel.addEventListener("toggle",event=>{
  if(event.target.tagName!=="DETAILS") return;
  foldToggleCallbacks.get(event.target)?.();
  updateFoldCommand();
},true);
const foldObserver=new MutationObserver(changes=>{
  if(changes.some(change=>change.type==="attributes"?
    (change.target.matches("details") || change.target.querySelector("details")):
    [...change.addedNodes,...change.removedNodes].some(node=>
      node.nodeType===1 && (node.matches("details") || node.querySelector("details")))))
    updateFoldCommand();
});
foldObserver.observe(panel,{subtree:true,childList:true,attributes:true,attributeFilter:["hidden","class"]});
click($("expandSettings"),toggleCurrentFolds);
click($("sizing"),toggleCurrentFolds);
$("preferences").addEventListener("focusin",event=>{
  const field=event.target;
  const group=field.closest("#settingsGroups>details");
  const summary=group?.firstElementChild;
  if(!summary || summary.contains(field)) return;
  // The scrollport can show a focused field even when the sticky summary covers it.
  if(field.getBoundingClientRect().top<summary.getBoundingClientRect().bottom)
    field.scrollIntoView({block:"center",inline:"nearest"});
});
const updateLabels={unchecked:"Ready to check","up-to-date":"Up to date",checking:"Checking",downloading:"Downloading",
  "ready-when-idle":"Ready when idle",updating:"Updating","browser-update-required":"Browser update required",
  "launcher-update-required":"Native package required",development:"Development build",failed:"Update failed",
  "update-available":"Update available"};
const scriptVersion=()=>$("version").textContent.slice(1);
function scriptMismatch(state){
  return state?.helperVersion && scriptVersion()!==(state.helperVersion+(state.helperBuild?" · Dev "+state.helperBuild:""));
}
let updatePoll,updateRequest=false;
function showUpdates(info){
  const format=time=>time==null?"Never":new Date(time*1000).toLocaleString();
  const mismatch=scriptMismatch(snapshot) || info.state==="browser-update-required";
  const label=updateLabels[info.state]||"Check update settings";
  $("settingsUpdatesSummary").textContent=mismatch?"Browser update required":label;
  $("updateVersions").textContent="Installed "+info.installedVersion+(info.devId?" · Dev "+info.devId:"")+
    " · Available "+(info.availableVersion||"Unknown")+" · Last check "+format(info.lastCheck);
  $("updateStatus").textContent=label+(info.message?" · "+info.message:"");
  $("updateStatus").dataset.tone=info.state==="failed"?"error":"";
  $("browserUpdate").hidden=!mismatch;
  const working=["checking","downloading","updating"].includes(info.state);
  $("automaticUpdates").checked=info.automatic===true;
  $("automaticUpdates").disabled=$("checkUpdates").disabled=working || info.automatic==null;
  $("returnStable").hidden=!info.devId || info.automatic==null;
  $("returnStable").disabled=working;
  $("applyUpdate").hidden=info.state!=="update-available" || !!info.devId;
  const history=info.history.map(item=>el("small",format(item.time)+" · "+(item.version||"")+" · "+
    (updateLabels[item.state]||item.state)+" · "+item.message));
  $("updateHistory").replaceChildren(...(history.length?history:[el("small","No update events yet.")]));
  return working || info.state==="ready-when-idle";
}
async function manageUpdates(action="status"){
  if(updateRequest) return;
  updateRequest=true;
  clearTimeout(updatePoll);
  let delay=0;
  try{
    const info=await send({op:"updates",action,approved:action!=="status",browserVersion:scriptVersion()});
    if(info.scheduled){
      $("updateStatus").textContent="Checking…";
      for(const id of ["checkUpdates","applyUpdate","returnStable","automaticUpdates"]) $(id).disabled=true;
      delay=3000;
    }else{
      $("applyUpdate").disabled=false;
      if(showUpdates(info)) delay=info.state==="ready-when-idle"?15000:2000;
    }
  }catch(error){
    $("updateStatus").textContent=error.message;
    $("checkUpdates").disabled=false;
    if(error.offline) delay=5000;
    else if(action!=="status") delay=2000;
  }finally{
    updateRequest=false;
    if(delay) updatePoll=setTimeout(()=>{
      if(!panel.hidden && page==="settings" && $("settingsUpdates").open){
        requestStatus();
        manageUpdates();
      }
    },delay);
  }
}
$("settingsUpdates").addEventListener("toggle",()=>{
  if($("settingsUpdates").open) manageUpdates();
  else clearTimeout(updatePoll);
});
click($("checkUpdates"),()=>manageUpdates("check"));
click($("applyUpdate"),()=>manageUpdates("apply"));
click($("returnStable"),()=>manageUpdates("return-to-stable"));
click($("automaticUpdates"),()=>manageUpdates($("automaticUpdates").checked?"enable":"disable"));
function settingsSummaries(){
  const cfg=snapshot?.settings;
  const count=(amount,label)=>amount+" "+label+(amount===1?"":"s");
  const summary=(id,enabled,disabled)=>$(id).checked && !$(id).disabled?enabled:disabled;
  const text={
    Downloads:cfg?[cfg.minimum+"p minimum",summary("autoHls","Automatic checks","Manual checks"),
      Number.isInteger(cfg.reviewDelayMs)?(cfg.reviewDelayMs/1000)+" s same-site delay":""].filter(Boolean).join(" · "):"",
    Folders:cfg?[(snapshot.destination?.path?.split("/").pop()||"Download folder"),
      cfg.tagRoutes?.length?count(cfg.tagRoutes.length,"routing rule"):""].filter(Boolean).join(" · "):"",
    Duplicates:cfg?[count(cfg.compareFolders?.length??0,"folder"),
      summary("removeOlderCopies","Removal on approval","Keep originals")].join(" · "):"",
    Tags:[$("embeddingMode").selectedOptions[0]?.textContent,
      summary("metadata","JSON on","JSON off"),cfg?.exportSource?"Source URLs included":"Source URLs off"].filter(Boolean).join(" · "),
    Appearance:[summary("showThumbnails","Thumbnails on","Thumbnails off"),
      summary("sticky","Sticky panel on","Sticky panel off")].join(" · "),
    Performance:cfg?[count(cfg.parallel,"simultaneous download"),cfg.kib?cfg.kib+" KiB/s":"Unlimited speed"].join(" · "):"",
    Privacy:[summary("retryHls","Site-name retry on","Site-name retry off"),
      cfg?(cfg.diagnostics?"Private events on":"Private events off"):"Private events unavailable",
      debugSession?"Logging this page":"Page logging off"].join(" · ")
  };
  for(const [section,summary] of Object.entries(text)){
    const field=$("settings"+section+"Summary");
    if(section==="Downloads" || section==="Performance") field.dataset.tone="measure";
    if(field.textContent!==summary) field.textContent=summary;
  }
}
function showSettingError(name,message){
  const input=$(name);
  if(!input || name!=="pattern" && !$("preferences").contains(input)) return;
  if(message) settingErrors.set(name,message);
  else settingErrors.delete(name);
  $("fixSetting").hidden=!settingErrors.size;
  if(name==="pattern") return;
  input.setAttribute("aria-invalid",String(!!message));
  let output=$(name+"Error");
  if(!output && message){
    output=el("small");
    output.id=name+"Error";
    output.className="settingError";
    output.setAttribute("role","status");
    input.after(output);
    const description=input.getAttribute("aria-describedby");
    input.setAttribute("aria-describedby",[description,output.id].filter(Boolean).join(" "));
  }
  if(output){
    output.textContent=message;
    output.hidden=!message;
  }
}
function settingDraftError(name){
  const input=$(name);
  if(name==="reviewDelayMs" && !input.checkValidity())
    return settingPath(name)+" needs 0.25 to 30 seconds, with up to three decimal places.";
  if(input.type==="number" && Object.hasOwn(settingPaths,name) && !input.checkValidity())
    return settingPath(name)+" needs a whole number from "+input.min+" to "+input.max+".";
  if((name==="folder" || name==="temporaryFolder") && input.value &&
      (!/^(?:\/|~\/)/.test(input.value) || /[\x00-\x1f]/.test(input.value) || input.value.split("/").includes("..")))
    return settingPath(name)+" accepts an absolute path, a path beginning with ~/ or a blank value.";
  return "";
}
function value(name) {
  const input=$(name);
  if(input.type==="checkbox") return input.checked;
  if(name==="nameLimit") return Number(input.value);
  const error=settingErrors.get(name)||settingDraftError(name);
  if(error) throw new Error(error);
  if(!input.checkValidity()) throw new Error(input.validationMessage);
  if(name==="reviewDelayMs") return Math.round(input.valueAsNumber*1000);
  return input.type==="number"?input.valueAsNumber:input.value;
}
let detailedEmbedding=true;
function compatibleSettings(values){
  if($("temporaryFolder").disabled) delete values.temporaryFolder;
  if($("removeOlderCopies").disabled) delete values.removeOlderCopies;
  if($("fileReviewMinutes").disabled) delete values.fileReviewMinutes;
  if($("unverifiedMode").disabled) delete values.unverifiedMode;
  else if(Object.hasOwn(values,"unverifiedMode") && typeof snapshot?.settings.unverifiedMode!=="string"){
    values.keepUnverified=values.unverifiedMode==="separate";
    delete values.unverifiedMode;
  }
  if($("reviewDelayMs").disabled) delete values.reviewDelayMs;
  if($("skipSavedPlaylistVideos").disabled) delete values.skipSavedPlaylistVideos;
  if($("showThumbnails").disabled) delete values.showThumbnails;
  if($("maxReview").disabled) delete values.maxReview;
  if(!detailedEmbedding && "embeddingMode" in values){
    values.embedTags=values.embeddingMode==="keywords";
    delete values.embeddingMode;
  }
  for(const name of Object.keys(scanBounds)) if($(name).disabled) delete values[name];
  return values;
}
let rejectedReview;
const reviewLimit=()=>snapshot?.settings.maxReview??250;
function overLimit(count,retry){
  rejectedReview=null;
  if(count<=reviewLimit()) return false;
  rejectedReview={count,retry,href:current};
  note(count+" videos exceed the limit of "+reviewLimit()+". Change "+settingPath("maxReview")+".","videos");
  return true;
}
function reconsider(){
  if(!rejectedReview || busy || panel.hidden || !$("rights").checked || current!==location.href ||
      rejectedReview.href!==current || reviewLimit()<rejectedReview.count) return;
  const {retry}=rejectedReview;
  rejectedReview=null;
  queueMicrotask(()=>{switchPanel("videos");Promise.resolve(retry()).catch(error=>note(error.message));});
}
function config(){
  // Layout can come from another Firefox window. Only its own gesture saves
  // the helper dock. A panel placement must never alter download admission.
  const keys=inputs.filter(k=>k!=="dock" && (!(k in scanBounds || ["maxReview","reviewDelayMs"].includes(k)) || !$(k).disabled));
  return compatibleSettings(Object.fromEntries(keys.map(k=>[k,value(k)])));
}
let connectionInitialized=false;
function syncSettings(cfg) {
  const storage=snapshot.temporaryStorage;
  $("temporaryFolder").disabled=typeof cfg.temporaryFolder!=="string";
  const locationText=storage?.error || (storage?storage.source+" · "+storage.path+" · "+
    units(storage.availableBytes)+" available":"Update the helper to select temporary storage.");
  $("temporaryStatus").dataset.tone=storage?.error?"error":"";
  if($("temporaryStatus").textContent!==locationText) $("temporaryStatus").textContent=locationText;
  if(!connectionInitialized){
    $("connection").open=!cfg.rights;
    connectionInitialized=true;
  }
  $("removeOlderCopies").disabled=!snapshot.candidateUpgrade || typeof cfg.removeOlderCopies!=="boolean";
  $("fileReviewMinutes").disabled=!Number.isInteger(cfg.fileReviewMinutes);
  const modernRetention=["off","separate","completed"].includes(cfg.unverifiedMode);
  $("unverifiedMode").disabled=!modernRetention && typeof cfg.keepUnverified!=="boolean";
  $("unverifiedMode").lastElementChild.disabled=!modernRetention;
  $("reviewDelayMs").disabled=!Number.isInteger(cfg.reviewDelayMs);
  $("skipSavedPlaylistVideos").disabled=typeof cfg.skipSavedPlaylistVideos!=="boolean";
  cfg={...cfg,unverifiedMode:modernRetention?cfg.unverifiedMode:cfg.keepUnverified?"separate":"off",
    reviewDelayMs:$("reviewDelayMs").disabled?"":cfg.reviewDelayMs/1000};
  $("upgradeSupport").hidden=!!snapshot.candidateInspection && !$("removeOlderCopies").disabled;
  showRoutes(cfg.tagRoutes);
  detailedEmbedding=typeof cfg.embeddingMode==="string";
  $("embeddingMode").options[0].disabled=!detailedEmbedding;
  if(!detailedEmbedding) cfg={...cfg,embeddingMode:cfg.embedTags?"keywords":"off"};
  $("maxReview").disabled=!Number.isSafeInteger(cfg.maxReview);
  $("exportSource").disabled=typeof cfg.exportSource!=="boolean";
  $("hlsParallel").disabled=!Number.isInteger(cfg.hlsParallel);
  $("showThumbnails").disabled=typeof cfg.showThumbnails!=="boolean";
  if($("showThumbnails").disabled) $("showThumbnails").checked=false;
  $("scanBounds").hidden=!snapshot.scanBounds;
  for(const name of Object.keys(scanBounds)){
    const field=$(name), range=snapshot.scanBounds?.[name];
    field.disabled=!range;
    if(range){
      field.min=range[0];
      field.max=range[2];
    }
  }
  let changed=false;
  for(const k of inputs){
    if(dirty.has(k) || !(k in cfg) || (k==="dock" && sizes.dock)) continue;
    const prop=$(k).type==="checkbox"?"checked":"value";
    if(String($(k)[prop])!==String(cfg[k])){
      $(k)[prop]=cfg[k];changed=true;
      if(k==="pattern") validateFilenameInput();
    }
  }
  if(!cfg.rights || !$("rights").checked) revokeReview();
  if(changed) draw();
}
async function flush() {
  clearTimeout(saveTimer);
  // Several controls can be waiting on the same save. Recheck after each wakeup.
  while(writing) await writing;
  if(!dirty.size) return;
  const changes=Object.fromEntries([...dirty].filter(k=>!settingErrors.has(k) && (k!=="pattern" || $("pattern").checkValidity()))
    .map(k=>[k,value(k)]));
  if(!Object.keys(changes).length) return;
  const seq=++sequence;
  writing=send({op:"settings",...compatibleSettings({...changes})}).then(async reply=>{
    for(const [name,v] of Object.entries(changes)) {
      if(!settingErrors.has(name) && $(name).checkValidity() && value(name)===v) dirty.delete(name);
    }
    await applyMutation(seq,reply);
    if(settingErrors.size || !$("pattern").checkValidity()) saveStatus("Unsaved","error");
    else if(dirty.size) saveStatus("Editing…","pending");
    else saveStatus("Saved","success");
    displayState();
    if(!dirty.size){
      for(const message of actionErrors.keys()) if(message.startsWith("Unsaved · ")) actionErrors.delete(message);
      for(const [target,notice] of Object.entries(notices))
        if(notice.text.startsWith("Unsaved · ")) note("",target);
    }
  }).catch(error=>{
    const name=/^([a-zA-Z]+) received /.exec(error.message)?.[1];
    if(Object.hasOwn(settingPaths,name) && !error.message.includes("Settings → "))
      error.message+=" See "+settingPath(name)+".";
    if(name && Object.hasOwn(changes,name) && !settingErrors.has(name) && $(name).checkValidity() &&
        value(name)===changes[name])
      showSettingError(name,error.message);
    if(changes.pattern!==undefined && changes.pattern===$("pattern").value &&
        error.message.includes("Filename pattern received")){
      showFilenameError(error.message);
      showSettingError("pattern",error.message);
      saveStatus("Unsaved","error");
      selection();
    }
    throw error;
  }).finally(()=>{writing=null;});
  await writing;
}
function saveStatus(text,tone){
  $("saved").textContent=text;
  $("saved").dataset.tone=tone;
}
function autosave(name){
  dirty.add(name);
  if(name==="pattern"){
    showPatternAction("");
    validateFilenameInput();
  }
  const error=name==="pattern"?$("pattern").validationMessage:settingDraftError(name);
  showSettingError(name,error);
  if(settingErrors.size || !$("pattern").checkValidity()) saveStatus("Unsaved","error");
  else saveStatus("Saving…","pending");
  if(error){
    note("Unsaved · "+error,"settings","error");
    displayState();
  }
  if(name==="minimum" || name==="showThumbnails") draw();
  settingsSummaries();
  if(["wide","rights","dock"].includes(name)) panelState();
  if(name==="rights"){
    if(!$("rights").checked) revokeReview();
    selection();
  }
  if(["pattern","metadata","nameLimit"].includes(name)){
    updatePreviews();
    if(name==="pattern") selection();
    else compareReview();
  }
  clearTimeout(saveTimer);
  const commit=()=>flush().catch(err=>{saveStatus("Unsaved","error");displayState();note("Unsaved · "+err.message,page,"error");});
  if(name==="dock" || $(name).type==="checkbox" || $(name).tagName==="SELECT") commit();
  else saveTimer=setTimeout(commit,300);
}
for(const name of inputs) {
  $(name).oninput=evt=>{if(name!=="rights" || evt.isTrusted) autosave(name);};
  $(name).onchange=()=>{if(dirty.has(name)&&!writing) flush().catch(err=>note(err.message,page,"error"));};
}
function setQualityPicker(enabled){
  $("qualityPicker").checked=enabled===true;
  settingsSummaries();
  if(!enabled) for(const row of rows) if(!row.recovered && !row.input && !row.fileChoice) delete row.quality;
  draw();
}
$("qualityPicker").checked=GM_getValue("qualityPicker",false)===true;
$("qualityPicker").onchange=evt=>{
  if(!evt.isTrusted) return;
  const enabled=$("qualityPicker").checked;
  GM_setValue("qualityPicker",enabled);
  setQualityPicker(enabled);
};
if(typeof GM_addValueChangeListener==="function"){
  GM_addValueChangeListener("qualityPicker",(_key,_previous,value,remote)=>{
    if(remote) setQualityPicker(value===true);
  });
}
function meetsMinimum(file){
  return file?.height>0 && $("minimum").validity.valid && file.height >= $("minimum").valueAsNumber;
}
function chosenFile(row){
  // Keep saved heights and exact versions for when the picker is turned back on.
  if(!row.quality || !row.input && !row.recovered && !$("qualityPicker").checked) return row.best;
  if(row.input) return row.best?.height===row.quality?row.best:undefined;
  // Never silently replace a user's choice if the offered files or minimum change.
  return [row.best,...(row.alternates||[])].find(v=>v?.height===row.quality && (!row.fileChoice || v.url===row.fileChoice));
}
function resolutionPicker(row){
  const heights=row.input.heights||[];
  if(heights.length<2 && (!row.quality || chosenFile(row))) return null;
  const label=el("label","Quality"),select=el("select");
  label.className="quality";
  select.setAttribute("aria-label","Download quality for "+row.info.title);
  select.add(new Option(!row.quality && row.best?.height?"Best · "+row.best.height+"p":"Best available",""));
  for(const h of heights) select.add(new Option(h+"p",String(h)));
  if(row.quality && !heights.includes(row.quality)) select.add(new Option(row.quality+"p unavailable",String(row.quality)));
  select.value=String(row.quality||"");
  select.disabled=!!row.checking;
  select.onchange=async()=>{
    const scope=reviewTags,collection=scanning?.collection?scanning:null;
    const site=row.qualityPage && reviewSite({url:row.qualityPage});
    const currentRow=()=>scope===reviewTags && current===location.href && rows.includes(row) && !suspended;
    const valid=()=>currentRow() && !collection?.signal.aborted && online && $("rights").checked && snapshot?.settings.rights;
    if(!valid() || submitting || busy && !collection || row.checking || hlsRequest || scope.heldSites.has(site)){
      select.value=String(row.quality||"");
      if(scope.heldSites.has(site)) note("Quality check on hold after HTTP "+scope.heldSites.get(site)+". Open the source to review it.","videos");
      return;
    }
    const requested=Number(select.value)||undefined;
    const input={...row.input,requested};
    select.disabled=row.checking=true;
    selection();
    try{
      const result=await reviewBest(input,valid);
      if(!valid()) return;
      if(mode==="page" && !autoStarted) chooseDirect();
      Object.assign(row,batchChoice(input,result),{quality:requested,override:null,folderRepeat:false,error:"",sourceUnavailable:false});
      applyPlaylist(row,row.playlistMeta);
      matchHistory(row);
    }catch(error){
      const status=error.status??error.issue?.status;
      if(site && providerRefusalStatuses.has(status)) scope.heldSites.set(site,status);
      if(valid()) note((requested?requested+"p":"Best quality")+" unavailable. "+error.message,"videos");
    }finally{
      row.checking=false;
      if(currentRow()){
        const card=row.card,focused=shadow.activeElement;
        card.replaceWith(videoCard(row));
        if(card.contains(focused)) restoreVideoFocus(focused,row.card);
        selection();
        checkpointReviewDraft();
      }
    }
  };
  label.append(select);
  return label;
}
function qualityControl(row){
  if(row.queued) return null;
  if(row.input) return resolutionPicker(row);
  if(!$("qualityPicker").checked && !row.recovered) return null;
  const available=[row.best,...(row.alternates||[])].filter(v=>v?.height);
  const versions=row.fileChoice || (row.versions && available.length>row.info.heights.length);
  if(available.length<2 && !row.quality) return null;
  const label=el("label","Quality");
  label.className="quality";
  const select=el("select");
  select.setAttribute("aria-label","Download quality for "+row.info.title);
  function describe(file){
    return [file.height+"p",file.ext.toUpperCase(),file.codec?.toUpperCase(),versions && file.via,file.sizeBytes && units(file.sizeBytes),
      !meetsMinimum(file) && "below minimum"].filter(Boolean).join(" · ");
  }
  const best=available[0];
  select.add(new Option(best?"Best · "+(versions || best.sizeBytes?describe(best):best.height+"p"):"Best available",""));
  const chosen=chosenFile(row);
  for(const [index,file] of available.entries()){
    if(file!==row.best || (row.quality && chosen===file))
      select.add(new Option(describe(file),versions?"file-"+index:String(file.height)));
  }
  if(row.quality && !chosen){
    const missing=new Option(row.quality+"p unavailable",String(row.quality));
    missing.disabled=true;
    select.add(missing);
  }
  select.value=!row.quality?"":versions && chosen?"file-"+available.indexOf(chosen):String(row.quality);
  select.onchange=()=>{
    if(mode==="page") chooseDirect();
    delete row.override;
    const exact=select.value.startsWith("file-")?available[Number(select.value.slice(5))]:null;
    row.quality=exact?.height || Number(select.value)||undefined;
    row.fileChoice=exact?.url;
    row.folderRepeat=false;
    const card=label.closest("article");
    matchHistory(row);
    const fresh=videoCard(row);
    card.replaceWith(fresh);
    fresh.querySelector(".quality select")?.focus({preventScroll:true});
    selection();
    logDirect();
  };
  label.append(select);
  return label;
}
function savedAt(id){
  const seen=snapshot?.seen||{};
  if(Object.hasOwn(seen,id)) return seen[id];
  // Earlier builds used the complete playlist URL. Only an exact old
  // fingerprint still present on this page can identify one of those saves.
  let latest=null;
  for(const source of hlsSources){
    if(source.info.id!==id || !source.previousId || !Object.hasOwn(seen,source.previousId)) continue;
    const stamp=seen[source.previousId];
    if(latest==null || stamp>latest) latest=stamp;
  }
  return latest;
}
function priorText(stamp,enabled,highest){
  if(highest) return "Higher quality available · previously saved up to "+highest+"p";
  return "Downloaded before · "+new Date(stamp*1000).toLocaleDateString()+(enabled?" · Check to download again":"");
}
let bySource=new Map(),sourceHistory;
function priorFor(info){
  const history=snapshot?.qualityHistory;
  if(sourceHistory!==history){
    bySource=new Map();
    for(const [id,item] of Object.entries(history||{}))
      for(const key of item.sourceIds || [item.sourceId]) if(key && !bySource.has(key)) bySource.set(key,id);
    sourceHistory=history;
  }
  const id=Object.hasOwn(history||{},info.id)?info.id:bySource.get(info.sourceId);
  return id?{...history[id],id}:null;
}
function qualityUpgrade(info,file,prior){
  return prior?.id===info.id && !prior.unknown && !prior.ambiguous && !info.multiple &&
    (!prior.sourceId || info.sourceId===prior.sourceId) && Number.isInteger(prior.highest) &&
    meetsMinimum(file) && file.height>prior.highest && !goneFile(file);
}
function qualityDecision(info,file,manual,prior){
  if(!prior) return;
  return {mode:manual?"repeat":"upgrade",revision:prior.revision,
    height:file?.height||null,minimum:$("minimum").valueAsNumber,...(prior.id!==info.id?{matchedId:prior.id}:{})};
}
function matchHistory(row){
  const id=row.info.id;
  const prior=priorFor(row.info),file=chosenFile(row);
  let stamp=savedAt(prior?.id||id);
  for(const key of row.previousIds||[]){
    const previous=snapshot?.seen?.[key];
    if(previous!=null && (stamp==null || previous>stamp)) stamp=previous;
  }
  const queued=inQueue.has(id);
  const upgrade=!row.conflict && qualityUpgrade(row.info,file,prior) && !(row.previousIds||[]).some(key=>savedAt(key)!=null);
  const comparison=prior?JSON.stringify([prior.revision,file?.url,file?.height,$("minimum").value,upgrade]):null;
  if(row.saved===stamp && row.queued===queued && (row.comparison??null)===comparison) return false;
  if(stamp!=null || queued || row.conflict) row.checked=!!upgrade && !queued && !row.recovered;
  else if(row.saved!=null || row.queued) row.checked=!row.recovered;
  row.explicitRepeat=false;
  row.upgrade=upgrade;
  row.comparison=comparison;
  row.saved=stamp;
  row.queued=queued;
  return true;
}
function selectable(row){
  const file=chosenFile(row);
  return !row.error && !row.queued && !!row.info?.title && !!row.info?.id && !!file?.url && file.height<=8640 &&
    $("minimum").validity.valid && (meetsMinimum(file) || snapshot?.heightOverride===true);
}
function exceptionKey(row){
  const file=chosenFile(row);
  return JSON.stringify([file?.url,file?.height,$("minimum").value,goneFile(file)]);
}
function goneFile(file){
  if(mode!=="page" || !file) return false;
  for(const entry of pageTransfers.values()) if(entry.gone && entry.address===file.url) return true;
  return false;
}
function eligible(row) {
  const file=chosenFile(row);
  return selectable(row) && ((meetsMinimum(file) && !goneFile(file)) || row.override===exceptionKey(row));
}
function autoEnabled(){
  return snapshot?.reviewSeconds>0 && $("autoHls").checked;
}
function retryEnabled(){
  return snapshot?.hlsRetry===true && $("retryHls").checked && canShareOrigin() && !sharedPage;
}
function retrySite(source,trigger){
  if(!retryEnabled()) return;
  if(trigger) return pageOrigin;
  // A collected video belongs to its own page, not the tab running the review.
  const page=safeRecoveryPage(source.info.sourcePage);
  if(page){
    const url=new URL(page);
    if(url.protocol==="https:" && providerPage(url) && url.hostname===source.info.site) return url.origin;
  }
  // Only a standalone playlist can use its media host as the source site.
  if(source.info.site ? source.info.site===location.hostname : new URL(source.url).origin===pageOrigin) return pageOrigin;
}
function applyHlsSetting(key,value){
  if(typeof value!=="boolean"){
    note(key+" received "+String(value).slice(0,20)+". Use true or false. Disabled. See "+settingPath(key)+".","settings");
    value=false;
  }
  $(key).checked=value;
}
for(const key of ["autoHls","retryHls"]){
  const input=$(key);
  applyHlsSetting(key,GM_getValue(key,true));
  const changed=value=>{
    applyHlsSetting(key,value);
    clearOrigin();
    autoChecked=false;
    logChoice("hls_settings",{autoHls:autoEnabled(),retryHls:retryEnabled()});
    selection();
  };
  input.onclick=evt=>{
    if(!evt.isTrusted) return evt.preventDefault();
    GM_setValue(key,input.checked);
    changed(input.checked);
  };
  GM_addValueChangeListener(key,(_key,_old,value,remote)=>{if(remote) changed(value);});
}
function selectedOption(){
  return hlsReady || hlsOptions[$("hlsVariant").selectedIndex];
}
function chooseDirect(){
  directTouched=true;
  $("selectHls").checked=false;
}
function streamPicked(){
  return !$("hls").hidden && !!hlsReady && $("selectHls").checked;
}
function selectStream(){
  // One download action. Never submit both versions of the same video.
  for(const row of rows){
    row.checked=false;
    if(row.check) row.check.checked=false;
  }
}
$("selectHls").onchange=evt=>{
  if(!evt.isTrusted || !hlsReady) return;
  directTouched=!$("selectHls").checked;
  manualStream=true;
  hlsManual=$("selectHls").checked;
  if(hlsRow) hlsRow.folderRepeat=hlsManual && !!hlsRow.folderDuplicate;
  if($("selectHls").checked) selectStream();
  const {repeat,override}=hlsExceptionFor(hlsSource().info.id);
  logChoice("select_hls",{selected:$("selectHls").checked,override:override || repeat!=null});
  selection();
};
function clearOrigin(){
  sharedPage="";
  $("shareOrigin").checked=false;
  clearHls();
}
function canShareOrigin(){
  return snapshot?.hlsOrigin===true && /^https:\/\/[a-z0-9.-]+\.[a-z][a-z0-9-]*$/.test(pageOrigin);
}
$("shareOrigin").addEventListener("click",evt=>{
  if(!evt.isTrusted || current!==location.href || !canShareOrigin()){
    evt.preventDefault();
    return;
  }
  sharedPage=$("shareOrigin").checked?current:"";
  clearHls();
  logChoice("site_sharing");
  autoChecked=false;
  selection();
});
let hlsUnavailable=false;
function clearHls(){
  hlsRequest=hlsReady=hlsException=null;
  hlsUnavailable=false;
  lastCheck=null;
  $("selectHls").checked=false;
  hlsError="";
  hlsOptions=[];
  $("hlsVariant").replaceChildren();
}
function setSources(sources){
  // Refresh display metadata without losing approval for an unchanged source.
  const selected=hlsSource();
  const matches=(a,b)=>a.url===b.url && a.height===b.height && a.info.id===b.info.id &&
    a.observed===b.observed && a.preload===b.preload;
  const same=sources.length===hlsSources.length && sources.every((source,i)=>matches(source,hlsSources[i]));
  hlsSources=sources;
  if(same) return false;
  const index=sources.findIndex(source=>source.url===selected?.url);
  if(!autoEnabled() || !hlsReady || index<0 || !matches(selected,sources[index])) clearHls();
  const hasListed=sources.some(source=>!source.observed);
  const labels=sources.map(({url,height,observed,preload})=>{
    const label=preload?"Page link":observed && hasListed?"Playback":height?height+"p":"Unknown quality";
    return label+" · "+new URL(url).hostname;
  });
  $("hlsSource").replaceChildren(...labels.map((label,i)=>
    new Option(labels.indexOf(label)===labels.lastIndexOf(label)?label:label.replace(" · "," #"+(i+1)+" · "),String(i))));
  const promote=selected?.ambiguous && !sources[0]?.ambiguous && mayDiscover();
  if(index>=0 && !promote) $("hlsSource").selectedIndex=index;
  return true;
}
function reviewedHeight(){
  return Math.max(hlsReady?.height||0,...hlsOptions.map(option=>option.height));
}
function hlsSource(){
  return hlsSources[$("hlsSource").selectedIndex];
}
function nextPlayback(){
  const currentIndex=$("hlsSource").selectedIndex;
  return hlsSources.findIndex((source,i)=>i>currentIndex && source.observed);
}
function hlsBlock(){
  if(!online) return {message:"Connect to the helper."};
  if(!snapshot?.hls) return {message:"HLS requires the updated helper and FFmpeg."};
  if(!$("rights").checked || !snapshot.settings.rights) return {message:"Confirm permission to check this stream under "+settingPath("rights")+"."};
  if(inQueue.has(hlsSource()?.info.id)) return {message:"Already in the queue.",queued:true};
  if(!hlsReady) return;
  if(!snapshot.destination.path) return {message:"Choose a writable folder under "+settingPath("folder")+".",setting:"folder"};
  if(!$("minimum").validity.valid) return {message:"Set a height from 1 to 8640 under "+settingPath("minimum")+".",setting:"minimum"};
}
function hlsSelection(upgrading=false){
  const info=hlsSource()?.info;
  if(!info || !hlsReady || suspended || mode!=="page" || hlsBlock()) return [];
  const {repeat,override}=hlsExceptionFor(info.id);
  if(!upgrading && !streamPicked()) return [];
  const {choice,height,rendition}=hlsReady;
  const decision=qualityDecision(info,hlsReady,hlsManual,priorFor(info));
  return [{info,editedTags:editedTags(hlsRow),route:hlsRow?.route?.selected?.choice,
    best:{kind:"hls",choice,height,rendition,ext:"mp4"},override,repeat,decision,
    fixedQuality:!!height && fixedRendition,folderRepeat:!!(hlsRow?.folderRepeat || hlsRow?.ignoreFolderMatches),
    tab:autoClose()?tabFor(info.id):undefined}];
}
function hlsExceptionFor(id){
  return {repeat:savedAt(priorFor(hlsSource()?.info||{id})?.id||id),override:!meetsMinimum(hlsReady)};
}
function showHlsDetails(source,height){
  // Passive discovery can return an equivalent metadata object every poll.
  if(hlsRow?.best.height===height && hlsRow.showThumbnails===thumbnailsEnabled() && (hlsRow.info===source.info ||
      JSON.stringify(hlsRow.info)===JSON.stringify(source.info))) return;
  const previous=hlsRow?.info.id===source.info.id?hlsRow:null;
  hlsRow={info:source.info,best:{kind:"hls",ext:"mp4",height},
    showThumbnails:thumbnailsEnabled(),
    expanded:previous?.expanded,showName:previous?.showName,showTags:previous?.showTags,
    ignoreFolderMatches:previous?.ignoreFolderMatches,showCandidates:previous?.showCandidates};
  $("hlsDetails").replaceChildren();
  $("hlsView").replaceChildren(videoActions($("hls"),hlsRow));
  appendFileDetails($("hlsDetails"),hlsRow);
}
function showHls(local){
  const source=hlsSource();
  const automatic=autoEnabled();
  $("autoHls").disabled=$("retryHls").disabled=!snapshot?.hlsRetry;
  $("retrySegment").hidden=$("segmentRule").hidden=!snapshot?.hlsRetry410;
  $("hlsUpgrade").hidden=!online || !!snapshot?.reviewSeconds;
  settingsSummaries();
  if(!$("rights").checked || !snapshot?.settings.rights ||
     (sharedPage && (sharedPage!==location.href || !canShareOrigin()))) clearOrigin();
  $("hls").hidden=!local || !source || !!pageInput?.unified ||
    convertedHlsReview===tagKey(source) || reviewDismissed(source);
  if($("hls").hidden){
    if($("results").contains($("hls"))) $("results").before($("hls"));
    if(hlsRow){hlsRow=null;$("hlsView").replaceChildren();$("hlsDetails").replaceChildren();}
    return;
  }
  // Keep the checked controls and open metadata when a detected quality
  // changes the order of the two alternatives for a single video.
  const stream=$("hls"),list=$("results");
  const height=selectedOption()?.height || source.height || 0;
  const lower=rows.length===1 && (chosenFile(rows[0])?.height||0)>height;
  const before=lower?null:list.querySelector("article:not(#hls)");
  if(stream.parentElement!==list || stream.nextElementSibling!==before) list.insertBefore(stream,before);
  const disabled=busy || !!hlsRequest;
  const block=hlsBlock();

  $("hlsSource").disabled=$("hlsVariant").disabled=disabled;
  $("reviewHls").disabled=$("checkHls").disabled=disabled || !online || (!hlsReady && !!block && !block.queued);
  $("reviewHls").textContent=hlsReady || hlsOptions.length?"Recheck stream":
    source.height?"Check "+source.height+"p":"Find qualities";
  const simple=automatic && !hlsError && !hlsReady?.gone;
  $("hlsSource").hidden=simple && hlsSources.length===1;
  $("reviewHls").hidden=simple && (disabled || !!hlsReady || !!hlsOptions.length);
  $("hlsVariants").hidden=!hlsOptions.length || (simple && hlsOptions.length===1 && !!hlsReady);
  $("checkHls").hidden=!!hlsReady || (simple && !!hlsRequest);
  for(const [i,variant] of hlsOptions.entries()){
    const audio=simple && variant.audio==="Included"?"":" · "+variant.audio;
    const label=variant.height+"p"+audio+(variant.codec?" · "+variant.codec:"")+
      (variant.fps?" · "+variant.fps+" fps":"")+(variant.average?" · "+Math.round(variant.average/1000)+" kb/s":"")+
      (meetsMinimum(variant)?"":" · below minimum");
    if($("hlsVariant").options[i].text!==label) $("hlsVariant").options[i].text=label;
  }
  $("selectHls").disabled=disabled || !!block || !hlsReady;
  if(block?.queued) $("selectHls").checked=false;
  const {repeat,override}=hlsExceptionFor(source.info.id);
  stream.classList.toggle("saved",repeat!=null);
  $("hlsPrior").classList.toggle("prior",repeat!=null);
  $("hlsPrior").hidden=repeat==null;
  const prior=priorFor(source.info);
  const upgrade=qualityUpgrade(source.info,hlsReady,prior);
  $("hlsPrior").textContent=repeat==null?"":priorText(repeat,!$("selectHls").disabled,upgrade && prior.highest);
  $("streamName").textContent=source.info.title || "Untitled";
  const option=selectedOption();
  $("originControl").hidden=!canShareOrigin() || (simple && !sharedPage);
  $("shareOrigin").disabled=disabled || !online || !$("rights").checked || !snapshot?.settings.rights;
  $("shareOrigin").checked=sharedPage===location.href;
  $("originLabel").textContent="Share "+new URL(pageOrigin).hostname+" with all selected HLS hosts on this page";
  const recipients=option?.sharedHosts||[];
  $("originNote").hidden=!sharedPage && !recipients.length && !lastCheck?.retries412;
  if(sharedPage){
    const targets=option?option.hosts:[new URL(source.url).hostname];
    $("originNote").textContent="Send "+pageOrigin+" to "+targets.join(", ")+
      " for checks and queued downloads. No page path or cookies.";
  }else if(!$("originNote").hidden){
    $("originNote").textContent="Sent "+new URL(pageOrigin).hostname+
      " to "+(recipients.join(", ")||"the playlist host")+" after HTTP 412. Change "+settingPath("retryHls")+".";
  }
  showHlsDetails(source,option?option.height:source.height||null);
  hlsRow.sourceUnavailable=hlsUnavailable;
  $("hlsDismiss").hidden=!canDismissUnavailable(hlsRow);
  $("hlsDismiss").disabled=!!reviewEditIssue();
  let message="Check availability on "+new URL(source.url).hostname+" without saving video.";
  if(hlsReady){
    const key=JSON.stringify([option.rendition||option.choice,repeat,prior?.revision,upgrade,$("minimum").value]);
    if(key!==hlsException){
      const direct=rows.filter(row=>eligible(row) && row.checked);
      const best=option.winner || !direct.length || (rows.length===1 && better(option,chosenFile(direct[0])));
      hlsManual=false;
      $("selectHls").checked=!block && !override && !option.gone &&
        (repeat==null || upgrade) && !directTouched && best;
    }
    hlsException=key;
    if(streamPicked()) selectStream();
    const audio=option.audio==="Included"?"":option.audio+" audio";
    message=[option.height && option.height+"p","HLS","MP4",option.codec,
      option.height?audio:"Resolution and audio checked after download",option.hosts.join(", ")].filter(Boolean).join(" · ");
    if(option.partial) message+=" · Best confirmed so far";
    if(override) message+="\n"+(option.height?"Below minimum":"Unknown resolution")+" · Check to allow";
    if(option.gone) message+="\nThis playlist still uses a link that returned HTTP 410. Reload the page and start playback for fresh links. Check to try this one again.";
    if(!automatic && $("preallocate").checked) message+=" · Reserves space for each segment";
  }else if(option){
    $("checkHls").textContent="Check "+option.height+"p";
    message="Choose quality and audio, then check availability on "+option.hosts.join(", ")+".";
  }
  $("hlsSettings").hidden=!block?.setting;
  if(hlsRequest) message="Checking the stream…";
  else if(block || hlsError) message=(option?message+"\n":"")+(block?.message || hlsError);
  const hint=source.observed?"Seen during playback":source.preload?"Page preload":"";
  $("hlsInfo").dataset.tone=hlsRequest?"":block || hlsError || option?.gone?"error":hlsReady && !override?"measure":"pending";
  $("hlsInfo").textContent=(hlsReady?"":"HLS · ")+(hint?hint+" · player unconfirmed. ":"")+message;
  const next=nextPlayback();
  $("pickPlayback").hidden=disabled || !!block || !!option || next<0 || (source.observed && !hlsError);
  if(!$("pickPlayback").hidden) $("pickPlayback").textContent="Select Playback #"+(next+1);
}
click($("pickPlayback"),()=>{
  const next=nextPlayback();
  if($("pickPlayback").hidden || next<0 || location.href!==current) return;
  $("hlsSource").selectedIndex=next;
  chooseSource("playback");
  if(!autoEnabled()) $("reviewHls").focus();
});
click($("hlsSettings"),()=>{
  const setting=hlsBlock()?.setting;
  if(!setting) return;
  revealSetting(setting);
});
function permittedReview(){
  return !document.hidden && !panel.hidden && !suspended && page==="videos" &&
    current===location.href && online && $("rights").checked && snapshot?.settings.rights;
}
function visibleVideos(){return mode==="page" && permittedReview();}
function visibleReview(){return visibleVideos() && !$("hls").hidden;}
function candidates(evidence){
  const {primary,byPlayer,videos,sources}=evidence;
  const group=primary && byPlayer.get(primary);
  const streams=(group?.sources || sources.filter(s=>s.scope!=="source")).filter(s=>!s.ambiguous);
  const independent=primary?.currentSrc?.startsWith("blob:") && videos[0]?.best?.via==="Link";
  const row=group?.videos[0] || (!independent && videos.length===1 &&
    (!streams.length || streams.every(s=>s.scope==="page" && s.sameFiles))?videos[0]:null);
  const files=row?.best?[row.best,...row.alternates]:[];
  if(files.length || streams.length) return {row,files,streams,fallbackPage:evidence.fallbackPage,publicPage:evidence.publicPage,
    fallbackDone:evidence.fallbackDone,sourceListFailed:evidence.facts?.has("Source list unavailable")};
}

function audioRank(option,language){
  if(option.default) return 0;
  if(!option.automatic) return 3;
  const primary=value=>value?.toLowerCase().split("-")[0];
  return language && primary(language)===primary(option.language)?1:2;
}

const REVIEW_BUDGET_MS=40000;
// Another tab can occupy both helper slots. Only wait on a local admission
// refusal, before the helper has contacted a provider or consumed a choice.
async function sendReview(data,deadline,valid){
  for(let attempt=0;;attempt++){
    if(!valid() || !$("rights").checked || !snapshot?.settings.rights) throw new DOMException("Stopped","AbortError");
    const budgetMs=Math.floor(deadline-performance.now());
    if(budgetMs<=0) throw new DOMException("Review timed out","TimeoutError");
    const metrics=scanning?.collection?.metrics;
    if(metrics) metrics.reviewRequests++;
    try{return await send({version:3,approved:true,budgetMs,...data});}
    catch(error){
      const wait=error.issue?.retryAfterMs;
      if(error.issue?.reason==="page_delay" && Number.isInteger(wait) && wait>0 && wait<=30250){
        if(wait>=budgetMs || attempt>=32) throw new DOMException("Review timed out","TimeoutError");
        if(metrics) metrics.paceMs+=wait;
        await new Promise(resolve=>setTimeout(resolve,wait));
        continue;
      }
      if(error.issue?.status || error.message!=="Two media reviews in progress. Try again shortly") throw error;
      const delay=Math.floor(Math.random()*Math.min(2000,250*2**attempt));
      if(attempt>=32 || performance.now()+delay>=deadline)
        throw Object.assign(new Error("Review slots still busy. Try again after the other reviews finish."),{reviewBusy:true});
      if(!valid()) throw new DOMException("Stopped","AbortError");
      const message="Waiting for a review slot · Retry "+(attempt+1)+" in "+delay+" ms";
      console.debug("TubePocket",message);
      const previous=notices.videos;
      if(!busy) note(message,"videos");
      await new Promise(resolve=>setTimeout(resolve,delay));
      if(notices.videos?.text===message) note(previous?.text,"videos",previous?.tone);
    }
  }
}
// Confirm a baseline first. A later timeout must not erase a usable result.
// Each await is also a cancellation point before the next media request.
async function reviewBest(input,valid,{deadline=performance.now()+REVIEW_BUDGET_MS,trigger,selected,manual=false,preferred}={}){
  const {row,files,streams}=input;
  const heights=new Set(input.heights||[]);
  const requested=input.requested;
  for(const f of files) if(f.height) heights.add(f.height);
  for(const s of streams) if(s.height) heights.add(s.height);
  let best,stream,partial=false,failure,unavailable,allFailuresUnavailable=true;
  const check=()=>{
    if(!valid() || !$("rights").checked || !snapshot?.settings.rights) throw new DOMException("Stopped","AbortError");
  };
  async function request(data){
    const reply=await sendReview(data,deadline,valid);
    check();
    return reply;
  }
  function failed(error,stream=false){
    const {status,reason}=error.issue||{};
    if(reason==="server_wait" || [401,403,407,429,451,503].includes(status)) throw error;
    check();
    if(error.reviewBusy && !best || error.offline || reason==="cancelled") throw Object.assign(error,{status});
    if(error.reviewBusy || error.name==="TimeoutError" || ["request_failed","request_timeout","expired"].includes(reason) || status===412 || status>=500)
      partial=true;
    failure=error;
    allFailuresUnavailable&&=settledSourceFailure(error,stream);
  }
  for(const file of files){
    if(file.height && (requested && requested!==file.height || best && !better(file,best))) continue;
    try{
      const measured=await request({op:"reviewDirect",id:row.info.id,url:file.url,measure:!file.height && !!snapshot.discovery});
      if(measured.height) file.height=measured.height;
      if(file.height) heights.add(file.height);
      if(requested && file.height!==requested) continue;
      if(!best || better(file,best)) best={...file};
      if(!snapshot.discovery || !files.some(f=>!f.height)) break;
    }catch(error){failed(error);}
  }
  for(const source of streams){
    if(!snapshot.hls) break;
    if(performance.now()>=deadline){
      partial=true;
      failure=new DOMException("Review timed out","TimeoutError");
      break;
    }
    const start=performance.now();
    const share=trigger && sharedPage===current && canShareOrigin();
    const retryOrigin=retrySite(source,trigger);
    const masterId=source.masterId;
    const base={op:"reviewHls",id:source.info.id,pageOrigin:share?pageOrigin:undefined,
      retryOrigin,retry410:!!retryOrigin && snapshot.hlsRetry410 || false};
    async function read(option){
      const variant=!!option;
      const data=variant?{choice:option.choice,rendition:option.rendition}:
        {url:source.url,height:source.height||null,id:masterId?source.previousId:base.id,masterId};
      const log=(fields,retries412=0)=>{
        if(!trigger) return;
        const height=option?.height||source.height||null;
        // A fallback lookup can check a fresh URL outside the page menu.
        // Omit its optional menu position instead of logging an invalid zero.
        const index=hlsSources.findIndex(s=>s.url===source.url);
        lastCheck={height,playback:source.observed,preload:source.preload,
          source:index<0?undefined:index+1,
          trigger,autoHls:autoEnabled(),retryHls:retryEnabled(),reserveDisk:$("preallocate").checked,
          shareOrigin:!!(share || retries412 || option?.sharedHosts?.length),
          variant:variant?option.index+1:undefined,elapsedMs:Math.round(performance.now()-start),retries412,...fields};
        recordDebug(debugSession,variant?"check_quality":"check_source",lastCheck);
      };
      try{
        const {options,retries412}=await request({...base,...data,measure:!!source.measure});
        const first=options[0];
        log({result:first.segments?"ready":"qualities",gone:first.gone,
          heights:[...new Set(options.map(o=>o.height).filter(Boolean))],segments:first.segments||undefined},retries412);
        return options;
      }catch(error){
        if(valid()) log(debugFailure(error),error.issue?.retries412);
        throw error;
      }
    }
    try{
      const options=selected?[selected]:await read();
      const master=!options[0].segments;
      if(masterId) base.id=master?masterId:source.previousId;
      const info={...source.info,id:base.id};
      const menu=master?(selected?hlsOptions:options):[];
      if(!selected) options.forEach((o,index)=>Object.assign(o,{index,audioRank:audioRank(o,info.language)}));
      const result={source,info,menu,master};
      if(manual && master && !selected && !preferred && !autoEnabled()) return {stream:result};
      const ordered=ranked([...options]);
      const prior=preferred && ordered.find(o=>Array.isArray(preferred)?
        JSON.stringify([o.audio,o.language])===JSON.stringify(preferred):o.rendition===preferred);
      if(prior) ordered.unshift(...ordered.splice(ordered.indexOf(prior),1));
      for(const option of ordered) if(option.height) heights.add(option.height);
      for(const option of ordered){
        if(requested && option.height && option.height!==requested) continue;
        // An unlabeled master variant can outrank the baseline after probing.
        const measure=master && source.measure && !option.height;
        if(best && !measure && !better(option,best)){
          stream??=result;
          continue;
        }
        try{
          const ready=master?(await read(option))[0]:option;
          if(ready.height) heights.add(ready.height);
          if(requested && ready.height!==requested) continue;
          if(measure && best && !better(ready,best)) continue;
          if(ready.gone && !manual){
            unavailable??={...result,ready};
            continue;
          }
          best={...option,...ready,preference:option.rendition,kind:"hls",ext:"mp4",url:source.url};
          stream={...result,ready:best,check:lastCheck};
          if(!master || !source.measure || !ordered.some(o=>!o.height)) break;
        }catch(error){
          failed(error,true);
          if(error.issue?.reason==="expired") throw error;
        }
      }
    }catch(error){
      failed(error,true);
      if(error.issue?.status===412 || error.issue?.reason==="expired") break;
    }
  }
  input.heights=[...heights].sort((a,b)=>b-a);
  // Share the original deadline across discovery and all media probes. A
  // failed optional lookup cannot invalidate an already confirmed rendition.
  if(!manual && input.fallbackPage && (!best || !requested && !meetsMinimum(best)) &&
      !unavailable && !(failure?.issue?.status>=500) && failure?.issue?.status!==412 && performance.now()<deadline){
    check();
    const page=input.fallbackPage;
    input.fallbackPage=null;
    input.fallbackDone=true;
    try{
      const extra=await publicPlayer(page,valid,deadline,true);
      check();
      let retry=candidates(extra);
      if(retry && input.savedId) retry=await bindSavedIdentity(retry,input.savedId);
      if(retry && inputInfo(retry).id===inputInfo(input).id && inputInfo(retry).sourceId===inputInfo(input).sourceId){
        const known=new Set([...files,...streams].map(f=>f.url));
        const fresh={...retry,files:retry.files.filter(f=>!known.has(f.url)),
          streams:retry.streams.filter(f=>!known.has(f.url)),requested,heights:input.heights};
        if(fresh.files.length || fresh.streams.length){
          const next=await reviewBest(fresh,valid,{deadline,trigger});
          Object.assign(input,combineEvidence(retry,input),{heights:fresh.heights,fallbackPage:null});
          if(!best || better(next.best,best)) return next;
        }
      }
    }catch(error){
      if(!best && !failure || error.issue?.reason==="identity") throw error;
      failed(error);
    }
  }
  if(!best && unavailable && trigger && !input.unified) return {stream:unavailable};
  if(!best){
    if(failure) throw Object.assign(failure,{
      sourceUnavailable:allFailuresUnavailable && !partial && !(streams.length && !snapshot.hls)
    });
    throw new Error(requested?requested+"p unavailable":"No available source");
  }
  best.partial=partial || !!input.sourceListFailed;
  best.checkedAt=performance.now();
  if(!requested || !input.confirmedBest || best.height>=input.confirmedBest.height) input.confirmedBest=best;
  return {best,stream};
}

function showChoice(input,{best,stream}){
  if(input.unified && best){
    const row=rows.find(row=>row.info.id===inputInfo(input).id);
    if(row){
      Object.assign(row,batchChoice(input,{best,stream}),{error:"",sourceUnavailable:false});
      matchHistory(row);
    }
    return;
  }
  if(stream){
    const {source,menu,info,ready,master}=stream;
    $("hlsSource").selectedIndex=hlsSources.findIndex(s=>s.url===source.url);
    if(source.masterId){
      playbackMaster=master?source.url:"";
      hlsSource().info.id=info.id;
    }
    hlsReady=ready;
    hlsUnavailable=false;
    if(stream.check) lastCheck=stream.check;
    hlsOptions=menu;
    $("hlsVariant").replaceChildren(...menu.map((_,i)=>new Option("",String(i))));
    if(menu.length) $("hlsVariant").selectedIndex=ready?.index||0;
    if(ready) ready.winner=!manualStream;
  }
  const row=rows.find(r=>r.info.id===input.row?.info.id);
  if(row && best && !directTouched){
    if(best.kind==="hls") row.checked=false;
    else{
      row.best=best;
      row.alternates=input.files.filter(f=>f.url!==best.url);
      row.checked=(row.saved==null || row.upgrade) && !row.conflict;
      row.error="";
      row.sourceUnavailable=false;
    }
  }
}

function autoCheck(){
  if(!pageInput || !mayDiscover() || hlsRequest || manualStream || inQueue.has(singleId)) return;
  // A DOM scan can finish before the first status response. Let the public
  // lookup establish which player belongs to this page before checking it.
  if(snapshot.discovery && pageInput.awaitingDiscovery) return;
  reviewHls(false,"automatic");
}
async function reviewHls(variant,trigger="button"){
  const source=hlsSource(),href=current,manual=trigger!=="automatic";
  if(hlsRequest || !visibleVideos() || busy || (manual && !source)) return;
  const selected=variant?hlsOptions[$("hlsVariant").selectedIndex]:null;
  const input=manual?{files:[],streams:[source]}:pageInput;
  if(!input.files.length && !snapshot.hls) return;
  if(manual) manualStream=true;
  fixedRendition=!!selected;
  if(!variant) clearHls();
  autoChecked=true;
  const request=hlsRequest={};
  let updateCards=false;
  const valid=()=>hlsRequest===request && location.href===href && visibleVideos() && (manual || !directTouched);
  selection();
  try{
    const deadline=performance.now()+REVIEW_BUDGET_MS;
    let result;
    try{result=await reviewBest(input,valid,{trigger,selected,manual,deadline});}
    catch(error){
      if(!selected || error.issue?.reason!=="expired") throw error;
      result=await reviewBest(input,valid,{trigger,manual,preferred:selected.rendition,deadline});
    }
    if(!valid()) return;
    updateCards=true;
    showChoice(input,result);
    if(input.streams.length && !input.unified) await inspectSingle();
  }catch(error){
    if(valid()){
      updateCards=true;
      hlsError=error.message;
      hlsUnavailable=settledSourceFailure(error);
      if(error.issue?.status===412){
        if(!sharedPage && canShareOrigin() && !retryEnabled()) hlsError+=" To retry with the site name, enable Share below.";
        if(!hlsSources.some(item=>item.observed)) hlsError+=" Redetect can look for other streams during playback.";
      }
      const row=rows.find(r=>r.info.id===inputInfo(input)?.id);
      if(row && !row.best?.checkedAt){
        row.checked=false;
        row.error=hlsError;
        row.sourceUnavailable=hlsUnavailable && !manual;
      }
    }
  }finally{
    if(hlsRequest===request){
      hlsRequest=null;
      // An ignored reply after switching tabs must not replace an open Videos card.
      if(updateCards) draw();
      else selection();
    }
  }
}
click($("reviewHls"),()=>reviewHls(false));
click($("checkHls"),()=>reviewHls(true));
function chooseSource(trigger){
  fixedRendition=false;
  manualStream=true;
  clearHls();
  logChoice("choose_source",{trigger});
  if(autoEnabled()) reviewHls(false,trigger);
  selection();
}
$("hlsSource").onchange=evt=>{if(evt.isTrusted) chooseSource("menu");};
$("hlsVariant").onchange=evt=>{
  if(!evt.isTrusted) return;
  manualStream=true;
  hlsReady=hlsException=lastCheck=null;
  $("selectHls").checked=false;
  hlsError="";
  hlsUnavailable=false;
  logChoice("choose_quality",{trigger:"quality"});
  if(autoEnabled()) reviewHls(true,"quality");
  selection();
};
function pageControls(){
  const local=mode==="page" && !autoStarted && $("scan").hidden;
  const full=$("reviewAllVideos");
  full.hidden=snapshot?.settings?.skipSavedPlaylistVideos!==true || mode!=="page" || !playlistPage(location);
  full.disabled=busy || mergedReview || !!playlistLookup || !!stoppedReview || !online || !$("rights").checked ||
    !snapshot?.settings.rights || snapshot.reviewRecovery && reviewDraftBlocks();
  monitorPlayback(local);
  $("redetect").hidden=$("detection").hidden=!local;
  $("redetect").disabled=busy || mergedReview;
  $("player").hidden=!local || !$("wide").checked || !$("player").textContent;
  showHls(local);
  const stream=liveSavedReview();
  if(stream) showSavedReviewChoices(stream);
  if(local && !autoChecked && pageInput && mayDiscover()) queueMicrotask(autoCheck);
}
// Queue position follows the live order, including running and paused jobs.
// Keep navigation separate from submission even if a poll changes the footer.
let inQueue=new Map();
function pageJob(){
  if(!online || busy || mode!=="page" || autoStarted || current!==location.href) return;
  const ids=new Set([...rows,...hlsSources].filter(row=>!reviewDismissed(row)).map(row=>row.info.id));
  const matches=[...inQueue.values()].filter(job=>ids.has(job.id));
  if(matches.length===1) return matches[0];
}
function queuedButton(job){
  const button=$("viewQueued");
  button.hidden=!job;
  if(!job) return;
  const position=[...inQueue.values()].indexOf(job)+1;
  const state=["Queued","Paused","Downloading"].includes(job.state)?job.state:"In progress";
  $("queuedLabel").textContent=state+" · "+position+" of "+inQueue.size;
  const size=job.total?units(job.received)+" / "+units(job.total):job.received?units(job.received)+" received":"";
  $("queuedSize").textContent=size;
  $("queuedSize").hidden=!size;
}
click($("viewQueued"),()=>{
  const job=pageJob();
  if(!job || $("viewQueued").hidden) return;
  switchPanel("jobs",job.ticket);
  reveal(job.ticket);
});
function reviewAccessIssue(){
  return !online?"Connect to the helper.":!$("rights").checked || !snapshot?.settings.rights?
    "Confirm permission in Settings → Connection & permissions.":"";
}
function readyForDownload(row){
  if(row.checking || !row.checked || !eligible(row) || routing() && !row.route?.selected) return false;
  // A progressive request remains subject to these checks even if collection
  // finishes during a checkpoint. Never infer consent to upgrade or to skip
  // an outstanding comparison from a card's initial check mark.
  if(row.upgrade || row.conflict || reviewClassification(row)!=="new") return false;
  return !snapshot.settings.compareFolders?.length || row.ignoreFolderMatches ||
    !row.incompleteCoverage && comparedInputs.get(row)===comparisonInput(row);
}
function selection() {
  pageControls();
  stoppedReviewControls();
  if(snapshot?.reviewRecovery) reviewDraftControls();
  const available=rows.filter(eligible);
  const chosen=available.filter(r=>r.checked);
  const stream=streamPicked(),hasStream=!$("hls").hidden;
  const queued=!chosen.length && !stream && pageJob();
  queuedButton(queued);
  $("save").hidden=!!queued || (!rows.length && !hasStream);
  const direct=chosen.length===1?"1 direct file":chosen.length+" direct files";
  $("save").textContent=rows.length===1 && !hasStream && chosen.length && chosenFile(chosen[0]).height?
    "Download "+chosenFile(chosen[0]).height+"p":"Download "+(stream?(hlsReady.height?hlsReady.height+"p HLS":"HLS"):
    !chosen.length?"selected":hasStream?direct:chosen.length);
  const collection=scanning?.collection;
  if((!busy || collection) && !reviewTagBusy && permittedReview()) reviewDestinations();
  compareReview();
  // Older helpers expose advisory matches without any way to inspect them.
  const coordinated=snapshot?.reviewRecovery && snapshot.candidateInspection!==undefined;
  const ready=collection?chosen.filter(readyForDownload):coordinated?chosen.filter(requestReady):chosen;
  if(collection || ready.length && ready.length<chosen.length) $("save").textContent="Download "+ready.length+" ready";
  const unresolved=routing() && (stream?[hlsRow]:chosen).some(row=>!row?.route?.selected);
  const accessIssue=reviewAccessIssue();
  const checkingSource=!collection && rows.some(row=>row.checking);
  const downloadIssue=accessIssue || (submitting || busy && !collection || reviewTagBusy || hlsRequest || checkingSource?
    "Wait for the current check or submission to finish.":
    !$("pattern").checkValidity()?"Correct the filename pattern under Actions → Filename pattern.":
    !snapshot?.destination?.path?"Choose a writable folder under "+settingPath("folder")+".":
    !ready.length && unresolved?"Choose a destination on each selected card or use Actions → Resolve destination conflicts.":
    collection && !ready.length?"Waiting for eligible selections. Finish or stop review to approve upgrades.":
    coordinated && (stream?!requestReady(hlsRow):chosen.length && !ready.length)?
      "Finish the checks or request a download to continue after review.":
    !(stream?hlsSelection():ready).length?"Select a file or check the quality on its card.":"");
  if(collection && !downloadIssue && !document.hidden && !panel.hidden && reviewFilter!=="upgrades")
    collection.metrics.firstReadyMs??=performance.now()-collection.started;
  $("save").disabled=!!downloadIssue;
  if(reviewFilter!=="upgrades") controlHelp("saveHelp",$("save").hidden?"":downloadIssue);
  const reason=privateWindow()?"Collect tabs requires a normal Firefox window. Private tabs are excluded.":
    snapshot?.reviewRecovery && reviewDraftBlocks()?"Resume or discard the saved review first.":
    !tabSupport && !snapshot?.discovery?"Connect the updated helper to collect tabs.":"";
  $("collect").hidden=mode==="tabs";
  $("collect").disabled=busy || !!reason;
  $("collect").title=reason || "Collect videos from normal Firefox windows";
  $("collectHelp").hidden=!reason;
  if($("collectHelp").textContent!==reason) $("collectHelp").textContent=reason;
  $("backToPage").hidden=mode==="page" && !mergedReview;
  $("backToPage").disabled=busy;
  $("refreshTabs").hidden=mode!=="tabs" || !!stoppedReview;
  $("refreshTabs").disabled=busy;
  $("tabHelp").hidden=mode!=="tabs" || !!snapshot?.discovery;
  $("pasteGroup").disabled=busy || !!(snapshot?.reviewRecovery && reviewDraftBlocks());
  reviewTagControls();
  const resume=snapshot?.reviewRecovery && reviewDraftBlocks() && !!reviewDraft.pending;
  const savedQueueIssue=accessIssue || (busy || reviewTagBusy || hlsRequest || inspectingCopies>0 || bulkCheck?.running?
    "Wait for the current review to finish.":snapshot?.reviewRecovery && !resume && reviewDraftBlocks()?
    reviewDraft.error || "Checking for a saved review…":"");
  $("reviewPending").hidden=!!snapshot?.queueRecovery;
  $("reviewPending").disabled=!!savedQueueIssue || $("reviewPending").hidden;
  const pendingCount=snapshot?.pending?.length;
  if(pendingCount){
    const label=resume?"Resume review":"Open saved choices in Videos ("+pendingCount+")";
    if($("reviewPending").textContent!==label) $("reviewPending").textContent=label;
  }
  controlHelp("pendingHelp",pendingCount && !snapshot?.queueRecovery?savedQueueIssue || (resume?
    "Resume in Videos to restore your choices and check which downloads are already queued. Nothing new starts until you confirm.":""):"");
  $("clearPending").disabled=busy || !online;
  for(const btn of $("results").querySelectorAll(".loadDetails"))
    btn.disabled=busy || !online || !$("rights").checked || !snapshot?.settings.rights;
  const retryLocked=busy || reviewTagBusy || !online || !autoEnabled() || !$("rights").checked ||
    !snapshot?.settings.rights || !!bulkCheck?.running || inspectingCopies>0 || !!hlsRequest || rows.some(row=>row.checking);
  for(const btn of $("results").querySelectorAll(".recheckQuality")) btn.disabled=retryLocked;
  for(const btn of $("results").querySelectorAll(".retrySource")) btn.disabled=retryLocked;
  for(const button of $("results").querySelectorAll(".applySavedChoice"))
    button.disabled=busy || reviewTagBusy || button.dataset.available!=="true";
  for(const row of rows) if(row.forget){
    const pending=snapshot?.pending||[];
    const present=pending.some(item=>item.id===row.recovery.id && item.height===row.recovery.height);
    row.forget.disabled=busy || !online || !forgetOperation(row);
    row.forgetHelp.textContent=!online?"Connect to the helper to forget this choice.":
      !present?"This saved choice is no longer in the queue.":
      !forgetOperation(row)?"Restart the updated helper when idle to forget one of multiple saved choices.":"";
    row.forgetHelp.hidden=!row.forgetHelp.textContent;
  }
  showCleanup();
  const known=stream?[]:ready.filter(row=>chosenFile(row).sizeBytes>0);
  const unknown=(stream?1:ready.length)-known.length;
  const size=known.reduce((sum,row)=>sum+chosenFile(row).sizeBytes,0);
  $("batchSize").hidden=$("save").hidden || (!unknown && !known.length);
  $("batchSize").textContent=[known.length && "Est. "+units(size),
    unknown && unknown+(known.length?" unknown":unknown===1?" size unknown":" sizes unknown")].filter(Boolean).join(" + ");
  $("destination").hidden=$("batchSize").hidden || !snapshot?.destination.path || routing();
  const folder=snapshot?.destination.path||"";
  $("destination").title=folder;
  $("destination").textContent="Save to "+(folder.split("/").pop()||folder);
  showBulkActions();
  showExceptions();
  loadCardThumbnails();
  return ready;
}

let reviewFilter="all",undo=[],comparisonKey="",comparisonTimer,comparisonRun=0,folderListKey;
const reviewFilters={all:["filterAll","All"],upgrades:["filterUpgrades","Upgrades"],
  current:["filterCurrent","Up to date"],attention:["filterExceptions","Needs attention"],selected:["filterSelected","Selected"]};
let comparedRows=[],pendingComparison,comparisonTask,indexingFolders=false;
const reviewUpgradeChoices=new Map();
const comparedInputs=new WeakMap();
function comparisonInput(row){
  const {site,id,title,author,sourceId,multiple}=row.info??{};
  return JSON.stringify([row.names,site,id,title,author,sourceId,multiple]);
}
// Only a successful availability check can raise the target. Menu labels may be
// higher, and selecting a lower ordinary download must not erase that check.
function upgradeTarget(row){
  const earlier=row.input?.confirmedBest;
  const best=earlier && (!row.best || earlier.height>row.best.height) && !goneFile(earlier)?earlier:row.best;
  return meetsMinimum(best) && !goneFile(best)?best:undefined;
}
function upgradeView(row){
  const best=upgradeTarget(row);
  if(!best || row===hlsRow || best===chosenFile(row)) return row;
  return {...row,best,quality:best.height,fileChoice:best.url,override:null};
}
function duplicateEvidence(row){
  const file=upgradeTarget(row),prior=priorFor(row.info);
  const hits=row.ignoreFolderMatches?[]:row.folderCandidates||[];
  const disk=row.ignoreFolderMatches?undefined:confirmedQuality(row);
  const history=prior?.id===row.info.id && !prior.unknown && !prior.ambiguous && !row.info.multiple &&
    (!prior.sourceId || prior.sourceId===row.info.sourceId) && Number.isInteger(prior.highest) &&
    prior.highest>0 && !row.previousIds?.some(id=>savedAt(id)!=null)?prior.highest:undefined;
  if(!file) return {kind:"attention",text:"Check the video quality or source"};
  const stale=hits.map(hit=>candidateReview(row,hit).stale).filter(Boolean);
  if(stale.length && !disk){
    const lower=stale.some(({data,confirmed})=>(data.exact || confirmed) && data.quality<file.height);
    return {kind:lower?"upgrades":"attention",text:"File review expired. Review upgrades to recheck the affected copies."};
  }
  if(disk && disk>=file.height)
    return {kind:"current",disk,text:disk+"p on disk · Best available "+file.height+"p"};
  if(!row.ignoreFolderMatches && (row.folderOverflow || row.incompleteCoverage))
    return {kind:"attention",text:"Folder checks incomplete"};
  if(hits.some(hit=>candidateReview(row,hit).error))
    return {kind:"attention",text:"Check the file issues under Folder candidates"};
  if(disk){
    const difference=history && history!==disk?" · History shows "+history+"p":"";
    const needCheck=hits.some(hit=>hit.quality && !candidateReview(row,hit).data);
    return {kind:"upgrades",disk,text:disk+"p on disk · "+file.height+"p available"+difference+
      (needCheck?" · Check quality before approving":"")};
  }
  if(hits.length || !row.ignoreFolderMatches && row.match)
    return {kind:"attention",text:hits.some(hit=>candidateReview(row,hit).data)?
      "Confirm which files belong to this video":"Check duplicate quality to compare this match"};
  if(history) return {kind:history>=file.height?"current":"upgrades",history,
    text:history+"p in history · Best available "+file.height+"p"};
  return prior || row.saved!=null?{kind:"attention",text:"Previous quality or identity is uncertain"}:{kind:"new"};
}
function reviewClassification(row){
  return duplicateEvidence(row).kind;
}
function competingPaths(items){
  const owners=new Map(),shared=new Set();
  for(const row of items) for(const hit of row.folderCandidates||[]){
    const key=tagKey(row);
    if(owners.has(hit.path) && owners.get(hit.path)!==key) shared.add(hit.path);
    owners.set(hit.path,key);
  }
  return shared;
}
function confirmableMatches(items){
  const shared=competingPaths(items);
  const matches=[];
  for(const row of items){
    if(row.ignoreFolderMatches || row.error || row.conflict || row.queued) continue;
    for(const hit of row.folderCandidates||[]){
      const state=candidateReview(row,hit);
      if(hit.token && !hit.quality && !shared.has(hit.path) && state.data?.quality>0 &&
         !state.confirmed && !state.data.exact && !state.data.blocked)
        matches.push({row,hit,state,data:state.data});
    }
  }
  return matches;
}
function reviewIssue(row){
  if(row.error || row.issue) return ["Unavailable source",1];
  if(row.deferred) return ["Load details",1];
  if(row.conflict) return ["Video identity needs confirmation",1];
  if(routing() && row.route?.options?.length>1 && !row.route.selected) return ["Choose a download destination",1];
  if(row.route?.error) return [row.route.error,1];
  if(row.queued) return ["Already queued",3];
  if(!row.info?.title || !row.info?.id) return ["Video identity unavailable",1];
  if(!upgradeTarget(row)) return ["Check the video quality or source",1];
  return null;
}
function showExceptions(){
  const focused=shadow.activeElement,counts={all:rows.length,upgrades:0,current:0,attention:0,selected:0};
  let hidden=0;
  for(const row of rows){
    if(row.matchReason==="embedded") showFolderHint(row);
    const issue=reviewIssue(row),evidence=issue?null:duplicateEvidence(row);
    const classification=issue?"attention":evidence.kind;
    if(Object.hasOwn(counts,classification)) counts[classification]++;
    row.attentionRank=issue?.[1] || (classification==="attention"?(row.match || row.incompleteCoverage?2:3):0);
    if(!row.card) continue;
    const checked=!!row.check?.checked;
    row.card.hidden=reviewFilter==="selected"?!checked:reviewFilter!=="all" && reviewFilter!==classification;
    if(row.dismissUnavailable){
      row.dismissUnavailable.hidden=!canDismissUnavailable(row);
      row.dismissUnavailable.disabled=!!reviewEditIssue();
    }
    const reason=row.reviewIssue;
    if(reason){
      const text=issue?(!row.error && !row.deferred && !row.queued?issue[0]:""):evidence.text||"";
      reason.hidden=!text;
      if(reason.textContent!==text) reason.textContent=text;
    }
    if(checked){
      counts.selected++;
      if(row.card.hidden) hidden++;
    }
  }
  const hasStream=!$("hls").hidden,selectedStream=streamPicked();
  let streamFilter="new";
  if(hasStream){
    if(hlsError || hlsBlock() || hlsReady && reviewIssue(hlsRow)) streamFilter="attention";
    else if(hlsReady) streamFilter=reviewClassification(hlsRow);
    if(Object.hasOwn(counts,streamFilter)) counts[streamFilter]++;
    counts.all++;
  }
  const streamHidden=reviewFilter==="selected"?!selectedStream:reviewFilter!=="all" && reviewFilter!==streamFilter;
  $("hls").classList.toggle("reviewFiltered",streamHidden);
  if(selectedStream){
    counts.selected++;
    if(streamHidden) hidden++;
  }
  const links=renderAttentionLinks();
  counts.all+=links;
  counts.attention+=links;
  for(const [filter,[id,label]] of Object.entries(reviewFilters)){
    const button=$(id),text=label+" ("+counts[filter]+")";
    if(button.textContent!==text) button.textContent=text;
    button.setAttribute("aria-pressed",String(reviewFilter===filter));
  }
  const filterButton=$("reviewFilterButton"),filterLabel=$(reviewFilters[reviewFilter][0]).textContent+" ▾";
  if(filterButton.textContent!==filterLabel) filterButton.textContent=filterLabel;
  filterButton.disabled=!counts.all && !latestDismissal && reviewFilter==="all";
  $("emptyFilter").hidden=reviewFilter==="all" || !!counts[reviewFilter];
  $("reviewSelection").hidden=!rows.length && !hasStream;
  $("showSelected").hidden=!counts.selected;
  const countText=counts.selected+" selected";
  if($("count").textContent!==countText) $("count").textContent=countText;
  const message=reviewFilter==="upgrades"?"Review upgrades uses its own selection.":
    hidden?hidden+" selected "+(hidden===1?"video is":"videos are")+" hidden by this filter.":"";
  controlHelp("exceptionSummary",message);
  const fresh=visibleBulkRows();
  $("pick").hidden=reviewFilter==="upgrades" || (hasStream && rows.length<=1) || !rows.some(row=>!row.card?.hidden);
  $("all").disabled=!fresh.length || selectedStream;
  $("all").checked=fresh.length>0 && fresh.every(row=>row.checked);
  $("all").indeterminate=!$("all").checked && fresh.some(row=>row.checked);
  const selectLabel="Select visible ("+fresh.length+")";
  if($("allLabel").textContent!==selectLabel) $("allLabel").textContent=selectLabel;
  showDismissalActions();
  const matches=checkedFolderMatches().length;
  reviewAction("skipMatches",matches,reviewEditIssue() || (!matches?"Check a visible video with a comparison-folder match and no saved history.":""),
    "Unchecks visible comparison-folder matches with no saved history.");
  $("undoMatches").hidden=!undo.length || selectedStream;
  const conflicts=routing()?destinationGroups(readyTagRows()).reduce((n,group)=>n+group.members.length,0):0;
  reviewAction("resolveConflicts",conflicts,reviewAccessIssue() || reviewEditIssue() ||
    (!routing()?"Set up tag routing under Settings → Folders & filenames.":
    !conflicts?"Overlapping tag routes will appear here when a video needs a folder choice.":""),
    "",conflicts?{kind:"required",label:"Action required · "+conflicts+" "+(conflicts===1?"video":"videos")}:null);
  reviewAction("editFilename",null,"",$("pattern").validationMessage);
  orderReviewCards();
  if(focused?.closest("article")?.hidden || focused?.closest("#hls") && streamHidden)
    filterButton.focus({preventScroll:true});
}
function reviewEditIssue(){
  return busy || reviewTagBusy?"Wait for review work to finish.":"";
}
function presentAction(button,feedback,issue,detail="",state){
  button.classList.add("actionButton");
  if(feedback.id) button.setAttribute("aria-describedby",feedback.id);
  button.disabled=!!issue;
  const kind=state?.kind || (issue?"unavailable":"");
  const status=state?.label;
  const unavailable=!!issue && kind!=="running";
  const description=kind==="running"?detail:issue || detail;
  const stamp=JSON.stringify([kind,status,unavailable,description]);
  if(feedback.actionStamp===stamp) return;
  feedback.actionStamp=stamp;
  button.dataset.actionState=feedback.dataset.actionState=kind;
  feedback.className="actionFeedback";
  const labels=[];
  if(status){
    const label=el("strong",status);
    if(kind==="destructive") label.replaceChildren(el("span","⚠ ","symbol"),status);
    label.className="actionStatus";
    labels.push(label);
  }
  if(unavailable){
    const label=el("span","(Unavailable)");
    label.className="actionUnavailable";
    labels.push(label);
  }
  feedback.replaceChildren(...labels,description);
  feedback.hidden=!(status || unavailable || description);
}
function actionCount(button,count){
  const base=button.dataset.label ||= button.textContent;
  const label=count==null?base:base+" ("+count+")";
  if(button.textContent===label) return;
  if(count==null){button.textContent=base;return;}
  const badge=el("span","("+count+")");
  badge.className="actionCount";
  button.replaceChildren(base+" ",badge);
}
function reviewAction(id,count,issue,help="",state){
  const button=$(id);
  actionCount(button,count);
  presentAction(button,$(id+"Help"),issue,help,state);
}
function visibleBulkRows(){
  return rows.filter(row=>row.card && !row.card.hidden && bulkReady(row));
}
function orderReviewCards(){
  const results=$("results"),focused=shadow.activeElement;
  const ordered=rows.filter(row=>row.card).sort((a,b)=>
    (reviewFilter==="attention"?Number(a.card.hidden)-Number(b.card.hidden) || a.attentionRank-b.attentionRank:0) ||
    Number(!!a.mergedAddition)-Number(!!b.mergedAddition) ||
    (a.reviewOrder!=null && b.reviewOrder!=null?a.reviewOrder-b.reviewOrder:
    !a.mergedAddition && (Number(b.check.checked)-Number(a.check.checked) || Number(b.saved!=null)-Number(a.saved!=null))));
  let next=results.firstElementChild;
  if(next===$("hls")) next=next.nextElementSibling;
  for(const {card} of ordered){
    if(card===next) next=next.nextElementSibling;
    else results.insertBefore(card,next);
  }
  if(focused && focused!==shadow.activeElement && results.contains(focused) && !focused.closest("article")?.hidden){
    focused.focus({preventScroll:true});
    focused.scrollIntoView({block:"nearest"});
  }
}
for(const [filter,[id]] of Object.entries(reviewFilters)) click($(id),()=>{
  reviewFilter=filter;
  $("videoList").scrollTop=0;
  selection();
});
click($("showSelected"),()=>{
  reviewFilter="selected";
  selection();
  const list=$("videoList"),card=$("results").querySelector("article:not([hidden],.reviewFiltered)");
  if(card){
    list.scrollIntoView({block:"nearest"});
    list.scrollTop+=card.getBoundingClientRect().top-list.getBoundingClientRect().top;
    const check=card.querySelector("input[type=checkbox]:checked:enabled");
    if(check) check.focus({preventScroll:true});
    else{
      card.tabIndex=-1;
      card.focus({preventScroll:true});
    }
  }
});

const dismissedReviewKeys=new Set(),unavailableReviewPages=new Map();
let latestDismissal;
const reviewDismissed=row=>dismissedReviewKeys.has(tagKey(row));
function canDismissLow(row){
  // A partial check still has a best known height. Never hide a higher
  // confirmed option just because the picker is set to a smaller one.
  if(hlsRequest || row.checking || row.queued || row.error || row.issue || row.deferred || row.check?.checked) return false;
  if(!row.info?.id || !(row.best?.height>0) || goneFile(row.best) || !$("minimum").validity.valid || upgradeTarget(row)) return false;
  if(row===hlsRow) return hlsReady && !hlsError && !hlsBlock() && !streamPicked() &&
    !hlsReady.gone && (!fixedRendition || reviewedHeight()<$("minimum").valueAsNumber);
  return true;
}
function canDismissCurrent(row){
  if(row===hlsRow && (!hlsReady || hlsError || hlsBlock())) return false;
  return !reviewIssue(row) && reviewClassification(row)==="current";
}
function hasReviewAlternative(row){
  return [row.best,...row.alternates||[]].some(file=>file?.url && !goneFile(file)) ||
    !!row.input?.heights?.length;
}
function canDismissUnavailable(row){
  if(!row.sourceUnavailable || !row.info?.id || reviewDismissed(row) || hlsRequest ||
      row.checking || row.deferred || row.queued || inQueue.has(row.info.id)) return false;
  if(row===hlsRow && (hlsBlock() || hlsReady || hlsOptions.length || hlsSources.length>1)) return false;
  const key=tagKey(row);
  if(hlsRow && row!==hlsRow && tagKey(hlsRow)===key &&
      (hlsReady || hlsOptions.length || !hlsUnavailable)) return false;
  return !row.best?.checkedAt && !row.alternates?.length && !row.input?.heights?.length &&
    !rows.some(other=>other!==row && tagKey(other)===key &&
      (other.checking || other.deferred || hasReviewAlternative(other)));
}
const dismissalRules={
  dismissCurrent:[canDismissCurrent,"Check available qualities and compare folders to find up-to-date videos."],
  dismissLow:[canDismissLow,"Check quality and leave below-minimum videos unchecked."],
  dismissQueued:[row=>online && inQueue.has(row.info?.id),"Queue a video to dismiss it from this review."],
  dismissUnavailable:[canDismissUnavailable,"Unavailable videos appear here after their source checks finish."]
};
function dismissalTargets(id,target){
  const [rule]=dismissalRules[id];
  const matches=row=>(!target || target===row || id==="dismissUnavailable" && tagKey(target)===tagKey(row)) && rule(row);
  const removed=rows.filter(matches);
  const streamRow=hlsRow && !$("hls").hidden && matches(hlsRow)?hlsRow:null;
  const stream=streamRow?tagKey(streamRow):null;
  const keys=new Set(removed.map(tagKey));
  if(stream) keys.add(stream);
  return {removed,stream,streamRow,keys};
}
function showDismissalActions(){
  for(const [id,[,emptyHelp]] of Object.entries(dismissalRules)){
    const {keys}=dismissalTargets(id);
    const issue=reviewEditIssue() || (id==="dismissLow" && !$("minimum").validity.valid?
      "Fix the minimum resolution in Settings → Video quality & review.":!keys.size?emptyHelp:"");
    const help=id==="dismissLow"?"Only unchecked videos below "+$("minimum").value+"p.":
      id==="dismissQueued"?"Includes waiting, paused and active downloads.":"";
    reviewAction(id,keys.size,issue,help);
  }
  $("undoDismissal").hidden=!latestDismissal;
  const undoLimit=rows.length+(latestDismissal?.rows.length||0)>reviewLimit();
  $("undoDismissal").disabled=!!reviewEditIssue() || undoLimit;
  $("undoDismissal").title=undoLimit?"Restoring these videos exceeds the current review limit.":"";
}
function dismissReviewRows(id,target){
  if(reviewEditIssue() || target && !displayedRows().includes(target)) return 0;
  const {removed,stream,streamRow,keys}=dismissalTargets(id,target);
  if(!keys.size) return 0;
  const order=rows.map(tagKey);
  for(const key of keys) dismissedReviewKeys.add(key);
  // The copy list can have a pasted alias even after its card is removed.
  if(id==="dismissUnavailable"){
    for(const row of streamRow?[...removed,streamRow]:removed){
      const key=tagKey(row);
      const pages=unavailableReviewPages.get(key)||new Set();
      for(const url of attentionRowPages(row)) pages.add(url);
      unavailableReviewPages.set(key,pages);
    }
  }
  const dismissed=new Set(removed);
  rows=rows.filter(row=>!dismissed.has(row));
  for(const row of removed) row.card?.remove();
  latestDismissal={order,rows:removed,stream,streamRow};
  return keys.size;
}
function undoReviewDismissal(){
  if(reviewEditIssue() || !latestDismissal || rows.length+latestDismissal.rows.length>reviewLimit()) return 0;
  const {order,rows:removed,stream}=latestDismissal;
  const keys=new Set(removed.map(tagKey));
  if(stream) keys.add(stream);
  for(const key of keys){
    dismissedReviewKeys.delete(key);
    unavailableReviewPages.delete(key);
  }
  const rank=new Map(order.map((key,index)=>[key,index]));
  rows=[...rows,...removed].sort((a,b)=>(rank.get(tagKey(a))??Infinity)-(rank.get(tagKey(b))??Infinity));
  latestDismissal=null;
  return keys.size;
}
function dismissalNotice(text){
  $("dismissalStatus").textContent=text;
  $("dismissalStatus").hidden=!text;
}
function dismissReviewSelection(id,row){
  const count=dismissReviewRows(id,row);
  if(!count) return;
  dismissalNotice("Dismissed "+count+(count===1?" video.":" videos."));
  selection();
  if(id==="dismissUnavailable" && !reviewDraft.active) beginReviewDraft();
  checkpointReviewDraft(true).catch(()=>{});
  $("undoDismissal").focus({preventScroll:true});
}
for(const id of Object.keys(dismissalRules)) click($(id),()=>dismissReviewSelection(id));
click($("hlsDismiss"),()=>{
  if(hlsRow) dismissReviewSelection("dismissUnavailable",hlsRow);
});
click($("undoDismissal"),()=>{
  const count=undoReviewDismissal();
  if(!count) return;
  dismissalNotice("Restored "+count+(count===1?" video.":" videos."));
  draw();
  checkpointReviewDraft(true).catch(()=>{});
  $("reviewFilterButton").focus({preventScroll:true});
});
function effectiveFolderMatch(row){
  return !row.ignoreFolderMatches && row.match;
}
function canSkipFolderMatch(row){
  return effectiveFolderMatch(row) && row.check?.checked && row.saved==null;
}
function checkedFolderMatches(){
  return rows.filter(row=>row.card && !row.card.hidden && canSkipFolderMatch(row));
}
click($("skipMatches"),()=>{
  if(reviewEditIssue()) return;
  undo=checkedFolderMatches().map(row=>[row,exceptionKey(row)]);
  for(const [row] of undo) row.checked=row.check.checked=false;
  selection();
});
click($("undoMatches"),()=>{
  for(const [row,key] of undo){
    if(!streamPicked() && rows.includes(row) && eligible(row) && exceptionKey(row)===key && row.saved==null)
      row.checked=row.check.checked=true;
  }
  undo=[];
  selection();
});

function scanLimitLabels(limits){
  return [...new Set(limits)].filter(key=>Object.hasOwn(scanBounds,key)).map(key=>
    scanBounds[key]+" limit reached ("+snapshot.settings[key].toLocaleString()+"). See "+settingPath(key));
}
function folderStatus(state,limits=[]){
  if(!state) return "Not checked";
  if(state==="checked") return "Checked";
  if(state==="indexing") return "Indexing…";
  const reached=scanLimitLabels(limits);
  if(state==="incomplete") return "Partial check · "+(reached.join(" · ")||"scan limit reached");
  const labels={changed:"folder changed, check the mount before adding it again",missing:"not found or not mounted",
    permission:"permission denied",network:"network unreachable",timeout:"timed out, try Refresh",
    mount:"add nested mounts separately",stale:"stale mount",unavailable:"unavailable or I/O error"};
  const partial=state.startsWith("partial-");
  return [partial?"Partial check":"Skipped",labels[state.replace(/^partial-/,"")]||labels.unavailable,...reached].join(" · ");
}
async function saveRoutes(tagRoutes,routeVersion){
  await flush();
  try{
    await command({op:"settings",tagRoutes,routeVersion});
  }catch(error){
    await status();
    throw error;
  }
}
function routeDestinationLabel(route,path=route.path){
  return path+(route.missing?" · "+count(route.missing,"folder")+" to create":"");
}
let routeFolderTimer,routeFolderSequence=0;
function previewRouteFolder(){
  clearTimeout(routeFolderTimer);
  const sequence=++routeFolderSequence,field=$("routeFolder"),preview=$("routeFolderPreview");
  const folder=field.value,version=snapshot?.routeVersion;
  preview.hidden=true;
  if(!version || !snapshot.routeCreation || !folder.trim()) return;
  routeFolderTimer=setTimeout(async()=>{
    const current=()=>sequence===routeFolderSequence && folder===field.value && snapshot?.routeVersion===version;
    try{
      const {route}=await send({op:"previewRouteFolder",routeVersion:version,folder});
      if(!current()) return;
      preview.textContent=routeDestinationLabel(route);
      preview.dataset.tone=route.missing?"pending":"";
    }catch(error){
      if(!current()) return;
      preview.textContent=error.message;
      preview.dataset.tone="error";
    }
    preview.hidden=false;
  },250);
}
$("routeFolder").oninput=previewRouteFolder;
click($("addRoute"),async()=>{
  const rule={tag:$("routeTag").value,folder:$("routeFolder").value};
  await saveRoutes([...snapshot.settings.tagRoutes,rule],snapshot.routeVersion);
  $("routeTag").value=$("routeFolder").value="";
  previewRouteFolder();
});
function showRoutes(rules){
  const version=snapshot.routeVersion;
  $("tagRoutes").hidden=!version;
  if(!version || $("routeList").dataset.version===version) return;
  $("routeList").dataset.version=version;
  previewRouteFolder();
  $("routeList").replaceChildren(...rules.map((rule,index)=>{
    const line=el("div"),path=el("div"),folder=el("small",rule.folder);
    line.className="routeRule";
    folder.className="routePath";
    path.append(el("strong",rule.tag),folder);
    const remove=el("button","Remove");
    remove.setAttribute("aria-label","Remove route for "+rule.tag);
    click(remove,()=>saveRoutes(rules.filter((_,i)=>i!==index),version));
    line.append(path,remove);
    return line;
  }));
}
let folderEditing=false;
function folderScope(state){
  return JSON.stringify([state?.settings.compareFolders,state?.settings.compareOptions,
    ...Object.keys(scanBounds).map(key=>state?.settings[key])]);
}
function controlHelp(id,reason){
  const help=$(id);
  if(help.textContent!==reason) help.textContent=reason;
  help.hidden=!reason;
}
function folderControls(){
  const reason=!online?"Connect to the helper to edit comparison folders.":
    folderEditing?"Wait for the current folder change to finish.":
    !snapshot?.folderVersion?"Update the helper when idle to edit comparison folders.":"";
  const hasFolders=!!snapshot?.settings.compareFolders?.length;
  $("addFolder").disabled=!!reason;
  $("refreshFolders").disabled=!!reason || !hasFolders;
  controlHelp("comparisonActionHelp",reason || (!hasFolders?"Add a comparison folder before refreshing.":""));
  for(const control of $("comparisonList").querySelectorAll("button,input"))
    control.disabled=folderEditing || !online;
}
async function editComparison(data,scope){
  if(folderEditing) return;
  folderEditing=true;
  folderControls();
  try{
    // On-demand helpers may exit between rendering Settings and the user's click.
    const fresh=await command({op:"status",reviewing:true});
    if(data.option==="embedded" && fresh.embeddedComparison!==true)
      throw new Error("Update the helper when idle to check embedded tags.");
    if(folderScope(fresh)!==scope)
      throw new Error("Comparison folders changed. Check the updated settings under "+settingPath("compareFolders")+" and try again.");
    await command({...data,op:"comparisonFolder",approved:true,folderVersion:fresh.folderVersion});
  }catch(error){
    await status();
    folderRows(snapshot?.settings.compareFolders||[]);
    throw error;
  }finally{
    folderEditing=false;
    folderControls();
  }
}
function folderRows(roots){
  const options=snapshot?.settings.compareOptions;
  const scope=folderScope(snapshot);
  $("comparisonHelp").hidden=!options;
  $("comparisonList").replaceChildren(...roots.map(({path},i)=>{
    const group=el("div"),line=el("div"),label=el("span",path),remove=el("button","Remove");
    line.className="item";
    const state=el("small",folderStatus());
    label.append(state);
    remove.setAttribute("aria-label","Remove "+path+" from duplicate checks");
    click(remove,()=>editComparison({path,add:false},scope));
    line.append(label,remove);
    group.append(line);
    const choices=[["subfolders","Include subfolders"],["metadata","Check metadata"]];
    if(snapshot?.embeddedComparison===true) choices.push(["embedded","Check embedded tags"]);
    if(options) for(const [option,text] of choices){
      const field=el("label"),input=el("input");
      field.className="item";
      input.type="checkbox";
      input.checked=!!options[path]?.[option];
      input.setAttribute("aria-label",text+" in "+path);
      click(input,()=>editComparison({path,option,enabled:input.checked},scope));
      field.append(input,text);
      group.append(field);
    }
    return group;
  }));
  folderControls();
}
function matchLabel(row,folder,reason,quality){
  row.matchQuality=quality;
  const confirmed=confirmedQuality(row);
  if(confirmed && !row.ignoreFolderMatches){
    const file=chosenFile(row);
    row.folderDuplicate=!!file?.height && file.height<=confirmed;
    if(row.folderDuplicate && !row.folderRepeat && !row.queued){
      if(row===hlsRow) $("selectHls").checked=false;
      else if(row.check) row.checked=row.check.checked=false;
    }
  }else row.folderDuplicate=false;
  row.match=folder;
  row.matchReason=reason;
  showFolderHint(row);
}
function showFolderHint(row){
  if(!row.hint) return;
  const folder=effectiveFolderMatch(row),reason=row.matchReason,quality=row.matchQuality;
  if(row.match || row.ignoreFolderMatches){
    row.folderOverride.textContent=row.ignoreFolderMatches?"Use matches":"Ignore matches";
    if(!row.folderOverride.parentNode)
      (row.candidateDetails.parentNode?row.candidateDetails:row.hint).after(row.folderOverride);
  }else row.folderOverride.remove();
  row.hint.hidden=!folder;
  const match=reason==="source"?"Same site and video ID":reason==="title"?"Same title and author":"Similar filename";
  row.hint.textContent=folder?match+" in "+(folder.split("/").pop()||folder)+" · Contents not checked":"";
  if(folder && reason==="embedded"){
    const file=chosenFile(row);
    const message=quality?"Matching embedded video and source · "+quality+"p":
      "Possible embedded metadata match";
    const upgrade=quality && meetsMinimum(file) && file.height>quality && !goneFile(file);
    row.hint.textContent=message+" in "+(folder.split("/").pop()||folder)+
      (upgrade?" · "+file.height+"p upgrade available":quality?" · Check to repeat":" · Review before skipping");
  }
  if(folder && reason!=="embedded" && row.folderCandidates?.some(hit=>candidateReview(row,hit).data))
    row.hint.textContent=match+" in "+(folder.split("/").pop()||folder)+" · See file checks below";
  const paths=row.folderCandidates?.map(({path})=>displayCandidatePath(path)).join("\n");
  row.hint.title=folder?(paths || folder):"";
}
function displayCandidatePath(path){
  return path.replace(/[\x00-\x1f\x7f\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]/gu,
    ch=>"\\u"+ch.charCodeAt(0).toString(16).padStart(4,"0"));
}
const candidateEvidenceLabels={
  name:"Similar filename",source:"Sidecar · same site and video ID",title:"Sidecar · same title and author",
  "embedded-id":"Embedded video ID","embedded-source":"Embedded source identity",
  "embedded-title":"Embedded title and author","embedded-exact":"Verified embedded video and source"
};
function updateFolderCandidates(row,hits=[],overflow=false,append=false){
  const distinct=new Map(append?row.folderCandidates.map(hit=>[hit.path,hit]):[]);
  for(const hit of hits){
    const previous=distinct.get(hit.path);
    distinct.set(hit.path,previous && previous.token===hit.token?{...previous,quality:hit.quality ?? previous.quality,
      evidence:[...new Set([...previous.evidence,...hit.evidence])]}:hit);
  }
  row.folderCandidates=[...distinct.values()];
  row.folderOverflow=overflow || (append && row.folderOverflow);
  renderFolderCandidates(row);
  showFolderHint(row);
}
let taggingCandidate=false;
async function addSourceTags(row,hit,version,button,status){
  if(taggingCandidate) throw new Error("Wait for the current file to finish tagging.");
  if(!currentCandidate(row,hit,version))
    throw new Error("Confirm permission under "+settingPath("rights")+" and run "+settingPath("refreshFolders")+".");
  const info=metadata(row),exportSource=snapshot.settings.exportSource;
  const address=exportSource?"The page URL will be included.":"The page URL will stay out of the file.";
  if(!confirm(["Is this file the same video as this page?",displayCandidatePath(hit.path),
      info.sourcePage,displayCandidatePath(info.title),"",
      "Add page metadata and source identity. "+address,
      "The file’s measured quality will count in future embedded checks.",
      "TubePocket will verify a temporary copy and replace this file without keeping a backup."].join("\n"))) return;
  taggingCandidate=button.disabled=true;
  status.dataset.tone="";
  status.textContent="Copying and verifying media…";
  try{
    const reply=await send({op:"tagCandidate",approved:true,version:3,token:hit.token,folderVersion:version,
      exportSource,info});
    note((reply.changed?"Source tags added":"Source already linked")+" · "+reply.quality+"p on disk","videos");
    compareReview(true);
  }catch(error){
    status.dataset.tone="error";
    status.textContent=error.message;
    note(error.message,"videos","error");
  }finally{
    taggingCandidate=button.disabled=false;
  }
}
// Measurements and temporary confirmations belong to one review, video and
// helper-issued file token. Only the helper can turn them into an upgrade.
const reviewToken=hit=>hit.reviewToken??hit.token;
let expiryDeadline=Infinity,expiryTimer;
function scheduleCandidateExpiry(expires){
  if(!(expires<expiryDeadline)) return;
  clearTimeout(expiryTimer);
  expiryDeadline=expires;
  expiryTimer=setTimeout(()=>{
    expiryDeadline=Infinity;
    for(const row of displayedRows()){
      let expired=false;
      for(const hit of row.folderCandidates||[]){
        const state=candidateReview(row,hit);
        if(state.data) scheduleCandidateExpiry(state.expires);
        else if(state.stale && !state.expiryShown){state.expiryShown=true;expired=true;}
      }
      if(expired){
        matchLabel(row,row.match,row.matchReason,row.matchQuality);
        renderFolderCandidates(row);
      }
    }
    showBulkActions();
    showExceptions();
  },Math.max(0,Math.ceil(expires-performance.now())));
}
function candidateReview(row,hit){
  const key=JSON.stringify([tagKey(row),snapshot?.folderVersion,hit.path,hit.fileStamp??reviewToken(hit)]);
  row.inspections??=new Map();
  if(!row.inspections.has(key)) row.inspections.set(key,{});
  const state=row.inspections.get(key);
  if(state.data && performance.now()>=state.expires){
    state.stale={data:state.data,confirmed:state.confirmed};
    delete state.data;
    state.confirmed=false;
  }
  return state;
}
function confirmedQuality(row){
  let best=row.matchQuality;
  for(const hit of row.folderCandidates||[]){
    const state=candidateReview(row,hit);
    if(hit.quality>0) best=Math.max(best||0,hit.quality);
    if(state.data && !state.data.blocked && (state.confirmed || state.data.exact)) best=Math.max(best||0,state.data.quality);
  }
  return best;
}
function currentCandidate(row,hit,version){
  return online && !suspended && location.href===current && displayedRows().includes(row) &&
    snapshot?.folderVersion===version && row.folderCandidates.some(item=>reviewToken(item)===reviewToken(hit)) &&
    $("rights").checked && snapshot.settings.rights;
}
async function checkCandidate(row,hit,version){
  const state=candidateReview(row,hit);
  if(!currentCandidate(row,hit,version)) throw new Error("Run "+settingPath("refreshFolders")+" and confirm permission under "+settingPath("rights")+".");
  if(inspectingCopies>=2) throw new Error("Two quality checks are running. Try again when one finishes.");
  const earlier=state.stale || (state.data && {data:state.data,confirmed:state.confirmed});
  inspectingCopies++;
  $("checkDuplicates").disabled=true;
  try{
    const reply=await send({op:"inspectCandidate",version:3,token:reviewToken(hit),folderVersion:version,info:metadata(row)});
    if(!currentCandidate(row,hit,version) || state!==candidateReview(row,hit))
      throw new Error("File or page changed. Run "+settingPath("refreshFolders")+".");
    state.data=reply;
    // The helper starts the file review lifetime when the check succeeds.
    const remaining=Number.isSafeInteger(reply.expiresAt)?reply.expiresAt-Date.now():snapshot.reviewSeconds*1000;
    state.expires=performance.now()+Math.max(0,remaining);
    scheduleCandidateExpiry(state.expires);
    state.error=reply.blocked;
    if(reply.blocked) state.confirmed=false;
    else if(earlier?.confirmed && reply.fileStamp && earlier.data.fileStamp===reply.fileStamp &&
            earlier.data.inspectionVersion===reply.inspectionVersion && earlier.data.quality===reply.quality)
      state.confirmed=true;
    delete state.stale;
    delete state.expiryShown;
    return reply;
  }catch(error){
    if(earlier) state.stale=earlier;
    delete state.data;
    state.confirmed=false;
    state.error=error.message;
    throw error;
  }finally{
    inspectingCopies--;
    if(!bulkCheck?.running) showBulkActions();
  }
}
function sourceIssue(row){
  if(!online || !$("rights").checked || !snapshot.settings.rights) return "Connect and confirm permission under "+settingPath("rights")+".";
  if(row.info.multiple) return "Multiple players found. TubePocket could not verify which one belongs to this page. Try Redetect.";
  if(!row.info.sourcePage || !row.info.sourceId || row.info.sourceWithheld)
    return "A verified public source URL is required to tag or upgrade.";
  return "";
}
function upgradeIssue(row){
  if(!snapshot?.candidateInspection || typeof snapshot?.candidateUpgrade!=="boolean" ||
     typeof snapshot.settings.removeOlderCopies!=="boolean")
    return "Update the helper and paired userscript for quality checks and upgrades.";
  if(!snapshot.candidateUpgrade) return "Install FFmpeg to tag or upgrade.";
  return sourceIssue(row);
}
function upgradeSelection(row,bulk=false){
  if(bulk) row=upgradeView(row);
  const file=chosenFile(row);
  const prior=priorFor(row.info);
  if(!meetsMinimum(file) || goneFile(file) || row.error || row.conflict || inQueue.has(row.info.id) ||
     (row===hlsRow?(!hlsReady || hlsBlock()):!eligible(row))) return;
  const selected=row===hlsRow?hlsSelection(true)[0]:submissionRow(row);
  if(!selected || selected.best.height!==file.height) return;
  return {...selected,fixedQuality:true,folderRepeat:true,
    decision:qualityDecision(row.info,file,!qualityUpgrade(row.info,file,prior),prior)};
}
function upgradeContext(row,bulk=false){
  if(bulk) row=upgradeView(row);
  const file=upgradeSelection(row);
  const destination=routing()?row.route?.selected:snapshot.destination;
  const name=preview(row,$("pattern").value);
  if(busy || reviewTagBusy || hlsRequest || !file || !destination?.path || !$("pattern").checkValidity() ||
     !name?.filename || settingErrors.size || upgradeIssue(row))
    throw new Error("Review the quality, destination and settings before upgrading.");
  return JSON.stringify([file,config(),destination,snapshot.folderVersion,snapshot.routeVersion,name.filename]);
}
// A checked filename match is a measurement. Only verified identity or a user's
// confirmation can count it as this video, including an equal or better copy.
function bulkCopies(row,shared=new Set()){
  const target=upgradeTarget(row)?.height, copies=[];
  if(!target || row.ignoreFolderMatches || (row.matchQuality||0)>=target) return [];
  for(const hit of row.folderCandidates||[]){
    const state=candidateReview(row,hit);
    if(hit.quality>=target) return [];
    const data=state.data;
    if(!hit.token || !data || data.blocked || !(data.quality>0)) continue;
    const linked=!!(hit.quality || data.exact || state.confirmed);
    if(!linked && shared.has(hit.path)) continue;
    if(linked && data.quality>=target) return [];
    copies.push({hit,state,linked,lower:data.quality<target});
  }
  return copies.some(copy=>copy.lower)?copies:[];
}
function bulkOffers(){
  const items=displayedRows(),shared=competingPaths(items);
  return items.flatMap(row=>{
    if(reviewIssue(row) || row.checking) return [];
    const {kind,history}=duplicateEvidence(row);
    if(kind!=="upgrades") return [];
    const copies=bulkCopies(row,shared);
    if(!history && !copies.some(c=>c.linked && c.lower)) return [];
    try{return [{row,copies,history,context:upgradeContext(row,true)}];}
    catch{return [];}
  });
}
function bulkScope(run=bulkCheck){
  return run && run.review===reviewTags && run.version===snapshot?.folderVersion &&
    run.href===current && current===location.href;
}
function fileCheckIssue(){
  return reviewAccessIssue() || (busy || reviewTagBusy || inspectingCopies>0 || bulkScope() && bulkCheck.running || upgradeBatch?
    "Wait for the current review or file check to finish.":"");
}
function duplicateWork(forUpgrades){
  return displayedRows().flatMap(row=>forUpgrades && (row.ignoreFolderMatches || row.queued || row.conflict)?[]:
    (row.folderCandidates||[]).map(hit=>({row,hit})));
}
function upgradeAction(){
  const items=displayedRows(),lockReason=fileCheckIssue();
  const eligible=lockReason?0:bulkOffers().length;
  const pending=confirmableMatches(items).length;
  const needsFiles=snapshot?.reviewRecovery && duplicateWork(true).some(({row,hit})=>
    hit.token && !candidateReview(row,hit).data);
  const needsSources=snapshot?.reviewRecovery && items.some(needsUpgradeSource);
  const conflicts=routing() && destinationGroups(readyTagRows()).length;
  const issue=lockReason ||
    (!snapshot?.candidateUpgrade?"Connect an updated helper with FFmpeg for upgrades.":
    !$("pattern").checkValidity()?"Fix the filename pattern under Editing.":
    settingErrors.size?"Use Fix setting in Settings.":
    !snapshot.destination?.path?"Choose a writable folder under Settings → Folders & filenames.":
    !(eligible || needsFiles || needsSources || snapshot.reviewRecovery && (pending || conflicts))?
      "Check source quality and add comparison folders to find lower-quality copies.":"");
  return {issue,eligible,pending,needsFiles,needsSources};
}
function showBulkActions(){
  scheduleProgress();
  shadow.querySelector(".bulkDialog[open]")?.dispatchEvent(new Event("reviewchange"));
  const active=bulkScope()?bulkCheck:null;
  const items=displayedRows(),running=!!active?.running;
  const lockReason=fileCheckIssue();
  const {issue,eligible,pending,needsSources}=upgradeAction();
  const work=duplicateWork(false);
  const checkIssue=lockReason || (!snapshot?.candidateInspection?"Connect the updated helper for duplicate quality checks.":
    !work.length?"Add comparison folders in Settings → Duplicates & upgrades to find copies.":"");
  const complete=!checkIssue && active?.total && active.done===active.total && !active.cancelled && !active.failures.length &&
    work.every(({row,hit})=>{
      const data=hit.token && candidateReview(row,hit).data;
      return data && !data.blocked;
    });
  const checkState=running?{kind:"running",label:"Checking duplicate qualities · "+active.done+" of "+active.total}:
    complete?{kind:"completed",label:"✓ File checks complete"}:null;
  reviewAction("checkDuplicates",work.length,checkIssue,"",checkState);
  reviewAction("reviewMatches",pending,lockReason ||
    (!pending?"Check duplicate qualities first. Confirm shared paths on the individual video cards.":""),
    "",pending?{kind:"required",label:"Action required · "+pending+" "+(pending===1?"match":"matches")}:null);
  reviewAction("bulkUpgrade",eligible,issue,"Runs missing checks before asking you to confirm replacements.");
  $("cancelDuplicateChecks").hidden=!running;
  $("cancelDuplicateChecks").disabled=!!active?.cancelled;
  $("resumeUpgrades").hidden=!needsSources;
  $("resumeUpgrades").disabled=!!issue;
  if(reviewFilter==="upgrades"){
    $("save").textContent=$("bulkUpgrade").textContent;
    $("save").hidden=false;
    $("save").disabled=!!issue;
    controlHelp("saveHelp",issue);
    $("batchSize").hidden=$("destination").hidden=true;
  }
  const incomplete=items.some(row=>row.folderOverflow || row.incompleteCoverage);
  const issues=active?.failures.length||0;
  const progress=running || complete || issues || active?.cancelled?
    (active.cancelled?"Cancelled · ":"")+active.done+" of "+active.total+(active.total===1?" file check":" file checks")+
      (complete?" complete":""):"";
  const text=[progress,issues && issues+(issues===1?" file check issue":" file check issues"),active && !running && eligible+" eligible",
    pending && pending+(pending===1?" needs":" need")+" identity confirmation",
    incomplete && "Folder coverage incomplete. See "+settingPath("compareFolders")+"."].filter(Boolean).join(" · ");
  if($("bulkProgress").textContent!==text) $("bulkProgress").textContent=text;
  $("bulkProgress").hidden=!running && !issues && !incomplete && !active?.cancelled;
  $("bulkProblems").hidden=!issues;
  $("bulkProgress").title=text;
  renderStatus();
}
async function checkDuplicates(forUpgrades=false,work=duplicateWork(forUpgrades)){
  if(fileCheckIssue() || !snapshot?.candidateInspection || !work.length) return;
  const run=bulkCheck={review:reviewTags,version:snapshot.folderVersion,href:current,done:0,total:0,
    running:true,cancelled:false,failures:[],reused:0,probed:0,renderMs:0};
  run.total=work.length;
  const changed=new Set(),started=performance.now();
  let paint;
  function refreshProgress(){
    if(paint!==undefined) clearTimeout(paint);
    paint=undefined;
    if(!currentRun()) return;
    const rendered=performance.now();
    for(const row of changed){
      matchLabel(row,row.match,row.matchReason,row.matchQuality);
      renderFolderCandidates(row);
    }
    changed.clear();
    showBulkActions();
    run.renderMs+=performance.now()-rendered;
  }
  $("bulkProblems").lastElementChild.replaceChildren();
  showBulkActions();
  let next=0;
  const currentRun=()=>bulkCheck===run && bulkScope() && !suspended && !panel.hidden && online &&
    $("rights").checked && snapshot.settings.rights;
  async function worker(){
    while(currentRun() && !run.cancelled && next<work.length){
      const {row,hit}=work[next++];
      try{
        if(!hit.token) throw new Error("Refresh matches with the updated helper.");
        const existing=candidateReview(row,hit).data;
        const data=existing || await checkCandidate(row,hit,run.version);
        if(existing || data.reused) run.reused++;
        else run.probed++;
        if(data.blocked) throw new Error(data.blocked);
      }catch(error){
        if(!currentRun()) break;
        const message=displayCandidatePath(hit.path)+" · "+error.message;
        run.failures.push(message);
        $("bulkProblems").lastElementChild.append(el("small",message,"error"));
        if(error.offline || error.issue?.reason==="review_scope_changed") run.cancelled=true;
      }
      if(!currentRun()) break;
      run.done++;
      changed.add(row);
      if(paint===undefined) paint=setTimeout(refreshProgress,120);
    }
  }
  try{await Promise.all([worker(),worker()]);}
  finally{
    refreshProgress();
    run.cancelled ||= !currentRun();
    if(run.cancelled) upgradeRequest=null;
    run.running=false;
    if(bulkCheck===run) selection();
    if(snapshot?.reviewRecovery) recordDebug(debugSession,"review_files",{reviewed:run.done,total:run.total,
      reused:run.reused,probed:run.probed,elapsedMs:Math.round(performance.now()-started),renderMs:Math.round(run.renderMs)});
  }
  return run;
}
click($("checkDuplicates"),()=>checkDuplicates());
click($("cancelDuplicateChecks"),()=>{if(bulkCheck) bulkCheck.cancelled=true;showBulkActions();});
function bulkCheckbox(parent,text,checked,className){
  const label=el("label"),input=el("input");
  label.className="item "+className;
  input.type="checkbox";
  input.checked=checked;
  label.append(input,el("span",text));
  parent.append(label);
  return input;
}
function reviewDialog(title,classes="",label=title){
  const dialog=el("dialog"),header=el("div"),body=el("div"),footer=el("footer");
  dialog.className="upgradeDialog"+(classes?" "+classes:"");
  dialog.setAttribute("aria-label",label);
  header.className="dialogHeader";
  header.append(el("strong",title));
  body.className="dialogBody";
  body.tabIndex=0;
  body.setAttribute("role","region");
  body.setAttribute("aria-label",title+" details");
  footer.className="dialogFooter";
  dialog.append(header,body,footer);
  return {dialog,body,footer};
}
function removalWarning(){
  const warning=el("small","Removal is permanent. No backup is kept. If verification is uncertain the original stays.");
  warning.className="dialogWarning";
  return warning;
}
function reviewFilenameMatches(items=displayedRows()){
  if(fileCheckIssue()) return;
  const version=snapshot.folderVersion,review=reviewTags;
  const matches=confirmableMatches(displayedRows()).filter(match=>items.includes(match.row));
  if(!matches.length) return;
  const {dialog,body,footer}=reviewDialog("Review filename matches","matchDialog");
  const list=el("div"),actions=el("div"),message=el("small");
  body.append(el("p","Select only files that show the same video as the source. This confirms identity for this review. No files change."),list);
  if(competingPaths(displayedRows()).size) footer.append(el("small","For a path that matches several videos, confirm the correct card individually under Folder candidates."));
  for(const match of matches){
    const {row,hit,data}=match;
    const check=bulkCheckbox(list,displayCandidatePath(row.info.title),true,"matchPick");
    check.parentElement.lastChild.append(" · ",el("span",data.quality+"p on disk","measure"));
    check.parentElement.lastChild.append(el("small",row.info.sourcePage),el("code",displayCandidatePath(hit.path)));
    match.check=check;
  }
  const cancel=el("button","Cancel"),approve=el("button");
  cancel.autofocus=true;
  approve.id="confirmMatches";
  approve.className="primaryAction";
  actions.className="actionRow";
  actions.append(cancel,approve);
  message.setAttribute("role","alert");
  footer.append(message,actions);
  const selected=()=>matches.filter(match=>match.check.checked);
  function update(){
    const count=selected().length;
    approve.textContent="Confirm selected matches ("+count+")";
    approve.disabled=!count;
    message.textContent=count?"":"Select at least one file whose identity you can confirm.";
  }
  dialog.onchange=update;
  update();
  click(cancel,()=>dialog.close());
  click(approve,()=>{
    const chosen=selected(),available=new Set(confirmableMatches(displayedRows()).map(m=>m.data));
    if(review!==reviewTags || busy || !chosen.every(({row,hit,state,data})=>
      available.has(data) && currentCandidate(row,hit,version) && candidateReview(row,hit)===state && state.data===data)){
      message.textContent="Matches changed or expired. Cancel and check the files again.";
      return;
    }
    for(const {state} of chosen) state.confirmed=true;
    for(const row of new Set(chosen.map(m=>m.row))){
      matchLabel(row,row.match,row.matchReason,row.matchQuality);
      renderFolderCandidates(row);
    }
    dialog.close();
    selection();
    dialog.dataset.applied="true";
  });
  shadow.append(dialog);
  dialog.onclose=()=>finishDecision(dialog);
  dialog.showModal();
}
click($("reviewMatches"),()=>reviewFilenameMatches());
// Earlier drafts did not record default selections until a checkbox changed.
// Offer rechecking for a known match, but respect an explicit opt-out.
function needsUpgradeSource(row){
  return row.deferred && row.draftHeight!==undefined && !row.ignoreFolderMatches && !row.queued &&
    (reviewUpgradeChoices.get(tagKey(row))?.selected ?? !!(row.folderCandidates?.length || priorFor(row.info)));
}
function finishDecision(dialog){
  dialog.remove();
  if(!dialog.dataset.applied) upgradeRequest=null;
  scheduleProgress();
}
function reviewUpgrades(){
  if(upgradeAction().issue) return;
  if(!snapshot.reviewRecovery) return confirmBulkUpgrades();
  upgradeRequest={review:reviewTags,version:snapshot.folderVersion,shown:new Set()};
  for(const row of rows.filter(needsUpgradeSource)) automaticSources.delete(row);
  for(const {row,hit} of duplicateWork(true)){
    const state=candidateReview(row,hit);
    if(!state.data){delete state.error;automaticFiles.delete(state);}
  }
  if(bulkCheck?.cancelled) bulkCheck=null;
  selection();
}
function confirmBulkUpgrades(items=displayedRows()){
  const offers=bulkOffers().filter(offer=>items.includes(offer.row)),initial=bulkCheck;
  const run=bulkScope()?bulkCheck:{version:snapshot.folderVersion,review:reviewTags,href:current,failures:[]};
  const sameReview=()=>initial===bulkCheck && bulkScope(run);
  if(!sameReview() || run.running || !offers.length) return;
  const {dialog,body,footer}=reviewDialog("Review upgrades","bulkDialog");
  const groups=[],scope=el("small"),actions=el("div");
  body.append(el("p","Choose videos and copies. Confirm a filename match only if it is this video."));
  if(displayedRows().some(row=>row.folderOverflow || row.incompleteCoverage) || run.failures.length || run.cancelled){
    const warning=el("small","Coverage is incomplete. Only measured copies shown here can be selected.");
    warning.className="dialogWarning";
    footer.append(warning);
  }
  for(const {row,copies,context,history} of offers){
    const block=el("fieldset"),height=upgradeTarget(row).height,target=routing()?row.route.selected:snapshot.destination;
    const saved=reviewUpgradeChoices.get(tagKey(row));
    const video=bulkCheckbox(block,displayCandidatePath(row.info.title),saved?.selected??true,"bulkVideo");
    video.parentElement.lastChild.append(" · Upgrade to ",el("span",height+"p","measure"));
    block.append(el("small",row.info.sourcePage),el("small","Save to "+displayCandidatePath(target.path)),
      el("code",displayCandidatePath(preview(upgradeView(row),$("pattern").value).filename)));
    if(history) block.append(el("small",history+"p in history · Download only. No files selected for removal."));
    const entries=copies.map(copy=>{
      const {hit,state,linked,lower}=copy;
      const path=el("code",displayCandidatePath(hit.path));
      path.className="candidatePath";
      const choice=saved?.copies.find(copy=>copy.path===hit.path);
      const include=bulkCheckbox(block,lower?"Include copy":"Already meets target",
        lower && linked && (choice?.selected??true),"bulkCopy");
      include.parentElement.lastChild.append(" · ",el("span",state.data.quality+"p on disk","measure"),path);
      if(!lower) include.disabled=true;
      let identity;
      if(!linked){
        identity=bulkCheckbox(block,"Confirm this is the same video",false,"bulkIdentity");
        identity.addEventListener("change",()=>{
          if(!currentCandidate(row,hit,run.version) || candidateReview(row,hit)!==state || !state.data){
            identity.checked=false;
            identity.disabled=true;
          }
          state.confirmed=identity.checked;
          include.checked=lower && identity.checked;
          matchLabel(row,row.match,row.matchReason,row.matchQuality);
          renderFolderCandidates(row);
          showBulkActions();
          showExceptions();
        });
      }
      return {...copy,quality:state.data.quality,include,identity};
    });
    const status=el("small");
    block.append(status);
    body.append(block);
    groups.push({row,height,context,video,entries,status,history});
  }
  const hasFiles=groups.some(group=>group.entries.length);
  if(hasFiles) body.append(upgradeSaveNotice());
  const remove=bulkCheckbox(footer,"Remove older copies after a verified upgrade",$("removeOlderCopies").checked,"bulkRemove");
  remove.parentElement.hidden=!hasFiles;
  const approve=el("button","Queue selected upgrades"),cancel=el("button","Cancel"),recheck=el("button","Recheck files");
  recheck.hidden=true;
  approve.id="queueBulkUpgrades";
  approve.className="primaryAction";
  cancel.autofocus=true;
  scope.setAttribute("aria-live","polite");
  actions.className="actionRow";
  actions.append(cancel,recheck,approve);
  footer.append(scope);
  if(hasFiles) footer.append(removalWarning());
  footer.append(actions);
  function selected(){
    const chosen=[],approvalScope=bulkApprovalScope();
    for(const group of groups){
      const {video,entries,status}=group;
      const satisfied=entries.some(e=>!e.lower && (e.linked || e.identity?.checked));
      let changed="";
      if(!satisfied){
        try{
          if(!sameReview()) throw new Error("Review changed. Check the copies again.");
          checkBulkApproval(group.row,entries,[],run.version,group.history,approvalScope);
        }catch(error){changed=error.message;}
      }
      video.disabled=satisfied || !!changed;
      status.textContent=satisfied?"Excluded · A confirmed copy already meets the target.":changed;
      for(const e of entries) e.include.disabled=!video.checked || video.disabled || !e.lower || !(e.linked || e.identity?.checked);
      const copies=entries.filter(e=>!e.include.disabled && e.include.checked);
      if(copies.length || (group.history && video.checked && !video.disabled)) chosen.push({...group,copies});
    }
    return chosen;
  }
  function summary(){
    const chosen=selected();
    const count=chosen.reduce((sum,g)=>sum+g.copies.length,0);
    const removals=remove.checked?count:0;
    scope.dataset.tone=removals?"error":"pending";
    scope.textContent=chosen.length+(chosen.length===1?" video":" videos")+" selected · "+removals+
      (removals===1?" copy":" copies")+" selected for removal";
    approve.disabled=!chosen.length;
    recheck.hidden=!groups.some(group=>group.entries.some(entry=>!entry.state.data));
  }
  function keepChoices(){
    for(const group of groups) reviewUpgradeChoices.set(tagKey(group.row),{
      selected:group.video.checked,copies:group.entries.map(({hit,include})=>({path:hit.path,selected:include.checked}))
    });
    if(snapshot.reviewRecovery) checkpointReviewDraft();
  }
  dialog.addEventListener("change",()=>{keepChoices();summary();});
  dialog.addEventListener("reviewchange",summary);
  summary();
  shadow.append(dialog);
  dialog.onclose=()=>dialog.remove();
  click(cancel,()=>dialog.close());
  click(recheck,()=>{
    keepChoices();
    dialog.close();
    return reviewUpgrades();
  });
  click(approve,async()=>{
    const chosen=selected(),removeCopies=remove.checked;
    if(!chosen.length || upgradeBatch) return;
    keepChoices();
    dialog.close();
    const batch=upgradeBatch={total:chosen.length,stopped:false};
    note("","videos");
    const validScope=()=>!batch.stopped && online && sameReview() && !suspended && !panel.hidden &&
      $("rights").checked && snapshot.settings.rights;
    const problems=$("upgradeProblems");
    problems.hidden=true;
    problems.open=false;
    problems.lastElementChild.replaceChildren();
    $("stopUpgrades").disabled=false;
    $("upgradeProgress").hidden=false;
    panel.scrollTop=0;
    try{
      const {added,stopped}=await queueBulkSelection(chosen,removeCopies,run.version,validScope,batch);
      if(run.review!==reviewTags || run.href!==current || current!==location.href || suspended) return;
      if(downloadRequest){
        const request=downloadRequest;
        const approved=new Set(chosen.map(group=>group.row));
        if(stopped || added!==chosen.length) cancelRequest("Review remaining downloads before requesting them again.");
        else{
          request.cards=request.cards.filter(row=>!approved.has(row));
          if(!request.cards.length) downloadRequest=null;
        }
      }
      const failures=problems.lastElementChild.childElementCount;
      problems.hidden=!failures;
      problems.firstElementChild.textContent="Upgrade issues ("+failures+")";
      const result="Queued "+added+" of "+chosen.length+(chosen.length===1?" upgrade":" upgrades");
      note([result,stopped && "Stopped · "+stopped,failures && "See Upgrade issues in Videos."].filter(Boolean).join(" · "),"videos");
    }finally{
      upgradeBatch=null;
      $("upgradeProgress").hidden=true;
      $("skipUpgrade").hidden=true;
      selection();
    }
  });
  dialog.showModal();
}
let upgradeBatch;
function stopUpgrades(){
  if(!upgradeBatch || upgradeBatch.stopped) return;
  upgradeBatch.stopped=true;
  $("stopUpgrades").disabled=true;
  $("upgradeStep").textContent="Stopping · Checking the last queue request…";
  upgradeBatch.interrupt?.("Stopped");
}
click($("stopUpgrades"),stopUpgrades);
click($("skipUpgrade"),()=>upgradeBatch?.interrupt?.("Skipped availability check"));
$("upgradeProgress").onkeydown=event=>{if(event.key==="Escape") stopUpgrades();};

// Race only read-only checks. Once admission starts, wait for its receipt
// even if Stop was pressed, so a retry cannot submit the same upgrade twice.
async function refreshUpgrade(batch,validScope,refresh){
  if(!validScope()) throw new Error("Stopped before queueing");
  let timer,interrupted=false;
  const valid=()=>!interrupted && validScope();
  const stop=new Promise((_,reject)=>{
    batch.interrupt=message=>{
      interrupted=true;
      reject(new Error(message));
    };
    timer=setTimeout(()=>batch.interrupt("Availability check timed out"),REVIEW_BUDGET_MS);
  });
  batch.progress("Checking availability");
  $("skipUpgrade").hidden=false;
  try{
    return await Promise.race([refresh(valid),stop]);
  }finally{
    clearTimeout(timer);
    batch.interrupt=null;
    $("skipUpgrade").hidden=true;
    if(!batch.stopped) batch.progress("Queueing");
  }
}
function checkBulkApproval(row,entries,copies,version,history,scope=bulkApprovalScope()){
  const evidence=duplicateEvidence(row);
  if(evidence.kind!=="upgrades" || evidence.history!==history || !scope.rows.has(row))
    throw new Error("The duplicate evidence changed. Review this video again.");
  const current=bulkCopies(row,scope.shared);
  // New matching paths and changed measurements require a fresh dialog.
  if(current.length!==entries.length || !entries.every(e=>current.some(c=>
    reviewToken(c.hit)===reviewToken(e.hit) && c.state===e.state && c.lower===e.lower &&
    c.state.data.quality===e.quality && c.linked===(e.linked || !!e.identity?.checked))) ||
    !copies.every(e=>currentCandidate(row,e.hit,version)))
    throw new Error("File review changed or expired. Check the copies again.");
}
function bulkApprovalScope(){
  const items=displayedRows();
  return {rows:new Set(items),shared:competingPaths(items)};
}
async function queueBulkSelection(chosen,remove,version,validScope,batch){
  let added=0,stopped="";
  const reason=()=>batch?.stopped?"Already queued downloads will continue.":"Connection, permission or review changed.";
  let saved;
  if(snapshot?.queueRecovery && !privateWindow() && validScope()){
    saved=await saveApprovedBatch(chosen.map(({row,copies,history})=>({
      item:upgradeSelection(row,true),upgrade:history?undefined:{tokens:copies.map(e=>reviewToken(e.hit)),remove}
    })));
  }
  for(const [index,{row,entries,copies,context,height,history}] of chosen.entries()){
    if(!validScope()){
      stopped=reason();
      break;
    }
    if(batch){
      batch.progress=step=>{
        $("upgradeStep").textContent=step+" · Upgrade "+(index+1)+" of "+batch.total+" · "+added+" queued · "+tidy(row.info.title,60);
      };
      batch.progress("Queueing");
    }
    try{
      if(context!==upgradeContext(row,true)) throw new Error("Selection or destination changed. Review this video again.");
      // History-only approvals use ordinary v3 admission with a checked history
      // revision. Only measured copies can carry a removal grant.
      const upgrade=history?undefined:{id:row.info.id,sourceId:row.info.sourceId,height,approved:true,remove,
        tokens:copies.map(e=>reviewToken(e.hit))};
      await submit(row===hlsRow,{row,upgrade,bulk:true,batch,validScope,recovery:saved?.[index],revalidate:()=>{
        if(!validScope()) throw new Error(reason());
        checkBulkApproval(row,entries,copies,version,history);
      }});
      added++;
    }catch(error){
      if(saved && error.message==="Skipped availability check"){
        const {id,recoveryKey}=saved[index];
        await send({op:"skipRecovery",id,recoveryKey});
      }
      const uncertain=error.offline || error.message===queueReceiptMissing;
      const message=uncertain?queueReceiptMissing:error.message;
      if(batch && (!batch.stopped || uncertain))
        $("upgradeProblems").lastElementChild.append(el("small",row.info.title+" · "+message,"error"));
      if(uncertain || error.issue?.reason==="review_scope_changed" || !validScope()){
        stopped=uncertain?message:reason();
        break;
      }
    }
  }
  return {added,stopped};
}
click($("bulkUpgrade"),reviewUpgrades);
click($("resumeUpgrades"),reviewUpgrades);
function upgradeSaveNotice(){
  return el("small","A collision adds a number. The upgrade embeds detailed source tags and measured quality. "+
    ($("exportSource").checked?"Include the source URL.":"Omit the source URL."));
}
async function confirmUpgrade(row,hit,version){
  if(bulkScope() && bulkCheck.running) throw new Error("Wait for the bulk quality check to finish.");
  const selected=upgradeContext(row);
  const {id,sourceId,sourcePage}=row.info;
  const height=chosenFile(row).height;
  const copies=[hit,...row.folderCandidates.filter(other=>{
    const state=candidateReview(row,other);
    const quality=state.data?.quality??other.quality;
    return other.token && reviewToken(other)!==reviewToken(hit) &&
      quality>0 && quality<height && !state.data?.blocked;
  })];
  const {dialog,body,footer}=reviewDialog("Upgrade to "+height+"p","","Confirm upgrade");
  const target=routing()?row.route.selected:snapshot.destination;
  body.append(el("small",displayCandidatePath(row.info.title),"title"),el("small",sourcePage),
    el("p","Check each copy you confirm is this video. Unchecked files stay where they are."));
  const choices=copies.map(copy=>{
    const label=el("label"),input=el("input");
    label.className="item upgradeCopies";
    input.type="checkbox";
    input.checked=copy===hit;
    const data=candidateReview(row,copy).data;
    const text=el("span",(data?.quality??copy.quality)+"p on disk","measure");
    const path=el("code",displayCandidatePath(copy.path));
    path.className="candidatePath";
    text.append(path);
    label.append(input,text);
    body.append(label);
    return {input,copy};
  });
  const name=el("code",displayCandidatePath(preview(row,$("pattern").value).filename));
  name.className="candidatePath";
  body.append(el("strong","Save to "+displayCandidatePath(target.path)),name,upgradeSaveNotice());
  const label=el("label"),remove=el("input");
  label.className="item removalChoice";
  remove.type="checkbox";
  remove.checked=$("removeOlderCopies").checked;
  label.append(remove,"Remove older copies after a verified upgrade");
  const scope=el("small");
  scope.className="upgradeScope";
  scope.setAttribute("aria-live","polite");
  function showScope(){
    const count=choices.filter(({input})=>input.checked).length;
    scope.dataset.tone=remove.checked && count?"error":"pending";
    scope.textContent=remove.checked?"Selected for removal after verification · "+count+" of "+copies.length:
      "All originals will be kept.";
  }
  dialog.addEventListener("change",showScope);
  showScope();
  const actions=el("div"),approve=el("button","Queue upgrade"),cancel=el("button","Cancel"),message=el("small");
  actions.className="actionRow";
  message.setAttribute("role","alert");
  approve.className="primaryAction";
  approve.id="queueUpgrade";
  cancel.autofocus=true;
  actions.append(cancel,approve);
  footer.append(label,scope,removalWarning(),message,actions);
  shadow.append(dialog);
  dialog.onclose=()=>dialog.remove();
  click(cancel,()=>dialog.close());
  click(approve,async()=>{
    const selectedCopies=choices.filter(({input})=>input.checked).map(({copy})=>copy);
    if(!selectedCopies.length) return message.textContent="Choose at least one file.";
    const upgrade={id,sourceId,height,approved:true,remove:remove.checked,tokens:selectedCopies.map(reviewToken)};
    try{
      approve.disabled=true;
      message.dataset.tone="";
      message.textContent="Checking selected copies…";
      for(const copy of selectedCopies){
        if(!dialog.open) return;
        const state=candidateReview(row,copy);
        const data=state.data??await checkCandidate(row,copy,version);
        if(data.blocked || data.quality>=height || (copy.quality && copy.quality!==data.quality))
          throw new Error(data.blocked || "Quality changed. Check this file again.");
      }
      if(!dialog.open) return;
      if(selected!==upgradeContext(row) || !selectedCopies.every(c=>currentCandidate(row,c,version)) ||
          upgrade.remove!==remove.checked || JSON.stringify(upgrade.tokens)!==JSON.stringify(
            choices.filter(({input})=>input.checked).map(({copy})=>reviewToken(copy))))
        throw new Error("Selection changed. Review the upgrade again.");
      message.textContent="Waiting for a queue ticket…";
      cancel.disabled=remove.disabled=true;
      for(const {input} of choices) input.disabled=true;
      dialog.oncancel=event=>event.preventDefault();
      await submit(row===hlsRow,{row,upgrade});
      dialog.close();
    }catch(error){
      if(!dialog.open) throw error;
      dialog.oncancel=null;
      cancel.disabled=remove.disabled=false;
      for(const {input} of choices) input.disabled=false;
      message.dataset.tone="error";
      message.textContent=error.offline?"No queue receipt. Check Queue and Completed before retrying.":error.message;
      note(message.textContent,"videos","error");
      approve.disabled=!!error.offline;
      if(error.issue?.reason==="file_review_expired"){
        approve.disabled=true;
        message.append(refreshMatchesButton(dialog));
      }
    }
  });
  dialog.showModal();
}
function candidateControls(row,hit,version,entry,status){
  const state=candidateReview(row,hit),data=state.data;
  const file=chosenFile(row);
  const quality=data?.quality??hit.quality;
  const linked=hit.quality || data?.exact;
  const blocked=upgradeIssue(row) || data?.blocked || (scanning && "Wait for review to finish before upgrading.");
  const tagIssue=sourceIssue(row) || data?.blocked || (!snapshot?.candidateTagging?"Update the helper and install FFmpeg to tag.":
    linked?"Source already linked":data?.tagIssue || (!/\.(mkv|mp4|m4v|webm)$/i.test(hit.path)?"Unsupported tagging format":""));
  const issue=blocked || (!quality?"Check quality before upgrading.":!upgradeSelection(row)?
    "Select an available quality at or above the minimum.":file.height<=quality?"No higher quality selected.":"");
  const primary=el("div"),check=el("button","Check quality"),tag=el("button","Add source tags");
  primary.className="actionRow";
  check.className="checkQuality";
  tag.className="addSourceTags";
  check.disabled=!hit.token || !snapshot?.candidateInspection || !online || !$("rights").checked;
  status.dataset.tone=state.error?"error":state.stale?"pending":"";
  status.textContent=state.error || (state.stale?"File review expired · Previously "+state.stale.data.quality+"p. Check quality again.":"");
  tag.disabled=!hit.token || !!tagIssue;
  tag.title=tagIssue||"Confirm this file and embed the source identity";
  click(check,async()=>{
    if(bulkScope() && bulkCheck.running) return status.textContent="The bulk quality check is in progress.";
    check.disabled=true;
    status.dataset.tone="";
    status.textContent="Reading file…";
    try{
      await checkCandidate(row,hit,version);
      refreshCandidateDecision(row);
    }catch(error){
      status.dataset.tone="error";
      status.textContent=error.message;
      check.disabled=false;
      if(!error.offline) status.append(refreshMatchesButton());
    }
  });
  click(tag,()=>addSourceTags(row,hit,version,tag,status));
  primary.append(check,tag);
  if(data && !linked && !blocked){
    const confirmCopy=el("button",state.confirmed?"Undo confirmation":"Confirm for review");
    confirmCopy.className="confirmCopy";
    confirmCopy.title="Treat this file as the same video until this review ends. No file changes.";
    const shared=competingPaths(displayedRows()).has(hit.path);
    if(shared) entry.append(el("small","This path matches several videos. Confirm it individually on the correct card."));
    click(confirmCopy,async()=>{
      if(!currentCandidate(row,hit,version)) throw new Error("Run "+settingPath("refreshFolders")+".");
      if(!state.confirmed && competingPaths(displayedRows()).has(hit.path)){
        // A shared token can only hold one helper measurement. Bind it to
        // the individually chosen source again before accepting confirmation.
        const data=await checkCandidate(row,hit,version);
        if(data.blocked || data.quality!==quality) return refreshCandidateDecision(row);
        for(const other of displayedRows()) for(const copy of other.folderCandidates||[]){
          if(other===row || copy.path!==hit.path) continue;
          candidateReview(other,copy).confirmed=false;
          matchLabel(other,other.match,other.matchReason,other.matchQuality);
          renderFolderCandidates(other);
        }
      }
      state.confirmed=!state.confirmed;
      refreshCandidateDecision(row);
    });
    primary.append(confirmCopy);
  }
  const upgrade=el("button",quality && file?.height>quality?"Upgrade to "+file.height+"p":"Upgrade");
  upgrade.className="upgradeCandidate";
  upgrade.disabled=!hit.token || !!issue;
  upgrade.title=issue || "Review copies and removal before queueing";
  click(upgrade,()=>confirmUpgrade(row,hit,version));
  primary.append(upgrade);
  if(quality){
    const measured=el("small",quality+"p on disk"+(file?.height?" · "+file.height+"p available":"")+
      (state.confirmed?" · Confirmed for this review":""));
    measured.className="measurement";
    entry.append(measured);
  }
  if(data) entry.append(el("small",[data.width+"×"+data.height,data.durationSeconds.toFixed(2)+" s",
    data.container,...data.tracks,data.chapters?data.chapters+" chapters":""].filter(Boolean).join(" · "),"measure"));
  entry.append(primary);
  const reasons=[...new Set([tagIssue,issue,!hit.token && "Refresh with the updated helper."].filter(Boolean))];
  if(reasons.length) entry.append(el("small",reasons.join(" · ")));
}
function refreshCandidateDecision(row){
  matchLabel(row,row.match,row.matchReason,row.matchQuality);
  renderFolderCandidates(row);
  selection();
  row.candidateSummary.focus({preventScroll:true});
}
function renderFolderCandidates(row){
  if(!row.candidateList) return;
  const hits=row.folderCandidates||[];
  if(!hits.length && !row.folderOverflow){
    row.candidateDetails.remove();
    row.candidateList.replaceChildren();
    return;
  }
  if(!row.candidateDetails.parentNode) row.hint.after(row.candidateDetails);
  row.candidateSummary.textContent="Folder candidates"+(hits.length?" ("+hits.length+")":"");
  const version=snapshot?.folderVersion;
  row.candidateList.replaceChildren(...hits.map(hit=>{
    const {path,evidence,quality,token}=hit;
    const entry=el("div"),actions=el("div"),status=el("small");
    const display=displayCandidatePath(path);
    const full=el("code",display);
    full.className="candidatePath";
    full.tabIndex=0;
    const copy=el("button","Copy path"),open=el("button","Open containing folder");
    status.setAttribute("role","status");
    entry.className="candidateEntry";
    actions.className="candidateActions actionRow";
    click(copy,()=>copyText(path,display===path?()=>{
      full.focus();
      const range=document.createRange();
      range.selectNodeContents(full);
      const selected=window.getSelection();
      selected.removeAllRanges();
      selected.addRange(range);
    }:null,"the selected path",status));
    actions.append(copy);
    if(token){
      click(open,async()=>{
        if(!online || !displayedRows().includes(row) || snapshot?.folderVersion!==version)
          throw new Error("Run "+settingPath("refreshFolders")+".");
        open.disabled=true;
        try{
          const reply=await send({op:"openCandidateFolder",token});
          status.dataset.tone="success";
          status.textContent=reply.note;
        }catch(error){
          status.dataset.tone="error";
          status.textContent=error.message;
        }finally{open.disabled=false;}
      });
      actions.append(open);
    }
    const reasons=evidence.map(reason=>candidateEvidenceLabels[reason]).filter(Boolean);
    const evidenceLabel=el("small",reasons.join(" · "));
    if(quality) evidenceLabel.append(reasons.length?" · ":"",el("span",quality+"p","measure"));
    entry.append(evidenceLabel,full);
    candidateControls(row,hit,version,entry,status);
    entry.append(actions,status);
    return entry;
  }));
  if(row.folderOverflow) row.candidateList.append(el("small","Some matching paths could not be listed."));
}
function clearFolderEvidence(row){
  comparedInputs.delete(row);
  row.incompleteCoverage=false;
  matchLabel(row,null);
  updateFolderCandidates(row);
}
// Keep Settings inputs mounted across status updates, including the last poll.
function showCoverage(records,checkedAt,showVideo){
  const problems=new Map(), active=records.some(item=>!item.complete);
  const embedded=records.filter(item=>item.kind==="embedded");
  const total=field=>embedded.reduce((sum,item)=>sum+(item[field]||0),0);
  for(const [i,group] of [...$("comparisonList").children].entries()){
    const lines=[];
    for(const item of records.filter(item=>item.root===i)){
      const label=folderStatus(item.state,item.limits);
      if(item.state!=="checked" && item.complete) problems.set(i,label);
      const failures=Object.entries(item.failures||{}).map(([why,n])=>n+" "+why);
      for(const [why,n] of Object.entries(item.verificationFailures||{})) failures.push(n+" recheck "+why);
      const tags=item.kind==="embedded";
      lines.push([tags?"Embedded tags":"Filenames",label,
        tags?item.inspected+" inspected":item.entries+" entries",item.eligible+" eligible",
        item.cached && item.cached+" cached",...failures,item.cacheError && "Cache unavailable"]
        .filter(Boolean).join(" · "));
    }
    const target=group.querySelector("small"),text=lines.join("\n") || "Waiting to check";
    if(target.textContent!==text) target.textContent=text;
    target.dataset.tone=problems.has(i)?"error":active?"measure":"success";
  }
  const issue=problems.size===1?[...problems.values()][0]:
    problems.size?problems.size+" folders need attention":"";
  const progress=active?["Indexing in background",embedded.length && total("inspected")+" inspected",
    total("failed") && total("failed")+" failed"].filter(Boolean).join(" · "):"";
  const last=Math.max(...records.map(r=>r.checkedAt||0)) || checkedAt;
  const status=active?progress:last?"Last check · "+new Date(last*1000).toLocaleTimeString():"";
  if($("folderState").textContent!==status) $("folderState").textContent=status;
  if(showVideo){
    const hint=$("compareNote"),message=progress || (issue?issue+" · See "+settingPath("compareFolders"):
      embedded.length?"Embedded check complete":"");
    hint.dataset.tone=issue?"error":active?"measure":"success";
    hint.hidden=!message;
    if(hint.textContent!==message) hint.textContent=message;
  }
}
function comparisonDetails({info}){
  const fields={};
  for(const [key,limit] of [["site",255],["id",128],["title",500],["author",500]]){
    const value=info[key];
    if(typeof value==="string" && Array.from(value).length<=limit) fields[key]=value;
  }
  return fields;
}
function comparisonNames(row,result){
  const original=row.info.title?.replace(/[<>:"/\\|?*\x00-\x1f\u202a-\u202e\u2066-\u2069]/g,"_").trim();
  const confirmed=result?.provisional?null:result?.filename;
  return row.error?[]:[confirmed?.replace(/\.[^.]+$/,""),original].filter(s=>s && s.length<=1024);
}
function compareReview(refresh=false,poll=false){
  const roots=snapshot?.settings.compareFolders||[];
  const version=snapshot?.folderVersion;
  folderControls();
  if(refresh){
    bulkCheck=null;
    for(const row of displayedRows()) row.inspections?.clear();
  }
  if(folderListKey!==version){
    folderListKey=version;
    undo=[];
    for(const row of displayedRows()){
      row.folderDuplicate=row.folderRepeat=false;
      clearFolderEvidence(row);
    }
    clearTimeout(comparisonTimer);
    ++comparisonRun;
    comparisonKey=null;
    folderRows(roots);
    $("folderState").textContent=!version?"Update the helper to compare filenames.":
      snapshot.settings.compareOptions?"":"Update the helper when idle for subfolder and metadata checks.";
  }
  const incremental=!!(busy && scanning && autoStarted);
  if(busy && !incremental && !refresh && !submittingUpgrade){
    clearTimeout(comparisonTimer);
    ++comparisonRun;
    comparisonKey=null;
    return;
  }
  // Appending a row must not restart the timer or discard a slow NAS response.
  // Drain newly published rows after this batch, then reconcile all rows at completion.
  if(incremental && online && !refresh && !poll && pendingComparison===comparisonRun) return;
  let candidates=roots.length?displayedRows().filter(row=>row.names?.length):[];
  if(incremental && online && !refresh && !poll){
    const changed=candidates.filter(row=>comparedInputs.get(row)!==comparisonInput(row));
    if(!changed.length) return;
    // A new batch replaces the scheduled poll. Include earlier rows if
    // their matches were based on an unfinished folder index.
    if(!indexingFolders) candidates=changed;
  }
  const names=candidates.map(row=>row.names);
  const inputs=candidates.map(comparisonInput);
  const options=Object.values(snapshot?.settings.compareOptions||{});
  const embedded=snapshot?.embeddedComparison===true && options.some(v=>v.embedded)?
    candidates.map(({info})=>({sourceId:/^src[0-9a-f]{61}$/.test(info.sourceId)?info.sourceId:"",
      multiple:info.multiple===true})):undefined;
  // Filename-only checks also need the original author and title when
  // the current pattern omits them or adds a date and quality.
  const details=snapshot?.settings.compareOptions?
    candidates.map(comparisonDetails):undefined;
  const key=roots.length && online && names.length?JSON.stringify([version,incremental,names,details,embedded]):"";
  if(!refresh && !poll && key===comparisonKey && (!key || candidates.every((r,i)=>r===comparedRows[i]))) return;
  comparedRows=candidates;
  comparisonTask=null;
  clearTimeout(comparisonTimer);
  const run=++comparisonRun;
  comparisonKey=key;
  if(!poll && !refresh) for(const row of displayedRows()){
    if(!key || comparedInputs.get(row)!==comparisonInput(row)) clearFolderEvidence(row);
  }
  const hint=$("compareNote");
  hint.dataset.tone=online?"":"unavailable";
  hint.hidden=!roots.length || !names.length;
  if(!key && !((refresh || poll) && roots.length && online)){
    if(roots.length && !online) hint.textContent="Duplicate check offline";
    return;
  }
  if(!poll){
    // Removing an accepted card does not invalidate other rows' unchanged inputs.
    for(const row of candidates) if(comparedInputs.get(row)!==comparisonInput(row)) row.incompleteCoverage=true;
    hint.textContent="Checking for duplicates…";
    $("folderState").textContent="Checking folders…";
  }
  if(incremental) pendingComparison=run;
  async function compare(){
    if(run!==comparisonRun) return;
    if(suspended || panel.hidden){comparisonKey=null;pendingComparison=undefined;return;}
    const query={op:"compareNames",names,details,refresh,indexMode:poll?"poll":"review"};
    try{
      const reply=await send({...query,includeCandidates:true});
      if(run!==comparisonRun || suspended || panel.hidden) return;
      if(reply.folderVersion!==version){
        comparisonKey=null;
        return status();
      }
      const coverage=(report,kind)=>report.states.map((state,i)=>({
        root:i,state,complete:state!=="indexing",...report.progress?.[i],kind,limits:report.limits?.[i]}));
      const records=coverage(reply,"names");
      let tags,unavailable=false;
      if(embedded){
        try{
          tags=await send({...query,embedded,folderVersion:version,
            includeCandidates:!!reply.candidateScan,candidateScan:reply.candidateScan});
        }catch{unavailable=true;}
        if(run!==comparisonRun || suspended || panel.hidden) return;
        if(tags && tags.folderVersion!==version){comparisonKey=null;return status();}
        if(tags) records.push(...coverage(tags,"embedded"));
      }
      showCoverage(records,reply.checkedAt,names.length);
      if(unavailable){
        hint.dataset.tone="unavailable";
        $("folderState").textContent=hint.textContent="Embedded check unavailable · Refresh to retry";
        hint.hidden=!names.length;
      }
      const displayed=new Set(displayedRows());
      const incomplete=unavailable || records.some(record=>!record.complete || record.state!=="checked" || record.failed ||
        Object.keys(record.verificationFailures||{}).length);
      candidates.forEach((row,i)=>{
        if(!displayed.has(row)) return;
        if(comparisonInput(row)!==inputs[i]){
          comparisonKey=null;
          return;
        }
        comparedInputs.set(row,inputs[i]);
        const hit=tags?.embedded[i],folder=roots[reply.matches[i]]?.path;
        if(!hit?.quality && !unavailable) row.folderDuplicate=false;
        if(hit && (hit.quality || !folder)) matchLabel(row,roots[hit.root].path,"embedded",hit.quality);
        else if(!unavailable || !row.matchQuality) matchLabel(row,folder,reply.reasons?.[i]);
        row.incompleteCoverage=incomplete;
        updateFolderCandidates(row,reply.candidates?.[i],reply.candidateOverflow?.[i]);
        if(tags?.candidates) updateFolderCandidates(row,tags.candidates[i],tags.candidateOverflow?.[i],true);
        // Prune only after both passes so a redraw keeps this review’s confirmations.
        const retained=new Set(row.folderCandidates.map(hit=>candidateReview(row,hit)));
        for(const [key,state] of row.inspections||[]) if(!retained.has(state)) row.inspections.delete(key);
        matchLabel(row,row.match,row.matchReason,row.matchQuality);
      });
      indexingFolders=records.some(item=>!item.complete);
      selection();
      if(indexingFolders && run===comparisonRun) comparisonTimer=setTimeout(()=>{
        if(run!==comparisonRun || panel.hidden || suspended || (busy && !scanning && !submittingUpgrade)) return;
        compareReview(false,true);
      },850);
    }catch{
      if(run!==comparisonRun) return;
      hint.hidden=!names.length;
      for(const row of candidates) row.incompleteCoverage=true;
      selection();
      hint.dataset.tone="error";
      $("folderState").textContent=hint.textContent="Duplicate check failed · Run "+settingPath("refreshFolders");
    }finally{
      if(comparisonTask?.run===run){comparisonTask=null;scheduleProgress();}
      if(pendingComparison===run){
        pendingComparison=undefined;
        if(run===comparisonRun && online && scanning && !panel.hidden && !suspended) compareReview();
      }
    }
  }
  let request;
  comparisonTask={run,start:()=>request??=compare()};
  comparisonTimer=setTimeout(comparisonTask.start,refresh || poll?0:180);
}
click($("addFolder"),async()=>{
  const field=$("comparePath"),path=field.value.trim();
  await editComparison({path,add:true},folderScope(snapshot));
  if(field.value.trim()===path) field.value="";
});
async function refreshMatches(){
  await command({op:"status",reviewing:true});
  compareReview(true);
}
function refreshMatchesButton(dialog){
  const button=el("button","Refresh matches");
  click(button,async()=>{
    dialog?.close();
    await refreshMatches();
  });
  return button;
}
click($("refreshFolders"),refreshMatches);
click($("checkDestination"),()=>command({op:"status",refresh:true}));
let tagFieldId=0;
function tagEditor(box, apply, {list,reset,resetLabel}={}){
  box.className="tagEditor";
  const label=el("label","Tags (one per line)");
  label.append(el("small","Press Enter between tags. Spaces and commas stay in the same tag. Use key=value for a named tag."));
  const input=el("textarea");
  input.rows=3;
  input.autocomplete="off";
  input.spellcheck=false;
  const field=el("div");
  if(list){
    field.className="tagInput";
    field.append(list);
    input.rows=2;
  }
  label.htmlFor=input.id="tagField"+(++tagFieldId);
  field.append(input);
  const mode=el("select");
  mode.setAttribute("aria-label","Tag edit mode");
  mode.add(new Option("Merge","merge"));
  mode.add(new Option("Replace","replace"));
  const waiting=box===$("waitingTagForm");
  if(waiting || box===$("reviewTagForm")) mode.add(new Option("Remove","remove"));
  const button=el("button","Apply tags");
  const status=el("small");
  status.setAttribute("role","status");
  const actions=el("div");
  actions.className="tagActions actionRow";
  actions.append(mode,button);
  const clear=reset && el("button",resetLabel);
  const instructions=el("small");
  function describe(){
    instructions.textContent=mode.value==="merge"?
      "Merge adds tags and updates matching keys.":mode.value==="remove"?
      "Remove exact, case-sensitive tags from "+(waiting?"selected waiting jobs":"all ready videos, including item edits")+
      ". Enter the complete key=value.":
      "Replace keeps only the lines you type. Leave the field empty to clear all tags.";
    if(list) input.placeholder=mode.value==="merge"?"Add tags…":"Enter replacement tags…";
  }
  let revision=0;
  input.oninput=()=>{revision++;};
  mode.onchange=()=>{
    revision++;
    describe();
    if(waiting) waitingTagControls();
    else if(box===$("reviewTagForm")) reviewTagControls();
  };
  describe();
  const run=async operation=>{
    status.textContent="";
    try{
      const result=await operation();
      status.dataset.tone="success";
      if(result) status.textContent=result;
    }catch(error){
      status.dataset.tone="error";
      status.textContent=error.message;
    }finally{
      reviewTagControls();
      waitingTagControls();
    }
  };
  click(button,()=>run(()=>apply({mode:mode.value,tags:input.value?input.value.split("\n"):[]})));
  if(clear){
    actions.append(clear);
    click(clear,()=>run(async()=>{
      const draft=revision;
      const result=await reset();
      if(result && draft===revision){
        input.value="";
        mode.value="merge";
        describe();
      }
      return result;
    }));
  }
  box.append(label,field,actions,instructions,status);
  return {mode,input,button,status,clear};
}

const emptyReviewTags=()=>({batch:new Map(),items:new Map(),editors:new Map(),heldSites:new Map()});
let reviewTags=emptyReviewTags(),reviewTagBusy=false;
const tagKey=row=>JSON.stringify([row.info.id,row.info.sourceId]);
const readyTagRows=()=>displayedRows().filter(row=>!row.error && !row.deferred &&
  (row===hlsRow?!$("hls").hidden:!!chosenFile(row)));
function savedTags(row){
  if(row.recovery) return row.recovery.savedTags;
  if(mode!=="page" || autoStarted || !Object.hasOwn(snapshot?.pendingTags||{},row.info.id)) return;
  const {id,sourceId,sourcePage}=row.info;
  const saved=snapshot.pendingSources?.[id];
  // A retained digest also identifies sources whose page URL could not be saved.
  if(saved?.sourceId && saved.sourceId===sourceId && (!saved.sourcePage || saved.sourcePage===sourcePage))
    return snapshot.pendingTags[id];
}
const baseTags=row=>savedTags(row) ?? row.info.tags ?? [];
function editedTags(row){
  if(!row) return;
  if(row.queueChoice) return row.queueChoice.editedTags;
  const key=tagKey(row);
  const batch=reviewTags.batch.get(key);
  return visibleTags(reviewTags.items.get(key)?.tags ?? batch?.tags ?? savedTags(row),batch?.omitted);
}
function reviewTagControls(){
  const ready=new Set(readyTagRows().map(tagKey));
  const issue=reviewAccessIssue() || reviewEditIssue();
  const disabled=!!issue;
  $("reviewTags").hidden=!snapshot?.tagEditing || !ready.size;
  reviewAction("editReviewTags",ready.size,issue || (!snapshot?.tagEditing?"Connect the updated helper to edit tags.":
    !ready.size?"Load video details or check a source before editing review tags.":""),
    "Applies to all ready videos in this review, including unchecked and hidden videos.");
  $("tagScope").textContent=reviewTagEditor.mode.value==="remove"?"All "+ready.size+" ready items, including unchecked and hidden videos.":ready.size===1?"Item tags override review tags. Review tags override detected or saved tags.":
    "All "+ready.size+" ready items. Item tags override review tags. Review tags override detected or saved tags.";
  reviewTagEditor.button.disabled=disabled || !ready.size;
  reviewTagEditor.clear.disabled=disabled || !reviewTags.batch.size;
  for(const {key,form,list,editor} of reviewTags.editors.values()){
    form.hidden=!snapshot?.tagEditing || !ready.has(key);
    list.disabled=disabled || form.hidden;
    if(!editor) continue;
    editor.button.disabled=disabled || form.hidden;
    editor.clear.disabled=disabled || !reviewTags.items.has(key);
  }
}
function resetReviewTags(){
  stopUpgrades();
  if(reviewDraft.active && !reviewDraft.active.submissions.size) reviewDraft.active=null;
  $("upgradeProblems").hidden=true;
  $("upgradeProblems").lastElementChild.replaceChildren();
  stoppedReview=null;
  reviewTags=emptyReviewTags();
  mergedReview=false;
  convertedHlsReview="";
  liveSavedChoices.clear();
  reviewUpgradeChoices.clear();
  dismissedTabs.clear();submittedTabs.clear();
  dismissedReviewKeys.clear();
  unavailableReviewPages.clear();
  latestDismissal=null;
  dismissalNotice("");
  reviewFilter="all";
  undo=[];
  $("reviewTags").open=false;
  reviewTagEditor.input.value="";
  reviewTagEditor.mode.value="merge";
  reviewTagEditor.mode.onchange();
  reviewTagEditor.status.textContent="";
}
const readTagRows=target=>readyTagRows().filter(row=>target===undefined || tagKey(row)===target)
  .map(row=>[tagKey(row),baseTags(row)]);
async function changeReviewTags(target,stage){
  if(!online || busy || reviewTagBusy) return;
  const review=reviewTags, href=location.href, rows=readTagRows(target);
  if(!rows.length) return;
  reviewTagBusy=true;
  selection();
  try{
    const commit=await stage(review,new Map(rows));
    if(review!==reviewTags || href!==location.href || suspended ||
       JSON.stringify(rows)!==JSON.stringify(readTagRows(target)))
      throw new Error("The review changed. Apply the tags again.");
    commit();
    updateReviewTags();
    return true;
  }finally{
    reviewTagBusy=false;
    selection();
  }
}
async function previewTagEdit(edit,tags){
  return (await send({op:"previewTags",edit,tags})).tags;
}
// A removed key also masks its inherited value. Plain tags match exactly.
const tagSlot=tag=>tag.includes("=")?tag.slice(0,tag.indexOf("=")+1):tag;
async function itemBase(base,removed,fromReview){
  if(!removed?.size) return base;
  // Raw metadata may still contain whitespace the helper normalizes during Merge.
  if(!fromReview) [base]=await previewTagEdit({mode:"merge",tags:[]},[base]);
  return base.filter(tag=>!removed.has(tagSlot(tag)));
}
// A batch omission hides exact effective tags without rewriting item edits.
// Reset removes the omission. Explicit later edits can restore a hidden tag.
function visibleTags(tags,omitted){
  return omitted?.size?tags.filter(tag=>!omitted.has(tag)):tags;
}
async function remainingOmissions(omitted,edit){
  if(!omitted?.size) return;
  const [added]=await previewTagEdit({mode:"replace",tags:edit.tags},[[]]);
  return new Set([...omitted].filter(tag=>!added.includes(tag)));
}
async function removeReviewTags(edit){
  let videos=0,count=0;
  const applied=await changeReviewTags(undefined,async(review,rows)=>{
    const inherited=await previewTagEdit({mode:"merge",tags:[]},[...rows.values()]);
    const entries=[...rows].map(([key,base],i)=>{
      const batch=review.batch.get(key)??{base,tags:inherited[i]};
      const tags=visibleTags(review.items.get(key)?.tags??batch.tags,batch.omitted);
      return {key,batch,tags};
    });
    const results=await previewTagEdit(edit,entries.map(entry=>entry.tags));
    const changes=new Map();
    entries.forEach(({key,batch,tags},index)=>{
      const removed=tags.filter(value=>!results[index].includes(value));
      if(!removed.length) return;
      videos++;
      count+=removed.length;
      changes.set(key,{...batch,omitted:new Set([...(batch.omitted||[]),...removed])});
    });
    return ()=>{for(const [key,batch] of changes) review.batch.set(key,batch);};
  });
  if(applied) return "Removed "+count+(count===1?" tag":" tags")+" from "+videos+(videos===1?" video.":" videos.");
}
async function applyBatchTags(edit){
  if(edit?.mode==="remove") return removeReviewTags(edit);
  const applied=await changeReviewTags(undefined,async(review,rows)=>{
    const next=new Map();
    if(edit){
      const inputs=[...rows].map(([key,base])=>{
        const previous=review.batch.get(key);
        return previous?.omitted && edit.mode==="merge"?previous.tags:base;
      });
      const results=await previewTagEdit(edit,inputs);
      const [added]=[...review.batch.values()].some(batch=>batch.omitted?.size)?
        await previewTagEdit({mode:"replace",tags:edit.tags},[[]]):[[]];
      for(const [index,[key,base]] of [...rows].entries()){
        const previous=review.batch.get(key)?.omitted;
        const omitted=previous && new Set([...previous].filter(tag=>!added.includes(tag)));
        next.set(key,{base,tags:results[index],omitted});
      }
    }
    // Validate every affected item Merge before publishing any change.
    const merged=new Map();
    for(const [key,item] of review.items){
      const batch=edit?next.get(key):review.batch.get(key);
      if(!batch || item.edit.mode!=="merge") continue;
      const inherited=edit?batch.tags:rows.get(key)??batch.base;
      const base=await itemBase(inherited,item.removed,!!edit);
      const [tags]=await previewTagEdit(item.edit,[base]);
      merged.set(key,{...item,tags});
    }
    return ()=>{
      if(!edit) review.batch.clear();
      for(const [key,tags] of next) review.batch.set(key,tags);
      for(const [key,tags] of merged) review.items.set(key,tags);
    };
  });
  if(applied) return edit?"Review tags applied.":"Review tags reset.";
}
const reviewTagEditor=tagEditor($("reviewTagForm"),applyBatchTags,{
  reset:()=>applyBatchTags(null),resetLabel:"Reset review tags"
});
reviewTagEditor.clear.id="resetTags";
click($("editReviewTags"),()=>{
  $("reviewTags").open=true;
  reviewTagEditor.input.focus();
});
click($("editFilename"),()=>{
  $("options").open=true;
  $("pattern").focus();
});
function itemTagEditor(row){
  const key=tagKey(row),viewKey=JSON.stringify([key,row===hlsRow]);
  const cached=reviewTags.editors.get(viewKey);
  if(cached){
    cached.row=row;
    return cached;
  }
  const details=el("details"),summary=el("summary"),form=el("div"),list=el("fieldset");
  details.className="itemTagEditor effectiveTags metadata";
  details.open=row.showTags??$("wide").checked;
  summary.className="editItemTags";
  list.setAttribute("aria-label","Tags for this video");
  form.append(list);
  details.append(summary,form);
  const entry={key,details,summary,list,form,row};
  reviewTags.editors.set(viewKey,entry);
  // Keep the draft and its controls when a quality change redraws this row.
  foldToggleCallbacks.set(details,()=>{
    entry.row.showTags=details.open;
    if(!details.open || entry.editor) return;
    entry.editor=tagEditor(form,async edit=>{
      const applied=await changeReviewTags(key,async(review,rows)=>{
        const previous=edit.mode==="merge"?review.items.get(key):undefined;
        const base=previous?.tags??review.batch.get(key)?.tags??rows.get(key);
        // Keep the displayed tags and the item-only layer in sync. A later
        // review edit must not turn inherited chips into item overrides.
        const [tags,local]=await previewTagEdit(edit,[base,previous?.edit.tags??[]]);
        const item={edit:{mode:previous?.edit.mode??edit.mode,tags:local},tags,removed:previous?.removed};
        const batch=review.batch.get(key);
        const omitted=await remainingOmissions(batch?.omitted,edit);
        return ()=>{
          if(batch) batch.omitted=omitted;
          review.items.set(key,item);
        };
      });
      if(!applied) return;
      const {input,mode}=entry.editor;
      if(input.value===edit.tags.join("\n") && mode.value===edit.mode){
        input.value="";
        mode.value="merge";
        mode.onchange();
      }
      return "Item tags applied.";
    },{
      list,
      reset:async()=>{
        const applied=await changeReviewTags(key,review=>()=>review.items.delete(key));
        if(applied) return "Item tags reset.";
      },
      resetLabel:"Reset item tags"
    });
    reviewTagControls();
  });
  return entry;
}

const waitingTagTickets=new Set();
let waitingTagBusy=false;
function waitingTagControls(){
  const count=page==="jobs" && snapshot?.tagEditing?waitingJobs().length:0;
  $("waitingTags").hidden=!count;
  const locked=!count || !online || waitingTagBusy;
  const disabled=locked || !waitingTagTickets.size;
  $("waitingAll").disabled=locked || waitingTagTickets.size===count;
  $("waitingNone").disabled=disabled;
  const label=waitingTagTickets.size+" of "+count+" selected";
  if($("waitingSelected").textContent!==label) $("waitingSelected").textContent=label;
  const extended=snapshot?.waitingTagReset===true;
  waitingTagEditor.mode.querySelector('[value="remove"]').disabled=!extended;
  waitingTagEditor.button.disabled=disabled || !extended && waitingTagEditor.mode.value==="remove";
  waitingTagEditor.clear.disabled=disabled || !extended || !snapshot.jobs.some(j=>waitingTagTickets.has(j.ticket) && j.canResetTags);
}
async function editWaitingTags(edit){
  const tickets=[...waitingTagTickets];
  if(!tickets.length || !online || waitingTagBusy) return;
  waitingTagBusy=true;
  waitingTagControls();
  try{
    const reply=await command({op:"editWaitingTags",tickets,edit});
    return reply.note;
  }finally{
    waitingTagBusy=false;
  }
}
const waitingTagEditor=tagEditor($("waitingTagForm"),editWaitingTags,{
  reset:()=>editWaitingTags({mode:"reset",tags:[]}),resetLabel:"Reset waiting tags"
});
function waitingJobs(){
  return snapshot.jobs.filter(job=>job.state==="Queued" && !job.retry);
}
for(const all of [true,false]) click($(all?"waitingAll":"waitingNone"),()=>{
  if(!online || waitingTagBusy || page!=="jobs" || !snapshot?.tagEditing) return;
  waitingTagTickets.clear();
  if(all) for(const job of waitingJobs()) waitingTagTickets.add(job.ticket);
  renderQueue();
});
foldToggleCallbacks.set($("waitingTags"),renderQueue);

function routing(){
  return !!snapshot?.settings.tagRoutes?.length;
}
function showDestination(row){
  const box=row.routeBox, route=row.route;
  box.replaceChildren();
  if(!route){
    if(!row.error && snapshot?.destination?.path && !routing()){
      const path=el("small","Save to "+snapshot.destination.path);
      path.className="routePath";
      box.append(path);
    }
    return;
  }
  const path=el("small");
  path.className="routePath";
  box.append(path);
  if(route.error){
    path.dataset.tone="error";
    path.textContent=route.error;
    const retry=el("button","Check destination again");
    click(retry,async()=>{delete row.route;await status();});
    box.append(retry);
    return;
  }
  if(!route.selected && route.options) path.dataset.tone="pending";
  path.textContent=route.selected?"Save to "+routeDestinationLabel(route.selected):
    route.options?"Choose a destination for this video":"Checking destination…";
  if(route.options?.length>1){
    for(const option of route.options){
      const button=el("button",routeDestinationLabel(option));
      button.className="routeChoice routePath";
      button.setAttribute("aria-pressed",String(route.selected===option));
      click(button,()=>{
        if(busy || row.route!==route) return;
        route.selected=option;
        showDestination(row);
        updatePreviews([row]);
        selection();
      });
      box.append(button);
    }
  }
}
function destinationGroups(items){
  const groups=new Map();
  for(const row of items){
    const route=row.route;
    if(!route?.options || route.options.length<2 || route.selected || route.error) continue;
    const paths=route.options.map(option=>option.path).sort();
    const key=JSON.stringify(paths);
    if(!groups.has(key)) groups.set(key,{paths,members:[]});
    groups.get(key).members.push({row,route});
  }
  return [...groups.values()];
}
function destinationOption({row,route},path){
  // A choice identifies this row's approved folder. Never reuse a token from
  // the first card, even when its display path is identical.
  if(row.route===route && !route.selected) return route.options.find(option=>option.path===path);
}
function resolveConflicts(items=readyTagRows()){
  const groups=destinationGroups(items),review=reviewTags,version=snapshot.routeVersion;
  if(!groups.length || reviewEditIssue() || !permittedReview()) return;
  const {dialog,body,footer}=reviewDialog("Resolve destination conflicts","destinationDialog");
  const actions=el("div"),message=el("small");
  body.append(el("p","Choose a folder for each group. Uncheck exceptions to decide on their cards. Choices apply to this review only."));
  for(const group of groups){
    const block=el("fieldset"),select=el("select"),count=group.members.length;
    block.className="routeGroup";
    const title=count+(count===1?" video":" videos");
    block.append(el("legend",title));
    select.setAttribute("aria-label","Destination for "+title);
    select.add(new Option("Choose a destination",""));
    const label=path=>routeDestinationLabel(destinationOption(group.members[0],path),displayCandidatePath(path));
    group.paths.forEach((path,index)=>select.add(new Option(label(path),String(index))));
    block.append(select);
    for(const path of group.paths) block.append(el("small",label(path)));
    for(const member of group.members)
      member.check=bulkCheckbox(block,displayCandidatePath(member.row.info.title),true,"routeMember");
    group.select=select;
    body.append(block);
  }
  const apply=el("button"),cancel=el("button","Cancel");
  cancel.autofocus=true;
  apply.id="applyDestinations";
  apply.className="primaryAction";
  message.setAttribute("role","alert");
  actions.className="actionRow";
  actions.append(cancel,apply);
  footer.append(message,actions);
  const choices=()=>groups.flatMap(({select,members,paths})=>members.filter(m=>m.check.checked)
    .map(member=>({member,option:destinationOption(member,paths[select.value])})));
  function update(){
    const selected=choices();
    const missing=selected.some(choice=>!choice.option);
    apply.disabled=!selected.length || missing;
    apply.textContent="Apply destinations ("+selected.length+")";
    message.textContent=!selected.length?"Select at least one video.":missing?"Choose a destination for each selected group.":"";
  }
  dialog.onchange=update;
  update();
  click(cancel,()=>dialog.close());
  click(apply,()=>{
    const selected=choices(),ready=new Set(readyTagRows());
    if(!selected.length || !permittedReview() || busy || reviewTagBusy || review!==reviewTags ||
        version!==snapshot.routeVersion || selected.some(({member,option})=>!option || !ready.has(member.row))){
      message.textContent="Destinations changed. Cancel and review the current choices again.";
      return;
    }
    for(const {member,option} of selected){
      member.route.selected=option;
      showDestination(member.row);
    }
    updatePreviews(selected.map(({member})=>member.row));
    dialog.close();
    selection();
    dialog.dataset.applied="true";
  });
  shadow.append(dialog);
  dialog.onclose=()=>finishDecision(dialog);
  dialog.showModal();
}
click($("resolveConflicts"),()=>resolveConflicts());
let routeReviewPending;
function reviewDestinations(){
  const pending=[];
  for(const row of readyTagRows()){
    if(!row.routeBox) continue;
    if(!routing()){
      if(row.route){
        delete row.route;
        showDestination(row);
        updatePreviews([row]);
      }
      continue;
    }
    const info={id:row.info.id,tags:row.info.tags??[]};
    const input={info,editedTags:editedTags(row)};
    const key=JSON.stringify([snapshot.routeVersion,snapshot.destination,input]);
    if(row.route?.key===key) continue;
    const route=row.route={key};
    showDestination(row);
    updatePreviews([row]);
    pending.push({row,route,input});
  }
  if(!pending.length) return routeReviewPending;
  const review=reviewTags;
  const apply=reviews=>{
    const active=review===reviewTags && permittedReview();
    for(const [i,{row,route}] of pending.entries()){
      if(row.route!==route) continue;
      if(!active){
        delete row.route;
        continue;
      }
      Object.assign(route,reviews[i]);
      route.selected=route.options?.length===1?route.options[0]:route.options?.find(option=>option.path===row.draftDestination);
      if(route.options?.length>1 || route.error) row.output.open=true;
      showDestination(row);
      updatePreviews([row]);
    }
    if(active) selection();
  };
  const metrics=scanning?.collection?.metrics,start=performance.now();
  if(metrics) metrics.destinationChecks+=pending.length;
  const request=send({op:"previewRoutes",routeVersion:snapshot.routeVersion,rows:pending.map(item=>item.input)})
    .then(reply=>apply(reply.routes),error=>apply(pending.map(()=>({error:error.message}))))
    .finally(()=>{
      if(metrics) metrics.destinationMs+=performance.now()-start;
      if(routeReviewPending===request){routeReviewPending=null;scheduleProgress();}
    });
  routeReviewPending=request;
  return request;
}
const filenameToken=key=>"{"+key+"}";
const fieldHelp={
  author:"Creator or author of the video",uploader:"Account that uploaded the video",
  date:"Publication date",published:"Full publication timestamp when available",uploaddate:"Upload date",
  quality:"Resolution with p, for example 1080p",height:"Video height in pixels",
  tags:"Effective tags after review edits",id:"Video identifier",site:"Source hostname"
};
const fieldTooltip=key=>[fieldHelp[key],"Insert "+filenameToken(key)+" at the cursor"].filter(Boolean).join(" · ");
const fields = ["title","author","uploader","date","uploaddate","quality","id","playlist","height","published",
  "site","headline","duration","tags","genre","language","views","likes","comments","categories"];
function metadata(row) {
  const h=chosenFile(row)?.height;
  return {...row.info,tags:editedTags(row) ?? row.info.tags,
    date:videoDate(row.info.published)?.slice(0,10),uploaddate:videoDate(row.info.uploaded)?.slice(0,10),quality:h?h+"p":null,height:h??null};
}
function displayValue(value) {
  if(Array.isArray(value)) return value.join(", ");
  return value==null?"":String(value);
}
function hasFilenameValue(text){
  // Match Python's str.strip, including U+0085 and excluding the BOM.
  return /[^\p{White_Space}\u001c-\u001f]/u.test(text);
}
function parseFilenamePattern(pattern){
  if(!pattern.length || Array.from(pattern).length>180) throw new Error("Enter 1 to 180 characters.");
  if(/[\ud800-\udfff]/u.test(pattern)) throw new Error("Use complete Unicode characters.");
  const parts=[];
  let current=parts;
  for(const part of pattern.split(/(\{\?|\{[a-z]+(?:\|\|[a-z]+)*\}|[{}])/g).filter(Boolean)){
    if(part==="{?"){
      if(current!==parts) throw new Error("Optional groups cannot be nested.");
      current=[];
    }else if(part==="}"){
      if(current===parts) throw new Error("Unexpected closing brace.");
      if(!current.some(item=>item.fields)) throw new Error("An optional group needs at least one field.");
      parts.push({group:current});
      current=parts;
    }else if(part==="{"){
      throw new Error("Use a field like {title} or {author||site}.");
    }else if(part.startsWith("{")){
      const keys=part.slice(1,-1).split("||");
      const unknown=keys.find(key=>!fields.includes(key));
      if(unknown) throw new Error("Unknown field "+unknown+".");
      current.push({fields:keys});
    }else{
      current.push(part);
    }
  }
  if(current!==parts) throw new Error("Close the optional group with a brace.");
  if(parts.every(item=>typeof item==="string")) throw new Error("Include at least one field, such as {title}.");
  return parts;
}
function expandFilename(parts,data){
  const missing=new Set(),omitted=new Set();
  function value(key){
    const raw=data[key];
    return Array.isArray(raw)?raw.map(displayValue).filter(hasFilenameValue).join(", "):displayValue(raw);
  }
  function render(items,optional=false){
    const unavailable=new Set();
    const text=items.map(part=>{
      if(typeof part==="string") return part;
      if(part.group) return render(part.group,true);
      const found=part.fields.map(value).find(hasFilenameValue);
      if(found!==undefined) return found;
      for(const key of part.fields) unavailable.add(key);
      return "Unknown";
    }).join("");
    for(const key of unavailable) (optional?omitted:missing).add(key);
    return optional && unavailable.size?"":text;
  }
  return {raw:render(parts),missing:[...missing],omitted:[...omitted]};
}
// Match the helper's stem_for and safe_title without sending unselected data to it.
function preview(row, pattern) {
  const file=chosenFile(row);
  if((!file?.height && file?.kind!=="hls") || row.error || !row.info.title) return "";
  let parts;
  try{parts=parseFilenamePattern(pattern);}
  catch{return "Check the filename pattern";}
  const {raw,missing,omitted}=expandFilename(parts,metadata(row));
  const clean=raw.replace(/[<>:"/\\|?*\x00-\x1f\u202a-\u202e\u2066-\u2069]/g,"_")
    .replace(/[\p{White_Space}\u001c-\u001f]+/gu," ");
  let stem=clean.replace(/^[. ]+|[. ]+$/g,"")||"Video";
  if(/^(con|prn|aux|nul|com\p{Decimal_Number}|lpt\p{Decimal_Number})(\.|$)/iu.test(stem)) stem="_"+stem;
  const full=stem+"."+file.ext;
  const bytes=new TextEncoder().encode(stem);
  const maximum=(routing()?row.route?.selected:snapshot?.destination)?.maxBytes;
  // Render the pattern immediately. Only the chosen filesystem can tell us
  // where to shorten it, and a provisional name must not drive duplicate checks.
  if(!maximum) return {filename:full,provisional:true,missing,omitted};
  const ext=Math.max(1+file.ext.length,$("metadata").checked?5:0);
  const limit=Math.min(Number($("nameLimit").value)||maximum,maximum-ext);
  if(limit<8) return "Not enough room for the filename";
  if(bytes.length>limit){
    // Skip truncated UTF-8 code points at the two cut edges.
    const tail=Math.min(40,Math.floor(limit/4));
    let a=limit-tail-3, b=bytes.length-tail;
    while((bytes[a]&192)===128) --a;
    while((bytes[b]&192)===128) ++b;
    const decode=new TextDecoder("utf-8",{ignoreBOM:true});
    stem=decode.decode(bytes.slice(0,a))+"…"+decode.decode(bytes.slice(b));
  }
  return {filename:stem+"."+file.ext,full,limit,missing,omitted};
}
function showFilenameError(message){
  const input=$("pattern");
  input.setCustomValidity(message);
  input.setAttribute("aria-invalid",String(!!message));
  $("patternError").textContent=message;
  $("patternError").hidden=!message;
}
function validateFilenameInput(){
  try{parseFilenamePattern($("pattern").value);showFilenameError("");}
  catch(error){showFilenameError(error.message);}
}
function showPatternAction(message){
  $("patternAction").textContent=message;
  $("patternAction").hidden=!message;
}
function insertFilenameField(key){
  $("options").open=true;
  const input=$("pattern"),token=filenameToken(key);
  const start=input.selectionStart,end=input.selectionEnd;
  input.focus({preventScroll:true});
  if(Array.from(input.value.slice(0,start)+token+input.value.slice(end)).length>180){
    showPatternAction("The filename pattern can contain at most 180 characters.");
    return;
  }
  input.setRangeText(token,start,end,"end");
  autosave("pattern");
}
for(const key of fields){
  const option=new Option(filenameToken(key),key);
  option.title=fieldTooltip(key);
  $("patternFields").append(option);
}
$("patternFields").addEventListener("change",event=>{
  if(!event.isTrusted || !event.target.value) return;
  const key=event.target.value;
  event.target.value="";
  insertFilenameField(key);
});
$("makeOptional").addEventListener("mousedown",event=>event.preventDefault());
click($("makeOptional"),()=>{
  const input=$("pattern");
  const start=input.selectionStart,end=input.selectionEnd,direction=input.selectionDirection;
  const fragment=input.value.slice(start,end);
  const group="{?"+fragment+"}";
  input.focus({preventScroll:true});
  try{
    parseFilenamePattern(group);
    parseFilenamePattern(input.value.slice(0,start)+group+input.value.slice(end));
  }catch(error){
    showPatternAction("Select a complete field and its surrounding text. "+error.message);
    return;
  }
  input.setRangeText(group,start,end,"select");
  input.setSelectionRange(start+2,end+2,direction);
  autosave("pattern");
});
function displayedRows(){
  return hlsRow?[hlsRow,...rows]:rows;
}
function updatePreviews(items=displayedRows()){
  const pattern=$("pattern");
  const valid=pattern.checkValidity();
  let sample;
  if(valid) for(const row of displayedRows()){
    const result=preview(row,pattern.value);
    if(result?.filename){
      sample=result;
      break;
    }
  }
  $("patternPreview").hidden=!sample;
  $("patternPreview").querySelector("code").textContent=sample?.filename??"";
  for(const row of items){
    if(!row.output) continue;
    let result=preview(row,pattern.value);
    if(!valid && result) result="Check the filename pattern";
    row.names=comparisonNames(row,result);
    row.output.hidden=!result && !row.routeBox.childNodes.length;
    row.output.replaceChildren();
    if(row.output.hidden) continue;
    const summary=el("summary","Filename & destination");
    if(result) summary.append(el("code",result.filename||result));
    row.output.append(summary);
    if(result?.provisional) row.output.append(el("small","The destination’s filename limit may shorten this name."));
    if(result?.full && result.full!==result.filename){
      row.output.append(el("small","Full pattern before shortening to "+result.limit+" bytes"),el("code",result.full));
    }
    if(result?.missing?.length) row.output.append(el("small","Unavailable · "+result.missing.map(filenameToken).join(", "),"unavailable"));
    if(result?.omitted?.length) row.output.append(el("small","Optional fields omitted · "+result.omitted.map(filenameToken).join(", ")));
    row.output.append(row.routeBox);
  }
}
async function removeTag(row,tag,index){
  const key=tagKey(row);
  const applied=await changeReviewTags(key,async(review,rows)=>{
    const tags=editedTags(row);
    if((tags??rows.get(key))[index]!==tag) throw new Error("The tags changed. Check the list again.");
    const item=review.items.get(key);
    const edit=item?.edit??{mode:"merge",tags:[]};
    // A detected chip can still read "trip = old" before the first helper edit.
    const [current,selected]=tags?[tags,[tag]]:
      await previewTagEdit({mode:"merge",tags:[]},[rows.get(key),[tag]]);
    const slot=tagSlot(selected[0]??tag);
    const removed=new Set(item?.removed).add(slot);
    const local=edit.tags.filter(value=>tagSlot(value)!==slot);
    // Keep tags hidden by a review removal in the underlying item. Resetting
    // the review must restore them after an unrelated chip was removed.
    const underlying=item?.tags??review.batch.get(key)?.tags??current;
    const remaining=underlying.filter(value=>tagSlot(value)!==slot);
    return ()=>{
      review.items.set(key,{edit:{...edit,tags:local},removed,tags:remaining});
      const {editor}=row.tagEntry;
      if(editor) editor.status.textContent="Tag removed from this video.";
    };
  });
  if(!applied) return;
  const {list,editor}=row.tagEntry;
  const buttons=list.querySelectorAll("button");
  (buttons[index]??buttons[index-1]??editor.input).focus({preventScroll:true});
}
function showEffectiveTags(row){
  const tags=editedTags(row)??baseTags(row);
  const {summary,list}=row.tagEntry;
  summary.textContent="Tags & metadata · "+tags.length;
  list.replaceChildren();
  tags.forEach((tag,index)=>{
    const chip=el("span"),text=el("span",tag),remove=el("button","×");
    chip.className="tagChip";
    text.className="tagText";
    remove.title="Remove "+tag+" from this video";
    remove.setAttribute("aria-label",remove.title);
    click(remove,()=>removeTag(row,tag,index));
    chip.append(text,remove);
    list.append(chip);
  });
}
function updateReviewTags(){
  for(const row of displayedRows()){
    if(row.savedReviewChoices) showSavedReviewChoices(row);
    if(!row.tagEntry) continue;
    showEffectiveTags(row);
    if(row.metadataDetails){
      const details=showMetadata(row);
      row.metadataDetails.replaceWith(details);
      row.tagEntry.metadata=row.metadataDetails=details;
    }
  }
  updatePreviews();
}
function showMetadata(row) {
  const details=el("div");
  const data=metadata(row);
  const list=el("dl"),technical=el("dl");
  const file=chosenFile(row);
  if(row.recovery){
    const {id,height}=row.recovery;
    technical.append(el("dt","Saved choice"),el("dd",(webId(id)?"Saved reference ":"Video ID ")+id+(height?" · "+height+"p":"")));
    if(!viewPages(row).length) technical.append(el("dt","Source"),el("dd","Source page unavailable"));
  }
  if(file?.url){
    const media=new URL(file.url);
    const type=file.kind==="hls"?["HLS",file.audio]:mode==="page" && hlsSources.length?["Direct file"]:[];
    const source=el("dd",[...type,file.via||"File",media.hostname,media.pathname.split("/").filter(Boolean).pop()].filter(Boolean).join(" · "));
    source.className="mediaSource";
    technical.append(el("dt","Source"),source);
  }
  const labels={description:"Description",heights:"Available resolutions",license:"License"};
  const diagnosticFields=["id","height","headline","language","views","likes","comments","license"];
  for(const key of [...fields,"heights","description","license"]){
    const value=displayValue(data[key]);
    if(!value) continue;
    const term=el("dt");
    if(fields.includes(key)){
      const button=el("button",filenameToken(key));
      button.title=fieldTooltip(key);
      click(button,()=>insertFilenameField(key));
      term.append(button);
    } else term.textContent=labels[key]||key;
    const tone=key==="title"?"title":["height","heights","duration","views","likes","comments"].includes(key)?"measure":"";
    (diagnosticFields.includes(key)?technical:list).append(term,el("dd",value,tone));
  }
  details.append(list);
  if(technical.childElementCount){
    const fold=el("details");
    fold.className="videoDiagnostics";
    fold.open=row.showDiagnostics??$("wide").checked;
    foldToggleCallbacks.set(fold,()=>{row.showDiagnostics=fold.open;});
    fold.append(el("summary","Diagnostics"),technical);
    details.append(fold);
  }
  return details;
}
function appendFileDetails(card,row){
  row.hint=el("small");
  row.hint.className="match";
  row.candidateDetails=el("details");
  row.candidateDetails.open=!!row.showCandidates;
  foldToggleCallbacks.set(row.candidateDetails,()=>{row.showCandidates=row.candidateDetails.open;});
  row.candidateSummary=el("summary");
  row.candidateSummary.className="folderCandidates";
  row.candidateSummary.tabIndex=0;
  row.candidateList=el("div");
  row.candidateDetails.append(row.candidateSummary,row.candidateList);
  row.folderOverride=el("button");
  row.folderOverride.className="folderOverride";
  click(row.folderOverride,()=>{
    row.ignoreFolderMatches=!row.ignoreFolderMatches;
    if(row.ignoreFolderMatches) row.folderDuplicate=false;
    matchLabel(row,row.match,row.matchReason,row.matchQuality);
    selection();
    showExceptions();
    if(row.card?.hidden){
      reviewFilter="all";
      selection();
      row.folderOverride.focus();
    }
  });
  card.append(row.hint);
  // Switching quality can turn an upgrade into a duplicate without
  // changing the filename or triggering a new comparison.
  matchLabel(row,row.match,row.matchReason,row.matchQuality);
  renderFolderCandidates(row);
  row.routeBox=el("div");
  showDestination(row);
  row.output=el("details");
  row.output.open=row.showName??$("wide").checked;
  foldToggleCallbacks.set(row.output,()=>{row.showName=row.output.open;});
  row.output.className="preview";
  if(!row.error){
    row.tagEntry=itemTagEditor(row);
    showEffectiveTags(row);
    row.metadataDetails=showMetadata(row);
    const details=row.tagEntry.details;
    if(row.tagEntry.metadata) row.tagEntry.metadata.replaceWith(row.metadataDetails);
    else details.insertBefore(row.metadataDetails,details.children[1]);
    row.tagEntry.metadata=row.metadataDetails;
    card.append(details);
  }else{
    const details=el("details");
    details.className="metadata";
    details.open=row.expanded??$("wide").checked;
    foldToggleCallbacks.set(details,()=>{row.expanded=details.open;});
    details.append(el("summary","Tags & metadata"),showMetadata(row));
    card.append(details);
  }
  card.append(row.output);
  updatePreviews([row]);
}
function videoAddress(value){
  if(typeof value!=="string" || !/^[\x21-\x7e]+$/.test(value) || value.includes("\\")) return null;
  const href=safeRecoveryPage(value);
  return href && !playlistPage(new URL(href))?href:null;
}
function viewPages(row){
  const here=mode==="page" && !row.recovery && videoAddress(current);
  return [...new Set([row.info.sourcePage,row.info.originalPage,row.reviewPage,row.tabPage,
    row.recovery?.url,row.recoveryPage,row.deferred?.url,here].map(videoAddress).filter(Boolean))];
}
function revealVideo(row){
  const {primary,byPlayer}=inspectPage(document,location.href);
  const address=row && chosenFile(row)?.url;
  const matches=address?[...byPlayer].filter(([owner,evidence])=>owner?.localName==="video" &&
    evidence.videos.some(video=>[video.best,...video.alternates||[]].some(file=>file?.url===address))):[];
  const player=primary || (matches.length===1?matches[0][0]:null);
  player?.scrollIntoView({block:"center"});
}
function videoLink(href,label){
  const link=el("a",label);
  link.href=href;
  link.target="_blank";
  link.rel="noopener noreferrer";
  return link;
}
async function videoTabs(pages){
  if(!tabSupport || !canSignal || privateWindow()) return [];
  const tabs=await readBrowserTabs(500);
  const matches=new Map();
  for(const tab of Object.values(tabs||{})){
    const record=tab?.tubePocket || (tab?.streamOnly?tab:null);
    if(!record || record.info?.multiple || !/^[a-f0-9]{32}$/.test(record.token)) continue;
    const href=videoAddress(record.page);
    if(pages.includes(href) && record.token!==pageToken) matches.set(record.token,href);
  }
  return [...matches];
}
function sourcePages(addresses){
  return [...new Set([addresses].flat().map(videoAddress).filter(Boolean))];
}
const sourceMenus=new WeakMap();
let sourceChoiceId=0;
function sourceControls(addresses,{label="Open source",currentAddresses=()=>addresses,
  isActive=()=>true,onCurrent=()=>revealVideo()}={}){
  const group=el("div"),pages=sourcePages(addresses),href=pages[0];
  const trigger=href?videoLink(href,label):el("button",label);
  group.className="sourceControls";
  trigger.className="sourceOpen viewVideo";
  group.append(trigger);
  if(!href){
    const explanation=el("small","Source page unavailable","unavailable");
    explanation.id="sourceUnavailable-"+ ++sourceChoiceId;
    trigger.disabled=true;
    trigger.setAttribute("aria-describedby",explanation.id);
    group.append(explanation);
    return group;
  }
  const options=el("div");
  options.className="viewTabs";
  options.id="sourceTabs-"+ ++sourceChoiceId;
  options.setAttribute("role","group");
  options.setAttribute("aria-label","Source tab choices");
  trigger.setAttribute("aria-controls",options.id);
  group.append(options);
  function showOptions(open){
    options.hidden=!open;
    trigger.setAttribute("aria-expanded",String(open));
    if(!open) options.replaceChildren();
  }
  showOptions(false);
  const visible=()=>group.isConnected && !group.closest("[hidden],.reviewFiltered") &&
    (!group.closest("dialog") || group.closest("dialog").open) && isActive();
  const valid=()=>{
    if(!visible()) return false;
    const fresh=sourcePages(currentAddresses());
    return fresh.length===pages.length && fresh.every((page,index)=>page===pages[index]);
  };
  const currentSource=()=>valid()?href:null;
  sourceMenus.set(trigger,currentSource);
  let intent=0;
  function closeOptions(focus=false){
    intent++;
    if(focus && !options.hidden) trigger.focus({preventScroll:true});
    showOptions(false);
  }
  async function openSource(){
    closeOptions(true);
    const clickIntent=intent, originPage=location.href;
    const active=()=>clickIntent===intent && location.href===originPage && valid();
    if(!active()) return;
    if(pages.includes(videoAddress(originPage))){onCurrent();return;}
    const fallback=()=>{
      if(!active()) return;
      const link=videoLink(href,"Open in new tab");
      sourceMenus.set(link,()=>active()?href:null);
      const check=event=>{if(!active()) event.preventDefault();};
      link.addEventListener("click",check);
      link.addEventListener("auxclick",check);
      return link;
    };
    const open=()=>{
      const link=fallback();
      if(!link) return;
      // Waiting for a tab can outlast browser permission to open a new one.
      if(navigator.userActivation?.isActive){
        options.append(link);
        try{link.click();}finally{link.remove();}
      }else{
        options.replaceChildren(link);
        showOptions(true);
        link.focus({preventScroll:true});
      }
    };
    const matches=await videoTabs(pages);
    if(!active()) return;
    if(matches.length===0) return open();
    if(matches.length===1){
      if(!await requestTabView(matches[0][0])) open();
      return;
    }
    let requesting=false;
    for(const [index,[token]] of matches.entries()){
      const button=el("button","Tab "+(index+1));
      click(button,async()=>{
        if(!active() || requesting) return;
        requesting=true;
        try{
          const stillOpen=(await videoTabs(pages)).some(([target])=>target===token);
          if(!active()) return;
          if(!stillOpen || !await requestTabView(token)) return open();
          if(active()) closeOptions(true);
        }finally{requesting=false;}
      });
      options.append(button);
    }
    options.append(fallback());
    showOptions(true);
    options.querySelector("button").focus({preventScroll:true});
  }
  group.openSource=openSource;
  trigger.addEventListener("click",event=>{
    if(!event.isTrusted || !valid()){event.preventDefault();return;}
    if(event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    openSource().catch(()=>note("Could not open the source page.",page,"error"));
  });
  trigger.addEventListener("auxclick",event=>{if(!valid()) event.preventDefault();});
  group.addEventListener("keydown",event=>{
    if(event.key==="Escape" && !options.hidden){
      event.preventDefault();
      event.stopPropagation();
      closeOptions(true);
    }
  });
  group.oncontextmenu=event=>{
    // Queue rows supply extra commands in the same popup.
    if(group.closest("[data-ticket]")?.oncontextmenu) return;
    showRowMenu(event,trigger);
  };
  return group;
}
const artworkTargets=new Map();
let artworkObserver, artworkCache=new Map(), artworkScope, artworkReads=0;
const thumbnailsEnabled=()=>snapshot?.settings.showThumbnails===true && $("showThumbnails")?.checked!==false;
function thumbnailAddress(value){
  if(typeof value!=="string" || !/^[\x21-\x7e]{1,4096}$/.test(value) || value.includes("\\")) return null;
  try{
    const image=new URL(value);
    return image.protocol==="https:" && !image.username && !image.password && !image.port && !image.hash &&
      !/\.(mp4|webm|m4v|m3u8|mpd)$/i.test(image.pathname)?image.href:null;
  }catch{return null;}
}
function loadCardThumbnails(){
  for(const [card,target] of artworkTargets){
    if(!card.isConnected || target.scope!==reviewTags){
      artworkObserver.unobserve(card);
      artworkTargets.delete(card);
      continue;
    }
    if(!target.near || card.hidden || !thumbnailsEnabled() || !permittedReview()) continue;
    const cache=artworkCache;
    if(!cache.has(target.url)){
      if(artworkReads>=2) continue;
      artworkReads++;
      const request=send({op:"thumbnail",version:3,approved:true,url:target.url})
        .then(({image})=>typeof image==="string" && image.length<=2_800_000 &&
          /^data:image\/(?:jpeg|png|webp|avif);base64,[A-Za-z0-9+/]+=*$/.test(image)?image:null,()=>null)
        .finally(()=>{artworkReads--;loadCardThumbnails();});
      cache.set(target.url,request);
    }
    artworkObserver.unobserve(card);
    artworkTargets.delete(card);
    cache.get(target.url).then(source=>{
      if(!source || !target.button.isConnected || target.scope!==reviewTags || !thumbnailsEnabled()) return;
      const image=el("img");
      image.alt="";
      image.decoding="async";
      image.onload=()=>{
        if(target.button.isConnected && target.scope===reviewTags && thumbnailsEnabled()) target.button.hidden=false;
      };
      image.onerror=()=>{target.button.hidden=true;target.button.replaceChildren();};
      image.src=source;
      target.button.replaceChildren(image);
    });
  }
}
function cardThumbnail(row,card,actions,openSource){
  const url=thumbnailAddress(row.info.thumbnail);
  if(!url || !thumbnailsEnabled() || !viewPages(row).length) return;
  if(artworkScope!==reviewTags){
    artworkCache=new Map();
    artworkScope=reviewTags;
  }
  artworkObserver??=new IntersectionObserver(entries=>{
    for(const entry of entries){
      const target=artworkTargets.get(entry.target);
      if(target) target.near=entry.isIntersecting;
    }
    loadCardThumbnails();
  },{root:$("videoList"),rootMargin:"100px 0px"});
  const button=el("button");
  button.className="videoThumbnail";
  button.hidden=true;
  button.setAttribute("aria-label","View video");
  click(button,openSource);
  actions.prepend(button);
  artworkTargets.set(card,{url,button,scope:reviewTags,near:false});
  artworkObserver.observe(card);
}
function videoActions(card,row,picker){
  const actions=el("div"),controls=el("div"),review=reviewTags;
  actions.className="videoActions";
  controls.className="videoControls";
  const source=sourceControls(viewPages(row),{
    label:row.error?"Open source":"View video",
    currentAddresses:()=>viewPages(row),
    isActive:()=>page==="videos" && review===reviewTags,
    onCurrent:()=>revealVideo(row)
  });
  if(row.error) source.firstElementChild.classList.add("reviewSource");
  if(picker) controls.append(picker);
  else if(card.id!=="hls" && chosenFile(row)?.height) controls.append(el("small",chosenFile(row).height+"p","measure"));
  controls.append(source);
  actions.append(controls);
  cardThumbnail(row,card,actions,()=>source.openSource?.());
  return actions;
}
document.addEventListener("visibilitychange",loadCardThumbnails);
function videoCard(row){
  delete row.forget;
  const line=el("label"); line.className="item";
  const check=el("input"); check.type="checkbox";
  row.check=check;
  if(row.override!==exceptionKey(row) || !selectable(row)) delete row.override;
  check.disabled=!selectable(row); check.checked=row.draftSelection ?? (eligible(row) && row.checked);
  check.onchange=evt=>{
    if(!evt.isTrusted) return;
    if(mode==="page") chooseDirect();
    row.checked=check.checked;
    row.folderRepeat=check.checked && !!row.folderDuplicate;
    row.explicitRepeat=check.checked && row.saved!=null;
    row.override=check.checked && (!meetsMinimum(chosenFile(row)) || goneFile(chosenFile(row)))?exceptionKey(row):undefined;
    showOverride();
    selection();
    logDirect();
  };
  const name=el("span",row.info.title||"Untitled");
  const file=chosenFile(row);
  const h=file?.height;
  const minimum=$("minimum").valueAsNumber;
  const low=h>0 && h<minimum;
  const why=row.error || (row.draftHeight?"Previously checked at "+row.draftHeight+"p · Recheck source quality":row.deferred?"Details skipped":!row.info.id?"Video identity unavailable":
    row.queued?"Already queued":row.quality && !file?"Quality unavailable. Choose again.":!file?"No eligible source found":
    goneFile(file)?"HTTP 410 · Select to retry":low?"Below your "+minimum+"p minimum":!h?"Unknown quality":"");
  const partial=file?.partial && !row.quality;
  const listed=partial && row.input?.heights?.find(height=>height>h);
  const status=el("small",[partial && h && "Best confirmed · "+h+"p",listed && listed+"p listed · Could not verify",
    partial && row.input?.sourceListFailed && "Source list incomplete. Higher qualities may be unchecked.",
    partial && !listed && !row.input?.sourceListFailed && "Quality check incomplete",why,file?.sizeBytes &&
    "Listed size "+units(file.sizeBytes)].filter(Boolean).join(" · "));
  status.className="videoStatus";
  status.dataset.tone=row.error || goneFile(file)?"error":low || partial || row.draftHeight?"pending":
    row.queued?"success":why?"unavailable":file?.sizeBytes?"measure":"";
  const overrideHint=el("span");
  function showOverride(){
    overrideHint.textContent=check.checked?"Minimum overridden for this video":"Select this video to override";
  }
  if(low && !check.disabled){
    showOverride();
    status.append(overrideHint);
  }
  if(row.retryItem){
    const retry=el("button","Retry");
    retry.className="retrySource";
    click(retry,()=>retrySource(row,retry));
    status.append(retry);
  }
  if(partial && canRecheck(row)){
    const retry=el("button","Recheck quality");
    retry.className="recheckQuality";
    click(retry,()=>recheckQuality(row));
    status.append(retry);
  }
  if(row.error || row.deferred || row.queued || !row.info.title || !row.info.id || !meetsMinimum(file) || goneFile(file))
    status.classList.add("exclusion");
  const card=el("article");
  card.className="videoCard";
  row.card=card;
  line.append(check,name);
  const picker=row.deferred?null:qualityControl(row);
  card.append(line,videoActions(card,row,picker));
  const priorKey=row.saved!=null?JSON.stringify([row.saved,priorFor(row.info)?.revision]):null;
  if(priorKey && row.dismissedPrior!==priorKey){
    card.classList.add("saved");
    const prior=el("span",priorText(row.saved,!check.disabled,row.upgrade && priorFor(row.info).highest));
    prior.className="prior";
    const dismiss=el("button","Dismiss notice");
    click(dismiss,()=>{
      // Keep the saved timestamp for repeat approval and leave folder checks mounted.
      row.dismissedPrior=priorKey;
      prior.remove();
      card.classList.remove("saved");
      status.hidden=!status.textContent;
      check.focus({preventScroll:true});
    });
    prior.append(dismiss);status.append(prior);
  }
  if(mode==="tabs" && row.saved!=null){
    const remove=el("button","Remove from review");
    remove.className="removeFromReview";
    click(remove,()=>{
      dismissedTabs.add(row.info.id);
      rows=rows.filter(r=>r!==row);draw();
    });
    status.append(remove);
  }
  if(row.sourceUnavailable){
    const dismiss=row.dismissUnavailable=el("button","Dismiss");
    dismiss.className="dismissUnavailable";
    dismiss.hidden=!canDismissUnavailable(row);
    dismiss.disabled=!!reviewEditIssue();
    click(dismiss,()=>dismissReviewSelection("dismissUnavailable",row));
    status.append(dismiss);
  }else delete row.dismissUnavailable;
  status.hidden=!status.textContent;
  card.append(status);
  row.savedChoiceBox=el("div");
  row.savedChoiceBox.className="savedReviewChoice";
  showSavedReviewChoices(row);
  card.append(row.savedChoiceBox);
  if(row.recovery){
    const actions=el("div");
    actions.className="line";
    row.forget=el("button","Forget item");
    row.forget.className="forgetItem";
    click(row.forget,()=>forgetSavedChoice(row));
    actions.append(row.forget);
    card.append(actions);
    row.forgetHelp=el("small");
    row.forgetHelp.hidden=true;
    card.append(row.forgetHelp);
  }
  if(row.deferred){
    const load=el("button",row.draftHeight!==undefined?"Recheck source quality":"Load details");
    load.className="loadDetails";
    load.disabled=busy;
    click(load,()=>row.draftHeight!==undefined?refreshDraftSources([row],true):loadDetails(row));
    card.append(load);
  }
  row.reviewIssue=el("small");
  row.reviewIssue.className="reviewIssue";
  row.reviewIssue.hidden=true;
  card.append(row.reviewIssue);
  appendFileDetails(card,row);
  return card;
}
function appendReview(row,recovery,refresh=true){
  if(reviewDismissed(row) || mode==="tabs" && excludedTabRow(row)) return;
  if(recovery) row.recovery=recovery;
  matchHistory(row);
  rows.push(row);
  const results=$("results");
  results.append(videoCard(row));
  if(refresh) selection();
}
function restoreVideoFocus(focused,card){
  if(!focused || !card || shadow.activeElement===focused) return;
  if(card.hidden || card.classList.contains("reviewFiltered")) return;
  const selector="button,select,input,textarea,a,summary";
  let target=focused;
  if(!card.contains(focused)){
    const matches=[...card.querySelectorAll(selector)].filter(node=>node.tagName===focused.tagName &&
      node.className===focused.className && node.getAttribute("aria-label")===focused.getAttribute("aria-label") &&
      node.textContent===focused.textContent && node.getAttribute("type")===focused.getAttribute("type"));
    target=matches.length===1?matches[0]:null;
  }
  if(target && target.checkVisibility() && !target.disabled) target.focus({preventScroll:true});
  else{
    card.tabIndex=-1;
    card.focus({preventScroll:true});
  }
}
function draw(){
  const scroll=$("videoList").scrollTop;
  const focused=shadow.activeElement,oldCard=focused?.closest("#results article");
  const row=oldCard && rows.find(row=>row.card===oldCard);
  rows.forEach(matchHistory);
  const stream=$("hls");
  $("results").replaceChildren(...(stream.hidden?[]:[stream]),...rows.map(videoCard));
  $("videoList").scrollTop=scroll;
  selection();
  if(oldCard) restoreVideoFocus(focused,oldCard===stream?stream:row?.card);
}
function units(n){
  if(n==null) return "—";
  let i=0;
  while(n>=1024&&i<3){n/=1024;i++;}
  return (i?n.toFixed(1):n)+" "+["B","KiB","MiB","GiB"][i];
}
function transferTotal(item){
  return item.segments?(item.projectedBytes ?? item.projectedVideoBytes):item.total;
}
function eta(item) {
  if(item.state==="Queued") return el("span","ETA pending","unavailable");
  const total=transferTotal(item);
  if(!(total>item.received) || item.idle>=5 || item.retry || item.state==="Paused")
    return el("span","ETA unavailable","unavailable");
  if(!(item.bps>0)) return el("span","ETA pending","pending");
  const seconds=Math.ceil((total-item.received)/item.bps);
  const h=Math.floor(seconds/3600),m=Math.floor(seconds/60)%60;
  const value=el("span","ETA "+(h?h+"h "+m+"m":(m?m+"m ":"")+seconds%60+"s"),"measure");
  if(item.projectedVideoBytes) value.title="Video "+value.textContent;
  return value;
}
function elapsed(ms){
  if(ms<1000) return "<1s";
  const seconds=Math.floor(ms/1000),minutes=Math.floor(seconds/60);
  return [minutes>=60 && Math.floor(minutes/60)+"h",minutes && minutes%60+"m",seconds%60+"s"].filter(Boolean).join(" ");
}
function progress(item){
  if(item.filename){
    const values=[item.received!=null && units(item.received),item.bps!=null && units(item.bps)+"/s avg",
      item.elapsedMs!=null && "Saved in "+elapsed(item.elapsedMs)].filter(Boolean).map(text=>el("span",text));
    if(item.resumed && item.elapsedMs!=null) values.at(-1).title=values.at(-1).textContent+" after resume";
    return values;
  }
  const size=transferTotal(item);
  const received=units(item.received),total=units(size);
  const [amount,unit]=received.split(" ");
  const hasTotal=!!size && size>=item.received;
  const bytes=el("span",hasTotal?(total.endsWith(" "+unit)?amount:received)+(item.segments?" / ~":" / ")+total:received,
    "measure");
  bytes.title=received+" received"+(hasTotal?(item.segments?" of approximately ":" of ")+total+
    (item.projectedVideoBytes?" for video":""):"");
  const complete=item.transferDiagnostics?.completed;
  const idle=item.retry || item.state==="Paused";
  const speed=idle || item.bps==null || item.state==="Queued"?
    el("span",idle || complete?"No rate":"Speed pending","unavailable"):
    el("span",units(item.bps)+"/s"+(complete?" avg":""),"measure");
  return [bytes,speed,complete?el("span","Transferred","success"):eta(item)];
}
function transferMeasurements(item){
  const measurements=el("div");
  measurements.className="transferMeasurements";
  if(item.segments){
    measurements.append(el("small","HLS segments · "+item.segmentsDone+" of "+item.segments,"measure"));
    if(item.state==="Downloading" && item.hlsParallel)
      measurements.append(el("small","Up to "+item.hlsParallel+" at a time","measure"));
    if(item.projectedVideoBytes)
      measurements.append(el("small","Estimated video size · "+units(item.projectedVideoBytes),"measure"));
  }
  const readers=item.transferDiagnostics?.activeReaders;
  if(Number.isFinite(readers)) measurements.append(el("small","Active readers · "+readers,"measure"));
  return measurements;
}
function transferDiagnostics(item){
  const data=item.transferDiagnostics;
  const details=el("div");
  details.className="transferDiagnostics";
  const labels={direct:"Direct file",hls:"HLS"};
  const tracks={file:"File",main:"Main stream",video:"Video",audio:"Audio"};
  const unavailable="Unavailable";
  const show=(label,text)=>details.append(el("small",label+" · "+text));
  const rate=value=>Number.isFinite(value)?units(value)+"/s":unavailable;
  show("Transfer type",labels[data.kind]||unavailable);
  show("Transfer track",tracks[data.track]||unavailable);
  show("Queue bandwidth limit",data.bandwidthBps===0?"Unlimited":rate(data.bandwidthBps));
  show(data.completed?"Completed transfer average":"Recent transfer rate",
    rate(item.retry && !data.completed?null:item.bps));
  details.append(el("small","Time across readers for this transfer attempt. Overlapping waits are added."));
  for(const [field,label] of [["requestSetupMs","Request setup"],["networkReadMs","Network reads"],
    ["pacingMs","Application pacing"],["coordinationMs","Reader coordination"],["diskWriteMs","Disk writes"]]){
    const ms=data[field];
    show(label,Number.isFinite(ms)?ms.toLocaleString()+" ms":unavailable);
  }
  return details;
}
function reveal(ticket){
  if(!ticket || page!=="jobs") return;
  const line=Array.from($("entries").children).find(node=>node.dataset.ticket===ticket);
  if(!line) return;
  const viewport=$("jobs");
  const r=line.getBoundingClientRect(),box=viewport.getBoundingClientRect();
  viewport.scrollTop+=r.top-box.top-Math.max(0,(box.height-r.height)/2);
  if(ticket===highlighted){
    line.tabIndex=-1;
    line.focus({preventScroll:true});
    line.scrollIntoView({block:"nearest"});
  }
}
click($("jumpRecent"),()=>reveal(snapshot?.jobs.find(j=>j.recent)?.ticket));
click($("resumeOthers"),()=>command({op:"resumeOthers",ticket:snapshot.solo}));

function downloadPicker(item,nextUp){
  const picker=el("select");
  picker.className="queuePick";
  picker.setAttribute("aria-label","Download options for #"+item.number);
  const placeholder=new Option("Download…","");
  placeholder.disabled=true;
  placeholder.hidden=true;
  picker.add(placeholder);
  const next=new Option(nextUp?"Next (already next)":"Next","next");
  next.disabled=nextUp;
  picker.add(next);
  picker.add(new Option("Now","now"));
  picker.add(new Option("Now + pause others","solo"));
  picker.value="";
  picker.title="Next moves this item to the front. Now uses an extra slot. Pausing others is temporary.";
  picker.onchange=async event=>{
    const op=picker.value;
    picker.value="";
    if(!event.isTrusted || !online || !["next","now","solo"].includes(op)) return;
    picker.disabled=true;
    try{
      await command({op,id:item.id,ticket:item.ticket});
      reveal(item.ticket);
    }catch(error){note(error.message,page,"error");}
    finally{picker.disabled=false;}
  };
  return picker;
}

// Firefox fires contextmenu before pointerup, which dismisses auto popovers.
const menu=$("rowMenu");
let rowMenuSource;
function validateSourceMenu(){
  if(menu.matches(":popover-open") && rowMenuSource && !rowMenuSource()) menu.hidePopover();
}
shadow.addEventListener("pointerdown",e=>{if(!menu.contains(e.target)) menu.hidePopover();},true);
window.addEventListener("pointerdown",e=>{if(e.target!==box) menu.hidePopover();},true);
let rowMenuInvoker;
menu.onkeydown=e=>{
  if(e.key!=="Escape") return;
  e.stopPropagation();
  menu.hidePopover();
  rowMenuInvoker?.focus({preventScroll:true});
};
function showRowMenu(e,anchor,actions){
  if(!e.isTrusted || e.defaultPrevented) return;
  const link=e.target.closest("a.viewVideo[href],.viewTabs a[href]");
  const readSource=link && sourceMenus.get(link);
  const source=readSource?.();
  if(!link && !actions) return;
  e.preventDefault();
  if(!source && !actions) return;
  menu.hidePopover();
  // Controls outside an open modal are inert, even when a popover is visible.
  const modal=anchor.closest("dialog[open]");
  if(modal && menu.parentNode!==modal){
    modal.append(menu);
    modal.addEventListener("close",()=>{
      if(menu.parentNode===modal){
        menu.hidePopover();
        shadow.append(menu);
      }
    },{once:true});
  }
  menu.replaceChildren();
  rowMenuSource=source?()=>readSource()===source:null;
  rowMenuInvoker=link || anchor;
  menu.setAttribute("aria-label",actions?"Queue actions":"Source page");
  const r=anchor.getBoundingClientRect();
  function place(){
    menu.style.left=clamp(e.clientX||r.left,4,innerWidth-menu.offsetWidth-4)+"px";
    menu.style.top=clamp(e.clientY||r.top,4,innerHeight-menu.offsetHeight-4)+"px";
  }
  if(source){
    const copy=el("button","Copy URL");
    menu.append(copy);
    click(copy,async()=>{
      // Queue polls can replace the link while the clipboard request is pending.
      const current=()=>{
        if(!menu.contains(copy) || !menu.matches(":popover-open")) return false;
        if(readSource()===source) return true;
        menu.hidePopover();
        return false;
      };
      if(!current()) return;
      try{
        await navigator.clipboard.writeText(source);
      }catch{
        if(!current()) return;
        const field=el("input");
        field.readOnly=true;
        field.setAttribute("aria-label","Source URL to copy");
        field.value=source;
        menu.replaceChildren(el("small","Press Ctrl+C to copy the selected URL."),field);
        place();
        field.focus();
        field.select();
        return;
      }
      if(current()){
        menu.hidePopover();
        link.focus({preventScroll:true});
        note("Source URL copied.");
      }
    });
  }
  actions?.((label,task,disabled=false)=>{
    const b=el("button",label);
    b.disabled=disabled;
    click(b,()=>{menu.hidePopover();return task();});
    menu.append(b);
    return b;
  });
  menu.showPopover();
  place();
  menu.querySelector(":enabled")?.focus();
}
function removeJob(item){
  if(confirm("Remove #"+item.number+" from the queue and discard any partial download?"))
    return command({op:"clearQueue",tickets:[item.ticket]});
}
function retryLabel(item){
  return item.resumable?"Resume":item.segments?"Restart":"Retry";
}
function queueTools(line,item,queued,nextUp){
  const {id,ticket}=item;
  const view=$("jobs");
  const move=async(op,before)=>{
    await command({op,id,ticket,before});
    reveal(ticket);
  };
  function queueActions(add){
    if(queued){
      add("Move to top",()=>move("next"),nextUp);
      add("Move to bottom",()=>move("move",null),!line.nextElementSibling?.querySelector(".handle"));
    }
    if(line.querySelector(".hold"))
      add(item.state==="Paused"?"Resume":"Pause",()=>holdTransfer(item));
    if(item.retry) add(retryLabel(item),()=>retry(item),!snapshot.settings.rights);
    add("Remove from queue",()=>removeJob(item)).className="remove";
  }
  const showMenu=e=>showRowMenu(e,line,online?queueActions:null);
  line.oncontextmenu=showMenu;
  if(!queued) return;
  const grip=el("button","⠿");
  grip.className="handle";
  grip.dataset.queueFocus="reorder";
  grip.title="Drag to reorder or click for actions";
  grip.setAttribute("aria-label","Move #"+item.number+" or open actions");
  line.prepend(grip);
  let dragged=false;
  grip.onclick=e=>{if(!dragged || !e.detail) showMenu(e);};
  grip.onpointerdown=start=>{
    if(!start.isTrusted || start.button || !start.isPrimary || !online) return;
    dragged=false;
    const pointer=start.pointerId;
    grip.setPointerCapture(pointer);
    let frame,mark,before,point=start;
    function clear(){
      if(mark) delete mark.dataset.drop;
      mark=null;
      cancelAnimationFrame(frame);
    }
    function track(){
      clear();
      if(!grip.hasPointerCapture(pointer)) return;
      const {clientX:x,clientY:y}=point;
      const r=view.getBoundingClientRect();
      if(x<r.left || x>r.right || y<r.top || y>r.bottom) return;
      const speed=y<r.top+22?-9:y>r.bottom-22?9:0;
      if(speed){
        view.scrollTop+=speed;
        frame=requestAnimationFrame(track);
      }
      const rows=Array.from($("entries").querySelectorAll(".handle"),g=>g.parentNode);
      const target=rows.find(row=>{
        const box=row.getBoundingClientRect();
        return y<box.top+box.height/2;
      });
      mark=target||rows.at(-1);
      before=target?.dataset.ticket??null;
      if(mark) mark.dataset.drop=target?"start":"end";
    }
    grip.onpointermove=e=>{
      if(e.pointerId!==pointer || !e.isTrusted) return;
      point=e;
      if(dragged || Math.abs(e.clientY-start.clientY)>4){dragged=true;track();}
    };
    grip.onpointerup=e=>{
      if(e.pointerId!==pointer || !e.isTrusted || !grip.hasPointerCapture(pointer)) return;
      if(dragged){point=e;track();}
      if(mark && before!==ticket) move("move",before).catch(err=>note(err.message,page,"error"));
      clear();
    };
    grip.onlostpointercapture=clear;
    grip.onkeydown=e=>{
      if(e.key==="Escape" && grip.hasPointerCapture(pointer)) grip.releasePointerCapture(pointer);
    };
  };
}
async function retry(item){
  const prior=pageTransfers.get(item.ticket),session=debugSession,href=current;
  await flush();
  const reply=await command({version:3,closeSaved:autoClose(),op:"retry",id:item.id,ticket:item.ticket});
  if(prior && href===location.href && href===current && !suspended && reply.added?.length){
    const context={...prior.context};
    trackTransfer(reply,session,context,prior.direct,[],prior);
    recordDebug(session,prior.hls?"retry_hls":"retry_direct",{...context,result:"queued"});
    observeTransfers(reply);
  }
}
async function reviewFailed(item,recheck){
  const prior=pageTransfers.get(item.ticket);
  if(!prior || current!==location.href || busy || mode!=="page" || autoStarted) return;
  autoChecked=true;
  submitted="";
  const href=current;
  switchPanel("videos");
  if(!prior.direct) recordDebug(debugSession,"find_stream");
  await inspectSingle(true,true);
  if(href!==location.href || current!==href || suspended || page!=="videos") return;
  if(prior.direct){
    const match=rows.find(row=>row.info.id===item.id);
    if(!match) return note("Direct file no longer listed. Reload the video page for fresh links.");
    note(goneFile(chosenFile(match))?"This file link returned HTTP 410. Reload the video page or choose a different version.":
      "Review the current direct file before downloading.");
    match.check?.scrollIntoView({block:"nearest"});
    return;
  }
  if(!hlsSources.length) return note("No stream found. Reload the video page and try again.");
  // Only the explicit recheck may contact the same playlist. Never probe
  // other playback candidates or submit a download on a queue action.
  const original=hlsSources.findIndex(source=>source.url===prior.address);
  if(recheck && original>=0 && autoEnabled() && visibleReview() && !hlsRequest && !busy){
    $("hlsSource").selectedIndex=original;
    $("hls").scrollIntoView({block:"nearest"});
    note("Review the stream below. Only Download selected starts a transfer.");
    return reviewHls(false);
  }
  if(!hlsReady && !hlsRequest){
    const index=hlsSource()?.info.id===item.id?-1:hlsSources.findIndex(source=>source.info.id===item.id);
    if(index>=0) $("hlsSource").selectedIndex=index;
    hlsError=item.state+". Choose another stream or reload the video page.";
    selection();
  }
  note(hlsSources.some(source=>source.observed)?"Playback links are available in the stream menu.":"Review the available streams.");
  $("hls").scrollIntoView({block:"nearest"});
}
function holdTransfer(item){
  return command({op:"hold",id:item.id,ticket:item.ticket,paused:item.state!=="Paused"});
}

async function command(data) {
  const read=data.op==="status",before=snapshot;
  const seq=++sequence;
  const reply=await send(data);
  if(read && seq!==sequence){
    if(snapshot===before) await status();
    return snapshot;
  }
  await applyMutation(seq,reply);
  notifyAccepted(reply);
  if(reply.note) note(reply.note,page,reply.sessionError || reply.historyError?"error":reply.completedChanged===0?"pending":"");
  if(reply.added?.length) reveal(reply.added[0]);
  return reply;
}
async function applyMutation(seq,reply){
  // A later read could have reached the helper before this write.
  // Reconcile once without repeating the command or discarding its receipt.
  if(seq!==sequence) return status();
  ++sequence;
  jobs(reply);
}
click($("clearPending"),async()=>{
  const {pending,pendingRevision:revision}=snapshot;
  if(pending.length && confirm("Forget "+pending.length+(pending.length===1?" saved choice":" saved choices")+
      "? Current jobs, downloaded files and your Videos review stay in place."))
    await command({op:"clearPending",pending,revision});
});
function forgetOperation(row){
  const pending=snapshot?.pending||[];
  if(!pending.some(item=>item.id===row.recovery.id && item.height===row.recovery.height)) return null;
  if(snapshot.canForgetPending===true) return "forgetPending";
  // Earlier helpers can forget the entire displayed list. With only one
  // saved choice that is the same operation, guarded by exact list equality.
  return pending.length===1?"clearPending":null;
}
async function forgetSavedChoice(row){
  if(busy || !online || !rows.includes(row)) return;
  const op=forgetOperation(row);
  if(!op) return;
  const {id,height,url}=row.recovery;
  const {pending,pendingRevision:revision}=snapshot;
  const choice=pending.find(item=>item.id===id && item.height===height);
  if(!choice) return note("Saved list changed. Review it again.");
  if(!confirm("Forget "+row.info.title+" from the saved queue? Downloads and files will stay untouched.")) return;
  const button=row.forget;
  button.disabled=true;
  try{
    const reply=await command(op==="forgetPending"?{op,approved:true,pending,choice,revision,recoveryKey:row.recovery.recoveryKey}:{op,pending,revision});
    if(!reply.pending.some(item=>item.id===id) && rows.includes(row)){
      rows.splice(rows.indexOf(row),1);
      row.card.remove();
      if(url) for(const [original,{page}] of manualReviewLinks){
        if(url===original || url===page) manualReviewLinks.delete(original);
      }
      selection();
    }
  }finally{
    button.disabled=false;
    if(rows.includes(row)) selection();
  }
}
function recoveryScope(){
  return JSON.stringify([current,snapshot.folderVersion,snapshot.routeVersion,snapshot.destination,config()]);
}
function ticketRequest(item,op){
  const {id,ticket,recoveryKey}=item;
  return {op,id,ticket,recoveryKey,folderVersion:snapshot.folderVersion};
}
async function recoverySource(saved,context){
  const {valid,signal,loaded}=context;
  if(saved.ticket){
    await send(ticketRequest(saved,"checkTicket"));
    return {info:{...saved,tags:saved.editedTags??saved.tags},best:{height:saved.height,ext:"mp4"}};
  }
  const cached=loaded.get(saved.id);
  const legacy=legacyHost && !webId(saved.id) && !saved.sourceWithheld && !saved.sourceId;
  const url=await knownRecoveryPage({...saved,url:legacy?location.origin+"/"+saved.id+"/video/":null},cached);
  const requested=saved.fixedQuality===false?undefined:saved.height;
  let row;
  if(url && !saved.multiple && (url.startsWith("https://") || legacy)){
    const item={...saved,url,queueChoice:true};
    row=await observeReviewLookup(item,{valid,signal,automatic:true,requested,heldSites:context.heldSites},context.heldSites);
    if(!row.best && row.input && requested){
      // Show a measured alternative but require a new decision about quality.
      const input={...row.input,requested:undefined};
      row=batchChoice(input,await reviewBest(input,valid));
    }
  }else if(cached?.best && !cached.conflict && !cached.info.multiple && !saved.multiple){
    const input={row:cached,files:[cached.best,...cached.alternates||[]],streams:[],requested};
    row=batchChoice(input,await reviewBest(input,valid));
  }else throw new Error("Source unavailable. Reopen the original tab and try again.");
  if(row.error || !row.best) throw new Error(row.error || "Quality unavailable. Check the original video.");
  if(row.info.id!==saved.id || row.info.multiple || saved.sourceId && row.info.sourceId!==saved.sourceId)
    throw new Error("Source changed. Review the original page before downloading.");
  applyPlaylist(row,saved.playlistMeta);
  return row;
}
async function recoveryMatches(row,valid){
  const roots=snapshot.settings.compareFolders;
  if(!roots.length) return [];
  const names=[comparisonNames(row,preview(row,$("pattern").value))];
  const details=[comparisonDetails(row)];
  const folderVersion=snapshot.folderVersion;
  const embedded=Object.values(snapshot.settings.compareOptions||{}).some(v=>v.embedded);
  const deadline=performance.now()+REVIEW_BUDGET_MS;
  for(let poll=false;valid();poll=true){
    const query={op:"compareNames",names,details,includeCandidates:true,indexMode:poll?"poll":"review"};
    const first=await send(query),reports=[first];
    if(embedded && valid()) reports.push(await send({...query,folderVersion,candidateScan:first.candidateScan,
      embedded:[{sourceId:row.info.sourceId||"",multiple:!!row.info.multiple}]}));
    if(reports.some(r=>r.folderVersion!==folderVersion || r.candidateOverflow?.[0]))
      throw new Error("Folder scope changed or too many matches. Review the files again.");
    if(reports.some(r=>r.states.includes("indexing")) && performance.now()<deadline){
      await new Promise(resolve=>setTimeout(resolve,500));
      continue;
    }
    if(reports.some(r=>r.states.some(s=>s!=="checked") ||
      r.progress?.some(p=>p?.failed || Object.keys(p?.verificationFailures||{}).length)))
      throw new Error("Duplicate check incomplete. Check the comparison folders.");
    const files=new Map();
    for(const report of reports) for(const hit of report.candidates?.[0]||[]) files.set(hit.path,hit);
    if(!files.size && (roots[first.matches[0]] || reports[1]?.embedded?.[0]))
      throw new Error("Unresolved duplicate. Check the comparison folders.");
    return [...files.values()];
  }
  throw new DOMException("Stopped","AbortError");
}
function recoverySignature(hits){
  return JSON.stringify(hits.map(h=>[h.path,h.fileStamp]).sort());
}
async function prepareRecovery(entry,context){
  const {saved,block,include}=entry;
  const {valid}=context;
  const row=entry.row=await recoverySource(saved,context);
  if(!valid()) return;
  row.queueChoice=saved;
  const {info,best}=row;
  const problems=[];
  block.append(el("small",[saved.partialBytes && units(saved.partialBytes)+" retained",
    best.height?best.height+"p":"Unknown quality",saved.playlistMeta?.title].filter(Boolean).join(" · ")));
  if(saved.editedTags) block.append(el("small","Edited tags · "+(saved.editedTags.join(", ")||"None")));
  if(!saved.ticket){
    if(goneFile(best)) throw new Error("Source no longer available.");
    if(saved.height!==best.height) problems.push((saved.height?saved.height+"p":"Previous quality")+" unavailable or changed");
    if(saved.audio && JSON.stringify(saved.audio)!==JSON.stringify([best.audio,best.language]))
      problems.push("Previously selected audio changed");
    if(!meetsMinimum(best) && (!saved.override || saved.minimum!==$("minimum").valueAsNumber))
      problems.push("Below the current minimum");
    const prior=priorFor(info);
    if(prior){
      const upgrade=qualityUpgrade(info,best,prior);
      if(saved.mode!==(upgrade?"upgrade":"repeat")) problems.push("Download history changed");
      entry.decision=qualityDecision(info,best,!upgrade,prior);
      entry.repeat=savedAt(prior.id);
    }else if(saved.mode) problems.push("Previous save unavailable");
  }
  let options=[saved.ticket?saved.destination:snapshot.destination];
  if(!saved.ticket && routing()){
    const {routes}=await send({op:"previewRoutes",routeVersion:snapshot.routeVersion,
      rows:[{info,editedTags:saved.editedTags}]});
    if(routes[0].error) throw new Error(routes[0].error);
    options=routes[0].options;
  }
  const previous=saved.destination;
  const same=options.find(o=>o.path===previous?.path && o.folderId===previous.folderId);
  const target=same||options[0];
  if(!target?.path) throw new Error("No writable destination. Check Settings.");
  if(!same && previous) problems.push("Destination changed from "+displayCandidatePath(previous.path));
  if(!previous) block.append(el("small","Previous destination unknown. Originals will be kept."));
  row.route={selected:target};
  if(options.length>1){
    const select=el("select");
    select.setAttribute("aria-label","Save "+saved.title+" to");
    for(const [i,option] of options.entries()) select.add(new Option(
      routeDestinationLabel(option,displayCandidatePath(option.path)),i,false,option===target));
    block.className="routeGroup";
    block.append(select);
    select.onchange=()=>{
      row.route.selected=options[select.selectedIndex];
      entry.changed=true;
    };
    if(!same) problems.push("Choose the destination");
  }else block.append(el("code",routeDestinationLabel(target,displayCandidatePath(target.path))));
  const hits=await recoveryMatches(row,valid);
  entry.files=recoverySignature(hits);
  const copies=saved.copies||[];
  entry.copies=[];
  for(const copy of copies){
    if(!valid()) return;
    const hit=hits.find(h=>h.path===copy.path);
    block.append(el("code",displayCandidatePath(copy.path),"measure"));
    if(!hit || hit.fileStamp!==copy.stamp){
      if(saved.ticket) throw new Error("Original missing or changed. Review the live job before retrying.");
      problems.push("Original missing or changed. Keep it and download only");
      continue;
    }
    const checked=await send({op:"inspectCandidate",version:3,info,token:reviewToken(hit),folderVersion:snapshot.folderVersion});
    if(checked.blocked || checked.quality!==copy.quality || checked.fileStamp!==copy.stamp || checked.quality>=best.height)
      throw new Error(checked.blocked || "Original quality or identity changed. Review this file again.");
    entry.copies.push(hit);
  }
  const extra=hits.filter(hit=>!copies.some(c=>c.path===hit.path));
  for(const hit of extra) block.append(el("code","Keep · "+displayCandidatePath(hit.path)));
  if(extra.length) problems.push("Other possible matches. Confirm a separate download");
  if(copies.length && entry.copies.length!==copies.length) entry.copies=[];
  if(entry.copies.length){
    entry.remove=bulkCheckbox(block,"Permanently remove "+entry.copies.length+
      (entry.copies.length===1?" original":" originals")+" after verification",
      saved.remove===true && !problems.length,"resumeRemove");
  }else if(!saved.batchId) block.append(el("small","No prior removal choice recorded. Keep originals."));
  if(problems.length){
    entry.changed=true;
    block.append(el("small",problems.join(" · ")+". Select this item to confirm.","error"));
  }
  include.disabled=false;
  include.checked=!problems.length;
}
function recoverySelection(entry){
  const {saved,row,copies,remove}=entry;
  const {info,best}=row;
  const upgrade=copies.length?{approved:true,id:saved.id,sourceId:saved.sourceId,height:best.height,
    tokens:copies.map(reviewToken),remove:remove.checked}:undefined;
  const item={info,best:approvedFile(best),editedTags:saved.editedTags,playlistMeta:saved.playlistMeta,
    route:row.route.selected.choice,fixedQuality:!!best.height && (saved.fixedQuality!==false || !!upgrade),
    fixedAudio:!!saved.audio && best.kind==="hls",override:!meetsMinimum(best),
    repeat:entry.repeat,decision:entry.decision,folderRepeat:!!(saved.folderRepeat || upgrade || entry.changed),
    recoveryKey:saved.recoveryKey,recoveryChanged:!!entry.changed || !!remove && remove.checked!==saved.remove};
  return {item,upgrade,destination:row.route.selected};
}
async function startRecovery(entry,valid){
  const {saved,row}=entry;
  const hits=await recoveryMatches(row,valid);
  if(!valid() || entry.files!==recoverySignature(hits)) throw new Error("File matches changed. Check this item again.");
  const {item,upgrade}=entry.selection;
  if(saved.ticket){
    await send({...ticketRequest(saved,"resumeTicket"),approved:true,upgrade});
    return;
  }
  const submissionId=newPageToken();
  const {path:destination,folderId}=snapshot.destination;
  try{
    const reply=await send({...config(),op:upgrade?"upgrade":"submit",approved:true,version:3,upgrade,
      resumeSelected:true,submissionId,rows:[item],destination,folderId,
      folderVersion:snapshot.folderVersion,routeVersion:snapshot.routeVersion});
    const accepted=acceptedRows(reply,[item]);
    if(accepted?.length===1) return;
    if(accepted) throw new Error("Not admitted. Check for an existing download or a newer save before retrying.");
  }catch(error){
    if(!error.offline) throw error;
  }
  const {receipts}=await send({op:"reviewReceipt",submissionIds:[submissionId]});
  const receipt=receipts?.[submissionId]?.accepted;
  if(acceptedRows({accepted:receipt,added:receipt?.map(r=>r.ticket)},[item])?.length!==1)
    throw new Error(queueReceiptMissing);
}
async function resumeSavedQueue(){
  if(resumeDialog || privateWindow() || !snapshot?.queueRecovery || !$("rights").checked) return;
  const title="Queue items needing attention";
  const {dialog,body,footer}=reviewDialog(title,"resumeDialog");
  const progress=el("small","Checking queue receipts…"),actions=el("div"),cancel=el("button","Cancel"),
    start=el("button","Start selected"),warning=removalWarning();
  const controller=new AbortController(),entries=[];
  const href=current;
  let ready=false,starting=false,scope;
  resumeDialog=dialog;
  dialog.recoveryEntries=entries;
  nextReviewPoll=0;
  const valid=()=>dialog.open && !controller.signal.aborted && !panel.hidden && !suspended && online &&
    href===current && href===location.href && $("rights").checked && snapshot.settings.rights && (!scope || scope===recoveryScope());
  start.id="startSelected";
  start.className="primaryAction";
  start.disabled=warning.hidden=true;
  actions.className="actionRow";
  actions.append(cancel,start);
  progress.setAttribute("role","status");
  footer.append(progress,warning,actions);
  function selected(){return entries.filter(e=>e.include.checked && !e.include.disabled);}
  function summary(){
    if(!ready || starting) return;
    const chosen=selected(),count=chosen.reduce((n,e)=>n+(e.remove?.checked?e.copies.length:0),0);
    const upgrades=chosen.filter(e=>e.copies.length || e.decision?.mode==="upgrade" || e.saved.ticket && e.saved.mode==="upgrade").length;
    const retries=chosen.filter(e=>(e.saved.previousState||e.saved.state)==="failed").length;
    const downloads=chosen.length-upgrades;
    progress.textContent=[downloads+(downloads===1?" download":" downloads"),upgrades+(upgrades===1?" upgrade":" upgrades"),
      retries+(retries===1?" retry":" retries"),count+(count===1?" permanent removal":" permanent removals")].join(" · ");
    warning.hidden=!count;
    start.disabled=!chosen.length || !valid();
  }
  dialog.onclose=()=>{
    controller.abort();
    dialog.remove();
    resumeDialog=null;
    status();
  };
  function removeEntry(entry){
    entry.block.remove();
    const index=entries.indexOf(entry);
    if(index>=0) entries.splice(index,1);
  }
  function remaining(entry,reason){
    const {block,include,saved}=entry;
    if(reason){
      include.checked=false;
      include.disabled=true;
      block.append(el("small",reason,"error"));
    }
    entry.controls?.remove();
    const controls=entry.controls=el("div");
    controls.className="actionRow";
    const retry=el("button","Retry"),dismiss=el("button","Dismiss");
    retry.className="resumeRetry";
    dismiss.title="Leave this item for later";
    click(dismiss,()=>{
      removeEntry(entry);
      summary();
    });
    click(retry,async()=>{
      if(starting || !ready || !valid()) return;
      ready=false;
      body.inert=start.disabled=true;
      try{
        const {rows}=await send({op:"queueRecovery",attentionOnly:true});
        const next=rows.find(r=>r.id===saved.id);
        if(!valid()) return;
        if(!next){
          removeEntry(entry);
          if(!entries.length) dialog.close();
          return;
        }
        if(next.ticket!==saved.ticket || next.recoveryKey!==saved.recoveryKey){
          include.checked=false;
          include.disabled=true;
          block.append(el("small","Queue changed. Reopen Resolve issues to check the latest choice.","error"));
          return;
        }
        const context={valid,signal:controller.signal,loaded:await loadedVideos(undefined,true),heldSites:new Map()};
        if(!valid()) return;
        const fresh=await check(next,context,entries.indexOf(entry),block);
        // A failed recheck must never undo an explicit Keep decision.
        fresh.keep=entry.keep || entry.remove?.checked===false;
        if(fresh.keep && fresh.remove) fresh.remove.checked=false;
        entries[entries.indexOf(entry)]=fresh;
      }catch(error){block.append(el("small",error.message,"error"));}
      finally{ready=true;body.inert=false;summary();}
    });
    controls.append(retry,dismiss);
    if(!saved.ticket && snapshot.unifiedRecovery && snapshot.canForgetPending){
      const forget=el("button","Forget saved choice");
      forget.className="resumeForget";
      click(forget,async()=>{
        if(starting || !ready || !valid() || !confirm("Forget this saved choice? Files and live jobs stay in place.")) return;
        const {id,height,recoveryKey}=saved;
        forget.disabled=true;
        try{
          const reply=await command({op:"forgetPending",pending:snapshot.pending,approved:true,choice:{id,height},recoveryKey});
          if(reply.sessionError || reply.pending.some(r=>r.id===id)) throw new Error(reply.note || "Check Queue again.");
          removeEntry(entry);
          summary();
        }catch(error){block.append(el("small",error.message,"error"));forget.disabled=false;}
      });
      controls.append(forget);
    }
    block.append(controls);
  }
  async function check(saved,context,index,previous){
    const block=el("fieldset");
    const include=bulkCheckbox(block,saved.title||"Saved item "+(index+1),false,"resumeChoice");
    include.disabled=true;
    const entry={saved,include,block};
    if(previous) previous.replaceWith(block);
    else body.append(block);
    block.append(queueSource(saved));
    const origin=saved.ticket?"Current queue":saved.previousState?"Interrupted session":
      saved.batchId?"Approved batch · awaiting admission":"Saved choice";
    block.append(el("small",[origin,saved.previousState||saved.state,saved.failure].filter(Boolean).join(" · ")));
    try{
      await prepareRecovery(entry,context);
      if(entry.changed || saved.state==="failed") remaining(entry);
    }
    catch(error){remaining(entry,error.message);}
    return entry;
  }
  dialog.addEventListener("change",summary);
  click(cancel,()=>dialog.close());
  click(start,async()=>{
    if(!ready || starting || !valid()) return;
    const chosen=selected();
    starting=start.disabled=true;
    body.inert=true;
    cancel.textContent="Stop";
    let started=0;
    // Freeze all decisions at the click, including any change from Remove
    // to Keep on an item near the end of an interrupted submission.
    for(const entry of chosen) entry.selection=recoverySelection(entry);
    const revised=chosen.filter(e=>!e.saved.ticket && e.selection.item.recoveryChanged);
    try{
      if(revised.length){
        const latest=await saveApprovedBatch(revised.map(e=>e.selection),true);
        revised.forEach((e,i)=>{
          e.saved=latest[i];
          e.selection.item.recoveryKey=e.saved.recoveryKey;
        });
      }
    }catch(error){
      progress.textContent=error.message;
      cancel.textContent="Close";
      return;
    }
    for(const [i,entry] of chosen.entries()){
      if(!valid()) break;
      progress.textContent="Starting "+(i+1)+" of "+chosen.length+"…";
      try{
        await startRecovery(entry,valid);
        removeEntry(entry);
        started++;
      }catch(error){
        remaining(entry,error.message);
        if(error.offline) break;
      }
    }
    if(!dialog.open) return;
    if(!entries.length) dialog.close();
    else{
      starting=false;
      summary();
      progress.textContent="Started "+started+" of "+chosen.length+". "+entries.length+" remaining. "+progress.textContent;
      status();
      body.inert=false;
      start.disabled=!selected().length || !valid();
      cancel.textContent="Close";
    }
  });
  shadow.append(dialog);
  dialog.showModal();
  try{
    await flush();
    await status();
    if(!valid()) throw new Error("Queue unavailable. Check permission and try again.");
    scope=recoveryScope();
    const {rows:choices}=await send({op:"queueRecovery",attentionOnly:true});
    if(!choices.length){progress.textContent="No queue items need attention.";return;}
    const context={valid,signal:controller.signal,loaded:await loadedVideos(undefined,true),heldSites:new Map()};
    for(const [i,saved] of choices.entries()){
      if(!valid()) break;
      progress.textContent="Checking "+(i+1)+" of "+choices.length+" · "+tidy(saved.title,60);
      entries.push(await check(saved,context,i));
    }
    if(!valid()) throw new Error("Queue or settings changed. Reopen Resolve issues.");
    ready=true;
    summary();
  }catch(error){progress.textContent=error.message;}
}
click($("resumeSaved"),resumeSavedQueue);

function savedReviewBatch(){
  const start=Number($("pendingPage").value)||0;
  return snapshot.pending.slice(start,start+reviewLimit()).map(({id,height},i)=>({
    id,height,url:!snapshot?.pendingSources?.[id] && legacyHost && !webId(id)?location.origin+"/"+id+"/video/":null,
    title:snapshot.pendingTitles?.[id] || "Saved item "+(start+i+1),
    unnamed:!snapshot.pendingTitles?.[id],recoveryKey:snapshot.pendingKeys?.[id],...snapshot.pendingPreferences?.[id],
    savedTags:Object.hasOwn(snapshot.pendingTags||{},id)?snapshot.pendingTags[id]:undefined
  }));
}
function matchingReview(existing,info){
  const matches=existing.filter(row=>row.info.id===info.id);
  return matches.find(row=>info.sourceId && row.info.sourceId===info.sourceId) ||
    (matches.length===1 && (!info.sourceId || !matches[0].info.sourceId)?matches[0]:undefined);
}
function savedMergePlan(existing,incoming){
  const distinct=[...existing],additions=[],choices=[];
  for(const row of incoming){
    const match=matchingReview(distinct,row.info);
    if(match) choices.push([match,row]);
    else{
      distinct.push(row);
      additions.push(row);
    }
  }
  return {additions,choices};
}
function savedChoiceTags(row){
  return row.recovery?.savedTags ?? row.info.tags ?? [];
}
function sameSavedChoice(a,b){
  return a.recovery.height===b.recovery.height &&
    a.recovery.fixedQuality===b.recovery.fixedQuality && JSON.stringify(savedChoiceTags(a))===JSON.stringify(savedChoiceTags(b));
}
function savedChoiceConflict(row,saved){
  const quality=saved.recovery.fixedQuality===false?0:saved.recovery.height;
  const current=saved.recovery.fixedQuality===false?row.quality:chosenFile(row)?.height;
  return (quality||0)!==(current||0) ||
    JSON.stringify(editedTags(row)??baseTags(row))!==JSON.stringify(savedChoiceTags(saved));
}
function showSavedReviewChoices(row){
  const box=row.savedChoiceBox;
  if(!box) return;
  const choices=(row.savedReviewChoices||[]).filter(saved=>savedChoiceConflict(row,saved));
  if(row.liveStream){
    const previous=box.savedChoices;
    if(previous && previous.length===choices.length && choices.every((choice,index)=>choice===previous[index])) return;
    box.savedChoices=choices;
  }
  box.hidden=!choices.length;
  box.replaceChildren(...choices.map(saved=>{
    const line=el("div"),quality=saved.recovery.fixedQuality===false?"best available":saved.recovery.height?saved.recovery.height+"p":"quality not specified";
    line.className="actionRow";
    const button=el("button","Apply saved choice");
    button.className="applySavedChoice";
    button.disabled=busy || reviewTagBusy || !chosenFile(saved);
    button.dataset.available=String(!!chosenFile(saved));
    const tags=savedChoiceTags(saved);
    line.append(el("small","Saved choice · "+quality+" · "+(tags.length?tags.join(", "):"No tags")+
      (chosenFile(saved)?"":" · Source or quality unavailable")),button);
    click(button,()=>{
      if(busy || reviewTagBusy || !chosenFile(saved)) return;
      if(row.liveStream){
        const stream=liveSavedReview();
        if(!stream || tagKey(stream)!==tagKey(row)) return;
        convertedHlsReview=tagKey(row);
        liveSavedChoices.delete(convertedHlsReview);
        reviewTags.batch.get(tagKey(saved))?.omitted?.clear();
        reviewTags.items.set(tagKey(saved),{edit:{mode:"replace",tags},tags});
        clearHls();
        rows.unshift(saved);
        draw();
        saved.check.focus({preventScroll:true});
        note("Saved quality and tags applied. Review this video and select it to download.","videos");
        return;
      }
      if(!rows.includes(row)) return;
      // The staged row was independently reviewed for the exact saved quality.
      const {best,alternates,input,quality,fileChoice,versions,previousIds}=saved;
      Object.assign(row,{best,alternates,input,quality,fileChoice,versions,previousIds,
        recovered:true,checked:false,error:"",issue:undefined,deferred:null,override:null,
        folderRepeat:false,explicitRepeat:false});
      reviewTags.batch.get(tagKey(row))?.omitted?.clear();
      reviewTags.items.set(tagKey(row),{edit:{mode:"replace",tags},tags});
      row.savedReviewChoices=[];
      matchHistory(row);
      row.card.replaceWith(videoCard(row));
      selection();
      row.check.focus({preventScroll:true});
      note("Saved quality and tags applied. Review this video and select it to download.","videos");
    });
    return line;
  }));
}
function liveSavedReview(){
  const source=$("hls").hidden?null:hlsSource();
  if(!source) return null;
  const {info}=source,best=hlsReady || hlsRow?.best || {height:source.height};
  const key=tagKey(source);
  return {info,best,quality:fixedRendition?best.height:null,liveStream:true,
    savedReviewChoices:liveSavedChoices.get(key),savedChoiceBox:$("hlsSavedChoices")};
}
function savedMergeRows(){
  const stream=liveSavedReview();
  return stream && !matchingReview(rows,stream.info)?[...rows,stream]:rows;
}
function commitSavedReview(staged,merge){
  const incoming=staged.rows.filter(row=>!merge || !reviewDismissed(row));
  const existing=savedMergeRows();
  const {additions,choices}=savedMergePlan(existing,incoming);
  if(merge){
    if(existing.length+additions.length>reviewLimit()) return false;
    if(mode==="page") ++inspection;
    mergedReview=true;
    for(const [row,saved] of choices){
      if(!savedChoiceConflict(row,saved)) continue;
      row.savedReviewChoices??=[];
      if(!row.savedReviewChoices.some(choice=>sameSavedChoice(choice,saved))) row.savedReviewChoices.push(saved);
      if(row.liveStream) liveSavedChoices.set(tagKey(row),row.savedReviewChoices);
      showSavedReviewChoices(row);
    }
    for(const row of additions) row.mergedAddition=true;
    $("results").append(...additions.map(videoCard));
    rows.push(...additions);
    manualLinks(staged.links,true);
  }else{
    resetReviewTags();
    clearHls();
    mode="saved";autoStarted=true;
    $("scan").hidden=true;
    rows=staged.rows;
    manualLinks(staged.links);
    draw();
  }
  for(const [site,status] of staged.heldSites||[]) reviewTags.heldSites.set(site,status);
  if(snapshot?.reviewRecovery) beginReviewDraft();
  return true;
}
async function chooseSavedReview(stage,currentCount,count,total){
  const merge=$("mergeSavedReview"),replace=$("replaceSavedReview");
  const limit=reviewLimit();
  merge.disabled=total>limit;
  merge.hidden=replace.hidden=false;
  stage.report("You have "+currentCount+(currentCount===1?" video":" videos")+" in review. The saved batch contains "+
    count+(count===1?" item.":" items.")+(merge.disabled?" "+total+" videos exceed the limit of "+limit+
    ". See "+settingPath("maxReview")+". Replace the review or cancel.":"")+
    " Replacing the review discards current review edits.");
  $("cancelSavedReview").focus({preventScroll:true});
  const decision=new Promise(resolve=>{stage.choose=resolve;});
  const choice=await Promise.race([decision,stage.cancelled]);
  stage.choose=null;
  merge.hidden=replace.hidden=true;
  return choice;
}
click($("mergeSavedReview"),()=>savedReview?.choose?.(true));
click($("replaceSavedReview"),()=>savedReview?.choose?.(false));
click($("cancelSavedReview"),()=>savedReview?.controller.abort());
$("savedReviewActions").onkeydown=e=>{
  if(e.key==="Escape") savedReview?.controller.abort();
};
click($("reviewPending"),async()=>{
  if($("reviewPending").disabled || savedReview) return;
  if(snapshot?.reviewRecovery && reviewDraftBlocks()){
    if(!reviewDraft.pending) return;
    switchPanel("videos");
    return resumeReviewDraft();
  }
  const list=savedReviewBatch();
  if(!list.length) return;
  const batchKey=batch=>JSON.stringify(batch.map(item=>[item,snapshot.pendingSources?.[item.id]]));
  const scope=reviewTags,href=current,existing=rows,original=batchKey(list);
  const existingVideos=savedMergeRows();
  const currentCount=existingVideos.length;
  const hasReview=currentCount>0 || !!stoppedReview || manualReviewLinks.size>0 || dismissedReviewKeys.size>0;
  const currentScope=()=>!suspended && !panel.hidden && href===current && href===location.href &&
    scope===reviewTags && rows===existing && online && $("rights").checked && snapshot?.settings.rights;
  function checkBatch(){
    if(!currentScope() || batchKey(savedReviewBatch())!==original)
      throw new Error("The saved queue or review changed. Review the saved queue again.");
  }
  const controller=scanning=new AbortController();
  const cancelled=new Promise(resolve=>controller.signal.addEventListener("abort",()=>resolve(null),{once:true}));
  const stage=savedReview={controller,cancelled,rows:[],active:currentScope,report(text){
    stage.message=text;
    renderNotice();
  }};
  busy=true;
  // Only the staged review needs protection. Leave the page and download controls usable.
  $("reviewPanel").inert=$("pendingPage").disabled=true;
  panel.scrollTop=0;
  try{
    selection();
    let merge=false;
    if(hasReview){
      const incoming=list.map(item=>({info:{id:item.id,sourceId:snapshot.pendingSources?.[item.id]?.sourceId}}))
        .filter(row=>!reviewDismissed(row));
      const total=currentCount+savedMergePlan(existingVideos,incoming).additions.length;
      merge=await chooseSavedReview(stage,currentCount,list.length,total);
      if(controller.signal.aborted) return;
      checkBatch();
    }
    stage.report("Preparing "+list.length+(list.length===1?" saved item…":" saved items…"));
    $("cancelSavedReview").focus({preventScroll:true});
    const evidence=new Map();
    const loaded=await Promise.race([loadedVideos(undefined,true,evidence),cancelled]);
    if(controller.signal.aborted) return;
    checkBatch();
    await Promise.race([review(list.map(item=>({...item})),{loaded,evidence,recovered:true,stage}),cancelled]);
    if(controller.signal.aborted) return;
    checkBatch();
    if(!stage.complete && (hasReview || !stage.rows.length)) throw new Error(stage.summary || "Could not prepare the saved review.");
    // Verified identities can change the estimated overlap. Reuse the staged results.
    if(!commitSavedReview(stage,merge)){
      const actual=savedMergeRows();
      const {additions}=savedMergePlan(actual,stage.rows.filter(row=>!reviewDismissed(row)));
      const choice=await chooseSavedReview(stage,actual.length,list.length,actual.length+additions.length);
      if(controller.signal.aborted || choice!==false) return;
      checkBatch();
      commitSavedReview(stage,false);
    }
    note(stage.summary,"videos");
    if(page==="jobs") switchPanel("videos");
  }catch(error){
    if(!controller.signal.aborted)
      note(error.message+" Saved review was not changed.",page==="videos"?"videos":"jobs");
  }finally{
    scanning=savedReview=null;
    busy=false;
    $("reviewPanel").inert=$("pendingPage").disabled=false;
    renderNotice();
    selection();
    if(location.href!==current) inspectSingle();
  }
});
function audioMeasurements(item){
  const evidence=item.audioEvidence ?? item.hlsFailure;
  if(!Number.isInteger(evidence?.audioFrames)) return "";
  const {audioFrames,aacRateHz,deltaMs,sourceGapMs,sourceDriftMs,segment,acceptedTailUs,acceptedDriftUs}=evidence;
  return [audioFrames+" audio frames",Number.isInteger(aacRateHz) && aacRateHz+" Hz",
    Number.isInteger(deltaMs) && "Duration difference "+deltaMs+" ms",
    Number.isInteger(sourceGapMs) && "Largest packet gap or overlap "+sourceGapMs+" ms",
    Number.isInteger(acceptedTailUs) && "Accepted audio overhang "+(acceptedTailUs/1000).toFixed(3)+" ms (within one AAC packet)",
    Number.isInteger(acceptedDriftUs)?"Accepted AAC clock drift "+(acceptedDriftUs/1000).toFixed(3)+" ms (within 2 ms)":
      Number.isInteger(sourceDriftMs) && "Clock drift "+sourceDriftMs+" ms",
    Number.isInteger(segment) && "Segment "+segment].filter(Boolean).join(" · ");
}
function cleanupResults(item){
  return item.cleanup.map(({path,result})=>{
    const line=el("small",result+" · ",cleanupTone(result));
    line.append(el("span",displayCandidatePath(path),"title"));
    line.className="cleanupResult";
    return line;
  });
}
// An intent belongs to this panel and review. Drafts and receipts can
// recover progress, but must never recreate permission to submit.
let downloadRequest,upgradeRequest,progressScheduled=false;
const automaticSources=new WeakSet(),automaticFiles=new WeakSet();
function requestRows(){
  return streamPicked()?[hlsRow]:rows.filter(row=>row.checked || row.deferred && row.draftSelection);
}
function requestScope(){
  const {wide,showThumbnails,diagnostics,...settings}=config();
  return JSON.stringify([current,snapshot.folderVersion,snapshot.routeVersion,snapshot.destination?.path,
    snapshot.destination?.folderId,settings,autoEnabled()]);
}
function requestSource(row){
  const file=row===hlsRow?hlsReady:chosenFile(row);
  return JSON.stringify([tagKey(row),row.info.sourcePage,row.quality,row.fileChoice,row.override,
    editedTags(row),row.ignoreFolderMatches,row.explicitRepeat,row.saved,
    row===hlsRow && [hlsSource()?.url,fixedRendition,hlsManual],file && [file.url,file.ext,file.height,file.rendition]]);
}
function validRequest(request){
  if(!request || !snapshot?.reviewRecovery || snapshot.candidateInspection===undefined || request.review!==reviewTags || request.href!==location.href || reviewAccessIssue() ||
     request.scope!==requestScope() || suspended || request.stream!==streamPicked()) return false;
  const selected=new Set(requestRows());
  if(request.excluded.some(row=>selected.has(row))) return false;
  return request.cards.every(row=>{
    if(!selected.has(row) || row.queued || row.conflict) return false;
    const saved=request.sources.get(row);
    if(saved.key!==tagKey(row) || saved.deferred && row.deferred && row.deferred!==saved.deferred) return false;
    if(saved.deferred && !row.deferred){
      if(!chosenFile(row) || chosenFile(row).height!==saved.height || row.quality!==saved.quality || row.info.sourcePage!==saved.page) return false;
      saved.deferred=null;
      saved.source=requestSource(row);
    }
    if(saved.source!==requestSource(row)) return false;
    const destination=row.route?.selected?.path;
    if(saved.destination && saved.destination!==destination) return false;
    saved.destination=destination;
    return true;
  });
}
function cancelRequest(message){
  downloadRequest=null;
  upgradeRequest=null;
  if(message) note(message,"videos");
  scheduleProgress();
}
function requestDownload(cards=requestRows()){
  if(!cards.length || downloadRequest || submitting || reviewAccessIssue() || !permittedReview()) return;
  const included=new Set(cards);
  downloadRequest={cards,excluded:rows.filter(row=>!included.has(row)),review:reviewTags,href:current,
    scope:requestScope(),stream:streamPicked(),
    sources:new Map(cards.map(row=>[row,{source:requestSource(row),key:tagKey(row),page:row.info.sourcePage,
      quality:row.quality,height:row.draftHeight,deferred:row.deferred,destination:row.route?.selected?.path}]))};
  scheduleProgress();
}
function scheduleProgress(){
  if(progressScheduled) return;
  progressScheduled=true;
  queueMicrotask(()=>{
    progressScheduled=false;
    progressReview().catch(error=>{
      downloadRequest=upgradeRequest=null;
      note(error.message,"videos","error");
    });
  });
}
function comparisonReady(row){
  return !snapshot.settings.compareFolders?.length || row.ignoreFolderMatches ||
    !row.incompleteCoverage && comparedInputs.get(row)===comparisonInput(row);
}
function requestReady(row){
  if(!row) return false;
  // An explicit repeat acknowledges history. A new, uncertain disk match
  // still requires a decision of its own before this card can be sent.
  const reviewed=!row.match && !row.folderCandidates?.length || row.ignoreFolderMatches ||
    row.folderDuplicate && row.folderRepeat;
  return !row.checking && !row.deferred && !row.conflict && !row.queued && comparisonReady(row) &&
    (!routing() || !!row.route?.selected) && (row===hlsRow?!!hlsSelection().length:row.checked && eligible(row)) &&
    (reviewClassification(row)==="new" || reviewed && (row.explicitRepeat || row.folderRepeat ||
      row===hlsRow && hlsManual || (row.override || row===hlsRow && !meetsMinimum(hlsReady)) && row.saved==null));
}
function decisionFor(items){
  const relevant=new Set(items),all=displayedRows();
  const destinations=routing()?destinationGroups(items).flatMap(g=>g.members).length:0;
  const matches=confirmableMatches(all).filter(m=>relevant.has(m.row)).length;
  const shared=competingPaths(all);
  const uncertain=items.filter(row=>!row.ignoreFolderMatches && row.folderCandidates?.some(hit=>{
    const state=candidateReview(row,hit);
    return shared.has(hit.path) && !hit.quality && state.data && !state.data.exact && !state.confirmed && !state.data.blocked;
  }));
  const offers=bulkOffers().filter(o=>relevant.has(o.row));
  const decisions=[];
  if(destinations) decisions.push({count:destinations,label:"Resolve destinations",reason:destinations===1?"video needs a destination":"videos need a destination",
    open:()=>resolveConflicts(items)});
  if(matches) decisions.push({count:matches,label:"Confirm matches",
    reason:matches===1?"possible duplicate needs confirmation":"possible duplicates need confirmation",
    open:()=>reviewFilenameMatches(items)});
  if(uncertain.length) decisions.push({count:uncertain.length,label:"Review shared matches",reason:uncertain.length===1?"video shares an older copy":"videos share an older copy",
    open:()=>showBlockedCard(uncertain[0])});
  if(offers.length) decisions.push({count:offers.length,label:"Review upgrades",reason:offers.length===1?"upgrade needs approval":"upgrades need approval",
    open:()=>confirmBulkUpgrades(items)});
  return decisions;
}
function showBlockedCard(row){
  reviewFilter="all";
  showExceptions();
  if(row.candidateDetails && row.folderCandidates?.length) row.candidateDetails.open=true;
  const card=row===hlsRow?$("hls"):row.card;
  if(card){
    card.scrollIntoView({block:"nearest"});
    card.tabIndex=-1;
    card.focus({preventScroll:true});
  }
}
let nextDecision;
function showProgress(request,decisions,background,ready){
  const [decision,next]=decisions;
  nextDecision=decision;
  const box=$("progressNotice"),step=$("progressAction");
  box.hidden=!decision && !request;
  const title=decision?"⚠ Action required":background?"In progress":"";
  $("progressText").dataset.tone=decision?"pending":"";
  const progress=request?"Download requested · "+ready+" of "+request.cards.length+" ready":"";
  const reason=decision?decision.count+" "+decision.reason:"";
  const text=[progress,title,reason,background,next && "Next · "+next.label+" ("+next.count+")"].filter(Boolean).join(" · ");
  if($("progressText").textContent!==text){
    if(decision){
      const offset=text.indexOf("⚠");
      $("progressText").replaceChildren(text.slice(0,offset),el("span","⚠","symbol"),text.slice(offset+1));
    }else $("progressText").textContent=text;
  }
  step.hidden=!decision;
  step.disabled=!!(busy || reviewTagBusy || submitting || upgradeBatch || bulkCheck?.running || inspectingCopies);
  if(decision) step.textContent=decision.label+" ("+decision.count+")";
  $("cancelRequest").hidden=!request;
  $("requestDownload").hidden=true;
  if(request && reviewFilter!=="upgrades") $("save").disabled=true;
  $("progressText").title=text;
  renderStatus();
}
async function progressReview(){
  if(downloadRequest && !downloadRequest.sending && !upgradeBatch && !validRequest(downloadRequest))
    cancelRequest("Download request cancelled because the selection, source or permission changed.");
  if(upgradeRequest && (upgradeRequest.review!==reviewTags || upgradeRequest.version!==snapshot?.folderVersion ||
      reviewAccessIssue() || current!==location.href)) upgradeRequest=null;
  if(!permittedReview() || !snapshot.reviewRecovery || snapshot.candidateInspection===undefined){
    $("progressNotice").hidden=$("requestDownload").hidden=$("cancelRequest").hidden=true;
    setText($("progressText"),"");
    renderStatus();
    return;
  }
  const request=downloadRequest,items=request?.cards || displayedRows();
  const files=bulkScope()?bulkCheck:null;
  const locked=busy && !(request && scanning?.collection) || submitting || reviewTagBusy || !!upgradeBatch ||
    !!hlsRequest || !!shadow.querySelector("dialog[open]");
  const loading=items.some(row=>row.checking || row.deferred && row.draftSelection && autoEnabled() && !automaticSources.has(row));
  const missing=duplicateWork(true).filter(({row,hit})=>{
    const state=candidateReview(row,hit);
    return hit.token && !state.data && !state.error && !automaticFiles.has(state) && !row.deferred;
  });
  const checking=!!comparisonTask || !!routeReviewPending || indexingFolders && !!snapshot.settings.compareFolders?.length;
  const decisions=decisionFor(items);
  const selected=request?.cards || requestRows();
  const ready=selected.filter(requestReady).length;
  if(request && ready===selected.length && !request.sending) decisions.length=0;
  const background=files?.running?"Checking copies · "+bulkCheck.done+" of "+bulkCheck.total:
    loading || hlsRequest?"Checking source quality…":checking?"Checking destinations and files…":
    request?.sending?"Sending to Queue…":"";
  if(request && !decisions.length && !background && ready<selected.length){
    const row=selected.find(row=>!requestReady(row));
    if(row.deferred && row.draftHeight!==undefined)
      decisions.push({count:1,label:"Recheck source",reason:"video needs a fresh source check",open:()=>refreshDraftSources([row],true)});
    else decisions.push({count:1,label:"Review video",reason:reviewIssue(row)?.[0] || duplicateEvidence(row).text ||
      "Check the destination and file matches",open:()=>showBlockedCard(row)});
  }
  showProgress(request,decisions,background,ready);
  const canRequest=!request && selected.length && !submitting && !upgradeBatch && !settingErrors.size &&
    $("pattern").checkValidity() && snapshot.destination?.path && !unconfirmedReviews.has(reviewTags) &&
    !reviewDraft.active?.submissions.size;
  if(canRequest && (ready<selected.length || checking || loading || scanning?.collection)){
    const button=$("requestDownload");
    button.hidden=false;
    button.textContent="Request download ("+selected.length+")";
  }
  if(locked || request?.sending) return;
  if(request && !decisions.length && ready===selected.length && validRequest(request) &&
      !settingErrors.size && $("pattern").checkValidity() && snapshot.destination?.path){
    request.sending=true;
    try{await submit(request.stream,null,request);}
    finally{
      if(downloadRequest===request) downloadRequest=null;
      selection();
    }
    return;
  }
  if(busy || files?.running || inspectingCopies || !snapshot.reviewRecovery) return;
  const sources=rows.filter(row=>row.deferred && row.draftHeight!==undefined && !automaticSources.has(row) &&
    (row.draftSelection || needsUpgradeSource(row)) && (autoEnabled() || upgradeRequest));
  if(sources.length){
    for(const row of sources) automaticSources.add(row);
    return refreshDraftSources(sources);
  }
  if(checking) return;
  if(snapshot.candidateInspection && missing.length && !files?.cancelled){
    for(const {row,hit} of missing) automaticFiles.add(candidateReview(row,hit));
    return checkDuplicates(true,missing);
  }
  if(upgradeRequest){
    const decision=decisions.find(d=>!upgradeRequest.shown.has(d.label));
    if(decision){
      upgradeRequest.shown.add(decision.label);
      if(decision.label==="Review upgrades") upgradeRequest=null;
      return decision.open();
    }
    upgradeRequest=null;
  }

}
click($("requestDownload"),requestDownload);
click($("cancelRequest"),()=>{cancelRequest("Download request cancelled.");selection();});
click($("progressAction"),()=>nextDecision?.open());
const dismissedUnverifiedNotices=new Set();
function unverifiedReason(item){
  return item.unverifiedReason || (item.unverifiedPath?
    item.state?.replace(/^Unverified · /,"").split(" · Kept at ")[0]:"");
}
const needsVerification=item=>!!item.unverifiedReason && !item.manualVerified && !item.unverifiedPath;
function manualIssue(item){
  return reviewAccessIssue() || (!snapshot.manualVerification?"Update the helper to verify saved files.":
    !item.canOpenFile?"The original saved file could not be identified.":"");
}
function mediaSummary(data){
  return data.width+"×"+data.height+" · "+data.durationSeconds.toFixed(3)+" s · "+data.tracks.join(", ");
}
function savedRequest(op,item){
  return snapshot?.historyReviewCounts && item.occurrence?
    {op,id:item.id,occurrence:item.occurrence}:{op,ticket:item.ticket};
}
const completedKey=item=>item.occurrence?item.id+":"+item.occurrence:item.ticket;
function manualButton(parent,label,request,message){
  const button=el("button",label);
  parent.append(button);
  click(button,async()=>{
    button.disabled=true;
    try{
      const data=typeof request==="function"?await request():request;
      if(!data) return;
      message.textContent=(await send(data)).note || "Opening requested";
      message.dataset.tone="success";
    }catch(error){
      message.textContent=error.message;
      message.dataset.tone="error";
    }
    finally{button.disabled=false;}
  });
  return button;
}
const removedResult="Removed after verified upgrade";
const keptByChoice="Kept · Removal disabled";
function cleanupTone(result){
  if(result===removedResult) return "success";
  if(result===keptByChoice) return "";
  return result==="Kept · Awaiting manual review"?"pending":"error";
}
function cleanupIssue(copy){
  return copy.result!==removedResult && copy.result!==keptByChoice;
}
function unfinishedUpgrade(item){
  return item.unverifiedReason && !item.unverifiedPath && item.upgradePending!==false &&
    item.cleanup?.some(cleanupIssue);
}
const unverifiedSave=item=>needsVerification(item) || !!item.unverifiedPath;
// Older helpers expose publication issues only as individual state components.
const saveWarnings=new Set(["metadata failed","tag embedding failed, original kept","history not saved","Temporary file cleanup failed"]);
function savedIssue(item){
  return item.state?.split(" · ").some(part=>saveWarnings.has(part));
}
const completedFilters=[
  ["all","All",()=>true],
  ["unverified","Unverified",unverifiedSave],
  ["unfinished","Unfinished upgrades",unfinishedUpgrade],
  ["results","Upgrade results",item=>item.cleanup?.length],
  ["attention","Needs attention",item=>unverifiedSave(item) || savedIssue(item) || item.lateMatch || item.cleanup?.some(cleanupIssue)]
];
const completedFilter=$("completedFilter");
for(const [value] of completedFilters){
  const option=el("option");
  option.value=value;
  completedFilter.append(option);
}
function visibleCompleted(){
  const filter=completedFilters.find(([value])=>value===completedFilter.value);
  return filter?snapshot.completed.filter(filter[2]):[];
}
completedFilter.onchange=()=>{
  $("jobs").scrollTop=0;
  renderQueue();
};
async function manualDialog(items,individual=false,finishing=false,history=null){
  const batch=!!snapshot.finishUpgrades;
  const finish=batch && finishing;
  const {dialog,body,footer}=reviewDialog(finish?"Finish upgrades":individual && !batch?"Complete upgrade":"Review unverified","manualDialog");
  const message=el("small"),actions=el("div"),cancel=el("button","Cancel");
  const verify=el("button","Verify selected"),complete=el("button",individual?"Complete upgrade…":"Complete selected upgrades…");
  const all=el("button","Select all"),refresh=el("button","Refresh"),entries=[],totals=el("small");
  complete.className="permanent";
  totals.setAttribute("role","status");
  let loading=true,saving=false,refreshing=false,reviewNotice="";
  let removalPrompt;
  actions.className="actionRow";
  message.setAttribute("role","status");
  if(!individual) body.append(all);
  if(batch){
    body.append(el("small",finish?
      "Select unverified videos only after watching them. Exclude copies to keep. Approval confirms identities and listed differences. Removal is permanent.":
      "Verification permanently removes eligible copies you already approved. Review exceptions separately with Finish upgrades."));
    complete.textContent="Finish upgrades…";
  }else body.append(el("small","Verify keeps every original. To complete upgrades, select the older copies to remove and confirm any differences."));
  actions.append(cancel,refresh);
  refresh.hidden=!snapshot.historyReviewCounts;
  if(history && history.total>20){
    const previous=el("button","Previous"),next=el("button","Next");
    previous.disabled=history.offset===0;
    next.disabled=history.offset+items.length>=history.total;
    for(const [button,offset] of [[previous,history.offset-20],[next,history.offset+20]])
      click(button,async()=>{if(!loading && !saving && !refreshing && !removalPrompt){dialog.close(); await openHistoryReview(history.kind,offset);}});
    actions.append(previous,next);
    body.append(el("small",(history.offset+1)+"–"+(history.offset+items.length)+" of "+history.total+" saved videos"));
  }
  if(batch?!finish:!individual) actions.append(verify);
  if(!batch || finish) actions.append(complete);
  footer.append(totals,message,actions);
  const selected=()=>entries.filter(entry=>entry.check?.checked && !entry.check.disabled);
  const selectionStamp=()=>JSON.stringify(selected().map(entry=>[completedKey(entry.item),
    entry.copies.map(({include,identity,override,copy})=>[copy.index,include.checked,identity?.checked,override?.checked])]));
  function update(){
    const chosen=selected(),paths=new Set(),replacements=new Set(chosen.map(entry=>entry.replacementPath));
    let count=0,missing=false,duplicate=false,collision=false;
    for(const entry of entries){
      for(const {include,identity,override,copy} of entry.copies){
        include.disabled=!entry.check.checked || entry.check.disabled;
        const picked=!include.disabled && include.checked;
        if(identity) identity.disabled=!picked;
        if(override) override.disabled=!picked;
        if(!picked) continue;
        count++;
        collision ||= replacements.has(copy.path);
        duplicate ||= paths.has(copy.path);
        paths.add(copy.path);
        missing ||= identity && !identity.checked || override && !override.checked;
      }
    }
    const busy=loading || saving || refreshing || !!removalPrompt;
    refresh.disabled=busy;
    all.disabled=busy || !entries.some(entry=>entry.check && !entry.check.disabled);
    verify.disabled=busy || !chosen.length || batch && (duplicate || collision);
    complete.disabled=verify.disabled || !count || !!missing || duplicate || collision;
    const verifying=chosen.filter(entry=>needsVerification(entry.item)).length;
    totals.dataset.tone=count?"error":"pending";
    verify.classList.toggle("permanent",batch && count>0);
    totals.textContent=chosen.length+" selected · "+verifying+" to verify · "+count+
      (count===1?" permanent removal":" permanent removals");
    if(!loading && !saving && !refreshing){
      message.dataset.tone=collision || duplicate || reviewNotice?"error":"pending";
      message.textContent=collision?"A selected original is also a selected replacement. Exclude it from removal.":
        duplicate?"Choose each original only once.":
        missing?"Confirm the identity and differences for each selected original.":reviewNotice;
    }
    return count;
  }
  click(all,()=>{for(const {check} of entries) if(check && !check.disabled) check.checked=true;update();});
  dialog.onchange=()=>{reviewNotice="";update();};
  dialog.oncancel=event=>{if(saving) event.preventDefault();};
  click(cancel,()=>dialog.close());
  shadow.append(dialog);
  dialog.onclose=()=>{removalPrompt?.close();dialog.remove();requestStatus();};
  dialog.showModal();
  requestStatus();
  update();
  function showReview(entry,reply,changed=false){
    const {box,item}=entry;
    const active=shadow.activeElement,focus=box.contains(active)?active.dataset.manualFocus:null;
    const scroll=body.scrollTop,picked=entry.check?.checked ?? (finish?!!item.manualVerified:individual);
    entry.check=null;
    entry.copies=[];
    if(reply?.verified!==undefined) item.manualVerified=reply.verified;
    box.replaceChildren(el("legend",displayCandidatePath(item.filename)),
      el("small",item.manualVerified?"Verified by you · Original warning · "+item.unverifiedReason:
        item.unverifiedReason,item.manualVerified?"success":"pending"));
    if(reply && !reply.error){
      const {token,evidence,replacement,replacementPath,copies}=reply;
      const check=bulkCheckbox(box,item.manualVerified?"Include this upgrade":"Accept this video",picked,"manualVideo");
      check.dataset.manualFocus="video";
      check.disabled=!finish && !!item.manualVerified;
      Object.assign(entry,{check,token,evidence,replacementPath});
      box.append(el("small",mediaSummary(replacement),"measure"));
      manualButton(box,"Open file",()=>savedRequest("openCompletedFile",item),message).dataset.manualFocus="file";
      for(const copy of copies){
        const section=el("div");
        section.className="candidateEntry";
        section.append(el("strong",displayCandidatePath(copy.path)));
        box.append(section);
        if(copy.durationSeconds) section.append(el("small",mediaSummary(copy),"measure"));
        if(copy.blocked){
          section.append(el("small","Protected · "+copy.blocked,"error"));
          continue;
        }
        manualButton(section,"Open original",async()=>{
          if(!await refreshManualEvidence([entry])) return null;
          return {op:"openOriginal",token:entry.token,index:copy.index};
        },message).dataset.manualFocus="original"+copy.index;
        if(batch){
          if(copy.automatic || finish){
            const include=bulkCheckbox(section,copy.automatic?"Approved permanent removal":"Remove this copy permanently",!changed,"manualCopy");
            include.dataset.manualFocus="copy"+copy.index;
            entry.copies.push({include,copy});
            if(copy.automatic) continue;
          }else section.append(el("small","Kept for review · Finish upgrades"));
          if(copy.confirmIdentity) section.append(el("small","Check that this original is the same video."));
          for(const difference of copy.differences) section.append(el("small",difference,"error"));
          continue;
        }
        const include=bulkCheckbox(section,"Remove this copy permanently",false,"manualCopy");
        include.dataset.manualFocus="copy"+copy.index;
        const identity=copy.confirmIdentity && bulkCheckbox(section,"I confirm this is the same video",false,"manualIdentity");
        if(identity) identity.dataset.manualFocus="identity"+copy.index;
        for(const difference of copy.differences) section.append(el("small",difference,"error"));
        const override=copy.differences.length && bulkCheckbox(section,"I accept these differences",false,"manualOverride");
        if(override) override.dataset.manualFocus="differences"+copy.index;
        entry.copies.push({include,identity,override,copy});
      }
    }else if(reply?.error){
      entry.token=null;
      box.append(el("small","Unavailable · "+reply.error,"error"));
      if(item.canOpenFile) manualButton(box,"Open file",()=>savedRequest("openCompletedFile",item),message).dataset.manualFocus="file";
    }
    if(focus){
      const control=[...box.querySelectorAll("[data-manual-focus]")].find(node=>node.dataset.manualFocus===focus && !node.disabled);
      (control || dialog.querySelector(".dialogBody")).focus({preventScroll:true});
    }
    body.scrollTop=scroll;
  }
  async function refreshManualEvidence(chosen,force=false){
    if(refreshing) return false;
    refreshing=true;
    let unchanged=true;
    update();
    try{
      for(const entry of chosen){
        if(!dialog.open) return false;
        if(!force && !entry.evidence) continue;
        message.textContent="Refreshing saved file review…";
        const data=savedRequest("reviewUnverified",entry.item);
        if(!force && entry.token) data.reviewToken=entry.token;
        try{
          const reply=await send(data);
          if(!dialog.open) return false;
          if(reply.evidence===entry.evidence && entry.check) entry.token=reply.token;
          else{
            unchanged=false;
            showReview(entry,reply,true);
            reviewNotice="Review evidence changed. Check the current files and confirm the selection again.";
          }
        }catch(error){
          unchanged=false;
          showReview(entry,{error:error.message},true);
          reviewNotice=error.message;
        }
      }
      return unchanged;
    }finally{refreshing=false;update();}
  }
  click(refresh,async()=>{
    reviewNotice="";
    await status();
    if(await refreshManualEvidence(entries,true)){
      message.dataset.tone="success";
      message.textContent="Saved file review refreshed.";
    }
  });
  for(const [index,item] of items.entries()){
    if(!dialog.open) return;
    message.dataset.tone="";
    message.textContent="Inspecting saved files · "+(index+1)+" of "+items.length;
    const entry={item:{...item},box:el("fieldset"),copies:[]};
    entries.push(entry);
    body.append(entry.box);
    showReview(entry);
    try{
      const issue=manualIssue(item);
      if(issue) throw new Error(issue);
      const reply=await send(savedRequest("reviewUnverified",item));
      if(!dialog.open) return;
      showReview(entry,reply);
    }catch(error){showReview(entry,{error:error.message});}
    // Later inspections may be slow. Keep unchecked videos and their copies in sync.
    update();
  }
  loading=false;
  update();
  function confirmManualRemoval(text){
    const {dialog:prompt,body,footer}=reviewDialog("Confirm permanent removal","manualRemovalConfirmation");
    const details=el("p",text),back=el("button","Back to review"),approve=el("button","Permanently remove");
    const actions=el("div");
    details.id="manualRemovalDetails";
    prompt.setAttribute("aria-describedby",details.id);
    actions.className="actionRow";
    approve.className="permanent";
    back.autofocus=true;
    actions.append(back,approve);
    body.append(details);
    footer.append(actions);
    removalPrompt=prompt;
    update();
    shadow.append(prompt);
    return new Promise(resolve=>{
      let approved=false;
      click(back,()=>prompt.close());
      click(approve,()=>{approved=true;prompt.close();});
      prompt.onclose=()=>{prompt.remove();resolve(approved);};
      prompt.showModal();
    });
  }
  function legacyReviewCurrent(chosen){
    // Older helpers pin the approval in the original token. Refresh their
    // displayed results without replacing that token with a new approval.
    const visible=new Map(visibleCompleted().map(item=>[item.ticket,item]));
    const current=chosen.every(({item,evidence})=>{
      if(evidence) return true;
      const match=visible.get(item.ticket);
      return match && (finish?unfinishedUpgrade(match):individual || needsVerification(match)) &&
        !!item.manualVerified===!!match.manualVerified;
    });
    if(!current){
      reviewNotice="Completed changed. Cancel and review the visible videos again.";
      update();
    }
    return current;
  }
  async function accept(remove){
    const count=update();
    if((remove?complete:verify).disabled || saving) return;
    const chosen=selected();
    reviewNotice="";
    const intent=selectionStamp();
    const selectionUnchanged=()=>{
      if(intent===selectionStamp()) return true;
      reviewNotice="Selection changed. Check the current permanent removal count before verifying.";
      update();
      return false;
    };
    const reviewStillMatches=async()=>dialog.open && selectionUnchanged() && legacyReviewCurrent(chosen) &&
      await refreshManualEvidence(chosen) && dialog.open && selectionUnchanged() && legacyReviewCurrent(chosen);
    if(!await reviewStillMatches()) return;
    const exceptions=chosen.some(entry=>entry.copies.some(c=>c.include.checked && !c.copy.automatic));
    if(remove && (!batch || exceptions)){
      const videos=chosen.length+(chosen.length===1?" video":" videos");
      const copies=count+(count===1?" older copy":" older copies");
      const approval=batch?"Confirm the selected identities and accept the listed differences for "+videos+".":
        "Accept "+videos+" as verified.";
      try{
        if(!await confirmManualRemoval(approval+" This permanently removes "+copies+". This cannot be undone.")) return;
        if(chosen.some(entry=>!entry.evidence)){
          await status();
          if(!online){
            reviewNotice="Connect to the helper and check the current selection before verifying.";
            return;
          }
        }
        if(!await reviewStillMatches()) return;
      }finally{
        removalPrompt=null;
        update();
        if(dialog.open) complete.focus({preventScroll:true});
      }
    }
    saving=true;
    cancel.disabled=true;
    for(const entry of entries) entry.box.disabled=true;
    update();
    message.dataset.tone="";
    let accepted=0,removed=0;
    try{
      if(batch){
        message.textContent="Verifying "+chosen.length+" saved videos…";
        const entries=chosen.map(({token,copies})=>{
          const selected=copies.filter(c=>c.include.checked);
          return {token,automatic:selected.filter(c=>c.copy.automatic).map(c=>c.copy.index),
            remove:selected.filter(c=>!c.copy.automatic).map(c=>c.copy.index)};
        });
        const result=await send({op:"finishUpgrades",approved:true,entries});
        const failures=result.results.filter(row=>row.error);
        const remaining=result.results.some(row=>row.cleanup?.some(cleanupIssue));
        note("Reviewed · "+result.results.filter(row=>row.accepted).length+" · "+result.removed+" of "+count+" removed."+
          (failures.length?" "+failures[0].error:"")+(remaining?" Check Upgrade results and Finish upgrades.":""),"completed",failures.length?"error":remaining?"pending":"success");
        return;
      }
      for(const {token,copies} of chosen){
        message.textContent="Verifying "+(accepted+1)+" of "+chosen.length;
        const selections=remove?copies.filter(c=>c.include.checked).map(({copy,identity})=>({
          index:copy.index,confirmed:true,identity:!!identity?.checked,differences:copy.differences})):[];
        const result=await send({op:"verifyCompleted",approved:true,token,remove:selections});
        if(!result.accepted) throw new Error("Check Completed for the latest result.");
        accepted++;
        removed+=result.cleanup.filter(c=>c.result===removedResult &&
          copies.some(e=>e.include.checked && e.copy.path===c.path)).length;
      }
      note("Verified by you · "+accepted+(remove?" · "+removed+" of "+count+" removed. Check Upgrade results.":""),"completed",remove && removed<count?"pending":"success");
    }catch(error){
      if(snapshot.historyReviewCounts && ["removal_approval_expired","completed_review_changed","completed_stale"].includes(error.issue?.reason)){
        reviewNotice=error.message;
        return;
      }
      note(error.message+" Check Completed before trying again.","completed","error");
    }finally{
      if(reviewNotice){
        saving=false;
        cancel.disabled=false;
        for(const entry of entries) entry.box.disabled=false;
        update();
      }else dialog.close();
      await status();
    }
  }
  click(verify,()=>accept(false));
  click(complete,()=>accept(true));
}
click($("reviewUnverified"),()=>manualDialog(visibleCompleted().filter(needsVerification)));
click($("finishUpgrades"),()=>manualDialog(visibleCompleted().filter(unfinishedUpgrade),false,true));
async function openHistoryReview(kind,offset=0){
  const {items,total}=await send({op:"completedHistory",kind,offset});
  if(page!=="completed" || shadow.querySelector(".manualDialog[open]")) return;
  if(!total){
    note(kind==="upgrades"?"There are no unfinished upgrades in Download history.":
      "There are no unverified saves in Download history.","completed");
    await status();
    return;
  }
  if(!items.length) return openHistoryReview(kind,Math.floor((total-1)/20)*20);
  await manualDialog(items,false,kind==="upgrades",{kind,offset,total});
}
click($("historyUnverified"),()=>openHistoryReview("unverified"));
click($("historyUpgrades"),()=>openHistoryReview("upgrades"));
click($("refreshCompleted"),()=>status());
function manualControls(controls,item){
  if(!item.unverifiedReason || item.unverifiedPath || !snapshot.manualVerification) return;
  if(!item.manualVerified){
    const mark=el("button","Mark as verified");
    mark.className="markVerified";
    const help=completedAction(controls,item,mark,"markVerified");
    const review=snapshot.finishUpgrades && unfinishedUpgrade(item);
    presentAction(mark,help,manualIssue(item),review?"Check the permanent removal count before verifying.":"Accept this video and keep all older copies.");
    click(mark,async()=>{
      if(review) return manualDialog([item],true);
      presentAction(mark,help,"Checking…","",{kind:"running",label:"Verifying saved video…"});
      try{
        const {token}=await send(savedRequest("reviewUnverified",item));
        const result=await send({op:"verifyCompleted",token,approved:true,remove:[]});
        if(!result.accepted) throw new Error("Check Completed for the latest result.");
        note(result.alreadyAccepted?"This save was already verified.":"Verified by you · Older copies kept","completed","success");
      }catch(error){
        note(error.message+" Check Completed before trying again.","completed","error");
        presentAction(mark,help,manualIssue(item),error.message);
      }finally{await status();}
    });
  }
  if(unfinishedUpgrade(item)){
    const complete=el("button","Complete upgrade…");
    complete.className="completeUpgrade";
    const help=completedAction(controls,item,complete,"completeUpgrade");
    presentAction(complete,help,manualIssue(item),"Review each original before permanent removal.",
      {kind:"destructive",label:"Review removal"});
    click(complete,()=>manualDialog([item],true,true));
  }
}
function renderUnverifiedNotices(){
  const all=[...snapshot?.jobs||[],...snapshot?.completed||[]].filter(unverifiedSave);
  const tickets=new Set(all.map(item=>item.ticket));
  for(const ticket of dismissedUnverifiedNotices) if(!tickets.has(ticket)) dismissedUnverifiedNotices.delete(ticket);
  const items=all.filter(item=>!dismissedUnverifiedNotices.has(item.ticket));
  $("unverifiedNotice").hidden=!items.length || page==="settings";
  if($("unverifiedNotice").hidden) return;
  const summary=$("unverifiedSummary"),label=items.length+(items.length===1?" unverified file kept":" unverified files kept");
  if(summary.textContent!==label) summary.textContent=label;
  const list=$("unverifiedTickets");
  const stamp=JSON.stringify(items.map(item=>[item.ticket,item.filename,item.title,unverifiedReason(item),item.unverifiedPath]));
  if(list.stamp===stamp) return;
  const expanded=new Set([...list.children].filter(fold=>fold.open).map(fold=>fold.dataset.ticket));
  list.stamp=stamp;
  list.replaceChildren(...items.map(item=>{
    const fold=el("details");
    fold.dataset.ticket=item.ticket;
    fold.open=expanded.has(item.ticket);
    fold.append(el("summary","#"+item.number+" · "+(item.filename || item.title)),el("small",unverifiedReason(item)));
    if(item.unverifiedPath) fold.append(el("small",item.unverifiedPath));
    return fold;
  }));
}
click($("dismissUnverified"),()=>{
  for(const fold of $("unverifiedTickets").children) dismissedUnverifiedNotices.add(fold.dataset.ticket);
  $("unverifiedDetails").open=false;
  renderUnverifiedNotices();
  renderStatus();
  $("statusDetails").focus({preventScroll:true});
});
function queueFocus(target){
  const active=shadow.activeElement;
  const row=active?.closest("[data-ticket]");
  if(!row || !target.contains(row)) return;
  return {key:row.dataset.queueKey || row.dataset.ticket,control:active.dataset.queueFocus,active};
}
function restoreQueueFocus(focus,list){
  if(!focus || shadow.activeElement===focus.active) return;
  const row=list.find(node=>(node.dataset.queueKey || node.dataset.ticket)===focus.key);
  const equivalent=focus.control && row && [...row.querySelectorAll("[data-queue-focus]")].find(node=>
    node.dataset.queueFocus===focus.control && !node.disabled);
  if(equivalent?.checkVisibility()) equivalent.focus({preventScroll:true});
  else if(row){
    row.tabIndex=-1;
    row.focus({preventScroll:true});
  }else $(page==="jobs"?"work":"done").focus({preventScroll:true});
}
function completedAction(controls,item,button,id){
  const entry=el("div"),feedback=el("small");
  entry.className="actionEntry";
  feedback.id="action-"+item.ticket+"-"+id;
  feedback.setAttribute("aria-live","polite");
  button.dataset.queueFocus=id;
  button.setAttribute("aria-describedby",feedback.id);
  entry.append(button,feedback);
  controls.append(entry);
  return feedback;
}
const processingLabels={waiting:"Waiting to process",assembly:"Assembly",verify:"Media verification",
  tags:"Writing tags",tagged:"Tagged-file verification",copy:"Copying to destination",
  publish:"Saving",cleanup:"Upgrade cleanup"};
function queueSource(item,completed=false){
  const {id,ticket}=item;
  const addresses=row=>row && !row.multiple && !row.sourceWithheld?[row.sourcePage,row.originalPage]:[];
  const currentAddresses=()=>addresses(ticket?
    (completed?snapshot.completed:snapshot.jobs).find(job=>job.ticket===ticket && job.id===id):
    snapshot.pendingSources?.[id]);
  const controls=sourceControls(addresses(item),{currentAddresses});
  controls.querySelector(".sourceOpen").dataset.queueFocus="source";
  return controls;
}
function renderQueue(){
  if(!snapshot) return;
  const {jobs:work,completed}=snapshot;
  renderStatus();
  const done=page==="completed";
  const shown=done?visibleCompleted():work;
  if(done) completedFilters.forEach(([,label,match],i)=>{
    const option=completedFilter.children[i],text=label+" ("+completed.filter(match).length+")";
    if(option.textContent!==text) option.textContent=text;
  });
  const upgrades=done?shown.filter(unfinishedUpgrade).length:0;
  $("finishUpgrades").hidden=page!=="completed" || !snapshot.finishUpgrades || !upgrades;
  $("finishUpgrades").textContent="Finish upgrades ("+upgrades+")";
  const outstanding=done?shown.filter(needsVerification).length:0;
  $("reviewUnverified").hidden=page!=="completed" || !snapshot.manualVerification || !outstanding;
  $("reviewUnverified").textContent="Review unverified ("+outstanding+")";
  const waiting=new Set(waitingJobs().map(j=>j.ticket));
  if([...waitingTagTickets].some(ticket=>!waiting.has(ticket))){
    waitingTagTickets.clear();
    waitingTagEditor.status.textContent="Selection changed. Select the waiting jobs again.";
  }
  waitingTagControls();
  const selectingTags=!$("waitingTags").hidden && $("waitingTags").open;
  const pending=snapshot.pending||[];
  for(const [id,label,n] of [["work","Queue",work.length+pending.length],["done","Completed",completed.length]]){
    const suffix=" ("+n+")";
    if($(id).textContent!==label+suffix) $(id).replaceChildren(label,el("span",suffix));
    $(id).setAttribute("aria-label",label+suffix);
  }
  const options=queueOptions(snapshot);
  const listFocus=shadow.activeElement;
  const recovering=page==="jobs" && options.attention>0 && !privateWindow();
  $("resumeSaved").hidden=!recovering;
  if(recovering) actionCount($("resumeSaved"),options.attention);
  $("resumeSaved").disabled=!online || !snapshot.settings.rights ||
    snapshot.sessionError || !!resumeDialog || submitting || waitingTagBusy;
  $("cancelQueue").hidden=$("cancelHelp").hidden=page!=="jobs" || !options.cancel;
  $("cancelQueue").disabled=!online || submitting || waitingTagBusy || !!resumeDialog;
  $("cancelHelp").textContent=pending.length?"Stops all jobs. Discards partial downloads and saved choices.":
    "Stops all jobs and discards partial downloads.";
  $("pendingLine").hidden=page!=="jobs" || !pending.length;
  if(!$("pendingLine").hidden){
    const count=" ("+pending.length+")";
    const summary="Saved queue"+count;
    if($("pendingSummary").textContent!==summary) $("pendingSummary").textContent=summary;
    const pages=$("pendingPage"),limit=reviewLimit(),pagination=pending.length+":"+limit;
    if(pages.dataset.pagination!==pagination){
      const previous=Number(pages.value)||0;
      pages.dataset.pagination=pagination;
      pages.hidden=pending.length<=limit;
      pages.replaceChildren();
      for(let n=0;n<pending.length;n+=limit)
        pages.add(new Option((n+1)+" to "+Math.min(n+limit,pending.length),String(n)));
      pages.value=String(Math.floor(Math.min(previous,pending.length-1)/limit)*limit);
    }
    const start=Number(pages.value)||0;
    const labels=pending.slice(start,start+reviewLimit()).map(({id,height})=>
      [snapshot.pendingTitles?.[id]||"Saved item",height,id,snapshot.pendingSources?.[id]]);
    const list=$("pendingItems");
    const stamp=JSON.stringify([start,labels]);
    if(list.stamp!==stamp){
      list.stamp=stamp;
      list.replaceChildren(...labels.map(([title,height,id,source],i)=>{
        const row=el("div"),label=el("small",(start+i+1)+". ");
        label.append(el("span",title,"title"));
        if(height) label.append(" · ",el("span",height+"p","measure"));
        row.append(label,queueSource({...source,id}));
        return row;
      }));
      list.scrollTop=0;
    }
  }
  const bytes=work.reduce((sum,item)=>sum+(item.partialBytes||0),0);
  $("clearPartials").disabled=!online || !bytes || !snapshot.canClearPartials;
  $("partialSize").textContent=snapshot.canClearPartials?
    units(bytes)+" kept for Resume. Clearing keeps the rows. Active downloads and saved files stay untouched.":
    "Update the helper after the queue drains to clear partial downloads.";
  if($("queue").hidden){validateSourceMenu();return;}
  $("pause").textContent=snapshot.paused?"Resume queue":"Pause queue";
  $("pause").setAttribute("aria-pressed",snapshot.paused);
  const count=snapshot.seenCount ?? Object.keys(snapshot.seen).length;
  $("historyCount").textContent=count+" unique video"+(count===1?"":"s")+" remembered";
  const history=snapshot.historyReviewCounts;
  $("historyReviewTools").hidden=!history || !(history.unverified || history.upgrades);
  for(const [id,label,kind] of [["historyUnverified","Review unverified","unverified"],["historyUpgrades","Finish upgrades","upgrades"]]){
    $(id).hidden=!history?.[kind];
    $(id).disabled=!online;
    $(id).textContent=label+" ("+(history?.[kind] || 0)+")";
  }
  if(page==="completed" && $("sourceList").dataset.revision!==snapshot.seenVersion){
    const list=$("sourceList"),previous=list.value;
    const pages=sourcePages(Object.values(snapshot.qualityHistory||{}).flatMap(item=>item.sourcePages||[item.sourcePage]));
    list.replaceChildren(...pages.map(url=>new Option(url,url)));
    if(pages.includes(previous)) list.value=previous;
    list.onchange=()=>{
      $("fullSourceAddress").textContent=list.value;
      const source=sourceControls(list.value,{label:"Open source page",
        currentAddresses:()=>list.value,isActive:()=>page==="completed"});
      source.firstElementChild.id="reopenSaved";
      $("savedSourceControl").replaceChildren(source);
      validateSourceMenu();
    };
    list.onchange();
    $("savedSources").hidden=!pages.length;
    list.dataset.revision=snapshot.seenVersion;
  }
  const filtered=done && completedFilter.value!=="all";
  $("historyScope").hidden=!filtered;
  if(filtered) $("forget").setAttribute("aria-describedby","historyScope");
  else $("forget").removeAttribute("aria-describedby");
  $("forget").disabled=!online || !count || filtered;
  const {removable,active}=options;
  const clearLabel=removable.length?clearQueueLabel(removable)+" ("+removable.length+")":"";
  $("clear").hidden=!done && !options.clear;
  $("listEmpty").hidden=!$("clear").hidden || !$("cancelQueue").hidden;
  const kept=[];
  if(active) kept.push(active+" active or paused "+(active===1?"download":"downloads"));
  if(pending.length) kept.push("saved choices");
  $("clearHelp").hidden=done || !options.clear || !kept.length;
  $("clearHelp").textContent=kept.length?"Keeps "+kept.join(" and ")+".":"";
  if($("clearHelp").hidden) $("clear").removeAttribute("aria-describedby");
  else $("clear").setAttribute("aria-describedby","clearHelp");
  $("clear").textContent=filtered?"Clear visible ("+shown.length+")":done?"Clear completed":clearLabel;
  if(done) $("clear").removeAttribute("data-queue");
  else $("clear").setAttribute("data-queue","");
  $("clear").disabled=!online || (done?!shown.length:!snapshot.canClearInactive || !removable.length);
  const listMenu=$("queueMaintenance");
  if(listFocus && listMenu.contains(listFocus) && (listFocus.hidden || listFocus.disabled))
    listMenu.focus({preventScroll:true});
  const target=$("entries"),focus=queueFocus(target);
  const previous=$("jobs").scrollTop;
  const first=work.find(j=>j.state==="Queued" && !j.holdReason);
  const attempts=[...inQueue.values()];
  const recent=attempts.filter(j=>j.recent);
  $("queueSummary").hidden=page!=="jobs";
  $("jumpRecent").hidden=$("recentText").hidden=page!=="jobs" || !recent.length;
  if(!$("recentText").hidden){
    const label=recent.length===1?"Latest · #"+recent[0].number:"Latest "+recent.length;
    const position=label+" · "+(attempts.indexOf(recent[0])+1)+" of "+attempts.length;
    setText($("recentText"),position);
    $("recentText").title=position;
  }
  $("resumeOthers").hidden=page!=="jobs" || !snapshot.solo;
  const list=[];
  // Keep waiting controls and completed actions mounted to preserve focus across polls.
  const old=new Map(Array.from(target.children,n=>[n.dataset.queueKey || n.dataset.ticket,n]));
  if(!shown.length) list.push(el("small",filtered?"No matching completed downloads":page==="jobs"?(pending.length?"No active downloads":"No pending downloads"):"No completed downloads"));
  for(const item of shown) {
    const queued=page==="jobs" && waiting.has(item.ticket);
    const nextUp=queued && first===item;
    const key=done?completedKey(item):item.ticket;
    const cached=old.get(key);
    const stamp=queued?[item.id,item.sourcePage,item.originalPage,nextUp,item.recent,item.holdReason,online,!!snapshot.solo,!!snapshot.browserHold,!!snapshot.canStartNow,item.partialBytes,
      selectingTags,waitingTagTickets.has(item.ticket),selectingTags?JSON.stringify(item.tags):""].join("/"):null;
    const {received,total,projectedBytes,projectedVideoBytes,segmentsDone,bps,idle,transferDiagnostics:measurements,...transferFields}=item;
    const completedStamp=page==="completed"?JSON.stringify([item,online,snapshot.settings.rights,snapshot.manualVerification,snapshot.finishUpgrades]):null;
    // Transfer measurements can update without moving a focused action.
    const transferStamp=!queued && page==="jobs"?
      JSON.stringify([transferFields,!!measurements,online,snapshot.browserHold,snapshot.solo,
        item.retry && snapshot.settings.rights]):null;
    if((queued && cached?.waitingStamp===stamp) || (completedStamp && cached?.completedStamp===completedStamp)){
      list.push(cached);
      continue;
    }
    const line=el("div"); line.className="item queueRecord";
    line.completedStamp=completedStamp;
    line.transferStamp=transferStamp;
    line.dataset.ticket=item.ticket;
    line.dataset.queueKey=key;
    line.waitingStamp=stamp;
    line.classList.toggle("recent",!!item.recent);
    const title=el("div");
    const heading=el("div",item.filename || item.title);
    heading.className="queueTitle";
    heading.title=heading.textContent;
    title.append(heading);
    const unverified=needsVerification(item) || item.unverifiedPath;
    const recoveryStatus=page==="jobs" && !item.retry && item.state!=="Paused" && item.recoveryStatus;
    const processing=processingLabels[item.stage];
    const held=queued && heldJobLabels[item.holdReason];
    const state=processing || recoveryStatus || (held?"Waiting · "+held:unverified?"Unverified":nextUp?"Next up":item.state);
    const hideMetrics=["waiting","checking","retaining"].includes(item.recoveryStage) ||
      !item.recoveryStage && item.state==="Checking alternatives";
    let quality=item.height?item.height+"p":"Unknown height";
    if(item.measuredWidth && item.measuredHeight!==item.height)
      quality+=" · "+item.measuredWidth+"×"+item.measuredHeight;
    if(!item.height && item.sample){
      const {height,audio}=item.sample;
      quality="First segment · "+(height?height+"p"+(audio?" with audio":", no audio detected"):"audio detected, no video");
    }
    const details=page==="jobs"?el("details"):title;
    if(details!==title){
      details.className="transferDetails";
      details.open=!!cached?.querySelector(".transferDetails")?.open;
      title.append(details);
    }
    const meta=el(page==="jobs"?"summary":"small");
    meta.dataset.queueFocus="transferDetails";
    const awaiting=queued && !nextUp || item.state==="Paused" || item.recoveryStage==="waiting";
    const tone=item.userCancelled?"unavailable":unverified?"pending":item.retry || done && savedIssue(item)?"error":
      done?"success":awaiting?"pending":"";
    meta.replaceChildren("#"+item.number+" · ",el("span",quality,item.height || item.sample?"measure":"unavailable"),
      " · ",el("span",state,tone),snapshot.solo===item.ticket?" · Running alone":"");
    if(processing && item.stageMs!=null) meta.append(" · "+elapsed(item.stageMs));
    if(item.stage==="copy" && item.copyTotal>0)
      title.append(el("small",Math.floor(100*item.copyBytes/item.copyTotal)+"% · "+
        units(item.copyBytes)+" / "+units(item.copyTotal),"measure"));
    if(nextUp) meta.className="nextUp";
    details.append(meta);
    if(unverified){
      const warning=el("details"),summary=el("summary",item.unverifiedPath?"Unverified · Saved separately":"Unverified · Saved with warning");
      warning.className="unverifiedWarning";
      warning.open=!!cached?.querySelector(".unverifiedWarning")?.open;
      summary.dataset.queueFocus="unverifiedWarning";
      warning.append(summary,el("small",unverifiedReason(item)));
      if(item.unverifiedPath) warning.append(el("small",item.unverifiedPath));
      title.append(warning);
    }
    if(item.cleanup?.length){
      const results=cleanupResults(item);
      if(page==="completed"){
        const fold=el("details");
        fold.className="completedUpgradeResults";
        fold.open=!!cached?.querySelector(".completedUpgradeResults")?.open;
        const removed=item.cleanup.filter(copy=>copy.result===removedResult).length;
        const pending=item.cleanup.filter(copy=>copy.result.startsWith("Removal pending")).length;
        const outcome=item.cleanup.length===1?item.cleanup[0].result:
          removed+" removed · "+(item.cleanup.length-removed-pending)+" kept"+(pending?" · "+pending+" uncertain":"");
        const tone=item.cleanup.length===1?cleanupTone(outcome):removed===item.cleanup.length?"success":
          item.cleanup.some(cleanupIssue)?"pending":"";
        const summary=el("summary");
        summary.append(el("span","Upgrade results · "+outcome,tone));
        summary.dataset.queueFocus="upgradeResults";
        fold.append(summary,...results);
        title.append(fold);
      }else title.append(...results);
    }
    if(item.upgradeCount) title.append(el("small","Upgrade · "+item.upgradeCount+" selected · "+
      (item.removeCopies?"Remove after verification":"Keep originals")));
    if(item.recovery && !item.filename && !item.recoveryStatus) details.append(el("small",item.recovery));
    if(item.lateMatch) title.append(el("small","Folder check found a "+item.lateMatch+"p copy after approval","pending"));
    if(item.destination){
      const path=el("small","Save to "+item.destination);
      path.className="routePath";
      details.append(path);
    }
    if(queued && selectingTags){
      const pick=el("input");
      pick.className="waitingTagPick";
      pick.dataset.queueFocus="selectTag";
      pick.type="checkbox";
      pick.checked=waitingTagTickets.has(item.ticket);
      pick.onchange=event=>{
        if(!event.isTrusted) return;
        if(pick.checked) waitingTagTickets.add(item.ticket);
        else waitingTagTickets.delete(item.ticket);
        waitingTagControls();
      };
      const label=el("label");
      label.className="waitingTagLabel";
      label.append(pick,el("span","Select #"+item.number+" for tag editing"));
      const tags=el("small",item.tags?.length?"Tags · "+item.tags.join(", "):"Tags · none");
      tags.className="effectiveTags";
      title.append(label,tags);
    }
    if(!hideMetrics && (item.segments || item.total) && !item.filename && (!item.retry || item.resumable)){
      const pct=Math.min(100,100*(item.segments?item.segmentsDone/item.segments:item.received/item.total));
      const text=pct>0 && pct<0.1?"<0.1%":pct<100&&pct>99.9?">99.9%":pct.toFixed(1)+"%";
      const wrap=el("div"); wrap.className="transfer";
      const bar=el("div"); bar.className="meter";
      bar.setAttribute("role","progressbar");
      bar.setAttribute("aria-label","Download "+item.number);
      bar.setAttribute("aria-valuenow",String(pct));
      bar.setAttribute("aria-valuetext",text+(item.segments?" of segments":""));
      const fill=el("i"); fill.style.width=pct+"%";
      const number=el("span",text); number.className="percent";
      bar.append(fill); wrap.append(bar,number); title.append(wrap);
    }
    const stats=hideMetrics?[]:progress(item);
    if(stats.length){
      const figures=el("small");
      figures.className="figures"+(item.filename?" elapsed":"");
      figures.setAttribute("role","group");
      figures.setAttribute("aria-label",stats.map(stat=>stat.title||stat.textContent).join(". "));
      for(const stat of stats) stat.setAttribute("aria-hidden","true");
      figures.append(...stats);
      title.append(figures);
    }
    if(page==="jobs" && !hideMetrics){
      const measurements=transferMeasurements(item);
      details.append(measurements);
      if(item.state==="Downloading" && item.idle>=5){
        const idle=el("small","No new data written for "+item.idle+"s","pending");
        idle.className="transferIdle";
        title.append(idle);
      }
    }
    const timing=audioMeasurements(item);
    if(item.stageTimes || item.initialHeight!==undefined || item.sourceChecks?.length || item.listedHeights?.length ||
       item.retried410 || item.timingRetry || timing || item.measuredWidth && item.measuredHeight || measurements){
      const technical=el("details");
      technical.className="queueTechnical";
      technical.open=!!cached?.querySelector(".queueTechnical")?.open;
      const summary=el("summary",page==="jobs"?"Diagnostics":"Transfer details");
      summary.dataset.queueFocus="technical";
      const measure=text=>technical.append(el("small",text,"measure"));
      technical.append(summary);
      if(measurements && page==="jobs") technical.append(transferDiagnostics(item));
      if(item.manualVerified) technical.append(el("small","Original warning · "+item.unverifiedReason));
      for(const [field,label] of [["transferMs","Transfer"],["processingMs","Processing"],["recoveryMs","Recovery"]]){
        if(item[field]!=null) measure(label+" · "+(item[field]<1000?item[field]+" ms":elapsed(item[field])));
      }
      for(const [key,ms] of Object.entries(item.stageTimes||{})){
        if(processingLabels[key] && ms!=null) measure(processingLabels[key]+" · "+(ms<1000?ms+" ms":elapsed(ms)));
      }
      if(item.listedHeights?.length)
        measure("Listed qualities · "+item.listedHeights.map(h=>h+"p").join(", "));
      if(item.initialHeight!==undefined){
        const initial=item.initialHeight?item.initialHeight+"p":"Unknown height";
        measure("Requested · "+(item.fixedQuality?initial:"Best")+" · Initially selected · "+initial);
      }
      for(const check of item.sourceChecks||[]) technical.append(el("small",check));
      if(item.measuredWidth && item.measuredHeight)
        measure((unverified?"Measured file":"Verified file")+" · "+item.measuredWidth+"×"+item.measuredHeight);
      if(item.retried410) technical.append(el("small","Retried with the site name on the playlist host after HTTP 410."));
      if(item.timingRetry) technical.append(el("small",item.filename?"Corrected packet timestamps.":"Tried local timestamp correction."));
      if(timing) measure(timing);
      details.append(technical);
    }
    const gone=(item.hlsFailure || item.directFailure)?.status===410;
    // Keep the same validated source and any tab choices through progress polls.
    line.sourceStamp=JSON.stringify([done,item.id,item.sourcePage,item.originalPage,item.multiple,item.sourceWithheld]);
    const source=cached?.sourceStamp===line.sourceStamp?cached.sourceControl:queueSource(item,done);
    line.sourceControl=source;
    if(!(transferStamp && cached?.transferStamp===transferStamp)) title.append(source);
    const available=!source.querySelector(".sourceOpen").disabled;
    if(item.retry && available){
      if(item.segments && !item.resumable && (gone || item.hlsFailure?.status===404 || item.segmentsDone===item.segments))
        title.append(el("small","Restart checks the source page for fresh links."));
    }else if(gone) title.append(el("small","Reload the video page for fresh links. Retrying uses the same address."));
    if((gone || (item.hlsFailure && !["denied","cancelled"].includes(item.hlsFailure.reason))) &&
       pageTransfers.has(item.ticket) && mode==="page" && !autoStarted){
      const recheck=gone && item.hlsFailure && autoEnabled();
      const choose=el("button",recheck?"Recheck in Videos":"Review in Videos");
      choose.className="chooseStream";
      choose.dataset.queueFocus="review";
      click(choose,()=>reviewFailed(item,recheck));
      title.append(choose);
    }else if(!available && item.hlsFailure?.status===404){
      title.append(el("small","Reopen the video page to check for new streams."));
    }
    line.append(title);
    const controls=el("div");
    controls.className="queueActions";
    if(page==="completed"){
      for(const [available,op,label,unavailable] of [
        [item.canOpenFile,"openCompletedFile","Open file","The helper cannot open this saved file."],
        [item.canOpenFolder,"openCompletedFolder","Open folder","The helper cannot open this file’s containing folder."]
      ]){
        const open=el("button",label);
        open.className=op;
        const feedback=completedAction(controls,item,open,op);
        const issue=available!==true?unavailable:!online?"Connect to the helper first.":"";
        presentAction(open,feedback,issue);
        click(open,async()=>{
          presentAction(open,feedback,"Opening…","",{kind:"running",label:label==="Open file"?"Opening file…":"Opening folder…"});
          try{
            const reply=await send(savedRequest(op,item));
            note(reply.note,"completed","success");
            presentAction(open,feedback,"","",{kind:"completed",label:label==="Open file"?"✓ File opening requested":"✓ Folder opening requested"});
          }catch(error){
            note(error.message,"completed","error");
            presentAction(open,feedback,!online?"Connect to the helper first.":"",error.message);
            await status();
          }
        });
      }
      manualControls(controls,item);
      const remove=el("button","Remove from list");
      remove.className="remove";
      const listFeedback=completedAction(controls,item,remove,"removeFromList");
      const onlineIssue=online?"":"Connect to the helper first.";
      presentAction(remove,listFeedback,onlineIssue,"Keeps the saved files and history.");
      click(remove,()=>command({op:"clearCompleted",tickets:[item.ticket]}));
      const erase=el("button","Delete from disk…");
      erase.className="deleteSaved";
      const deleteFeedback=completedAction(controls,item,erase,"deleteSaved");
      presentAction(erase,deleteFeedback,onlineIssue || (!item.canDelete?"Deletion is unavailable for this saved file.":""),
        "Permanently deletes this save from disk and forgets it in history.",{kind:"destructive",label:"Permanent deletion"});
      click(erase,()=>{
        if(confirm("Permanently delete "+item.filename+(item.hasMetadata?" and its matching JSON":"")+
          " from disk and forget this save? This cannot be undone."))
          return command({op:"deleteSaved",ticket:item.deleteTicket || item.ticket,approved:true});
      });
    }else if(item.retry){
      const remove=el("button","Remove attempt");
      remove.className="remove";
      remove.dataset.queueFocus="removeAttempt";
      remove.title="Remove attempt and discard partial data";
      click(remove,()=>removeJob(item));
      controls.append(remove);
    }
    if(page==="jobs"){
      if(queued){
        const picker=downloadPicker(item,nextUp);
        picker.dataset.queueFocus="downloadOptions";
        picker.disabled=!online;
        picker.options[2].disabled=picker.options[3].disabled=!snapshot.canStartNow || !!snapshot.solo || !!snapshot.browserHold;
        title.append(picker);
      }
      const action=el("button",item.retry?retryLabel(item):"Cancel");
      action.dataset.queueFocus=item.retry?"retry":"cancel";
      if(item.retry && !snapshot.settings.rights){
        action.disabled=true;
        action.title="Confirm permission under "+settingPath("rights");
      }
      click(action,()=>item.retry?retry(item):command({op:"cancel",id:item.id,ticket:item.ticket}));
      if(item.pausable && snapshot.browserHold!=="pause" && (!snapshot.solo || snapshot.solo===item.ticket)){
        const paused=item.state==="Paused";
        const hold=el("button",paused?"Resume":"Pause");
        hold.className="hold";
        hold.dataset.queueFocus="hold";
        hold.disabled=!online;
        hold.title=paused?"Resume only this transfer":"Pause this transfer at the next read";
        click(hold,()=>holdTransfer(item));
        controls.append(hold);
      }
      controls.append(action);
      queueTools(line,item,queued,nextUp);
    }
    if(page==="completed"){
      line.classList.add("completedRecord");
      const more=el("details");
      more.className="queueMore";
      more.open=!!cached?.querySelector(".queueMore")?.open;
      const summary=el("summary","Actions");
      summary.dataset.queueFocus="completedActions";
      more.append(summary,controls);
      line.append(more);
    }else line.append(controls);
    if(page==="jobs"){
      line.classList.add(queued?"waitingRow":item.retry?"failedRow":"transferRow");
      const full=queued || item.retry?".transfer,.figures,.transferIdle":".transferDetails,.transfer,.figures,.transferIdle";
      for(const detail of title.querySelectorAll(full)){
        detail.classList.add("full");
        line.append(detail);
      }
    }
    if(transferStamp && cached?.transferStamp===transferStamp){
      for(const part of [".transfer",".figures",".transferIdle"]){
        const previousPart=cached.querySelector(part),nextPart=line.querySelector(part);
        if(nextPart && previousPart) previousPart.replaceWith(nextPart);
        else if(nextPart) cached.append(nextPart);
        else previousPart?.remove();
      }
      for(const part of [".transferMeasurements",".transferDiagnostics"]){
        const previousPart=cached.querySelector(part),nextPart=line.querySelector(part);
        if(previousPart && nextPart) previousPart.replaceChildren(...nextPart.children);
      }
      list.push(cached);
    }else list.push(line);
  }
  const retained=new Set(list);
  for(const node of old.values()) if(!retained.has(node)) node.remove();
  list.forEach((node,i)=>{
    if(highlighted && node.dataset.ticket===highlighted) node.setAttribute("aria-current","true");
    else node.removeAttribute("aria-current");
    if(target.children[i]!==node) target.insertBefore(node,target.children[i]||null);
  });
  restoreQueueFocus(focus,list);
  $("jobs").scrollTop=previous;
  validateSourceMenu();
}
for(const [id,name] of Object.entries({videos:"videos",work:"jobs",done:"completed",settings:"settings"}))
  click($(id),()=>{
    switchPanel(name);
    if(name==="videos") startPlaylist();
    if(name==="completed") requestStatus();
  });
click($("pause"),()=>command({op:"pause",paused:!snapshot.paused}));
function openFolderControls(){
  const visible=page==="completed" && snapshot?.canOpenFolder===true;
  const location=snapshot?.destination;
  $("openFolder").hidden=$("openFolderPath").hidden=!visible;
  $("openFolder").disabled=!visible || !online || openingFolder || dirty.has("folder") || !location?.folderId;
  $("openFolderPath").textContent=location?.folderId?location.path:
    location?.error || "Download folder unavailable. Check "+settingPath("folder")+".";
  controlHelp("openFolderHelp",!visible?"":!online?"Connect to the helper to open this folder.":
    openingFolder?"Opening the download folder…":dirty.has("folder")?
    "Wait for the download folder setting to save, or check "+settingPath("folder")+".":"");
}
click($("openFolder"),async()=>{
  if($("openFolder").disabled || $("openFolder").hidden) return;
  const {path:destination,folderId}=snapshot.destination;
  const folder=snapshot.settings.folder;
  openingFolder=true;
  openFolderControls();
  try{
    const reply=await send({op:"openFolder",folder,destination,folderId});
    note(reply.note,"completed","success");
  }catch(error){
    note(error.message,"completed","error");
    await status();
  }finally{
    openingFolder=false;
    openFolderControls();
  }
});
click($("forget"),async()=>{
  if(page!=="completed" || completedFilter.value!=="all") return;
  const select=$("period");
  if(!confirm("Forget download history for "+select.selectedOptions[0].textContent.toLowerCase()+" across all tabs? Saved files stay on disk.")) return;
  await command({op:"clearHistory",period:select.value});
});
function inactive(item){return item.retry || item.state==="Queued";}
function queueOptions({jobs,pending=[],cancelQueueRevision,canClearInactive,queueRecovery,attentionCount}){
  const removable=jobs.filter(inactive),active=jobs.length-removable.length;
  const saved=pending.length,live=jobs.some(job=>!job.retry);
  const cancel=!!cancelQueueRevision && !!jobs.length && (live || !!saved);
  // Offer both actions only when clearing the list would leave something behind.
  const clear=!!canClearInactive && !!removable.length && (!cancel || !!active || !!saved);
  return {removable,active,cancel,clear,attention:queueRecovery?attentionCount:0};
}
function clearQueueLabel(list){
  if(list.every(j=>j.userCancelled)) return "Clear cancelled attempts";
  const cancelled=list.some(j=>j.userCancelled);
  if(list.every(j=>j.retry)) return cancelled?"Clear failed and cancelled attempts":"Clear failed attempts";
  if(!list.some(j=>j.retry)) return "Clear waiting jobs";
  return cancelled?"Clear waiting jobs and past attempts":"Clear waiting and failed jobs";
}
function confirmQueueRemoval(list,pending,entire){
  const counts=[[list.filter(j=>!inactive(j)).length,"active or paused"],
    [list.filter(j=>j.state==="Queued").length,"waiting"],
    [list.filter(j=>j.retry && !j.userCancelled).length,"failed"],
    [list.filter(j=>j.retry && j.userCancelled).length,"cancelled"],[pending,"saved for recovery"]];
  const summary=counts.filter(([n])=>n).map(([n,label])=>n+" "+label).join(" · ");
  const action=entire?"Cancel the entire queue":clearQueueLabel(list);
  const warning=entire?(pending?"All jobs stop and saved choices are forgotten. ":"All unfinished jobs stop. "):
    "Active or paused downloads and saved choices stay in place. ";
  return confirm(action+" across tabs?\n\n"+summary+"\n\n"+warning+
    "Partial downloads for removed jobs will be discarded. Completed files, originals and the Videos review stay in place.");
}
click($("cancelQueue"),()=>{
  if(page!=="jobs" || !online || submitting || waitingTagBusy || resumeDialog) return;
  const {jobs,pending,cancelQueueRevision:revision}=snapshot;
  if(revision && (jobs.length || pending.length) && confirmQueueRemoval(jobs,pending.length,true))
    return command({op:"cancelQueue",approved:true,revision});
});
click($("clearPartials"),()=>{
  const partials=snapshot.jobs.filter(j=>j.partialBytes>0);
  const size=units(partials.reduce((sum,item)=>sum+item.partialBytes,0));
  if(partials.length && confirm("Discard "+size+" of partial data for "+partials.length+
    " failed or waiting downloads? These downloads will start over. Active downloads and saved files stay untouched."))
    return command({op:"clearPartials",approved:true,tickets:partials.map(j=>j.ticket)});
});
click($("clear"),()=>{
  if(!online) return;
  if(page==="jobs"){
    const list=snapshot.jobs.filter(inactive);
    if(snapshot.canClearInactive && list.length && confirmQueueRemoval(list,0,false))
      return command({op:"clearInactive",tickets:list.map(j=>j.ticket)});
    return;
  }
  if(page!=="completed") return;
  const tickets=visibleCompleted().map(item=>item.ticket);
  if(tickets.length) return command({op:"clearCompleted",tickets});
});
function admittedChoices(state){
  const pending=new Set((state.pending||[]).map(item=>item.id));
  return new Set([...state.jobs,...state.completed].map(item=>item.id).filter(id=>!pending.has(id)));
}
function jobs(reply) {
  if(!reply.seen || !reply.destination || !reply.watch || !reply.canStartNow) throw new Error("Restart the updated TubePocket helper after your queue drains.");
  online=true;
  const location=reply.destination;
  const changedLimit=location.maxBytes!==snapshot?.destination?.maxBytes;
  const thumbnailsChanged=reply.settings.showThumbnails!==snapshot?.settings.showThumbnails;
  if(reply.reviewDraftRevision && !reviewDraft.active && reviewDraft.loaded &&
      reviewDraft.revision!==reply.reviewDraftRevision){
    reviewDraft.loaded=false;
    reviewDraft.pending=null;
  }
  const newHelper=["heightOverride","tagEditing","candidateInspection","candidateTagging","candidateUpgrade"]
    .some(key=>reply[key]!==snapshot?.[key]);
  const previousTags=displayedRows().map(row=>[row,JSON.stringify(savedTags(row))]);
  snapshot=reply;
  if(!artChecked && reply.localArtwork) refreshLocalArt();
  if(reply.reviewRecovery) loadReviewDraft();
  inQueue=new Map(reply.jobs.filter(item=>!item.retry).map(item=>[item.id,item]));
  // Only saved-choice cards follow queue membership. Keep independent edits
  // and other Videos cards mounted across polling and concurrent submissions.
  if(!submitting){
    const admitted=admittedChoices(reply);
    const stale=rows.filter(row=>row.recovery && admitted.has(row.recovery.id));
    if(stale.length){
      removeAcceptedRows(stale,stale.map((row,index)=>({index})));
      if(reviewDraft.active) checkpointReviewDraft();
    }
    for(const row of rows) if(row.savedReviewChoices?.some(s=>admitted.has(s.recovery.id))){
      row.savedReviewChoices=row.savedReviewChoices.filter(s=>!admitted.has(s.recovery.id));
      showSavedReviewChoices(row);
    }
    for(const [key,choices] of liveSavedChoices)
      liveSavedChoices.set(key,choices.filter(s=>!admitted.has(s.recovery.id)));
  }
  if(highlighted && !reply.jobs.some(item=>item.ticket===highlighted && !item.retry)) highlighted=null;
  observeTransfers(reply);
  // A background tab can miss its watch signal. A queue match only identifies
  // a candidate. The helper must confirm the attempt and this exact page.
  if(samePage(pageToken) && autoClose()){
    const matches=job=>job.id===singleId;
    const active=reply.jobs.find(matches);
    const item=active||reply.completed.find(item=>matches(item) && !item.unverifiedReason);
    if(item && !item.retry) watch(item.ticket,!active);
  }
  $("nameLimit").options[0].textContent=location.maxBytes?"Filesystem max ("+location.maxBytes+" bytes)":"Filesystem maximum";
  $("location").dataset.tone=location.error?"error":"";
  $("location").textContent=location.error || location.source+" · "+location.path;
  $("checkDestination").hidden=!location.error;
  syncSettings(reply.settings);
  if(!dirty.size && !writing && $("saved").textContent!=="Saved") saveStatus("Saved","success");
  reconsider();
  if(newHelper || thumbnailsChanged) draw();
  else for(const row of rows){
    // A poll can see a queued video before its receipt. Keep unrelated editors mounted.
    const card=row.card;
    if(matchHistory(row)){
      const focused=shadow.activeElement;
      const next=videoCard(row);
      card.replaceWith(next);
      if(card.contains(focused)) restoreVideoFocus(focused,next);
    }
  }
  if(previousTags.some(([row,old])=>old!==JSON.stringify(savedTags(row)))) updateReviewTags();
  else if(changedLimit) updatePreviews();
  $("online").textContent=reply.settings.rights?"Connected":"Connected · Permission needed";
  $("online").title="Helper "+(reply.helperVersion||"connected")+(reply.helperBuild?" · Dev "+reply.helperBuild:"");
  panelState();
  renderQueue();
  selection();
  if(!comparisonKey && reply.indexProgress?.length) showCoverage(reply.indexProgress,null,false);
  autoReview();
}
$("pendingPage").onchange=renderQueue;
let statusPending=false;
// The queue can recover a public group source when its turn comes. Keep the
// confirmed HLS choice live locally, without repeating the provider requests.
function recoverableGroup(info){
  return autoStarted && mode!=="saved" && snapshot?.discovery && !info.multiple &&
    !!info.sourcePage?.startsWith("https://");
}
let nextReviewPoll=0,reviewOffset=0;
function reviewPollDue(){
  return snapshot?.retainGroupReviews && snapshot.reviewSeconds>0 && !panel.hidden &&
    current===location.href && $("rights").checked && performance.now()>=nextReviewPoll &&
    (resumeDialog?.recoveryEntries.some(entry=>entry.row?.best?.choice) ||
     rows.some(row=>!row.queued && !row.error && recoverableGroup(row.info) && chosenFile(row)?.choice));
}
function groupReviewChoices(){
  if(!reviewPollDue()) return;
  nextReviewPoll=performance.now()+snapshot.reviewSeconds*1000/2;
  const choices=new Set();
  for(const {row} of resumeDialog?.recoveryEntries||[]){
    if(row?.best?.choice && row.best.rendition) choices.add(row.best.choice);
  }
  for(const row of rows){
    if(row.queued || row.error || !recoverableGroup(row.info)) continue;
    const file=chosenFile(row);
    if(file?.choice && file.rendition) choices.add(file.choice);
  }
  if(!choices.size) return;
  const limit=reviewLimit(),list=[...choices];
  // Recovery can span several original batches. Rotate through all of them
  // before the oldest confirmed choice expires.
  if(reviewOffset>=list.length) reviewOffset=0;
  const group=list.slice(reviewOffset,reviewOffset+limit);
  reviewOffset+=group.length;
  if(reviewOffset<list.length) nextReviewPoll=0;
  else reviewOffset=0;
  return group;
}
async function status() {
  if(suspended) return;
  if(polling){
    statusPending=true;
    ++sequence;
    return polling;
  }
  // Joiners need the read after their invalidation, even when idle polling
  // stops. Never release them after the earlier, superseded response.
  polling=readStatus();
  return polling;
  async function readStatus(){
    try{
      do{
        statusPending=false;
        const seq=++sequence,previous=snapshot;
        try{
          const reply=await send({op:"status",candidateProtocol:1,reviewing:reviewActive(),
            seenVersion:previous?.seenVersion,reviewChoices:groupReviewChoices()});
          if(seq!==sequence || suspended) continue;
          if(reply.seen===null && previous?.seenVersion && reply.seenVersion===previous.seenVersion){
            reply.seen=previous.seen;
            reply.qualityHistory=previous.qualityHistory;
          }
          jobs(reply);
        }catch(err){
          if(seq!==sequence || suspended) continue;
          online=false;
          $("online").title=err.message;
          $("online").textContent="Offline";
          $("location").dataset.tone="unavailable";
          $("location").textContent="Destination unavailable";
          panelState();
          selection();
        }finally{
          // A concurrent command may still be in flight when this poll loses.
          if(seq!==sequence && previous===snapshot) statusPending=true;
        }
      }while(statusPending && !suspended);
    }finally{polling=false;}
  }
}
function reviewActive(){
  return !!(busy || scanning || submitting || reviewTagBusy || hlsRequest || upgradeBatch ||
    (reviewDraft.active && rows.some(row=>!row.queued)) || shadow.querySelector("dialog[open]"));
}
function minimizeShared(){
  // A modal lives outside the section. Keep its review lease until it closes.
  const dialog=shadow.querySelector("dialog[open]");
  if(!dialog) return minimize();
  dialog.addEventListener("close",()=>{
    if(!panel.hidden && preference()?.open===false) minimizeShared();
  },{once:true});
}
function requestStatus(){
  if(!document.hidden || reviewActive()) return status();
}
function startPolling(){
  clearInterval(timer);
  status();
  let artworkTicks=0;
  timer=setInterval(()=>{
    if(page==="settings" && !document.hidden && ++artworkTicks%5===0 && $("artChoices").checkVisibility())
      refreshLocalArt();
    // An idle poll would start a new Python process after every idle exit.
    if(!polling && (!online || !snapshot?.onDemand || snapshot.jobs.length || reviewActive() || snapshot.sessionRetry || reviewPollDue()))
      requestStatus();
  },1000);
}
function show(){
  if(!panel.hidden) return;
  panel.hidden=false;
  artChecked=false;
  stopBadge();
  online=false;
  panelState();selection();
  $("toggle").hidden=true;
  inspectSingle();
  startPolling();
  previewPoster();
}
let firstView=true,newVisit=false,suspended=false,dismissed="",hostVisit="";
function bindDisclosure(trigger,navigateButtons=false){
  const popup=trigger.popoverTargetElement;
  popup.onbeforetoggle=e=>{
    const open=e.newState==="open";
    if(trigger.hasAttribute("aria-expanded")) trigger.setAttribute("aria-expanded",String(open));
    if(!open) return;
    const rect=trigger.getBoundingClientRect(),style=popup.style;
    style.right=Math.max(4,Math.min(innerWidth-rect.right,innerWidth-314))+"px";
    const top=Math.min(rect.bottom+3,innerHeight*.54);
    style.top=top+"px";
    if(popup.id==="reviewActions") style.maxHeight=Math.min(innerHeight*.6,innerHeight-top-8)+"px";
  };
  if(!navigateButtons) return;
  popup.addEventListener("click",e=>{
    if(!e.isTrusted || !e.target.closest("button:enabled")) return;
    popup.hidePopover();
    trigger.focus({preventScroll:true});
  },true);
  function navigate(e){
    if(!e.isTrusted) return;
    if(e.key==="Escape" && popup.matches(":popover-open")){
      e.preventDefault();
      popup.hidePopover();
      trigger.focus({preventScroll:true});
      return;
    }
    if(!["ArrowDown","ArrowUp","Home","End"].includes(e.key)) return;
    e.preventDefault();
    if(!popup.matches(":popover-open")) popup.showPopover();
    const buttons=[...popup.querySelectorAll("button:enabled")].filter(b=>!b.closest("[hidden]"));
    const index=buttons.indexOf(shadow.activeElement);
    const next=e.key==="Home"?0:e.key==="End"?-1:e.key==="ArrowDown"?(index+1)%buttons.length:index<=0?-1:index-1;
    buttons.at(next)?.focus();
  }
  trigger.onkeydown=popup.onkeydown=navigate;
}
for(const id of ["dismiss","positionMenu"]) bindDisclosure($(id));
for(const id of ["reviewFilterButton","reviewActionButton"]) bindDisclosure($(id),true);
function statusPopovers(){
  return [$("statusButton"),$("listButton")].map(button=>[button,button.popoverTargetElement]);
}
function positionStatusPopover(trigger,popup){
  const row=$("statusBar").getBoundingClientRect(), anchor=trigger.getBoundingClientRect();
  popup.style.right=Math.max(4,innerWidth-(popup.id==="queueMaintenance"?anchor.right:row.right))+"px";
  popup.style.bottom=Math.max(4,innerHeight-row.top+4)+"px";
  popup.style.maxHeight=Math.max(0,Math.min(row.top-8, panel.clientHeight*.65))+"px";
}
function closeStatusPopovers(){
  for(const [,popup] of statusPopovers()) popup.hidePopover();
}
for(const [trigger,popup] of statusPopovers()){
  popup.onbeforetoggle=event=>{
    const open=event.newState==="open";
    trigger.setAttribute("aria-expanded",String(open));
    if(open) positionStatusPopover(trigger,popup);
  };
  for(const element of [trigger,popup]) element.addEventListener("keydown",event=>{
    if(event.key!=="Escape" || !popup.matches(":popover-open")) return;
    event.preventDefault();
    popup.hidePopover();
    trigger.focus({preventScroll:true});
  });
}
function stickyControls(enabled){
  const blocked=hostDismissed();
  $("sticky").checked=enabled;
  settingsSummaries();
  $("dismissDomain").hidden=!enabled && !blocked;
  $("dismissDomain").textContent=(blocked?"Allow auto-open on ":"Hide on ")+panelHost;
  $("panelHelp").textContent=blocked?"Open for this visit only. Auto-open stays off for this site.":
    "Close removes the launcher and stops scanning here. Reopen from Tampermonkey → Open TubePocket.";
  $("dismissDomain").title=blocked?"Allow sticky mode on this hostname again":
    "Hide across tabs and reloads. Reopen from Tampermonkey to restore.";
  $("close").title=enabled && !blocked?"Minimize across windows":"Minimize";
  $("close").textContent=enabled && !blocked?"Minimize to launcher in all windows":"Minimize to launcher";
}
click($("exitSettings"),()=>{
  $("dismissActions").hidePopover();
  revealSetting("closePolicy");
});
function sharePanel(enabling=false){
  // Older tabs expect a section. Flip change so a second Minimize still
  // reaches tabs opened since the first one, even if storage deduplicates writes.
  if(!closedEverywhere() && $("sticky").checked && (enabling || !hostDismissed()))
    GM_setValue("stickyPanel",{open:!panel.hidden,section:"videos",change:!preference()?.change});
}
click($("toggle"),()=>{show();sharePanel();});
function minimize(){
  stopUpgrades();
  if(snapshot?.reviewRecovery) checkpointReviewDraft(true).catch(()=>{});
  clearTimeout(comparisonTimer);
  comparisonKey=null;
  ++comparisonRun;
  $("positionMenuActions").hidePopover();
  $("reviewFilters").hidePopover();
  $("reviewActions").hidePopover();
  closeStatusPopovers();
  menu.hidePopover();
  monitorPlayback(false);
  $("dismissActions").hidePopover();
  panel.hidden=true;$("toggle").hidden=false;clearInterval(timer);placePanel();
  refreshBadge();
  scanning?.abort();
}
click($("close"),async()=>{
  minimize();
  sharePanel();
  if(dirty.size) await flush();
});
function suspendPanel(){
  downloadRequest=upgradeRequest=null;
  stopUpgrades();
  stoppedReview=null;
  shadow.querySelector(".upgradeDialog[open]")?.close();
  suspended=true;
  playlistIntent="";
  rejectedReview=null;
  manualLinks();
  pageTransfers.clear();
  stopDebug();
  clearOrigin();
  resetDiscovery();
  setSources([]);
  ++inspection;
  clearTimeout(scanTimer);scanTimer=null;
  resetTab();registerTab(null);stopBadge();minimize();box.remove();
}
click($("dismissEverywhere"),async()=>{
  GM_setValue(closedKey,true);
  await activate();
  if(dirty.size) await flush();
});
click($("dismissHere"),async()=>{
  hostVisit="";
  dismissed=location.pathname;
  manual=false;
  suspendPanel();
  if(dirty.size) await flush();
});
click($("dismissDomain"),async()=>{
  if(!$("sticky").checked && !hostVisit) return;
  $("dismissActions").hidePopover();
  // Apply the action shown, even if a second tab made the same choice.
  GM_setValue(hostKey,!hostVisit);
  await activate();
  if(dirty.size) await flush();
});
$("sticky").onchange=e=>{
  if(!e.isTrusted) return;
  manual=true;
  stickyControls($("sticky").checked);
  if($("sticky").checked) sharePanel(true);
  else GM_setValue("stickyPanel",null);
};
function bulkReady(row){
  const file=chosenFile(row);
  return !row.conflict && !row.folderDuplicate && (row.saved==null || row.upgrade) && selectable(row) && meetsMinimum(file) && !goneFile(file);
}
$("all").onchange=()=>{
  if($("all").disabled || streamPicked()) return;
  if(mode==="page") chooseDirect();
  for(const row of visibleBulkRows()) row.checked=$("all").checked;
  draw();
  logDirect();
};

const tabSupport=typeof GM_getTabs==="function" && typeof GM_saveTab==="function";
const canSignal=typeof GM_addValueChangeListener==="function" && typeof GM_setValue==="function";
const tabViewRequests=new Map();
const VIEW_SIGNAL_MS=900;
let lastTab,pageToken,watchTimer,watchTicket,awaitingSave=false,closing=false;
function newPageToken(){
  return Array.from(crypto.getRandomValues(new Uint8Array(16)),n=>n.toString(16).padStart(2,"0")).join("");
}
function stopWatching(){
  clearTimeout(watchTimer);
  watchTicket=null;
  awaitingSave=false;
}
function resetTab(){
  const attempt=debugSession?.links.get(watchTicket);
  if(attempt) recordDebug(debugSession,"tab_close",{tabLink:"changed",attempt});
  stopWatching();
  pageToken=null;
  closing=false;
}
function autoClose(){
  return canSignal && GM_getValue("closeSaved",false)===true;
}
function tabFor(id){
  // An independent file link must never receive the stream's tab token.
  return id===singleId?pageToken:undefined;
}
function samePage(token){
  return !!token && token===pageToken && !closing && location.href===current && !!singleId;
}
function closePage(token,report){
  if(!samePage(token)) return;
  closing=true;
  setTimeout(()=>{
    if(token!==pageToken) return;
    closing=false;
    report?.("stayed_open");
    note("Tab stayed open. Check Tampermonkey’s window.close permission or close it manually.");
  },750);
  try{window.close();}catch{ /* The delayed notice also covers a rejected request. */ }
}
function watch(ticket,completed=false){
  if(watchTicket===ticket && !(completed && awaitingSave) || !/^[a-f0-9]{16}$/.test(ticket)) return;
  clearTimeout(watchTimer);
  watchTicket=ticket;
  watchSave(pageToken,ticket);
}
async function watchSave(token,ticket,failures=0){
  const valid=()=>samePage(token) && autoClose() && watchTicket===ticket;
  if(!valid()) return;
  const session=debugSession,attempt=session?.links.get(ticket);
  function report(tabLink){
    if(attempt){
      recordDebug(session,"tab_close",{tabLink,attempt});
      session.links.delete(ticket);
    }
  }
  awaitingSave=false;
  let result;
  try{
    result=await send({op:"tabState",id:singleId,tab:token,ticket});
  }catch(error){
    if(!valid()) return;
    if(error.offline && failures<3)
      watchTimer=setTimeout(()=>watchSave(token,ticket,failures+1),Math.random()*1000*2**failures);
    else{
      report("check_failed");
      note("Could not verify this save. Tab left open.");
    }
    return;
  }
  if(!valid()) return;
  if(result.state==="saved"){
    // A second player can appear before the debounced page scan runs.
    if(hlsSources.length) await inspectSingle();
    if(!valid()) return;
    if(attempt){
      report("requested");
      await debugWrites;
    }
    if(valid()) closePage(token,report);
  }else if(result.state==="active" || result.state==="waiting"){
    awaitingSave=true;
    watchTimer=setTimeout(()=>watchSave(token,ticket),result.state==="waiting"?15000:3000);
  }else report("no_receipt");
}
async function handleSignal(msg){
  const token=pageToken;
  if(!samePage(token) || !Number.isFinite(msg?.time) || Math.abs(Date.now()-msg.time)>30000) return;
  const request=msg.targets?.[token];
  if(!request) return;
  if(msg.action==="view"){
    if(privateWindow() || Math.abs(Date.now()-msg.time)>=VIEW_SIGNAL_MS || !/^[a-f0-9]{32}$/.test(request) ||
      !videoAddress(location.href)) return;
    window.focus();
    revealVideo();
    GM_setValue("tabViewResult",{token,request});
    return;
  }
  if(msg.action==="watch" && autoClose()) watch(request);
  if(msg.action!=="cleanup" || !["saved","low"].includes(request)) return;
  const state=await send({op:"tabState",id:singleId});
  if(!samePage(token) || state.queued!==false) return;
  // Recheck at the receiving page. A better stream might have appeared since review.
  if(request==="saved" && state.saved===true) closePage(token);
  if(request==="low"){
    const fresh=inspectPage(document,current).videos;
    if(fresh.length!==1 || reviewedHeight()>=state.minimum ||
        rows.some(row=>row.info.id===singleId && (row.override || knownHeight(row)>=state.minimum))) return;
    if(below(fresh[0],state.minimum)) closePage(token);
  }
}
function requestTabView(token){
  const request=newPageToken();
  return new Promise(resolve=>{
    const finish=accepted=>{
      clearTimeout(timer);
      tabViewRequests.delete(request);
      resolve(accepted);
    };
    const timer=setTimeout(()=>finish(false),VIEW_SIGNAL_MS);
    tabViewRequests.set(request,{token,finish});
    signalTabs("view",{[token]:request});
  });
}
function signalTabs(action,targets){
  if(!canSignal || !targets || !Object.keys(targets).length) return;
  const msg={action,targets,time:Date.now()};
  // Signals carry opaque page and attempt references only. Never replay stored messages.
  if(Object.keys(targets).some(k=>k!==pageToken)) GM_setValue("tabSignal",msg);
  handleSignal(msg).catch(()=>note("Could not check this tab. Left open."));
}
function notifyAccepted(reply){
  if(autoClose()) signalTabs("watch",reply.watch);
}
if(canSignal){
  GM_addValueChangeListener("queueChanged",(_key,_before,_value,remote)=>{
    if(!remote) return;
    if(panel.hidden) refreshBadge();
    else requestStatus();
  });
  GM_addValueChangeListener("tabSignal",(_key,_before,msg,remote)=>{
    if(remote) handleSignal(msg).catch(()=>{});
  });
  GM_addValueChangeListener("tabViewResult",(_key,_before,result,remote)=>{
    if(!remote) return;
    const pending=tabViewRequests.get(result?.request);
    if(pending?.token===result?.token) pending?.finish(true);
  });
  GM_addValueChangeListener("artwork",(_key,_before,name,remote)=>{
    if(remote){applyArt(name);refreshLocalArt();}
  });
  GM_addValueChangeListener("closeSaved",(_key,_before,enabled,remote)=>{
    if(remote) $("closeSaved").checked=enabled===true;
    if(remote && !enabled) unlinkTab();
  });
}
function unlinkTab(){
  resetTab();
  lastTab=undefined;
  inspectSingle();
}
$("closeSaved").disabled=!canSignal;
$("closeSaved").checked=autoClose();
$("closeSaved").onchange=evt=>{
  if(!evt.isTrusted || !canSignal) return;
  if(!$("closeSaved").checked) unlinkTab();
  GM_setValue("closeSaved",$("closeSaved").checked);
};
function knownHeight(row){
  return Math.max(row.best?.height||0,row.playerMax||0,...row.input?.heights||[],...row.info.heights||[]);
}
function below(row,min){
  return !row.best?.partial && row.best?.height>0 && knownHeight(row)<min;
}
function cleanupList(){
  const targets={};
  let unavailable=0;
  for(const row of rows){
    if(row.queued || row.error || row.cleanupSent || (row.checked && row.override)) continue;
    const low=$("minimum").checkValidity() && below(row,$("minimum").valueAsNumber);
    const reason=row.saved!=null && !row.checked?"saved":low?"low":null;
    if(!reason) continue;
    if(!row.sources?.length){unavailable++;continue;}
    for(const {token} of row.sources) targets[token]=reason;
  }
  return {targets,unavailable};
}
function showCleanup(){
  $("cleanup").hidden=mode==="page" || busy || !canSignal;
  if($("cleanup").hidden) return;
  const {targets,unavailable}=cleanupList();
  const count=Object.keys(targets).length;
  $("cleanup").hidden=!count && !unavailable;
  $("prune").textContent="Close ineligible ("+count+")";
  $("prune").disabled=!online || !count;
  $("unreachable").textContent=unavailable?unavailable+" skipped videos have no linked tab.":"Already saved or below minimum";
}
click($("prune"),async()=>{
  if(mode==="page" || busy || !online) return;
  await flush();
  await command({op:"status"});
  const {targets}=cleanupList();
  const entries=Object.values(targets);
  const saved=entries.filter(reason=>reason==="saved").length;
  if(!entries.length) return;
  const here=targets[pageToken]?" This includes the current tab.":"";
  if(!confirm("Close "+entries.length+" matching loaded tabs? "+saved+" already saved, "+(entries.length-saved)+
      " below minimum. Matching tabs can be in different windows."+here+" Firefox controls the last tab.")) return;
  signalTabs("cleanup",targets);
  for(const row of rows) if(row.sources?.some(s=>targets[s.token])) row.cleanupSent=true;
  showCleanup();
  note("Requested closure of "+entries.length+" linked tabs. Unloaded or changed tabs stay open.");
});
applyArt(typeof GM_getValue==="function"?GM_getValue("artwork",defaultArt):defaultArt);

function registerTab(fresh,streamOnly=false,input){
  if(!tabSupport || privateWindow()) return;
  const token=tabFor(fresh?.info?.id);
  const page=safeRecoveryPage(location.href);
  if(!location.href || playlistPage(location)){GM_saveTab({});return;}
  // Per-tab data dies with the document. Never put source evidence in GM_setValue.
  const evidence=autoEnabled() && $("rights").checked && input && (input.streams.length || input.publicPage)?input:undefined;
  const signature=JSON.stringify([fresh,token,streamOnly,evidence,page]);
  if(signature===lastTab) return;
  lastTab=signature;
  if(evidence) evidence.capturedAt=Date.now();
  if(streamOnly) GM_saveTab({streamOnly:true,page,token:pageToken,...(evidence?{evidence}:{})});
  else if(Array.isArray(fresh)) GM_saveTab({directVideos:fresh,page});
  else GM_saveTab(fresh?{tubePocket:{...fresh,token,page},evidence}:{});
}
let inspection=0,singleId="",playback=[],pageStart=0,playbackMaster="",observer;
let discoveryPlayer,attemptWindow,stopAttempt,playbackStatus="",discoveryController,resourcePlayer;
let discoveryRefused=false;
const listReads=new Map(),recent=new Map();
function resetDiscovery(){
  monitorPlayback(false);
  discoveryPlayer=null;
  resourcePlayer=null;
  discoveryRefused=false;
  attemptWindow=null;
  playbackStatus=playbackMaster="";
  playback=[];
  recent.clear();
  listReads.clear();
}
function mayDiscover(){
  return !discoveryRefused && visibleVideos() && autoEnabled() && !busy && !autoStarted && !autoChecked &&
    !directTouched && submitted!==current;
}
function monitorPlayback(local){
  if(!local || !mayDiscover()){
    discoveryController?.abort();
    discoveryController=null;
    stopAttempt?.();
    observer?.disconnect();
    observer=null;
    return;
  }
  if(!discoveryController){
    discoveryController=new AbortController();
    refreshSoon();
  }
  if(!discoveryPlayer){
    stopAttempt?.();
    observer?.disconnect();
    observer=null;
    return;
  }
  if(!observer && typeof PerformanceObserver==="function"){
    const active=observer=new PerformanceObserver(list=>{
      if(active!==observer || current!==location.href) return;
      let changed=false;
      for(const entry of list.getEntries()){
        if(!timedMedia(entry) || recent.get(entry.name)?.startTime===entry.startTime) continue;
        recent.set(entry.name,entry);
        if(recent.size>16) recent.delete(recent.keys().next().value);
        changed=true;
      }
      if(changed) refreshSoon();
    });
    observer.observe({type:"resource",buffered:true});
  }
}
function timedMedia({name,initiatorType,startTime}){
  return startTime>=pageStart && ["fetch","xmlhttprequest","video","other"].includes(initiatorType) &&
    name.length<=8192 && /^https:\/\/[^?#]+\.(?:m3u8|mp4|m4v|webm)(?:[?#]|$)/i.test(name);
}
function playbackStreams(){
  const matches=new Map();
  const entries=performance.getEntriesByType?.("resource")||[];
  for(const entry of [...entries.slice(-1000),...recent.values()]){
    if(!timedMedia(entry)) continue;
    const old=matches.get(entry.name);
    if(!old || old.startTime<=entry.startTime) matches.set(entry.name,entry);
  }
  return [...matches.values()].slice(-16);
}
function attributedRequest(video,requests){
  // Resource timing has no player ID. A blank player owns none of the
  // page's previous fetches. Keep unexplained alternatives manual.
  if(attemptWindow?.video===video){
    const {start,end}=attemptWindow;
    requests=requests.filter(entry=>entry.startTime>=start && entry.startTime<=end);
  }else if(!video.currentSrc || (video.paused && !video.videoHeight)) return;
  const media=requests.filter(entry=>entry.initiatorType==="video");
  const candidates=media.length?media:requests;
  if(candidates.length===1) return candidates[0].name;
}
function tryPlayback(video){
  if(attemptWindow || !video?.isConnected || !video.paused || video.ended || video.srcObject ||
     !mayDiscover() || !video.checkVisibility({opacityProperty:true,visibilityProperty:true})) return;
  const rect=video.getBoundingClientRect();
  if(rect.bottom<=0 || rect.right<=0 || rect.top>=innerHeight || rect.left>=innerWidth ||
     (!video.controls && (rect.width<320 || rect.height<180))) return;
  attemptWindow={video,start:performance.now(),end:Infinity};
  const muted=video.muted,position=video.currentTime;
  const listeners=new AbortController();
  const options={capture:true,signal:listeners.signal};
  function finish(message="",user=false){
    if(stopAttempt!==finish) return;
    attemptWindow.end=performance.now();
    stopAttempt=null;
    clearTimeout(timer);
    listeners.abort();
    if(!user){
      video.pause();
      if(video.currentTime!==position && Number.isFinite(position)){
        try{video.currentTime=position;}catch{ /* The player may have detached its source. */ }
      }
      video.muted=muted;
    }
    playbackStatus=message;
    if(message && current===location.href && visibleVideos()) note(message,"videos");
  }
  stopAttempt=finish;
  const timer=setTimeout(()=>finish("Playback timed out without a usable source."),4000);
  const takeOver=()=>finish("Playback is under your control.",true);
  video.addEventListener("pointerdown",event=>{if(event.isTrusted) takeOver();},options);
  document.addEventListener("keydown",event=>{
    if(event.isTrusted && (event.target===video || [" ","k","MediaPlayPause"].includes(event.key))) takeOver();
  },options);
  const volume=video.volume;
  video.addEventListener("volumechange",()=>{if(!video.muted || video.volume!==volume) takeOver();},options);
  video.muted=true;
  async function start(){
    try{
      await video.play();
      if(stopAttempt===finish) refreshSoon();
    }catch(error){
      finish(error.name==="NotAllowedError"?"Firefox blocked automatic playback.":
        "Playback failed before a usable source appeared.");
    }
  }
  start();
}
click($("redetect"),()=>{
  if(busy || mode!=="page" || mergedReview || autoStarted) return;
  submitted="";
  const link=videoPageURL(current);
  if(!discoveryRefused && publicVideoPage(link)){
    listReads.delete(link.href);
    if(pageInput?.unified && hlsError && !directTouched && !hlsRequest) autoChecked=false;
  }
  return inspectSingle(true);
});
async function identify(videos,sources,href){
  const page=await pageId(href);
  const fields=await sourceFields(href);
  if(videos.length>1 || sources.some(s=>s.scope==="source")) fields.multiple=true;
  for(const item of [...videos,...sources]) Object.assign(item.info,fields);
  await Promise.all(videos.map(async row=>{
    row.info.id=videos.length>1?await pageId(href,row.best.url):page;
    if(row.versions || row.alias){
      const files=new Set([row.best.url,...row.alternates.map(file=>file.url)]);
      if(row.alias) files.add(row.alias);
      row.previousIds=await Promise.all([...files].map(url=>pageId(href,url)));
    }
  }));
  const stream=sources.some(s=>s.scope==="stream")?await pageId(href,"hls"):null;
  await Promise.all(sources.map(async source=>{
    const exact=await pageId(href,"hls\n"+source.url);
    if(source.scope==="source") source.info.id=exact;
    else if(source.observed){
      source.masterId=stream;
      source.previousId=exact;
      source.info.id=source.url===playbackMaster?stream:exact;
    }else{
      source.info.id=source.scope==="page"?page:stream;
      source.previousId=exact;
    }
  }));
}
async function inspectSingle(force=false,includePlayback=false){
  if(suspended) return;
  if(current!==location.href){
    if(current && snapshot?.reviewRecovery && !busy) leaveReviewDraft();
    pageTransfers.clear();
    manualLinks();
    stopDebug();
    clearOrigin();
    autoChecked=directTouched=manualStream=fixedRendition=false;pageInput=null;reviewKey="";
    debugSnapshot={};debugCounts={};
    scanning?.abort();
    if(busy) return;
    setSources([]);
    resetDiscovery();
    if(current){
      pageStart=performance.now();
      if(new URL(current).pathname!==location.pathname) newVisit=true;
    }
    resetTab();pageToken=newPageToken();lastTab=undefined;
    current=location.href;
    rejectedReview=null;
    resetReviewTags();
    mode="page";autoStarted=false;submitted="";singleId="";
    rows=[];draw();registerTab(null);
  }
  if(mode==="page" && (mergedReview || stoppedReview || busy && autoStarted)) return;
  if(newVisit && !document.hidden){
    newVisit=false;
    if($("sticky").checked && !hostDismissed()){
      if(page!=="videos") switchPanel("videos");
      if(panel.hidden) return show();
    }
  }
  const seq=++inspection,href=current,session=debugSession;
  const signal=discoveryController?.signal;
  let videos,player,facts,decoded,sources,activePlayers,playerNumber,directFiles,primaryPlayer,input;
  try{
    const provisional=!snapshot?.discovery || !autoEnabled();
    const evidence=await discoverPage(document,href,(listed,owner)=>{
      if(resourcePlayer && resourcePlayer!==owner){
        playback=[];
        recent.clear();
        pageStart=performance.now();
      }
      resourcePlayer=owner;
      if((force && (includePlayback || !listed || playback.length || (hlsError && !hlsReady))) ||
         (owner && mayDiscover())) playback=playbackStreams();
      return playback;
    },signal,listReads);
    ({videos,player,facts,decoded,sources,primary:primaryPlayer,activePlayers,playerNumber,directFiles}=evidence);
    input=candidates(evidence);
    if(input && provisional && publicVideoPage(videoPageURL(href)) && safeRecoveryPage(href)) input.awaitingDiscovery=true;
    if(!sources.some(source=>source.observed) && !videos.some(row=>row.best?.via==="Playback")) playback=[];
    if(!evidence.identified) await identify(videos,sources,href);
    if(input && autoEnabled() && videos.length<=1 && !inputInfo(input)?.multiple &&
        (input.publicPage || location.protocol==="https:" && sources.every(s=>s.scope==="page" && !s.ambiguous))){
      input.unified=true;
      if(!input.row){
        input.row={info:input.streams[0].info,alternates:[]};
        videos=[input.row];
      }
    }
  }catch(error){
    if(error.name==="AbortError" || href!==location.href) return;
    if(seq===inspection && !stoppedReview){
      discoveryRefused=[401,403,407,429,451].includes(error.status);
      monitorPlayback(false);
      resetTab();singleId="";registerTab(null);setSources([]);
      if(mode==="page"){
        $("player").textContent=$("report").textContent="";
        rows=[];draw();
        note(error.status?"Source list returned HTTP "+error.status+".":error.message,"videos");
      }
    }
    return;
  }
  if(seq!==inspection || href!==location.href) return;
  if(discoveryPlayer!==primaryPlayer) stopAttempt?.();
  discoveryPlayer=directFiles || sources.some(source=>!source.ambiguous)?null:primaryPlayer;
  if(!discoveryPlayer) playbackStatus="";
  const best=Math.max(0,...videos.map(row=>row.best?.height||0));
  debugSnapshot={decoded:decoded||null,direct:best||null,sources:sources.length,playback:sources.some(s=>s.observed)};
  debugCounts={directRows:videos.filter(v=>v.best).length,directFiles,
    players:Math.min(250,playerNumber),activePlayers:Math.min(250,activePlayers),
    playbackSources:sources.filter(s=>s.observed).length};
  const streams=["HLS","DASH"].filter(type=>facts.has(type)).join(", ");
  const labels=[
    decoded && "Player · "+decoded+"p decoded.",
    decoded>best && (best?"Highest direct file · "+best+"p.":"No matching direct file found."),
    streams && streams+" listed.",
    player.size && "Playback options · "+[...player].sort((a,b)=>b-a).join("p, ")+"p."
  ].filter(Boolean).join(" ");
  const report=[...facts].join("\n")||"No supported source information found.";
  const changed=$("player").textContent!==labels || $("report").textContent!==report;
  if(changed){
    $("report").textContent=report;
    $("player").textContent=labels;
  }
  const foundPlayback=force && sources.some(source=>!source.observed) &&
    sources.some(source=>source.observed && !hlsSources.some(old=>old.url===source.url));
  const playbackNote=foundPlayback?"New stream found. Choose Playback in the HLS menu.":"";
  const previous=hlsSources;
  const changedSources=setSources(sources);
  if(!sources.some(s=>s.scope==="stream" && s.observed && s.url===playbackMaster)) playbackMaster="";
  const primary=sources.find(source=>source.scope!=="source" && (!source.observed || source.url===playbackMaster));
  const id=sources.length?primary?.info.id:videos.length===1?videos[0].info.id:"";
  // A refreshed signature invalidates review of that URL, but a download
  // already in flight still belongs to this page. A different player does not.
  const paths=list=>JSON.stringify(list.filter(s=>s.scope!=="source").map(s=>s.url.split("?")[0]).sort());
  const replaced=changedSources && paths(previous)!==paths(sources);
  if(pageToken && (!id || (singleId && (singleId!==id || replaced)))){
    resetTab();
    lastTab=undefined;
  }
  singleId=id||"";
  if(singleId && !pageToken) pageToken=newPageToken();
  if(tabFor(videos[0]?.info.id)) videos[0].playerMax=Math.max(videos[0].playerMax||0,reviewedHeight());
  const key=JSON.stringify([input?.files,input?.streams.map(s=>[s.url,s.height,s.scope,s.info.language])]);
  if(key!==reviewKey && !manualStream && !directTouched && !inQueue.has(singleId)){
    if(reviewKey && !hlsError) autoChecked=false;
    if(hlsRequest) clearHls();
  }
  const unchanged=key===reviewKey;
  reviewKey=key;
  pageInput=input;
  registerTab(videos.length===1?videos[0]:videos.length?videos:null,!videos.length && sources.length>0,input);
  if(mode!=="page" || mergedReview || stoppedReview || busy || submitted===current) return;
  $("scan").hidden=!!videos.length || !autoStarted;
  pageControls();
  if(!force && signal && !signal.aborted && discoveryPlayer) tryPlayback(discoveryPlayer);
  if(!videos.length){
    if(rows.length && !autoStarted){rows=[];draw();}
    if(force) recordDebug(session,"redetect");
    // Passive rescans must not erase a replacement or submit notice.
    if(!force && unchanged && hlsReady && !hlsRequest) return;
    if(!autoStarted && !panel.hidden){
      if(force || !members(document,href)) note(playbackStatus || playbackNote || (force && !changed?"No change. ":"")+
        (sources.length && autoEnabled()?"Review the stream below.":"No direct video found. "+
        (sources.length?"Use the HLS controls below.":"No supported HLS address found.")),"videos");
      if(!force) autoReview();
    }
    return;
  }
  const prior=new Map(rows.map(row=>[row.info.id,row]));
  const next=videos.filter(row=>!reviewDismissed(row)).map(fresh=>{
    const old=prior.get(fresh.info.id);
    const reviewed=unchanged && autoChecked && old && input?.row===fresh;
    if(reviewed && old.input && input.unified) return {...old,info:{...fresh.info,heights:old.info.heights}};
    if(old?.quality && old.input && input?.unified) return {...old,input:{...input,heights:old.input.heights}};
    return {...old,...fresh,...(reviewed?{best:old.best,alternates:old.alternates}:{error:fresh.error||"",sourceUnavailable:fresh.sourceUnavailable}),
      previousIds:fresh.previousIds,sourceTab:tabFor(fresh.info.id),
      checked:old?.checked??(!input || input.row===fresh || !autoEnabled())};
  });
  const signature=row=>JSON.stringify([row.info,row.best,row.alternates,row.previousIds,row.sourceTab,row.sourceUnavailable]);
  if(next.length===rows.length && next.every((row,i)=>signature(row)===signature(rows[i]))){
    if(force) recordDebug(session,"redetect");
    if(force) note(changedSources && sources.length?playbackNote || "Found an HLS stream. Check it below.":
      (changed?"Updated detection details.":"No change in detected sources.")+
      (!sources.length?" No HLS address found.":""),"videos");
    return;
  }
  rows=next;draw();
  if(force) recordDebug(session,"redetect");
  note(sources.length?playbackNote || (autoEnabled()?"":"Review the available videos below."):
    force?"Updated sources. Check your selection.":"Review the selected videos and their sources before downloading.","videos");
}
async function knownRecoveryPage(item,cached){
  if(item.url && !snapshot?.pendingSources?.[item.id]) return item.url;
  const retained=snapshot?.pendingSources?.[item.id];
  if(retained?.sourceWithheld) return null;
  const known=safeRecoveryPage(retained?.sourcePage);
  if(known && retained.sourceId==="src"+(await digest(known+"\n")).slice(0,61) &&
      (await pageId(known)===item.id || await pageId(known,"hls",false)===item.id)) return known;
  const page=safeRecoveryPage(cached?.recoveryPage);
  if(!page || cached?.conflict || !webId(item.id)) return null;
  if(await pageId(page,"",false)===item.id ||
      (cached.streamOnly && await pageId(page,"hls",false)===item.id) ||
      (cached.best?.url && await pageId(page,cached.best.url,false)===item.id)) return page;
  return null;
}
function readBrowserTabs(timeoutMs){
  return new Promise(resolve=>{
    const finish=tabs=>{
      clearTimeout(timer);
      resolve(tabs && typeof tabs==="object"?tabs:null);
    };
    const timer=setTimeout(()=>finish(null),timeoutMs);
    try{GM_getTabs(finish);}catch{finish(null);}
  });
}
async function loadedVideos(counts,recover=false,evidence,labels){
  const list=new Map();
  if(!tabSupport || privateWindow()) return list;
  const tabs=await readBrowserTabs(1000);
  if(!tabs){
    if(counts) counts.incomplete=true;
    return list;
  }
  for(const tab of Object.values(tabs)){
    const row=tab?.tubePocket;
    const href=row?.page || tab?.page;
    if(href){
      try{if(playlistPage(new URL(href))) continue;}catch{continue;}
    }
    if(labels && (row?.page||tab?.page)?.startsWith(location.origin+"/")){
      const {streams=[],files=[]}=tab.evidence||{};
      const direct=(tab.directVideos||[]).flatMap(r=>[r.best,...r.alternates||[]]);
      for(const f of [...streams,...files,...direct,row?.best,...row?.alternates||[]]){
        if(!f?.height) continue;
        const old=labels.get(f.url);
        labels.set(f.url,old===undefined || old===f.height?f.height:null);
      }
    }
    if(evidence && tab?.evidence){
      // A withheld page has no reusable URL. An exact digest still binds the origin, path and query.
      const identity=inputInfo(tab.evidence)?.sourceId;
      if(identity) evidence.set(identity,combineEvidence(evidence.get(identity),tab.evidence));
    }
    if(counts && tab?.streamOnly){
      counts.streamOnly++;
      if(tab.page) counts.pages.push(tab.page);
    }
    if(recover && tab?.streamOnly){
      const page=safeRecoveryPage(tab.page);
      if(page) for(const suffix of ["","hls"]){
        const id=await pageId(page,suffix,false);
        if(!list.has(id)) list.set(id,{info:{id},sources:[],streamOnly:true,recoveryPage:page});
      }
    }
    for(const direct of tab?.directVideos||[]){
      if(webId(direct.info.id)) list.set(direct.info.id,{...direct,checked:true,sources:[],recoveryPage:tab.page});
    }
    const id=row?.info?.id;
    if(!id) continue;
    if(counts && row.page && !row.best?.height) counts.pages.push(row.page);
    const first=list.get(id);
    const conflict=first?.info.sourceId && row.info.sourceId && first.info.sourceId!==row.info.sourceId;
    const key=conflict?id+"\n"+row.info.sourceId:id;
    if(conflict) Object.assign(first,{info:{...first.info,multiple:true},conflict:true,checked:false,sourceTab:undefined,sources:[]});
    const old=list.get(key);
    const sources=old?.sources||[];
    if(!conflict && !old?.conflict && /^[a-f0-9]{32}$/.test(row.token) && !sources.some(s=>s.token===row.token))
      sources.push({token:row.token,page:row.page});
    // Two copies can offer the same file while only one has a loaded player.
    const playerMax=Math.max(old?.playerMax||0,row.playerMax||0);
    if(!old || (row.best?.height||0)>(old.best?.height||0))
      list.set(key,{info:conflict||old?.conflict?{...row.info,multiple:true}:row.info,best:row.best,alternates:row.alternates,versions:row.versions,
        previousIds:row.previousIds,playerMax,conflict:!!(conflict||old?.conflict),checked:!conflict && !old?.conflict,sources,sourceTab:conflict||old?.conflict?undefined:row.token,recoveryPage:row.page});
    else old.playerMax=playerMax;
  }
  return list;
}
let tabRevision,tabTimer,tabCollection;
function sessionTabsAllowed(){
  return snapshot?.discovery && location.protocol==="https:" && !privateWindow() &&
    snapshot.settings.rights && $("rights").checked;
}
function tabCollectionContext(){
  const previous=rows,scope=reviewTags,href=current,stopped=stoppedReview,view=mode,ticket=tabCollection;
  return ()=>tabCollection===ticket && !busy && !panel.hidden && !suspended && current===href &&
    location.href===href && rows===previous && scope===reviewTags && stopped===stoppedReview && mode===view;
}
function reconcileTabs(){
  clearTimeout(tabTimer);
  tabTimer=setTimeout(async()=>{
    if(mode!=="tabs" || stoppedReview || suspended || panel.hidden || !sessionTabsAllowed()) return;
    if(!busy && page==="videos" && !document.hidden){
      const valid=tabCollectionContext();
      const session=await send({op:"collectTabs",approved:true}).catch(()=>null);
      // This response belongs to the current poll and already contains the changed URLs.
      if(session?.status==="ready" && session.revision!==tabRevision && valid() &&
         sessionTabsAllowed() && page==="videos" && !document.hidden)
        return collectTabs(true,session).catch(()=>reconcileTabs());
    }
    reconcileTabs();
  },8000);
}
function addCollectedToMergedReview(collected,links=[]){
  const input=collected.filter(row=>!excludedTabRow(row));
  const existing=savedMergeRows();
  const {additions}=savedMergePlan(existing,input);
  if(existing.length+additions.length>reviewLimit()){
    note("New tabs exceed the review limit of "+reviewLimit()+". See "+settingPath("maxReview")+".","videos");
    return;
  }
  for(const row of additions) appendReview({...row,checked:false,mergedAddition:true});
  manualLinks(links,true);
  selection();
}
async function collectTabs(refresh,currentSession){
  if(refresh && stoppedReview) return;
  const ticket=tabCollection={},previous=rows;
  const valid=tabCollectionContext();
  if(!valid()) return;
  const counts={streamOnly:0,pages:[]};
  const evidence=new Map(),labels=new Map(),useSession=sessionTabsAllowed();
  const [list,session]=await Promise.all([
    loadedVideos(counts,false,evidence,labels),
    useSession?(currentSession || send({op:"collectTabs",approved:true})):null
  ]);
  if(!valid() || (useSession && !sessionTabsAllowed())) return;
  if(counts.incomplete && (refresh || session?.status!=="ready")){
    note("Could not read activated tabs. Try collecting again.","videos");
    if(mode==="tabs" && useSession) reconcileTabs();
    return;
  }
  if(session){
    const inputs=new Set([...session.urls,...counts.pages,...Array.from(list.values(),r=>r.recoveryPage)].filter(Boolean));
    const group=groupLinks([...inputs].join("\n"));
    const unlinked=[...list.values()].filter(r=>!r.recoveryPage && r.best);
    if(refresh && mergedReview){
      tabRevision=session.revision;
      const active=()=>ticket===tabCollection && rows===previous && mode==="tabs" && !panel.hidden &&
        current===location.href && !suspended && sessionTabsAllowed();
      const stage={controller:new AbortController(),rows:[],active,report:message=>note(message,"videos")};
      try{
        if(group.list.length){
          busy=true;
          selection();
          await review(group.list,{...group,loaded:list,evidence,labels,tabs:true,previous,stage});
        }
        if(active() && (!group.list.length || stage.complete))
          addCollectedToMergedReview([...stage.rows,...unlinked],stage.links||[]);
      }finally{
        busy=false;
        selection();
        if(location.href!==current) inspectSingle();
        else reconcileTabs();
      }
      return;
    }
    if(overLimit(group.list.length+unlinked.length,()=>collectTabs(refresh))) return;
    mode="tabs";
    if(!refresh){dismissedTabs.clear();submittedTabs.clear();}
    // Retry this checkpoint if the activated-tab lookup did not finish.
    tabRevision=counts.incomplete?null:session.revision;
    if(group.list.length){
      const entries=[...group.list,...unlinked.map(collected=>({collected}))];
      await review(entries,{...group,loaded:list,evidence,labels,tabs:true,previous:refresh?previous:null});
    }else{
      if(!refresh) resetReviewTags();
      rows=[];draw();
      note("No eligible session videos · "+session.status,"videos");
      for(const row of unlinked) if(!rows.some(r=>r.info.id===row.info.id)) appendReview(row);
    }
    if(ticket!==tabCollection || mode!=="tabs" || current!==location.href || panel.hidden ||
       stoppedReview || !sessionTabsAllowed()) return;
    if(counts.incomplete) note("Firefox session only · Could not read activated tabs.","videos");
    else if(session.status!=="ready") note("Live tabs only · Firefox session "+session.status,"videos");
    reconcileTabs();
    return;
  }
  if(busy || panel.hidden || current!==location.href || rows!==previous) return;
  const extra=counts.streamOnly?" · "+counts.streamOnly+" HLS-only tab"+(counts.streamOnly===1?"":"s")+". Review HLS in each original tab.":"";
  if(snapshot?.reviewDiagnostics) recordDebug(debugSession,"collect_tabs",{
    streamOnly:Math.min(counts.streamOnly,65535),outcome:list.size>reviewLimit()?"too_many":"complete",
    total:list.size>reviewLimit()?undefined:list.size
  });
  const links=counts.pages.map(url=>[url,{page:url,reason:"Open TubePocket on this tab to review the stream."}]);
  if(refresh && mergedReview){
    addCollectedToMergedReview([...list.values()],links);
    return;
  }
  if(overLimit(list.size,()=>collectTabs(refresh))) return;
  manualLinks(links);
  if(!refresh){
    if(!list.size){
      selection();
      return note("No direct videos found. Choose Open TubePocket in the Tampermonkey menu on each tab first."+extra,"videos");
    }
    resetReviewTags();
    dismissedTabs.clear();submittedTabs.clear();
    rows=[...list.values()];
  }else{
    // Keep review decisions in order, but never reuse stale file URLs or tab tokens.
    rows=[];
    for(const old of previous){
      const key=old.info.id+"\n"+old.info.sourceId;
      const fresh=list.get(key)||list.get(old.info.id);
      if(!fresh || excludedTabRow(fresh)) continue;
      list.delete(list.has(key)?key:old.info.id);
      const {checked,quality,fileChoice,saved,queued,expanded,showName,showTags,override,comparison,explicitRepeat,upgrade}=old;
      rows.push({...fresh,checked,quality,fileChoice,saved,queued,expanded,showName,showTags,override,comparison,explicitRepeat,upgrade,
        dismissedPrior:old.dismissedPrior});
    }
    for(const fresh of list.values()){
      if(!excludedTabRow(fresh)) rows.push({...fresh,checked:false});
    }
  }
  mode="tabs";
  $("scan").hidden=true;
  draw();
  note((refresh?"Refreshed open tabs · "+rows.length+" videos. New videos are unchecked.":
    "Found "+rows.length+" unique videos in activated tabs.")+extra,"videos");
}
click($("refreshTabs"),()=>{
  if(!busy && mode==="tabs") return collectTabs(true);
});
click($("backToPage"),()=>{
  if(busy || mode==="page" && !mergedReview) return;
  if(snapshot?.reviewRecovery && reviewDraft.active){
    leaveReviewDraft();
    loadReviewDraft();
  }
  manualLinks();
  resetReviewTags();
  mode="page";rows=[];submitted="";autoStarted=false;
  draw();inspectSingle();
});
click($("collect"),()=>{
  if(!busy && !privateWindow()) return collectTabs(false);
});

let manualReviewLinks=new Map(),attentionUrls=[],attentionEntryKey="";
function manualLinks(links=[],merge=false){
  manualReviewLinks=merge?new Map([...manualReviewLinks,...links]):new Map(links);
  if(!merge){
    $("copyStatus").textContent="";
    $("copyFallback").hidden=true;
  }
  renderAttentionLinks();
}
function pendingReviewLinks(pending,issues){
  return [...pending].map(([item,url])=>[url,{page:item.url||url,
    title:item.title,reason:issues?.get(url) || "This page was not reviewed."}]);
}
function attentionRowPages(row){
  return [row.reviewPage,row.deferred?.url,row.recovery?.url,row.tabPage,row.recoveryPage,row.info?.sourcePage].filter(Boolean);
}
function attentionLinksValue(){
  const issues=new Map(manualReviewLinks);
  const cardLinks=new Map();
  const representedPages=new Set([...issues].map(([,issue])=>issue.page));
  // A passive HLS card cannot stand in for Collect tabs' source link.
  for(const row of hlsRow?.sourceUnavailable?displayedRows():rows){
    for(const url of attentionRowPages(row)) if(!cardLinks.has(url)) cardLinks.set(url,row);
    const url=row.reviewPage || row.recovery?.url || (row.sourceUnavailable && row.info?.sourcePage);
    if(url && (row.error || row.sourceUnavailable) && !issues.has(url) && !representedPages.has(url))
      issues.set(url,{page:url,title:row.info?.title});
  }
  const entries=[];
  const represented=new Set();
  const urls=[];
  const suppressed=new Set([...unavailableReviewPages.values()].flatMap(pages=>[...pages]));
  for(const [url,issue] of issues){
    const row=cardLinks.get(issue.page) || cardLinks.get(url);
    if(!row && (suppressed.has(url) || suppressed.has(issue.page))) continue;
    if(row?.error || row?.issue || row?.sourceUnavailable || !row){
      const key=row || issue.page;
      if(represented.has(key)) continue;
      represented.add(key);
      urls.push(url);
      if(!row) entries.push([url,issue]);
    }
  }
  return {entries,urls};
}
function renderAttentionLinks(){
  const {entries,urls}=attentionLinksValue();
  attentionUrls=urls;
  const key=JSON.stringify(entries);
  const list=$("attentionEntries");
  if(!$("copyFallback").hidden && $("copyFallback").value!==attentionUrls.join("\n")){
    $("copyFallback").hidden=true;
    $("copyStatus").textContent="";
  }
  if(attentionEntryKey!==key){
    attentionEntryKey=key;
    list.replaceChildren(...entries.map(([url,{title,reason}])=>{
      const entry=el("article");
      const address=videoAddress(url);
      const label=title||new URL(url).hostname;
      entry.append(address?videoLink(address,label):el("strong",label),el("small",reason));
      return entry;
    }));
  }
  list.hidden=reviewFilter!=="attention" || !entries.length;
  $("attentionLinks").hidden=reviewFilter!=="attention" || !attentionUrls.length;
  const button=$("copyUrls"),label="Copy URLs ("+attentionUrls.length+")";
  if(button.textContent!==label) button.textContent=label;
  return entries.length;
}
async function copyText(text,select,label,status){
  select?.();
  try{
    await navigator.clipboard.writeText(text);
    status.dataset.tone="success";
    status.textContent="Copied.";
  }catch{
    status.dataset.tone=select?"pending":"unavailable";
    status.textContent=select?"Press Ctrl+C to copy "+label+".":"Clipboard unavailable.";
  }
}
click($("copyUrls"),async()=>{
  const text=attentionUrls.join("\n"),field=$("copyFallback"),status=$("copyStatus");
  field.hidden=true;
  try{
    await navigator.clipboard.writeText(text);
    status.dataset.tone="success";
    status.textContent="Copied.";
  }catch{
    if(text!==attentionUrls.join("\n") || reviewFilter!=="attention") return;
    field.value=text;
    field.hidden=false;
    field.focus();
    field.select();
    status.dataset.tone="pending";
    status.textContent="Press Ctrl+C to copy the selected URLs.";
  }
});
// Legacy playlist aliases identify the same video unless a query qualifies the page.
function listIdentity(link,id){
  if(!link.search && id && (link.origin===location.origin?legacyHost:matchesHost(link.hostname,providers.sb))) return id;
  if(providerPage(link)){
    if(link.pathname==="/view_video.php") return "ph/"+link.search;
    if(xvId(link)) return "xv/"+xvId(link);
    const xh=link.pathname.match(/-(xh[a-z0-9]{4,16}|[0-9]{4,16})\/?$/i);
    if(xh) return "xh/"+xh[1];
  }
  return link.origin+link.pathname+link.search;
}
function groupLinks(text){
  const unique=new Map(),pendingLinks=new Map(),linkIssues=new Map();
  const rejected=new Map();
  function ignore(reason){rejected.set(reason,(rejected.get(reason)||0)+1);}
  let duplicates=0,position=0;
  // A single-line Firefox prompt may remove line breaks between copied URLs.
  for(const token of text.trim().split(/\s+|(?<![=?&#])(?=https?:\/\/)/i)){
    let link;
    if(!token) continue;
    ++position;
    try{link=videoPageURL(token);}catch{ignore("invalid URL");continue;}
    const id=videoId(link.pathname);
    if(!/^https?:$/.test(link.protocol) || link.username || link.password){ignore("unsupported scheme or embedded credentials");continue;}
    const ext=link.pathname.match(/\.(mp4|webm|m4v|m3u8)$/i)?.[1].toLowerCase();
    const page=pastedPage(link,ext);
    const mixed=page && snapshot?.discovery && link.protocol==="https:" && (ext || providerPage(link) || genericVideo(link));
    const reason=playlistPage(link)?"playlist":
      !mixed && link.origin!==(ext?pageOrigin:location.origin)?"different site origin":
      ext && !autoEnabled()?"automatic checks off":
      !mixed && legacyHost && !id && !ext?"unrecognized video path":!page?"address excluded by privacy checks":"";
    if(reason){
      pendingLinks.set(link.href,link.href);
      linkIssues.set(link.href,({
        playlist:"Open the playlist to review its videos.",
        "different site origin":"Open TubePocket on this site to review the page.",
        "automatic checks off":"Enable automatic quality checks to review this link.",
        "unrecognized video path":"This address is not a recognized video page.",
        "address excluded by privacy checks":"This address could not be reviewed because it may contain private information."
      })[reason]);
      ignore(reason);
      continue;
    }
    const key=ext?page:listIdentity(link,id);
    if(unique.has(key)){duplicates++;continue;}
    // Keep the original position even when earlier inputs are filtered or repeated.
    // Never expose a signed media path or arbitrary query in the row label.
    const providerId=providerPage(link) && !ext && (link.searchParams.get("viewkey") ||
      id || link.pathname.match(/-(xh[a-z0-9]{4,16}|[0-9]{4,16})\/?$/i)?.[1]);
    const title=["Link "+position,link.hostname,providerId || xvId(link)].filter(Boolean).join(" · ");
    const item={id,ext,url:page,title};
    unique.set(key,item);
    pendingLinks.set(item,link.href);

  }
  const ignored=[...rejected.values()].reduce((total,count)=>total+count,0);
  const ignoredSummary=ignored?" ("+[...rejected].map(([reason,count])=>count+" "+reason).join(", ")+")":"";
  return {list:[...unique.values()],duplicates,ignored,ignoredSummary,pendingLinks,linkIssues};
}
click($("pasteGroup"),async()=>{
  if(busy) return;
  if(!online || !$("rights").checked || !snapshot?.settings.rights)
    return note("Connect to the helper and confirm permission under "+settingPath("rights")+" before reviewing group links.");
  const pasted=prompt("In Firefox, right-click the group and copy its links. Paste up to "+reviewLimit()+" single-video links here. Unloaded pages are requested without cookies. Downloads wait for your selection.");
  if(!pasted?.trim()) return;
  return pasteReview(pasted);
});
async function pasteReview(pasted){
  const scope=reviewTags,href=current,stopped=stoppedReview;
  const group=groupLinks(pasted);
  if(overLimit(group.list.length,()=>pasteReview(pasted))) return;
  if(!group.list.length){
    resetReviewTags();
    mode="group";rows=[];draw();
    $("scan").hidden=true;
    manualLinks(pendingReviewLinks(group.pendingLinks,group.linkIssues));
    selection();
    return note("No video links eligible for review · "+group.ignored+" ignored"+group.ignoredSummary,"videos");
  }
  const evidence=new Map(),labels=new Map(),loaded=await loadedVideos(null,false,evidence,labels);
  if(busy || panel.hidden || suspended || current!==href || href!==location.href || scope!==reviewTags || stopped!==stoppedReview ||
     !$("rights").checked || !snapshot?.settings.rights) return;
  mode="group";
  await review(group.list,{...group,pasted,loaded,evidence,labels});
}
function refreshSoon(){
  if(suspended || scanTimer) return;
  scanTimer=setTimeout(()=>{scanTimer=null;inspectSingle();},350);
}
window.addEventListener("pagehide",evt=>{
  stopUpgrades();
  if(snapshot?.reviewRecovery) checkpointReviewDraft(true).catch(()=>{});
  stoppedReview=null;
  manualLinks();
  monitorPlayback(false);
  stopDebug();
  clearOrigin();
  if(evt.isTrusted) dismissed=hostVisit=playlistIntent="";
  ++inspection;
  clearTimeout(scanTimer);scanTimer=null;
  resetTab();
  stopBadge();
  if(lastTab && lastTab!=="null") registerTab(null);
  scanning?.abort();
  clearInterval(timer);
  releasePage();
});
window.addEventListener("pageshow",evt=>{
  if(evt.persisted && (suspended || closedEverywhere() || hostDismissed())) return activate();
  if(evt.persisted && panel.hidden) refreshBadge();
  if(evt.persisted && !panel.hidden){placePanel();startPolling();}
});
window.addEventListener("pageshow",refreshSoon);
// Minimized pages only need counts. Background tabs do not poll for the badge.
let badgeTimer,badgeSequence=0;
function stopBadge(){
  clearTimeout(badgeTimer);
  ++badgeSequence;
  $("badge").hidden=true;
}
async function refreshBadge(){
  clearTimeout(badgeTimer);
  const seq=++badgeSequence;
  if(suspended || !panel.hidden || document.hidden) return;
  let delay=6000;
  const badge=$("badge");
  try{
    const b=await send({op:"badge"});
    if(seq!==badgeSequence) return;
    if(debugSession && [...pageTransfers.values()].some(x=>x.session===debugSession && !x.finished)){
      const reply=await send({op:"status"});
      if(seq!==badgeSequence) return;
      observeTransfers(reply);
    }
    const total=b.saved+b.active+b.waiting+(b.held||0);
    badge.hidden=false;
    const parts=[];
    function part(text,tone){
      if(parts.length) parts.push(" · ");
      parts.push(el("span",text,tone));
    }
    if(b.paused) part("Paused","pending");
    if(b.active) part(b.active+" active");
    if(b.held) part(b.held+" held","pending");
    if(b.waiting) part(b.waiting+" waiting");
    const failed=(b.failed||0)-(b.cancelled||0);
    if(failed) part(failed+" failed","error");
    if(b.cancelled) part(b.cancelled+" cancelled","unavailable");
    if(b.pending) part(b.pending+" to review","pending");
    if(!parts.length) part("Queue idle");
    if(total) part(b.percent==null?b.saved+"/"+total+" saved":b.percent+"%",b.percent==null?"success":"");
    badge.replaceChildren(...parts);
    badge.title="Queue progress by file, including partial transfers";
    if(b.onDemand && !total) return;
    if(b.active || b.held) delay=2000;
  }catch{
    if(seq!==badgeSequence) return;
    badge.hidden=false;
    badge.replaceChildren(el("span","Helper offline","unavailable"));
    badge.title="Queue status unknown";
    delay=15000;
  }
  badgeTimer=setTimeout(refreshBadge,delay);
}
document.addEventListener("visibilitychange",()=>{
  if(document.hidden){monitorPlayback(false);return stopBadge();}
  if(newVisit) inspectSingle();
  if(routing()) selection();
  pageControls();
  if(!panel.hidden) refreshLocalArt();
  // A foregrounded tab may have missed a userscript storage notification.
  if(!panel.hidden || (singleId && autoClose())) status();
  refreshBadge();
});
const posterResize=new ResizeObserver(previewPoster);
for(const id of ["jobs","jobContent","videoList","videoContent","preferences"]) posterResize.observe($(id));
panelState();
for(const event of ["loadedmetadata","resize","playing","emptied","canplay"])
  document.addEventListener(event,e=>{if(e.target.localName==="video") refreshSoon();},true);
// A player may replace the query or fragment when hidden. Focus and
// position updates must never undo a dismissal in the current entry.
function navigate(evt){
  if(current!==location.href){
    monitorPlayback(false);
    if(playlistIntent!==location.href) playlistIntent="";
  }
  const path=dismissed || hostVisit;
  if(evt.isTrusted && evt.navigationType==="push" && current!==location.href) newVisit=true;
  if(path && evt.isTrusted && (path!==location.pathname ||
      evt.type!=="currententrychange" || ["push","traverse"].includes(evt.navigationType))){
    dismissed=hostVisit="";
    return activate();
  }
  refreshSoon();
}
window.addEventListener("popstate",navigate);
window.addEventListener("hashchange",navigate);
window.navigation?.addEventListener("currententrychange",navigate);
const mediaNodes="video,source,script,meta,base[href],a[href],"+controls+","+configs+","+preloads;
new MutationObserver(changes=>{
  if(suspended) return;
  if(current!==location.href || changes.some(m=>
      m.type==="attributes" ? (m.attributeName!=="src" || m.target.matches("script,video,video source")) :
      m.target.matches("title,script,"+controls) ||
      [...m.addedNodes,...m.removedNodes].some(n=>n.nodeType===1 && (n.matches(mediaNodes)||n.querySelector(mediaNodes))))) refreshSoon();
}).observe(document.documentElement,{childList:true,subtree:true,attributes:true,
  attributeFilter:["src","data-src","data-sources","data-setup","data-media-definitions","data-hls","data-hls-url","href","rel","as","type","data-quality","data-resolution","data-res","res","label","content","data-height","data-size-bytes","data-file-size","data-filesize"]});
function members(doc, href) {
  const base = new URL(href);
  if(matchesHost(base.hostname,providers.ph) && /^\/playlist\/\d+\/?$/.test(base.pathname)) return [];
  const id = base.pathname.match(/^\/([a-z0-9]+)\/playlist(?:\/|$)/i)?.[1];
  const container='[data-playlist-id], .playlist-videos, [data-testid="playlist-videos"], #videoPlaylist';
  // A public pager can supply the members even when the first page has no
  // cards. Retain scoped DOM links for helpers without public discovery.
  if(playlistPage(base) && base.protocol==="https:" && !matchesHost(base.hostname,providers.xh) &&
      !doc.querySelector(container)) return [];
  if(!id && (!/^\/playlists?\/[^/]+/i.test(base.pathname) || !doc.querySelector(container))) return null;
  const found=new Map();
  for(const a of doc.querySelectorAll("a[href]")){
    let link;
    try { link=new URL(a.getAttribute("href"),base); } catch {continue;}
    if(link.origin!==base.origin || link.username || link.password) continue;
    const vid=videoId(link.pathname);
    if(id){
      if(!vid || (!link.pathname.startsWith("/"+id+"-") && !a.closest(container))) continue;
    }else{
      // Without a site-specific pager, review only explicitly listed, same-site video pages.
      if(!a.closest(container) || a.closest(".related,.recommendations,.ad") || playlistPage(link)) continue;
      const videoPath=/^\/(?:videos?\/|watch\/)/i.test(link.pathname) ||
        (matchesHost(link.hostname,providers.xv) && /^\/video(?:\.[a-z0-9]+|[0-9]+)\//i.test(link.pathname));
      if(!videoPath && !providerPage(link) && !vid) continue;
      const page=safeRecoveryPage(link.href);
      if(!page) continue;
      link=new URL(page);
    }
    const key=listIdentity(link,vid);
    if(!found.has(key)) found.set(key,{id:vid,url:link.href,title:tidy(a.title || a.textContent)||"Playlist item "+(found.size+1)});
  }
  return [...found.values()];
}
async function readHtml(response){
  return readText(response,{maxChars:8000000});
}
async function readText(response,{maxBytes=Infinity,maxChars=Infinity}){
  // Firefox can wrap fetched bytes from a different JS realm. Copy each
  // chunk into the extension's realm so the decoder accepts the buffer.
  const reader=response.body.getReader();
  const decoder=new TextDecoder();
  let result="",bytes=0;
  try{
    for(;;){
      const {value,done}=await reader.read();
      bytes+=value?.byteLength||0;
      if(bytes>maxBytes) throw new Error("Oversized page");
      const text=done?decoder.decode():decoder.decode(new Uint8Array(value),{stream:true});
      if(result.length+text.length>maxChars) throw new Error("Oversized page");
      result+=text;
      if(done) return result;
    }
  }finally{
    await reader.cancel().catch(()=>{});
  }
}
function sourceListAddress(file,base){
  if(typeof file.videoUrl!=="string" || !file.videoUrl || file.videoUrl.length>2048 ||
     typeof file.format!=="string" || !/^(mp4|hls)$/i.test(file.format)) return;
  try{
    const url=new URL(file.videoUrl,base);
    if(url.origin===location.origin && !url.username && !url.password && !url.hash &&
       /\/(?:get_media|source-list|sources|mediaDefinitions)(?:\.json)?\/?$/i.test(url.pathname)) return url.href;
  }catch{}
}
async function readSourceList(url,signal){
  const response=await fetch(url,{credentials:"omit",mode:"same-origin",redirect:"error",
    referrerPolicy:"no-referrer",signal:AbortSignal.any([signal,AbortSignal.timeout(3500)])});
  if(!response.ok || !/^application\/json(?:\s*;|$)/i.test(response.headers.get("content-type"))){
    await response.body?.cancel().catch(()=>{});
    throw Object.assign(new Error("Source list unavailable"),{status:response.status});
  }
  const files=JSON.parse(await readText(response,{maxBytes:262144}));
  if(!Array.isArray(files) || files.length>64 || !files.every(file=>file && !file.remote &&
      typeof file.videoUrl==="string" && file.videoUrl.length<=8192 &&
      typeof file.format==="string" && /^(mp4|hls)$/i.test(file.format) &&
      /^https:\/\//i.test(file.videoUrl))) return [];
  return files.map(({videoUrl,format,quality,height,width,fps,frameRate,codec,averageBitrate})=>
    ({videoUrl,format,quality,height,width,fps,frameRate,codec,averageBitrate}));
}
// One explicitly declared list per review. Share the in-flight read across
// DOM scans, including a refusal, to avoid polling the page's endpoint.
async function discoverPage(doc,href,playback,signal,cache=new Map()){
  const parsed=videoPageURL(href);
  href=parsed.href;
  if(doc===document && playlistPage(parsed) && parsed.protocol==="https:")
    return emptyEvidence();
  if(doc===document && snapshot?.discovery && publicVideoPage(parsed) && safeRecoveryPage(href)){
    if(!autoEnabled()) return inspectPage(doc,href,playback);
    if(!cache.has(href) && !visibleVideos()) return emptyEvidence();
    const previous=cache.get(href);
    if(!previous || !discoveryRefused && visibleVideos() && performance.now()-previous.started>=snapshot.reviewSeconds*1000){
      const task=publicPlayer(href,()=>visibleVideos() && autoEnabled() && cache.get(href)===task);
      task.started=performance.now();
      cache.set(href,task);
    }
    const task=cache.get(href);
    try{
      const remote=await task;
      if(cache.get(href)!==task) return emptyEvidence();
      const live=inspectPage(doc,href,playback);
      await identify(live.videos,live.sources,href);
      const combined=combineEvidence(candidates(remote),candidates(live));
      if(combined){
        const {row,files,streams}=combined;
        return {...remote,videos:row?[row]:[],sources:streams,directFiles:files.length,primary:live.primary,
          publicPage:remote.page||href,fallbackPage:remote.fallbackPage};
      }
      if(remote.info) return {...remote,videos:[{info:{...remote.info,id:await pageId(href),...await sourceFields(href)},
        error:"No available source",sourceUnavailable:!remote.facts.has("Source list unavailable") && !remote.sources.length,alternates:[]}]};
    }catch(error){
      if(error.name==="AbortError" && cache.get(href)===task) cache.delete(href);
      if(error.name==="AbortError" || error.reviewBusy || error.status || error.issue?.reason==="identity") throw error;
      // Keep the failed read until explicit Redetect or expiry. DOM mutations
      // on a playing page must not create a request loop.
    }
  }
  const evidence=inspectPage(doc,href,playback);
  if(evidence.endpoints.size!==1) return evidence;
  const [url]=evidence.endpoints;
  if(signal && !cache.size){
    const read=readSourceList(url,signal);
    cache.set(url,read);
    read.catch(()=>{if(signal.aborted && cache.get(url)===read) cache.delete(url);});
  }
  if(!cache.has(url)) return evidence;
  try{
    const files=await cache.get(url);
    signal?.throwIfAborted();
    if(files.length) return inspectPage(doc,href,playback,new Map([[url,files]]));
    evidence.facts.add("No supported media in the source list");
  }catch(error){
    signal?.throwIfAborted();
    if([401,403,407,429,451].includes(error.status)) throw error;
    evidence.facts.add("Source list unavailable");
  }
  return evidence;
}
function inputInfo(input){
  return input.row?.info || input.streams[0]?.info;
}
function combineEvidence(primary,extra){
  if(!primary) return extra;
  if(!extra) return primary;
  const info={...inputInfo(primary)},other=inputInfo(extra);
  if(!other || info.multiple || other.multiple || !info.sourceId || info.sourceId!==other.sourceId || info.id!==other.id) return primary;
  for(const [key,value] of Object.entries(other))
    if(info[key]==null || info[key]==="" || Array.isArray(info[key]) && !info[key].length) info[key]=value;
  const unique=items=>[...new Map(items.map(f=>[f.url,f]).reverse()).values()].reverse();
  const files=ranked(unique([...primary.files,...extra.files]));
  const streams=unique([...primary.streams,...extra.streams]).filter(s=>!s.ambiguous && s.info.id===info.id)
    .map(s=>({...s,info}));
  info.heights=[...new Set(files.map(f=>f.height).filter(Boolean))];
  const row=files.length?{...(primary.row||extra.row),info,best:files[0],alternates:files.slice(1)}:null;
  return {...primary,row,streams,files};
}
function emptyEvidence(){
  return {videos:[],sources:[],facts:new Set(),player:new Set(),decoded:0,byPlayer:new Map(),
    activePlayers:0,playerNumber:0,directFiles:0};
}
async function publicPlayer(url,valid,deadline=performance.now()+REVIEW_BUDGET_MS,fallback=false){
  url=videoPageURL(url).href;
  const data=await sendReview({op:"discover",id:await pageId(url),url,fallback},deadline,valid)
    .catch(error=>{throw Object.assign(error,{status:error.issue?.status});});
  const {files,streams}=data;
  const result=emptyEvidence(),info={heights:[]};
  for(const key of ["title","site","language","tags","categories","author","uploader","headline","description",
      "published","uploaded","duration","thumbnail","genre","license","views","likes","comments"])
    if(data[key]!=null) info[key]=data[key];
  if(data.sourceListFailed) result.facts.add("Source list unavailable");
  info.title||="Video";
  ranked(files);
  info.heights=[...new Set(files.map(f=>f.height).filter(Boolean))];
  for(const file of files) file.via="Player list";
  if(files.length) result.videos=[{info,best:files[0],alternates:files.slice(1),versions:true}];
  result.info=info;
  result.sources=streams.map(entry=>({...entry,scope:"page",info:{...info},sameFiles:true,measure:true}));
  await identify(result.videos,result.sources,data.page);
  result.fallbackDone=!!(fallback || data.fallback);
  if(!result.fallbackDone) result.fallbackPage=data.page;
  result.publicPage=data.page;
  result.identified=true;
  result.directFiles=files.length;
  return result;
}
async function readOne(item,signal,automatic,label,valid,deadline) {
  const {ext,url,title}=item;
  if(ext){
    const info={id:item.id,title,...await sourceFields(url)};
    const hls=ext==="m3u8",height=label===undefined && !hls?heightOf(new URL(url).pathname):label;
    if(!automatic || !hls && !height && !snapshot.discovery) return {info,issue:"noFile",error:"No confirmed quality"};
    return {input:{row:{info},files:hls?[]:[{url,height,ext}],streams:hls?[{info,url,height,measure:true}]:[]}};
  }
  const link=new URL(url);
  if(snapshot.discovery && publicVideoPage(link)){
    const evidence=await publicPlayer(url,valid,deadline);
    signal.throwIfAborted();
    const input=candidates(evidence);
    if(automatic && input) return {input};
    if(input?.row) return input.row;
    return {info:{...evidence.info,id:item.id},issue:"noFile",error:"No eligible public source found.",
      sourceUnavailable:!input && !evidence.videos.length && !evidence.sources.length &&
        !evidence.facts?.has("Source list unavailable")};
  }
  // Saved short IDs lack the page slug. Let Firefox resolve it, but constrain
  // every hop before sending the request and check the final identity below.
  const recover="height" in item && legacyHost && !webId(item.id);
  const policy=recover?{mode:"same-origin",redirect:"follow"}:{redirect:"manual"};
  if(Number.isInteger(snapshot.settings?.reviewDelayMs)){
    await sendReview({op:"reviewPageSlot",id:item.id,host:link.hostname},deadline,valid);
    if(!valid()) throw new DOMException("Stopped","AbortError");
    signal.throwIfAborted();
  }
  let response;
  try{
    response=await fetch(item.url,{credentials:"omit",referrerPolicy:"no-referrer",...policy,signal});
  }catch(error){
    if(signal.aborted) throw signal.reason;
    // Firefox reports a blocked cross-origin recovery redirect as a network
    // failure. Do not automatically repeat a possible policy refusal.
    if(recover && error.name==="TypeError") throw new Error("Could not safely resolve the saved page");
    throw new Error("Page request failed");
  }
  if(response.type==="opaqueredirect") throw new Error("Redirect not followed");
  if(!response.ok){
    const retryAfter=response.headers.get("Retry-After");
    if(retryAfter && Number.isInteger(snapshot.settings?.reviewDelayMs))
      await sendReview({op:"reviewPageSlot",id:item.id,host:link.hostname,status:response.status,retryAfter},deadline,valid);
    throw Object.assign(new Error("HTTP "+response.status),{status:response.status});
  }
  const href=response.redirected?response.url:item.url;
  const id=await pageId(href);
  if(id!==item.id || (response.redirected && (!recover || new URL(href).origin!==location.origin))){
    await response.body?.cancel().catch(()=>{});
    throw new Error("Item changed");
  }
  if(!response.headers.get("content-type")?.toLowerCase().includes("text/html")) throw new Error("Expected HTML");
  const html=await readHtml(response);
  const doc=document.implementation.createHTMLDocument("");
  doc.documentElement.innerHTML=html;
  const evidence=await discoverPage(doc,href,null,signal);
  const {videos,sources}=evidence;
  if(automatic && !recover && videos.length<=1){
    const input=candidates(evidence);
    if(input){
      await identify(videos,sources,href);
      return {input};
    }
  }
  if(recover && tidy(doc.title)) item={...item,title:tidy(doc.title)};
  // A readable page can require an individual choice. Never guess a file for it.
  if(videos.length>1) return {info:item,issue:"multiple",error:"Multiple videos. Open the page to choose one."};
  if(!videos[0]?.best) return sources.length?
    {info:item,issue:"streamOnly",error:"Review HLS on the original page."}:
    {info:item,issue:"noFile",error:"Unavailable without playback on an activated tab.",
      sourceUnavailable:!evidence.endpoints?.size && !evidence.facts?.has("Source list unavailable")};
  const row=videos[0];
  Object.assign(row.info,{id},await sourceFields(href,item.url));
  if("height" in item){
    row.recovered=true;
    row.quality=item.height;
  }
  return row;
}
function playlistMetadata(remote=[]){
  const collection=primaryMetadata(document,new URL(current),["ItemList","CollectionPage","Playlist","MusicPlaylist"]);
  const controls=document.querySelectorAll(
    ':is(.playlist-tags,#playlist-tags,.playlistTags,[data-testid="playlist-tags"],#js-aboutPlaylistTabView) a:is(.isTag,.tag,[rel~="tag"])');
  const labels=Array.from(controls).filter(a=>!a.closest(".related,.recommendations,.ad,.playlist-videos,#videoPlaylist"));
  return {title:tidy(document.title),tags:tagList([...remote,...keywordsOf(collection.keywords),...labels.map(a=>a.textContent)])};
}
function applyPlaylist(row,playlist){
  if(!playlist) return;
  row.playlistMeta=playlist;
  row.info={...row.info,playlist:playlist.title,tags:tagList([...(row.info.tags??[]),...playlist.tags])};
}
// A count in the open page is only a progress hint. The helper still checks
// the public list and the review limit before we request any member pages.
function playlistCountHint(){
  for(const script of document.querySelectorAll("script:not([src])")){
    const count=Number(script.textContent.match(/\bitemsCount\s*=\s*([0-9]{1,10})\b/)?.[1]);
    if(count>0) return count;
  }
}
function playlistProgress(total,phase){
  note((total?"0/"+total:"0")+" reviewed · "+phase,"videos");
}
function revokeReview(){
  downloadRequest=upgradeRequest=null;
  tabCollection=null;
  stopUpgrades();
  if(playlistLookup || scanning || stoppedReview){
    playlistLookup=null;
    playlistIntent="";
  }
  if(stoppedReview && mode==="page") $("scan").hidden=false;
  stoppedReview=null;
  scanning?.abort();
  autoChecked=false;
  listReads.clear();
}
async function loadPlaylist(url,reviewAll){
  const lookup=playlistLookup={};
  const active=()=>playlistLookup===lookup && !stoppedReview && current===url && location.href===url &&
    playlistIntent===url && !panel.hidden && !busy && mode==="page" && $("rights").checked;
  const started=performance.now();
  let total=playlistCountHint();
  function progress(){
    if(!active()) return;
    total??=playlistCountHint();
    playlistProgress(total,"Reading playlist pages · "+Math.floor((performance.now()-started)/1000)+" s");
  }
  progress();
  pageControls();
  const tick=setInterval(progress,1000);
  try{
    const {urls,reported,tags,sourceListFailed}=await sendReview({op:"playlist",id:"playlist",url},started+REVIEW_BUDGET_MS,active);
    if(!active()) return;
    if(overLimit(Math.max(reported||0,urls.length),()=>{autoStarted=false;startPlaylist(reviewAll);})) return;
    if(!urls.length) return note("No public playlist members available.","videos");
    const entries=urls.map((url,i)=>({url,title:"Playlist item "+(i+1)}));
    entries.reported=reported;
    entries.partial=sourceListFailed;
    entries.tags=tags;
    entries.reviewAll=reviewAll;
    return review(entries);
  }finally{
    clearInterval(tick);
    if(playlistLookup===lookup){
      playlistLookup=null;
      pageControls();
    }
  }
}
function startPlaylist(reviewAll=false){
  if(!members(document,location.href)) return;
  playlistIntent=location.href;
  if(!online && !autoStarted && !busy && mode==="page") playlistProgress(playlistCountHint(),"Connecting to helper…");
  if(page!=="videos") switchPanel("videos");
  else autoReview(reviewAll);
}
function autoReview(reviewAll=false){
  if(panel.hidden || page!=="videos" || mode!=="page" || stoppedReview || mergedReview || autoStarted || busy || playlistLookup ||
     snapshot?.reviewRecovery && reviewDraftBlocks() ||
     current!==location.href || singleId || hlsSources.length || submitted===current ||
     !online || !$("rights").checked || !snapshot?.settings.rights) return;
  const list=members(document,current);
  if(!list) return;
  if(playlistIntent!==current){
    $("scan").hidden=false;
    $("scan").textContent="Review playlist";
    pageControls();
    return;
  }
  if(snapshot.discovery && location.protocol==="https:" && !matchesHost(location.hostname,providers.xh)){
    autoStarted=true;
    const url=current;
    loadPlaylist(url,reviewAll).catch(error=>{if(current===url) note(error.message,"videos","error");});
    return;
  }
  if(!list.length){
    note("Waiting for playlist links.");
    return;
  }
  list.reviewAll=reviewAll;
  review(list).catch(error=>note(error.message));
}
click($("scan"),()=>{
  if(scanning){scanning.abort("stop-review");return;}
  if(stoppedReview || snapshot?.reviewRecovery && reviewDraftBlocks()) return;
  if(!$("rights").checked) return note("Confirm permission under "+settingPath("rights")+" before reviewing.");
  autoStarted=false;submitted="";startPlaylist();
});
click($("reviewAllVideos"),()=>{
  if($("reviewAllVideos").disabled || $("reviewAllVideos").hidden) return;
  autoStarted=false;submitted="";startPlaylist(true);
});
function canContinueReview(state){
  return state && state===stoppedReview && state.href===current && current===location.href &&
    !suspended && !panel.hidden && !busy && !reviewTagBusy && !bulkCheck?.running &&
    !inspectingCopies && !hlsRequest && !rows.some(row=>row.checking) && online &&
    $("rights").checked && snapshot?.settings.rights;
}
function stoppedReviewControls(){
  const state=stoppedReview;
  $("stoppedReview").hidden=!state;
  if(!state) return;
  if(!scanning) $("scan").hidden=true;
  const skipped=state.previouslyDownloaded??0;
  const count=state.done.size-skipped,total=state.list.length-skipped;
  const text=count+" of "+total+" reviewed · "+(total-count)+" remaining";
  if($("reviewRemaining").textContent!==text) $("reviewRemaining").textContent=text;
  $("resumeReview").disabled=$("startOver").disabled=!canContinueReview(state);
}
click($("resumeReview"),async()=>{
  const state=stoppedReview;
  if(!canContinueReview(state)) return;
  const count=Math.max(state.list.reported||0,state.list.length,rows.length+state.list.length-state.done.size);
  if(count>reviewLimit())
    return note(count+" videos exceed the limit of "+reviewLimit()+". Change "+settingPath("maxReview")+".","videos");
  await review(state.list,state.group,state);
  if(!stoppedReview && mode==="tabs" && current===state.href) reconcileTabs();
});
click($("startOver"),()=>{
  const state=stoppedReview;
  if(!canContinueReview(state)) return;
  const {dialog,body,footer}=reviewDialog("Start this review over?","restartReview");
  const actions=el("div"),cancel=el("button","Cancel"),restart=el("button","Start over");
  cancel.autofocus=true;
  actions.className="actionRow";
  actions.append(cancel,restart);
  body.append(el("p","TubePocket will discard the current review and scan the source again."));
  footer.append(el("small","Queued downloads and saved files stay in place."),actions);
  dialog.onclose=()=>dialog.remove();
  click(cancel,()=>dialog.close());
  click(restart,()=>{
    dialog.close();
    if(!canContinueReview(state)) return;
    if(state.group?.tabs) return collectTabs(false);
    if(state.restored){
      const entries=state.list.filter(item=>item.url);
      entries.reported=state.list.reported;
      entries.partial=state.list.partial;
      entries.reviewAll=state.list.reviewAll;
      const group=state.group && {...state.group,pendingLinks:new Map(entries.map(item=>[item,item.url]))};
      return review(entries,group);
    }
    if(state.group) return pasteReview(state.group.pasted);
    resetReviewTags();
    manualLinks();
    rows=[];autoStarted=false;submitted="";
    draw();
    startPlaylist(state.list.reviewAll);
  });
  shadow.append(dialog);
  dialog.showModal();
});
// Deferred saved rows need the same HLS comparison as a new review.
async function bindSavedIdentity(input,id){
  const info=inputInfo(input);
  if(info?.id===id) return input;
  // Legacy single-stream tabs hashed the page with the "hls" suffix. A
  // refreshed capability must use that saved ID, never a manifest-based ID.
  if(!info?.sourcePage || info.multiple || info.sourceId!==snapshot.pendingSources?.[id]?.sourceId ||
      id!==await pageId(info.sourcePage,"hls",false) || info.id!==await pageId(info.sourcePage))
    throw new Error("Item changed");
  const bind=source=>({...source,info:{...source.info,id}});
  return {...input,row:input.row && bind(input.row),streams:input.streams.map(bind),savedId:id};
}
function needsPageLookup(item,reuse,requested){
  if(!reuse) return true;
  if(item.ext || !snapshot.discovery || !publicVideoPage(new URL(item.url))) return false;
  return !!(reuse.capturedAt && Date.now()-reuse.capturedAt>=snapshot.reviewSeconds*1000 ||
    !reuse.publicPage && (reuse.row?.info.sourceId || requested));
}
const unavailableStreamReasons=new Set([
  "invalid_utf8","invalid_header","malformed_playlist","encrypted","unexpected_resource",
  "missing_resource","unsupported_variant","incomplete_playlist","incomplete_vod","missing_audio",
  "no_variant","nested_master","track_mismatch"
]);
function settledSourceFailure(error,stream=false){
  if(error.sourceUnavailable!==undefined) return error.sourceUnavailable;
  if(error.offline || error.reviewBusy || error.name==="AbortError" || error.issue?.retryAfterMs) return false;
  const status=error.status??error.issue?.status;
  return status===404 || status===410 || stream && unavailableStreamReasons.has(error.issue?.reason);
}
function retryableReview(error){
  const status=error.status??error.issue?.status;
  if(error.offline || error.reviewBusy || error.name==="AbortError") return false;
  if(error.issue?.retryAfterMs) return false;
  if(status) return [408,500,502,504].includes(status);
  return error.name==="TimeoutError" || error.message==="Page request failed" ||
    ["request_failed","request_timeout"].includes(error.issue?.reason);
}
// Stop can release a card before the underlying read finishes. Keep any
// later refusal with its original review, even across Stop and Resume.
function observeReviewLookup(item,options,heldSites=reviewTags.heldSites){
  const lookup=Promise.resolve(checkVideo(item,options));
  lookup.catch(error=>{
    const status=error.status??error.issue?.status;
    if(!heldSites || !providerRefusalStatuses.has(status)) return;
    heldSites.set(reviewSite(item),status);
    if(reviewTags.heldSites===heldSites && snapshot?.reviewRecovery)
      checkpointReviewDraft(true).catch(()=>{});
  });
  return lookup;
}
async function checkVideo(item,{signal,valid,automatic=autoEnabled(),reuse,requested,label,onQuality,fresh=false,expected,heldSites=reviewTags.heldSites}){
  const refused=heldSites?.get(reviewSite(item));
  if(refused) throw Object.assign(new Error("Site on hold"),{status:refused});
  const deadline=performance.now()+REVIEW_BUDGET_MS;
  const timeout=AbortSignal.any([signal,AbortSignal.timeout(REVIEW_BUDGET_MS)]);
  const publicPage=!item.ext && snapshot.discovery && publicVideoPage(new URL(item.url));
  const row=!fresh && !needsPageLookup(item,reuse,requested)?{input:reuse}:await readOne(item,timeout,automatic,label,valid,deadline);
  if(!valid()) throw new DOMException("Stopped","AbortError");
  const actual=row.input?inputInfo(row.input):row.info;
  if(expected && (!actual || actual.multiple || actual.id!==expected.id ||
      expected.sourceId && actual.sourceId!==expected.sourceId)) throw new Error("Item changed");
  if(fresh && (!row.input || !valid() || inputInfo(row.input)?.multiple ||
      inputInfo(row.input)?.sourceId!==item.sourceId))
    throw new Error("Could not confirm the original source page");
  if(!row.input && !reuse) return row;
  let input={...combineEvidence(row.input,reuse),requested};
  if("height" in item && publicPage) input=await bindSavedIdentity(input,item.id);
  if(fresh && (!valid() || inputInfo(input)?.id!==item.id))
    throw new Error("Could not confirm the original source page");
  if(publicPage && !row.input?.publicPage) input.fallbackPage=item.url;
  const info=inputInfo(input);
  onQuality?.(info);
  if(item.savedTags!==undefined && item.id!==info.id) throw new Error("Item changed");
  try{
    return batchChoice(input,await reviewBest(input,()=>valid() && (item.queueChoice || autoEnabled()),{deadline,preferred:item.audio}));
  }catch(error){
    if(requested && error.message===requested+"p unavailable")
      return {input,info,quality:requested,checked:false};
    throw error;
  }
}
async function retrySource(row,button){
  const item=row.retryItem,review=reviewTags,href=current;
  const held=reviewTags.heldSites;
  const site=item && reviewSite(item);
  if(!item || busy || reviewTagBusy || row.checking || !autoEnabled() || !permittedReview() ||
      !rows.includes(row)) return;
  if(held?.has(site)) return note("Retry on hold after HTTP "+held.get(site)+". Open the source to review it.","videos");
  const controller=scanning=new AbortController(),{signal}=controller;
  const valid=()=>!signal.aborted && current===href && review===reviewTags && permittedReview() &&
    autoEnabled() && rows.includes(row) && row.retryItem===item;
  const scan=$("scan"),hidden=scan.hidden,caption=scan.textContent;
  busy=row.checking=true;
  scan.hidden=false;
  scan.textContent="Cancel retry";
  button.textContent="Retrying page…";
  selection();
  try{
    const fresh=await Promise.race([observeReviewLookup(item,{signal,valid,requested:item.requested,label:item.label,
      expected:item.expected || {id:item.id},onQuality:()=>{button.textContent="Checking quality…";}}),
      new Promise(resolve=>signal.addEventListener("abort",()=>resolve(null),{once:true}))]);
    if(!valid()) return;
    if(!fresh.best || fresh.info.multiple) throw new Error("No confirmed quality. Open source and review again.");
    applyPlaylist(fresh,item.playlist);
    Object.assign(row,fresh,{quality:item.requested,checked:false,error:undefined,sourceUnavailable:false,retryItem:null,
      qualityPage:item.ext?undefined:item.url,recovered:!!row.recovery});
    matchHistory(row);
    row.checked=false;
    note("Source checked. Select this video to download.","videos");
  }catch(error){
    if(!valid()) return;
    const status=error.status??error.issue?.status;
    if(!retryableReview(error)) row.retryItem=null;
    const stage=error.issue?.stage==="media"?"Media link":error.issue?.stage==="source_list"?"Source list":"Public page";
    row.error=stage+" · "+(status?"HTTP "+status:error.message);
    row.sourceUnavailable=settledSourceFailure(error);
  }finally{
    row.checking=busy=false;
    scanning=null;
    scan.hidden=hidden;
    scan.textContent=caption;
    if(review===reviewTags && rows.includes(row) && href===location.href){
      const focused=shadow.activeElement===button;
      row.card.replaceWith(videoCard(row));
      if(focused) (row.card.querySelector(".retrySource") || row.check).focus({preventScroll:true});
      checkpointReviewDraft();
    }
    selection();
    if(location.href!==current) inspectSingle();
  }
}
async function loadDetails(row){
  if(!row.deferred || busy || !online || !$("rights").checked || !snapshot?.settings.rights ||
     current!==location.href || !rows.includes(row)) return;
  busy=true;
  scanning=new AbortController();
  $("scan").hidden=false;
  $("scan").textContent="Stop review";
  selection();
  note("Checking this video…","videos");
  try{
    const {signal}=scanning;
    const valid=()=>!signal.aborted && location.href===current && $("rights").checked && rows.includes(row);
    const fresh=await observeReviewLookup(row.deferred,{signal,valid});
    if(!valid()) return;
    applyPlaylist(fresh,row.playlistMeta);
    if(fresh.issue) return note(fresh.error,"videos");
    Object.assign(row,fresh,{checked:false,deferred:null});
    note("Details loaded. Check the video to select it.","videos");
  }catch{
    note(scanning.signal.aborted?"Stopped.":"Could not load details. Left unselected.","videos");
  }finally{
    busy=false;scanning=null;
    $("scan").hidden=mode!=="page";
    $("scan").textContent="Review again";
    if(location.href!==current) inspectSingle();
    else draw();
  }
}
function batchChoice(input,{best,stream}){
  const info=best.kind==="hls"?stream.info:input.row.info;
  const previousIds=new Set(input.row?.previousIds||[]);
  for(const s of input.streams) if(s.previousId) previousIds.add(s.previousId);
  return {input,best,info:{...info,heights:input.heights||info.heights},versions:input.row?.versions,
    previousIds:[...previousIds],alternates:input.files.filter(f=>f.url!==best.url)};
}
function reviewSite(item){
  const host=new URL(item.url).hostname;
  return Object.values(providers).find(domain=>matchesHost(host,domain)) || host;
}
function canRecheck(row){
  return row.qualityPage && row.best?.partial && row.best.height>0 && !row.quality && !row.fileChoice &&
    !row.queued && !row.checking && !row.conflict && !row.recovered;
}
async function recheckQualities(targets,controller){
  const {signal}=controller,scope=reviewTags,href=current;
  const active=()=>!signal.aborted && scope===reviewTags && current===href && location.href===href &&
    !suspended && !panel.hidden && online && autoEnabled() && $("rights").checked && snapshot?.settings.rights;
  let done=0;
  const progress=()=>note("Rechecking incomplete qualities · "+done+" of "+targets.length+" reviewed","videos");
  progress();
  const cancelled=new Promise(resolve=>signal.addEventListener("abort",()=>resolve(null),{once:true}));
  const tabEvidence=new Map();
  // Tab evidence supplements a fresh page. A delayed tab callback must not block cancellation.
  const tabs=await Promise.race([loadedVideos(null,false,tabEvidence).catch(()=>new Map()),cancelled,
    new Promise(resolve=>setTimeout(()=>resolve(new Map()),1000))]);
  const evidence=new Map(tabEvidence);
  let failures=0;
  for(const row of targets){
    if(!active()) break;
    const before=row.best,{id,sourceId}=row.info;
    const site=reviewSite({url:row.qualityPage});
    if(scope.heldSites.has(site)){
      failures++;
      continue;
    }
    const valid=()=>active() && rows.includes(row) && canRecheck(row) && row.best===before &&
      row.info.id===id && row.info.sourceId===sourceId;
    if(!valid()) continue;
    const tab=tabs.get(id);
    const reuse=evidence.get(sourceId) || (tab?.best && !tab.conflict && tab.info.sourceId===sourceId &&
      {row:tab,files:[tab.best,...tab.alternates||[]],streams:[]});
    let updated;
    try{
      updated=await Promise.race([observeReviewLookup({id,sourceId,url:row.qualityPage,title:row.info.title},
        {signal,valid,reuse,fresh:true}),cancelled]);
    }catch(error){
      if(!active()) break;
      const status=error.status??error.issue?.status;
      if(error.offline || providerRefusalStatuses.has(status))
        return "Quality recheck stopped · "+(status?"HTTP "+status:"Helper offline");
    }
    if(!valid()) continue;
    if(updated?.info.id===id && updated.info.sourceId===sourceId && !updated.info.multiple &&
       updated.best?.height>=before.height && updated.best.height<=8640){
      // Only refresh file choices. Keep this card's metadata, edits and approved route.
      const card=row.card,previousKey=exceptionKey(row),checked=row.checked;
      Object.assign(row,updated,{info:{...row.info,heights:updated.info.heights}});
      if(previousKey!==exceptionKey(row)){
        delete row.override;
        row.folderRepeat=false;
        row.explicitRepeat=false;
      }
      matchHistory(row);
      if(!checked) row.checked=false;
      card.replaceWith(videoCard(row));
      selection();
    }else failures++;
    done++;
    progress();
  }
  return "Rechecked "+done+" of "+targets.length+" incomplete qualities"+
    (failures?" · Could not verify "+failures+". Previous choices kept.":"");
}
async function recheckQuality(row){
  if(busy || reviewTagBusy || !canRecheck(row) || !rows.includes(row)) return;
  const scan=$("scan"),hidden=scan.hidden,caption=scan.textContent;
  busy=true;
  scanning=new AbortController();
  scan.hidden=false;
  scan.textContent="Cancel";
  selection();
  try{
    const message=await recheckQualities([row],scanning);
    note(scanning.signal.aborted?"Quality recheck cancelled.":message,"videos");
  }finally{
    busy=false;
    scanning=null;
    scan.hidden=hidden;
    scan.textContent=caption;
    selection();
    if(location.href!==current) inspectSingle();
  }
}
async function review(list,group=null,resume=null){
  const stage=group?.stage;
  if(!stage) autoStarted=true;
  if(!stage && !resume && overLimit(list.length,()=>review(list,group))) return;
  const controller=scanning=stage?.controller || new AbortController();
  if(!stage){
    playlistLookup=null;
    $("scan").hidden=false;
    if(!resume && !group?.previous) resetReviewTags();
    stoppedReview=null;
    busy=true;
    ++inspection;
    if(!resume){
      manualLinks();
      rows=[];draw();
    }else selection();
    $("scan").textContent="Stop review";
  }
  const report=stage?.report || (message=>note(message,"videos"));
  const retainedRows=resume && !group?new Set(rows):null;
  const started=performance.now();
  const metrics={readMs:0,networkMs:0,paceMs:0,renderMs:0,reviewRequests:0,reviewRetries:0,
    destinationChecks:0,destinationMs:0};
  if(!stage) controller.collection={metrics,started};
  let renderTimer;
  function renderSelection(){
    renderTimer=undefined;
    if(cancelled()) return;
    const render=performance.now();
    selection();
    metrics.renderMs+=performance.now()-render;
  }
  const publishRow=stage?(row,recovery)=>{
    if(recovery) row.recovery=recovery;
    matchHistory(row);
    stage.rows.push(row);
  }:row=>{
    if(resume && mergedReview && matchingReview(rows,row.info)) return;
    const render=performance.now();
    // Earlier entries can finish after a later card was shown before the stop.
    const before=rows.findIndex(other=>other.reviewOrder>row.reviewOrder);
    appendReview(row,undefined,false);
    if(before>=0 && rows.at(-1)===row){
      rows.pop();
      rows.splice(before,0,row);
      if(row.card) $("results").insertBefore(row.card,rows[before+1].card);
    }
    // Paint each card immediately. Coalesce whole-list work during fast
    // bursts but never debounce the first chance to start a download.
    if(!snapshot?.reviewRecovery || rows.length===1) selection();
    else renderTimer??=setTimeout(renderSelection,50);
    metrics.renderMs+=performance.now()-render;
  };
  // Input identity survives card removal, out-of-order completion and repeated stops.
  // Tab evidence and approval tokens are looked up afresh on each resumption.
  const state=resume || {
    href:current,list,done:new Set(),heldSites:new Map(),
    playlist:group?null:playlistMetadata(list.tags),
    pending:group?.pendingLinks || new Map(list.filter(item=>item.url).map(item=>[item,item.url])),
    issues:{streamOnly:0,multiple:0,noFile:0,missingPages:0},held:0,reused:0,skipped:0
  };
  const {done,playlist,pending,heldSites,issues}=state;
  if(stage) stage.heldSites=heldSites;
  else reviewTags.heldSites=heldSites;
  const positions=new Map(list.map((item,index)=>[item,index]));
  const playlistFiltering=!group && typeof snapshot?.settings?.skipSavedPlaylistVideos==="boolean";
  const reviewAll=!group && list.reviewAll===true;
  let previouslyDownloaded=state.previouslyDownloaded??0;
  const progressCount=()=> (done.size-previouslyDownloaded)+"/"+(list.length-previouslyDownloaded)+" reviewed";
  const mixed=group?.pendingLinks && new Set(list.filter(item=>item.url).map(reviewSite)).size>1;
  let outcome="complete",stop="",status;
  const sameSource=()=>current===state.href && location.href===state.href && $("rights").checked;
  const cancelled=()=>controller.signal.aborted || !sameSource() || (stage && !stage.active());
  const deliberatelyStopped=()=>!stage && controller.signal.reason==="stop-review" && sameSource() &&
    snapshot?.settings.rights && !suspended && !panel.hidden;
  const aborted=new Promise(resolve=>controller.signal.addEventListener("abort",()=>resolve(null),{once:true}));
  const checking=new Set(),running=new Set(),waiting=[];
  const starts=state.starts??=new Map();
  const delayMs=()=>snapshot?.settings?.reviewDelayMs??1000;
  const capacity=snapshot?.discovery && !group?.recovered?2:1;
  if(!stage && snapshot?.reviewRecovery) beginReviewDraft(state);
  let taskError;
  function launch(task){
    if(task.page) starts.set(task.site,performance.now());
    const request=task.run().catch(error=>{taskError??=error;}).finally(()=>{
      running.delete(request);
      showProgress();
    });
    running.add(request);
  }
  function due(task){
    return Math.max(task.after,task.page && starts.has(task.site)?starts.get(task.site)+delayMs():0);
  }
  report(progressCount()+" · Starting review…");
  function showProgress(){
    const first=checking.values().next().value;
    if(cancelled() || stop) return;
    if(!first){
      if(done.size<list.length) report(progressCount()+" · Preparing next video…");
      return;
    }
    const elapsed=Math.floor((performance.now()-first.started)/1000);
    report(progressCount()+" · "+first.phase+" · "+
      first.site+" · "+elapsed+" s"+(checking.size>1?" · 2 in progress":"")+
      (first.info?.author?" · "+first.info.author:""));
  }
  const tick=setInterval(showProgress,1000);
  try{
    // Individual lookups run after history filtering. A restored draft with
    // individually reviewed pages has already passed that stage.
    if(playlistFiltering && snapshot.settings.skipSavedPlaylistVideos && !reviewAll && !state.playlistHistoryComplete &&
       [...done].filter(item=>item.url).length<=previouslyDownloaded){
      const members=list.filter(item=>!done.has(item) && item.url && !item.ext && !item.collected);
      try{
        // Bound the local request size even with a high configured review limit.
        for(let start=0;start<members.length && !cancelled();start+=256){
          const batch=members.slice(start,start+256);
          const saved=await Promise.race([send({op:"playlistHistory",version:3,approved:true,
            pages:batch.map(item=>videoPageURL(item.url).href)}),aborted]);
          if(cancelled()) break;
          for(const index of saved.previouslyDownloaded){
            if(!Number.isInteger(index) || !batch[index] || done.has(batch[index])) continue;
            done.add(batch[index]);
            pending.delete(batch[index]);
            previouslyDownloaded++;
          }
          state.previouslyDownloaded=previouslyDownloaded;
        }
      }catch(error){
        if(!cancelled()){
          if(!suspended && !panel.hidden && snapshot?.settings.rights){
            state.group=null;
            stoppedReview=state;
          }
          throw error;
        }
      }
      state.playlistHistoryComplete=!cancelled();
    }
    const todo=list.filter(item=>!done.has(item));
    const evidence=group?.evidence || new Map(),labels=group?.labels || new Map();
    const loaded=group?.loaded || (todo.length && !cancelled() && (group || location.protocol==="https:")?
      await Promise.race([loadedVideos(null,false,evidence,labels).catch(()=>new Map()),aborted]):new Map());
    metrics.readMs=performance.now()-started;
    let cursor=0;
    while(cursor<todo.length || waiting.length || running.size){
      if(taskError) throw taskError;
      if(stop || cancelled()) break;
      if(running.size>=capacity){
        await Promise.race(running);
        continue;
      }
      const now=performance.now();
      const next=waiting.findIndex(task=>heldSites.has(task.site) || due(task)<=now);
      if(next>=0){
        launch(waiting.splice(next,1)[0]);
        continue;
      }
      if(cursor===todo.length){
        if(!waiting.length){await Promise.race(running);continue;}
        const delay=waiting.reduce((min,task)=>Math.min(min,due(task)-now),Infinity);
        let timer;
        await Promise.race([...running,aborted,new Promise(resolve=>{timer=setTimeout(resolve,delay);})]);
        clearTimeout(timer);
        metrics.paceMs+=performance.now()-now;
        continue;
      }
      const item=todo[cursor++];
      const publish=(row,recovery)=>{
        done.add(item);
        if(row){
          row.reviewOrder=positions.get(item);
          publishRow(row,recovery);
        }
        if(!stage && snapshot?.reviewRecovery) checkpointReviewDraft();
      };
      if(item.collected){
        const fresh=resume?matchingReview([...loaded.values()],item.collected.info):item.collected;
        publish(fresh?.best && !rows.some(row=>row.info.id===fresh.info.id)?fresh:null);
        continue;
      }
      if(!group?.recovered) item.id=await pageId(item.url,"",item.ext?false:undefined);
      if(stop || cancelled()) break;
      let site=item.url && reviewSite(item);
      if(heldSites.has(site)){
        publish({info:item,checked:false,reviewPage:item.url,
          error:"Skipped · "+site+" returned HTTP "+heldSites.get(site)+" earlier in this review"});
        state.held++;
        continue;
      }
      const expectedPage=item.url||snapshot?.pendingSources?.[item.id]?.sourcePage;
      let cached=loaded.get(item.id);
      if(cached?.conflict) cached=[...loaded.values()].find(row=>row.info.id===item.id && row.recoveryPage===expectedPage);
      const kept=group?.previous?.find(row=>row.tabPage===item.url);
      if(kept && performance.now()-kept.best?.checkedAt<snapshot.reviewSeconds*1000 &&
          (!cached?.best || kept.input?.files.some(f=>f.url===cached.best.url))){
        if(!kept.error && !excludedTabRow(kept)){
          publish({...kept,sourceTab:cached?.sourceTab,sources:cached?.sources||[]});
          pending.delete(item);state.reused++;continue;
        }
      }
      const savedChoice=group?.recovered?{...item,url:await knownRecoveryPage(item,cached)}:undefined;
      if(cancelled()) break;
      const retained=group?.recovered && snapshot.pendingSources?.[item.id];
      const rediscover=savedChoice?.url?.startsWith("https://") && snapshot.discovery && !retained?.multiple;
      if(rediscover){item.url=savedChoice.url;site=reviewSite(item);}
      const exactRetained=retained?.sourcePage && retained.sourcePage===cached?.recoveryPage &&
        retained.sourceId===cached.info.sourceId;
      if(group?.recovered && !rediscover && cached?.best && (item.url || webId(item.id) || exactRetained) &&
          (!retained?.sourceId || retained.sourceId===cached.info.sourceId)){
        // Recovery carries a quality choice, never a fresh tab closure request.
        const restored={...cached,recovered:true,quality:item.fixedQuality===false?null:item.height,
          checked:false,sourceTab:undefined,sources:[]};
        applyPlaylist(restored,item.playlistMeta);
        publish(restored,savedChoice);
        pending.delete(item);
        state.reused++;continue;
      }
      if(group?.recovered && !item.url){
        publish({info:{...item,title:cached?.info?.title||item.title},checked:false,error:
          savedChoice.url?"Open the source page and review the video there.":
          item.unnamed && !cached?.info?.title?
            "Original title and page were not retained. You can forget this saved choice.":
            "Open TubePocket on the original video tab and review the saved queue again."},savedChoice);
        continue;
      }
      // Pasted links lack Firefox tab/group IDs. Only link an unambiguous exact page.
      const matches=cached?.sources.filter(s=>s.page===item.url)||[];
      const exact=cached?.recoveryPage===item.url && (!cached?.info.sourcePage || cached.info.sourcePage===item.url);
      const sources=exact && matches.length===1 && matches[0].token===cached.sourceTab?matches:[];
      const sourceTab=sources[0]?.token;
      const automatic=autoEnabled() && (!group?.recovered || rediscover);
      const reuse=!reviewAll && automatic && !item.ext && (evidence.get((await sourceFields(item.url)).sourceId) || (exact && cached.best &&
        {row:cached,files:[cached.best,...cached.alternates||[]],streams:[]}));
      if(stop || cancelled()) break;
      if(!reviewAll && !group?.recovered && !automatic && cached?.best?.height && (!group?.pendingLinks || exact)){
        publish({...cached,sourceTab,sources});
        pending.delete(item);
        state.reused++;
        continue;
      }
      const prior=snapshot?.qualityHistory?.[item.id];
      if(!reviewAll && !playlistFiltering && !group?.recovered && !reuse && Object.hasOwn(snapshot?.seen||{},item.id) &&
          (!Number.isInteger(prior?.highest) || prior.unknown || prior.ambiguous)){
        publish({info:{id:item.id,title:item.title},deferred:item,playlistMeta:playlist,checked:false,sourceTab,sources},savedChoice);
        pending.delete(item);
        state.skipped++;
        continue;
      }
      const requested=group?.recovered && item.fixedQuality!==false?item.height:kept?.quality;
      const page=!item.ext && (!reuse || needsPageLookup(item,reuse,requested));
      const task={site,page,after:0,run:checkItem};
      let previous;
      async function checkItem(){
        if(heldSites.has(site)){
          state.held++;
          publish({info:item,checked:false,reviewPage:item.url,
            error:"Skipped · "+site+" returned HTTP "+heldSites.get(site)+" earlier in this review"},savedChoice);
          return;
        }
        const valid=()=>!stop && !cancelled() && !heldSites.has(site) && snapshot?.settings?.rights!==false;
        let row;
        const progress={site:new URL(item.url).hostname,started:performance.now(),phase:previous?"Retrying source":"Reading page"};
        checking.add(progress);
        showProgress();
        try {
          const lookup=observeReviewLookup(item,{signal:controller.signal,valid,
            automatic,reuse,requested,expected:previous?.info,
            label:labels.get(item.url),onQuality(info){
              progress.phase="Checking quality";
              progress.info=info;
              showProgress();
            }},heldSites);
          row=await Promise.race([lookup,aborted]);
        } catch(error){
          const http=error.status??error.issue?.status;
          if(stop || cancelled()) return;
          const transient=retryableReview(error);
          if(transient && !previous && valid()){
            previous={info:progress.info};
            const backoff=Math.floor(Math.random()*1000);
            task.after=performance.now()+backoff;
            metrics.reviewRetries++;
            console.debug("TubePocket","Transient source failure · retry 1 in "+backoff+" ms");
            waiting.push(task);
            return;
          }
          const known=["Page request failed","Redirect not followed","Could not safely resolve the saved page",
            "Expected HTML","Oversized page","Item changed"];
          const timeout=error.name==="TimeoutError" || error.issue?.reason==="request_timeout";
          const why=http?"HTTP "+http:timeout?"Page timed out":error.offline?"Helper offline":
            error.reviewBusy || known.includes(error.message)?error.message:"Could not read page";
          const help=group?.recovered && !http?". Open TubePocket on the original tab and review the saved queue again.":"";
          const info=progress.info || item;
          const missing=http===410?"gone":http===404?"not found":"";
          const stage=({page:"Public page",source_list:"Source list",media:"Media link"})[error.issue?.stage] ||
            (error.issue?.sourcePageFailed || (!progress.info && !error.issue && !item.ext)?"Public page":
              progress.info?"Media link":"Source list");
          const message=timeout?stage+" timed out":http?stage+(missing?" "+missing:"")+" · "+why:
            error.issue?.stage?(error.message.startsWith(stage)?error.message:stage+" · "+error.message):why+help;
          const retryItem=transient && valid()?{...item,requested,label:labels.get(item.url),
            expected:progress.info || previous?.info,playlist:group?.recovered?item.playlistMeta:playlist}:undefined;
          publish({info,checked:false,error:message,reviewPage:item.url,retryItem,
            sourceUnavailable:settledSourceFailure(error)},savedChoice);
          // Never keep requesting a site after a denial. Independent sites in
          // a mixed collection can still finish without retrying that provider.
          if(mixed && http && !missing){
            issues.missingPages++;
            return;
          }
          if(transient || error.issue?.reason==="server_wait" || http===404 || http===410 || (!http && !error.offline && (group?.pendingLinks || group?.recovered || !group))){
            issues.missingPages++;
            return;
          }
          stop=why;
          status=http;
          outcome=status?"http_error":timeout?"timeout":"unavailable";
          return;
        } finally {
          checking.delete(progress);
          metrics.networkMs+=performance.now()-progress.started;
        }
        if(stop || cancelled()) return;
        if(reuse) state.reused++;
        applyPlaylist(row,group?.recovered?item.playlistMeta:playlist);
        if(group?.recovered){
          if(row.info.id!==item.id || retained?.sourceId && row.info.sourceId!==retained.sourceId){
            publish({info:item,checked:false,error:"Source identity changed. Review the original page."},savedChoice);
            issues.missingPages++;return;
          }
          row.recovered=true;
          row.quality=item.fixedQuality===false?null:item.height;
        }
        if(row.issue) issues[row.issue]++;
        if(!group?.recovered && !item.ext && row.input && row.info.sourceId && !row.info.multiple)
          row.qualityPage=item.url;
        const supported=!row.issue && row.best?.height>0 && row.best.height<=8640;
        const linked=!group?.recovered && row.info.id===cached?.info.id;
        if(kept && kept.info.id===row.info.id && kept.info.sourceId===row.info.sourceId){
          for(const key of ["quality","expanded","showName","showTags","override","explicitRepeat","comparison","saved","queued","dismissedPrior"])
            row[key]=kept[key];
        }
        if(group?.tabs && excludedTabRow(row)) return publish(null);
        publish({...row,reviewPage:row.error?item.url:undefined,tabPage:group?.tabs?item.url:undefined,checked:supported && !group?.recovered && (!group?.previous || !!kept?.checked),
          sourceTab:linked?sourceTab:undefined,sources:linked?sources:[]},savedChoice);
        if(supported) pending.delete(item);
      }
      if(due(task)>performance.now()) waiting.push(task);
      else launch(task);
    }
    await Promise.all(running);
    if(taskError) throw taskError;
    if(stage) stage.rows.sort((a,b)=>a.reviewOrder-b.reviewOrder);
    if(renderTimer!==undefined){
      clearTimeout(renderTimer);
      renderSelection();
    }
    let rechecked="";
    if(!group && !stop && !cancelled() && autoEnabled()){
      const incomplete=rows.filter(row=>!retainedRows?.has(row) && canRecheck(row) && !row.input?.fallbackDone && !meetsMinimum(row.best));
      if(incomplete.length){
        $("scan").textContent="Cancel";
        rechecked=" · "+await recheckQualities(incomplete,controller);
      }
    }
    const reviewed=done.size-previouslyDownloaded,eligibleTotal=list.length-previouslyDownloaded,{reused,held,skipped}=state;
    const summary=group?.recovered?" saved choices":group?" group links · "+reused+" reused · "+group.duplicates+" duplicate"+(group.duplicates===1?"":"s")+" · "+group.ignored+" ignored"+group.ignoredSummary
      :list.reported!=null && list.reported!==list.length?" retrieved · "+list.reported+" reported by the playlist.":" loaded links.";
    if(cancelled()) outcome="cancelled";
    const event=group?.recovered?"review_pending":group?"review_group":"review_playlist";
    if(snapshot?.reviewDiagnostics) recordDebug(debugSession,event,{
      outcome,status,reviewed,total:list.length,reused,skipped:skipped+previouslyDownloaded,...issues,
      elapsedMs:Math.round(performance.now()-started),
      ...(snapshot.reviewRecovery?Object.fromEntries(Object.entries(metrics).map(([field,value])=>[field,Math.round(value)])):{})
    });
    const individual=issues.streamOnly+issues.multiple+issues.noFile;
    const counts=previouslyDownloaded?eligibleTotal+" to review · "+previouslyDownloaded+" previously downloaded"+
      (eligibleTotal?" · Reviewed "+reviewed+" of "+eligibleTotal:""):"Reviewed "+reviewed+" of "+list.length+summary;
    const reported=previouslyDownloaded && list.reported!=null && list.reported!==list.length?
      " · "+list.reported+" reported by the playlist":"";
    const message=counts+reported+(list.partial?" · Could not read the next playlist page":"")+(skipped?" · "+skipped+" saved lookups skipped":"")+
      (individual?" · "+individual+" to review individually":"")+
      (issues.missingPages?" · "+issues.missingPages+" unavailable":"")+
      (held?" · "+held+" skipped after a site stopped responding or refused requests":"")+
      rechecked+(stop?" · Stopped at "+reviewed+" of "+eligibleTotal+" ("+stop+")":outcome==="cancelled"?" · Cancelled":"");
    if(stage) Object.assign(stage,{summary:message,complete:outcome==="complete"});
    else if(!stop && done.size<list.length && deliberatelyStopped()){
      if(group){
        const {tabs,pasted,duplicates,ignored,ignoredSummary,pendingLinks,linkIssues,previous}=group;
        state.group={tabs,pasted,duplicates,ignored,ignoredSummary,pendingLinks,linkIssues,previous};
      }else state.group=null;
      stoppedReview=state;
      report("");
    }else if(current===state.href && location.href===current) report(message);
  } catch(error){
    controller.abort();
    await Promise.all(running);
    throw error;
  } finally {
    clearInterval(tick);
    if(renderTimer!==undefined) clearTimeout(renderTimer);
    if(!stage || !group.recovered) scanning=null;
    // String keys describe rejected links. Unfinished inputs remain outside the results.
    const visible=!stage && stoppedReview===state?[...pending].filter(([item])=>done.has(item) || typeof item==="string"):pending;
    const links=pendingReviewLinks(visible,group?.linkIssues);
    if(stage) stage.links=links;
    else{
      if(!suspended && sameSource()) manualLinks(links,!!resume);
      busy=submitting;$("scan").hidden=!!group || !!stoppedReview;$("scan").textContent="Review again";selection();
      if(snapshot?.reviewRecovery) checkpointReviewDraft(true).catch(()=>{});
      if(location.href!==current) inspectSingle();
    }
  }
}
click($("save"),()=>{
  if(reviewFilter==="upgrades") return reviewUpgrades();
  if(!snapshot.reviewRecovery || snapshot.candidateInspection===undefined || reviewDraft.active?.submissions.size || unconfirmedReviews.has(reviewTags))
    return submit(streamPicked());
  if(streamPicked()?requestReady(hlsRow):selection().length) return submit(streamPicked());
});
const providerRefusalStatuses=new Set([401,403,407,429,451,503]);
const reviewDraftVersion=1;
function safeDraftSource(page){
  const source=page && safeRecoveryPage(page);
  return source && !source.startsWith("http://[::1]")?source:undefined;
}
function draftText(value,limit){
  if(typeof value!=="string" || value.length>limit ||
     /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]|:\/\/|\/\/[a-z0-9.-]+\/|<[/!a-z][^>]*>/i.test(value) ||
     /\b(?:https?|ftp)(?::|%3a)(?:[/\\]|%2f)|\b[\w.-]+:[^\s@]+@[\w.-]+/i.test(value) ||
     /\[\s*(?:[{["']|-?\d+\s*,)|{\s*["']?[A-Za-z0-9_ -]+["']?\s*:|\b(?:blob|data|javascript):/i.test(value) ||
     /\b(?:authorization|cookie|bearer|token|password|secret|signature|api[_-]?key|session(?:id)?)\s*[:=]|\bBearer\s+\S+|\S+[?&][^ ]+=\S+/i.test(value))
    return;
  const text=tidy(value,limit);
  if(text && !/[\ud800-\udfff]/u.test(text) && !/^[A-Za-z0-9_-]{40,}$/.test(text)) return text;
}
function draftTags(tags){
  return tags?[...tags].map(tag=>draftText(tag,100)).filter(Boolean):undefined;
}
function draftPath(path){
  return typeof path==="string" && path.startsWith("/") && !path.includes("://") && !path.includes("\0")?path:undefined;
}
function draftQuality(value){
  return Number.isInteger(value) && value>0 && value<=8640?value:undefined;
}
function draftRow(row){
  const {info}=row;
  const sourcePage=[info.sourcePage,row.qualityPage,row.reviewPage,row.tabPage].map(safeDraftSource).find(Boolean);
  const checked=!!(row.draftHeight!==undefined?row.draftSelection:row.checked);
  const sourceUnavailable=!checked && row.sourceUnavailable===true;
  return {info:{id:info.id,sourceId:info.sourceId,sourcePage,
    title:draftText(info.title,500)||"Untitled",author:draftText(info.author,500),site:draftText(info.site,255),
    duration:draftText(info.duration,64),tags:draftTags(row.recovery?.savedTags??info.tags),
    heights:info.heights?.map(draftQuality).filter(Boolean),
    multiple:info.multiple===true,sourceWithheld:info.sourceWithheld===true,playlist:draftText(info.playlist,320)},
    height:draftQuality(row.best?.height??row.draftHeight),quality:draftQuality(row.quality),
    checked,
    ignored:!!row.ignoreFolderMatches,destination:draftPath(row.route?.selected?.path??row.draftDestination),
    error:!!row.error || sourceUnavailable,sourceUnavailable:sourceUnavailable || undefined};
}
function draftInput(item,done){
  const info=item.collected?.info || item;
  return {sourcePage:item.ext?undefined:safeDraftSource(info.sourcePage || item.url),id:info.id,
    title:draftText(info.title,500),height:draftQuality(item.height),fixedQuality:item.fixedQuality,done};
}
function draftTagEdits(entries){
  return [...entries].map(([key,{tags,edit,omitted,removed,base}])=>[key,{
    tags:draftTags(tags),base:draftTags(base),edit:edit?{mode:edit.mode,tags:draftTags(edit.tags)}:undefined,
    omitted:draftTags(omitted),removed:draftTags(removed)
  }]);
}
function restoreDraftTagEdits(entries){
  return new Map(entries.map(([key,{tags,edit,omitted,removed,base}])=>[key,{tags,edit,base,
    omitted:omitted?new Set(omitted):undefined,removed:removed?new Set(removed):undefined}]));
}
function draftProviderRefusals(heldSites){
  if(!heldSites?.size) return;
  return Object.entries(providers).flatMap(([label,domain])=>{
    const status=heldSites.get(domain);
    return providerRefusalStatuses.has(status)?[[label,status]]:[];
  });
}
function reviewDraftValue(active){
  const {state,submissions,accepted}=active;
  const draftRows=new Map(displayedRows().filter(row=>row.info?.id && !accepted.has(tagKey(row)))
    .map(row=>[tagKey(row),draftRow(row)]));
  if(latestDismissal){
    const {rows,streamRow}=latestDismissal;
    for(const row of [...rows,streamRow]){
      if(row?.info?.id && !accepted.has(tagKey(row))) draftRows.set(tagKey(row),draftRow(row));
    }
  }
  const playlist=state?.playlist;
  // Card source pages are saved with their rows. Save safe standalone links once.
  const attentionPages=attentionLinksValue().entries.map(([url])=>safeDraftSource(url)).filter(Boolean);
  return {version:reviewDraftVersion,id:active.id,sourcePage:active.sourcePage,mode,merged:mergedReview,
    inProgress:!!state && state.done.size<state.list.length,reported:state?.list.reported,partial:!!state?.list.partial,
    previouslyDownloaded:mode==="page"?state?.previouslyDownloaded:undefined,
    reviewAll:mode==="page"?state?.list.reviewAll:undefined,
    playlist:playlist?{title:draftText(playlist.title,320),tags:draftTags(playlist.tags)}:undefined,
    refused:draftProviderRefusals(state?.heldSites || reviewTags.heldSites),items:state?.list.map(item=>draftInput(item,state.done.has(item)))||[],rows:[...draftRows.values()],
    dismissed:[...dismissedReviewKeys],submitted:[...new Set([...submittedTabs,...accepted])],
    attentionPages:attentionPages.length?[...new Set(attentionPages)]:undefined,
    batchTags:draftTagEdits(reviewTags.batch),itemTags:draftTagEdits(reviewTags.items),
    upgrades:[...reviewUpgradeChoices].map(([key,{selected,copies}])=>({key,selected,
      copies:copies.filter(copy=>draftPath(copy.path)).map(({path,selected})=>({path,selected}))})),
    submissions:[...submissions].map(([id,keys])=>({id,keys}))};
}
function reviewDraftBlocks(){
  return !privateWindow() && !!(reviewDraft.pending?.version===reviewDraftVersion ||
    !reviewDraft.loaded && snapshot?.settings.rights);
}
function reviewDraftControls(){
  const {pending,error}=reviewDraft;
  $("savedReviewDraft").hidden=!pending && !error;
  const compatible=pending?.version===reviewDraftVersion;
  const remaining=compatible?pending.items.filter(item=>!item.done).length:0;
  const text=error || (compatible?
    "Saved review · "+pending.rows.length+" videos"+(remaining?" · "+remaining+" remaining":""):
    "This review draft needs a newer version of TubePocket.");
  if($("reviewDraftStatus").textContent!==text) $("reviewDraftStatus").textContent=text;
  const locked=busy || reviewTagBusy || !online || !snapshot?.settings.rights || !$("rights").checked;
  $("resumeReviewDraft").hidden=$("discardReviewDraft").hidden=!compatible;
  $("resumeReviewDraft").disabled=$("discardReviewDraft").disabled=locked;
  $("refreshDraftSources").hidden=!rows.some(row=>row.draftSelection && row.deferred);
  $("refreshDraftSources").disabled=locked;
}
function loadReviewDraft(){
  if(privateWindow() || reviewDraft.loaded || reviewDraft.loading || !snapshot?.settings.rights) return;
  const href=current,revision=snapshot.reviewDraftRevision;
  const pending=reviewDraft.loading=reviewDraft.write.catch(()=>{}).then(()=>send({op:"reviewDraft"}));
  pending.then(reply=>{
    if(reviewDraft.loading!==pending || current!==href) return;
    if(reviewDraft.active) return;
    if(snapshot.reviewDraftRevision!==revision && reply.revision!==snapshot.reviewDraftRevision){
      // Another tab wrote while the initial draft request was in flight.
      reviewDraft.loading=null;
      return loadReviewDraft();
    }
    Object.assign(reviewDraft,{loaded:true,revision:reply.revision,pending:reply.draft,error:"",unavailable:false});
    selection();
    autoReview();
  }).catch(error=>{
    if(reviewDraft.loading!==pending || current!==href) return;
    if(error.offline){
      reviewDraft.error="Checking the saved review again when the helper reconnects.";
      reviewDraftControls();
      return;
    }
    Object.assign(reviewDraft,{loaded:true,unavailable:true,
      error:error.message+" New reviews can proceed without draft saving."});
    selection();
    autoReview();
  }).finally(()=>{
    if(reviewDraft.loading===pending) reviewDraft.loading=null;
  });
}
function beginReviewDraft(state){
  if(!snapshot?.reviewRecovery || privateWindow() || !reviewDraft.loaded || reviewDraft.unavailable ||
     reviewDraft.pending || reviewDraftBlocks()) return;
  if(!reviewDraft.active || reviewDraft.active.href!==current){
    reviewDraft.active={id:newPageToken(),href:current,sourcePage:safeDraftSource(current),
      submissions:new Map(),accepted:new Set()};
  }
  if(state) reviewDraft.active.state=state;
  checkpointReviewDraft();
}
function checkpointReviewDraft(immediate=false){
  const active=reviewDraft.active;
  if(!active || active.href!==current) return Promise.resolve();
  if(!immediate){
    if(reviewDraft.timer===undefined) reviewDraft.timer=setTimeout(()=>{
      checkpointReviewDraft(true).catch(()=>{});
    },750);
    return Promise.resolve();
  }
  clearTimeout(reviewDraft.timer);
  reviewDraft.timer=undefined;
  const value=reviewDraftValue(active);
  const draft=value.rows.length || value.inProgress || value.submissions.length || value.attentionPages?.length?value:null;
  const payload=JSON.stringify(draft);
  const pending=reviewDraft.write.catch(()=>{}).then(async()=>{
    if(active.saved===payload) return;
    const {revision}=await send({op:"saveReviewDraft",revision:reviewDraft.revision,draft});
    reviewDraft.revision=revision;
    active.saved=payload;
    reviewDraft.error="";
  });
  reviewDraft.write=pending;
  return pending.catch(error=>{
    reviewDraft.error="Could not save this review draft. "+error.message;
    reviewDraftControls();
    throw error;
  });
}
function leaveReviewDraft(){
  checkpointReviewDraft(true).catch(()=>{});
  reviewDraft.active=reviewDraft.pending=reviewDraft.loading=null;
  reviewDraft.loaded=reviewDraft.unavailable=false;
}
function restoreDraftRow(saved){
  const {info,height,quality,checked,ignored,destination,error,sourceUnavailable}=saved;
  // Persisted choices have no source, destination or removal capability.
  if(sourceUnavailable===true && error===true && !checked)
    return {info,checked:false,ignoreFolderMatches:ignored,inspections:new Map(),recovered:true,
      reviewPage:info.sourcePage,error:"Source was unavailable in the last check.",sourceUnavailable:true};
  return {info,quality,checked:false,draftHeight:height??0,draftSelection:checked,draftDestination:destination,
    ignoreFolderMatches:ignored,inspections:new Map(),recovered:true,
    deferred:info.sourcePage?{id:info.id,sourceId:info.sourceId,url:info.sourcePage,title:info.title}:undefined,
    error:info.sourcePage?undefined:error?"Previous source check did not complete":"Open the original source page to review this video"};
}
function restoreDraftProgress(draft){
  const list=draft.items.map(item=>({url:item.sourcePage,id:item.id,title:item.title,
    ...(item.height!==undefined?{height:item.height,fixedQuality:item.fixedQuality}:{})}));
  list.reported=draft.reported;
  list.partial=draft.partial;
  list.reviewAll=draft.reviewAll;
  const done=new Set(list.filter((item,i)=>draft.items[i].done || !item.url));
  const pending=new Map(list.filter(item=>!done.has(item)).map(item=>[item,item.url]));
  const group=draft.mode==="page"?null:{tabs:draft.mode==="tabs",recovered:draft.mode==="saved",
    pendingLinks:pending,ignored:0,duplicates:0,ignoredSummary:""};
  const heldSites=new Map();
  for(const [label,status] of draft.refused||[]){
    if(Object.hasOwn(providers,label) && providerRefusalStatuses.has(status)) heldSites.set(providers[label],status);
  }
  return {href:current,group,list,done,heldSites,playlist:draft.playlist,pending,restored:true,
    previouslyDownloaded:draft.previouslyDownloaded,
    issues:{streamOnly:0,multiple:0,noFile:0,missingPages:0},held:0,reused:0,skipped:0};
}
function draftReceiptKeys(submissions,receipts){
  const accepted=new Set();
  for(const {id,keys} of submissions){
    const entries=receipts?.[id]?.accepted;
    if(!Array.isArray(entries)) continue;
    const receipt=acceptedRows({accepted:entries,added:entries.map(entry=>entry?.ticket)},keys);
    if(receipt) for(const {index} of receipt) accepted.add(keys[index]);
  }
  return accepted;
}
async function reviewSubmissionReceipts(submissions,active){
  const receipts={};
  for(let start=0;start<submissions.length;start+=64){
    const submissionIds=submissions.slice(start,start+64).map(item=>item.id);
    Object.assign(receipts,(await send({op:"reviewReceipt",submissionIds})).receipts);
    if(!active()) return;
  }
  return receipts;
}
async function resumeReviewDraft(){
  const draft=reviewDraft.pending,href=current;
  const active=()=>reviewDraft.pending===draft && draft?.version===reviewDraftVersion && !busy &&
    current===href && current===location.href && !suspended && online && $("rights").checked && snapshot.settings.rights;
  if(!active()) return;
  const submissions=draft.submissions||[];
  const receipts=await reviewSubmissionReceipts(submissions,active);
  if(!receipts || !active()) return;
  const accepted=draftReceiptKeys(submissions,receipts),state=restoreDraftProgress(draft);
  resetReviewTags();
  reviewDraft.pending=null;
  reviewDraft.active={id:draft.id,sourcePage:draft.sourcePage,href,state,submissions:new Map(),accepted};
  reviewTags.heldSites=state.heldSites;
  mode=draft.mode;
  autoStarted=true;
  mergedReview=draft.merged || mode==="page";
  reviewTags.batch=restoreDraftTagEdits(draft.batchTags||[]);
  reviewTags.items=restoreDraftTagEdits(draft.itemTags||[]);
  for(const key of draft.dismissed||[]) dismissedReviewKeys.add(key);
  for(const key of [...draft.submitted||[],...accepted]) submittedTabs.add(key);
  for(const {key,selected,copies} of draft.upgrades||[]) reviewUpgradeChoices.set(key,{selected,copies});
  const byPage=new Map(),byId=new Map();
  state.list.forEach(({url,id},index)=>{
    if(url) byPage.set(url,index);
    if(id) byId.set(id,index);
  });
  const pending=new Map((snapshot.pending||[]).map(item=>[item.id,item]));
  const admitted=mode==="saved" && !draft.merged?admittedChoices(snapshot):null;
  const restored=draft.rows.filter(saved=>{
    const key=tagKey(saved);
    return !submittedTabs.has(key) && !admitted?.has(saved.info.id);
  }).map(saved=>{
    const row=restoreDraftRow(saved);
    // Use the helper's saved choices only for the same source. Display tags
    // from a draft cannot establish a saved edit or grant removal authority.
    const {id,sourceId,sourcePage}=row.info,source=snapshot.pendingSources?.[id];
    if(mode==="saved" && pending.has(id) && sourceId && source?.sourceId===sourceId && !source.multiple &&
       (!source.sourcePage || source.sourcePage===sourcePage)){
      row.recovery={...pending.get(id),url:sourcePage,...snapshot.pendingPreferences?.[id],
        recoveryKey:snapshot.pendingKeys?.[id],savedTags:snapshot.pendingTags?.[id]};
      if(row.deferred) row.deferred.height=row.recovery.height;
      applyPlaylist(row,row.recovery.playlistMeta);
    }
    row.reviewOrder=byPage.get(saved.info.sourcePage)??byId.get(saved.info.id);
    return row;
  }).sort((a,b)=>(a.reviewOrder??Infinity)-(b.reviewOrder??Infinity));
  rows=restored.filter(row=>!dismissedReviewKeys.has(tagKey(row)));
  const dismissed=restored.filter(row=>dismissedReviewKeys.has(tagKey(row)));
  if(dismissed.length) latestDismissal={rows:dismissed,order:restored.map(tagKey)};
  for(const row of dismissed) if(row.sourceUnavailable)
    unavailableReviewPages.set(tagKey(row),new Set(attentionRowPages(row)));
  manualLinks((draft.attentionPages||[]).map(page=>[page,{page,reason:"This source still needs review."}]));
  const unavailable=draft.items.filter(item=>!item.done && !item.sourcePage).length;
  const missing=submissions.filter(({id})=>!Object.hasOwn(receipts,id)).length;
  stoppedReview=draft.inProgress && state.done.size<state.list.length?state:null;
  draw();
  await checkpointReviewDraft(true);
  note(["Review restored",accepted.size && accepted.size+" confirmed queued",
    unavailable && unavailable+" source addresses unavailable",missing && "Check Queue and Completed for submissions without a receipt",
    rows.some(needsUpgradeSource)?
      "Choose Review remaining upgrades to recheck the remaining videos and confirm your selection.":
      "Recheck source quality before downloading restored videos"].filter(Boolean).join(" · "),"videos");
}
click($("resumeReviewDraft"),resumeReviewDraft);
click($("discardReviewDraft"),async()=>{
  const saved=reviewDraft.pending;
  if(saved?.version!==reviewDraftVersion || busy || !online || !$("rights").checked) return;
  if(!confirm("Discard this review draft and its saved choices?")) return;
  await reviewDraft.write.catch(()=>{});
  if(reviewDraft.pending!==saved) return;
  const {revision}=await send({op:"saveReviewDraft",revision:reviewDraft.revision,draft:null});
  Object.assign(reviewDraft,{revision,pending:null,error:""});
  selection();
  autoReview();
});
async function refreshDraftSources(targets=rows.filter(row=>row.draftSelection && row.deferred),individual=false){
  if(!targets.length || busy || reviewTagBusy || !online || !snapshot.settings.rights || !$("rights").checked) return;
  const review=reviewTags,href=current;
  const controller=scanning=new AbortController(),{signal}=controller;
  const stop=new Promise(resolve=>signal.addEventListener("abort",()=>resolve(null),{once:true}));
  const active=()=>!signal.aborted && review===reviewTags && current===href && href===location.href &&
    !suspended && online && snapshot.settings.rights && $("rights").checked;
  const scan=$("scan"),hidden=scan.hidden,caption=scan.textContent;
  busy=true;
  scan.hidden=false;
  scan.textContent="Stop review";
  const heldSites=reviewDraft.active?.state?.heldSites || reviewTags.heldSites;
  let attempted=0,checked=0,held=0;
  selection();
  try{
    for(const row of targets){
      const valid=()=>active() && rows.includes(row) && !!row.deferred;
      if(!valid()) break;
      const site=reviewSite(row.deferred);
      if(heldSites.has(site)){
        held++;
        continue;
      }
      if(!valid()) break;
      note("Rechecking source qualities · "+(++attempted)+" of "+targets.length,"videos");
      let fresh;
      try{
        fresh=await Promise.race([stop,observeReviewLookup(row.deferred,{signal,valid,fresh:true,requested:row.quality},heldSites)]);
      }catch(error){
        const status=error.status??error.issue?.status;
        if(error.offline) break;
        if(valid() && providerRefusalStatuses.has(status)) held++;
      }
      if(!valid()) break;
      if(!fresh?.best || fresh.info.id!==row.info.id || fresh.info.sourceId!==row.info.sourceId) continue;
      const card=row.card,checkedBefore=row.draftSelection;
      Object.assign(row,fresh,{info:{...fresh.info,...row.info,heights:fresh.info.heights},deferred:null,error:undefined});
      delete row.draftHeight;
      delete row.draftSelection;
      matchHistory(row);
      row.checked=checkedBefore && (!row.saved || row.upgrade) && eligible(row);
      card?.replaceWith(videoCard(row));
      checked++;
    }
    if(active()) note("Source quality checked for "+checked+" of "+targets.length+" videos. "+
      (held?held+" on hold after a site refused access. Check individual videos later.":"Review the selection before downloading."),"videos");
    return active();
  }finally{
    busy=false;
    scanning=null;
    scan.hidden=hidden;
    scan.textContent=caption;
    selection();
    checkpointReviewDraft();
    if(location.href!==current) inspectSingle();
  }
}
click($("refreshDraftSources"),()=>refreshDraftSources());
function snapshotReviewEdit(event){
  if(!event.isTrusted || !snapshot?.reviewRecovery || event.target.closest(".resumeDialog,#resumeSaved")) return;
  if(!reviewDraft.active && event.target.closest("#results,#reviewTags,.upgradeDialog") && !busy)
    beginReviewDraft();
  checkpointReviewDraft();
}
shadow.addEventListener("change",snapshotReviewEdit);
shadow.addEventListener("click",snapshotReviewEdit);
async function checkpointSubmission(batch){
  const active=reviewDraft.active;
  if(!active || active.href!==current) return;
  const id=newPageToken();
  active.submissions.set(id,batch.map(tagKey));
  try{
    await checkpointReviewDraft(true);
    return id;
  }catch(error){
    active.submissions.delete(id);
    throw error;
  }
}
function finishDraftSubmission(id,receipt){
  const active=reviewDraft.active,keys=active?.submissions.get(id);
  if(!keys) return;
  active.submissions.delete(id);
  if(receipt) for(const {index} of receipt) active.accepted.add(keys[index]);
  checkpointReviewDraft();
}
async function reconcileActiveDraft(){
  const active=reviewDraft.active;
  if(!active?.submissions.size) return;
  const submissions=[...active.submissions].map(([id,keys])=>({id,keys}));
  const receipts=await reviewSubmissionReceipts(submissions,()=>reviewDraft.active===active &&
    active.href===current && current===location.href);
  if(!receipts) return;
  const accepted=draftReceiptKeys(submissions,receipts),cards=rows;
  removeAcceptedRows(cards,cards.flatMap((row,index)=>accepted.has(tagKey(row))?[{index}]:[]));
  for(const key of accepted) active.accepted.add(key);
  active.submissions.clear();
  await checkpointReviewDraft(true);
  note(accepted.size?"Recovered "+accepted.size+" queue receipts. Review the remaining selection.":
    "No queue receipt was recovered. Check Queue and Completed before retrying.","videos");
}
function approvedFile({kind,choice,rendition,ext,height,url}){
  return kind?{kind,choice,rendition,ext,height}:{url,ext,height:height||null};
}
async function refreshReviews(selected,stream,upgradeRow,bulk=false,allowed=()=>true){
  const reviewedFile=bulk?upgradeTarget:chosenFile;
  const choices=selected.filter(s=>s.best.rendition).map(s=>s.best.choice);
  const {expired}=choices.length?await send({op:"expiredReviews",choices}):{expired:[]};
  const valid=()=>allowed() && !suspended && !panel.hidden && location.href===current && $("rights").checked;
  let changed=false;
  for(const [index,item] of selected.entries()){
    const row=stream?null:rows.find(r=>r.info.id===item.info.id && (upgradeRow?r===upgradeRow:r.checked) &&
      (item.best.choice?reviewedFile(r)?.choice===item.best.choice:reviewedFile(r)?.url===item.best.url));
    const file=stream?hlsReady:row && reviewedFile(row);
    if(!file || !valid()) return false;
    const stale=file.choice?expired.includes(file.choice):
      !recoverableGroup(item.info) && performance.now()-file.checkedAt>=snapshot.reviewSeconds*1000;
    if(!stale) continue;
    const local=mode==="page" && !autoStarted;
    const explicit=stream && manualStream;
    const input=row?.input?{...row.input,requested:bulk?file.height:row.quality}:explicit?{files:[],streams:[hlsSource()]}:row?.quality || (local && directTouched && row)?
      {row,files:[file],streams:[]}:local?pageInput:row.input;
    if(!input) return false;
    if(!bulk) note("Refreshing availability · "+(index+1)+" of "+selected.length+"…");
    let result;
    try{
      result=await reviewBest(input,valid,{trigger:local?"automatic":undefined,
        manual:explicit,preferred:explicit?file.preference:undefined});
    }catch(error){
      if(changed) draw();
      throw error;
    }
    if(!valid()) return false;
    const {best}=result;
    const same=best && file.url===best.url && file.height===best.height && file.ext===best.ext &&
      file.rendition===best.rendition;
    const equivalent=row?.input && best && !row.override && file.height===best.height &&
      file.ext===best.ext && (row.quality || file.kind!==best.kind);
    if(same || equivalent){
      if(row?.input){
        // Replace the entire approval. An HLS token is invalid on a direct file.
        if(bulk) row.input.confirmedBest=best;
        if(!bulk || row.best===file) row.best=best;
        item.best=approvedFile(best);
      }else{
        Object.assign(file,best);
        if(file.choice) item.best.choice=file.choice;
      }
      continue;
    }
    if(bulk) return false;
    changed=true;
    if(local && !row?.input){
      clearHls();
      showChoice(input,result);
      if(!best && result.stream?.ready) $("selectHls").checked=false;
    }else{
      Object.assign(row,{alternates:[],previousIds:[]},batchChoice(input,result),
        {override:null,explicitRepeat:false,fileChoice:null});
      applyPlaylist(row,row.playlistMeta);
      row.checked=false;
    }
  }
  if(changed) draw();
  return !changed;
}
// Capture the complete click before any partition or per-video upgrade can
// reach admission. The helper projects tokens to non-authorizing file stamps.
async function saveApprovedBatch(entries,revise=false){
  const rows=entries.map(({item,upgrade,destination})=>{
    const {id,title,sourcePage,sourceId,originalPage,multiple,sourceWithheld}=item.info;
    const target=destination || (item.route?displayedRows().find(row=>row.info.id===id &&
      row.route?.selected?.choice===item.route)?.route.selected:snapshot.destination);
    if(!target?.path) throw new Error("Destination changed. Review the selected folder.");
    return {id,title,sourcePage,sourceId,originalPage,multiple,sourceWithheld,recoveryKey:item.recoveryKey,
      height:item.best.height,fixedQuality:!!item.fixedQuality,editedTags:item.editedTags,playlistMeta:item.playlistMeta,
      best:item.best,fixedAudio:item.fixedQuality && item.fixedAudio!==false && item.best.kind==="hls",
      mode:item.decision?.mode,override:!!item.override,folderRepeat:!!item.folderRepeat,
      destination:{path:target.path,folderId:target.folderId??null},
      upgrade:upgrade && {tokens:upgrade.tokens,remove:upgrade.remove}};
  });
  const request={op:"saveRecovery",version:1,approved:true,batchId:newPageToken(),
    folderVersion:snapshot.folderVersion,revise,total:rows.length};
  let reply;
  for(let offset=0;offset<rows.length;){
    const end=batchEnd(rows,offset);
    reply=await send({...request,offset,rows:rows.slice(offset,end)});
    if(end<rows.length && reply.staged!==end) throw new Error("Incomplete batch. Check Queue and try again.");
    offset=end;
  }
  if(reply.rows?.length!==rows.length || !rows.every(({id},i)=>reply.rows[i].id===id && reply.rows[i].recoveryKey))
    throw new Error("Could not confirm the saved batch. Check Queue before trying again.");
  return reply.rows;
}
function submissionRow(row){
  return {
    info:row.info,editedTags:editedTags(row),route:row.route?.selected?.choice,best:approvedFile(chosenFile(row)),
    fixedQuality:!!row.quality && (!!row.input || row.recovered || $("qualityPicker").checked),fixedAudio:false,
    playlistMeta:row.playlistMeta,folderRepeat:!!(row.folderRepeat || row.ignoreFolderMatches),
    decision:qualityDecision(row.info,chosenFile(row),row.explicitRepeat,priorFor(row.info)),
    override:!!row.override && !meetsMinimum(chosenFile(row)),repeat:row.saved,tab:autoClose()?row.sourceTab:undefined
  };
}
function batchEnd(items,start){
  let end=Math.min(items.length,start+64);
  while(end>start+1 && new Blob([JSON.stringify(items.slice(start,end))]).size>3500000)
    end=start+Math.floor((end-start)/2);
  return end;
}
function acceptedRows(reply,batch){
  const {accepted,added}=reply??{};
  if(!Array.isArray(accepted) || !Array.isArray(added) || accepted.length!==added.length ||
     new Set(added).size!==added.length) return;
  let previous=-1;
  for(const [position,entry] of accepted.entries()){
    const {index,ticket}=entry??{};
    if(!Number.isInteger(index) || index<=previous || index>=batch.length ||
       typeof ticket!=="string" || !/^[a-f0-9]{16}$/.test(ticket) || ticket!==added[position]) return;
    previous=index;
  }
  return accepted;
}
function acceptedFromQueue(added,batch,state){
  if(!Array.isArray(added) || new Set(added).size!==added.length) return;
  const items=[...state.jobs,...state.completed],found=[];
  for(const ticket of added){
    if(typeof ticket!=="string" || !/^[a-f0-9]{16}$/.test(ticket)) return;
    const item=items.find(item=>item.ticket===ticket);
    if(!item) return;
    // A legacy ticket proves acceptance only when it identifies one request row.
    const index=batch.findIndex(row=>row.info.id===item.id);
    if(index<0 || batch.some((row,i)=>i!==index && row.info.id===item.id)) return;
    found.push({index,ticket});
  }
  if(new Set(found.map(entry=>entry.index)).size===found.length) return found;
}
function removeAcceptedRows(cards,receipt){
  const accepted=new Set(receipt.map(({index})=>cards[index]));
  if(!accepted.size) return;
  const previous=rows;
  rows=previous.filter(row=>{
    if(!accepted.has(row)) return true;
    if(mode==="tabs") submittedTabs.add(tagKey(row));
    row.card?.remove();
    return false;
  });
  undo=undo.filter(([row])=>!accepted.has(row));
}
let submitting=false;
const unconfirmedReviews=new WeakSet();
const queueReceiptMissing="Queue receipt unavailable. Check Queue and Completed before retrying.";
async function refreshSubmissionQueue(active){
  const seq=sequence;
  const reply=await send({op:"status",candidateProtocol:1,reviewing:true}).catch(()=>null);
  if(active() && reply?.seen && Array.isArray(reply.jobs) && Array.isArray(reply.completed) && seq===sequence)
    return reply;
}
async function submit(stream,confirmation,request){
  function declined(message){
    if(confirmation) throw new Error(message);
    note(message);
  }
  const progressive=!!scanning?.collection && !confirmation && !stream;
  if(submitting || busy && !progressive || reviewTagBusy || hlsRequest || reviewAccessIssue() || !$("pattern").checkValidity())
    return declined("Review permission and settings and wait for the current check to finish.");
  if(location.href!==current) return declined("Page changed. Review again.");
  if(snapshot?.reviewRecovery && reviewDraft.active?.submissions.size){
    const review=reviewTags;
    submitting=true;
    try{await reconcileActiveDraft();}
    finally{submitting=false;selection();}
    if(review===reviewTags) unconfirmedReviews.delete(review);
    if(confirmation) return declined("Queue receipt check finished. Review the upgrades again.");
    return;
  }
  const review=reviewTags,href=current;
  const active=()=>!suspended && review===reviewTags && href===current && href===location.href;
  const keepReview=!confirmation && !stream && (mode!=="page" || autoStarted || mergedReview);
  if(keepReview && unconfirmedReviews.has(review)){
    submitting=busy=true;
    selection();
    try{
      const state=await refreshSubmissionQueue(active);
      if(state){
        ++sequence;
        jobs(state);
        unconfirmedReviews.delete(review);
        note("Queue and Completed are up to date. Check them before downloading remaining videos.","videos");
      }else if(active()) note(queueReceiptMissing,"videos");
    }finally{
      submitting=false;
      busy=!!scanning?.collection;
      selection();
      if(location.href!==current) inspectSingle();
    }
    return;
  }
  // Freeze membership at the click, revalidating only those cards. Later
  // arrivals may be selected by default but belong to a different request.
  const cards=request && !stream?request.cards:keepReview?selection().slice():null;
  const selectedFiles=()=>confirmation?[upgradeSelection(confirmation.row,confirmation.bulk)].filter(Boolean):
    stream?hlsSelection():(cards || selection()).map(submissionRow);
  const selected=selectedFiles();
  const unchanged=(start,end)=>(!request || downloadRequest===request &&
    (start || validRequest(request)) && request.cards.slice(start,end).every(row=>
      requestReady(row) && request.sources.get(row).source===requestSource(row))) &&
    (!cards || cards.slice(start,end).every((row,i)=>
    rows.includes(row) && row.checked && (!progressive || readyForDownload(row)) &&
    JSON.stringify(submissionRow(row))===JSON.stringify(selected[start+i])));
  if(!selected.length || (routing() && selected.some(item=>!item.route)))
    return declined("Review the selected quality and destination again.");
  const hlsOnly=selected.every(item=>item.best?.kind==="hls");
  const session=debugSession,event=hlsOnly?"submit_hls":"submit_direct";
  const context=stream?debugSource(selected[0].best.height):
    hlsOnly && selected.length===1?{height:selected[0].best.height}:{};
  if(stream && snapshot.hlsRetry){
    context.variant=hlsOptions.length?$("hlsVariant").selectedIndex+1:undefined;
    context.override=selected[0].override;
  }
  const started=navigation,startedAt=performance.now();
  const submissionTiming=()=>snapshot?.reviewRecovery?{submissionMs:Math.round(performance.now()-startedAt)}:{};
  const added=[],watch={};
  let reply,writeSeq,processed=0,recovery=confirmation?.recovery && [confirmation.recovery];
  submittingUpgrade=!!confirmation;
  submitting=busy=true; $("scan").disabled=!progressive; selection();
  try {
    const reviewed=config();
    const routeVersion=routing()?snapshot.routeVersion:undefined;
    const folderVersion=snapshot.scanBounds && snapshot.settings.compareFolders.length?snapshot.folderVersion:undefined;
    const {path:destination,folderId}=snapshot.destination;
    const settingsCurrent=()=>active() && $("rights").checked && snapshot?.settings.rights &&
      snapshot.destination?.path===destination && snapshot.destination.folderId===folderId &&
      (!routeVersion || routeVersion===snapshot.routeVersion) &&
      JSON.stringify(reviewed)===JSON.stringify(config()) && (!folderVersion || folderVersion===snapshot.folderVersion);
    if(!confirmation?.batch) note("Sending selection to the local queue…");
    await flush();
    for(let attempt=0; ;attempt++){
      const refresh=valid=>refreshReviews(selected,stream,confirmation?.row,confirmation?.bulk,valid);
      const ready=confirmation?.batch?await refreshUpgrade(confirmation.batch,confirmation.validScope,refresh):await refresh();
      if(!ready) return declined("Selection changed. Review the replacement before downloading.");
      if(!settingsCurrent() || !unchanged(0,selected.length) || JSON.stringify(selected)!==JSON.stringify(selectedFiles()))
        return declined("Selection or settings changed. Review again.");
      try{
        if(!recovery && snapshot?.queueRecovery && !privateWindow()){
          confirmation?.revalidate?.();
          recovery=await saveApprovedBatch(selected.map(item=>({item,upgrade:confirmation?.upgrade})));
        }
        while(processed<selected.length){
          if(!settingsCurrent()) throw new Error("Selection or settings changed. Review again.");
          const end=batchEnd(selected,processed);
          if(!unchanged(processed,end)) throw new Error("Selection or settings changed. Review again.");
          const batch=selected.slice(processed,end);
          confirmation?.revalidate?.();
          const draftId=snapshot?.reviewRecovery?await checkpointSubmission(batch):undefined;
          const submissionId=draftId || (recovery?newPageToken():undefined);
          try{
            if(submissionId || confirmation?.batch){
              if(!settingsCurrent() || !unchanged(processed,end)) throw new Error("Selection or settings changed. Review again.");
              confirmation?.revalidate?.();
            }
            writeSeq=++sequence;
            reply=await send({op:confirmation?.upgrade?"upgrade":"submit",upgrade:confirmation?.upgrade,
              version:3,approved:true,destination,folderId,folderVersion,routeVersion,submissionId,
              ...reviewed,rows:recovery?batch.map((item,i)=>({...item,recoveryKey:recovery[processed+i].recoveryKey})):batch});
          }catch(error){
            if(submissionId && !error.offline) finishDraftSubmission(submissionId);
            if(!keepReview || !error.offline) throw error;
            const state=await refreshSubmissionQueue(active);
            if(state){
              ++sequence;
              jobs(state);
            }
            if(active()) unconfirmedReviews.add(review);
            throw new Error(queueReceiptMissing);
          }
          const exactReceipt=acceptedRows(reply,batch);
          if(submissionId && exactReceipt) finishDraftSubmission(submissionId,exactReceipt);
          const receiptRequired=submissionId || (confirmation?.batch && snapshot?.reviewRecovery);
          if(receiptRequired && !exactReceipt && !keepReview) throw new Error(queueReceiptMissing);
          if(keepReview){
            let receipt=exactReceipt,state=reply;
            if(!receipt){
              state=await refreshSubmissionQueue(active);
              if(state) receipt=acceptedFromQueue(reply?.added,batch,state);
              if(!receipt){
                if(state){
                  ++sequence;
                  jobs(state);
                }
                if(active()) unconfirmedReviews.add(review);
                throw new Error(queueReceiptMissing);
              }
            }
            if(submissionId && !exactReceipt) finishDraftSubmission(submissionId,receipt);
            const batchReply={...state,added:receipt.map(entry=>entry.ticket),watch:reply.watch};
            notifyAccepted(batchReply);
            if(active()){
              const batchContext={...context};
              trackTransfer(batchReply,session,batchContext,true,batch);
              context.attempt??=batchContext.attempt;
              removeAcceptedRows(cards.slice(processed,end),receipt);
              if(receipt.length) submitted=href;
              await applyMutation(writeSeq,state);
            }
          }
          added.push(...reply.added);
          Object.assign(watch,reply.watch);
          processed=end;
        }
        break;
      }catch(error){
        // Only an atomic expiry rejection before the first receipt is safe to replay.
        if(processed || attempt || error.issue?.reason!=="expired") throw error;
      }
    }
    if(confirmation && !reply.added.length){
      await applyMutation(writeSeq,reply);
      return declined("No upgrade added. This video is already queued or saved. Check Queue and Completed.");
    }
    if(keepReview || selected.length>64 || reply.added.length!==added.length){
      reply={...reply,added,watch,note:"Queued "+added.length+" · "+(selected.length-added.length)+" already queued or saved"};
    }
    if(!keepReview && active()) trackTransfer(reply,session,context,!stream,selected);
    const result=added.length?"queued":"skipped";
    const link=reply.tabDiagnostics?{tabLink:Object.keys(watch).length?"linked":result==="skipped"?"skipped":linkState()}:{};
    recordDebug(session,event,{...context,...link,result,added:added.length,
      ...submissionTiming()});
    if(!keepReview){
      notifyAccepted(reply);
      if(confirmation?.bulk && !stream && active()) removeAcceptedRows([confirmation.row],[{index:0}]);
      if(stream && active()) clearHls();
      if(active()) draw();
      await applyMutation(writeSeq,reply);
    }
    if(active() && !confirmation?.batch){
      note(reply.note,"videos");
      if(!progressive && !confirmation?.bulk && started===navigation && !document.hidden && !panel.hidden && !$("sticky").checked) switchPanel("jobs");
      note(reply.note+(Object.keys(watch).length?" · Linked tabs close after saving.":" · You can close this tab."),"jobs");
      if(!progressive && added.length) reveal(added[0]);
    }
    return reply;
  } catch(error) {
    recordDebug(session,event,{...context,...debugFailure(error),...submissionTiming()});
    if(!keepReview && !confirmation && active() && routing()) for(const row of displayedRows()) delete row.route;
    if(!confirmation?.batch && snapshot?.onDemand && error.message!==queueReceiptMissing) await status();
    if(stream && active() && selected[0].best.choice===hlsReady?.choice) hlsError=error.message;
    if(keepReview && active()){
      const message=(added.length?"Queued "+added.length+" · ":"")+error.message;
      note(message,"videos");
      throw new Error(message);
    }
    throw error;
  } finally {
    submittingUpgrade=submitting=false;busy=!!scanning?.collection;$("scan").disabled=false;selection();
    if(location.href!==current) inspectSingle();
  }
}
// Old installs stored only dimensions in Tampermonkey. Read their existing
// helper dock before attaching the panel, and honor browser changes made in flight.
if(!sizes.dock && !closedEverywhere()){
  const layout=await send({op:"layout"}).catch(()=>null);
  loadSizes();
  if(!sizes.dock && isDock(layout?.dock)) $("dock").value=layout.dock;
}
return (shared,requested,syncOpen)=>{
  if(closedEverywhere()){
    manual=false;
    if(!suspended && box.isConnected) suspendPanel();
    return;
  }
  const blocked=hostDismissed();
  // Only the menu can open an exception. Sticky broadcasts must neither
  // reopen a dismissed tab nor take over a one-page manual visit.
  if(blocked && !requested){
    if(hostVisit) return stickyControls(!!shared);
    manual=false;
    if(!suspended) suspendPanel();
    return;
  }
  hostVisit=blocked?location.pathname:"";
  if(!requested && dismissed) return;
  dismissed="";
  stickyControls(!!shared);
  if(!shared && !manual) return suspendPanel();
  const fresh=firstView || (suspended && !requested);
  firstView=false;
  suspended=false;
  loadSizes();
  if(!box.isConnected) document.documentElement.append(box);
  placePanel();
  if(shared){
    // Focus is not a restore command. Only a new visibility action can
    // change an existing page's panel, and its section stays local.
    if(fresh && page!=="videos") switchPanel("videos");
    if(!fresh && syncOpen && !shared.open && !panel.hidden) minimizeShared();
  }
  if(requested || (shared && (fresh || (syncOpen && shared.open)))) show();
  if(requested){
    if(!fresh) sharePanel();
    startPlaylist();
  }
};
}
})();
