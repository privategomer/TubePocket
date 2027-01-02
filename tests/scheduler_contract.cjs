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

async function measure(count,ms,{delay=1000,mixed=false,direct=false,slow=false,retry=false,resume=0,
    playlistSaved=0,reviewAll=false,reload=false,historyInterruption=null}={}){
  let now=0,peak=0,active=0,readyAt,complete=false,metrics,finishLateHistory,stoppedAfterHistory=false;
  const timers=new Set(),starts=[],renders=[],nodes={},historyBatches=[];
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
    busy:false,submitting:false,suspended:false,tabSupport:true,hlsRow:null,reviewDraft:{},scanning:null,
    snapshot:{settings:{rights:true,reviewDelayMs:delay,compareFolders:[]},destination:{path:"/demo"},
      reviewDiagnostics:true,reviewRecovery:true,discovery:true},
    streamPicked:()=>false,pageJob:noop,privateWindow:()=>false,autoEnabled:()=>false,reviewDraftBlocks:()=>false,
    chosenFile:row=>row.best,eligible:row=>!!row.best && !row.queued,routing:()=>true,permittedReview:()=>true,
    pageId:async url=>new URL(url).pathname.split("/").at(-1),reviewSite:item=>new URL(item.url).hostname,
    playlistMetadata:noop,overLimit:()=>false,loadedVideos:async()=>new Map(),readyTagRows:()=>view.rows,
    priorFor:()=>null,confirmedQuality:row=>row.matchQuality,upgradeTarget:row=>row.best,
    candidateReview:()=>({}),appendReview:row=>{view.rows.push(Object.assign(row,{routeBox:{},output:{}}));renders.push(row.info.id);},
    send:async data=>{
      if(data.op==="playlistHistory"){
        const ids=data.pages.map(page=>Number(new URL(page).pathname.split("/").at(-1)));
        historyBatches.push(ids);
        if(historyBatches.length===historyInterruption?.failAt) throw new Error("Fixture history read failed");
        if(historyBatches.length===historyInterruption?.stopAt){
          view.scanning.abort("stop-review");
          return new Promise(resolve=>finishLateHistory=()=>resolve({previouslyDownloaded:ids.map((_,i)=>i)}));
        }
        return {previouslyDownloaded:ids.flatMap((id,i)=>id<playlistSaved?[i]:[])};
      }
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
    "controlHelp","reviewTagControls","mergeQueueAttention","showCleanup","showBulkActions","showExceptions","loadCardThumbnails",
    "manualLinks","draw","resetReviewTags","beginReviewDraft","checkpointReviewDraft","note","pendingReviewLinks",
    "showDestination","editedTags","updatePreviews","applyPlaylist"]) view[name]=noop;
  view.checkpointReviewDraft=async()=>{};
  view.downloadRequest=null;
  view.requestRows=()=>view.rows.filter(row=>row.checked);
  vm.runInNewContext(section("function duplicateEvidence(","function competingPaths(")+
    section("function comparisonReady(","function decisionFor(")+section("function reviewAccessIssue(","let reviewFilter=")+
    section("let routeReviewPending;","const filenameToken=")+
    section("function needsPageLookup(","async function checkVideo(")+
    section("async function review(list,group=",'click($("save"),')+
    section("const providerRefusalStatuses=","function safeDraftSource("),view);
  let list=Array.from({length:count},(_,i)=>({
    url:"https://"+(mixed && i%2?"other":"one")+".example/watch/"+i,ext:direct?"mp4":undefined
  }));
  const previouslyDownloaded=reviewAll?0:playlistSaved;
  const messages=[];
  if(playlistSaved){
    view.snapshot.settings.skipSavedPlaylistVideos=true;
    view.snapshot.seen=Object.fromEntries(list.slice(0,playlistSaved).map((_,i)=>[String(i),0]));
    view.snapshot.qualityHistory={0:{unknown:true}};
    view.videoPageURL=url=>new URL(url);
    view.location.protocol="https:";
    view.loadedVideos=async()=>{
      if(historyInterruption?.stopAfterHistory && !stoppedAfterHistory){
        stoppedAfterHistory=true;
        view.scanning.abort("stop-review");
      }
      return new Map([[String(resume),{info:{id:String(resume)},best:{height:480},sources:[]}]]);
    };
    view.note=message=>messages.push(message);
    list.reviewAll=reviewAll;
  }
  const group={pendingLinks:new Map(list.map(item=>[item,item.url])),duplicates:0,ignored:0,ignoredSummary:""};
  let state=resume?{list,done:new Set(list.slice(0,resume)),pending:group.pendingLinks,heldSites:new Map(),
    href:"page",issues:{noFile:0,streamOnly:0,multiple:0,missingPages:0},skipped:0,held:0,reused:0}:null;
  view.rows=[];
  function restore(done,skipped){
    vm.runInNewContext(section("function restoreDraftProgress(","function draftReceiptKeys(")+
      section("function canContinueReview(","click($(\"resumeReview\")"),view);
    return view.restoreDraftProgress({mode:"page",reviewAll,previouslyDownloaded:skipped,
      items:list.map((item,i)=>({sourcePage:item.url,done:done(item,i)}))});
  }
  if(reload){
    state=restore((_,i)=>i<previouslyDownloaded+resume,previouslyDownloaded);
    list=state.list;
    view.stoppedReview=state;
    view.stoppedReviewControls();
    assert.equal($("reviewRemaining").textContent,
      resume+" of "+(count-previouslyDownloaded)+" reviewed · "+(count-previouslyDownloaded-resume)+" remaining");
  }
  if(historyInterruption){
    const interrupted=view.review(list);
    if(historyInterruption.failAt) await assert.rejects(interrupted,/Fixture history read failed/);
    else await interrupted;
    state=view.stoppedReview;
    assert(state,"the interrupted playlist can be resumed");
    const skipped=historyInterruption.skipped;
    assert.equal(state.done.size,skipped);
    assert.equal(state.previouslyDownloaded??0,skipped);
    assert.equal(starts.length,0);
    if(historyInterruption.restore){
      const seen=state.done;
      state=restore(item=>seen.has(item),state.previouslyDownloaded);
      list=state.list;
    }
  }
  const running=view.review(list,playlistSaved?null:group,state).finally(()=>{complete=true;});
  finishLateHistory?.();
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
  assert.equal(metrics.reviewRequests,count-resume-previouslyDownloaded+Number(retry));
  assert.deepEqual(Array.from(view.rows,row=>row.info.id),list.slice(resume+previouslyDownloaded).map(item=>item.id));
  if(historyInterruption){
    assert.deepEqual(historyBatches,historyInterruption.ranges.map(([start,end])=>
      Array.from({length:end-start},(_,i)=>start+i)));
  }else{
    assert.equal(historyBatches.length,Number(!!playlistSaved && !reviewAll && !reload));
  }
  if(playlistSaved){
    assert.equal(metrics.skipped,previouslyDownloaded);
    assert.equal(metrics.destinationChecks,count-previouslyDownloaded-resume);
    if(!reviewAll) assert.match(messages.at(-1),new RegExp(count-previouslyDownloaded+" to review · "+previouslyDownloaded+" previously downloaded"));
    assert(view.rows.every(row=>row.best.height===720));
  }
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
  console.log("Simulation",JSON.stringify({count,ms,delay,mixed,direct,slow,resume,retry,playlistSaved,reviewAll,
    historyBatches:historyBatches.map(batch=>batch.length),peak,...metrics}));
  return now;
}

