const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const source = fs.readFileSync(path.join(__dirname,"../pocket.template.js"),"utf8");
function section(first,last) {
  const start=source.indexOf(first),end=source.indexOf(last,start);
  assert(start>=0 && end>start,first);
  return source.slice(start,end);
}
const settings={rights:true};
const controls={rights:{checked:true},minimum:{valueAsNumber:720,validity:{valid:true},checkValidity:()=>true}};
const context={scanning:null,
  performance:{now:()=>0}, document:{}, DOMException, snapshot:{settings,discovery:true,hls:true}, $:name=>controls[name],
  retrySite:()=>false, debugFailure:()=>({}), lastCheck:null, rows:[], pageToken:"token", singleId:"id", current:"page", location:{href:"page"},
  samePage:()=>true, reviewedHeight:()=>0, inspectPage:()=>({videos:[low]}), closePage:()=>assert.fail("eligible tab closed")
};
vm.runInNewContext([
  section("const codec=f=>","function qualityFiles("),
  section("function meetsMinimum(","function chosenFile("),
  section("function candidates(","function showChoice("),
  section("const unavailableStreamReasons=","function retryableReview("),
  section("function inputInfo(","function emptyEvidence("),
  section("function knownHeight(","function showCleanup("),
  section("async function handleSignal(","function requestTabView(")
].join("\n"),context);
const info={id:"id",sourceId:"source",title:"Demo"};
const file=height=>({height,ext:"mp4",url:"https://example.org/"+height+".mp4"});
const low={info,best:file(480),sources:[{token:"token"}]};
const error=status=>Object.assign(new Error("HTTP "+status),{issue:{status}});
const review=input=>context.reviewBest(input,()=>true);
const input=height=>({row:{info},files:[file(height)],streams:[],fallbackPage:"https://example.org/watch/demo"});

vm.runInNewContext(section("function audioMeasurements(","function cleanupResults("),context);
const timing={audioFrames:171,aacRateHz:48000,deltaMs:-349,sourceGapMs:0,sourceDriftMs:0,url:"private"};
assert.equal(context.audioMeasurements({audioEvidence:timing}),
  "171 audio frames · 48000 Hz · Duration difference -349 ms · Largest packet gap or overlap 0 ms · Clock drift 0 ms");
assert.equal(context.audioMeasurements({hlsFailure:{audioFrames:170,sourceGapMs:21,segment:3}}),
  "170 audio frames · Largest packet gap or overlap 21 ms · Segment 3");
assert.equal(context.audioMeasurements({hlsFailure:{}}),"");
assert.equal(context.audioMeasurements({audioEvidence:{...timing,acceptedTailUs:8889,acceptedDriftUs:-1565}}),
  "171 audio frames · 48000 Hz · Duration difference -349 ms · Largest packet gap or overlap 0 ms · "+
  "Accepted audio overhang 8.889 ms (within one AAC packet) · Accepted AAC clock drift -1.565 ms (within 2 ms)");

async function stagedSavedReview(){
  const pendingControl={scan:{},rights:{checked:true},hls:{hidden:true},results:{append:()=>{}}};
  const makeRow=(id,quality=1080)=>({info:{id,title:"Fixture "+id,sourceId:"source "+id},
    best:file(1080),alternates:[file(720)],quality,checked:true,matchQuality:0,route:{},inspections:new Map()});
  const fixture=Array.from({length:100},(_,i)=>makeRow("item"+i));
  const tags=new Map([[fixture[0].info.id,["Edited"]]]);
  const manual=new Map([["https://example.org/watch/unvisited",{reason:"Unvisited"}]]);
  const view={rows:fixture,providerRefusalStatuses:new Set(),reviewEditIssue:()=>"",reviewSite:item=>new URL(item.url).hostname,retryableReview:()=>false,hlsRow:null,mode:"tabs",mergedReview:false,$:id=>pendingControl[id], AbortController,
    tagKey:row=>JSON.stringify([row.info.id,row.info.sourceId]),performance:{now:()=>1e6},
    reviewIssue:row=>row.error,reviewClassification:row=>row.matchQuality===1080?"current":"new",
    reviewLimit:()=>250,showSavedReviewChoices:()=>{},hlsSource:()=>null,URL,
    baseTags:row=>row.info.tags||[],editedTags:row=>tags.get(row.info.id),
    chosenFile:row=>[row.best,...row.alternates||[]].find(f=>f.height===(row.quality||row.best.height)),
    manualLinks:(links,merge)=>{assert.equal(merge,true);for(const pair of links) manual.set(...pair);},
    current:"fixture",location:{href:"fixture"},snapshot:{reviewSeconds:600},autoEnabled:()=>false,
    applyPlaylist:()=>{},knownRecoveryPage:async item=>item.url,providers:{},
    appendReview:()=>assert.fail("Staging published directly into the review"),
    matchHistory:()=>{},videoCard:row=>row.card,
    setInterval:()=>{},clearInterval:()=>{},setTimeout:fn=>fn(),
    pendingReviewLinks:pending=>[...pending],
    suppress:()=>false
  };
  vm.runInNewContext(section("function needsPageLookup(","async function checkVideo(")+
    section("const dismissedReviewKeys=", "function dismissalNotice(")+
    section("function matchingReview(", "function showSavedReviewChoices(")+
    section("function liveSavedReview(", "async function chooseSavedReview(")+
    section("async function review(list,group=", "click($(\"save\"),")+"\nglobalThis.reviewDismissed=reviewDismissed;",view);
  view.showSavedReviewChoices=()=>{};
  const incoming=["item0","item42","newA","newB","newC"].map((id,i)=>({id,height:720,
    fixedQuality:true,savedTags:["Saved "+i],url:"http://example.org/watch/"+id}));
  const loaded=new Map(incoming.map(item=>[item.id,makeRow(item.id)]));
  const stage=()=>({rows:[],controller:new AbortController(),active:()=>true,report:()=>{}});
  const prepared=stage();
  await view.review(incoming,{loaded,recovered:true,stage:prepared});
  assert.equal(prepared.complete,true);
  assert.equal(view.rows.length,100);
  assert.deepEqual([...view.rows],fixture);
  assert.equal(prepared.rows.length,5);
  assert(prepared.rows.every(row=>!row.checked && row.quality===720));
  const originals=[...fixture];
  const assertedState=originals.map(row=>[row.quality,row.checked,row.route,row.inspections]);
  assert.equal(view.commitSavedReview(prepared,true),true);
  assert.equal(view.rows.length,103);
  assert.deepEqual([...view.rows].slice(0,100),originals);
  assert.deepEqual(originals.map(row=>[row.quality,row.checked,row.route,row.inspections]),assertedState);
  assert.deepEqual(originals.filter(row=>row.savedReviewChoices).map(row=>row.info.id),["item0","item42"]);
  assert.deepEqual([...originals[42].savedReviewChoices[0].recovery.savedTags],["Saved 1"]);
  assert.equal(view.commitSavedReview(prepared,true),true);
  assert.equal(view.rows.length,103);
  assert.equal(originals[0].savedReviewChoices.length,1);
  assert.deepEqual(tags.get(originals[0].info.id),["Edited"]);
  assert.equal(manual.size,1);
  const automatic=makeRow("automatic",null);
  const autoSave={...automatic,recovery:{height:1080,fixedQuality:false}};
  assert.equal(view.savedChoiceConflict(automatic,autoSave),false);
  assert.equal(view.savedChoiceConflict({...automatic,quality:1080},autoSave),true);

  const cancelled=stage();
  cancelled.controller.abort();
  await view.review(incoming,{loaded,recovered:true,stage:cancelled});
  assert.equal(cancelled.complete,false);
  assert.equal(cancelled.rows.length,0);
  const failed=stage();
  view.checkVideo=async()=>{throw Object.assign(new Error("Offline"),{offline:true})};
  await view.review(incoming,{loaded:new Map(),recovered:true,stage:failed});
  assert.equal(failed.complete,false);
  assert.equal(view.rows.length,103);
  assert.equal(checkedRows(),100);
  view.reviewLimit=()=>102;
  assert.equal(view.commitSavedReview(prepared,true),false);
  assert.equal(view.rows.length,103);

  view.reviewLimit=()=>250;
  originals[0].matchQuality=1080;
  originals[42].matchQuality=1080;
  assert.equal(view.dismissReviewRows("dismissCurrent"),2);
  assert.equal(view.rows.length,101);
  assert.equal(view.reviewDismissed(originals[0]),true);
  assert.equal(view.commitSavedReview(prepared,true),true);
  assert.equal(view.rows.length,101);
  // An accepted row can disappear while Undo is available.
  view.rows=view.rows.filter(row=>row!==originals[1]);
  assert.equal(view.undoReviewDismissal(),2);
  assert.equal(view.rows.length,102);
  assert.deepEqual([...view.rows].slice(0,3),[originals[0],originals[2],originals[3]]);
  assert.equal(view.reviewDismissed(originals[0]),false);
  assert.equal(view.undoReviewDismissal(),0);

  const stream=makeRow("stream");
  pendingControl.hls.hidden=false;
  Object.assign(view,{hlsSource:()=>({info:stream.info,height:1080}),hlsReady:{height:1080},
    hlsRow:null,fixedRendition:true,liveSavedChoices:new Map(),mode:"page",inspection:0,reviewLimit:()=>103});
  const savedStream={...stream,quality:720,recovery:{id:stream.info.id,height:720,savedTags:["Saved stream"]}};
  assert.equal(view.commitSavedReview({rows:[savedStream],links:[]},true),true);
  assert.equal(view.rows.length,102);
  assert.equal(view.liveSavedChoices.get(view.tagKey(stream))[0],savedStream);
  assert.equal(view.commitSavedReview({rows:[makeRow("extra")],links:[]},true),false);

  Object.assign(view,{hlsRow:stream,hlsError:"",hlsBlock:()=>null});
  stream.matchQuality=1080;
  // Undo restored both confirmed files earlier, so all three qualify.
  assert.equal(view.dismissReviewRows("dismissCurrent"),3);
  assert.equal(view.undoReviewDismissal(),3);

  const savedHistory={id:"history",highest:720,revision:"confirmed"};
  const historyView={inQueue:new Map(),$:name=>({value:"720"}),chosenFile:row=>row.best,
    priorFor:()=>savedHistory,savedAt:()=>1,meetsMinimum:()=>true,goneFile:()=>false};
  vm.runInNewContext(section("function qualityUpgrade(","function qualityDecision(")+
    section("function matchHistory(","function selectable("),historyView);
  const ready={info:{id:"history"},best:file(1080),recovered:true,checked:false};
  historyView.matchHistory(ready);
  assert.equal(ready.upgrade,true);
  assert.equal(ready.checked,false);
  function checkedRows(){return view.rows.filter(row=>row.checked).length;}
  console.log("PASS: 100 + 5 saved review staging, repeat merge, cancellation, failure, limit and dismissal undo");
}

function reviewDecisions(){
  const state={folderVersion:"v1"};
  const controls={minimum:{validity:{valid:true},valueAsNumber:720}};
  const view={snapshot:state,$:key=>controls[key],tagKey:r=>r.info.id,performance:{now:()=>1},
    goneFile:f=>!!f.gone,priorFor:info=>info.prior,hlsRow:null,
    chosenFile:r=>r.picked||r.best};
  vm.runInNewContext(section("function meetsMinimum(","function chosenFile(")+
    section("const reviewToken=","function currentCandidate(")+
    section("function upgradeTarget(","function reviewIssue(")+
    section("function destinationGroups(","function resolveConflicts("),view);
  const make=(id,highest)=>({best:file(720),picked:file(720),input:{confirmedBest:file(1080),heights:[2160,1080,720]},
    info:{id,sourceId:"s"+id,prior:highest?{id,highest,sourceId:"s"+id}:undefined},
    folderCandidates:[]});
  function add(row,path,quality,exact=true){
    const hit={token:path,path};
    row.folderCandidates.push(hit);
    const state=view.candidateReview(row,hit);
    if(quality) Object.assign(state,{data:{quality,exact},expires:2000});
    else state.error="Unreadable";
    return state;
  }
  const result=row=>view.reviewClassification(row);
  const mixed=make("mixed");
  assert.equal(result(mixed),"new");
  add(mixed,"a",720);
  assert.equal(result(mixed),"upgrades");
  add(mixed,"b",1080);
  assert.equal(result(mixed),"current");
  const hinted=make("hinted",1080);
  const low=add(hinted,"hint",720,false);
  assert.equal(result(hinted),"attention");
  low.confirmed=true;
  assert.equal(result(hinted),"upgrades");
  assert.equal(view.upgradeTarget(hinted).height,1080);
  assert.equal(hinted.picked.height,720);
  controls.minimum.valueAsNumber=1440;
  assert.equal(result(hinted),"attention");
  controls.minimum.valueAsNumber=720;
  const history=make("history",720);
  assert.equal(result(history),"upgrades");
  assert.equal(result(make("history",1080)),"current");
  assert.equal(result(make("history",2160)),"current");
  history.info.prior.ambiguous=true;
  assert.equal(result(history),"attention");
  history.info.prior.ambiguous=false;
  add(history,"broken",null);
  assert.equal(result(history),"attention");
  const other=make("other");
  add(other,"hint",720,false);
  const available=make("available");
  add(available,"unique",720,false);
  low.confirmed=false;
  const pending=view.confirmableMatches([hinted,other,available]);
  assert.deepEqual([...pending].map(m=>m.hit.path),["unique"]);

  function route(id,...paths){
    const options=paths.map(path=>({path,choice:id+path}));
    return {info:{id},route:{options}};
  }
  const one=route("one","/Music","/Solo"),two=route("two","/Solo","/Music");
  const three=route("three","/Music","/solo"),four=route("four","/Solo","/Music","/Other");
  const chosen=route("chosen","/Music","/Solo");
  chosen.route.selected=chosen.route.options[1];
  const groups=view.destinationGroups([one,two,three,four,chosen]);
  assert.equal(groups.length,3);
  assert.deepEqual([...groups].map(group=>group.members.length),[2,1,1]);
  const [first,second]=groups[0].members;
  assert.equal(view.destinationOption(first,"/Music")?.choice,"one/Music");
  assert.equal(view.destinationOption(second,"/Music")?.choice,"two/Music");
  two.route={...two.route};
  assert.equal(view.destinationOption(second,"/Music"),undefined);
  assert.equal(view.destinationOption(first,"/Missing"),undefined);
  assert.equal(chosen.route.selected.choice,"chosen/Solo");
  console.log("PASS: best confirmed quality, disk precedence, ambiguity, conflicting file identities and exact route groups");
}

reviewDecisions();

