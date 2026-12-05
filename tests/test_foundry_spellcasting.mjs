// SPDX-License-Identifier: AGPL-3.0-only
import assert from "node:assert/strict";
import test from "node:test";
import {fixedSpellCost,matchesCastCard,nativeSpellChoices,spellResource} from "../Foundry/circe-pf2e-gm/spellcasting.mjs";
import {applyCommand,finishOperation,newLedger,observeTurn} from "../Foundry/circe-pf2e-gm/combat-actions.mjs";
import {vitalityOperation} from "../Foundry/circe-pf2e-gm/vitality.mjs";

test("only fixed one-, two-, and three-action choices enter the action ledger",()=>{
  assert.deepEqual(["1","2","3","1 to 3","10 minutes","reaction",""].map(fixedSpellCost),[1,2,3,null,null,null,null]);
});

test("spell resources address the native prepared slot, rank, innate uses or focus pool",()=>{
  const entry={isPrepared:true,actor:{system:{resources:{focus:{value:2}}}},
    system:{slots:{slot2:{value:2,prepared:[{id:"spell",expended:true},{id:"spell",expended:false}]}}}};
  const spell={id:"spell",system:{cast:{focusPoints:0},location:{uses:{value:3}}}};
  assert.deepEqual(spellResource(entry,spell,2,1),{kind:"prepared",cost:1,value:1});
  assert.deepEqual(spellResource(entry,spell,2,0),{kind:"prepared",cost:1,value:0});
  assert.equal(spellResource(entry,spell,2,2),null);
  assert.deepEqual(spellResource({...entry,isPrepared:false},spell,2,0),{kind:"slots",cost:1,value:2});
  assert.deepEqual(spellResource({...entry,isInnate:true},spell,2,0),{kind:"innate",cost:1,value:3});
  assert.deepEqual(spellResource(entry,{...spell,atWill:true},1,0),{kind:"at-will",cost:0,value:0});
  assert.deepEqual(spellResource(entry,{...spell,system:{cast:{focusPoints:1}}},2,0),{kind:"focus",cost:1,value:2});
});

test("prepared duplicates keep their own slot IDs and exclude expended spells",async()=>{
  const entry={id:"tradition",category:"prepared",isPrepared:true,statistic:{},cast(){},
    getSheetData:async()=>({groups:[{maxRank:2,active:[{spell,expended:true},{spell}]}]}),
    system:{slots:{slot2:{prepared:[{id:"spell",expended:true},{id:"spell",expended:false}]}}}};
  const spell={id:"spell",name:"Example",spellcasting:entry,system:{time:{value:"2"}},computeCastRank:rank=>rank,
    loadVariant:()=>null};
  const choices=await nativeSpellChoices({spellcasting:{regular:[entry]}});
  assert.deepEqual(choices.map(({rank,slot,available})=>[rank,slot,available]),[[2,0,false],[2,1,true]]);
  assert.notEqual(choices[0].key,choices[1].key);
});

test("a native preview, wrong spell rank, or other token cannot confirm a cast",()=>{
  const caster={id:"token",parent:{id:"scene"}}, actor={id:"caster"}, entry={id:"divine"}, base={uuid:"Actor.caster.Item.spell"};
  const plan={caster,actor,entry,base,rank:3};
  const origin={uuid:base.uuid,castRank:3,rollOptions:["origin:action:slug:cast-a-spell"]};
  const spell={author:{id:"gm"},speaker:{actor:"caster",scene:"scene",token:"token"},flags:{pf2e:{casting:{id:"divine"},origin}}};
  assert.equal(matchesCastCard(spell,plan,"gm"),true);
  assert.equal(matchesCastCard(spell,{...plan,rank:1},"gm"),false);
  assert.equal(matchesCastCard(spell,{...plan,caster:{...caster,id:"another"}},"gm"),false);
  assert.equal(matchesCastCard(spell,{...plan,overlays:["two-action"]},"gm"),false);
  origin.variant={overlays:["two-action"]};
  assert.equal(matchesCastCard(spell,{...plan,overlays:["two-action"]},"gm"),true);
  delete origin.variant;
  origin.rollOptions=[];
  assert.equal(matchesCastCard(spell,plan,"gm"),false);
});

test("spells use the existing action budget and only attack spells increase MAP",()=>{
  const turn={key:"turn",round:1,id:"caster"};
  const context={turn,conditions:{}};
  const ledger=observeTurn(newLedger(),turn,context.conditions);
  const base={kind:"spell",actor:"caster",id:"cast",turn:turn.key,sequence:ledger.sequence,cost:2};
  const attack={...base,spellAttack:true};
  const paid=applyCommand(ledger,attack,context);
  assert.equal(paid.entries.caster.normal,1);
  assert.equal(paid.entries.caster.attacks,1);
  assert.equal(applyCommand(paid,attack,context),paid);
  assert.equal(finishOperation(paid,attack.id,"review").entries.caster.normal,1);
  assert.equal(applyCommand(ledger,{...base,spellAttack:false},context).entries.caster.attacks,0);
  assert.throws(()=>applyCommand(ledger,{...attack,cost:0},context),/Invalid spellcasting/);
});

test("revisiting a reconciled spell does not issue it or reopen GM review",async()=>{
  const game=globalThis.game, hooks=globalThis.Hooks;
  globalThis.game={user:{isActiveGM:true}};
  globalThis.Hooks={callAll(){}};
  const actor={uuid:"Actor.caster",getFlag:()=>JSON.stringify({receipts:{"spell:cast":{status:"retired"}}}),
    setFlag:()=>assert.fail("Retired receipt should not change")};
  try {
    await assert.rejects(vitalityOperation(actor,"spell:cast","Cast",()=>assert.fail("Cast should not replay")),
      /already reconciled/);
  } finally {globalThis.game=game;globalThis.Hooks=hooks;}
});
