// SPDX-License-Identifier: AGPL-3.0-only
import test from "node:test";
import assert from "node:assert/strict";

globalThis.Hooks={on(){},callAll(){}};
globalThis.foundry={utils:{deepClone:structuredClone,randomID:()=>"ticket"}};
const {advanceClock,advanceMedicineTime,clockState,interveneClock}=
  await import("../Foundry/circe-pf2e-gm/campaign-clock.mjs");
const {calendarDefinition}=await import("../Foundry/circe-pf2e-gm/campaign-calendar.mjs");
const {survivalState}=await import("../Foundry/circe-pf2e-gm/survival.mjs");

function world({calendar=true,events=[],survival}={}) {
  let clock={events,survival,operation:null,receipts:{},intervention:null,remaining:null};
  const advances=[];
  const doc={ownership:{default:0},getFlag:()=>clock,async setFlag(_scope,_key,value){clock=structuredClone(value);}};
  const settings=new Map([
    ["campaignClockJournal","clock"],["campaignCalendar",calendar ?
      {mode:"custom",origin:0,offset:0,calendar:calendarDefinition({name:"Test",months:[{name:"Rain",days:30}]})} : {}],
    ["campaignSchedule",{revision:0,events:[]}],
  ]);
  globalThis.game={user:{isActiveGM:true},combats:[],scenes:{},journal:new Map([["clock",doc]]),
    settings:{get:(_scope,key)=>settings.get(key),async set(_scope,key,value){settings.set(key,value);}},
    time:{worldTime:1000,async advance(seconds){advances.push(seconds);this.worldTime+=seconds;}},
  };
  return advances;
}

test("medicine keeps legacy native time when the campaign calendar is disabled",async()=>{
  const advances=world({calendar:false});
  await advanceMedicineTime(1000,"unconfigured");
  assert.deepEqual(advances,[600]);
});

test("medicine stops at the scheduled interruption and preserves the partial clock receipt",async()=>{
  const advances=world({events:[{id:"gate",title:"Gate closes",tick:1250,status:"pending",interrupt:true,public:false}]});
  await assert.rejects(advanceMedicineTime(1000,"treatment"),/interrupted/);
  const state=await clockState();
  assert.equal(state.intervention.current.key,"gate");
  assert.equal(state.operation.target,1250);
  assert.deepEqual(state.remaining,{target:1600,kind:"medicine"});
  await assert.rejects(advanceMedicineTime(1000,"treatment"),/time changed/);
  assert.deepEqual(advances,[250]);
  await interveneClock("intervention-resume",state.intervention.current.id);
  const request={id:"resume",before:1250,kind:"medicine",resume:true};
  const receipt=await advanceClock(request);
  assert.equal(receipt.target,1600);
  assert.deepEqual(await advanceClock(request),receipt);
  assert.deepEqual(advances,[250,350]);
});

test("medicine resumes automatically after an ordinary settled supply boundary",async()=>{
  const advances=world({survival:{...survivalState(1000),mode:"standard",next:1250}});
  await advanceMedicineTime(1000,"restock");
  assert.deepEqual(advances,[250,350]);
  const state=await clockState();
  assert.equal(state.survival.last,1250);
  assert.equal(state.survival.next,1250+86400);
  assert.equal(state.remaining,null);
});
