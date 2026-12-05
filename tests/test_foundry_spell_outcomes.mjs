// SPDX-License-Identifier: AGPL-3.0-only
import assert from "node:assert/strict";
import test from "node:test";
import {healingAppliesTo,spellMultiplier} from "../Foundry/circe-pf2e-gm/spell-outcomes.mjs";
import {snapshotSpellTargets,spellTargetRule,targetAllowed} from "../Foundry/circe-pf2e-gm/spell-targeting.mjs";
import {sustainLimit,sustainWindow} from "../Foundry/circe-pf2e-gm/spell-sustain.mjs";
import {applyCommand,newLedger,observeTurn} from "../Foundry/circe-pf2e-gm/combat-actions.mjs";

test("basic saves and attack checks resolve separately without guessing non-basic outcomes",()=>{
  assert.deepEqual([0,1,2,3].map(degree=>spellMultiplier({save:true,basic:true,degree})),[2,1,.5,0]);
  assert.deepEqual([0,1,2,3].map(degree=>spellMultiplier({attack:true,degree})),[0,0,1,2]);
  assert.equal(spellMultiplier({save:true,degree:0}),null);
  assert.equal(spellMultiplier({save:true,basic:true,degree:99}),null);
  assert.equal(spellMultiplier({}),1);
});

test("known target restrictions keep caster, allies, enemies, and qualified targets distinct",()=>{
  const actor={alliance:"party",modeOfBeing:"living",isOfType:()=>true};
  const caster={actor,uuid:"caster"};
  const ally={actor:{...actor},uuid:"ally"};
  const enemy={actor:{...actor,alliance:"opposition"},uuid:"enemy"};
  assert.equal(spellTargetRule("1 or 2 creatures").max,2);
  assert.equal(spellTargetRule("up to three willing living creatures").review,true);
  assert.equal(spellTargetRule("a point you can see within range").review,true);
  assert.equal(targetAllowed(caster,ally,spellTargetRule("you")),false);
  assert.equal(targetAllowed(caster,caster,spellTargetRule("you")),true);
  assert.equal(targetAllowed(caster,enemy,spellTargetRule("each ally in the area")),false);
  assert.equal(targetAllowed(caster,enemy,spellTargetRule("1 enemy")),true);
  assert.equal(targetAllowed(caster,ally,spellTargetRule("1 undead creature")),false);
});

test("linked actor duplicates cannot turn two token targets into two HP applications",()=>{
  const scene={id:"scene"};
  const token={id:"one",parent:scene,level:"base",elevation:0,object:{},actor:{uuid:"Actor.same"}};
  assert.throws(()=>snapshotSpellTargets(token,[token,{...token,id:"two"}]),/sharing a linked actor/);
  assert.throws(()=>snapshotSpellTargets(token,[{...token,elevation:5}]),/another elevation/);
});

test("native healing enforces vitality and void separately from damage susceptibility",()=>{
  const actor=negativeHealing=>({system:{attributes:{hp:{negativeHealing}}}});
  const roll=type=>({instances:[{type}]});
  assert.equal(healingAppliesTo(actor(false),roll("vitality")),true);
  assert.equal(healingAppliesTo(actor(true),roll("vitality")),false);
  assert.equal(healingAppliesTo(actor(true),roll("void")),true);
  assert.equal(healingAppliesTo(actor(false),roll("void")),false);
  assert.equal(healingAppliesTo(actor(true),roll("untyped")),true);
});

test("Sustain is bounded to the following turn and spends one native combat action",()=>{
  assert.equal(sustainLimit("sustained up to 1 minute"),10);
  assert.equal(sustainLimit("until dismissed in another plane"),null);
  assert.equal(sustainWindow(2,null,3,10),true);
  assert.equal(sustainWindow(2,3,3,10),false);
  assert.equal(sustainWindow(2,3,5,10),false);
  assert.equal(sustainWindow(2,11,12,10),false);
  const turn={key:"turn",round:3,id:"caster"};
  const context={turn,conditions:{}};
  const ledger=observeTurn(newLedger(),turn,context.conditions);
  const action={kind:"sustain",actor:"caster",id:"sustain",turn:turn.key,sequence:ledger.sequence};
  const next=applyCommand(ledger,action,context);
  assert.equal(next.entries.caster.normal,2);
  assert.equal(next.entries.caster.attacks,0);
  assert.equal(applyCommand(next,action,context),next);
});
