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
const context={
  performance:{now:()=>0}, document:{}, DOMException, snapshot:{settings,discovery:true,hls:true}, $:name=>controls[name],
  retrySite:()=>false, lastCheck:null, rows:[], pageToken:"token", singleId:"id", current:"page", location:{href:"page"},
  samePage:()=>true, reviewedHeight:()=>0, inspectPage:()=>({videos:[low]}), closePage:()=>assert.fail("eligible tab closed")
};
vm.runInNewContext([
  section("const codec=f=>","function qualityFiles("),
  section("function meetsMinimum(","function chosenFile("),
  section("function candidates(","function showChoice("),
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

async function stagedSavedReview(){
  const pendingControl={scan:{},rights:{checked:true},hls:{hidden:true},results:{append:()=>{}}};
  const makeRow=(id,quality=1080)=>({info:{id,title:"Fixture "+id,sourceId:"source "+id},
    best:file(1080),alternates:[file(720)],quality,checked:true,matchQuality:0,route:{},inspections:new Map()});
  const fixture=Array.from({length:100},(_,i)=>makeRow("item"+i));
  const tags=new Map([[fixture[0].info.id,["Edited"]]]);
  const manual=new Map([["https://example.org/watch/unvisited",{reason:"Unvisited"}]]);
  const view={rows:fixture,hlsRow:null,mode:"tabs",mergedReview:false,$:id=>pendingControl[id], AbortController,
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
  vm.runInNewContext(section("const dismissedReviewKeys=", "function dismissalNotice(")+
    section("function matchingReview(", "function showSavedReviewChoices(")+
    section("function liveSavedReview(", "function savedReviewDialog(")+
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
  assert.equal(view.dismissCurrentRows(),2);
  assert.equal(view.rows.length,101);
  assert.equal(view.reviewDismissed(originals[0]),true);
  assert.equal(view.commitSavedReview(prepared,true),true);
  assert.equal(view.rows.length,101);
  // An accepted row can disappear while Undo is available.
  view.rows=view.rows.filter(row=>row!==originals[1]);
  assert.equal(view.undoCurrentRows(),2);
  assert.equal(view.rows.length,102);
  assert.deepEqual([...view.rows].slice(0,3),[originals[0],originals[2],originals[3]]);
  assert.equal(view.reviewDismissed(originals[0]),false);
  assert.equal(view.undoCurrentRows(),0);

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
  assert.equal(view.dismissCurrentRows(),3);
  assert.equal(view.undoCurrentRows(),3);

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
  const view={performance:{now:()=>now},snapshot:{folderVersion:"one"},tagKey:r=>r.info.id,
    chosenFile:r=>r.best,upgradeContext:r=>r.info.id,currentCandidate:()=>true,hlsRow:null,
    reviewIssue:()=>null,priorFor:()=>null,reviewFilter:"all",reviewTagBusy:false,showExceptions:()=>{},
    meetsMinimum:f=>f?.height>=720,goneFile:()=>false};
  vm.runInNewContext(section("const reviewToken=","function currentCandidate(")+
    section("function upgradeTarget(","function reviewIssue(")+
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
  const buttons={rights:{checked:true}};
  Object.assign(view,{online:true,current:"page",location:{href:"page"},busy:false,inspectingCopies:0,
    reviewTags:{},displayedRows:()=>[row],matchLabel:()=>{},renderFolderCandidates:()=>{},
    shadow:{querySelector:()=>null},$:key=>buttons[key]??={},clearTimeout:()=>{},
    setTimeout:(callback,ms)=>{assert.equal(ms,1000);expire=callback;}});
  Object.assign(view.snapshot,{candidateInspection:true,settings:{rights:true}});
  view.bulkCheck={review:view.reviewTags,href:"page",version:"one",total:2,done:2,failures:[]};
  view.showBulkActions();
  assert.match(buttons.bulkProgress.textContent,/1 eligible/);
  assert.equal(buttons.bulkUpgrade.hidden,false);
  view.scheduleCandidateExpiry(low.expires);
  now=2000;
  expire();
  assert.match(buttons.bulkProgress.textContent,/0 eligible/);
  assert.equal(buttons.bulkUpgrade.hidden,true);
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
  for(const failure of [Object.assign(new Error("Disconnected"),{offline:true}),
                        Object.assign(new Error("Permission revoked"),{issue:{reason:"review_scope_changed"}})]){
    const result=await queue(failure);
    assert.deepEqual(result.requests,["a","b"]);
    assert.equal(result.added,1);
    assert.ok(result.stopped);
  }
  selected[1].entries[0].state.data.quality=480;
  assert.deepEqual(await queue(),{requests:["a","c"],added:2,stopped:""});
  console.log("PASS: mixed duplicate qualities, evidence, expiry, sequential revalidation, refusal and lost authority");
}

async function reviewRetention(){
  const controls={rights:{checked:true},pattern:{checkValidity:()=>true},scan:{},sticky:{},results:{append:()=>{}}};
  const state={jobs:[],completed:[],seen:{},destination:{path:"/fixture",folderId:"folder"},
    settings:{rights:true,compareFolders:[]},watch:{}};
  const sent=[],removed=[],watch=[],notices=[],views=[];
  const view={
    $:name=>controls[name],rows:[],mode:"tabs",autoStarted:true,reviewTags:{},
    undo:[],mergedReview:false,tagKey:r=>JSON.stringify([r.info.id,r.info.sourceId]),
    matchHistory:()=>{},videoCard:row=>row.card,
    current:"fixture",location:{href:"fixture"},suspended:false,busy:false,reviewTagBusy:false,hlsRequest:null,
    snapshot:state,navigation:0,sequence:0,document:{hidden:false},panel:{hidden:false},Blob,
    selection:()=>view.rows.filter(row=>row.checked),chosenFile:row=>row.best,editedTags:row=>row.tags,
    qualityDecision:()=>undefined,priorFor:()=>undefined,autoClose:()=>true,routing:()=>false,
    config:()=>({rights:true}),flush:async()=>{},debugSession:null,debugFailure:()=>({}),
    note:message=>notices.push(message),jobs:reply=>{view.snapshot=reply},draw:()=>{},
    notifyAccepted:reply=>watch.push(reply.watch),trackTransfer:()=>{},recordDebug:()=>{},
    reveal:()=>{},switchPanel:page=>views.push(page),inspectSingle:()=>{},linkState:()=>"linked",
    status:async()=>assert.fail("Unexpected status poll")
  };
  vm.runInNewContext(section("const dismissedTabs=", "// A page stylesheet")+
    section("const dismissedReviewKeys=", "function dismissalNotice(")+
    section("function appendReview(", "function draw(")+
    section("function comparisonInput(", "function showExceptions(")+
    section("function approvedFile(", "async function refreshReviews(")+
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
  assert.equal(view.dismissCurrentRows(),1);
  await view.submit(false);
  assert.deepEqual(sent.map(call=>call.rows.map(row=>row.info.id).join()),[fresh.info.id]);
  view.restoredTab({...current});
  view.restoredTab({...fresh});
  assert.deepEqual([...view.rows],[untouched]);
  assert.equal(view.undoCurrentRows(),1);
  assert.deepEqual([...view.rows],[current,untouched]);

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
  Object.assign(context,{busy:false,notices:{videos:"Ready"},note:text=>context.notices.videos=text,
    Math:Object.assign(Object.create(Math),{random:()=>0.5}),performance:{now:()=>elapsed},
    setTimeout:(resume,delay)=>{waits.push(delay);elapsed+=delay;resume();}});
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
  assert.equal(context.notices.videos,"Ready");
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
run().then(reviewRetention).then(stagedSavedReview).then(reviewRemoval).then(bulkReview).catch(error=>{console.error(error);process.exitCode=1});
