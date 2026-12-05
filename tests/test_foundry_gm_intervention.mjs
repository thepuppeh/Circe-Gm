import test from "node:test";
import assert from "node:assert/strict";
import {changeIntervention} from "../Foundry/circe-pf2e-gm/gm-intervention.mjs";
import {applyCommand,newLedger,observeTurn,readLedger,finishOperation} from "../Foundry/circe-pf2e-gm/combat-actions.mjs";

const error={kind:"intervention-open",id:"first",key:"reload:crossbow",intent:"Reload",reason:"Check ammunition."};
test("temporary errors get one replan and repeated reports do not replace the current hand-off",()=>{
  let state=changeIntervention(null,{...error,category:"temporary"});
  assert.equal(changeIntervention(state,{...error,id:"duplicate",category:"temporary"}),state);
  state=changeIntervention(state,{kind:"intervention-take-over",ticket:"first"});
  assert.equal(state.current.status,"manual");
  state=changeIntervention(state,{kind:"intervention-resume",ticket:"first"});
  assert.deepEqual(state.skipped,[]);
  state=changeIntervention(state,{...error,id:"second",category:"temporary"});
  assert.equal(changeIntervention(state,{kind:"intervention-resume",ticket:"first"}),state);
  state=changeIntervention(state,{kind:"intervention-resume",ticket:"second"});
  assert.deepEqual(state.skipped,["reload:crossbow"]);
  assert.equal(state.current,null);
});

test("wrong actor cannot reconcile or replay a saved operation whose native result is uncertain",()=>{
  const turn={id:"npc",key:"1:npc",round:1};
  let ledger=observeTurn(newLedger(),turn);
  const run=(kind,id,fields={})=>applyCommand(ledger,{kind,id,actor:"npc",turn:turn.key,
    sequence:ledger.sequence,...fields},{turn,conditions:{}});
  ledger=run("reload","native",{cost:1,tactical:true,tacticKey:error.key});
  ledger=run("intervention-open","ticket",{key:error.key,intent:error.intent,reason:error.reason,category:"unverified"});
  ledger=readLedger(JSON.stringify(ledger));
  assert.equal(ledger.entries.npc.normal,2);
  assert.throws(()=>run("intervention-resume","invalid",{ticket:"ticket",actor:"pc"}),/current automation/);
  assert.equal(run("intervention-skip","pending",{ticket:"ticket"}),ledger);
  ledger=run("intervention-take-over","manual",{ticket:"ticket"});
  ledger=finishOperation(ledger,"native","review");
  ledger=run("intervention-resume","resume",{ticket:"ticket"});
  assert.deepEqual(ledger.intervention.skipped,[error.key]);
  assert.equal(ledger.entries.npc.spent,1);
  assert.equal(ledger.operation.status,"review");
  ledger=observeTurn(ledger,{id:"pc",key:"1:pc",round:1});
  assert.equal(ledger.intervention,undefined);
});

test("Skip drops an unsupported action without consuming a reserved budget",()=>{
  const state=changeIntervention(null,{...error,category:"unsupported"});
  assert.equal(changeIntervention(state,{kind:"intervention-skip",ticket:"incorrect ticket"}),state);
  const after=changeIntervention(state,{kind:"intervention-skip",ticket:"first"});
  assert.deepEqual(after.skipped,[error.key]);
});


test("an open manual Stride cannot recreate the same intervention on Resume or refund its cost on Skip",()=>{
  const turn={id:"npc",key:"1:npc",round:1};
  let ledger=observeTurn(newLedger(),turn);
  const run=(kind,id,fields={})=>applyCommand(ledger,{kind,id,actor:"npc",turn:turn.key,
    sequence:ledger.sequence,...fields},{turn,conditions:{},speed:25,anchor:{x:0,y:0}});
  ledger=run("stride","manual",{distance:25});
  assert.equal(ledger.entries.npc.spent,1);
  ledger=run("intervention-open","ticket",{key:"manual-movement",intent:"Finish Stride",reason:"Movement open",
    category:"temporary"});
  assert.equal(run("intervention-resume","resume",{ticket:"ticket"}),ledger);
  ledger=run("intervention-skip","skip",{ticket:"ticket"});
  assert.equal(ledger.entries.npc.spent,1);
  assert.equal(ledger.entries.npc.movement,null);
  assert.equal(ledger.intervention.current,null);
});
