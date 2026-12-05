import test from "node:test";
import assert from "node:assert/strict";
import {applyCommand, finishOperation, newLedger, observeTurn, readLedger} from "../Foundry/circe-pf2e-gm/combat-actions.mjs";
import {reactionFingerprint, reactionStillMatches, remainingOffers} from "../Foundry/circe-pf2e-gm/reaction-window.mjs";
import {moraleState, rankOptions} from "../Foundry/circe-pf2e-gm/tactical-npc.mjs";

const assault={id:"npc",key:"1:npc",round:1};
function entry() {
  let ledger=observeTurn(newLedger(),{id:"pc",key:"1:pc",round:1});
  return observeTurn(ledger,assault);
}
function command(ledger,kind,actor,id,fields={}) {
  return applyCommand(ledger,{kind,actor,id,turn:assault.key,sequence:ledger.sequence,...fields},
    {turn:assault,conditions:{},reactionIds:["owned"]});
}
function open(ledger,action="reload") {
  return command(ledger,"reaction-window-open","npc","gate",{action,cost:1,fingerprint:"reload-now",
    offers:[{actor:"pc",users:["player"],strikes:[{key:"fist",label:"Fist"}]}]});
}

test("a saved reaction window authenticates the answering player and a pass leaves the resource available",()=>{
  let ledger=readLedger(JSON.stringify(open(entry())));
  const answer=(user,key)=>command(ledger,"reaction-window-answer","pc","answer",{window:"gate",user,key});
  assert.equal(remainingOffers(ledger.reactionWindow).length,1);
  assert.throws(()=>answer("imposter","fist"),/cannot answer/);
  assert.throws(()=>answer("player","made-up spell"),/cannot answer/);
  ledger=answer("player","pass");
  assert.equal(ledger.reactionWindow.status,"ready");
  assert.equal(ledger.entries.pc.reaction,true);
  assert.equal(ledger.entries.npc.normal,3);
  assert.equal(answer("player","pass"),ledger);
  assert.throws(()=>command(ledger,"reaction-window-answer","pc","second",{window:"gate",user:"player",key:"fist"}),/cannot answer/);
});

test("a confirmed native critical consumes the reaction once and disrupts a reload before inventory changes",()=>{
  let ledger=open(entry());
  ledger=command(ledger,"reaction-window-answer","pc","choice",{window:"gate",user:"player",key:"fist",operation:"choice-strike"});
  assert.equal(ledger.reactionWindow.status,"resolving");
  assert.throws(()=>command(ledger,"reaction-window-result","pc","early",{window:"gate"}),/review/);
  ledger=command(ledger,"strike","pc","choice-strike",{reactionItem:"owned",event:"gate"});
  ledger=finishOperation(ledger,"choice-strike","complete",{degree:3});
  ledger=readLedger(JSON.stringify(ledger));
  ledger=command(ledger,"reaction-window-result","pc","verified",{window:"gate"});
  assert.equal(ledger.reactionWindow.disrupted,true);
  assert.equal(ledger.entries.pc.attacks,0);
  assert.equal(ledger.entries.pc.reaction,false);
  ledger=command(ledger,"activity","npc","charge",{cost:1,disruptedWindow:"gate"});
  assert.equal(ledger.entries.npc.normal,2);
  assert.equal(ledger.reactionWindow,null);
  assert.throws(()=>command(ledger,"activity","npc","charge-again",{cost:1,disruptedWindow:"gate"}),/changed/);
});

test("turn changes expire windows and fingerprints bind openings to the original action and budget",()=>{
  const ledger=open(entry(),"stride");
  assert.equal(observeTurn(ledger,{id:"new",key:"1:new",round:1}).reactionWindow,undefined);
  const a={kind:"stride",path:[{x:1,y:2}]};
  const subject={anchor:"origin"};
  const bound={sequence:ledger.sequence,fingerprint:reactionFingerprint(a,subject,ledger.entries.npc)};
  assert(reactionStillMatches(bound,ledger.sequence,a,subject,ledger.entries.npc));
  assert(!reactionStillMatches(bound,ledger.sequence,a,{anchor:"moved"},ledger.entries.npc));
  assert(!reactionStillMatches(bound,ledger.sequence+1,a,subject,ledger.entries.npc));
  assert.notEqual(reactionFingerprint(a,subject,ledger.entries.npc),
    reactionFingerprint(a,subject,{...ledger.entries.npc,spent:1,normal:2}));
  assert.notEqual(reactionFingerprint(a,subject,ledger.entries.npc),
    reactionFingerprint({...a,path:[{x:2,y:2}]},subject,ledger.entries.npc));
});

