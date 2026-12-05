import test from "node:test";
import assert from "node:assert/strict";
import {rankOptions} from "../Foundry/circe-pf2e-gm/tactical-npc.mjs";
import {spellTactics} from "../Foundry/circe-pf2e-gm/tactical-spells.mjs";
import {reactionFingerprint,applyReactionWindow} from "../Foundry/circe-pf2e-gm/reaction-window.mjs";

const spell=(target,fields={},...kinds)=>({damageKinds:new Set(kinds),
  system:{target:{value:target},damage:{one:{type:"fire"}},...fields}});
const offense={kind:"spell",id:"cantrip",purpose:"offense",atWill:true,rank:3,affected:1};
const ranked={...offense,id:"ranked",atWill:false,scarce:true};
const strike={kind:"strike",id:"strike",modifier:6};
const health={hp:.9,frightened:0,actions:3};

test("uses native save and spell mechanics to distinguish straightforward damage from custom outcomes",()=>{
  assert.equal(spellTactics(spell("2 creatures",{defense:{save:{basic:true}}},"damage")).manual,false);
  assert.equal(spellTactics(spell("1 creature",{defense:{save:{basic:false}}},"damage")).manual,true);
  assert.equal(spellTactics(spell("1 creature",{description:{value:"@UUID[Compendium.pf2e.conditionitems.Item.x]"}}, "damage")).manual,true);
  assert.equal(spellTactics(spell("1 creature",{},"damage")).manual,false);
  assert.equal(spellTactics(spell("1 creature",{},"healing")).kind,"heal");
  assert.equal(spellTactics(spell("1 willing creature",{},"healing")).willing,true);
  assert.equal(spellTactics(spell("1 willing living creature or 1 undead",{},"healing")).willing,true);
  assert.equal(spellTactics(spell("you",{})).kind,"support");
  assert.equal(spellTactics(spell("",{})),null);
});

test("trained caster saves resources against one foe but favors meaningful area opportunities",()=>{
  assert.equal(rankOptions([ranked,offense],"trained",health)[0].id,"cantrip");
  assert.equal(rankOptions([{...ranked,affected:5},offense],"trained",health)[0].id,"ranked");
  assert.notEqual(rankOptions([strike,{...offense,attacks:2}],"trained",health)[0].id,"cantrip");
});

test("wounded allies and morale can change the best action without exposing enemy HP",()=>{
  const rescue={...ranked,id:"rescue",purpose:"heal",injury:.95,rank:1};
  assert.equal(rankOptions([offense,strike,rescue],"trained",health)[0].id,"rescue");
  const withdraw={kind:"stride",id:"retreat",safety:20,afterDistance:25,travelCost:20};
  assert.equal(rankOptions([offense,strike,withdraw],"cautious",{...health,hp:.2})[0].id,"retreat");
  assert.equal(rankOptions([{...offense,kind:"sustain",id:"sustain",affected:3},strike],"trained",health)[0].id,"sustain");
});

test("spell placements and variant changes invalidate held reaction opportunities",()=>{
  const entry={normal:3,extra:0,attacks:0,spent:0}, context={anchor:"origin"};
  const a={kind:"spell",key:"slot-42",aim:"spell area A"};
  assert.notEqual(reactionFingerprint(a,context,entry),reactionFingerprint({...a,aim:"spell area B"},context,entry));
  const ledger={sequence:5,reactionWindow:{id:"window",sequence:5,status:"resolving",action:"spell",
    responded:[],pending:{actor:"player",operation:"roll"}},operation:{id:"roll",status:"complete",degree:3}};
  applyReactionWindow(ledger,{kind:"reaction-window-result",actor:"player",window:"window"},true);
  assert.equal(ledger.reactionWindow.status,"ready");
  assert.equal(ledger.reactionWindow.disrupted,true);
});
