// SPDX-License-Identifier: AGPL-3.0-only
import assert from "node:assert/strict";
import test from "node:test";
import {
  damageConsequence, interruptedVitality, knockoutMode, persistentKey, recoveryConsequence, vitalityTurn,
} from "../Foundry/circe-pf2e-gm/vitality.mjs";
import {combatantHealth} from "../Foundry/circe-pf2e-gm/encounter-resolution.mjs";
import {rankOptions} from "../Foundry/circe-pf2e-gm/tactical-npc.mjs";

const healthy={hp:7,temp:0,wounded:2,dying:0,dead:false};
const down={...healthy,hp:0};
const hit={amount:8,mode:"dying"};

test("only effective damage can knock out, with Wounded added once",()=>{
  assert.equal(damageConsequence({...healthy,temp:20},healthy,hit),null);
  assert.equal(damageConsequence({...down,temp:10,dying:2}, {...down,temp:2},hit),null);
  assert.equal(damageConsequence(healthy,down,{...hit,amount:0}),null);
  assert.deepEqual(damageConsequence(healthy,down,hit),{dying:3,unconscious:true,initiative:true});
  assert.deepEqual(damageConsequence(healthy,down,{...hit,critical:true}),{dying:4,unconscious:true,initiative:true});
  assert.deepEqual(damageConsequence({...down,dying:1},down,hit),{dying:2});
  assert.deepEqual(damageConsequence({...down,dying:1},down,{...hit,critical:true}),{dying:3});
});

test("nonlethal, ordinary NPC and GM-adjudicated knockouts stay distinct",()=>{
  assert.deepEqual(damageConsequence(healthy,down,{...hit,nonlethal:true}),{unconscious:true,initiative:true});
  assert.deepEqual(damageConsequence(healthy,down,{...hit,mode:"knockout"}),{unconscious:true,initiative:false});
  assert.match(damageConsequence(healthy,down,{...hit,mode:"manual"}).review,/Decide the fate/);
  assert.deepEqual(damageConsequence(healthy,down,{...hit,adjudicate:"Death trait"}),{review:"Death trait"});
  assert.equal(knockoutMode({type:"character"},"manual"),"dying");
  assert.equal(knockoutMode({type:"npc",getFlag:()=>"dying"},"knockout"),"dying");
});

test("all four recovery degrees use the native degree and never re-add Wounded",()=>{
  const state={...down,dying:2};
  assert.deepEqual([0,1,2,3].map(degree=>recoveryConsequence(state,degree)),[
    {dying:4,stabilized:false},{dying:3,stabilized:false},{dying:1,stabilized:false},{dying:0,stabilized:true},
  ]);
  assert.equal(recoveryConsequence(state,undefined),null);
  assert.equal(recoveryConsequence({...state,dead:true},3),null);
});

test("native condition immunity prevents a partial knockout",()=>{
  assert.match(damageConsequence(healthy,down,{...hit,immuneToUnconscious:true}).review,/immunity/);
  assert.match(damageConsequence(healthy,down,{...hit,immuneToDying:true}).review,/immunity/);
  assert.deepEqual(damageConsequence(healthy,down,{...hit,nonlethal:true,immuneToDying:true}),
    {unconscious:true,initiative:true});
  assert.equal(damageConsequence(healthy,down,{...hit,amount:0,immuneToUnconscious:true}),null);
});

test("zero HP and native tracker defeat do not imply death",()=>{
  const actor={statuses:new Set(),isDead:true,system:{attributes:{hp:{value:0,max:11}}}};
  assert.equal(combatantHealth({actor}).state,"down");
  assert.equal(combatantHealth({actor,isDefeated:true}).state,"defeated");
  actor.statuses.add("unconscious");
  assert.equal(combatantHealth({actor,isDefeated:true}).state,"unconscious");
  actor.statuses.add("dying");
  assert.equal(combatantHealth({actor}).state,"dying");
  actor.statuses.add("dead");
  assert.equal(combatantHealth({actor}).state,"dead");
});

test("turn-specific receipts identify native round, combatant and condition after reload",()=>{
  const member={id:"target"};
  const combat={uuid:"Combat.encounter",round:4,started:true,combatant:member};
  const key=persistentKey(combat,member,3,{id:"fire"});
  assert.notEqual(key,persistentKey(combat,member,4,{id:"fire"}));
  assert.notEqual(key,persistentKey(combat,member,3,{id:"acid"}));
  assert.equal(interruptedVitality(JSON.parse(JSON.stringify({receipts:{[key]:{status:"issued"}}}))),key);
  assert.equal(interruptedVitality({receipts:{[key]:{status:"retired"}}}),undefined);
  assert.equal(vitalityTurn(combat,member),"Combat.encounter:4:target");
  assert.equal(vitalityTurn(combat,{id:"other"}),null);
});

test("trained creatures favor a legal attack defending a fallen ally when not withdrawing",()=>{
  const options=[{kind:"strike",id:"near",modifier:8},{kind:"strike",id:"threat",modifier:4,threatensAlly:true}];
  const confidence={hp:1,frightened:0,actions:1,morale:{retreat:false}};
  assert.equal(rankOptions(options,"trained",confidence)[0].id,"threat");
  assert.equal(rankOptions(options,"instinctive",confidence)[0].id,"near");
  assert.equal(rankOptions(options,"trained",{...confidence,morale:{retreat:true}})[0].id,"near");
});
