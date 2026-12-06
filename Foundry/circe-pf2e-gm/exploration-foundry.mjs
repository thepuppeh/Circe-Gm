// SPDX-License-Identifier: AGPL-3.0-only
// Foundry supplies statistics, equipment, spell data and all native rolls.
import {prepareEncounter, viewedEncounter} from "./combat.mjs";
import {landSpeed} from "./combat-actions.mjs";

const moduleId="circe-pf2e-gm";
const items=actor=>actor?.items?.contents??[];
const nativeParty=()=>Array.from(game.actors?.party?.members??[]);
const actorById=id=>game.actors?.get(id);
const readyShield=actor=>actor?.heldShield && !actor.heldShield.isBroken && !actor.heldShield.isDestroyed;
const checkOf=stat=>typeof stat?.roll==="function" ? stat : stat?.check;

export function availableExplorationSpells(actor) {
  return items(actor).filter(item=>item.type==="spell" && item.isCantrip && /^(?:1|2)$/.test(String(item.system?.time?.value??"")) &&
    item.spellcasting && !item.isFocusSpell);
}

export function foundryExplorationParty(exploration) {
  const members=nativeParty();
  if (members.length) return members.filter(actor=>actor.type==="character");
  const enrolled=Object.keys(exploration?.actors??{}).map(actorById).filter(actor=>actor?.type==="character");
  if (enrolled.length) return enrolled;
  return Array.from(game.actors??[]).filter(actor=>actor.type==="character" && actor.hasPlayerOwner);
}

export function readExplorationMembers(exploration) {
  if (!Object.keys(exploration?.actors??{}).length) return [];
  return foundryExplorationParty(exploration).map(actor=>({id:actor.id,
    speed:landSpeed(actor),
    constitution:actor.system?.abilities?.con?.mod}));
}

export function readEncounterActors(cards) {
  return Object.fromEntries([...new Set(cards.flatMap(card=>card.actorIds))].flatMap(id=>{
    const actor=actorById(id);
    return actor?.type==="npc"&&!actor.isLoot&&!actor.isMerchant ? [[id,{id,name:actor.name,level:actor.level}]] : [];
  }));
}

export function validateActivity(actor,input,exploration) {
  if (actor?.type!=="character") throw Error("Select a native PF2e player character.");
  const stat=slug=>actor.getStatistic?.(slug);
  const supported=availableExplorationSpells(actor);
  if (input.kind==="defend" && !readyShield(actor)) throw Error("Defend requires a held, usable shield.");
  if (input.kind==="detect-magic" && !supported.some(spell=>spell.slug==="detect-magic"))
    throw Error("This character has no available Detect Magic cantrip.");
  if (input.kind==="repeat-spell" && !supported.some(spell=>spell.id===input.spell))
    throw Error("Choose an available cantrip with a one- or two-action cast. Resolve other repeated spells with the GM.");
  if (input.kind==="avoid-notice" && !checkOf(stat("stealth"))?.roll)
    throw Error("This character has no native Stealth statistic.");
  if (input.kind==="investigate" && (!input.skill || input.skill==="perception" || !checkOf(stat(input.skill))?.roll))
    throw Error("Choose the native knowledge skill the GM approved for this investigation.");
  if (input.kind==="follow-expert") {
    const guide=actorById(input.expert),lead=exploration.actors[input.expert];
    const matching=lead?.kind==="avoid-notice" && input.skill==="stealth" ||
      lead?.kind==="investigate" && lead.skill===input.skill;
    const rank=guide?.getStatistic?.(input.skill)?.rank;
    if (guide?.type!=="character" || guide.id===actor.id || !matching ||
        !Number.isInteger(rank) || rank<2 || !checkOf(stat(input.skill))?.roll)
      throw Error("Choose a willing party member currently using that skill with expert proficiency or higher.");
  }
}

function modifier(label,value,type) {
  const Constructor=game.pf2e?.Modifier;
  if (typeof Constructor!=="function") throw Error("This PF2e version does not expose native check modifiers.");
  return new Constructor({label,modifier:value,type});
}

function followModifiers(actor,slug,activity,exploration) {
  if (activity?.kind!=="follow-expert" || activity.skill!==slug) return [];
  validateActivity(actor,activity,exploration);
  const stat=actor.getStatistic(slug);
  const rank=actorById(activity.expert).getStatistic(slug).rank;
  const bonus=[modifier("Follow the Expert",rank,"circumstance")];
  if (stat.rank===0) bonus.push(modifier("Follow the Expert",actor.level,"proficiency"));
  return bonus;
}

function adequateSense(actor,sense) {
  if (sense==="none") return true;
  const senses=actor.system?.perception?.senses??[];
  return Array.from(senses).some(value=>[sense,...(sense==="darkvision"?["greater-darkvision"]:[])].includes(value.type));
}

export function validateDiscoveryCheck(actor,find,exploration) {
  const activity=exploration.actors[actor.id];
  if (!activity || activity.kind!==find.activity && !(activity.kind==="follow-expert"&&find.activity==="investigate"))
    throw Error("Select the applicable exploration activity before attempting this discovery.");
  validateActivity(actor,activity,exploration);
  if (!adequateSense(actor,find.sense)) throw Error("The character lacks the sense needed for this discovery.");
  if (find.activity==="investigate" && find.skill && activity.skill!==find.skill)
    throw Error("The selected skill does not match this clue.");
  return activity;
}

