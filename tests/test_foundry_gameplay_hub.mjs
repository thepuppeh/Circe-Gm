import {test} from "node:test";
import assert from "node:assert/strict";

globalThis.Hooks={on(){},once(){}};
const {hubOverview}=await import("../Foundry/circe-pf2e-gm/gameplay-hub.mjs");

test("hub highlights native journey, combat, reaction and camp context without hiding shortcuts",()=>{
  const overview=hubOverview({gm:true,worldMap:{position:{destination:"Driftwood",remainingKm:1.75}},
    sceneName:"Dock Scene",scene:{location:"Inn",merchant:true},clock:{date:"2 Rova",time:"16:30",period:"Afternoon"},
    combat:{started:true,round:2},tactics:{automation:"Automatic",reaction:true},camp:{kind:"Inn",status:"paused"}});
  assert.equal(overview.entries.find(([key])=>key==="Location")[1],"On the road");
  assert.equal(overview.entries.find(([key])=>key==="Journey")[1],"Driftwood · 1.8 km left");
  assert.equal(overview.entries.find(([key])=>key==="Combat")[1],"Round 2 · NPC automation automatic");
  assert.deepEqual([...overview.relevant],["combat","spells","reaction","merchant","map","exploration","supplies","rest"]);
});

test("hub does not display private geography, scene memory or automation on a player projection",()=>{
  const projection=hubOverview({gm:false,worldMap:{withheld:true,position:{location:"Vault",destination:"Hidden Cave"}},
    sceneName:"Secret Map",scene:{location:"Private Place",merchant:true},
    combat:{started:true,round:3},tactics:{automation:"Paused",review:true},
    camp:{kind:"Camp",status:"complete"},clockRecord:{journey:{status:"underway"}}});
  assert.deepEqual(projection.entries,[["Location","Location undisclosed"],["Campaign time","Calendar unavailable"],
    ["Journey","Undisclosed"],["Combat","Round 3"]]);
  assert.deepEqual([...projection.relevant],["combat","spells"]);
});


test("player location only falls back to a public geography projection",()=>{
  const base={gm:false,worldMap:{},sceneName:"GM-only canvas label",scene:{location:"GM-only memory"},tactics:{}};
  assert.deepEqual(hubOverview(base).entries[0],["Location","No location confirmed"]);
  assert.deepEqual(hubOverview({...base,worldMap:{position:{location:"Public wharf"}}}).entries[0],["Location","Public wharf"]);
});
