// SPDX-License-Identifier: AGPL-3.0-only
export const resolutionFlag = "encounterResolution";
export const outcomes = Object.freeze({
  victory:"Victory", defeat:"Defeat", "enemy-retreat":"Enemy escape", "player-retreat":"Party escape",
  surrender:"Surrender accepted", ceasefire:"Negotiated ceasefire", capture:"Capture",
  interrupted:"Interrupted encounter", abandoned:"Abandoned encounter",
});
const discharged = new Set(["escaped","surrendered","captured"]);

export function combatantHealth(member) {
  const actor = member?.actor;
  if (!actor) return {state:"unknown",hp:null,maxHp:null,conditions:[]};
  const hp = actor.system?.attributes?.hp;
  const conditions = Array.from(actor.conditions?.active ?? actor.itemTypes?.condition ?? [])
    .filter(condition => condition.active !== false).map(condition => condition.slug).filter(Boolean);
  const has = slug => conditions.includes(slug) || actor.hasCondition?.(slug) || actor.statuses?.has?.(slug);
  // PF2e's native defeated marker is independent of death and of zero HP.
  const state = (actor.statuses ? has("dead") : actor.isDead) ? "dead" : has("dying") ? "dying" :
    has("unconscious") ? "unconscious" : member.isDefeated ? "defeated" :
    hp?.value === 0 ? "down" : "active";
  return {state,hp:Number.isFinite(hp?.value) ? hp.value : null,maxHp:Number.isFinite(hp?.max) ? hp.max : null,
    conditions:[...new Set(conditions)].sort().slice(0,20)};
}

export function resolutionState(combat) {
  if (!combat) return {};
  try {return JSON.parse(combat.getFlag("circe-pf2e-gm",resolutionFlag) ?? "{}") ?? {};}
  catch {return {};}
}

export function resolutionBlocksActions(state) {
  return Boolean(state.offer || state.final || (state.pending && state.intervention?.current?.status !== "manual"));
}

export function cannotFight(member, state = {}) {
  return discharged.has(state.dispositions?.[member?.id]) || !["active","unknown"].includes(combatantHealth(member).state);
}

export function encounterParticipants(combat, state, ledger) {
  return Array.from(combat.combatants).filter(member => member.actor).map(member => {
    const actor = member.actor;
    const flags = actor.flags?.["circe-pf2e-gm"];
    const actions = (ledger?.encounterActions ?? []).filter(action=>action.actor===member.id)
      .map(action=>action.kind).slice(-12);
    return {id:member.id, actor:actor.uuid, token:member.token?.uuid ?? "", name:member.name ?? actor.name,
      side:actor.alliance ?? "neutral", level:Number.isInteger(actor.level) ? actor.level : null,
      npc:Number.isInteger(flags?.npcIdentity?.npc) ? flags.npcIdentity.npc : null,
      pc:actor.type === "character" && actor.alliance === "party" && !actor.traits?.has("minion"),
      hidden:Boolean(member.hidden || member.token?.hidden), ...combatantHealth(member),
      disposition:state.dispositions?.[member.id] ?? "", actions};
  });
}

export function outcomeIssue(kind, participants, terms) {
  if (!Object.hasOwn(outcomes,kind)) return "Choose an encounter outcome.";
  const party = participants.filter(p => p.side === "party");
  const enemies = participants.filter(p => p.side === "opposition");
  const overcome = p => discharged.has(p.disposition) || !["active","unknown"].includes(p.state);
  if (kind === "victory" && (!enemies.length || !enemies.every(overcome))) return "Some opponents can still fight. Record their outcome or choose another conclusion.";
  if (kind === "defeat" && (!party.length || !party.every(overcome))) return "Foundry still shows party members able to fight.";
  if (kind === "enemy-retreat" && !enemies.some(p => p.disposition === "escaped")) return "Confirm which opponents actually escaped.";
  if (kind === "player-retreat" && (!party.length || !party.every(p => p.disposition === "escaped")))
    return "Confirm that each party participant escaped or resolve the remaining participants separately.";
  if (kind === "surrender" && !participants.some(p => p.disposition === "surrendered")) return "Record an accepted surrender first.";
  if (kind === "capture" && !participants.some(p => p.disposition === "captured")) return "Confirm who was captured.";
  if (kind === "ceasefire" && !terms.trim()) return "Record the agreed terms before concluding a ceasefire.";
  return "";
}

export function encounterXP(participants, kind, rules, confirmObjective) {
  if (!confirmObjective || !["victory","enemy-retreat","surrender","ceasefire","capture"].includes(kind)) return 0;
  const party = [...new Map(participants.filter(p => p.pc).map(p => [p.actor,p])).values()];
  const opposition = participants.filter(p => p.side === "opposition" && p.overcome);
  if (!party.length || !opposition.length || [...party,...opposition].some(p => !Number.isInteger(p.level)) ||
      typeof rules?.gm?.calculateXP !== "function") return null;
  const average = Math.round(party.reduce((score,p) => score + p.level,0) / party.length);
  const measure = rules.gm.calculateXP(average,party.length,opposition.map(p => p.level),[],{pwol:Boolean(rules.settings?.variants?.pwol?.enabled)});
  return Number.isSafeInteger(measure?.xpPerPlayer) && measure.xpPerPlayer >= 0 ? measure.xpPerPlayer : null;
}

export function escrowXP(actor, key, amount) {
  const scope = "circe-pf2e-gm";
  const xp = actor?.system?.details?.xp;
  const recorded = actor?.getFlag(scope,"encounterXP")?.[key];
  if (recorded !== undefined) {
    if (recorded !== amount) throw Error("The Foundry XP receipt differs from the saved encounter award.");
    return null;
  }
  if (actor?.type !== "character" || !actor.isOwner || !Number.isSafeInteger(xp?.value) || xp.value < 0 ||
      !Number.isSafeInteger(amount) || amount <= 0 || !Number.isSafeInteger(xp.value+amount)) {
    throw Error("Foundry could not verify the recipient's XP.");
  }
  return {"system.details.xp.value":xp.value+amount,["flags."+scope+".encounterXP."+key]:amount};
}

const awardingXP = new Map();

export async function settleEncounterXP(actor, key, amount) {
  const prior=awardingXP.get(actor?.uuid);
  const issue=async()=>{
    if (!game.user.isActiveGM) throw Error("Only the active GM can award XP.");
    const update=escrowXP(actor,key,amount);
    if (update) await actor.update(update);
    if (actor.getFlag("circe-pf2e-gm","encounterXP")?.[key]!==amount)
      throw Error("Foundry did not verify the XP receipt.");
  };
  if (!actor?.uuid) return issue();
  const next=prior ? prior.then(issue) : Promise.resolve().then(issue);
  awardingXP.set(actor.uuid,next);
  try {await next;}
  finally {if (awardingXP.get(actor.uuid)===next) awardingXP.delete(actor.uuid);}
}

export function canLootParticipant(participant, member, surrenderedLoot) {
  if (participant?.hidden || participant?.side !== "opposition" || !member?.actor || participant.actor !== member.actor.uuid) return false;
  const state = combatantHealth(member).state;
  return ["dead","defeated","down","unconscious","dying"].includes(state) ||
    (surrenderedLoot && ["surrendered","captured"].includes(participant.disposition));
}