async function reviewRemoval(){
  const row={info:{id:"individual",tags:["source"]},checked:false,card:{hidden:true},
    tagEntry:{list:{querySelectorAll:()=>[{focus(){}}]}}};
  const other={info:{id:"plain",tags:["Solo","solo","type=live"]}};
  const tags=["solo","keep","another"],edit={mode:"replace",tags};
  const reviewTags={batch:new Map(),items:new Map([[row.info.id,{tags,edit}]])};
  const view={reviewTags,tagKey:r=>r.info.id,baseTags:r=>r.info.tags,savedTags:()=>undefined,
    online:true,busy:false,reviewTagBusy:false,suspended:false,location:{href:"page"},
    readyTagRows:()=>[row,other],selection(){},updateReviewTags(){},
    send:({op,edit,tags})=>{
      assert.equal(op,"previewTags");
      return {tags:tags.map(base=>edit.mode==="remove"?base.filter(tag=>!edit.tags.includes(tag)):
        [...new Set([...(edit.mode==="merge"?base:[]),...edit.tags])])};
    }};
  vm.runInNewContext(section("function editedTags(","function reviewTagControls(")+
    section("const readTagRows=","const reviewTagEditor=")+
    section("async function removeTag(","function showEffectiveTags("),view);
  const visible=r=>[...(view.editedTags(r)??r.info.tags)];
  const remove={mode:"remove",tags:["solo","type=other"]};
  assert.equal(await view.applyBatchTags(remove),"Removed 2 tags from 2 videos.");
  assert.deepEqual(visible(row),["keep","another"]);
  assert.deepEqual(visible(other),["Solo","type=live"]);
  assert.equal(await view.applyBatchTags(remove),"Removed 0 tags from 0 videos.");
  await view.applyBatchTags({mode:"merge",tags:["solo"]});
  assert.deepEqual(visible(row),tags);
  await view.applyBatchTags(remove);
  await view.removeTag(row,"keep",0);
  assert.deepEqual(visible(row),["another"]);
  await view.applyBatchTags(null);
  assert.deepEqual(visible(row),["solo","another"]);
  assert.deepEqual(visible(other),other.info.tags);
  console.log("PASS: exact review removal, hidden item override, re-add and reset after an individual edit");
}

async function bulkReview(){
  let now=1000;
  const view={performance:{now:()=>now},snapshot:{folderVersion:"one"},tagKey:r=>r.info.id,queueReceiptMissing:"Receipt unknown",
    chosenFile:r=>r.best,upgradeContext:r=>r.info.id,currentCandidate:()=>true,hlsRow:null,
    reviewIssue:()=>null,priorFor:()=>null,reviewFilter:"all",reviewTagBusy:false,showExceptions:()=>{},
    meetsMinimum:f=>f?.height>=720,goneFile:()=>false};
  vm.runInNewContext(section("const reviewToken=","function currentCandidate(")+
    section("function upgradeTarget(","function reviewIssue(")+
    section("function reviewAccessIssue(","function selection(")+
    section("function bulkCopies(","async function checkDuplicates(")+
    section("function checkBulkApproval(","click($(\"bulkUpgrade\"),"),view);
  const makeRow=id=>({info:{id,sourceId:"s"+id},best:{height:1080},folderCandidates:[]});
  const row=makeRow("mixed");
  function hit(row,token,quality,exact){
    const hit={token,path:"/"+token};
    row.folderCandidates.push(hit);
    const state=view.candidateReview(row,hit);
    Object.assign(state,{data:{quality,exact},expires:2000});
    return state;
  }
  const low=hit(row,"low",720,true),high=hit(row,"high",1080,true);
  assert.equal(view.bulkCopies(row).length,0);
  high.data.quality=1440;
  assert.equal(view.bulkCopies(row).length,0);
  high.data.exact=false;
  assert.deepEqual([...view.bulkCopies(row)].map(c=>[c.linked,c.lower]),[[true,true],[false,false]]);
  high.confirmed=true;
  assert.equal(view.bulkCopies(row).length,0);
  high.confirmed=false;
  row.matchQuality=1080;
  assert.equal(view.bulkCopies(row).length,0);
  delete row.matchQuality;
  row.folderCandidates[1].quality=1080;
  const measurement=high.data;
  delete high.data;
  assert.equal(view.bulkCopies(row).length,0);
  delete row.folderCandidates[1].quality;
  high.data={...measurement,blocked:"Conflicting identity"};
  assert.equal(view.bulkCopies(row).length,1);
  low.data.exact=false;
  assert.equal(view.bulkCopies(row)[0].linked,false);
  low.confirmed=true;
  assert.equal(view.bulkCopies(row)[0].linked,true);
  let expire;
  const buttons={rights:{checked:true},pattern:{checkValidity:()=>true}};
  Object.assign(view,{el:(_tag,text)=>actionTestNode(text),scheduleProgress(){},renderStatus(){},
    upgradeBatch:null,routing:()=>false,settingErrors:new Map(),controlHelp(){}});
  vm.runInNewContext(section("function presentAction(","function visibleBulkRows("),view);
  Object.assign(view,{online:true,current:"page",location:{href:"page"},busy:false,inspectingCopies:0,
    reviewTags:{},displayedRows:()=>[row],matchLabel:()=>{},renderFolderCandidates:()=>{},
    shadow:{querySelector:()=>null},$:key=>buttons[key]??=actionTestNode(),clearTimeout:()=>{},
    setTimeout:(callback,ms)=>{assert.equal(ms,1000);expire=callback;}});
  Object.assign(view.snapshot,{candidateInspection:true,candidateUpgrade:true,destination:{path:"/test"},settings:{rights:true}});
  view.bulkCheck={review:view.reviewTags,href:"page",version:"one",total:2,done:2,failures:[]};
  view.showBulkActions();
  assert.match(buttons.bulkProgress.textContent,/1 eligible/);
  assert.equal(buttons.bulkUpgrade.disabled,false);
  high.data=measurement;
  view.showBulkActions();
  assert.equal(buttons.checkDuplicates.dataset.actionState,"completed");
  const added={token:"new",path:"/new"};
  row.folderCandidates.push(added);
  view.showBulkActions();
  assert.notEqual(buttons.checkDuplicates.dataset.actionState,"completed",
    "The completed run did not check this newly visible candidate");
  row.folderCandidates.pop();
  view.busy=true;
  view.showBulkActions();
  assert.equal(buttons.checkDuplicates.dataset.actionState,"unavailable");
  assert(buttons.checkDuplicates.disabled);
  view.busy=false;
  view.bulkCheck.running=true;
  view.showBulkActions();
  assert.equal(buttons.checkDuplicates.dataset.actionState,"running");
  view.bulkCheck.running=false;
  view.bulkCheck.done=1;
  view.showBulkActions();
  assert.notEqual(buttons.checkDuplicates.dataset.actionState,"completed");
  view.bulkCheck.done=2;
  high.data={...measurement,blocked:"Conflicting identity"};
  view.showBulkActions();
  assert.notEqual(buttons.checkDuplicates.dataset.actionState,"completed");
  high.data=measurement;
  view.scheduleCandidateExpiry(low.expires);
  now=2000;
  expire();
  assert.notEqual(buttons.checkDuplicates.dataset.actionState,"completed","Expired checks need to run again");
  assert.match(buttons.bulkProgress.textContent,/0 eligible/);
  assert.doesNotMatch(buttons.bulkProgress.textContent,/file checks complete/);
  assert.equal(buttons.bulkUpgrade.disabled,true);
  view.snapshot.folderVersion="changed";
  view.showBulkActions();
  assert.equal(buttons.bulkProgress.textContent,"");
  view.snapshot.folderVersion="one";
  assert.equal(view.bulkCopies(row).length,0);
  assert.equal(low.confirmed,false);
  now=1000;
  const selected=["a","b","c"].map(id=>{
    const row=makeRow(id);
    hit(row,id,720,true);
    const entries=[...view.bulkCopies(row)].map(e=>({...e,quality:720}));
    return {row,context:id,height:1080,entries,copies:entries,status:{}};
  });
  view.displayedRows=()=>selected.map(group=>group.row);
  async function queue(failure,scope=()=>true){
    const requests=[];
    let waiting=false;
    view.submit=async(_stream,confirmation)=>{
      assert.equal(waiting,false);
      waiting=true;
      await Promise.resolve();
      waiting=false;
      confirmation.revalidate();
      const {id,tokens}=confirmation.upgrade;
      requests.push(id);
      assert.deepEqual([...tokens],[id]);
      if(id==="b" && failure) throw failure;
    };
    const {added,stopped}=await view.queueBulkSelection(selected,true,"one",scope);
    return {requests,added,stopped};
  }
  assert.deepEqual(await queue(new Error("Changed file")),{requests:["a","b","c"],added:2,stopped:""});
  for(const failure of [new Error(view.queueReceiptMissing),Object.assign(new Error("Disconnected"),{offline:true}),
                        Object.assign(new Error("Permission revoked"),{issue:{reason:"review_scope_changed"}})]){
    const result=await queue(failure);
    assert.deepEqual(result.requests,["a","b"]);
    assert.equal(result.added,1);
    assert.ok(result.stopped);
  }
  // A stuck read cannot hold admission open or apply a late replacement.
  vm.runInNewContext(section("async function refreshUpgrade(","function checkBulkApproval(")+
    section("async function refreshReviews(","function submissionRow("),view);
  const issues=[],steps=[];
  buttons.upgradeProblems={lastElementChild:{append:text=>issues.push(text)}};
  let timeout,release;
  Object.assign(view,{REVIEW_BUDGET_MS:40000,mode:"saved",suspended:false,rows:view.displayedRows(),panel:{},
    tidy:text=>text,el:(_,text)=>text,recoverableGroup:()=>false,
    setTimeout:(fn,ms)=>{assert.equal(ms,40000);timeout=fn;return 1;},
    clearTimeout:id=>assert.equal(id,1),reviewBest:()=>new Promise(resolve=>{release=resolve;})});
  view.snapshot.reviewSeconds=600;
  for(const mode of ["skip","timeout","stop"]){
    const admitted=[],batch={total:3};
    const stale=selected[1].row;
    stale.input={};
    stale.best={...file(1080),checkedAt:-700000};
    view.submit=async(_,confirmation)=>{
      const {row}=confirmation;
      if(row===stale){
        const refresh=view.refreshUpgrade(batch,confirmation.validScope,valid=>
          view.refreshReviews([{info:row.info,best:{...row.best}}],false,row,true,valid));
        steps.push(buttons.upgradeStep.textContent);
        if(mode==="timeout") timeout();
        else{
          batch.stopped=mode==="stop";
          batch.interrupt(mode);
        }
        await refresh;
      }
      confirmation.revalidate();
      admitted.push(row.info.id);
    };
    const result=await view.queueBulkSelection(selected,true,"one",()=>!batch.stopped,batch);
    assert.deepEqual(admitted,mode==="stop"?["a"]:["a","c"]);
    assert.equal(result.added,admitted.length);
    assert.equal(!!result.stopped,mode==="stop");
    assert.equal(buttons.skipUpgrade.hidden,true);
    release({best:{...stale.best,checkedAt:1000}});
    await Promise.resolve();
    await Promise.resolve();
    assert.equal(stale.best.checkedAt,-700000);
    assert.equal(stale.input.confirmedBest,undefined);
  }
  assert(steps.every(label=>label.includes("Upgrade 2 of 3") && label.includes("1 queued")));
  assert.equal(issues.length,2);
  assert.match(issues[1],/timed out/);
  selected[1].entries[0].state.data.quality=480;
  assert.deepEqual(await queue(),{requests:["a","c"],added:2,stopped:""});
  console.log("PASS: upgrade skip, timeout, stop, deferred response and batch progress");
  console.log("PASS: mixed duplicate qualities, evidence, expiry, sequential revalidation, refusal and lost authority");
}

