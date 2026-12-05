// SPDX-License-Identifier: AGPL-3.0-only
import assert from "node:assert/strict";
import test from "node:test";
import {eligibleTiers, matchesMedicineEffect, medicineImmunity, medicineResult} from "../Foundry/circe-pf2e-gm/medicine.mjs";
import {applyCommand, newLedger, observeTurn, finishOperation} from "../Foundry/circe-pf2e-gm/combat-actions.mjs";

test("Medicine proficiency gates higher DCs",()=>{
  assert.deepEqual(eligibleTiers(0),[]);
  assert.deepEqual(eligibleTiers(1),[15]);
  assert.deepEqual(eligibleTiers(3),[15,20,30]);
  assert.deepEqual(eligibleTiers(4),[15,20,30,40]);
});

test("Treat Wounds immunity is shared while Battle Medicine is specific to the healer",()=>{
  assert.deepEqual(medicineImmunity("treat","Actor.one"),{key:"treat",seconds:3600});
  assert.deepEqual(medicineImmunity("treat","Actor.two",{continual:true}),{key:"treat",seconds:600});
  assert.notEqual(medicineImmunity("battle","Actor.one").key,medicineImmunity("battle","Actor.two").key);
  assert.equal(medicineImmunity("battle","Actor.one").seconds,86400);
  assert.equal(medicineImmunity("bleed","Actor.one"),null);
});

test("healing, loss of Wounded, and First Aid are distinct outcomes",()=>{
  assert.deepEqual(medicineResult("treat",0),{damage:true,heal:false,treat:false});
  assert.deepEqual(medicineResult("treat",2),{damage:false,heal:true,treat:true});
  assert.deepEqual(medicineResult("battle",0),{damage:false,heal:false,treat:false});
  assert.deepEqual(medicineResult("battle",3),{damage:false,heal:true,treat:false});
  assert.deepEqual(medicineResult("stabilize",0),{stabilize:false,increase:true});
  assert.deepEqual(medicineResult("stabilize",3),{stabilize:true,increase:false});
  assert.deepEqual(medicineResult("bleed",2),{assist:true,damage:false});
  assert.deepEqual(medicineResult("bleed",0),{assist:false,damage:true});
  assert.equal(medicineResult("treat",null),null);
});

test("the native untyped Treat Wounds failure card cannot be mistaken for healing",()=>{
  const damage={total:1,kinds:new Set(["damage","healing"]),instances:[{type:"untyped"}]};
  assert.equal(matchesMedicineEffect(damage,"damage"),true);
  assert.equal(matchesMedicineEffect(damage,"healing"),false);
  assert.equal(matchesMedicineEffect({...damage,instances:[{type:"vitality"}]},"damage"),false);
  assert.equal(matchesMedicineEffect({total:8,kinds:new Set(["healing"])},"healing"),true);
});

test("healing uses the action ledger and duplicate requests do not spend again",()=>{
  const turn={key:"one",round:1,id:"healer"};
  const context={turn,conditions:{}};
  const ledger=observeTurn(newLedger(),turn,context.conditions);
  const request={id:"aid",actor:"healer",kind:"medicine",cost:2,turn:turn.key,sequence:ledger.sequence};
  const paid=applyCommand(ledger,request,context);
  assert.equal(paid.entries.healer.normal,1);
  assert.equal(paid.operation.status,"pending");
  assert.equal(applyCommand(paid,request,context),paid);
  const completed=finishOperation(paid,"aid","complete");
  assert.throws(()=>applyCommand(completed,{...request,id:"potion",kind:"healing-consumable"},context),/Not enough/);
  assert.throws(()=>applyCommand(completed,{...request,id:"free",cost:0},context),/Invalid healing/);
});
