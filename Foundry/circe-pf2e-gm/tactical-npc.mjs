// SPDX-License-Identifier: AGPL-3.0-only

// Preferences order actions that the host has already derived from live mechanics.
export const tacticalModes = ["manual", "confirm", "automatic"];
export const tacticalProfiles = ["native", "instinctive", "hunter", "trained", "cautious", "bold"];

export function mayAutomate(combatant, enrolled, playerActorId, users, ownerLevel = 3) {
  const {actor, hidden} = combatant ?? {};
  if (!enrolled || actor?.type !== "npc" || actor.id === playerActorId || combatant.actorId === playerActorId ||
      combatant.token?.hidden || hidden || actor.isDead || actor.isMerchant || actor.isLoot || combatant.isDefeated) return false;
  return !users.some(user => !user.isGM && (user.character?.id === actor.id ||
    (actor.ownership?.[user.id] ?? actor.ownership?.default ?? 0) >= ownerLevel));
}

// A fight with no manual participant can complete the round, then waits for
// the GM. Native turn advancement can skip defeated combatants.
export function canAdvanceAutomatically(order, currentId, isManaged) {
  const available = member => member.actor && !member.isDefeated && !member.actor.isDead;
  const index = order.findIndex(member => member.id === currentId);
  return index >= 0 && (order.some(member => available(member) && !isManaged(member)) ||
    order.slice(index + 1).some(available));
}

export function behavior(profile, intelligence) {
  if (profile !== "native" && tacticalProfiles.includes(profile)) return profile;
  if (Number.isFinite(intelligence) && intelligence <= -4) return "instinctive";
  if (Number.isFinite(intelligence) && intelligence >= 2) return "trained";
  return "balanced";
}

export function moraleState(profile, {hp, frightened, casualties, wounded, allies, foes, leader, fearless}) {
  if (fearless) return {resolve:1, retreat:false};
  const resolve = Math.max(0,Math.min(1,
    .40 + (profile?.morale ?? 2) * .10 + leader * .07 -
    casualties * (.14 + (profile?.coordination ?? 2) * .035) -
    wounded * .08 - Math.max(0,foes-allies-1) * .07 -
    (1-hp) * (.13 + (profile?.self_preservation ?? 2) * .055) -
    Math.min(3,frightened) * .11));
  const tolerance = {rare:.14,when_pressured:.36,early:.53}[profile?.retreat] ?? .33;
  return {resolve,retreat:resolve < tolerance};
}

function spellScore(option,{profile,hp,lore,retreat}) {
  if (option.kind==="sustain") return (retreat ? 18 : 46) + Math.min(option.affected,3)*5;
  const {purpose,manual,distance=0,affected=1,injury=0,rank=1,atWill=false,scarce=false,threatened=false}=option;
  const careful=profile==="trained" || profile==="cautious";
  const economy=atWill ? 4 : -rank*(careful ? 4 : 2) - (scarce ? 6 : 0);
  const coordination=(lore?.coordination ?? (profile==="trained" ? 3 : 2));
  if (manual) {
    if (retreat && purpose!=="heal") return 0;
    return purpose==="heal" ? 20+injury*30 : (purpose==="offense" ? 20 : 15) + Math.min(affected,3)*2;
  }
  if (purpose==="heal") return 27+injury*32+coordination*3+economy+
    (option.self ? (1-hp)*14 : 0)+(retreat && option.self ? 8 : 0)-(threatened ? 8 : 0);
  if (retreat) return 8;
  return 42+Math.min(affected-1,4)*(8+coordination)+economy-Math.max(0,option.attacks ?? 0)*6+
    (lore?.aggression ?? 2)*2-(threatened && profile!=="bold" ? 12 : 0)-
    (lore?.target==="nearest" || profile==="instinctive" ? distance*.15 : 0);
}

export function rankOptions(options, profile, {hp, frightened, actions, lore, morale, fearless}) {
  const cautious = profile !== "bold" && profile !== "instinctive";
  const retreat = !fearless && (morale?.retreat || (cautious &&
    (hp <= (profile === "cautious" ? .55 : .25) || frightened >= 2)));
  const scored = [];
  for (const option of options) {
    const {kind, progress = 0, safety = 0, distance = 0, modifier = 0, allyPressure = 0, entersReach, ranged,
      afterDistance = 0, exposed = false, threatened = false, cost = 1} = option;
    let score;
    if (kind === "strike") {
      score = 45 + modifier - (ranged && threatened ? (profile === "bold" ? 5 : 16) : 0);
      if (profile === "trained") score += Math.min(allyPressure, 3) * 4;
      if (!retreat && option.threatensAlly && (profile === "trained" || lore?.coordination >= 3)) score += 12;
      if (profile === "hunter") {
        score += (option.vulnerable ? 8 : 0) - distance * .25 - Math.min(allyPressure, 3) * 3;
      }
      if (profile === "instinctive") score -= distance * .4;
      if (lore) {
        score += (lore.aggression-2) * 2;
        if (lore.distance === "far" && ranged) score += 4;
        if (lore.distance === "close" && !ranged) score += 4;
        if (lore.target === "nearest") score -= distance * .2;
        if (lore.target === "vulnerable" && option.vulnerable) score += 8;
        if (lore.target === "isolated") score -= Math.min(allyPressure,3) * 4;
        if (lore.target === "shared") score += Math.min(allyPressure,3) * (1+lore.coordination);
      }
      if (retreat) score -= 38;
    } else if (kind === "reload") {
      score = actions > cost ? 39 : 15;
      if (retreat || (threatened && profile !== "bold")) score -= 20;
    } else if (kind==="spell" || kind==="sustain" || (kind==="adjudicate" && option.purpose)) {
      score=spellScore(option,{profile,hp,lore,retreat});
    } else if (kind === "stride" || kind === "step") {
      if (retreat && safety >= 5) score = 65 + Math.min(safety, 25) - (exposed ? 15 : 0);
      else if (option.keepDistance && safety > 0) score = 39 + Math.min(safety, 10) - (kind === "stride" && threatened ? 13 : 0);
      else if (!retreat && progress > 0 && (!option.holdRange || ["instinctive","bold"].includes(profile))) {
        score = 15 + Math.min(progress, 25) +
          (entersReach && actions > 1 ? 12 : 0) - (afterDistance <= 0 ? 10 : 0);
      } else continue;
      if (option.opensSpell && !retreat) score+=12;
      if (kind === "step" && threatened) score += 9;
      score -= option.travelCost * .2;
    } else continue;
    if (score > 0) scored.push({...option, score,
      ...(retreat && ["stride","step"].includes(kind) && safety >= 5 ? {withdrawing:true} : {})});
  }
  return scored.sort((a, b) => b.score - a.score || a.id.localeCompare(b.id));
}
