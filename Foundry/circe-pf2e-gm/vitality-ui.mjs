// SPDX-License-Identifier: AGPL-3.0-only
import {activeCondition} from "./conditions.mjs";
import {ACTION_FLAG} from "./combat-actions.mjs";
import {renderIntervention} from "./gm-intervention.mjs";
import {acknowledgeHealingConsumable} from "./medicine.mjs";
import {
  confirmStabilization, decideVitalityIntervention, interruptedVitality, knockoutMode, nativeDamage, persistentKey,
  reconcileConsciousness, recoverInterruptedVitality, resolveHeroicRecovery, resolvePersistentDamage,
  rollDyingRecovery, vitality, vitalityBusy, vitalityState, vitalityTurn,
} from "./vitality.mjs";

const MODULE="circe-pf2e-gm";
const responses="vitalityResponse";
const previousHP=new WeakMap();
const processing=new Set();

Hooks.once("init",()=>{
  game.settings.register(MODULE,"npcKnockout",{
    name:"Circe NPC treatment at zero HP",hint:"Individual combatants can override this in the Circe Combat Actions panel.",
    scope:"world",config:true,type:String,default:"knockout",
    choices:{knockout:"Knock unconscious",dying:"Use PC Dying rules",manual:"Ask the GM"},
  });
  game.settings.register(MODULE,"persistentDamage",{
    name:"Resolve native persistent damage in Circe encounters",
    hint:"Apply PF2e end-of-turn persistent damage rolls and their native recovery checks automatically.",
    scope:"world",config:true,type:Boolean,default:true,
  });
});

function mode(actor) {
  return knockoutMode(actor,game.settings.get(MODULE,"npcKnockout"));
}

export function applyStrikeVitality(combat,attacker,strike,attack,actor,params) {
  const member=Array.from(combat.combatants).find(candidate=>candidate.token?.uuid===strike.target.uuid);
  const traits=new Set(strike.item.system?.traits?.value ?? []);
  const options=attack.message.flags.pf2e.context.options ?? [];
  const nonlethal=["nonlethal","item:trait:nonlethal","action:trait:nonlethal"]
    .some(option=>options.includes(option)) || traits.has("nonlethal");
  const special=options.some(option=>/(?:^|:)death$/.test(option)) || traits.has("death");
  return nativeDamage(actor,params,{key:`strike:${attack.message.id}`,combat,member,source:combat.combatant ?? attacker,
    sourceId:attack.message.id,critical:attack.degree===3,nonlethal,mode:mode(actor),wasDefeated:member?.isDefeated,
    special:special ? "Check the Death trait using the native damage result." : ""});
}

function button(parent,label,fn,disabled=false) {
  const element=document.createElement("button");
  element.type="button";
  element.textContent=label;
  element.disabled=disabled;
  element.onclick=async()=>{
    element.disabled=true;
    try {await fn();}
    catch(error) {ui.notifications.warn(error.message);}
    finally {element.disabled=disabled;}
  };
  parent.append(element);
}

function line(parent,content) {
  const element=document.createElement("p");
  element.textContent=content;
  parent.append(element);
}

function decision(combat,member,kind,expected) {
  if (kind==="roll") return rollDyingRecovery(combat,member,expected);
  return resolveHeroicRecovery(combat,member,kind==="hero",expected);
}

async function submit(combat,member,kind,expected) {
  if (game.user.isActiveGM) return decision(combat,member,kind,expected);
  if (!member.actor?.testUserPermission(game.user,"OWNER") || !game.users.activeGM)
    throw Error("A connected active GM and permission to control this actor are required.");
  await game.user.setFlag(MODULE,responses,{combat:combat.id,member:member.id,kind,expected,id:foundry.utils.randomID()});
}

Hooks.on("updateUser",async (user,changes,_options,userId)=>{
  const request=foundry.utils.getProperty(changes,`flags.${MODULE}.${responses}`);
  if (!game.user.isActiveGM || !request || user.id!==userId || !["roll","hero","accept"].includes(request.kind)) return;
  const combat=game.combats.get(request.combat);
  const member=combat?.combatants.get(request.member);
  if (!combat?.active || !member?.actor?.testUserPermission(user,"OWNER")) return;
  try {await decision(combat,member,request.kind,request.expected);}
  catch(error) {ui.notifications.warn(error.message);}
});