async function reviewRetention(){
  const controls={rights:{checked:true},pattern:{checkValidity:()=>true},scan:{},sticky:{},results:{append:()=>{}}};
  const state={jobs:[],completed:[],seen:{},destination:{path:"/fixture",folderId:"folder"},
    settings:{rights:true,compareFolders:[]},watch:{}};
  const sent=[],removed=[],watch=[],notices=[],views=[];
  const view={
    scanning:null,reviewAccessIssue:()=>"",reviewEditIssue:()=>"",
    $:name=>controls[name],rows:[],mode:"tabs",autoStarted:true,reviewTags:{},
    undo:[],mergedReview:false,tagKey:r=>JSON.stringify([r.info.id,r.info.sourceId]),
    matchHistory:()=>{},videoCard:row=>row.card,
    current:"fixture",location:{href:"fixture"},suspended:false,busy:false,reviewTagBusy:false,hlsRequest:null,
    snapshot:state,navigation:0,sequence:0,document:{hidden:false},panel:{hidden:false},Blob,
    selection:()=>view.rows.filter(row=>row.checked),chosenFile:row=>row.best,editedTags:row=>row.tags,
    qualityDecision:()=>undefined,priorFor:()=>undefined,autoClose:()=>true,routing:()=>false,
    config:()=>({rights:true}),flush:async()=>{},debugSession:null,debugFailure:()=>({}),
    note:message=>notices.push(message),jobs:reply=>{view.snapshot=reply},draw:()=>{},performance:{now:()=>0},
    notifyAccepted:reply=>watch.push(reply.watch),trackTransfer:()=>{},recordDebug:()=>{},
    reveal:()=>{},switchPanel:page=>views.push(page),inspectSingle:()=>{},linkState:()=>"linked",
    status:async()=>assert.fail("Unexpected status poll")
  };
  vm.runInNewContext(section("const dismissedTabs=", "// A page stylesheet")+
    section("const dismissedReviewKeys=", "function dismissalNotice(")+
    section("function appendReview(", "function draw(")+
    section("function comparisonInput(", "function showExceptions(")+
    section("function approvedFile(", "async function refreshReviews(")+
    section("async function applyMutation(", 'click($("clearPending")')+
    section("function submissionRow(", "// Old installs stored only dimensions")+
    "\nObject.assign(globalThis,{submittedTabs,restoredTab:appendReview});",view);
  assert.doesNotThrow(()=>view.comparisonInput({error:"Unavailable",names:[]}));
  view.refreshReviews=async()=>true;
  const makeRows=n=>Array.from({length:n},(_,i)=>({
    info:{id:"item"+i,sourceId:"source"+i},best:file(1080),quality:720,input:{},tags:["review "+i],
    route:{selected:{choice:"destination"}},showCandidates:true,inspections:new Map([["file",720]]),
    checked:true,card:{remove:()=>removed.push(i)}
  }));
  const ticket=n=>(n+1).toString(16).padStart(16,"0");
  function accepted(data,selectors){
    const entries=data.rows.flatMap((row,index)=>selectors(row,index)?
      [{index,ticket:ticket(Number(row.info.id.slice(4)))}]:[]);
    const jobs=entries.map(({index,ticket})=>({id:data.rows[index].info.id,ticket}));
    return {...state,jobs,accepted:entries,added:entries.map(entry=>entry.ticket),watch:{}};
  }
  const start=n=>{
    sent.length=removed.length=watch.length=views.length=0;
    view.reviewTags={};view.snapshot=state;view.submittedTabs.clear();
    view.rows=makeRows(n);
    return [...view.rows];
  };
  const [reviewed]=start(1);
  view.upgradeSelection=row=>view.submissionRow(row);
  let approvalValid=true;
  view.flush=async()=>{approvalValid=false};
  view.send=async()=>assert.fail("An invalidated upgrade reached queue admission");
  await assert.rejects(view.submit(false,{row:reviewed,bulk:true,revalidate:()=>{
    if(!approvalValid) throw new Error("Stale file review");
  }}),/Stale file review/);
  view.flush=async()=>{};
  // A modern helper still owes an exact receipt in a private window.
  view.snapshot={...state,reviewRecovery:true};
  view.reviewDraft={};
  view.checkpointSubmission=async()=>undefined;
  view.refreshUpgrade=async()=>true;
  view.send=async()=>({...state,added:[ticket(0)]});
  await assert.rejects(view.submit(false,{row:reviewed,bulk:true,batch:{}}),/Check Queue and Completed/);
  assert.equal(view.rows[0],reviewed);
  const [early,late]=start(2);
  view.rows=[early];
  view.busy=true;
  view.scanning={collection:{}};
  view.eligible=()=>true;
  view.confirmedQuality=row=>row.matchQuality;
  view.meetsMinimum=()=>true;
  view.goneFile=()=>false;
  vm.runInNewContext(section("function readyForDownload(","function selection()"),view);
  view.flush=async()=>{view.scanning=null;early.match="/fixture/copy";};
  view.send=async data=>{sent.push(data);return accepted(data,()=>true);};
  await view.submit(false);
  assert.equal(sent.length,0,"settling collection cannot waive progressive duplicate checks");
  delete early.match;
  view.busy=true;
  view.scanning={collection:{}};
  view.flush=async()=>{view.rows.unshift(late);};
  await view.submit(false);
  assert.equal(sent.length,1,"arrival after click cannot cancel or join the frozen request");
  assert.deepEqual(sent[0].rows.map(row=>row.info.id),[early.info.id]);
  assert.deepEqual([...view.rows],[late]);
  assert.equal(view.busy,true);
  assert.deepEqual(views,[]);
  view.scanning=null;
  view.busy=false;
  view.flush=async()=>{};
  const first=start(79);
  for(const row of first.slice(12)) row.checked=false;
  view.send=async data=>{sent.push(data);return accepted(data,()=>true)};
  await view.submit(false);
  assert.equal(view.rows.length,67);
  assert.deepEqual([...view.rows],first.slice(12));
  assert.deepEqual(removed,Array.from({length:12},(_,i)=>i));
  assert.deepEqual(views,["jobs"]);
  const retained=view.rows[3],route=retained.route,inspections=retained.inspections;
  view.rows[0].checked=view.rows[1].checked=true;
  await view.submit(false);
  assert.equal(view.rows.length,65);
  assert.deepEqual([...view.rows],first.slice(14));
  assert.deepEqual(view.rows[1].tags,["review 15"]);
  assert.equal(view.rows[1].route,route);
  assert.equal(view.rows[1].inspections,inspections);
  assert.equal(view.rows[1].showCandidates,true);
  assert.deepEqual(sent.map(call=>call.rows.length),[12,2]);

  const [current,fresh,untouched]=start(3);
  current.info.title="Current";
  current.matchQuality=1080;
  untouched.checked=false;
  Object.assign(view,{hlsRow:null,reviewLimit:()=>3,priorFor:()=>null,meetsMinimum:()=>true,
    confirmedQuality:row=>row.matchQuality,goneFile:()=>false});
  assert.equal(view.dismissReviewRows("dismissCurrent"),1);
  await view.submit(false);
  assert.deepEqual(sent.map(call=>call.rows.map(row=>row.info.id).join()),[fresh.info.id]);
  view.restoredTab({...current});
  view.restoredTab({...fresh});
  assert.deepEqual([...view.rows],[untouched]);
  assert.equal(view.undoReviewDismissal(),1);
  assert.deepEqual([...view.rows],[current,untouched]);

  start(1);
  const status=view.status;
  let refreshed=0;
  view.status=async()=>{refreshed++;view.snapshot={...state,newer:true};};
  view.send=async data=>{
    sent.push(data);
    view.sequence++;
    view.snapshot={...state,newer:true};
    return accepted(data,()=>true);
  };
  await view.submit(false);
  assert.equal(view.snapshot.newer,true);
  assert.equal(view.rows.length,0);
  assert.equal(sent.length,1);
  assert.equal(refreshed,1);
  view.status=status;
  const split=start(79);
  const watchToken="f".repeat(32);
  view.send=async data=>{
    sent.push(data);
    if(sent.length===1) return {...accepted(data,(_row,index)=>index!==1),watch:{[watchToken]:ticket(0)}};
    assert.deepEqual([...view.rows],[split[1],...split.slice(64)]);
    assert.equal(watch[0][watchToken],ticket(0));
    throw Object.assign(new Error("Second batch refused"),{issue:{reason:"expired"}});
  };
  await assert.rejects(view.submit(false),/Queued 63.*Second batch refused/);
  assert.deepEqual(sent.map(call=>call.rows.length),[64,15]);
  assert.deepEqual([...view.rows],[split[1],...split.slice(64)]);
  assert.equal(view.submittedTabs.has(view.tagKey(split[0])),true);
  assert.equal(view.submittedTabs.has(view.tagKey(split[1])),false);
  assert.deepEqual(views,[]);
  view.restoredTab(split[0]);
  assert.deepEqual([...view.rows],[split[1],...split.slice(64)]);
  const conflict={...split[0],info:{...split[0].info,sourceId:"other source"}};
  view.restoredTab(conflict);
  assert.equal(view.rows.at(-1),conflict);

  const lost=start(3);
  view.send=async data=>{
    sent.push(data.op);
    if(sent.length===1) throw Object.assign(new Error("transport"),{offline:true});
    return state;
  };
  await assert.rejects(view.submit(false),/Check Queue and Completed/);
  assert.deepEqual(sent,["submit","status"]);
  assert.deepEqual([...view.rows],lost);
  await assert.doesNotReject(()=>view.submit(false));
  assert.deepEqual(sent,["submit","status","status"]);
  assert.match(notices.at(-1),/Check them before downloading/);
  view.send=async data=>{sent.push(data.op);return accepted(data,()=>true)};
  await view.submit(false);
  assert.deepEqual(sent,["submit","status","status","submit"]);
  assert.equal(view.rows.length,0);

  const legacy=start(3);
  view.send=async data=>{
    sent.push(data.op);
    if(data.op==="status") return {...state,jobs:[{id:"item0",ticket:ticket(0)}],
      completed:[{id:"item2",ticket:ticket(2)}]};
    const reply=accepted(data,(_row,index)=>index!==1);
    delete reply.accepted;
    return reply;
  };
  await view.submit(false);
  assert.deepEqual(sent,["submit","status"]);
  assert.deepEqual([...view.rows],[legacy[1]]);

  for(const receipt of [
    [{index:0,ticket:ticket(2)},{index:2,ticket:ticket(0)}],
    [{index:2,ticket:ticket(0)},{index:0,ticket:ticket(2)}],
    [{index:0,ticket:ticket(0)},{index:0,ticket:ticket(2)}],
    [{index:0,ticket:ticket(0)},{index:3,ticket:ticket(2)}],
    [{index:0,ticket:ticket(0)},{index:-1,ticket:ticket(2)}],
    [{index:"0",ticket:ticket(0)},{index:2,ticket:ticket(2)}],
    [{index:0,ticket:1000000000000000},{index:2,ticket:ticket(2)}]
  ]){
    const original=start(3);
    const reply={...accepted({rows:original},(_row,index)=>index!==1),accepted:receipt};
    if(typeof receipt[0].ticket==="number") reply.added[0]=receipt[0].ticket;
    view.send=async data=>{
      sent.push(data.op);
      // The reply is unusable and the fresh snapshot cannot verify its tickets.
      return data.op==="submit"?reply:state;
    };
    await assert.rejects(view.submit(false),/Check Queue and Completed/);
    assert.deepEqual(sent,["submit","status"]);
    assert.deepEqual([...view.rows],original);
  }

  const changed=start(66);
  view.send=async data=>{
    sent.push(data.op);
    view.location.href="a new page";
    return accepted(data,()=>true);
  };
  await assert.rejects(view.submit(false),/Selection or settings changed/);
  assert.deepEqual(sent,["submit"]);
  assert.deepEqual([...view.rows],changed);
  console.log("PASS: 79 to 67 to 65 review retention, partial batches, lost receipts, legacy tickets and navigation");
}

async function run(){
  // No real waiting. Simulate local contention separately from HTTP refusals.
  let elapsed=0,active=true;
  const budgets=[],waits=[];
  Object.assign(context,{busy:false,notices:{videos:{text:"Ready",tone:"success"}},actionErrors:new Map(),page:"videos",renderNotice(){},
    Math:Object.assign(Object.create(Math),{random:()=>0.5}),performance:{now:()=>elapsed},
    setTimeout:(resume,delay)=>{waits.push(delay);elapsed+=delay;resume();}});
  vm.runInNewContext(section("function note(","function setText("),context);
  const occupied=new Error("Two media reviews in progress. Try again shortly");
  context.send=async data=>{
    budgets.push(data.budgetMs);
    if(budgets.length<3) throw occupied;
    return {};
  };
  const lookup=deadline=>context.sendReview({op:"discover"},deadline,()=>active);
  await lookup(1000);
  assert.deepEqual(budgets,[1000,875,625]);
  assert.deepEqual(waits,[125,250]);
  assert.equal(context.notices.videos.text,"Ready");
  assert.equal(context.notices.videos.tone,"success");
  let refused=0;
  context.send=async()=>{refused++;throw occupied};
  await assert.rejects(lookup(elapsed+100),{reviewBusy:true});
  context.setTimeout=resume=>{active=false;resume()};
  await assert.rejects(lookup(elapsed+1000),{name:"AbortError"});
  assert.equal(refused,2);
  active=true;
  context.send=async()=>{throw new Error("Confirm permission before reviewing media")};
  await assert.rejects(lookup(elapsed+1000),/Confirm permission/);
  context.send=async()=>{throw error(429)};
  await assert.rejects(lookup(elapsed+1000),/HTTP 429/);
  assert.equal(active,true);
  elapsed=0;
  context.rows=[low];
  assert.equal(context.cleanupList().targets.token,"low");
  context.rows=[{...low,checked:true,override:"480"}];
  assert.equal(context.cleanupList().targets.token,undefined);
  context.rows=[{...low,checked:false,input:{heights:[1080,480]}}];
  assert.equal(context.cleanupList().targets.token,undefined);
  context.send=async()=>({minimum:720,queued:false});
  await context.handleSignal({action:"cleanup",targets:{token:"low"},time:Date.now()});

  context.send=async data=>{
    if(data.op==="reviewHls") throw Object.assign(new Error("Incomplete HLS playlist"),{issue:{reason:"incomplete_playlist"}});
    throw error(404);
  };
  const brokenStream={info,url:"https://fixture.example/broken.m3u8"};
  await assert.rejects(review({...input(720),fallbackPage:null,streams:[brokenStream]}),{sourceUnavailable:true});
  await assert.rejects(review({...input(720),fallbackPage:null,files:[],streams:[brokenStream]}),{sourceUnavailable:true});
  context.send=async data=>{
    if(data.op==="reviewHls") throw Object.assign(new Error("Set a valid height"),{issue:{reason:"no_height"}});
    throw error(404);
  };
  await assert.rejects(review({...input(720),fallbackPage:null,streams:[brokenStream]}),{sourceUnavailable:false});
  context.send=async data=>{
    if(data.op==="reviewHls") throw error(404);
    throw new Error("Confirm permission before reviewing media");
  };
  await assert.rejects(review({...input(720),fallbackPage:null,streams:[brokenStream]}),{sourceUnavailable:false});
  context.send=async data=>{
    if(data.op==="reviewHls") throw error(404);
    throw Object.assign(new Error("Read timed out"),{issue:{reason:"request_timeout"}});
  };
  await assert.rejects(review({...input(720),fallbackPage:null,streams:[brokenStream]}),{sourceUnavailable:false});

  let reads=0;
  context.publicPlayer=async()=>{
    reads++;
    return {videos:[{info,best:file(1080),alternates:[]}],sources:[]};
  };
  context.send=async data=>{
    if(data.url===file(720).url) throw error(410);
    return {};
  };
  assert.equal((await review(input(720))).best.height,1080);
  assert.equal(reads,1);
  await assert.rejects(review({...input(720),requested:720}),/720p unavailable/);
  assert.equal(reads,2);
  for(const status of [401,403,407,429,451]){
    context.send=async()=>{throw error(status)};
    await assert.rejects(review(input(720)),new RegExp("HTTP "+status));
    assert.equal(reads,2);
  }
  context.publicPlayer=async()=>{reads++;throw error(500)};
  context.send=async()=>({});
  assert.equal((await review(input(480))).best.height,480);
  assert.equal(reads,3);
  context.send=async()=>({height:1080});
  const unknown=input(null);
  assert.equal((await review(unknown)).best.height,1080);
  assert.deepEqual([...unknown.heights],[1080]);
  // An empty supplementary list must not hide HD declared by the player.
  const declared=()=>context.candidates({videos:[],facts:new Set(["Source list unavailable"]),
    sources:[240,480,1080,720].map(height=>({info,scope:"page",height,url:`https://example.org/${height}.m3u8`}))});
  for(const missing of [false,true]){
    context.send=async ({op,height})=>{
      assert.equal(op,"reviewHls");
      if(missing && height===1080) throw error(404);
      return {options:[{choice:String(height),height,segments:2}]};
    };
    const {best}=await review(declared());
    assert.equal(best.height,missing?720:1080);
    assert.equal(best.partial,true);
    assert.equal(best.url,`https://example.org/${best.height}.m3u8`);
  }
  // Only the child manifest can reveal the height of an unlabeled variant.
  const stream={info,url:"https://example.org/master.m3u8",measure:true};
  for(const height of [480,1080]){
    const mixed={...input(720),streams:[stream]};
    context.send=async data=>data.op==="reviewDirect"?{}:{options:data.choice?
      [{choice:"verified",height,segments:2,rendition:"v"}]:[{choice:"pending",height:null,rendition:"v"}]};
    assert.equal((await review(mixed)).best.height,Math.max(height,720));
    assert(mixed.heights.includes(height));
  }
  const other=input(1080);
  other.row.info={...info,sourceId:"unrelated"};
  assert.equal(context.combineEvidence(input(480),other).files.length,1);
  other.row.info={...info,id:"different"};
  assert.equal(context.combineEvidence(input(480),other).files.length,1);
  assert.equal(context.combineEvidence(input(480),input(1080)).files.length,2);
  settings.rights=false;
  await assert.rejects(review(input(1080)),{name:"AbortError"});
  console.log("PASS: review identity, cleanup at both tabs, unknown resolution, bounded retry, refusal and permission");
}
function actionTestNode(text=""){
  return {textContent:text,dataset:{},classList:{add(){}},setAttribute(name,value){this[name]=value;},
    append(...items){this.textContent+=items.map(item=>item.textContent??item).join("");},
    replaceChildren(...items){this.textContent="";this.append(...items);}};
}
function compactReview(){
  const nodes={},get=id=>nodes[id]??=actionTestNode();
  get("dismissCurrent").textContent="Up-to-date";
  get("dismissLow").textContent="Below configured minimum";
  get("dismissQueued").textContent="Already queued";
  const rows=Array.from({length:359},(_,i)=>({key:i,kind:i<73?"current":i<352?"attention":"new",
    check:{checked:i>=73 && (i<320 || i>=352)},card:{remove(){}}}));
  const view={rows,$:get,el:(_tag,text)=>actionTestNode(text),click:(button,fn)=>button.click=fn,shadow:{},hlsRow:null,
    inQueue:new Map(),controlHelp:(id,text)=>get(id).textContent=text,bulkReady:()=>true,
    checkedFolderMatches:()=>[],reviewAccessIssue:()=>"",
    tagKey:r=>r.key,reviewIssue:()=>null,reviewClassification:r=>r.kind,duplicateEvidence:r=>r,
    renderAttentionLinks:()=>0,streamPicked:()=>false,routing:()=>false,reviewLimit:()=>400,
    reviewTagBusy:false,busy:false,online:true,canSkipFolderMatch:()=>false,orderReviewCards(){},
    selection:()=>view.showExceptions()};
  nodes.hls={hidden:true,classList:{toggle(){},contains:()=>false}};
  nodes.minimum={validity:{valid:true},valueAsNumber:720};
  Object.assign(view,{goneFile:f=>!!f?.gone,chosenFile:r=>r.best,hlsBlock:()=>null,hlsError:"",hlsRequest:null,
    fixedRendition:false,reviewedHeight:()=>1080});
  vm.runInNewContext(section("function meetsMinimum(","function chosenFile(")+
    section("function upgradeTarget(","function upgradeView(")+
    section("let reviewFilter=","let comparedRows=")+
    section("function showExceptions(","function orderReviewCards(")+
    section("for(const [filter,[id]] of Object.entries(reviewFilters))","function dismissalNotice("),view);
  view.selection();
  assert.equal(get("dismissCurrent").textContent,"Up-to-date (73)");
  assert.equal(view.dismissReviewRows("dismissCurrent"),73);
  const picks=()=>view.rows.filter(r=>r.check.checked).map(r=>r.key);
  const selected=picks();
  assert.equal(selected.length,254);
  for(const name of ["filterUpgrades","filterCurrent","filterAll","filterExceptions"]){
    get(name).click();
    assert.deepEqual(picks(),selected);
    assert.equal(view.rows.length,286);
    assert.equal(get(name)["aria-pressed"],"true");
    assert.equal(get("reviewFilterButton").textContent,get(name).textContent+" ▾");
  }
  assert.equal(get("filterAll").textContent,"All (286)");
  assert.equal(get("filterExceptions").textContent,"Needs attention (279)");
  assert.match(get("exceptionSummary").textContent,/7 selected videos are hidden/);
  assert.equal(get("undoDismissal").hidden,false);
  assert.equal(view.undoReviewDismissal(),73);
  assert.equal(view.rows.length,359);
  console.log("PASS: 359 videos, 73 dismissals, 254 retained selections, 7 hidden picks and Undo");

  const make=(key,height,extra={})=>({key,info:{id:key,title:key},kind:"attention",best:file(height),
    checked:true,check:{checked:false},...extra});
  const partial=make("partial",480,{best:{...file(480),partial:true},input:{sourceListFailed:true,heights:[1080,480]}});
  const keep=[make("unknown",null),make("checked",480,{check:{checked:true}}),make("queued",480,{queued:true}),
    make("failed",480,{error:"Unavailable"}),make("busy",480,{checking:true}),make("deferred",480,{deferred:{}}),
    make("gone",480,{best:{...file(480),gone:true}}),make("chosen",480,{input:{confirmedBest:file(1080)}}),
    make("full",1080)];
  const original=[partial,...keep,make("boundary",720)];
  view.rows=original;
  view.selection();
  const action=get("dismissLow");
  assert.equal(action.textContent,"Below configured minimum (1)");
  assert.equal(action.disabled,false);
  view.hlsRequest={};
  view.selection();
  assert.equal(action.disabled,true);
  assert.equal(view.dismissReviewRows("dismissLow"),0);
  view.hlsRequest=null;
  nodes.minimum.validity.valid=false;
  view.selection();
  assert.equal(action.disabled,true);
  nodes.minimum.validity.valid=true;
  nodes.minimum.valueAsNumber=1080;
  view.selection();
  assert.equal(action.textContent,"Below configured minimum (2)");
  assert.equal(view.dismissReviewRows("dismissLow"),2);
  assert.deepEqual([...view.rows],keep);
  assert.equal(view.dismissReviewRows("dismissLow"),0);
  assert.equal(view.undoReviewDismissal(),2);
  assert.deepEqual([...view.rows],original);
  view.rows=[];
  nodes.hls.hidden=false;
  view.hlsReady=file(720);
  view.hlsRow=make("stream",720);
  view.streamPicked=()=>true;
  view.selection();
  assert.equal(action.disabled,true);
  view.streamPicked=()=>false;
  view.fixedRendition=true;
  view.selection();
  assert.equal(action.disabled,true);
  view.fixedRendition=false;
  view.selection();
  assert.equal(action.textContent,"Below configured minimum (1)");
  assert.equal(view.dismissReviewRows("dismissLow"),1);
  assert.equal(view.undoReviewDismissal(),1);
  view.rows=keep;
  view.inQueue=new Map([["queued",{}],["stream",{}]]);
  view.selection();
  assert.equal(get("dismissQueued").textContent,"Already queued (2)");
  assert.equal(view.dismissReviewRows("dismissQueued"),2);
  assert.equal(view.inQueue.size,2);
  assert.equal(view.undoReviewDismissal(),2);
  console.log("PASS: configured minimum, partial results, selected overrides, higher confirmed options and stream dismissal");
}

