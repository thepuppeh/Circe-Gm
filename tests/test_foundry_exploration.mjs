// SPDX-License-Identifier: AGPL-3.0-only
import test from "node:test";
import assert from "node:assert/strict";
import {addDiscovery, configureExploration, encounterBudget, encounterCard, explorationOf,
  explorationPace, planExploration, publicExploration, recordExploration, setActivity,
  travelTiming} from "../Foundry/circe-pf2e-gm/exploration.mjs";
import {beginExplorationCombat,readExplorationMembers, rollDiscovery, rollExplorationInitiative}
  from "../Foundry/circe-pf2e-gm/exploration-foundry.mjs";

const route={speed:25,pace:"normal",seconds:1800};
const party=[{id:"a",name:"Rook",speed:25,constitution:3,level:3},
  {id:"b",name:"Vale",speed:40,constitution:1,level:3}];
const wilderness={area:"wilderness",terrain:"marsh",period:"night",region:"Fen",
  route:true,events:["Lantern watch"]};

function setup(config={}) {
  const state={events:[]};
  const exploration=explorationOf(state);
  configureExploration(exploration,{chance:100,interval:10,threat:"moderate",area:"wilderness",...config});
  exploration.seed="test-world";
  return {state,exploration};
}

test("activity pace uses the slowest actual member and limits Hustle",()=>{
  const {exploration}=setup();
  const journey={route,spent:599,remainder:.5};
  setActivity(exploration,party[1],{kind:"search"});
  assert.equal(explorationPace(exploration,journey,party).rate,.6);
  setActivity(exploration,party[0],{kind:"avoid-notice"});
  assert.equal(travelTiming(journey,explorationPace(exploration,journey,party)),2401);
  setActivity(exploration,party[0],{kind:"hustle"});
  assert.throws(()=>explorationPace(exploration,journey,party),/Everyone/);
  setActivity(exploration,party[1],{kind:"hustle"});
  assert.deepEqual(explorationPace(exploration,journey,party),{rate:2,limit:600,hustle:["a","b"]});
  exploration.actors.b.hustled=600;
  assert.throws(()=>explorationPace(exploration,journey,party),/used its available Hustle/);
});

test("native land speed uses prepared PF2e movement data",()=>{
  const actor={id:"a",type:"character",system:{movement:{speeds:{land:{value:25,total:30}}},
    abilities:{con:{mod:2}}}};
  globalThis.game={actors:{party:{members:[actor]}}};
  assert.deepEqual(readExplorationMembers({actors:{a:{kind:"hustle"}}}),[{id:"a",speed:30,constitution:2}]);
});

test("curated encounter filters and budgets apply across terrain, time and group size",()=>{
  const {exploration}=setup();
  exploration.cards.push(encounterCard({title:"Marsh watch",kind:"patrol",terrain:"marsh",period:"night",
    region:"Fen",route:true,event:"Lantern watch",source:"GM notes"}));
  assert.equal(planExploration(exploration,900,wilderness,party,{}).entry.title,"Marsh watch");
  assert.notEqual(planExploration(exploration,900,{...wilderness,period:"dawn"},party,{}).entry.title,"Marsh watch");
  assert.deepEqual(encounterBudget([3,3],[2],"moderate"),{partyLevel:3,budget:40,xp:30,aboveRange:false});
  assert.equal(encounterBudget([3,3],[2],"moderate",(level,size,opponents)=>{
    assert.deepEqual([level,size,opponents],[3,2,[2]]);
    return 32;
  }).xp,32);
  exploration.cards=[encounterCard({title:"Night hunters",kind:"hostile",actorIds:["hunter"]})];
  const actors={hunter:{id:"hunter",name:"Hunter",level:5}};
  assert.notEqual(planExploration(exploration,900,wilderness,party,actors).entry.kind,"hostile");
  exploration.config.dangerous=true;
  assert.equal(planExploration(exploration,900,wilderness,party,actors).entry.kind,"hostile");
});

