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

async function exercise(fault){
  const id="a".repeat(32),destination={path:"/Downloads",folderId:"3:5"};
  const entries=Array.from({length:338},(_,index)=>({
    item:{info:{id:String(index),title:"Fixture "+index,tags:["original"]},
      best:{height:720,ext:"mp4",url:"https://media.example.org/"+index+".mp4"},
      fixedQuality:true,fixedAudio:false,editedTags:["saved"],repeat:123,
      decision:{mode:"repeat",revision:"prior"},tab:"b".repeat(32)},
    upgrade:index===65?{remove:true,tokens:["checked"]}:undefined
  }));
  const accepted=entries.map((_,index)=>({index,ticket:index.toString(16).padStart(16,"0")}));
  let records=[],checks=0;
  const settled=[];
  const view={Blob,snapshot:{destination,routeVersion:"routes",folderVersion:"scope",reviewRecovery:true},
    config:()=>({pattern:"{title}",minimum:720}),queueReceiptMissing:"receipt unavailable",
    checkpointSubmission:async items=>{
      assert.equal(items.length,338);
      return id;
    },
    finishDraftSubmission:(key,receipt)=>settled.push([key,receipt]),
    send:async message=>{
      const data=JSON.parse(JSON.stringify(message));
      assert.equal(data.op,"saveRecovery");
      assert.equal(data.batchId,id);
      assert.equal(data.persistent,true);
      assert.equal(data.total,entries.length);
      assert.equal(data.destination,destination.path);
      assert.equal(data.folderId,destination.folderId);
      assert.equal(data.pattern,"{title}");
      assert.equal(data.routeVersion,"routes");
      assert.equal(data.folderVersion,"scope");
      assert.equal(data.offset,records.length);
      assert(data.rows.length<=64);
      records.push(...data.rows);
      if(records.length<entries.length) return {staged:records.length};
      if(fault==="lost") throw Object.assign(new Error("offline"),{offline:true});
      if(fault==="invalid") return {accepted,added:[]};
      return {accepted,added:accepted.map(r=>r.ticket)};
    }};
  vm.runInNewContext(section("async function admitSelection(","function submissionRow(")+
    section("function batchEnd(","function acceptedFromQueue("),view);
  const run=()=>view.admitSelection(entries,()=>{
    if(++checks===2 && fault==="changed") throw new Error("selection changed");
  });
  if(fault==="changed"){
    await assert.rejects(run,/selection changed/);
    assert.equal(records.length,64);
    assert.deepEqual(settled,[[id,undefined]]);
  }else if(fault){
    await assert.rejects(run,fault==="lost"?/offline/:/receipt unavailable/);
    // Keep a missing reply eligible for receipt reconciliation after restart.
    assert.deepEqual(settled,[]);
  }else{
    assert.deepEqual((await run()).accepted,accepted);
    assert.equal(checks,6);
    assert.equal(records.length,338);
    assert.deepEqual(settled,[[id,accepted]]);
    const row=records[65];
    for(const key of Object.keys(entries[65].item)) assert.deepEqual(row[key],entries[65].item[key],key);
    assert.deepEqual(row.upgrade,entries[65].upgrade);
    assert.deepEqual(row.destination,destination);
  }
}

(async()=>{
  for(const fault of [null,"changed","lost","invalid"]) await exercise(fault);
  console.log("PASS: 338 selections, six partitions, checked upgrades, interrupted staging and lost receipts");
})().catch(error=>{console.error(error);process.exitCode=1;});