async function waitingEditor(){
  const nodes={},get=id=>nodes[id]??=el();
  function el(){return {options:[],dataset:{},append(){},setAttribute(){},add(o){this.options.push(o);},
    querySelector(){return this.options.find(o=>o.value==="remove");}};}
  let finish,sent;
  const view={el,$:get,click:(b,fn)=>b.click=fn,reviewTagControls(){},
    Option:class {constructor(text,value){Object.assign(this,{text,value});}},
    page:"jobs",online:true,snapshot:{tagEditing:true,jobs:[{ticket:"one",state:"Queued",canResetTags:true}]},
    command:data=>new Promise(resolve=>{sent=data;finish=resolve;})};
  vm.runInNewContext(section("let tagFieldId=","const emptyReviewTags=")+
    section("const waitingTagTickets=",'foldToggleCallbacks.set($("waitingTags"),')+
    'waitingTagTickets.add("one");globalThis.editor=waitingTagEditor;waitingTagControls();',view);
  const {mode,input,button,clear}=view.editor;
  view.renderQueue=()=>view.waitingTagControls();
  view.snapshot.jobs.push({ticket:"active",state:"Downloading"},{ticket:"failed",state:"Queued",retry:true});
  get("waitingNone").click();
  assert.equal(get("waitingSelected").textContent,"0 of 1 selected");
  assert.equal(button.disabled,true);
  get("waitingAll").click();
  assert.equal(get("waitingSelected").textContent,"1 of 1 selected");
  assert.equal(get("waitingAll").disabled,true);
  assert.deepEqual(mode.options.map(o=>o.text),["Merge","Replace","Remove"]);
  assert.equal(mode.options[2].disabled,true);
  assert.equal(clear.disabled,true);
  view.snapshot.waitingTagReset=true;
  view.waitingTagControls();
  assert.equal(clear.disabled,false);
  mode.value="remove";
  input.value="travel\ntrip=old";
  const apply=button.click();
  assert.deepEqual(JSON.parse(JSON.stringify(sent)),{op:"editWaitingTags",tickets:["one"],
    edit:{mode:"remove",tags:["travel","trip=old"]}});
  assert.equal(clear.disabled,true);
  finish({note:"Removed"});
  await apply;
  assert.equal(view.editor.status.dataset.tone,"success");
  const reset=clear.click();
  assert.equal(sent.edit.mode,"reset");
  assert.equal(sent.edit.tags.length,0);
  assert.equal(button.disabled,true);
  input.value="new draft";
  input.oninput();
  mode.value="replace";
  mode.onchange();
  finish({note:"Reset"});
  await reset;
  assert.equal(input.value,"new draft");
  assert.equal(mode.value,"replace");
  console.log("PASS: waiting editor capabilities, targeted removal and late reset preserves new input");
}

async function copySources(){
  const address="https://example.org/watch/sample?id=12";
  const menu={style:{},items:[],setAttribute(){},hidePopover(){this.open=false;},showPopover(){this.open=true;},
    replaceChildren(...items){this.items=items;},append(item){this.items.push(item);},contains(b){return this.items.includes(b);},
    matches(){return this.open;},querySelector(){return this.items[0];}};
  const anchor={href:address,closest:()=>null,focus(){},getBoundingClientRect:()=>({left:1,top:1})};
  const event={isTrusted:true,target:{closest:()=>anchor},preventDefault(){}};
  const copied=[];
  const clipboard={writeText:async text=>copied.push(text)};
  const view={menu,el:(tag,text)=>({tag,text,focus(){},setAttribute(){},select(){this.selected=this.value;}}),
    location:{href:address},rowMenuSource:null,rowMenuInvoker:null,navigator:{clipboard},click:(b,fn)=>b.click=fn,clamp:()=>0,innerWidth:332,innerHeight:600,
    URL,videoPageURL:value=>new URL(value),providerPage:()=>false,xvId:()=>null,
    playlistPage:url=>url.pathname.startsWith("/playlist/"),note(){}};
  vm.runInNewContext(section("function safeRecoveryPage(","function pastedPage(")+
    section("function videoAddress(","function viewPages(")+section("function videoLink(","async function videoTabs(")+section("function sourcePages(","const artworkTargets=")+
    section("function validateSourceMenu(","shadow.addEventListener(\"pointerdown\"")+section("function showRowMenu(","function removeJob("),view);
  assert.deepEqual([...view.sourcePages([address,address+"#t=12",undefined,
    "https://example.org/video.mp4","https://example.org/watch/secret/token/123",
    "https://example.org/playlist/test","https://example.org/watch/demo?signature=hidden",
    "https://viewer:secret@example.org/watch/demo","https://example.org\\watch/demo",
    " "+address,"javascript:alert(1)", "/watch/demo"])],[address]);
  const originalElement=view.el;
  view.el=(...args)=>Object.assign(originalElement(...args),{items:[],append(item){this.items.push(item);},addEventListener(){},replaceChildren(){}});
  for(const missing of [undefined,null,"https://cdn.example.org/file.mp4","https://example.org/playlist/test"]){
    const group=view.sourceControls(missing);
    const [trigger,reason]=group.items;
    assert.equal(trigger.tag,"button");
    assert.equal(trigger.disabled,true);
    assert.equal(trigger.text,"Open source");
    assert.equal(reason.text,"Source page unavailable");
  }
  vm.runInNewContext("sourceMenus.set(anchor,()=>videoAddress(anchor.href))",Object.assign(view,{anchor}));
  const show=()=>view.showRowMenu(event,anchor);
  show();
  assert.equal(copied.length,0);
  await menu.items[0].click();
  assert.deepEqual(copied,[address]);
  show();
  anchor.href=address+"3";
  await menu.items[0].click();
  assert.equal(copied.length,1);
  assert.equal(menu.open,false);
  clipboard.writeText=async()=>{throw new Error("Denied");};
  show();
  await menu.items[0].click();
  assert.equal(menu.items[1].selected,anchor.href);
  assert.equal(menu.items[1].readOnly,true);
  anchor.href=address;
  view.validateSourceMenu();
  assert.equal(menu.open,false);
  let deny;
  clipboard.writeText=()=>new Promise((resolve,reject)=>{deny=reject;});
  show();
  const pending=menu.items[0].click();
  show();
  deny(new Error("Late refusal"));
  await pending;
  assert.equal(menu.items[0].text,"Copy URL");
  menu.hidePopover();
  anchor.href=address+"&token=private";
  show();
  assert.equal(menu.open,false);
  console.log("PASS: explicit source copy, stale selection, clipboard denial, late reply and invalid address");
}

async function incompleteQuality(){
  const nodes={...controls,scan:{}},messages=[];
  let reads=0,checks=0,complete=false,changed=false,tab=false,now=1000;
  const sourceInfo={...info,tags:["original"]};
  const view={URL,AbortController,AbortSignal,DOMException,performance:{now:()=>now},$:id=>nodes[id],submitting:false,scanning:null,providers:{},providerRefusalStatuses:new Set(),
    setTimeout:(fn,ms)=>{now+=ms;fn();},clearTimeout(){},setInterval:()=>0,clearInterval:()=>{},
    reviewTags:{},reviewTagBusy:false,rows:[],inspection:0,location:{href:"playlist"},current:"playlist",panel:{},online:true,suspended:false,
    snapshot:{settings:{rights:true},discovery:true,hls:true},pageId:async()=>info.id,
    overLimit:()=>false,resetReviewTags(){},manualLinks(){},draw(){},selection(){},playlistMetadata:()=>null,
    note:text=>messages.push(text),pendingReviewLinks:()=>[],sourceFields:async()=>info,
    publicVideoPage:()=>false,retrySite:()=>false,autoEnabled:()=>true,applyPlaylist(){},matchHistory(){},
    exceptionKey:row=>row.best.height,videoCard:row=>row.card,
    appendReview:row=>view.rows.push({...row,card:{replaceWith(){}},route:{selected:"folder"}}),
    loadedVideos:async(a,b,evidence)=>{
      if(tab) evidence.set(info.sourceId,{row:{info},files:[file(720)],streams:[]});
      return new Map();
    },
    readOne:async()=>{
      reads++;
      const identity=changed?{...info,sourceId:"other"}:sourceInfo;
      return {input:{row:{info:identity},files:[file(480)],streams:[],sourceListFailed:!complete}};
    },
    send:async()=>{checks++;return {};}
  };
  vm.runInNewContext(section("const codec=f=>","function qualityFiles(")+
    section("function meetsMinimum(","function chosenFile(")+section("function candidates(","function showChoice(")+
    section("function inputInfo(","function emptyEvidence(")+section("async function bindSavedIdentity(","async function loadDetails(")+
    section("function batchChoice(","click($(\"save\"),"),view);
  const advertised=view.candidates({facts:new Set(["Source list unavailable"]),
    videos:[{info,best:file(480),alternates:[]}],sources:[{info,height:720,url:"https://example.org/check",scope:"page",sameFiles:true}]});
  view.send=async data=>{if(data.op==="reviewHls") throw error(412);return {};};
  const partial=await view.reviewBest(advertised,()=>true);
  assert.equal(advertised.sourceListFailed,true);
  assert.equal(partial.best.height,480);
  assert.equal(partial.best.partial,true);
  assert.deepEqual([...advertised.heights],[720,480]);
  view.send=async()=>{checks++;return {};};
  const playlist=()=>view.review([{url:"https://example.org/watch/test"}]);
  await playlist();
  assert.equal(reads,2);
  assert.equal(checks,2);
  assert(messages.some(text=>text.includes("Rechecking")));
  const row=view.rows[0],route=row.route;
  view.reviewTags.heldSites.set("example.org",429);
  await view.recheckQuality(row);
  assert.equal(reads,2,"a sibling refusal blocks rechecking");
  view.reviewTags.heldSites.clear();
  const reader=view.readOne;
  view.readOne=async()=>{throw error(403);};
  view.providerRefusalStatuses.add(403);
  view.checkpointReviewDraft=()=>{};
  await view.recheckQuality(row);
  assert.equal(view.reviewTags.heldSites.get("example.org"),403);
  view.readOne=reader;
  await view.recheckQuality(row);
  assert.equal(reads,2,"a refusal on a recheck remains active");
  view.reviewTags.heldSites.clear();
  assert.equal(row.best.height,480);
  assert.equal(row.best.partial,true);
  row.quality=480;
  await view.recheckQuality(row);
  assert.equal(reads,2);
  row.quality=null;
  changed=true;
  await view.recheckQuality(row);
  assert.equal(checks,2);
  assert.equal(row.best.height,480);
  row.checked=false;
  changed=false;
  tab=complete=true;
  await view.recheckQuality(row);
  assert.equal(row.best.height,720);
  assert.equal(row.best.partial,false);
  assert.equal(row.checked,false);
  assert.equal(row.route,route);
  assert.deepEqual(row.info.tags,["original"]);
  const prior=reads;
  tab=false;
  await playlist();
  assert.equal(reads,prior+1);
  complete=false;
  let finish;
  assert.equal(view.retryableReview(error(502)),true);
  assert.equal(view.retryableReview({issue:{status:502,retryAfterMs:60000}}),false);
  assert.equal(view.retryableReview(error(503)),false);
  assert.equal(view.retryableReview({issue:{reason:"request_timeout",retryAfterMs:60000}}),false);
  const check=view.checkVideo;
  view.checkVideo=async(item,args)=>{
    if(!args.fresh) return check(item,args);
    view.scanning.abort();
    return new Promise(resolve=>{finish=resolve;});
  };
  await playlist();
  finish({info,best:file(1080)});
  await Promise.resolve();
  assert.equal(view.rows[0].best.height,480);
  assert.match(messages.at(-1),/Cancelled/);
  const saved={id:"legacy",sourceId:info.sourceId,height:720,url:"https://example.org/watch/old"};
  view.publicVideoPage=()=>true;
  view.pageId=async(_,suffix)=>suffix==="hls"?saved.id:info.id;
  view.snapshot.pendingSources={legacy:{sourceId:info.sourceId}};
  sourceInfo.sourcePage=saved.url;
  const options={fresh:true,valid:()=>true,signal:new AbortController().signal};
  assert.equal((await check(saved,options)).info.id,saved.id);
  await assert.rejects(check({...saved,id:"wrong"},options),/changed/);
  await assert.rejects(check({...saved,sourceId:"wrong"},options),/original source/);
  sourceInfo.multiple=true;
  await assert.rejects(check(saved,options),/original source/);
  vm.runInNewContext(section("function emptyEvidence(","async function readOne("),view);
  const calls=[];
  Object.assign(view,{
    checkVideo:check,videoPageURL:url=>new URL(url),pageId:async url=>new URL(url).pathname.slice(1),
    identify:async(videos,streams,url)=>Object.assign(videos[0].info,{id:await view.pageId(url),sourceId:"src"+await view.pageId(url)}),
    send:async data=>{
      calls.push(data.op);
      if(data.op==="discover") return {files:[file(480)],streams:[],sourceListFailed:true,fallback:true,page:data.url};
      assert.equal(data.op,"reviewDirect");
      return {};
    },
    readOne:async(item,signal,automatic,label,valid,deadline)=>({input:view.candidates(await view.publicPlayer(item.url,valid,deadline))})
  });
  await view.review(Array.from({length:6},(_,i)=>({url:"https://example.org/low"+i})));
  assert.equal(view.rows.length,6);
  assert(view.rows.every(row=>row.best.height===480 && row.best.partial));
  assert.equal(calls.filter(op=>op==="discover").length,6);
  assert.equal(calls.length,12,"helper fallback must eliminate duplicate page and quality checks");
  console.log("PASS: six incomplete results with helper fallback, 12 total calls");
  console.log("PASS: single playlist retry, complete low quality, fixed choice, changed identity, tab evidence and cancellation");
}