test("starting an exploration combat activates the native tracker and rejects duplicate starts",async()=>{
  const scene={id:"crypt"};
  const combat={id:"fight",scene,active:false,started:false,combatants:[{initiative:18}],
    getFlag:()=>({id:"ex1"}),
    async activate(){this.active=true;game.combat=this;},
    async startCombat(){assert.equal(this.active,true);this.started=true;}};
  globalThis.game={user:{isActiveGM:true},scenes:{viewed:scene},combats:new Map([[combat.id,combat]])};
  await beginExplorationCombat(combat);
  assert.equal(combat.started,true);
  await assert.rejects(beginExplorationCombat(combat),/Review the current native encounter/);
});

test("encounter survives segmented travel and replay creates one pending event",()=>{
  const {state,exploration}=setup();
  const full=planExploration(exploration,1600,wilderness,party,{});
  const first=planExploration(exploration,300,wilderness,party,{});
  recordExploration(state,{before:100,target:400,status:"complete",exploration:first});
  const restored=structuredClone(state);
  const second=planExploration(restored.exploration,1300,wilderness,party,{});
  assert.deepEqual(second.entry,full.entry);
  const receipt={before:400,target:700,status:"complete",exploration:second};
  recordExploration(restored,receipt);
  recordExploration(restored,receipt);
  assert.equal(restored.events.length,1);
  assert.equal(restored.exploration.elapsed,600);
  const site={id:"fen",name:"Riverside"};
  assert.equal(publicExploration(restored,site).encounter,undefined);
  restored.exploration.encounters[0].confirmed=true;
  assert.equal(publicExploration(restored,site).encounter.title,full.entry.title);
});

test("scoped discoveries keep unrevealed and GM-only facts private",()=>{
  const {state,exploration}=setup();
  const site={id:"cellar",name:"Cellar"};
  const spec={title:"Old seal",evidence:"A heron",dc:15,sense:"none",activity:"search"};
  const find=addDiscovery(exploration,site,{...spec,share:true},"a");
  assert.throws(()=>addDiscovery(exploration,site,spec,"b"),/already/);
  const secret=addDiscovery(exploration,{id:"tower",name:"Tower"},spec,"b");
  Object.assign(secret,{state:"discovered",tick:10});
  assert.deepEqual(publicExploration(state,site).discoveries,[]);
  Object.assign(find,{state:"discovered",tick:11});
  assert.deepEqual(publicExploration(state,site).discoveries,[{id:"a",site:"Cellar",siteId:"cellar",
    title:"Old seal",evidence:"A heron",tick:11}]);
});

test("secret rolls and initiative forward native statistics and modifiers",async()=>{
  let secret;
  const actor={id:"a",type:"character",system:{initiative:{statistic:"perception"}},
    getStatistic:()=>({check:{roll:async args=>{secret=args;return {degreeOfSuccess:2};}}})};
  const {exploration}=setup();
  setActivity(exploration,party[0],{kind:"search"});
  assert.deepEqual(await rollDiscovery(actor,{activity:"search",sense:"none",dc:19},exploration),
    {success:true,source:"native secret perception"});
  assert.equal(secret.createMessage,false);
  assert.equal(secret.rollMode,"blindroll");
  assert.equal(secret.dc.value,19);
  let call;
  class Initiative {
    constructor(actor,{statistic}) {this.statistic=statistic;}
    async roll(args) {call={statistic:this.statistic,args};return {roll:{total:16}};}
  }
  globalThis.game={pf2e:{Modifier:class {constructor(modifier) {Object.assign(this,modifier);}}}};
  actor.initiative=new Initiative(actor,{statistic:"perception"});
  const member={id:"combat-a",actor};
  const combatants=[member,{actor:{id:"b"}}];
  combatants.has=id=>id===member.id;
  let confirmed;
  const combat={combatants,setInitiative:async(...value)=>{confirmed=value;}};
  const profile={party:["a","b"],choices:{a:{kind:"avoid-notice"},b:{kind:"scout"}}};
  await rollExplorationInitiative(combat,member,profile);
  assert.equal(call.statistic,"stealth");
  assert.equal(call.args.modifiers[0].modifier,1);
  assert.deepEqual(confirmed,["combat-a",16,"stealth"]);
});