export function vitalityBlocked(member,combat) {
  if (!member?.actor) return false;
  try {
    const state=vitalityState(member.actor);
    const turn=vitalityTurn(combat,member);
    const needsRoll=turn && vitality(member.actor).dying && !state.receipts[`recovery:${turn}`];
    return processing.has(member.actor.uuid) || vitalityBusy(member.actor) || Boolean(state.offer || needsRoll || interruptedVitality(state) ||
      state.intervention?.current?.status==="waiting");
  } catch {return true;}
}

export function encounterVitalityBlocked(combat) {
  return Array.from(combat.combatants).some(member=>vitalityBlocked(member,combat));
}

export function renderVitality(parent,combat,member) {
  const actor=member?.actor;
  if (!actor) return;
  const hp=vitality(actor);
  if (!Number.isFinite(hp.hp)) return;
  const state=vitalityState(actor);
  const clauses=[`HP ${hp.hp} / ${hp.maxHP}`,hp.temp && `Temp HP ${hp.temp}`,
    hp.dead ? "Dead" : hp.dying ? `Dying ${hp.dying} (death at ${hp.limit})` : hp.unconscious ? "Unconscious" : "",
    hp.wounded && `Wounded ${hp.wounded}`,hp.doomed && `Doomed ${hp.doomed}`,
    hp.hero && `Hero Points ${hp.hero}`];
  const persistent=Array.from(actor.conditions?.active ?? []).filter(item=>item.system?.persistent);
  for (const item of persistent) {
    const {formula,damageType,dc}=item.system.persistent;
    clauses.push(`Persistent ${formula} ${damageType} (DC ${dc})`);
  }
  line(parent,clauses.filter(Boolean).join(" · "));
  const writer=game.user.isActiveGM;
  const waiting=vitalityBusy(actor);
  if (writer && state.intervention?.current)
    renderIntervention(parent,state.intervention.current,async (kind,id)=>{
      if (kind==="intervention-resume" && state.intervention.current.id===id)
        await acknowledgeHealingConsumable(actor,state.intervention.current);
      await decideVitalityIntervention(actor,kind,id);
    },{waiting});
  if (waiting || state.intervention?.current || interruptedVitality(state) || hp.dead) return;
  const turn=vitalityTurn(combat,member);
  if (state.offer) {
    line(parent,`Dying would increase to ${state.offer.dying}. Choose whether to use Heroic Recovery.`);
    button(parent,"Keep the result",()=>submit(combat,member,"accept",state.offer.key));
  } else if (turn && hp.dying && !state.receipts[`recovery:${turn}`]) {
    button(parent,"Roll Recovery",()=>submit(combat,member,"roll",turn));
  }
  if (hp.hero && (state.offer || turn && hp.dying && !state.receipts[`recovery:${turn}`]))
    button(parent,`Heroic Recovery · Spend ${hp.hero}`,async()=>{
      if (await foundry.applications.api.DialogV2.confirm({window:{title:"Heroic Recovery"},
        content:"Spend all your current Hero Points to stabilize at 0 HP?",rejectClose:false}))
        await submit(combat,member,"hero",state.offer?.key ?? turn);
    });
  if (writer && hp.dying && !state.offer) {
    const condition=activeCondition(actor,"dying");
    button(parent,"Record stabilization",async()=>{
      if (await foundry.applications.api.DialogV2.confirm({window:{title:"Record stabilization"},
        content:"Confirm that a verified effect already stabilized this combatant.",rejectClose:false}))
        await confirmStabilization(member,`${condition.id}:${condition._stats?.modifiedTime}`);
    });
  }
  if (writer && actor.type==="npc") {
    const field=document.createElement("select");
    field.setAttribute("aria-label","NPC zero HP policy");
    for (const [value,label] of [["","Use world zero HP policy"],["knockout","Knock out at zero HP"],
      ["dying","Use PC Dying rules"],["manual","Review zero HP manually"]]) field.add(new Option(label,value));
    field.value=actor.getFlag(MODULE,"knockoutPolicy") ?? "";
    field.onchange=()=>actor.setFlag(MODULE,"knockoutPolicy",field.value);
    parent.append(field);
  }
}