function typedOpaquePlayerSources(){
  const path="https://example.org/watch/sample";
  const media="https://cdn.example.org/media-2160p.480?sig=exact";
  const alternate="https://cdn.example.org/other-1080p";
  const push=(url,type="video/mp4")=>`sources.push({type:'${type}',src:'${url}',engine:'html5'});`;
  const setup=(pushes,selector="player6")=>`var sources = [];
    ${pushes.join("\n")}
    $_Player = new VideoPlayer({key:'sample',relatedSelector:'#player-related',splash:true,
      sources: sources,timelineUrl:'https://example.org/sprite.jpg',playerContainerSelector:'.embed',
      playerSelector:'#${selector}',autoplay:false,late:computeValue()});`;
  const view={URL,primaryMetadata:()=>({}),permittedReview:()=>true,
    $:()=>({validity:{valid:true},valueAsNumber:720})};
  vm.runInNewContext(section("const tidy =","const box =")+section("function meetsMinimum(","function chosenFile("),view);
  function files(code,{currentSrc=media,other=false,preview=false,ad=false,duplicate=false,detached=false,type}={}){
    const node=(name,attrs={})=>({localName:name,dataset:{},currentSrc:"",videoHeight:0,videoWidth:0,
      getAttribute:key=>attrs[key]??null,closest:()=>null,querySelector:()=>null,querySelectorAll:()=>[],
      matches:()=>false,contains:()=>false});
    const player=Object.assign(node("video"),{currentSrc,videoHeight:480,videoWidth:854,
      closest:selector=>selector.includes("[data-preview]") && preview || selector===".ad,.related" && ad ? player:null});
    const player2=Object.assign(node("video"),{currentSrc:alternate,videoHeight:2160,videoWidth:3840});
    const container=Object.assign(node("div"),{contains:value=>value===player});
    const script=Object.assign(node("script",{type}),{textContent:code});
    const doc={baseURI:path,title:"Fixture",documentElement:{lang:""},querySelector:()=>null,
      querySelectorAll(selector){
        if(selector==="video") return other?[player,player2]:[player];
        if(selector.startsWith("script:not")) return [script];
        if(selector==="#player6") return duplicate?[container,node("div")]:[container];
        if(selector==="#player") return [player];
        if(selector==="#other") return [player2];
        return [];
      }};
    view.document=detached?{}:doc;
    const evidence=view.inspectPage(doc,path);
    return Array.from(evidence.videos).flatMap(row=>row.best?[row.best,...row.alternates]:[]);
  }
  const block=setup([push(media),push(alternate)]);
  const matched=files(`start();\n${block}\nafter();\n${push("https://cdn.example.org/decoy")}`);
  assert.deepEqual(matched.map(f=>[f.url,f.ext,f.height]),[[media,"mp4",480],[alternate,"mp4",0]]);
  assert(matched.every(f=>f.via==="Player list"),"Opaque choices must use the existing direct diagnostic vocabulary");
  assert(matched.every(f=>!view.meetsMinimum(f)),"The measured 480p source and unknown alternate are below 720p");
  for(const currentSrc of ["","blob:https://example.org/session"]){
    const listed=files(setup([push(media)],"player"),{currentSrc});
    assert.deepEqual(listed.map(f=>[f.url,f.height]),[[media,0]]);
  }
  const mismatched=files(setup([push(media)],"player"),{currentSrc:media.replace("exact","different")});
  assert.deepEqual(mismatched,[],"Different signed request must not supply a decoded height or authorize a mismatch");
  assert.deepEqual(files(setup([push(media)],"other"),{other:true}),[],"A different player must not get the source");
  assert.deepEqual(files(block,{duplicate:true}),[],"A nonunique player selector is ambiguous");
  assert.deepEqual(files(block,{preview:true}),[],"A preview player must not be promoted");
  assert.deepEqual(files(block,{ad:true}),[],"An ad player must not be promoted");
  assert.deepEqual(files(block,{detached:true}),[],"Detached HTML has no live player binding");
  assert.deepEqual(files(block,{type:"text/plain"}),[],"An inert script element cannot initialize a player");
  const tutorial='const example = `outer ${`\n'+block+'\n`}`;';
  assert.deepEqual(files(tutorial+"\n"+setup([push(media)])),matched.slice(0,1),
    "Nested template examples must not conceal the real settings that follow");
  for(const bad of [
    tutorial,
    `/*\n${block}\n*/`,`const example = \`${block}\`;`,
    block.replace("sources: sources","sources: otherSources"),
    block.replace("sources: sources","sources: true"),
    block.replace("var sources = [];","var sources = getSources();"),
    block.replace("$_Player","sources.splice(0,1); $_Player"),
    setup([push(media,"audio/mp4")]),
    setup([push("https://name:secret@cdn.example.org/a")]),
    setup([push("http://cdn.example.org/a")]),
    setup([push("https://cdn.example.org/preview/a")])
  ]) assert.deepEqual(files(bad,{currentSrc:"blob:https://example.org/session"}),[],bad);
  console.log("PASS: typed opaque MP4s require a live player binding and verified URL to inherit decoded height");
}

function streamCardDiagnostics(){
  const session={attempt:0,links:new Map()},events=[];
  const view={debugSession:session,current:"page",location:{href:"page"},suspended:false,pageToken:"tab",
    note(){},recordDebug:(owner,event,fields)=>events.push([event,fields])};
  vm.runInNewContext(section("const pageTransfers=new Map();","function debugControls("),view);
  const jobs=[{id:"stream",ticket:"a",height:1080,segments:195},{id:"file",ticket:"b",height:720}];
  const reply={added:["a","b"],jobs,completed:[],tabDiagnostics:true,hlsOutcomes:true};
  view.trackTransfer(reply,session,{},true,[
    {info:{id:"stream"},best:{kind:"hls",choice:"private-choice"}},
    {info:{id:"file"},best:{url:"https://example.org/private"}}]);
  Object.assign(jobs[0],{retry:true,segmentsDone:0,hlsFailure:{status:404,stage:"video_segment",segment:1}});
  Object.assign(jobs[1],{retry:true,directFailure:{status:410,stage:"direct_file"}});
  view.observeTransfers(reply);
  view.observeTransfers(reply);
  assert.deepEqual(events.map(([event,fields])=>[event,fields.attempt,fields.status]),
    [["transfer_hls",1,404],["transfer_direct",2,410]]);
  assert.equal(events[0][1].segment,1);
  assert(!JSON.stringify(events).includes("private"));
  console.log("PASS: mixed review card diagnostics follow the transfer type and omit private addresses");
}