test("visible losses and pressure can split a group without applying uniform fear to fearless or bold creatures",()=>{
  const state={hp:.4,frightened:0,casualties:2,wounded:1,allies:1,foes:3,leader:0};
  const careful={morale:1,self_preservation:4,coordination:3,retreat:"early",surrender:"when_cornered"};
  const steady={morale:4,self_preservation:1,coordination:1,retreat:"rare",surrender:"rare"};
  assert(moraleState(careful,state).retreat);
  assert(!moraleState(steady,state).retreat);
  assert(!moraleState(careful,{...state,fearless:true}).retreat);
  const earlyPressure={...state,casualties:1};
  assert(moraleState(careful,{...earlyPressure,leader:4}).resolve > moraleState(careful,earlyPressure).resolve);
  const strike={kind:"strike",id:"attack",modifier:6};
  assert.equal(rankOptions([strike],"native",{hp:.4,actions:3,morale:moraleState(careful,state)})[0].kind,"strike");
  assert.equal(rankOptions([strike],"instinctive",{hp:.1,frightened:2,actions:3,fearless:true})[0].kind,"strike");
});

test("linked compendium preparation sends only public description and reuses the saved inference",async()=>{
  const {cachedCreatureTactics,prepareCreatureTactics}=await import("../Foundry/circe-pf2e-gm/creature-profiles.mjs");
  const source="Compendium.pf2e.monster-core.Actor.creature";
  const old=Object.fromEntries(["game","fromUuid","DOMParser","localStorage","fetch"].map(key=>[key,globalThis[key]]));
  const map=new Map();
  let requests=0;
  try {
    globalThis.game={user:{isActiveGM:true},world:{id:"tactics-test"},settings:{get:()=>"planner"}};
    globalThis.localStorage={getItem:key=>map.get(key),setItem:(key,value)=>map.set(key,value)};
    globalThis.DOMParser=class { parseFromString(value){return {body:{textContent:value}};} };
    globalThis.fromUuid=async uuid=>{
      assert.equal(uuid,source);
      return {uuid,documentName:"Actor",name:"Cave Watcher",
        system:{details:{publicNotes:"It warns allies before attacking.",privateNotes:"GM-only plot detail"}}};
    };
    globalThis.fetch=async (_url,request)=>{
      requests++;
      const body=JSON.parse(request.body);
      assert.equal(body.identity,source);
      assert.equal(body.name,"Cave Watcher");
      assert.deepEqual(body.source,{reference:source,text:"It warns allies before attacking."});
      assert(!request.body.includes("GM-only"));
      return {ok:true,json:async()=>({origin:"inferred",profile:{leadership:3},sources:[{reference:source}]})};
    };
    const custom={type:"npc",uuid:"Actor.local",_stats:{compendiumSource:source}};
    const first=await prepareCreatureTactics(custom);
    assert.deepEqual(cachedCreatureTactics({...custom,uuid:"Actor.another"}),first);
    await prepareCreatureTactics({...custom,uuid:"Actor.another"});
    assert.equal(requests,1);
  } finally {
    for(const [key,value] of Object.entries(old)) {
      if(value===undefined) delete globalThis[key];
      else globalThis[key]=value;
    }
  }
});

test("a disrupted spell keeps its durable window until the GM reconciles it",()=>{
  let ledger=command(entry(),"reaction-window-open","npc","gate",{action:"spell",cost:2,
    tacticKey:"spell:slot",label:"Native spell",fingerprint:"native-spell",
    offers:[{actor:"pc",users:["player"],strikes:[{key:"fist",label:"Fist"}]}]});
  ledger=command(ledger,"reaction-window-answer","pc","choice",{window:"gate",user:"player",key:"fist",operation:"choice-strike"});
  ledger=command(ledger,"strike","pc","choice-strike",{reactionItem:"owned",event:"gate"});
  ledger=finishOperation(ledger,"choice-strike","complete",{degree:3});
  ledger=command(ledger,"reaction-window-result","pc","verified",{window:"gate"});
  ledger=command(ledger,"intervention-open","npc","ticket",{category:"unsupported",key:"spell:slot",
    intent:ledger.reactionWindow.label,reason:"Review the disrupted spell costs."});
  ledger=readLedger(JSON.stringify(ledger));
  assert.equal(ledger.reactionWindow.disrupted,true);
  assert.equal(ledger.entries.npc.normal,3);
  assert.equal(ledger.entries.pc.reaction,false);
  ledger=command(ledger,"intervention-take-over","npc","take-over",{ticket:"ticket"});
  ledger=command(ledger,"intervention-resume","npc","resume",{ticket:"ticket"});
  assert.equal(ledger.reactionWindow,null);
  assert.deepEqual(ledger.intervention.skipped,["spell:slot"]);
  assert.equal(ledger.entries.npc.normal,3);
});
