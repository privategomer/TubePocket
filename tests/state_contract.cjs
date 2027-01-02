"use strict";
const assert=require("node:assert/strict");
const fs=require("node:fs");
const vm=require("node:vm");
const source=fs.readFileSync(require("node:path").join(__dirname,"../pocket.template.js"),"utf8");
function section(start,end){
  const a=source.indexOf(start),b=source.indexOf(end,a);
  assert(a>=0 && b>a,start);
  return source.slice(a,b);
}
const tick=()=>new Promise(resolve=>setImmediate(resolve));
async function transitions(){
  const sent=[],applied=[],shared=[];
  let dialog=false;
  const view={
    suspended:false,online:true,sequence:0,polling:false,statusPending:false,snapshot:null,
    rows:[],reviewDraft:{},busy:false,submitting:false,hlsRequest:null,upgradeBatch:null,reviewTagBusy:false,scanning:null,
    shadow:{querySelector:()=>dialog},panel:{hidden:false},document:{hidden:true},groupReviewChoices:()=>undefined,
    jobs:reply=>{applied.push(reply.id);view.snapshot=reply;},panelState(){},selection(){},$:()=>({}),
    notifyAccepted(){},note(){},canSignal:true,GM_setValue:(...args)=>shared.push(args),newPageToken:()=>"opaque",
    GM_xmlhttpRequest:request=>sent.push({data:JSON.parse(request.data),abort:request.onabort,
      reply:(id,status=200)=>request.onload({status,responseText:JSON.stringify({id,seen:{},jobs:[]})})}),
    key:"synthetic"
  };
  vm.runInNewContext(section("function send(data)", "const tidy =")+
    section("async function command(data)",'click($("clearPending")')+
    section("async function status()", "function startPolling()"),view);
  vm.runInNewContext(section("async function flush()", "function saveStatus("),view);
  const first=view.status();
  dialog=true;
  let finished=false;
  const next=view.status().then(()=>{finished=true;});
  await tick();
  assert(!finished,"joined refresh returned before the helper");
  sent[0].reply("obsolete");
  await tick();
  assert(!finished);
  assert.equal(sent[1].data.reviewing,true);
  sent[1].reply("current");
  await Promise.all([first,next]);
  assert.deepEqual(applied,["current"]);
  const earlier=view.command({op:"status",refresh:true});
  const later=view.command({op:"status",refresh:true});
  sent[3].reply("new");
  await later;
  sent[2].reply("old");
  await tick();
  assert.equal(sent.length,4,"the newer command already refreshed the snapshot");
  assert.equal((await earlier).id,"new");
  assert.deepEqual(applied,["current","new"]);
  assert.equal(shared.length,0);
  let onClose,minimized=0;
  dialog={addEventListener:(name,fn)=>{assert.equal(name,"close");onClose=fn;}};
  view.minimize=()=>minimized++;
  view.preference=()=>({open:false});
  view.minimizeShared();
  assert.equal(minimized,0);
  dialog=false;
  onClose();
  assert.equal(minimized,1);
  view.scanning={};
  assert(view.reviewActive());
  view.scanning=null;
  view.reviewDraft.active={};
  view.rows=[{queued:false}];
  assert(view.reviewActive());
  view.reviewDraft.active=null;
  assert(!view.reviewActive());
  Object.assign(view,{writing:null,saveTimer:null,clearTimeout,dirty:new Set(["minimum"]),settingErrors:new Map(),
    value:()=>720,compatibleSettings:data=>data,$:()=>({checkValidity:()=>true}),saveStatus(){},displayState(){},
    notices:{},actionErrors:new Map(),page:"videos",settingPaths:{}});
  const save=view.flush();
  const foreground=view.status();
  sent[5].reply("newer");
  await foreground;
  sent[4].reply("outdated");
  await tick();
  assert.equal(view.snapshot.id,"newer");
  assert.equal(sent[6].data.op,"status");
  sent[6].reply("settled");
  await save;
  assert.equal(view.snapshot.id,"settled");
  assert.equal(sent.filter(({data})=>data.op==="settings").length,1);
  shared.length=0;
  let done=false;
  const poll=view.status().then(()=>{done=true;});
  const command=view.command({op:"status",refresh:true});
  sent[7].reply("superseded");
  await tick();
  assert(!done);
  sent[9].reply("reconciled");
  await poll;
  sent[8].reply("earlier");
  await command;
  assert.equal(view.snapshot.id,"reconciled");
  for(const op of ["verifyCompleted","finishUpgrades","saveRecovery","skipRecovery","saveReviewDraft","clearHistory","resumeSite"]){
    const request=view.send({op});
    sent.at(-1).reply("private");
    await request;
    assert.deepEqual(shared.pop(),["queueChanged","opaque"],op);
  }
  for(const op of ["clearPending","forgetPending","cancelQueue","resumeSite"]){
    const request=view.send({op});
    sent.at(-1).abort();
    await assert.rejects(request);
    assert.deepEqual(shared.pop(),["queueChanged","opaque"]);
  }
  // A failed removal can already have changed some files. Only invalidate.
  const partial=view.send({op:"finishUpgrades"});
  sent.at(-1).reply("partial",400);
  await assert.rejects(partial);
  assert.deepEqual(shared.pop(),["queueChanged","opaque"]);
  assert.equal(sent.filter(({data})=>data.op==="finishUpgrades").length,2);
  console.log("PASS: delayed and superseded reads, review activity and private invalidation");
}
transitions().catch(error=>{console.error(error);process.exitCode=1;});