async function transferControls(){
  const nodes={},sent=[];
  function el(tag,textContent="",tone){
    return {tag,textContent,style:{},dataset:{tone},children:[],
      replaceWith(node){
        const parent=this.parent;
        node.remove();
        parent.children[parent.children.indexOf(this)]=node;
        node.parent=parent;
        this.parent=null;
      },classList:{toggle(){},add(){}},
      setAttribute(){},removeAttribute(){},
      remove(){if(this.parent) this.parent.children=this.parent.children.filter(child=>child!==this);},
      append(...items){for(const child of items) if(typeof child==="object"){
        child.remove();child.parent=this;this.children.push(child);
      }},
      insertBefore(child){this.append(child);},
      replaceChildren(...items){
        this.children=[];
        this.textContent=items.map(n=>typeof n==="string"?n:n.textContent).join("");
        this.append(...items);
      },
      querySelectorAll(selector){
        return this.children.flatMap(child=>[
          ...(selector.split(",").includes("."+child.className)?[child]:[]),...child.querySelectorAll(selector)]);
      },
      querySelector(selector){return this.querySelectorAll(selector)[0];}
    };
  }
  const get=id=>nodes[id]??=Object.assign(el("div"),{focus(){}});
  const job={ticket:"1".repeat(16),number:13,title:"Example",state:"Downloading",height:720,
    received:1024,total:2048,bps:128,pausable:true,destination:"/Downloads/"+"long".repeat(100),
    recovery:"Link refreshed · 720p selected",sourceChecks:["Previous link expired · HTTP 410"],initialHeight:720};
  const view={shadow:{},resumeDialog:null,submitting:false,renderStatus:()=>view.renderUnverifiedNotices(),el,$:get,click:(node,fn)=>node.click=fn,online:true,page:"jobs",panel:{clientWidth:332},
    sourceControls(addresses,options){
      const group=el("div"),button=el("button");
      button.className="sourceOpen";
      button.disabled=!addresses[0];
      group.append(button);
      return group;
    },
    snapshot:{jobs:[job],completed:[],events:[],seen:{},settings:{rights:true}},
    waitingTagTickets:new Set(),waitingTagBusy:false,inQueue:new Map(),highlighted:null,queueTools(){},waitingTagControls(){},validateSourceMenu(){},
    send:async data=>{sent.push(data);return {note:"ok"};},note(){}};
  view.settingPath=key=>key;
  vm.runInNewContext(section("function retryLabel(","function queueTools(")+
    section("function inactive(item)","function confirmQueueRemoval(")+
    section("function waitingJobs()","for(const all of [true,false])")+
    section("function presentAction(","function reviewAction(")+section("function units(","function reveal(ticket)")+
    section("const heldJobLabels=","function holdTime(")+section("function setText(","// The helper owns the countdown")+
    section("function audioMeasurements(",'for(const [id,name] of Object.entries({videos:'),view);
  const waiting={state:"Queued"},past={retry:true},cancelled={retry:true,userCancelled:true};
  function controls(jobs,saved=0,attentionCount=0,modern=true){
    const {cancel,clear,attention}=view.queueOptions({
      jobs,pending:Array(saved),cancelQueueRevision:modern?"revision":null,canClearInactive:true,
      attentionCount,queueRecovery:true
    });
    return [cancel,clear,attention];
  }
  // The helper owns eligibility, even when another choice shadows a ticket.
  assert.deepEqual(controls([job,job,job,...Array(70).fill(waiting),past],0,1),[true,true,1]);
  assert.equal(view.clearQueueLabel([waiting,past]),"Clear waiting and failed jobs");
  assert.equal(view.clearQueueLabel([past,cancelled]),"Clear failed and cancelled attempts");
  assert.equal(view.clearQueueLabel([waiting,cancelled]),"Clear waiting jobs and past attempts");
  assert.deepEqual(controls([waiting,past],0,1),[true,false,1]);
  assert.deepEqual(controls([waiting],1,1),[true,true,1]);
  assert.deepEqual(controls([],1,1),[false,false,1]);
  assert.deepEqual(controls([cancelled]),[false,true,0]);
  assert.deepEqual(controls([past],0,1),[false,true,1]);
  assert.deepEqual(controls([waiting],0,0,false),[false,true,0]);
  assert.deepEqual(controls([]),[false,false,0]);
  const stream={...job,total:null,segments:12,segmentsDone:4,projectedBytes:3072};
  assert.deepEqual(Array.from(view.progress(stream),n=>n.textContent),["1.0 / ~3.0 KiB","128 B/s","ETA 16s"]);
  const video=view.progress({...stream,projectedBytes:null,projectedVideoBytes:3072});
  assert.equal(video[0].title,"1.0 KiB received of approximately 3.0 KiB for video");
  assert.equal(video[2].title,"Video ETA 16s");
  const later={...stream,segments:38,segmentsDone:27,received:27*8192,projectedBytes:38*8192,bps:1024};
  assert.equal(view.progress(later)[2].textContent,"ETA 1m 28s");
  for(const change of [{projectedBytes:null},{state:"Paused"},{idle:6},{projectedBytes:900}])
    assert.equal(view.progress({...stream,...change})[2].textContent,"ETA unavailable");
  const find=selector=>get("entries").querySelector(selector);
  view.renderQueue();
  const details=find(".transferDetails"),technical=find(".queueTechnical");
  assert.equal(details.open,false);
  assert.equal(details.children[0].textContent,"#13 · 720p · Downloading");
  assert.equal(details.children[1].textContent,job.recovery);
  assert.equal(details.children[0].children[0].dataset.tone,"measure");
  assert.deepEqual(find(".figures").children.map(n=>n.dataset.tone),["measure","measure","measure"]);
  job.idle=7;
  view.renderQueue();
  assert.equal(find(".figures").children.at(-1).dataset.tone,"unavailable");
  assert.equal(find(".transferIdle").dataset.tone,"pending");
  delete job.idle;
  assert.equal(details.querySelector(".routePath").textContent,"Save to "+job.destination);
  assert.equal(technical.parent,details);
  assert.equal(technical.children[0].textContent,"Diagnostics");
  assert.equal(technical.open,false);
  assert.equal(find(".transfer").parent,details.parent);
  assert.equal(find(".figures").parent,details.parent);
  assert.deepEqual(find(".queueActions").children.map(n=>n.textContent),["Pause","Cancel"]);
  details.open=technical.open=true;
  job.received+=512;
  view.renderQueue();
  assert(find(".transferDetails").open && find(".queueTechnical").open);
  assert.equal(find(".percent").textContent,"75.0%");
  find(".transferDetails").open=false;
  view.renderQueue();
  assert(!find(".transferDetails").open && find(".queueTechnical").open);
  delete job.initialHeight;
  job.sourceChecks=[];
  view.renderQueue();
  assert(!find(".queueTechnical"));
  job.transferDiagnostics={kind:"hls",track:"audio",bandwidthBps:0,activeReaders:2,
    completed:false,networkReadMs:250,coordinationMs:0,url:"https://example.org/synthetic"};
  view.renderQueue();
  const diagnostics=()=>find(".transferDiagnostics").children.map(n=>n.textContent);
  assert.deepEqual(diagnostics().slice(0,4),["Transfer type · HLS","Transfer track · Audio",
    "Queue bandwidth limit · Unlimited","Recent transfer rate · 128 B/s"]);
  assert(diagnostics().includes("Network reads · 250 ms"));
  assert(diagnostics().includes("Reader coordination · 0 ms"));
  assert(diagnostics().includes("Request setup · Unavailable"));
  assert(diagnostics().includes("Disk writes · Unavailable"));
  assert(!diagnostics().some(text=>text.includes("https://")));
  const diagnosticFold=find(".queueTechnical");
  const diagnosticMeasurements=find(".transferDiagnostics");
  const disclosureMeasurements=find(".transferMeasurements");
  diagnosticFold.open=true;
  job.transferDiagnostics.networkReadMs=500;
  job.transferDiagnostics.activeReaders=3;
  job.bps=0;
  view.renderQueue();
  assert.equal(find(".queueTechnical"),diagnosticFold);
  assert.equal(find(".transferDiagnostics"),diagnosticMeasurements);
  assert.equal(find(".transferMeasurements"),disclosureMeasurements);
  assert(disclosureMeasurements.textContent.includes("Active readers · 3"));
  assert(diagnosticFold.open && diagnostics().includes("Network reads · 500 ms"));
  assert(diagnostics().includes("Recent transfer rate · 0 B/s"));
  Object.assign(job.transferDiagnostics,{kind:"direct",track:"file",completed:true,
    bandwidthBps:2048,activeReaders:0});
  job.bps=128;
  view.renderQueue();
  assert(diagnostics().includes("Queue bandwidth limit · 2.0 KiB/s"));
  assert(diagnostics().includes("Completed transfer average · 128 B/s"));
  assert(find(".figures").children.some(node=>node.textContent==="128 B/s avg"));
  delete job.transferDiagnostics;
  view.renderQueue();
  assert(!find(".queueTechnical"));
  const stages=[
    ["waiting","Audio verification failed · Waiting for a download slot"],
    ["checking","Checking other 720p sources · Attempt 1 of 2"],
    ["retaining","No usable alternative · Keeping playable copy for review"],
    ["reuse","Reusing downloaded video · Downloading replacement audio"],
    ["downloading","Downloading another 720p version"]
  ];
  for(const [recoveryStage,recoveryStatus] of stages){
    const transferring=["reuse","downloading"].includes(recoveryStage);
    Object.assign(job,{recoveryStage,recoveryStatus,state:transferring?"Downloading":"Checking alternatives"});
    view.renderQueue();
    assert.equal(find(".transferDetails").children[0].textContent,"#13 · 720p · "+recoveryStatus);
    assert.equal(!!find(".transfer"),transferring);
    assert.equal(!!find(".figures"),transferring);
    if(transferring) assert.equal(find(".percent").textContent,"75.0%");
  }
  job.state="Paused";
  view.renderQueue();
  assert.equal(find(".transferDetails").children[0].textContent,"#13 · 720p · Paused");
  assert.equal(find(".transferDetails").children[0].children[1].dataset.tone,"pending");
  assert.deepEqual(find(".queueActions").children.map(n=>n.textContent),["Resume","Cancel"]);
  delete job.recoveryStage;
  delete job.recoveryStatus;
  job.state="Checking alternatives";
  view.renderQueue();
  assert(!find(".transfer") && !find(".figures"),"Legacy discovery has stale transfer measurements too");
  Object.assign(job,{retry:true,pausable:false,state:"Network timeout"});
  view.renderQueue();
  const retryButton=()=>find(".queueActions").children.at(-1);
  assert.equal(retryButton().textContent,"Retry");
  const held=retryButton();
  view.renderQueue();
  assert.equal(retryButton(),held);
  view.snapshot.settings.rights=false;
  view.renderQueue();
  assert.equal(retryButton().disabled,true,"A permission change must disable an existing retry");
  view.snapshot.settings.rights=true;
  view.renderQueue();
  assert(!retryButton().disabled);
  view.page="completed";
  get("completedFilter").value="all";
  const saved={ticket:job.ticket,filename:"Example.mp4",state:"Saved",number:13,canDelete:true};
  view.snapshot.completed=[saved];
  view.renderQueue();
  assert(find(".openCompletedFolder").disabled);
  saved.canOpenFolder=true;
  view.renderQueue();
  assert.deepEqual(find(".queueActions").children.map(n=>n.children[0].textContent),["Open file","Open folder","Remove from list","Delete from disk…"]);
  saved.unverifiedReason="Duration mismatch";
  view.renderQueue();
  assert.equal(get("unverifiedNotice").hidden,false);
  get("dismissUnverified").click();
  view.renderQueue();
  assert.equal(get("unverifiedNotice").hidden,true);
  assert.equal(saved.unverifiedReason,"Duration mismatch");
  await find(".openCompletedFolder").click();
  assert.deepEqual({...sent[0]},{op:"openCompletedFolder",ticket:job.ticket});
  console.log("PASS: transfer folds, progress updates, controls and ticket-only Completed folder action");
}

function unavailableReviewDismissal(){
  const addresses=new Map();
  const create=(id,properties={})=>{
    const url="https://fixture.example/watch/"+id;
    addresses.set(id,url);
    return {info:{id,sourcePage:url},reviewPage:url,...properties};
  };
  const missing=create("missing",{sourceUnavailable:true,error:"HTTP 404"});
  const stream=create("stream",{sourceUnavailable:true,error:"Invalid manifest"});
  const available=create("available",{best:file(720),checked:true});
  const deferred=create("deferred",{sourceUnavailable:true,error:"Deferred",deferred:{url:"https://fixture.example/deferred"}});
  const pending=create("pending",{sourceUnavailable:true,error:"Checking",checking:true});
  const invalid=create("invalid",{error:"Set a valid height"});
  const queued=create("queued",{sourceUnavailable:true,error:"Queued"});
  const alternative=create("alternative",{sourceUnavailable:true,error:"Original failed",alternates:[file(480)]});
  const unrelated="https://fixture.example/watch/unrelated";
  const stale="https://fixture.example/watch/stale";
  const alias="https://alias.example/watch/missing";
  const original=[missing,available,stream,deferred,pending,invalid,queued,alternative];
  const view={URL,rows:[...original],reviewFilter:"selected",hlsRow:null,hlsRequest:null,
    inQueue:new Map([["queued",{}]]),reviewLimit:()=>10,reviewEditIssue:()=>"",goneFile:()=>false,
    displayedRows:()=>view.hlsRow?[view.hlsRow,...view.rows]:view.rows,
    tagKey:row=>JSON.stringify([row.info.id,row.info.sourceId]),$:()=>({hidden:true})};
  vm.runInNewContext(section("const dismissedReviewKeys=","function dismissalNotice(")+
    section("let manualReviewLinks=","async function copyText(")+
    "Object.assign(globalThis,{manualReviewLinks,dismissedReviewKeys,unavailableReviewPages,reviewDismissed});",view);
  view.manualReviewLinks.set(alias,{page:addresses.get("missing")});
  view.manualReviewLinks.set(unrelated,{page:unrelated});
  const copied=expected=>view.attentionLinksValue().urls.some(url=>url===expected);
  assert(copied(alias));
  assert.equal(view.dismissReviewRows("dismissUnavailable",create("stale",{sourceUnavailable:true})),0);
  assert.equal(view.dismissReviewRows("dismissUnavailable",missing),1);
  assert(view.reviewDismissed(missing));
  assert(!copied(alias));
  assert(copied(unrelated));
  assert.equal(view.dismissReviewRows("dismissUnavailable",missing),0);
  assert.equal(view.undoReviewDismissal(),1);
  assert.deepEqual([...view.rows],original);
  assert(copied(alias));
  assert.equal(view.dismissReviewRows("dismissUnavailable"),2,"bulk includes unavailable cards outside the Selected filter");
  assert.deepEqual([...view.rows],[available,deferred,pending,invalid,queued,alternative]);
  assert(copied(unrelated));
  assert(!copied(alias));
  assert(!copied(addresses.get("stream")));
  assert.equal(view.undoReviewDismissal(),2);
  assert.deepEqual([...view.rows],original);
  assert(copied(addresses.get("stream")));
  assert(!copied(stale));

  const liveStream=create("liveStream");
  Object.assign(view,{rows:[],hlsRow:liveStream,hlsBlock:()=>null,hlsOptions:[],
    hlsSources:[liveStream],hlsReady:null,$:()=>({hidden:false})});
  const streamPage=addresses.get("liveStream");
  view.manualReviewLinks.set(streamPage,{page:streamPage,reason:"Open TubePocket on this tab to review the stream."});
  assert(copied(streamPage),"an unchecked HLS tab must keep its collected source URL");
  assert(view.attentionLinksValue().entries.some(([url])=>url===streamPage));

  liveStream.sourceUnavailable=true;
  assert(copied(streamPage));
  assert(!view.attentionLinksValue().entries.some(([url])=>url===streamPage),
    "the failed HLS card represents its own copyable source");

  assert.equal(view.canDismissUnavailable(liveStream),true);
  view.hlsOptions=[{height:720}];
  assert.equal(view.canDismissUnavailable(liveStream),false);
  view.hlsOptions=[];
  view.hlsSources.push({height:1080});
  assert.equal(view.canDismissUnavailable(liveStream),false);
  view.hlsSources.pop();
  view.rows=[{info:liveStream.info,best:file(480)}];
  assert.equal(view.canDismissUnavailable(liveStream),false);
  view.rows=[];
  assert.equal(view.dismissReviewRows("dismissUnavailable",liveStream),1);
  assert.equal(view.undoReviewDismissal(),1);
  assert(!view.reviewDismissed(liveStream));
  console.log("PASS: unavailable dismissal across filters, copy URL isolation, queued and deferred exclusions, and Undo");
}

unavailableReviewDismissal();