async function waitForJitteredPageSlot(){
  let now=0,calls=0;
  const view={performance:{now:()=>now},$:()=>({checked:true}),snapshot:{settings:{rights:true}},scanning:null,
    setTimeout(resolve,delay){now+=delay;resolve();},
    send:async()=>{
      if(++calls===1) throw Object.assign(new Error("Waiting"),{issue:{reason:"page_delay",retryAfterMs:30250}});
      return {ok:true};
    }};
  vm.runInNewContext(section("async function sendReview(","async function reviewBest("),view);
  assert.equal((await view.sendReview({op:"reviewPageSlot"},40000,()=>true)).ok,true);
  assert.equal(calls,2);
  assert.equal(now,30250);
}

async function reviewAllIsOneTime(){
  const href="http://127.0.0.1/playlist/fixture",handlers=new Map(),overrides=[];
  const view={location:new URL(href),current:href,playlistIntent:"",playlistLookup:null,online:true,busy:false,
    page:"videos",mode:"page",stoppedReview:null,mergedReview:false,autoStarted:false,panel:{},
    snapshot:{settings:{rights:true,skipSavedPlaylistVideos:true}},document:{},singleId:null,hlsSources:[],
    submitted:"",scanning:null,$:id=>({id,checked:true}),
    click:(node,handler)=>handlers.set(node.id,handler),members:()=>[{url:href+"/member"}],
    review:async list=>{overrides.push(list.reviewAll);view.autoStarted=true;}};
  vm.runInNewContext(section("function startPlaylist(","function canContinueReview("),view);
  handlers.get("reviewAllVideos")();
  handlers.get("scan")();
  assert.deepEqual(overrides,[true,false]);
  assert.equal(view.snapshot.settings.skipSavedPlaylistVideos,true);
}

module.exports=async()=>{
  assert.equal(await measure(10,400,{slow:true}),20000);
  assert.equal(await measure(100,400),99400);
  assert.equal(await measure(250,400),249400);
  assert.equal(await measure(250,400,{playlistSaved:238}),11400);
  assert.equal(await measure(250,400,{playlistSaved:238,reviewAll:true}),249400);
  assert.equal(await measure(250,400,{playlistSaved:238,resume:1,reload:true}),10400);
  assert.equal(await measure(4,400,{playlistSaved:3,reviewAll:true,resume:1,reload:true}),2400);
  assert.equal(await measure(250,400,{playlistSaved:238,
    historyInterruption:{stopAt:1,skipped:0,ranges:[[0,250],[0,250]]}}),11400);
  assert.equal(await measure(300,400,{playlistSaved:288,
    historyInterruption:{stopAt:2,skipped:256,restore:true,ranges:[[0,256],[256,300],[256,300]]}}),11400);
  assert.equal(await measure(250,400,{playlistSaved:238,
    historyInterruption:{failAt:1,skipped:0,ranges:[[0,250],[0,250]]}}),11400);
  assert.equal(await measure(250,400,{playlistSaved:238,
    historyInterruption:{stopAfterHistory:true,skipped:238,ranges:[[0,250]]}}),11400);
  assert.equal(await measure(100,4000,{mixed:true}),200000);
  assert.equal(await measure(100,0,{direct:true}),0);
  assert.equal(await measure(359,400,{delay:250}),89900);
  assert.equal(await measure(359,400,{resume:300}),58400);
  assert.equal(await measure(3,400,{delay:30000}),60400);
  await measure(4,400,{retry:true,mixed:true});
  await waitForJitteredPageSlot();
  await reviewAllIsOneTime();
  console.log("PASS: virtual pacing, two slots, deferred timeout retry, order and early readiness");
};
if(require.main===module) module.exports().catch(error=>{console.error(error);process.exitCode=1});
