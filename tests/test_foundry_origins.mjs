// SPDX-License-Identifier: AGPL-3.0-only
import test from "node:test";
import assert from "node:assert/strict";
import {selectStarters} from "../Foundry/circe-pf2e-gm/campaign-origins-ui.mjs";

function actor(name, className, ancestry, gender) {
  return {name,itemTypes:{class:[{name:className}],ancestry:[{name:ancestry}]},
    system:{details:{gender:{value:gender}}}};
}

test("complete pregen picks one per available class and prefers variety among alternatives", ()=>{
  const builds=[actor("Remi","Fighter","Kobold","M/He/Him"),actor("Lumen","Bard","Kobold","She/her"),
    actor("Tal","Bard","Halfling","F/She/Her"),actor("Nola","Inventor","Dwarf","F/She/Her"),
    actor("Milo","Inventor","Dwarf","M/He/Him")];
  const roster=selectStarters(builds);
  assert.deepEqual(roster.map(entry=>entry.name),["Tal","Remi","Milo"]);
  assert.equal(new Set(roster.map(entry=>entry.itemTypes.ancestry[0].name)).size,3);
  assert.equal(builds.length,5);
});
