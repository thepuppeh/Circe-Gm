// SPDX-License-Identifier: AGPL-3.0-only
import test from "node:test";
import assert from "node:assert/strict";
import {DAY} from "../Foundry/circe-pf2e-gm/campaign-calendar.mjs";
import {configureSupplyRules,deprivation,forecastSupplies,nextDeprivation,nextSleepDeadline,planSupplyDay,
  recordExertion,recordIntake,recordSubsist,recordSupplyDay,supplyBoundary,supplyMember,survivalState}
  from "../Foundry/circe-pf2e-gm/survival.mjs";
import {actorSupplies,confirmSupply,spendNativeSupply,rollSubsist,verifiedSupplySpend}
  from "../Foundry/circe-pf2e-gm/survival-foundry.mjs";

const party=[{id:"a",name:"Musette",constitution:1},{id:"b",name:"Iona",constitution:0}];
const stock=(owner,kind,units,shared)=>({owner,item:owner+kind,kind,units,shared});
function state(mode="standard"){
  const result=survivalState(0);
  configureSupplyRules(result,{mode,pause:true,effortWarning:8},0);
  return result;
}

test("daily consumption respects personal stock, shared ownership and unable characters",()=>{
  const cfg=state();
  const items=[stock("b","food",1,true),stock("a","water",2,true)];
  const report=forecastSupplies(cfg,party,items,0,2*DAY);
  assert.deepEqual(report.requirements,{food:4,water:4});
  assert.equal(report.provisionDays,0);
  const plan=planSupplyDay(cfg,party,items,DAY);
  assert.deepEqual(plan.rows[0].missing,["food"]);
  assert.deepEqual(plan.rows[1].missing,[]);
  assert.deepEqual(plan.changes.map(row=>row.remaining),[0,0]);
  recordSupplyDay(cfg,plan);
  recordSupplyDay(cfg,plan);
  assert.equal(cfg.next,2*DAY);
  assert.equal(cfg.members.a.foodSince,0);
  const restored=structuredClone(cfg);
  assert.throws(()=>planSupplyDay(restored,party,items,DAY),/boundary/);
  const unable=planSupplyDay(restored,[{...party[0],cannotEat:true}],items,2*DAY);
  assert.deepEqual(unable.rows[0].missing,["food","water"]);
  assert.deepEqual(unable.changes,[]);
});

test("elapsed deprivation, confirmed resupply, and explicit sleep determine separate boundaries",()=>{
  const cfg=state("detailed");
  recordSupplyDay(cfg,planSupplyDay(cfg,party,[],DAY));
  assert.equal(supplyBoundary(cfg,DAY,DAY*4),DAY*2);
  const water=deprivation(cfg,party[1],DAY+3600).find(row=>row.kind==="water");
  assert.equal(water.damage,"1d4");
  assert.equal(water.due,true);
  assert.equal(nextDeprivation(cfg,party,DAY,DAY*2),DAY+3600);
  recordIntake(cfg.members.b,"water",DAY+1);
  assert.deepEqual(deprivation(cfg,party[1],DAY+3600).map(row=>row.kind),["food"]);
  cfg.members.a.awakeSince=DAY;
  assert.equal(nextSleepDeadline(cfg,party,DAY,2*DAY),DAY+16*3600+1);
  const receipt={status:"complete",id:"travel",before:DAY,target:DAY+600,kind:"journey",hustle:["a"]};
  recordExertion(cfg,party,receipt);
  recordExertion(cfg,party,receipt);
  assert.equal(cfg.members.a.effort,600);
  assert.equal(cfg.members.a.hustle,600);
  assert.equal(cfg.members.b.hustle,0);
});

test("Subsist records actual beneficiaries, separate water and critical failure",()=>{
  const cfg=state();
  const task={actor:"a",name:"Musette",skill:"survival",rankAtStart:1,guests:["b"],water:false,forager:false};
  assert.deepEqual(recordSubsist(cfg,task,3,200),["a","b"]);
  assert.ok(cfg.members.b.foodCovered>200);
  assert.equal(cfg.members.b.waterCovered,0);
  assert.deepEqual(recordSubsist(cfg,task,0,DAY),[]);
  assert.equal(cfg.members.a.penaltyUntil,8*DAY);
  assert.equal(cfg.members.a.subsistFatigue,true);
  assert.deepEqual(recordSubsist(cfg,{...task,forager:true,water:true},0,2*DAY),["a","b"]);
  assert.equal(cfg.lastCheck.degree,2);
  assert.ok(cfg.members.b.waterCovered>2*DAY);
});

test("water requires explicit confirmation, retains the container and prevents a stale debit",async()=>{
  let flag;
  const rations={id:"r",name:"Rations",type:"consumable",slug:"rations",quantity:2,
    system:{uses:{max:7,value:2}},getFlag:()=>null,
    async update(fields){this.quantity=fields["system.quantity"];this.system.uses.value=fields["system.uses.value"];}};
  const skin={id:"w",name:"Waterskin",slug:"waterskin",quantity:2,isOfType:()=>true,
    getFlag:()=>flag,async setFlag(a,b,value){flag=value;}};
  const actor={id:"a",uuid:"Actor.a",isOwner:true,inventory:[rations,skin],items:new Map([["r",rations],["w",skin]])};
  globalThis.game={user:{isActiveGM:true},actors:new Map([["a",actor]])};
  assert.equal(actorSupplies(actor).length,1);
  await confirmSupply(actor,"w",{fill:true,shared:true});
  const [food,water]=actorSupplies(actor);
  assert.equal(food.units,9);
  assert.equal(water.units,2);
  await spendNativeSupply({...food,remaining:6});
  assert.equal(rations.quantity,1);
  assert.equal(rations.system.uses.value,6);
  await spendNativeSupply({...water,remaining:1});
  assert.equal(skin.quantity,2);
  await assert.rejects(spendNativeSupply({...water,remaining:1}),/contents changed/);
  assert.equal(flag.water,1);
  assert.equal(verifiedSupplySpend({...water,remaining:1}),true);
  assert.equal(verifiedSupplySpend({...water,remaining:0}),false);
  assert.equal(verifiedSupplySpend({...food,remaining:6}),true);
});

test("native Subsist carries elapsed-exploration and unresolved critical-failure modifiers",async()=>{
  let options;
  globalThis.game={pf2e:{Modifier:class {constructor(data){Object.assign(this,data);}}}};
  const actor={getStatistic:()=>({rank:2,check:{roll:async args=>{options=args;return {degreeOfSuccess:2};}}})};
  const task={rankAtStart:2,dc:20,skill:"survival",afterExploration:true,penaltyUntil:600};
  assert.equal(await rollSubsist(actor,task,500),2);
  assert.deepEqual(options.modifiers.map(row=>[row.modifier,row.type]),[[-5,"untyped"],[-2,"circumstance"]]);
  assert.equal(options.dc.value,20);
});
