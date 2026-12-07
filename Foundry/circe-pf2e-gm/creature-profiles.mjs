// SPDX-License-Identifier: AGPL-3.0-only
import { bridgeEndpoint } from "./bridge-endpoint.mjs";
const pending = new Map();
const checked = new Set();

function sourceId(actor) {
  return actor._stats?.compendiumSource || actor.sourceId || actor.uuid;
}

function cacheKey(actor) {
  return ["circe-tactics-4",game.world.id,sourceId(actor)].join(":");
}

export function cachedCreatureTactics(actor) {
  try {
    const record = JSON.parse(localStorage.getItem(cacheKey(actor)));
    return record?.origin === "inferred" && record.profile && Array.isArray(record.sources) ? record : null;
  } catch {
    return null;
  }
}

export async function prepareCreatureTactics(actor, {refresh=false}={}) {
  if (actor?.type !== "npc" || !game.user?.isActiveGM) return null;
  const key = cacheKey(actor);
  const local = cachedCreatureTactics(actor);
  if (!refresh && (local || checked.has(key))) return local;
  if (pending.has(key)) return pending.get(key);
  const active = (async () => {
    const id = sourceId(actor);
    const original = id.startsWith("Compendium.") ? await fromUuid(id) : actor;
    const source = original?.documentName === "Actor" ? original : actor;
    const html = source.system.details?.publicNotes;
    const text = typeof html === "string" ? new DOMParser().parseFromString(html,"text/html").body.textContent.trim() : "";
    const response = await fetch(bridgeEndpoint,{
      method:"POST",headers:{"Content-Type":"application/json"},signal:AbortSignal.timeout(145000),
      body:JSON.stringify({action:"creature-tactics",gmControl:true,campaign:game.world.id,
        identity:id,name:source.name,source:{reference:source.uuid,text:text.slice(0,2500)},
        models:{planner:game.settings.get("circe-pf2e-gm","model_planner")}}),
    });
    if (!response.ok) throw new Error("Creature profile request failed.");
    const result = await response.json();
    if (result.origin === "inferred" && result.profile && Array.isArray(result.sources)) {
      localStorage.setItem(key,JSON.stringify(result));
    }
    return result;
  })().finally(()=>{
    checked.add(key);
    pending.delete(key);
  });
  pending.set(key,active);
  return active;
}

export function creatureProfileOverride(actor, value) {
  const key=["circe-tactics-override",game.world.id,actor.uuid].join(":");
  if (value === "native") localStorage.removeItem(key);
  else if (value) localStorage.setItem(key,value);
  return localStorage.getItem(key) ?? null;
}