async function reviewContinuity(){
  const nodes={},get=id=>nodes[id]??={};
  const messages=[],reads=[],late=[],starts=[],links=[];
  let now=0,pauseAt=60,dialog;
  const view={URL,AbortController,clearTimeout,reviewTags:{},submitting:false,inspection:0,current:"page",location:{href:"page"},panel:{},
    snapshot:{settings:{rights:true},discovery:true},online:true,suspended:false,mode:"page",
    mergedReview:false,reviewTagBusy:false,bulkCheck:null,inspectingCopies:0,hlsRequest:null,
    $:get,click:(node,fn)=>node.click=fn,performance:{now:()=>now},reviewLimit:()=>400,
    el:(tag,text)=>({text,append(...parts){this.parts=parts;},setAttribute(){},showModal(){},close(){}}),
    shadow:{append(node){dialog=node;}},startPlaylist:reviewAll=>starts.push(reviewAll?"full playlist":"playlist"),
    collectTabs:refresh=>starts.push(refresh),pasteReview:pasted=>starts.push(pasted),
    overLimit:()=>false,resetReviewTags(){view.stoppedReview=null;},manualLinks(items=[]){links.push(items);},
    setTimeout(fn,ms){return setImmediate(()=>{now+=ms;fn();});},clearTimeout:clearImmediate,setInterval(){},clearInterval(){},draw(){},reconcileTabs(){},
    selection(){view.stoppedReviewControls();},note:text=>messages.push(text),playlistMetadata:()=>({}),
    pendingReviewLinks:pending=>[...pending],loadedVideos:async()=>new Map(),reviewSite:item=>new URL(item.url).host,
    pageId:async url=>url.split("/").pop(),autoEnabled:()=>false,publicVideoPage:()=>false,
    applyPlaylist(){},appendReview:row=>view.rows.push(row),excludedTabRow:()=>false,
    submittedTabs:new Set(),tagKey:row=>row.info.id,undo:[],inspectSingle(){}};
  get("rights").checked=true;
  vm.runInNewContext(section("const providerRefusalStatuses=","function safeDraftSource(")+
    section("function reviewDialog(","function removalWarning(")+
    section('click($("scan"),','// Deferred saved rows')+
    section("function needsPageLookup(","async function checkVideo(")+
    section("async function review(list,group=", 'click($("save"),')+
    section("function removeAcceptedRows(","const unconfirmedReviews="),view);
  const entries=n=>Array.from({length:n},(_,i)=>({url:"https://example.org/watch/"+i}));
  const result=item=>({info:{id:item.id},best:file(720)});
  const group=(list,tabs=false)=>({tabs,pasted:"original links",pendingLinks:new Map(list.map(i=>[i,i.url])),
    ignored:0,duplicates:0,ignoredSummary:""});
  const resume=()=>get("resumeReview").click();
  const stop=()=>get("scan").click();
  const restart=confirm=>{
    get("startOver").click();
    return dialog.parts.at(-1).parts.at(-1).parts[Number(confirm)].click();
  };
  view.checkVideo=async item=>{
    reads.push([Number(item.id),now]);
    if(Number(item.id)===pauseAt){
      stop();
      return new Promise(resolve=>late.push(()=>resolve(result(item))));
    }
    return result(item);
  };
  await view.review(entries(380));
  assert.equal(get("reviewRemaining").textContent,"60 of 380 reviewed · 320 remaining");
  assert.equal(links.at(-1).length,0);
  assert.equal(view.rows.length,60);
  const accepted=n=>view.removeAcceptedRows(view.rows,Array.from({length:n},(_,index)=>({index})));
  accepted(12);
  assert.equal(view.rows.length,48);
  const original=Object.assign(view.rows[0],{checked:false,override:"480",quality:480,route:{},showTags:true,
    card:{remove(){}},inspections:new Map(),info:{id:"12",tags:["keep"]}});
  const before={...original};
  restart(false);
  assert.equal(starts.length,0);
  pauseAt=100;
  await resume();
  assert.equal(get("reviewRemaining").textContent,"100 of 380 reviewed · 280 remaining");
  assert.equal(view.rows.length,88);
  assert.equal(view.rows[0],original);
  assert.deepEqual({...original},before);
  assert.equal(reads[61][0],60);
  assert(reads.every((entry,i)=>!i || entry[1]-reads[i-1][1]>=1000));
  view.rows.pop(); // dismissed
  accepted(87);
  assert.equal(view.rows.length,0);
  pauseAt=-1;
  await resume();
  late.forEach(resolve=>resolve());
  await Promise.resolve();
  assert.equal(view.rows.length,280);
  assert.equal(view.rows[0].info.id,"100");
  assert.equal(get("stoppedReview").hidden,true);
  assert.match(messages.at(-1),/Reviewed 380 of 380/);
  assert.equal(reads.length,382);
  // Both slots are interrupted. Neither late reply may publish over the retry.
  view.publicVideoPage=()=>true;
  const interrupted=[];
  view.checkVideo=item=>new Promise(resolve=>{
    interrupted.push(()=>resolve(result(item)));
    if(interrupted.length===2) stop();
  });
  await view.review(entries(2));
  assert.equal(view.rows.length,0);
  assert.equal(get("reviewRemaining").textContent,"0 of 2 reviewed · 2 remaining");
  view.checkVideo=async item=>result(item);
  await resume();
  interrupted.forEach(finish=>finish());
  await Promise.resolve();
  assert.equal(view.rows.length,2);
  // A stopped lookup can report a denial after the visible review has settled.
  let refuseLate;
  view.checkVideo=()=>new Promise((resolve,reject)=>{
    refuseLate=()=>reject(error(429));
    stop();
  });
  await view.review(entries(2));
  refuseLate();
  await new Promise(setImmediate);
  view.checkVideo=()=>assert.fail("a late refusal must survive Resume");
  await resume();
  assert.equal(view.rows.length,2);
  assert(view.rows.every(row=>row.error.includes("HTTP 429")));
  // A site's refusal remains in force even after another site was interrupted.
  const mixed=entries(3),attempted=[];
  mixed[1].url="https://other.example.org/watch/1";
  view.mode="group";
  view.checkVideo=async item=>{
    attempted.push(item.id);
    if(item.id==="0") throw error(429);
    if(attempted.length===2) stop();
    return result(item);
  };
  await view.review(mixed,group(mixed));
  await resume();
  assert.deepEqual(attempted,["0","1","1"]);
  assert.match(view.rows[2].error,/HTTP 429/);
  const providerOnly=entries(2),providerGroup=group(providerOnly),heldLookups=[];
  view.mode="group";
  view.rows=[];
  view.checkVideo=async item=>{heldLookups.push(item.id);return result(item);};
  const held={href:"page",list:providerOnly,done:new Set(),pending:providerGroup.pendingLinks,nextRead:0,
    heldSites:new Map([["example.org",429]]),issues:{streamOnly:0,multiple:0,noFile:0,missingPages:0},held:0,reused:0,skipped:0};
  await view.review(providerOnly,providerGroup,held);
  assert.deepEqual(heldLookups,[]);
  assert.deepEqual(Array.from(view.rows,row=>row.error),[
    "Skipped · example.org returned HTTP 429 earlier in this review",
    "Skipped · example.org returned HTTP 429 earlier in this review"
  ]);
  view.mode="page";
  view.publicVideoPage=()=>true;
  const requests=[];
  let release;
  view.checkVideo=item=>{
    requests.push(item.id);
    if(item.id==="0") return new Promise(resolve=>release=()=>resolve(result(item)));
    return result(item);
  };
  const concurrent=view.review(entries(3));
  for(let i=0;i<5 && requests.length<3;i++) await new Promise(setImmediate);
  try{
    assert.deepEqual(requests,["0","1","2"],"the free slot must start item 2 while item 0 is pending");
    assert.deepEqual(Array.from(view.rows,row=>row.info.id),["1","2"],"ready cards must not wait for item 0");
  }finally{
    release();
    await concurrent;
  }
  assert.deepEqual(Array.from(view.rows,row=>row.info.id),["0","1","2"]);
  const directStart=now;
  view.checkVideo=async item=>result(item);
  await view.review(entries(100).map(item=>({...item,ext:"mp4"})));
  assert.equal(now,directStart,"direct links do not start page lookups");
  // A later result arrives before the first request. It must survive the gap.
  for(const tabs of [false,true]){
    const list=entries(4),requests=[];
    view.mode=tabs?"tabs":"group";
    view.checkVideo=async item=>{
      requests.push(item.id);
      if(item.id==="0" && requests.length===1) return new Promise(resolve=>late.push(()=>resolve(result(item))));
      if(item.id==="2" && requests.length===3){
        stop();
        return new Promise(()=>{});
      }
      return result(item);
    };
    await view.review(list,group(list,tabs));
    assert.equal(view.rows.length,1);
    assert.equal(view.rows[0].info.id,"1");
    assert.equal(get("reviewRemaining").textContent,"1 of 4 reviewed · 3 remaining");
    assert.equal(links.at(-1).length,0);
    const first=view.rows[0];
    await resume();
    late.at(-1)();
    await Promise.resolve();
    assert.deepEqual(requests,["0","1","2","0","2","3"]);
    assert.equal(view.rows[1],first);
    assert.deepEqual(Array.from(view.rows,row=>row.info.id),["0","1","2","3"]);
    view.checkVideo=async()=>{stop();};
    await view.review(list,group(list,tabs));
    restart(true);
    assert.equal(starts.at(-1),tabs?false:"original links");
  }
  view.mode="page";
  await view.review(entries(2));
  get("rights").checked=false;
  await resume();
  assert.equal(view.rows.length,0);
  get("rights").checked=true;
  restart(true);
  assert.equal(starts.at(-1),"playlist");
  const fullReview=entries(2);
  fullReview.reviewAll=true;
  await view.review(fullReview);
  restart(true);
  assert.equal(starts.at(-1),"full playlist");
  for(const cancel of [()=>{get("rights").checked=false;},()=>{view.location.href="changed";},()=>{}]){
    view.checkVideo=async item=>{cancel();view.scanning.abort();return result(item);};
    await view.review(entries(2));
    assert.equal(view.rows.length,0);
    assert.equal(view.stoppedReview,null);
    view.location.href="page";
    get("rights").checked=true;
  }
  console.log("PASS: 60/380, 12 accepted, 88 retained, empty review, repeated stops, pacing, late replies, tabs, restart and revocation");
}

async function savedReviewCancellation(){
  const nodes={},get=id=>nodes[id]??={focus(){}};
  const original=[{info}],messages=[];
  let finish,started,commits=0;
  const view={AbortController,$:get,click:(node,fn)=>node.click=fn,rows:original,reviewTags:{},panel:{},
    savedReview:null,reviewLimit:()=>100,savedMergeRows:()=>original,reviewDismissed:()=>false,
    current:"page",location:{href:"page"},page:"jobs",suspended:false,online:true,
    snapshot:{settings:{rights:true},pendingSources:{id:{sourceId:"first"}}},savedReviewBatch:()=>[{id:"id"}],
    savedMergePlan:()=>({additions:[]}),selection(){},renderNotice(){},note:text=>messages.push(text),
    commitSavedReview:()=>{commits++;return true;},switchPanel(){}};
  get("rights").checked=true;
  vm.runInNewContext(section("async function chooseSavedReview(","function audioMeasurements("),view);
  for(const phase of ["tabs","discovery","changed"]){
    const pending=new Promise(resolve=>{started=resolve;});
    const delayed=()=>new Promise(resolve=>{finish=resolve;started();});
    view.loadedVideos=phase==="tabs"?delayed:async()=>new Map();
    view.review=async(list,{stage})=>{await delayed();stage.complete=true;};
    const run=get("reviewPending").click();
    get("mergeSavedReview").click();
    await pending;
    assert.equal(get("reviewPanel").inert,true);
    if(phase==="changed"){
      view.snapshot.pendingSources.id.sourceId="different";
      finish();
    }else get("cancelSavedReview").click();
    await run;
    finish(new Map());
    await Promise.resolve();
    assert.equal(view.rows,original);
    assert.equal(view.busy,false);
    assert.equal(get("reviewPanel").inert,false);
    assert.equal(commits,0);
  }
  assert.match(messages.at(-1),/saved queue or review changed/);
  console.log("PASS: inline saved review cancellation during tab lookup and discovery, stale source rejection");
}

async function fileReviewLifetime(){
  let now=1000;
  const wall=10000000;
  const row={info:{id:"fixture"}};
  const hit={token:"new",path:"/synthetic/copy.mp4",fileStamp:"stamp-a"};
  const measurement={quality:720,exact:false,inspectionVersion:1,fileStamp:hit.fileStamp};
  const view={Date:{now:()=>wall+now},performance:{now:()=>now},snapshot:{folderVersion:"version",
    reviewSeconds:600,reviewRecovery:true},tagKey:r=>r.info.id,$:()=>({}),inspectingCopies:0,
    currentCandidate:()=>true,metadata:r=>r.info,bulkCheck:null,showBulkActions(){},
    send:async()=>{now+=50000;return {...measurement,expiresAt:wall+now+7200000};}};
  vm.runInNewContext(section("const reviewToken=","function currentCandidate(")+
    section("async function checkCandidate(","function sourceIssue("),view);
  view.scheduleCandidateExpiry=()=>{};
  await view.checkCandidate(row,hit,"version");
  const state=view.candidateReview(row,hit);
  assert.equal(state.expires,7251000,"deadline comes from the helper's completion time");
  state.confirmed=true;
  now=601000;
  assert.equal(view.candidateReview(row,hit).data.quality,720);
  assert.equal(view.candidateReview(row,{...hit,token:"renamed"}),state);
  now=state.expires-1;
  assert.equal(view.candidateReview(row,hit).data.quality,720);
  now++;
  assert.equal(view.candidateReview(row,hit).data,undefined);
  assert.equal(state.stale.data.quality,720);
  assert.equal(state.confirmed,false);
  await view.checkCandidate(row,hit,"version");
  assert.equal(state.confirmed,true);
  now=state.expires;
  view.candidateReview(row,hit);
  measurement.inspectionVersion++;
  await view.checkCandidate(row,hit,"version");
  assert.equal(state.confirmed,false);
  assert.notEqual(view.candidateReview(row,{...hit,fileStamp:"stamp-b"}),state);
  console.log("PASS: authoritative file expiry, stable stamps, retained stale evidence and inspection version");
}

