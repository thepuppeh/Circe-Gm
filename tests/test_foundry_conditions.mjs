// SPDX-License-Identifier: AGPL-3.0-only
import test from "node:test";
import assert from "node:assert/strict";
import { actorConditions, applyCommand, finishOperation, newLedger, observeTurn } from "../Foundry/circe-pf2e-gm/combat-actions.mjs";
import { actorsNeedingClockRefresh, activityRestriction, canStand, changeNativeCondition, conditionRevision, effectDuration } from "../Foundry/circe-pf2e-gm/conditions.mjs";

function nativeActor(items=[]) {
  const docs=new Map(items.map(item=>[item.id,item]));
  return {
    items:docs,isOwner:true,
    itemTypes:{condition:items},
    conditions:{
      get stored() {return [...docs.values()];},
      get active() {return [...docs.values()].filter(item=>item.active!==false);},
      bySlug(slug,{active}) {return [...docs.values()].filter(item=>item.slug===slug && (item.active!==false)===active);},
    },
    async increaseCondition(value) {
      if (typeof value === "string") {
        const item={id:"new-"+value,type:"condition",slug:value,active:true,value:1};
        docs.set(item.id,item);
        return item;
      }
      value.value++;
      return value;
    },
    async decreaseCondition(item,options) {
      if (options?.forceRemove || !item.value || item.value===1) docs.delete(item.id);
      else item.value--;
    },
  };
}

test("condition controls delegate exact edits and reject stale, duplicate and dependent writes",async ()=>{
  const frightened={id:"fear",type:"condition",slug:"frightened",value:2,active:true};
  const locked={id:"grab",type:"condition",slug:"grabbed",isLocked:true,active:true};
  const pc=nativeActor([frightened,locked]);
  const expected=conditionRevision(frightened);
  assert.equal((await changeNativeCondition(pc,{kind:"apply",slug:"frightened"})).changed,false);
  assert.equal((await changeNativeCondition(pc,{kind:"increase",id:"fear",expected})).changed,true);
  assert.equal(frightened.value,3);
  assert.equal((await changeNativeCondition(pc,{kind:"reduce",id:"fear",expected})).changed,false);
  assert.equal((await changeNativeCondition(pc,{kind:"remove",id:"grab",expected:conditionRevision(locked)})).changed,false);
  assert.equal((await changeNativeCondition(pc,{kind:"apply",slug:"sickened"})).changed,true);
  assert.equal((await changeNativeCondition(pc,{kind:"reduce",id:"new-sickened",expected:conditionRevision(pc.items.get("new-sickened"))})).changed,true);
  assert.equal(pc.items.has("new-sickened"),false);
  assert.equal((await changeNativeCondition(pc,{kind:"remove",id:"fear",expected:conditionRevision(frightened)})).changed,true);
  assert.equal(pc.items.has("fear"),false);
});

test("suppression changes legal actions without duplicating numeric modifiers",()=>{
  const pc=nativeActor([{id:"bind",slug:"restrained",active:true},{id:"fear",slug:"frightened",value:3,active:false},
    {id:"sick",slug:"sickened",value:1,active:true}]);
  const status=actorConditions(pc);
  assert.equal(status.frightened,0);
  assert.equal(status.immobilized,true);
  assert.match(activityRestriction(status,"strike"),/Restrained/);
  assert.match(activityRestriction(status,"step"),/immobilizing/);
  assert.equal(activityRestriction({sickened:true},"strike"),"");
  assert.match(activityRestriction({grabbed:true},"reload"),/DC 5/);
  assert.equal(activityRestriction({grabbed:true},"strike"),"");
  assert.match(activityRestriction({prone:true},"stride"),/Stand/);
  assert.match(activityRestriction({confused:true},"reaction"),/Confused/);
  assert.match(activityRestriction({blinded:true},"strike"),/Blinded/);
});

test("Stand spends an action exactly once, with a durable native receipt and source checks",()=>{
  const prone={id:"prone",slug:"prone",active:true};
  assert.equal(canStand(nativeActor([prone])),true);
  assert.equal(canStand(nativeActor([{...prone,isLocked:true}])),false);
  assert.equal(canStand(nativeActor([prone,{...prone,id:"second",active:false}])),false);
  const turn={id:"npc",key:"1:npc",round:1};
  const original=observeTurn(newLedger(),turn);
  const context={turn,conditions:{prone:true}};
  const request={id:"native-stand",actor:"npc",kind:"stand",turn:turn.key,sequence:original.sequence};
  assert.throws(()=>applyCommand(original,{...request,kind:"stride"},context),/prone/);
  const booked=applyCommand(original,request,context);
  assert.equal(booked.entries.npc.normal,2);
  assert.equal(booked.entries.npc.attacks,0);
  assert.equal(booked.operation.status,"pending");
  const completed=finishOperation(booked,request.id,"complete");
  assert.equal(applyCommand(completed,request,context),completed);
});

test("duration display follows native source, expiry and world-time state read-only",()=>{
  const item={origin:{name:"Caster"},actor:{name:"Recipient"},
    system:{duration:{unit:"rounds",value:2,expiry:"turn-start"}},remainingDuration:{remaining:6,expired:false}};
  assert.match(effectDuration(item),/2 rounds.*6 s.*Caster/);
  item.system.duration.expiry="turn-end";
  assert.match(effectDuration(item),/end of turn at source initiative/);
  item.system.duration.expiry="round-end";
  assert.match(effectDuration(item),/end of round/);
  item.remainingDuration={remaining:0,expired:true};
  assert.equal(effectDuration(item),"Expired in PF2e");
  assert.equal(effectDuration({system:{duration:{unit:"encounter"}}}),"Encounter");
});

test("mixed play refreshes only actors whose native effect expired outside combat",()=>{
  const explorer={uuid:"Actor.explorer"}, fighter={uuid:"Actor.fighter"}, other={uuid:"Actor.other"};
  const later={actor:other,system:{expired:false},remainingDuration:{expired:false}};
  const record=actor=>({actor,system:{expired:false},remainingDuration:{expired:true}});
  const expired=record(explorer);
  const effects=[expired,expired,record(fighter),later];
  const encounters=[{active:true,started:true,combatants:[{actor:fighter}]}];
  assert.deepEqual(actorsNeedingClockRefresh(effects,encounters),[explorer]);
  expired.system.expired=true;
  assert.deepEqual(actorsNeedingClockRefresh(effects,encounters),[]);
});