Hooks.on("preUpdateActor",(actor,_changes,options,user)=>{
  if (game.user.isActiveGM && user===game.user.id && !options.damageUndo) previousHP.set(actor,vitality(actor).hp);
});
Hooks.on("updateActor",(actor,_changes,options,user)=>{
  if (!game.user.isActiveGM || user!==game.user.id || options.damageUndo) return;
  const before=previousHP.get(actor);
  previousHP.delete(actor);
  if (vitalityBusy(actor)) return;
  const updated=actor._stats?.modifiedTime ?? foundry.utils.randomID();
  reconcileConsciousness(actor,before,updated)?.catch(error=>ui.notifications.warn(error.message));
});

// The native condition creates these cards as part of PF2e's end-turn hook.
// Claim them before rendering, when PF2e would otherwise offer a second Apply.
Hooks.on("preCreateChatMessage",(message,_data,_options,user)=>{
  if (!game.user.isActiveGM || user!==game.user.id || !game.settings.get(MODULE,"persistentDamage")) return;
  const origin=message.flags.pf2e?.origin?.uuid;
  if (!origin || !Number.isFinite(message.rolls[0]?.total)) return;
  for (const combat of game.combats) {
    if (!combat.active || !combat.started || !combat.getFlag(MODULE,ACTION_FLAG)) continue;
    const member=Array.from(combat.combatants).find(entry=>entry.token?.id===message.speaker.token &&
      entry.token?.parent?.id===message.speaker.scene);
    const round=member?.getFlag("pf2e","roundOfLastTurn");
    const condition=member && Array.from(member.actor?.conditions?.active ?? []).find(item=>item.uuid===origin && item.system?.persistent);
    if (!condition || !Number.isInteger(round)) continue;
    message.updateSource({[`flags.${MODULE}.persistentKey`]:persistentKey(combat,member,round,condition)});
    break;
  }
});

async function pendingPersistent(combat,member) {
  const actor=member.actor;
  if (!actor || processing.has(actor.uuid) || vitalityBusy(actor) || vitality(actor).dead) return;
  const round=member.getFlag("pf2e","roundOfLastTurnEnd");
  if (!Number.isInteger(round)) return;
  processing.add(actor.uuid);
  try {
    for (const condition of Array.from(actor.conditions?.active ?? []).filter(item=>item.system?.persistent)) {
      const state=vitalityState(actor);
      if (state.offer || state.intervention?.current || interruptedVitality(state)) break;
      const key=persistentKey(combat,member,round,condition);
      if (["complete","retired"].includes(state.receipts[`check:${key}`]?.status) || state.receipts[key]?.status==="retired") continue;
      const card=game.messages.find(message=>message.getFlag(MODULE,"persistentKey")===key);
      if (card) await resolvePersistentDamage(combat,member,condition,card,round,mode(actor));
    }
  } catch(error) {ui.notifications.warn(error.message);}
  finally {
    processing.delete(actor.uuid);
    Hooks.callAll("circe.vitalitySettled",actor);
  }
}

Hooks.on("pf2e.endTurn",(member,combat)=>{
  if (game.user.isActiveGM) void pendingPersistent(combat,member);
});
Hooks.on("updateActor",(actor,changes)=>{
  if (!game.user.isActiveGM || foundry.utils.getProperty(changes,`flags.${MODULE}.vitality`)===undefined) return;
  for (const combat of game.combats) if (combat.active && combat.started)
    for (const member of combat.combatants) if (member.actor?.uuid===actor.uuid)
      setTimeout(()=>pendingPersistent(combat,member),0);
});
Hooks.once("ready",()=>{
  if (!game.user.isActiveGM) return;
  for (const combat of game.combats) if (combat.active && combat.started)
    for (const member of combat.combatants) if (member.actor)
      void recoverInterruptedVitality(member.actor).then(()=>pendingPersistent(combat,member))
        .catch(error=>ui.notifications.warn(error.message));
});

Hooks.on("renderChatMessageHTML",(message,html)=>{
  const claimed=message.getFlag(MODULE,"persistentKey");
  const managed=message.flags.pf2e?.context?.options?.some(option=>option.startsWith("circe:vitality:"));
  if (!claimed && !managed) return;
  html.querySelectorAll(".damage-application, [data-action='revertDamage'], [data-action='recoverPersistentDamage']")
    .forEach(element=>element.remove());
});
