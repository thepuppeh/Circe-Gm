import test from "node:test";
import assert from "node:assert/strict";
import {behavior, canAdvanceAutomatically, mayAutomate, rankOptions} from "../Foundry/circe-pf2e-gm/tactical-npc.mjs";
import {applyCommand, finishOperation, newLedger, observeTurn, readLedger} from "../Foundry/circe-pf2e-gm/combat-actions.mjs";

test("explicit NPC enrollment never includes the bound actor, a user's owned actor, or hidden participants", () => {
  const subject = {actorId:"17", actor:{id:"17",type:"npc",ownership:{}}, token:{hidden:false}};
  assert(mayAutomate(subject, "native", "", [{isGM:true}]));
  assert(!mayAutomate(subject, "", "", []));
  assert(!mayAutomate(subject, "native", "17", []));
  assert(!mayAutomate(subject, "native", "", [{isGM:false,id:"p",character:{id:"17"}}]));
  assert(!mayAutomate({...subject,actor:{...subject.actor,ownership:{default:3}}}, "native", "", [{isGM:false,id:"p"}]));
  assert(!mayAutomate({...subject,actor:{...subject.actor,type:"character"}}, "native", "", []));
  assert(!mayAutomate({...subject,token:{hidden:true}}, "native", "", []));
});

test("trained attackers favour a supported target, hunters favour isolated prey, and instinctive creatures close", () => {
  const engaged = {id:"ally target",kind:"strike",modifier:6,allyPressure:2,distance:20,ranged:true};
  const isolated = {id:"isolated target",kind:"strike",modifier:6,allyPressure:0,distance:20,ranged:true};
  const approach = {id:"approach",kind:"stride",progress:25,entersReach:true,travelCost:25};
  assert.equal(behavior("native",-5),"instinctive");
  assert.equal(behavior("native",2),"trained");
  assert.equal(rankOptions([engaged,isolated],"trained",{hp:1,actions:3})[0].id,engaged.id);
  assert.equal(rankOptions([engaged,isolated],"hunter",{hp:1,actions:3})[0].id,isolated.id);
  assert.equal(rankOptions([approach],"instinctive",{hp:1,actions:3})[0].id,approach.id);
});

test("cautious combatants retreat or Step to create space, reckless ones keep attacking", () => {
  const attack = {id:"strike",kind:"strike",modifier:5,ranged:true,threatened:true};
  const step = {id:"step",kind:"step",safety:5,threatened:true,keepDistance:true,travelCost:5};
  const stride = {id:"long retreat",kind:"stride",safety:20,threatened:true,travelCost:20};
  assert.equal(rankOptions([attack,step,stride],"cautious",{hp:.4,actions:2})[0].id,stride.id);
  assert.equal(rankOptions([attack,step],"balanced",{hp:.9,actions:2})[0].id,step.id);
  assert.equal(rankOptions([attack,stride],"bold",{hp:.1,frightened:2,actions:2})[0].id,attack.id);
  assert.deepEqual(rankOptions([ {id:"idle",kind:"stride",progress:0}, {id:"spell",kind:"cast"} ],
    "trained",{hp:1,actions:1}),[]);
});

test("shared encounter journal persists enrollment, action outcomes and pause across reload", () => {
  const turn = {id:"npc",round:1,key:"1:npc"};
  const context = {turn,conditions:{}};
  let ledger = observeTurn(newLedger(),turn);
  const run = (kind,id,fields={})=>applyCommand(ledger,{actor:turn.id,kind,id,turn:turn.key,sequence:ledger.sequence,...fields},context);
  ledger=run("tactics","settings",{mode:"confirm",profile:"cautious"});
  ledger=run("strike","shot",{label:"Knife",targetName:"Enemy",tactical:true});
  ledger=readLedger(JSON.stringify(ledger));
  assert.equal(ledger.operation.status,"pending");
  assert.equal(ledger.entries.npc.normal,2);
  assert.equal(run("strike","shot",{tactical:true}),ledger);
  ledger=finishOperation(ledger,"shot","complete",{degree:1});
  assert.equal(ledger.entries.npc.tacticalLog[0].degree,1);
  ledger=run("tactics","pause",{paused:true});
  ledger=readLedger(JSON.stringify(ledger));
  assert.deepEqual(ledger.tactics,{mode:"confirm",profiles:{npc:"cautious"},paused:true});
  assert.equal(finishOperation(ledger,"shot","complete",{degree:3}),ledger);
});