export async function rollDiscovery(actor,find,exploration) {
  const activity=validateDiscoveryCheck(actor,find,exploration);
  if (find.activity==="detect-magic")
    throw Error("Confirm the aura and cast in Foundry before recording magical detection.");
  const slug=find.activity==="search" ? "perception" : activity.skill;
  const check=checkOf(actor.getStatistic?.(slug));
  if (typeof check?.roll!=="function") throw Error("Foundry cannot roll that native statistic.");
  const roll=await check.roll({dc:{value:find.dc},skipDialog:true,createMessage:false,messageMode:"blind",
    rollMode:"blindroll",extraRollOptions:["secret",find.activity==="search"?"action:seek":"action:recall-knowledge"],
    modifiers:followModifiers(actor,slug,activity,exploration)});
  const degree=roll?.degreeOfSuccess??roll?.options?.degreeOfSuccess;
  if (![0,1,2,3,"critical failure","failure","success","critical success"].includes(degree))
    throw Error("Foundry did not return a confirmed degree. Adjudicate this search manually.");
  return {success:[2,3,"success","critical success"].includes(degree),source:"native secret "+slug};
}

export async function prepareExplorationEncounter(scene,tokenIds,entry,exploration) {
  if (entry && !entry.confirmed) throw Error("Confirm the encounter before preparing combat.");
  const viewed=viewedEncounter(game,scene.id);
  if (viewed?.started) throw Error("Finish the current native encounter first.");
  const flags=viewed?.getFlag(moduleId,"explorationStart");
  if (flags && flags.id!==(entry?.id??"selected")) throw Error("Use the existing exploration encounter or close its tracker.");
  const tokens=tokenIds.map(id=>scene.tokens.get(id));
  if (entry?.actorIds?.length && entry.actorIds.some(id=>!tokens.some(token=>token?.actor?.id===id)))
    throw Error("Place and select the proposed participants on the current scene first.");
  const party=foundryExplorationParty(exploration).map(actor=>actor.id);
  const choices={};
  for (const token of tokens) {
    const actor=token?.actor, activity=exploration.actors[actor?.id];
    if (actor&&party.includes(actor.id)&&activity) choices[actor.id]={...activity};
  }
  const combat=await prepareEncounter({game,scene,tokenIds,CombatDocument:CONFIG.Combat.documentClass});
  if (!flags) await combat.setFlag(moduleId,"explorationStart",{id:entry?.id??"selected",party,choices});
  return combat;
}

export async function beginExplorationCombat(combat) {
  if (!game.user?.isActiveGM || !combat?.getFlag(moduleId,"explorationStart") ||
      game.combats.get(combat.id)!==combat || game.scenes.viewed?.id!==(combat.scene?.id??combat.scene) ||
      combat.started || combat.combatants.some(row=>!row.defeated && !Number.isFinite(row.initiative)))
    throw Error("Review the current native encounter and roll initiative before starting.");
  if (!combat.active) await combat.activate();
  if (!combat.active || game.combat?.id!==combat.id)
    throw Error("Foundry did not activate this tracker. Select it before starting combat.");
  await combat.startCombat();
  if (!combat.started) throw Error("Confirm the start in the native combat tracker.");
}

export function nativeExplorationXP(level,size,opponents) {
  const rules=game.pf2e;
  return rules?.gm?.calculateXP?.(level,size,opponents,[],{pwol:Boolean(rules.settings?.variants?.pwol?.enabled)})?.totalXP;
}

export async function rollExplorationInitiative(combat,member,profile) {
  if (combat.started || !combat.combatants.has(member.id) || member.initiative!=null)
    throw Error("The native initiative roll is no longer available.");
  const actor=member.actor, choice=profile.choices[actor?.id];
  const partyMember=profile.party.includes(actor?.id);
  const scouting=combat.combatants.some(row=>profile.choices[row.actor?.id]?.kind==="scout"&&!row.defeated);
  const modifiers=partyMember&&scouting ? [modifier("Scout",1,"circumstance")] : [];
  const previous=actor?.initiative;
  if (!previous?.roll || typeof combat.setInitiative!=="function") throw Error("Native PF2e initiative is unavailable.");
  const synthetic={actors:profile.choices};
  const alternative=choice?.kind==="avoid-notice" || choice?.kind==="follow-expert" && choice.skill==="stealth";
  if (alternative) {
    validateActivity(actor,choice,synthetic);
    modifiers.push(...followModifiers(actor,"stealth",choice,synthetic));
  }
  if (choice?.kind==="defend") {
    if (!readyShield(actor)) throw Error("The defender no longer has a usable shield. Review the opening in Foundry.");
    const existing=actor.itemTypes?.effect?.find(item=>item.slug==="raise-a-shield");
    if (!existing) {
      const raise=game.pf2e?.actions?.raiseAShield;
      if (typeof raise!=="function") throw Error("The native Raise a Shield action is unavailable.");
      await raise({actors:[actor]});
      if (!actor.itemTypes?.effect?.some(item=>item.slug==="raise-a-shield"))
        throw Error("Foundry did not confirm the raised shield. Review it before rolling initiative.");
    }
  }
  const chosen=alternative ? new previous.constructor(actor,{statistic:"stealth",tiebreakPriority:previous.tiebreakPriority}) : previous;
  const result=await chosen.roll({combatant:member,updateTracker:false,skipDialog:true,modifiers});
  const total=result?.roll?.total;
  if (!Number.isFinite(total)) throw Error("Foundry did not confirm initiative. Check the native tracker before retrying.");
  await combat.setInitiative(member.id,total,alternative?"stealth":actor.system?.initiative?.statistic);
  return {total,statistic:alternative?"stealth":actor.system?.initiative?.statistic??"perception"};
}
