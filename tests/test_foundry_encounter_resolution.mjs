// SPDX-License-Identifier: AGPL-3.0-only
import test from "node:test";
import assert from "node:assert/strict";
import { canLootParticipant,cannotFight,combatantHealth,encounterXP,escrowXP,settleEncounterXP,outcomeIssue,resolutionBlocksActions } from "../Foundry/circe-pf2e-gm/encounter-resolution.mjs";

const actor=(statuses=[], hp=8) => ({
  uuid:"Actor.example",isDead:statuses.includes("dead"),statuses:new Set(statuses),
  system:{attributes:{hp:{value:hp,max:20}}},hasCondition:slug=>statuses.includes(slug),
});

test("Native defeated and zero HP do not imply death or permit automation",()=>{
  for (const [member,state] of [
    [{actor:actor(["dying","unconscious"],0)},"dying"],
    [{actor:actor(["unconscious"],0)},"unconscious"],
    [{actor:actor(["dead"],0)},"dead"],
    [{actor:actor([],0)},"down"],
    [{actor:actor(),isDefeated:true},"defeated"],
  ]) {
    assert.equal(combatantHealth(member).state,state);
    assert.equal(cannotFight(member),true);
  }
  assert.equal(cannotFight({id:"wolf",actor:actor()},{dispositions:{wolf:"retreating"}}),false);
  assert.equal(cannotFight({id:"wolf",actor:actor()},{dispositions:{wolf:"escaped"}}),true);
});

test("an unresolved withdrawal cannot be finalized as an escape or defeat",()=>{
  const roster=[{side:"party",state:"active"},{side:"opposition",state:"active",disposition:"retreating"}];
  assert.match(outcomeIssue("enemy-retreat",roster,""),/actually escaped/);
  assert.match(outcomeIssue("victory",roster,""),/still fight/);
  assert.match(outcomeIssue("defeat",roster,""),/still shows/);
  assert.match(outcomeIssue("surrender",roster,""),/accepted/);
  assert.match(outcomeIssue("capture",roster,""),/captured/);
  assert.match(outcomeIssue("ceasefire",roster,""),/agreed terms/);
  assert.equal(outcomeIssue("ceasefire",roster,"Both sides withdraw."),"");
  roster[1].disposition="escaped";
  assert.equal(outcomeIssue("enemy-retreat",roster,""),"");
  roster[0].disposition="escaped";
  assert.equal(outcomeIssue("player-retreat",roster,""),"");
});

test("XP delegates actual opposition and unique PCs to PF2e and preserves an existing atomic receipt",()=>{
  const roster=[{actor:"Actor.pc",pc:true,level:3},{actor:"Actor.pc",pc:true,level:3},
    {actor:"Actor.npc",side:"opposition",overcome:true,level:4},{actor:"Actor.second",side:"opposition",level:5}];
  const rules={gm:{calculateXP:(...args)=>{
    assert.deepEqual(args,[3,1,[4],[],{pwol:false}]);
    return {xpPerPlayer:240};
  }}};
  assert.equal(encounterXP(roster,"victory",rules,true),240);
  assert.equal(encounterXP(roster,"player-retreat",rules,true),0);
  assert.equal(encounterXP(roster,"victory",{},true),null);
  const pc={type:"character",isOwner:true,system:{details:{xp:{value:780}}},getFlag:()=>({})};
  assert.deepEqual(escrowXP(pc,"ref",240),{"system.details.xp.value":1020,"flags.circe-pf2e-gm.encounterXP.ref":240});
  pc.getFlag=()=>({ref:240});
  assert.equal(escrowXP(pc,"ref",240),null);
  assert.throws(()=>escrowXP(pc,"ref",40),/differs/);
});

test("loot cannot follow a recovered NPC or a different actor and requires search permission after surrender",()=>{
  const participant={actor:"Actor.example",side:"opposition",disposition:"surrendered"};
  assert.equal(canLootParticipant(participant,{actor:actor()},false),false);
  assert.equal(canLootParticipant(participant,{actor:actor()},true),true);
  assert.equal(canLootParticipant({...participant,disposition:""},{actor:actor(["unconscious"],0)},false),true);
  assert.equal(canLootParticipant({...participant,actor:"Actor.other"},{actor:actor(["dead"],0)},true),false);
  assert.equal(canLootParticipant({...participant,hidden:true},{actor:actor(["dead"],0)},true),false);
});

test("manual takeover permits the GM to reconcile mechanics while a saved result stays sealed",()=>{
  assert.equal(resolutionBlocksActions({pending:true}),true);
  assert.equal(resolutionBlocksActions({pending:true,intervention:{current:{status:"manual"}}}),false);
  assert.equal(resolutionBlocksActions({final:true,intervention:{current:{status:"manual"}}}),true);
  assert.equal(resolutionBlocksActions({offer:{id:"pending"}}),true);
});

test("XP recovery serializes awards and blocks queued writes after an uncertain result",async()=>{
  globalThis.game={user:{isActiveGM:true}};
  const receipts={};
  let writes=0, disconnect=false;
  const pc={type:"character",uuid:"Actor.xp-recovery",isOwner:true,system:{details:{xp:{value:0}}},
    getFlag:()=>receipts,async update(patch){
      await Promise.resolve();
      writes++;
      this.system.details.xp.value=patch["system.details.xp.value"];
      for(const field of Object.keys(patch).filter(key=>key.includes(".encounterXP.")))
        receipts[field.split(".").at(-1)]=patch[field];
      if(disconnect)throw Error("acknowledgement lost");
    }};
  await Promise.all([settleEncounterXP(pc,"first",25),settleEncounterXP(pc,"second",15)]);
  assert.equal(pc.system.details.xp.value,40);
  disconnect=true;
  const interrupted=await Promise.allSettled([settleEncounterXP(pc,"third",10),settleEncounterXP(pc,"fourth",20)]);
  assert.deepEqual(interrupted.map(result=>result.status),["rejected","rejected"]);
  assert.equal(pc.system.details.xp.value,50);
  disconnect=false;
  await settleEncounterXP(pc,"third",10);
  assert.equal(writes,3);
  assert.equal(pc.system.details.xp.value,50);
  await settleEncounterXP(pc,"fourth",20);
  assert.equal(pc.system.details.xp.value,70);
});