async function checkpointScale(){
  const sourceId=index=>"src"+index.toString(16).padStart(61,"0");
  const entries=Array.from({length:359},(_,index)=>({
    id:"demo"+index,url:"https://fixture.example/watch/"+index,title:"Demo "+index
  }));
  entries.reported=380;
  const original=entries.map((entry,index)=>({
    info:{id:entry.id,sourceId:sourceId(index),sourcePage:entry.url,title:entry.title,tags:["local"]},
    best:{url:"https://fixture.example/stream.m3u8?token=secret",height:1080,choice:"HLS_SECRET",rendition:"secret"},
    checked:index<164,quality:index===1?1080:null,ignoreFolderMatches:index===200,
    route:{selected:{path:"/synthetic/destination",choice:"ROUTE_SECRET"}},folderCandidates:[]
  }));
  const key=row=>JSON.stringify([row.info.id,row.info.sourceId]);
  const upgradeChoices=new Map(original.slice(0,164).map((row,index)=>[key(row),{selected:true,
    copies:Array.from({length:index<18?2:1},(_,copy)=>({path:"/synthetic/"+index+"-"+copy+".mp4",selected:true}))}]));
  original[2].info.title="https://fixture.example/download?token=secret";
  original[2].info.tags=["local","Authorization: Bearer secret"];
  original[6].info.sourcePage="https://fixture.example/watch/6?token=secret";
  const tagState={batch:new Map([[key(original[1]),{base:["original"],tags:["kept"],omitted:new Set(["hidden"])}]]),
    items:new Map([[key(original[1]),{tags:["kept"],removed:new Set(["old="]),edit:{mode:"replace",tags:["kept"]}}]])};
  const noEffects={addEventListener(){}};
  const view={URL,latestDismissal:null,reviewDraft:{write:Promise.resolve()},mode:"page",mergedReview:false,rows:original,
    current:"https://fixture.example/list",location:{href:"https://fixture.example/list",origin:"https://fixture.example"},
    providers:{ph:"fixture.example",xh:"other.example"},reviewUpgradeChoices:upgradeChoices,reviewTags:tagState,dismissedReviewKeys:new Set([key(original[200])]),
    submittedTabs:new Set(),reviewDismissed:()=>false,privateWindow:()=>false,tagKey:key,
    tidy:(value,n)=>value.trim().slice(0,n),videoPageURL:value=>new URL(value),providerPage:()=>false,xvId:()=>false,
    displayedRows:()=>view.rows,shadow:noEffects,click(){},$:()=>({checked:true}),
    attentionLinksValue:()=>({entries:[]}),manualLinks() {},
    setTimeout:()=>1,clearTimeout(){},draw(){},note(){},busy:false,online:true,suspended:false,
    snapshot:{settings:{rights:true},reviewRecovery:true,reviewSeconds:600,folderVersion:"scope"},
    resetReviewTags(){view.reviewTags={batch:new Map(),items:new Map()};},
    performance:{now:()=>0},inspectingCopies:0,hlsRequest:null,panel:{hidden:false},bulkCheck:null,bulkScope:()=>true,
    showBulkActions(){},renderFolderCandidates(){},matchLabel(){},selection(){},recordDebug(){},debugSession:null
  };
  vm.runInNewContext(section("function admittedChoices(","function jobs(")+
    section("function needsUpgradeSource(","function finishDecision(")+
    section("function safeRecoveryPage(","function pastedPage(")+
    section("const providerRefusalStatuses=","function approvedFile(")+
    section("function acceptedRows(","function acceptedFromQueue("),view);
  const pendingId="a".repeat(32);
  const state={list:entries,done:new Set(entries.slice(0,343)),playlist:{title:"Synthetic playlist",tags:["local"]},
    heldSites:new Map([["fixture.example",429],["generic.example",403],["other.example",404]])};
  const active={id:"b".repeat(32),href:view.current,sourcePage:view.current,state,
    submissions:new Map([[pendingId,original.slice(0,5).map(key)]]),accepted:new Set()};
  view.rows=original.slice(0,343);
  state.previouslyDownloaded=238;
  assert.equal(view.reviewDraftValue(active).previouslyDownloaded,238);
  state.previouslyDownloaded=0;
  entries.reviewAll=true;
  assert.equal(view.reviewDraftValue(active).reviewAll,true);
  delete entries.reviewAll;
  const draft=JSON.parse(JSON.stringify(view.reviewDraftValue(active)));
  assert.equal(draft.items.length,359);
  assert.equal(draft.reported,380);
  assert.deepEqual(draft.refused,[["ph",429]]);
  assert.equal(JSON.stringify(draft).includes("generic.example"),false);
  assert.equal(draft.items.filter(item=>!item.done).length,16);
  assert.equal(draft.rows.filter(row=>row.checked).length,164);
  assert.equal(draft.upgrades.length,164);
  assert.equal(draft.upgrades.reduce((n,choice)=>n+choice.copies.length,0),182);
  assert.equal(JSON.stringify(draft).includes("secret"),false);
  assert.equal(JSON.stringify(draft).includes("SECRET"),false);
  assert.equal(draft.rows[1].destination,"/synthetic/destination");
  assert.equal(draft.rows[6].info.sourcePage,undefined);
  const first={index:0,ticket:"1".repeat(16)},third={index:2,ticket:"3".repeat(16)};
  for(const bad of [[first,first],[{...first,index:5}],[third,first],[first,{...third,ticket:first.ticket}]]){
    assert.equal(view.draftReceiptKeys(draft.submissions,{[pendingId]:{accepted:bad}}).size,0);
  }
  assert.equal(view.draftReceiptKeys(draft.submissions,{}).size,0);
  view.reviewDraft={write:Promise.resolve(),pending:draft,revision:"one"};
  const writes=[];
  view.send=async command=>{
    if(command.op==="reviewReceipt") return {receipts:{[pendingId]:{accepted:[first,third]}}};
    writes.push(command);
    return {revision:"two"};
  };
  await view.resumeReviewDraft();
  assert.equal(writes.length,1);
  assert.equal(writes[0].revision,"one");
  assert.deepEqual(view.latestDismissal.rows.map(row=>row.info.id).join(),"demo200");
  assert(writes[0].draft.dismissed.includes(key(original[200])));
  assert(writes[0].draft.rows.some(row=>row.info.id==="demo200"));
  assert(!view.rows.some(row=>["demo0","demo2","demo200"].includes(row.info.id)));
  assert.equal(view.rows[0].info.id,"demo1");
  assert.equal(view.rows[0].best,undefined);
  assert.equal(view.rows[0].draftSelection,true);
  assert.equal(view.rows[0].quality,1080);
  assert.equal(view.rows[0].draftDestination,"/synthetic/destination");
  assert(view.reviewTags.batch.get(key(original[1])).omitted.has("hidden"));
  assert(view.reviewTags.items.get(key(original[1])).removed.has("old="));
  assert.equal(view.stoppedReview.list.length-view.stoppedReview.done.size,16);
  assert.equal(view.stoppedReview.heldSites.size,1);
  assert.equal(view.stoppedReview.heldSites.get("fixture.example"),429);
  const savedProgress=view.restoreDraftProgress({mode:"saved",items:[
    {sourcePage:entries[1].url,id:entries[1].id,height:720,fixedQuality:false,done:false}
  ]});
  assert.equal(savedProgress.group.recovered,true);
  assert.equal(savedProgress.list[0].height,720);
  assert.equal(savedProgress.list[0].fixedQuality,false);
  assert.equal(view.rows[0].reviewOrder,1);
  assert.equal(writes[0].draft.submissions.length,0);
  await view.checkpointReviewDraft(true);
  assert.equal(writes.length,1,"unchanged checkpoint must not rewrite the draft");
  // Reattach saved edits only when the helper still identifies this source.
  Object.assign(view.snapshot,{
    jobs:[{id:"demo9"}],completed:[{id:"demo10"},{id:"demo1"}],
    pending:[1,3,4].map(i=>({id:"demo"+i,height:720})),
    pendingSources:{demo1:{sourceId:sourceId(1),sourcePage:entries[1].url},
      demo3:{sourceId:sourceId(1)},demo4:{sourceId:sourceId(4),sourcePage:entries[3].url}},
    pendingTags:{demo1:["saved"]},pendingPreferences:{demo1:{fixedQuality:true}}
  });
  view.applyPlaylist=()=>{};
  view.reviewDraft={write:Promise.resolve(),pending:{...draft,mode:"saved"},revision:"two"};
  await view.resumeReviewDraft();
  assert(!view.rows.some(row=>["demo9","demo10"].includes(row.info.id)));
  assert.equal(view.rows[0].recovery.height,720);
  assert.equal(view.rows[0].deferred.height,720);
  const restored=view.rows[0];
  restored.folderCandidates=[{}];
  assert(view.needsUpgradeSource(restored));
  view.reviewUpgradeChoices.set(key(restored),{selected:false});
  assert(!view.needsUpgradeSource(restored));
  view.reviewUpgradeChoices.delete(key(restored));
  assert(view.needsUpgradeSource(restored));
  assert.equal(view.rows[0].recovery.fixedQuality,true);
  assert.deepEqual(view.rows[0].recovery.savedTags,["saved"]);
  for(const id of ["demo3","demo4"]) assert.equal(view.rows.find(row=>row.info.id===id).recovery,undefined);
  view.reviewDraft={write:Promise.resolve()};
  view.reviewTagBusy=false;
  view.autoReview=()=>{};
  view.send=async()=>{throw Object.assign(new Error("Temporary timeout"),{offline:true});};
  view.loadReviewDraft();
  await assert.rejects(view.reviewDraft.loading,/timeout/);
  await new Promise(setImmediate);
  assert.equal(view.reviewDraftBlocks(),true);
  view.snapshot.reviewDraftRevision="previous";
  let readsOfDraft=0;
  view.send=async()=>{
    if(++readsOfDraft===1){
      view.snapshot.reviewDraftRevision="next";
      return {draft:null,revision:"previous"};
    }
    return {draft,revision:"next"};
  };
  view.loadReviewDraft();
  await view.reviewDraft.loading;
  await new Promise(setImmediate);
  assert.equal(readsOfDraft,2);
  assert.equal(view.reviewDraft.pending.id,draft.id);
  view.reviewDraft={write:Promise.resolve()};
  view.send=async()=>{throw new Error("Review draft is unreadable or newer.");};
  view.loadReviewDraft();
  await assert.rejects(view.reviewDraft.loading,/newer/);
  await new Promise(setImmediate);
  assert.equal(view.reviewDraftBlocks(),false);
  view.beginReviewDraft(state);
  assert.equal(view.reviewDraft.active,undefined);
  assert.match(view.reviewDraft.error,/without draft saving/);

  vm.runInNewContext(section("function needsPageLookup(","async function checkVideo(")+section("async function refreshDraftSources(",'click($("refreshDraftSources"),'),view);
  const heldSites=new Map([["fixture.example",429]]),reads=[];
  const targets=["fixture.example","other.example","other.example","allowed.example"].map((site,i)=>{
    const info={id:"item"+i,sourceId:sourceId(i)};
    return {info,deferred:{site,info},draftSelection:true};
  });
  Object.assign(view,{rows:targets,AbortController,location:{href:view.current},reviewDraft:{active:{state:{heldSites}}},
    reviewSite:item=>item.site,matchHistory(){},eligible:()=>true,
    checkVideo:async item=>{
      reads.push(item.site);
      if(item.site==="other.example") throw error(403);
      return {best:file(720),info:item.info};
    },setTimeout:fn=>fn(),async checkpointReviewDraft(){}});
  await view.refreshDraftSources(targets);
  assert.deepEqual(reads,["other.example","allowed.example"]);
  assert.equal(heldSites.get("other.example"),403);
  assert.equal(targets[3].checked,true);
  assert(targets.slice(0,3).every(row=>row.deferred));

  view.reviewTags.heldSites=heldSites;
  const late={deferred:{site:"late.example"}};
  targets.push(late);
  let refuse,attempts=0;
  view.checkVideo=()=>new Promise((_,reject)=>{attempts++;refuse=reject;});
  const checking=view.refreshDraftSources([late]);
  view.scanning.abort();
  await checking;
  refuse(error(429));
  await new Promise(setImmediate);
  assert.equal(heldSites.get("late.example"),429);
  await view.refreshDraftSources([late]);
  assert.equal(attempts,1);
  const nodes={bulkProblems:{lastElementChild:{replaceChildren(){}}}};
  view.$=id=>nodes[id]??={checked:true};
  for(const [index,row] of original.entries()){
    if(index<292) row.folderCandidates=[{token:"file"+index,path:"/synthetic/file"+index}];
    row.inspections=new Map();
  }
  view.rows=original;
  view.snapshot.candidateInspection=true;
  view.fileCheckIssue=()=>"";
  vm.runInNewContext(section("function duplicateWork(","function upgradeAction(")+section("const reviewToken=","function currentCandidate(")+
    section("async function checkDuplicates(",'click($("checkDuplicates"),'),view);
  let requests=0,warm=false;
  view.checkCandidate=async(row,hit)=>{
    requests++;
    const state=view.candidateReview(row,hit);
    state.expires=5000;
    return state.data={quality:720,reused:warm && row.info.id!=="demo0"};
  };
  const cold=await view.checkDuplicates();
  assert.deepEqual([cold.done,cold.probed,cold.reused,requests],[292,292,0,292]);
  view.candidateReview(original[0],original[0].folderCandidates[0]).expires=0;
  requests=0;
  const selective=await view.checkDuplicates();
  assert.deepEqual([selective.done,selective.probed,selective.reused,requests],[292,1,291,1]);
  for(const row of original) row.inspections.clear();
  warm=true;
  requests=0;
  const restarted=await view.checkDuplicates();
  assert.deepEqual([restarted.done,restarted.probed,restarted.reused,requests],[292,1,291,292]);
  console.log("PASS: 359 of 380 draft, 164 upgrades, 182 copies, restart receipts, 292 cold checks, one probe on selective and warm runs");
}

async function bulkForgetConfirmation(){
  const shown=[{id:"one",height:720},{id:"two",height:1080}];
  const requests=[];
  const button={};
  const view={snapshot:{pending:shown,pendingRevision:"shown"},$:()=>button,
    click:(node,fn)=>node.click=fn,command:async request=>requests.push(request),
    confirm:()=>{
      view.snapshot={pending:[...shown],pendingRevision:"revised"};
      return true;
    }};
  vm.runInNewContext(section('click($("clearPending"),','function forgetOperation('),view);
  await button.click();
  assert.equal(requests.length,1);
  assert.equal(requests[0].op,"clearPending");
  assert.equal(requests[0].pending,shown);
  assert.equal(requests[0].revision,"shown");
  view.confirm=()=>false;
  await button.click();
  assert.equal(requests.length,1);
  console.log("PASS: bulk forget uses the revision captured before confirmation");
}

function downloadIntents(){
  const first={checked:true,info:{id:"a",sourcePage:"page"},best:file(1080)};
  const view={
    rows:[first,{checked:false}],snapshot:{settings:{rights:true},reviewRecovery:true,candidateInspection:true,
      folderVersion:"v1",routeVersion:"routes",destination:{path:"target"}},
    current:"page",location:{href:"page"},reviewTags:{},suspended:false,submitting:false,
    permittedReview:()=>true,reviewAccessIssue:()=>!view.snapshot.settings.rights,
    streamPicked:()=>false,hlsRow:null,tagKey:r=>r.info.id,chosenFile:r=>r.best,editedTags:r=>r.tags,
    config:()=>view.snapshot.settings,autoEnabled:()=>true,queueMicrotask:fn=>calls.push(fn)
  };
  const calls=[];
  vm.runInNewContext(section("let downloadRequest,upgradeRequest,","function comparisonReady(")+
    "this.intent=()=>downloadRequest;",view);
  view.requestDownload();
  const pending=view.intent();
  assert(pending && view.validRequest(pending));
  view.rows.push({checked:true,info:{id:"b"},best:file(720)});
  view.requestDownload();
  assert.equal(view.intent(),pending);
  assert.equal(pending.cards.length,1);
  view.scheduleProgress();
  assert.equal(calls.length,1);
  first.route={selected:{path:"one"}};
  assert(view.validRequest(pending));
  for(const [owner,key,value] of [[first.route.selected,"path","two"],[view.rows[1],"checked",true],[first,"checked",false],
      [first,"queued",true],[first,"conflict",true],[first,"best",file(720)],
      [first,"tags",["changed"]],[view,"reviewTags",{}],[view.snapshot,"folderVersion","v2"],
      [view.snapshot.settings,"rights",false],[view.location,"href","other"],[view,"suspended",true]]){
    const before=owner[key];
    owner[key]=value;
    assert(!view.validRequest(pending),key);
    owner[key]=before;
    assert(view.validRequest(pending),key);
  }
  view.cancelRequest();
  assert(!view.intent());
  console.log("PASS: request coalescing, frozen membership and invalidation on changed source, destination, selection or access");
}

async function queueRecovery(){
  const destination={path:"/Downloads",folderId:"3:5"};
  const records=[],parts=[];
  let now=0;
  const entries=Array.from({length:100},(_,i)=>({
    item:{info:{id:String(i),title:"Fixture "+i},best:{height:1080,url:"https://media.example.org/"+i+"?value="+"x".repeat(44000)},
      fixedQuality:true,editedTags:["saved "+i],playlistMeta:{title:"Group",tags:[]}},
    upgrade:{remove:i%2===0,tokens:["original"+i]}
  }));
  const view={Blob,snapshot:{destination,folderVersion:"scope",retainGroupReviews:true,reviewSeconds:600},
    newPageToken:()=>"a".repeat(32),current:"page",location:{href:"page"},rows:[],panel:{hidden:false},
    resumeDialog:{recoveryEntries:entries.map((_,i)=>({row:{best:{choice:String(i),rendition:"bound"}}}))},
    performance:{now:()=>now},$:()=>({checked:true}),reviewLimit:()=>64,
    send:async data=>{
      assert.equal(data.op,"saveRecovery");
      assert.equal(data.approved,true);
      assert.equal(data.offset,records.length);
      assert.equal(data.total,100);
      assert(new Blob([JSON.stringify(data)]).size<4000000);
      parts.push(data.rows.length);
      records.push(...data.rows);
      return records.length<100?{staged:records.length}:{rows:records.map(r=>({id:r.id,recoveryKey:"key"+r.id}))};
    }};
  vm.runInNewContext(section("async function saveApprovedBatch(","function submissionRow(")+
    section("function batchEnd(","function acceptedRows(")+
    section("let nextReviewPoll=","async function status()"),view);
  const saved=await view.saveApprovedBatch(entries);
  assert.deepEqual(parts,[64,36]);
  assert.equal(saved[99].recoveryKey,"key99");
  assert.equal(records[37].upgrade.remove,false);
  assert.equal(records[38].upgrade.remove,true);
  assert.equal(records[37].destination.folderId,"3:5");
  assert.equal(records[37].editedTags[0],"saved 37");
  assert.equal(records[37].playlistMeta.title,"Group");
  for(const time of [0,301000,602000]){
    now=time;
    const renewed=[...view.groupReviewChoices(),...view.groupReviewChoices()];
    assert.deepEqual(renewed,entries.map(e=>e.item.info.id));
    assert.equal(view.groupReviewChoices(),undefined);
  }
  view.resumeDialog=null;
  now+=602000;
  assert.equal(view.groupReviewChoices(),undefined);
  console.log("PASS: complete 100-upgrade checkpoint over the request limit, choice renewal over 600 seconds and dialog closure");
}

let complete=false;
process.on("beforeExit",()=>{
  if(!complete && !process.exitCode) assert.fail("Review contract sequence stopped before completing");
});
run().then(queueRecovery).then(downloadIntents).then(compactReview).then(waitingEditor).then(copySources).then(reviewRetention).then(stagedSavedReview).then(savedReviewCancellation).then(reviewRemoval)
  .then(bulkReview).then(fileReviewLifetime).then(checkpointScale).then(bulkForgetConfirmation).then(incompleteQuality).then(reviewContinuity).then(typedOpaquePlayerSources).then(streamCardDiagnostics).then(transferControls)
  .then(require("./scheduler_contract.cjs")).then(()=>{require("./tab_contract.cjs");complete=true;})
  .catch(error=>{console.error(error);process.exitCode=1});
