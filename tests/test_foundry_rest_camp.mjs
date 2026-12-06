// SPDX-License-Identifier: AGPL-3.0-only
import test from "node:test";
import assert from "node:assert/strict";
import {campPublic,campWatcher,EIGHT_HOURS,planCamp,PREPARATION_TIME,preparationEligibility,
  recordCampTime,restEligibility,watchPlan} from "../Foundry/circe-pf2e-gm/rest-camp.mjs";
import {bindCampMembers,prepareCampActor,recoverCampActor,restHP} from "../Foundry/circe-pf2e-gm/rest-foundry.mjs";

const party=["a","b","c","d","e","f"].map((id,i)=>({id,name:"Character "+i,sleep:EIGHT_HOURS}));
const site={id:"forest",name:"Woodside"};
const camp=(members,watches=[],changes={})=>planCamp({kind:"wilderness",shelter:"exposed",chance:100,watches,...changes},
  site,members,"photo-forest",24);
const advance=(state,seconds,extra={})=>recordCampTime(state,{status:"complete",camp:state.id,campProgress:state.progress,
  kind:"camp",before:state.progress,target:state.progress+seconds,...extra});

test("native camping budgets account for solo, rotating parties, and a single volunteer staying awake",()=>{
  assert.equal(watchPlan(party.slice(0,1),[]).duration,28800);
  assert.equal(watchPlan(party.slice(0,3),["a","b","c"]).duration,43200);
  assert.equal(watchPlan(party,party.map(row=>row.id)).duration,34560);
  const solo=camp(party.slice(0,1));
  assert.equal(campWatcher(solo,0),null);
  const guard=camp(party.slice(0,2),["a"]);
  advance(guard,guard.duration);
  assert.equal(guard.participants[0].completed,0);
  assert.equal(guard.participants[1].completed,28800);
});

test("interruption preserves sleep and clock progress but resets uninterrupted fatigue time",()=>{
  const night=camp(party.slice(0,1));
  advance(night,10800,{campDraw:true,campEncounter:{title:"A sound"}});
  assert.equal(night.status,"paused");
  assert.equal(campPublic(night).participants[0].healed,undefined);
  const restored=structuredClone(night);
  advance(restored,18000);
  assert.equal(restored.participants[0].completed,28800);
  assert.equal(restored.participants[0].longest,18000);
  assert.equal(restored.status,"complete");
  recordCampTime(restored,{status:"complete",camp:restored.id,campProgress:10800,kind:"camp",before:10800,target:28800});
  assert.equal(restored.participants[0].completed,28800);
});

test("short rest, premature preparation and repeated recovery cannot earn new credits",()=>{
  const night=camp(party.slice(0,1));
  advance(night,60);
  assert.match(restEligibility(night,night.participants[0],null,90),/Complete/);
  advance(night,28740);
  assert.match(restEligibility(night,night.participants[0],{restAt:28800},30000),/24 hours/);
  night.rest.a={status:"complete",healed:2};
  assert.match(restEligibility(night,night.participants[0],null,30000),/receipt/);
  assert.match(preparationEligibility(night,night.participants[0],null,30000),/hour/);
  recordCampTime(night,{status:"complete",camp:night.id,campProgress:0,kind:"preparations",
    before:30000,target:30000+PREPARATION_TIME});
  assert.equal(preparationEligibility(night,night.participants[0],null,33600),"");
  night.prep.a={status:"complete"};
  assert.match(preparationEligibility(night,night.participants[0],null,33601),/receipt/);
});

test("a new campsite clears prior camp receipts while retaining the independent daily cooldown",()=>{
  const previous=camp(party.slice(0,2));
  previous.rest.a={status:"complete",healed:2};
  previous.prep.b={status:"complete"};
  previous.encounter="old-disturbance";
  previous.lastSleepTick=28800;
  const next=planCamp({kind:"wilderness",shelter:"exposed",chance:0},site,party.slice(0,1),"new-camp",30000,previous);
  const persisted={...previous,...next,rest:{...previous.rest,...next.rest},prep:{...previous.prep,...next.prep}};
  advance(persisted,EIGHT_HOURS);
  const member=persisted.participants[0];
  assert.equal(persisted.encounter,null);
  assert.equal(persisted.prep.b,null);
  assert.equal(campPublic(persisted).participants[0].healed,undefined);
  assert.match(restEligibility(persisted,member,{restAt:28800},58800),/24 hours/);
  assert.equal(restEligibility(persisted,member,{restAt:0},86400),"");
});

test("wilderness shelter and special sleep requirements require actual supported evidence",()=>{
  const members=[{id:"a",name:"Ada",gear:[{id:"bed",providesShelter:false}]}];
  assert.throws(()=>bindCampMembers(members,{members:["a"],kind:"wilderness",shelter:"sheltered"}),/Bedrolls alone/);
  assert.throws(()=>bindCampMembers(members,{members:["a"],sleep:{a:120},kind:"wilderness",shelter:"exposed"}),/Confirm the rule/);
  assert.equal(bindCampMembers(members,{members:["a"],sleep:{a:120},confirmedExceptions:true,kind:"wilderness",
    shelter:"exposed"})[0].sleep,7200);
  assert.equal(campPublic(camp(party.slice(0,1)),{withheld:true}).place,undefined);
});

test("native recovery respects deprivation restrictions and only heals the verified amount",async()=>{
  const actor={id:"a",isOwner:true,level:3,hitPoints:{recoveryMultiplier:1,recoveryAddend:0},itemTypes:{},items:new Map(),
    system:{attributes:{hp:{value:5,max:20,temp:0}},abilities:{con:{mod:2}}},
    async update(patch){this.system.attributes.hp.value=patch["system.attributes.hp.value"];}};
  assert.equal(restHP(actor,{shelter:"exposed"}),3);
  await assert.rejects(recoverCampActor(actor,{shelter:"sheltered"},{armored:false,longest:EIGHT_HOURS},
    {waterSince:0,waterDamageAt:60}),/unhealable/);
  assert.equal(actor.system.attributes.hp.value,5);
  assert.deepEqual(await recoverCampActor(actor,{shelter:"sheltered"},{armored:false,longest:EIGHT_HOURS}),
    {healed:6,fatigued:false});
});

test("daily preparations call native recharge without altering the player's spell choices",async()=>{
  const entry={id:"arcane",isPrepared:true,system:{slots:{slot1:{prepared:[{id:"spell",expended:true}]}}}};
  const actor={isOwner:true,type:"character",itemTypes:{spellcastingEntry:[entry]},items:new Map(),
    _source:{system:{resources:{focus:{value:0,max:1}}}},
    async recharge(input){
      assert.equal(input.duration,"day");entry.system.slots.slot1.prepared[0].expended=false;
      this._source.system.resources.focus.value=1;
      return {actorUpdates:{system:{resources:{focus:{value:1}}}},affected:{spellSlots:true,resources:["focus"]}};
    }};
  globalThis.foundry={utils:{flattenObject:object=>{
    const flat={};
    function flatten(value,prefix) {
      for (const [key,item] of Object.entries(value)) {
        const path=prefix ? prefix+"."+key : key;
        if (typeof item==="object") flatten(item,path);
        else flat[path]=item;
      }
    }
    flatten(object,"");return flat;
  },getProperty:(x,path)=>path.split(".").reduce((o,k)=>o?.[k],x)}};
  const receipt=await prepareCampActor(actor);
  assert.equal(receipt.slots,true);
  assert.deepEqual(entry.system.slots.slot1.prepared,[{id:"spell",expended:false}]);
});
