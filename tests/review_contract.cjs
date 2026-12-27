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
run().catch(error=>{console.error(error);process.exitCode=1});
