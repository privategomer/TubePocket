const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const {test} = require("node:test");

const source = fs.readFileSync(process.env.TAB_CONTRACT_SOURCE || path.join(__dirname,"../pocket.template.js"),"utf8");
const start = source.indexOf("function readBrowserTabs(");
const first = start === -1 ? source.indexOf("async function loadedVideos(") : start;
const last = source.indexOf('click($("refreshTabs"),',first);
assert(first >= 0 && last > first);

const page = "https://fixture.example/watch/active";
const savedPage = "https://fixture.example/watch/checkpoint";
const info = {id:"web"+"a".repeat(61),title:"Activated fixture"};
const liveTabs = {one:{tubePocket:{page,info,token:"b".repeat(32),best:{height:720}}}};
const session = {status:"ready",revision:"fixture",urls:[savedPage]};

function fixture(){
  const timers = new Map(), browser = [], requests = [], reviews = [], notes = [];
  let nextTimer = 0;
  const fields = {rights:{checked:true},scan:{hidden:false}};
  const view = {
    URL,Map,Set,document:{hidden:false},mode:"tabs",page:"videos",tabSupport:true,
    reviewTags:{},stoppedReview:null,mergedReview:false,current:page,location:new URL(page),
    rows:[{info}],panel:{hidden:false},busy:false,suspended:false,
    snapshot:{discovery:true,settings:{rights:true}},privateWindow:()=>false,
    $:id=>fields[id],GM_getTabs:callback=>browser.push(callback),
    setTimeout:(callback,ms)=>{const id=++nextTimer;timers.set(id,{callback,ms});return id;},
    clearTimeout:id=>timers.delete(id),
    send:request=>new Promise((resolve,reject)=>requests.push({request,resolve,reject})),
    groupLinks:input=>({list:input?input.split("\n").map(url=>({url})):[]}),
    review:async entries=>{reviews.push(Array.from(entries,item=>item.url));},
    note:message=>notes.push(message),selection:()=>{},overLimit:()=>false,
    dismissedTabs:new Set(),submittedTabs:new Set(),playlistPage:()=>false
  };
  vm.runInNewContext(source.slice(first,last),view);
  function runTimer(ms){
    const timer=[...timers].find(([,value])=>value.ms===ms);
    assert(timer,"Expected a timer at "+ms+" ms");
    timers.delete(timer[0]);
    return timer[1].callback();
  }
  return {view,browser,requests,reviews,notes,fields,timers,runTimer};
}

test("collection starts both independent requests before either responds",async()=>{
  const {view,browser,requests,reviews,timers}=fixture();
  const collecting=view.collectTabs(false);
  assert.equal(browser.length,1);
  assert.equal(requests.length,1);
  assert.equal(requests[0].request.op,"collectTabs");
  assert.equal(requests[0].request.approved,true);
  requests[0].resolve(session);
  browser[0](liveTabs);
  await collecting;
  assert.deepEqual(reviews,[[savedPage,page]]);
  assert.deepEqual([...timers.values()].map(timer=>timer.ms),[8000]);
});

test("reconciliation uses its current session response and manual refresh requests a fresh one",async()=>{
  const {view,browser,requests,reviews,runTimer}=fixture();
  view.reconcileTabs();
  const reconciling=runTimer(8000);
  requests[0].resolve(session);
  await new Promise(setImmediate);
  assert.equal(browser.length,1);
  assert.equal(requests.length,1);
  browser[0](liveTabs);
  await reconciling;
  assert.deepEqual(reviews,[[savedPage,page]]);

  const refreshing=view.collectTabs(true);
  assert.equal(requests.length,2);
  requests[1].resolve({...session,revision:"second",urls:[]});
  browser[1](liveTabs);
  await refreshing;
  assert.deepEqual(reviews,[[savedPage,page],[page]]);
});

test("refresh preserves the existing review when the browser callback is missing",async()=>{
  const {view,browser,requests,reviews,notes,runTimer}=fixture();
  const previous=view.rows;
  const refreshing=view.collectTabs(true);
  requests[0].resolve(session);
  runTimer(1000);
  await refreshing;
  assert.equal(view.rows,previous);
  assert.deepEqual(reviews,[]);
  assert.match(notes.at(-1),/Could not read activated tabs/);
  browser[0](liveTabs);
  await Promise.resolve();
  assert.equal(view.rows,previous);
  assert.deepEqual(reviews,[]);
});

test("first collection uses the checkpoint and retries the missing browser callback",async()=>{
  const {view,browser,requests,reviews,notes,runTimer}=fixture();
  const collecting=view.collectTabs(false);
  requests[0].resolve(session);
  runTimer(1000);
  await collecting;
  assert.deepEqual(reviews,[[savedPage]]);
  assert.match(notes.at(-1),/Firefox session only/);
  browser[0](liveTabs);
  await Promise.resolve();
  assert.deepEqual(reviews,[[savedPage]]);

  const reconciling=runTimer(8000);
  requests[1].resolve(session);
  await new Promise(setImmediate);
  assert.equal(browser.length,2);
  browser[1](liveTabs);
  await reconciling;
  assert.deepEqual(reviews,[[savedPage],[savedPage,page]]);
});

test("a session response from a previous review cannot initiate a refresh",async()=>{
  const {view,browser,requests,reviews,runTimer}=fixture();
  view.reconcileTabs();
  const reconciling=runTimer(8000);
  view.reviewTags={};
  requests[0].resolve(session);
  await new Promise(setImmediate);
  assert.deepEqual(browser,[]);
  await reconciling;
  assert.deepEqual(reviews,[]);
});

test("losing permission before collection completes discards the pending response",async()=>{
  const {view,browser,requests,reviews,fields}=fixture();
  const collecting=view.collectTabs(false);
  const previous=view.rows;
  fields.rights.checked=false;
  requests[0].resolve(session);
  browser[0](liveTabs);
  await collecting;
  assert.equal(view.rows,previous);
  assert.deepEqual(reviews,[]);
});

test("a newer tab collection supersedes a pending response",async()=>{
  const {view,browser,requests,reviews}=fixture();
  const prior=view.collectTabs(false);
  const newer=view.collectTabs(false);
  requests[0].resolve(session);
  browser[0](liveTabs);
  await prior;
  assert.deepEqual(reviews,[]);
  requests[1].resolve({...session,revision:"second",urls:[]});
  browser[1](liveTabs);
  await newer;
  assert.deepEqual(reviews,[[page]]);
});

test("missing browser callback preserves a live-tab review without helper session access",async()=>{
  const {view,browser,requests,reviews,notes,runTimer}=fixture();
  view.snapshot.discovery=false;
  const previous=view.rows;
  const refreshing=view.collectTabs(true);
  runTimer(1000);
  await refreshing;
  assert.deepEqual(requests,[]);
  assert.equal(view.rows,previous);
  assert.deepEqual(reviews,[]);
  assert.match(notes.at(-1),/Could not read activated tabs/);
  browser[0](liveTabs);
  await Promise.resolve();
  assert.equal(view.rows,previous);
});
