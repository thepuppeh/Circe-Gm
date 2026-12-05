// SPDX-License-Identifier: AGPL-3.0-only
// Foundry owns effects, their clock, and all modifier/stacking calculations.
export function activeCondition(actor, slug) {
  const match = actor?.conditions?.bySlug?.(slug,{active:true})?.[0] ?? actor?.getCondition?.(slug);
  return match?.active === false ? null : match;
}

export function conditionActive(actor, slug) {
  if (typeof actor?.conditions?.hasType === "function") return Boolean(actor.conditions.hasType(slug) || activeCondition(actor,slug));
  if (typeof actor?.conditions?.bySlug === "function") return Boolean(activeCondition(actor,slug));
  return Boolean(activeCondition(actor,slug) || actor?.hasCondition?.(slug));
}

export function conditionValue(item) {
  return item?._source?.system?.value?.value ?? item?.value ?? item?.system?.value?.value ?? null;
}

export function conditionDocuments(actor) {
  const stored = Array.from(actor?.conditions?.stored ?? actor?.itemTypes?.condition ?? []);
  const active = Array.from(actor?.conditions?.active ?? []);
  return [...new Map([...stored,...active].map(item => [item.id,item])).values()];
}

export function effectDuration(effect) {
  const duration = effect.system?.duration;
  const time = effect.remainingDuration;
  const origin = effect.origin?.name ?? effect.actor?.name;
  if (!duration) return "";
  if (time?.expired || effect.system.expired) return "Expired in PF2e";
  if (duration.unit === "unlimited") return "Unlimited";
  if (duration.unit === "encounter") return "Encounter";
  const expiry = duration.expiry === "round-end" ? "end of round" :
    duration.expiry === "turn-end" ? "end of turn at source initiative" :
    duration.expiry === "turn-start" ? "start of " + (origin ? origin + "’s turn" : "source turn") : "";
  const remaining = Number.isFinite(time?.remaining) ? Math.max(0,Math.ceil(time.remaining)) + " s on Foundry’s clock" : "";
  return [duration.value + " " + duration.unit,remaining,expiry].filter(Boolean).join(" · ");
}

export function activityRestriction(conditions, kind) {
  if (["stride","step","stand"].includes(kind) && conditions.immobilized)
    return "An immobilizing condition prevents this move action.";
  if (["stride","step"].includes(kind) && conditions.prone)
    return "Use Stand or adjudicate Crawl before moving while prone.";
  if (["strike","reload","reaction"].includes(kind) && conditions.restrained)
    return "Restrained prevents this attack or manipulate activity. Resolve Escape from its actual source.";
  if (kind === "reload" && conditions.grabbed)
    return "Reloading while Grabbed requires a DC 5 flat check. Resolve it in Foundry before recording the action.";
  if (kind === "strike" && conditions.blinded)
    return "Blinded needs perception and targeting adjudication. Resolve this Strike in Foundry.";
  if (["strike","reload","reaction","stride","step","stand"].includes(kind) && conditions.confused)
    return "Confused changes targeting and action choices. Ask the GM to adjudicate this turn.";
  return "";
}

export function canStand(actor) {
  const prone = conditionDocuments(actor).filter(item=>item.slug === "prone");
  return prone.length === 1 && prone[0].active !== false && !prone[0].isLocked && !prone[0].inMemoryOnly;
}

export function conditionRevision(item) {
  return JSON.stringify([item.id,item.slug,conditionValue(item),item.active,item.isLocked,
    item._stats?.modifiedTime,item.system?.references]);
}

export async function changeNativeCondition(actor,request) {
  if (!actor?.isOwner) throw Error("The active GM must be able to edit this actor.");
  const {kind,id,slug,expected} = request;
  if (kind === "apply") {
    if (slug === "persistent-damage") throw Error("Set the damage and recovery check on the native actor sheet.");
    if (conditionDocuments(actor).some(item=>item.slug===slug)) return {changed:false,reason:"PF2e already has this condition. Edit the existing source or use the sheet to add another."};
    const created = await actor.increaseCondition(slug);
    if (!created?.id || !conditionDocuments(actor).some(item=>item.id===created.id)) throw Error("Foundry did not verify the new condition.");
    return {changed:true};
  }
  const item = actor.items.get(id);
  if (!item || item.type !== "condition" || item.isLocked || item.inMemoryOnly || item.slug === "persistent-damage" ||
      conditionRevision(item)!==expected) return {changed:false,reason:"The condition changed or is granted by another source. Review it on the actor sheet."};
  const value = conditionValue(item);
  if (kind === "increase" && Number.isInteger(value)) await actor.increaseCondition(item);
  else if (kind === "reduce" && Number.isInteger(value)) await actor.decreaseCondition(item);
  else if (kind === "remove") await actor.decreaseCondition(item,{forceRemove:true});
  else throw Error("This native condition does not support that change.");
  const after = actor.items.get(id);
  const next = conditionValue(after);
  if ((kind === "remove" && after) || (kind === "reduce" && (value === 1 ? after : next !== value-1)) ||
      (kind === "increase" && (!after || !Number.isInteger(next) || next < value || next > value+1))) {
    throw Error("Foundry did not verify the condition change. Review the actor sheet.");
  }
  return {changed:!after || next!==value,reason:next===value ? "PF2e capped this condition at its native value." : ""};
}

export function actorsNeedingClockRefresh(effects, encounters) {
  const active = new Set(encounters.filter(combat=>combat.active && combat.started)
    .flatMap(combat=>Array.from(combat.combatants,member=>member.actor?.uuid)));
  return [...new Set(effects.filter(effect=>effect.actor && !active.has(effect.actor.uuid) &&
    effect.remainingDuration?.expired && effect.system?.expired !== true).map(effect=>effect.actor))];
}