test("the tactical path validator delegates wall and terrain costs and rejects occupied destinations", async () => {
  const {measureTacticalPath}=await import("../Foundry/circe-pf2e-gm/tactical-foundry.mjs");
  const source={x:100,y:100,elevation:0,width:1,height:1};
  const token={...source,id:"hunter",level:"ground",movementAction:"walk",toObject:()=>source,
    getCompleteMovementPath:path=>path,
    measureMovementPath:path=>({waypoints:path.map((_,i)=>({distance:5*i}))})};
  const wall={blocked:false};
  token.object = {
    constrainMovementPath:path=>[path,wall.blocked],
    createTerrainMovementPath:path=>path.map(point=>({...point,terrain:point.x===200})),
    measureMovementPath:path=>({waypoints:path.map(point=>({backward:{cost:point.terrain ? 10 : 5}}))}),
  };
  const canvas={scene:{grid:{isSquare:true,size:100}},level:{elevation:{base:0}},
    dimensions:{sceneRect:{contains:(x,y)=>x>=0 && y>=0 && x<500 && y<500}},tokens:{placeables:[]}};
  const context={speed:25,anchor:"hunter:100:100:0",conditions:{}};
  const entry={};
  const rough=[{x:200,y:100}];
  const open=[{x:100,y:200}];
  assert.deepEqual(measureTacticalPath(token,rough,context,entry,"stride",canvas),{distance:5,cost:10});
  assert.equal(measureTacticalPath(token,rough,context,entry,"step",canvas),null);
  assert.deepEqual(measureTacticalPath(token,open,context,entry,"step",canvas),{distance:5,cost:5});
  canvas.tokens.placeables.push({document:{...source,x:100,y:200,level:"ground"}});
  assert.equal(measureTacticalPath(token,open,context,entry,"stride",canvas),null);
  assert.equal(measureTacticalPath(token,[{x:200,y:200}],context,entry,"stride",canvas),null);
  wall.blocked=true;
  assert.equal(measureTacticalPath(token,rough,context,entry,"stride",canvas),null);
});

test("an NPC-only automatic round waits for the GM instead of wrapping indefinitely", () => {
  const order = [{id:"wolf",actor:{}},{id:"scout",actor:{}},{id:"pc",actor:{},isDefeated:true}];
  const managed = member => member.id !== "pc";
  assert(canAdvanceAutomatically(order,"wolf",managed));
  assert(!canAdvanceAutomatically(order,"scout",managed));
  order[2].isDefeated=false;
  assert(canAdvanceAutomatically(order,"scout",managed));
  assert(canAdvanceAutomatically([order[2],order[0],order[1]],"scout",managed));
});

test("a trained ranged combatant reloads from a good firing position instead of closing into melee", () => {
  const close = {id:"close",kind:"stride",progress:20,travelCost:20,entersReach:true,holdRange:true};
  const reload = {id:"reload",kind:"reload",cost:1};
  const step = {id:"step",kind:"step",safety:5,threatened:true,keepDistance:true,travelCost:5,holdRange:true};
  const state = {hp:1,actions:1};
  assert.deepEqual(rankOptions([close,reload],"trained",state).map(option=>option.id),["reload"]);
  assert.equal(rankOptions([{...close,holdRange:false},reload],"trained",state)[0].id,"close");
  assert.equal(rankOptions([close,reload],"bold",state)[0].id,"close");
  assert.equal(rankOptions([close,reload,step],"trained",state)[0].id,"step");
  assert.equal(rankOptions([{...close,progress:-20,safety:20},reload],"cautious",{...state,hp:.1})[0].id,"close");
});

test("an NPC Step cannot reset the next diagonal's cost by starting a new activity", async () => {
  const {measureTacticalPath}=await import("../Foundry/circe-pf2e-gm/tactical-foundry.mjs");
  const source={x:100,y:100,elevation:0,width:1,height:1};
  const token={...source,id:"hunter",level:"ground",movementAction:"walk",toObject:()=>source,
    movementHistory:[{x:0,y:0},{...source,cost:5}],
    constructor:{arePositionsEqual:(a,b)=>a.x===b.x && a.y===b.y},getCompleteMovementPath:path=>path,
    measureMovementPath:path=>({waypoints:path.map((_,i)=>({distance:[0,5,15][i]}))})};
  token.object={
    constrainMovementPath:(path,{history})=>{
      assert.equal(history.length,2);
      return [path,false];
    },
    createTerrainMovementPath:path=>path,
    measureMovementPath:path=>({waypoints:path.map((_,i)=>({backward:{cost:[0,5,10][i]}}))}),
  };
  const ctx={speed:25,anchor:"hunter:100:100:0",conditions:{}};
  const canvas={scene:{grid:{isSquare:true,size:100}},level:{elevation:{base:0}},
    dimensions:{sceneRect:{contains:()=>true}},tokens:{placeables:[]}};
  assert.equal(measureTacticalPath(token,[{x:200,y:200}],ctx,{},"step",canvas),null);
  assert.deepEqual(measureTacticalPath(token,[{x:200,y:200}],ctx,{},"stride",canvas),{distance:10,cost:10});
});
