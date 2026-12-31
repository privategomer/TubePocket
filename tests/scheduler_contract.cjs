// Run the shipped scheduler, readiness and destination checks on a virtual clock.
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const vm=require("node:vm");
const source=fs.readFileSync(path.join(__dirname,"../pocket.template.js"),"utf8");
function section(first,last){
  const start=source.indexOf(first),end=source.indexOf(last,start);
  assert(start>=0 && end>start,first);
  return source.slice(start,end);
}

async function measure(count,ms,{delay=1000,mixed=false,direct=false,slow=false,retry=false,resume=0}={}){
  let now=0,peak=0,active=0,readyAt,complete=false,metrics;
  const timers=new Set(),starts=[],renders=[],nodes={};
  const $=id=>nodes[id]??={querySelectorAll:()=>[]};
  $("rights").checked=$("hls").hidden=true;
  $("pattern").checkValidity=()=>true;
  function later(fn,delay){
    const handle={at:now+delay,fn};
    timers.add(handle);
    return handle;
  }
  const noop=()=>{};
  const view={URL,AbortController,DOMException,console,performance:{now:()=>now},setTimeout:later,
    clearTimeout:handle=>timers.delete(handle),setInterval:noop,clearInterval:noop,
    Math:Object.assign(Object.create(Math),{random:()=>.5}),$,inspection:0,online:true,current:"page",
    location:{href:"page"},panel:{},document:{},reviewTags:{},mode:"group",mergedReview:false,
    reviewFilter:"all",hlsRequest:null,bulkCheck:null,inspectingCopies:0,reviewTagBusy:false,
    submitting:false,suspended:false,tabSupport:true,hlsRow:null,reviewDraft:{},
    snapshot:{settings:{rights:true,reviewDelayMs:delay,compareFolders:[]},destination:{path:"/demo"},
      reviewDiagnostics:true,reviewRecovery:true,discovery:true},
    streamPicked:()=>false,pageJob:noop,privateWindow:()=>false,autoEnabled:()=>false,reviewDraftBlocks:()=>false,
    chosenFile:row=>row.best,eligible:row=>!!row.best && !row.queued,routing:()=>true,permittedReview:()=>true,
    pageId:async url=>new URL(url).pathname.split("/").at(-1),reviewSite:item=>new URL(item.url).hostname,
    playlistMetadata:noop,overLimit:()=>false,loadedVideos:async()=>new Map(),readyTagRows:()=>view.rows,
    priorFor:()=>null,confirmedQuality:row=>row.matchQuality,upgradeTarget:row=>row.best,
    candidateReview:()=>({}),appendReview:row=>{view.rows.push(Object.assign(row,{routeBox:{},output:{}}));renders.push(row.info.id);},
    send:async data=>{
      assert.equal(data.op,"previewRoutes");
      return {routes:data.rows.map(()=>({options:[{choice:"folder"}]}))};
    },
    recordDebug:(_session,_event,values)=>{metrics=values;},debugSession:null,
    checkVideo:async item=>{
      starts.push([item.id,now]);
      peak=Math.max(peak,++active);
      view.scanning.collection.metrics.reviewRequests++;
      await new Promise(resolve=>later(resolve,slow && item.id==="0"?20000:ms));
      active--;
      if(retry && item.id==="0") throw new DOMException("Timeout","TimeoutError");
      return {info:{id:item.id,title:"Demo"},best:{url:"media",height:720}};
    }
  };
  for(const name of ["pageControls","stoppedReviewControls","reviewDraftControls","scheduleProgress","queuedButton","compareReview",
    "controlHelp","reviewTagControls","showCleanup","showBulkActions","showExceptions","loadCardThumbnails",
    "manualLinks","draw","resetReviewTags","beginReviewDraft","checkpointReviewDraft","note","pendingReviewLinks",
    "showDestination","editedTags","updatePreviews","applyPlaylist"]) view[name]=noop;
  view.checkpointReviewDraft=async()=>{};
  vm.runInNewContext(section("function duplicateEvidence(","function competingPaths(")+
    section("function comparisonReady(","function decisionFor(")+section("function reviewAccessIssue(","let reviewFilter=")+
    section("let routeReviewPending;","const filenameToken=")+
    section("function needsPageLookup(","async function checkVideo(")+
    section("async function review(list,group=",'click($("save"),')+
    section("const providerRefusalStatuses=","function safeDraftSource("),view);
  const list=Array.from({length:count},(_,i)=>({
    url:"https://"+(mixed && i%2?"other":"one")+".example/watch/"+i,ext:direct?"mp4":undefined
  }));
  const group={pendingLinks:new Map(list.map(item=>[item,item.url])),duplicates:0,ignored:0,ignoredSummary:""};
  const state=resume?{list,done:new Set(list.slice(0,resume)),pending:group.pendingLinks,heldSites:new Map(),
    href:"page",issues:{noFile:0,streamOnly:0,multiple:0,missingPages:0},skipped:0,held:0,reused:0}:null;
  view.rows=[];
  const running=view.review(list,group,state).finally(()=>{complete=true;});
  running.catch(noop);
  while(!complete){
    await new Promise(setImmediate);
    if(complete) break;
    if(!$("save").disabled && !$("save").hidden && $("save").textContent?.includes("ready")) readyAt??=now;
    const next=[...timers].sort((a,b)=>a.at-b.at)[0];
    assert(next,"scheduler deadlock");
    timers.delete(next);
    now=next.at;
    next.fn();
  }
  await running;
  assert(peak<=2);
  assert.deepEqual(Array.from(view.rows,row=>row.info.id),list.slice(resume).map(item=>item.id));
  assert.equal(metrics.reviewRequests,count-resume+Number(retry));
  if(slow){
    assert.equal(renders[0],"1");
    assert.equal(readyAt,1400);
    assert.equal(metrics.firstReadyMs,1400);
    assert.equal(metrics.destinationChecks,count);
    const row=view.rows[0];
    view.scanning={collection:{}};
    for(const key of ["upgrade","checking","queued","conflict"]){
      row[key]=true;
      assert.equal(view.readyForDownload(row),false,key);
      delete row[key];
    }
    const route=row.route;
    delete row.route;
    assert.equal(view.readyForDownload(row),false);
    row.route=route;
    view.snapshot.settings.compareFolders=[{}];
    view.comparedInputs=new WeakMap();
    view.comparisonInput=()=>"stamp";
    assert.equal(view.readyForDownload(row),false);
    view.comparedInputs.set(row,"stamp");
    assert.equal(view.readyForDownload(row),true);
    for(const extra of [{incompleteCoverage:true},{folderOverflow:true},{match:"/copy"},
        {folderCandidates:[{token:"one"}]},{matchQuality:480},{matchQuality:720}]){
      assert.equal(view.readyForDownload({...row,...extra,ignoreFolderMatches:false}),false);
      Object.assign(row,extra);
      assert.equal(view.readyForDownload(row),false);
      for(const key of Object.keys(extra)) delete row[key];
    }
  }
  if(retry){
    assert.equal(metrics.reviewRetries,1);
    assert.equal(starts.filter(([id])=>id==="0").length,2);
    assert(view.rows[0].retryItem);
    assert(starts[1][1]<starts.at(-1)[1]);
  }
  console.log("Simulation",JSON.stringify({count,ms,delay,mixed,direct,slow,resume,retry,peak,...metrics}));
  return now;
}

module.exports=async()=>{
  assert.equal(await measure(10,400,{slow:true}),20000);
  assert.equal(await measure(100,400),99400);
  assert.equal(await measure(250,400),249400);
  assert.equal(await measure(100,4000,{mixed:true}),200000);
  assert.equal(await measure(100,0,{direct:true}),0);
  assert.equal(await measure(359,400,{delay:250}),89900);
  assert.equal(await measure(359,400,{resume:300}),58400);
  assert.equal(await measure(3,400,{delay:30000}),60400);
  await measure(4,400,{retry:true,mixed:true});
  console.log("PASS: virtual pacing, two slots, deferred timeout retry, order and early readiness");
};
if(require.main===module) module.exports().catch(error=>{console.error(error);process.exitCode=1});
