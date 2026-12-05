// SPDX-License-Identifier: AGPL-3.0-only
import {activeCondition, conditionDocuments, conditionValue} from "./conditions.mjs";
import {changeIntervention} from "./gm-intervention.mjs";
import {nativeRollEvent} from "./combat-strikes.mjs";

const MODULE = "circe-pf2e-gm";
const FLAG = "vitality";
const locks = new Map();
const dieChanges = [2, 1, -1, -2];

export function vitality(actor) {
  const attributes = actor.system?.attributes;
  const value = slug => Number(conditionValue(activeCondition(actor,slug)) ?? 0);
  const doomed=value("doomed");
  // CharacterPF2e prepares the Doomed-adjusted limit. NPCPF2e exposes the base limit.
  const limit=attributes?.dying?.max;
  return {
    hp: attributes?.hp?.value, maxHP:attributes?.hp?.max, temp:attributes?.hp?.temp ?? 0,
    dying:value("dying"), wounded:value("wounded"), doomed,
    limit:actor.type==="npc" && Number.isInteger(limit) ? limit-doomed : limit,
    recoveryBase:attributes?.dying?.recoveryDC,
    dead:actor.statuses?.has("dead") === true,
    unconscious:Boolean(activeCondition(actor,"unconscious")),
    hero:actor.system?.resources?.heroPoints?.value ?? 0,
  };
}

export function damageConsequence(before, after, hit) {
  if (before.dead || !Number.isFinite(before.hp) || !Number.isFinite(after.hp) ||
      after.hp !== 0 || !(hit.amount > 0) || (before.hp === 0 && hit.amount <= before.temp)) return null;
  if (hit.adjudicate) return {review:hit.adjudicate};
  if (before.dying) return {dying:before.dying + (hit.critical ? 2 : 1)};
  if (before.hp === 0) return null;
  const usesDying=!hit.nonlethal && hit.mode==="dying";
  if (hit.immuneToUnconscious || (usesDying && hit.immuneToDying))
    return {review:"Foundry reports immunity to a required knockout condition. Resolve the creature’s fate without applying those conditions."};
  if (hit.nonlethal || hit.mode === "knockout") return {unconscious:true, initiative:hit.mode !== "knockout"};
  if (hit.mode === "manual") return {review:"Decide the fate of this NPC in Foundry."};
  return {dying:(hit.critical ? 2 : 1) + before.wounded, unconscious:true, initiative:true};
}

export function recoveryConsequence(state, degree) {
  if (state.dead || !state.dying || !Number.isInteger(degree) || !(degree in dieChanges)) return null;
  return {dying:Math.max(0,state.dying + dieChanges[degree]), stabilized:state.dying + dieChanges[degree] <= 0};
}

export function knockoutMode(actor, npcDefault) {
  return actor.type === "character" ? "dying" : actor.getFlag(MODULE,"knockoutPolicy") || npcDefault;
}

export function vitalityState(actor) {
  const record=actor.getFlag(MODULE,FLAG);
  if (!record) return {receipts:{}};
  const state=JSON.parse(record);
  if (!state?.receipts || typeof state.receipts!=="object") throw Error("The Foundry vitality journal needs review.");
  return state;
}

async function save(actor,state) {
  await actor.setFlag(MODULE,FLAG,JSON.stringify(state));
}

function activeGM() {
  if (!game.user.isActiveGM) throw Error("The active GM must resolve this operation.");
}

export function vitalityBusy(actor) {
  return Boolean(actor && locks.has(actor.uuid));
}

export function vitalityOperation(actor,key,intent,run,{allowOffer=false,category="unverified",manualTicket=null}={}) {
  activeGM();
  if (locks.has(actor.uuid)) return Promise.reject(Error("Foundry is already resolving this creature's vitality."));
  const next=Promise.resolve().then(async()=>{
    const state=vitalityState(actor);
    if (state.receipts[key]?.status==="complete") return state.receipts[key].result;
    if (state.receipts[key]?.status==="retired") throw Error("This native operation was already reconciled.");
    const ticket=state.intervention?.current;
    if (ticket && !(ticket.status==="manual" && ticket.id===manualTicket) || (!allowOffer && state.offer))
      throw Error("Resolve the pending vitality decision first.");
    const receipt=state.receipts[key];
    if (receipt) {
      await flagIntervention(actor,state,key,intent,"The previous attempt has no confirmed final result. Review the actor and chat before resuming.");
      throw Error("The interrupted vitality operation requires GM review.");
    }
    state.receipts[key]={status:"issued"};
    await save(actor,state);
    try {
      const result=await run(state);
      state.receipts[key]={status:"complete",result:result ?? null};
      await save(actor,state);
      return result;
    } catch (error) {
      await flagIntervention(actor,state,key,intent,error.message,category);
      throw error;
    }
  });
  locks.set(actor.uuid,next);
  return next.finally(()=>{
    locks.delete(actor.uuid);
    Hooks.callAll("circe.vitalitySettled",actor);
  });
}

async function flagIntervention(actor,state,key,intent,reason,category="unverified") {
  state.intervention=changeIntervention(state.intervention,{kind:"intervention-open",key,intent,reason,category,
    id:foundry.utils.randomID()});
  await save(actor,state);
}

export function interruptedVitality(state) {
  return Object.entries(state.receipts).find(([,receipt])=>receipt.status==="issued")?.[0];
}

export async function recoverInterruptedVitality(actor) {
  activeGM();
  const state=vitalityState(actor);
  const key=interruptedVitality(state);
  if (key && !state.intervention?.current && !vitalityBusy(actor))
    await flagIntervention(actor,state,key,"Review the interrupted vitality operation",
      "Check native HP, conditions and chat. Take Over can preserve any write that already completed.");
}

export async function decideVitalityIntervention(actor,kind,ticket) {
  activeGM();
  if (vitalityBusy(actor)) return;
  const state=vitalityState(actor);
  const key=state.intervention?.current?.key;
  const updated=changeIntervention(state.intervention,{kind,ticket,alreadyIssued:true});
  if (updated===state.intervention) return;
  if (!updated.current && state.receipts[key]?.status==="issued") {
    state.receipts[key]={...state.receipts[key],status:"retired",observed:vitality(actor)};
    if (state.offer?.key===key || state.offer && key===`decision:${state.offer.key}`) delete state.offer;
  }
  state.intervention=updated;
  await save(actor,state);
}

async function changeCondition(actor,slug,value) {
  const item=activeCondition(actor,slug);
  if (item?.isLocked || item?.inMemoryOnly) throw Error(`${slug} has a native source that needs GM review.`);
  if (value === 0) {
    if (item) await actor.decreaseCondition(item,{forceRemove:true});
  } else if (item) {
    await game.pf2e.ConditionManager.updateConditionValue(item.id,actor,value);
  } else {
    const data=game.pf2e.ConditionManager.getCondition(slug).toObject();
    data.system.value.value=value;
    await actor.createEmbeddedDocuments("Item",[data]);
  }
  if ((conditionValue(activeCondition(actor,slug)) ?? 0)!==value)
    throw Error(`Foundry did not verify ${slug} ${value}.`);
}

async function managedUnconscious(actor,active) {
  const items=conditionDocuments(actor).filter(item=>item.slug==="unconscious" && item.getFlag?.(MODULE,"knockout"));
  if (!active && items.length) await actor.deleteEmbeddedDocuments("Item",items.map(item=>item.id));
  if (!active || items.length || activeCondition(actor,"unconscious")) return;
  const data=game.pf2e.ConditionManager.getCondition("unconscious").toObject();
  data.flags={...data.flags,[MODULE]:{knockout:true}};
  await actor.createEmbeddedDocuments("Item",[data]);
  if (!activeCondition(actor,"unconscious")) throw Error("Foundry did not verify Unconscious.");
}

async function applyDying(actor,member,change) {
  const before=vitality(actor);
  if (change.dying > 0 && (!Number.isInteger(before.limit) || before.limit < 1))
    throw Error("Foundry did not provide a valid Dying limit.");
  if (change.dying > 0 && change.dying >= before.limit) {
    await actor.toggleStatusEffect("dead",{active:true});
    if (!vitality(actor).dead) throw Error("Foundry did not verify the death status.");
    await changeCondition(actor,"dying",0);
    if (member && !member.isDefeated) await member.update({defeated:true});
    return;
  }
  if (change.dying !== undefined) {
    await changeCondition(actor,"dying",change.dying);
  }
  if (change.stabilized) {
    await managedUnconscious(actor,before.hp===0);
    if (!change.heroic) await changeCondition(actor,"wounded",before.wounded+1);
  } else if (change.unconscious) await managedUnconscious(actor,true);
}

async function moveBeforeSource(combat,member,source) {
  if (source && member && source.id===member.id) return;
  if (!combat || !member || !source || !combat.turns.includes(source))
    throw Error("Place the knocked-out creature immediately before the turn on which it fell.");
  const turns=combat.turns.filter(other=>other.id!==member.id);
  const index=turns.indexOf(source);
  if (combat.turns.indexOf(member)===combat.turns.indexOf(source)-1) return;
  const high=turns[index-1]?.initiative;
  const low=source.initiative;
  if (!Number.isFinite(low) || (index>0 && (!Number.isFinite(high) || high<=low)))
    throw Error("Tied or missing initiative needs a GM to place the knocked-out combatant.");
  const current=combat.combatant?.id;
  await combat.setInitiative(member.id,index===0 ? low+1 : (high+low)/2);
  if (combat.combatant?.id!==current || combat.turns.indexOf(member)!==combat.turns.indexOf(source)-1)
    throw Error("Verify the current combatant and the knocked-out creature’s initiative in the tracker.");
}

export function nativeDamage(actor, params, options) {
  return vitalityOperation(actor,options.key,"Apply and record native PF2e damage",
    state=>recordNativeDamage(actor,params,options,state));
}

export async function recordNativeDamage(actor,params,options,state) {
  const {key,combat,member,source,sourceId,critical=false,nonlethal=false,mode="manual",special=""}=options;
  const marker=`circe:vitality:${key}`;
  const before=vitality(actor);
  if (before.dead) throw Error("The target is already dead in Foundry.");
  const nativeUpdates=[];
  const cards=[];
  const updateHook=Hooks.on("preUpdateActor",(target,_updates,updateOptions,userId)=>{
    if (target.uuid===actor.uuid && userId===game.user.id && Number.isFinite(updateOptions.damageTaken))
      nativeUpdates.push(updateOptions.damageTaken);
  });
  const chatHook=Hooks.on("createChatMessage",message=>{
    if (message.flags.pf2e?.context?.type==="damage-taken" &&
        message.flags.pf2e.context.options?.includes(marker)) cards.push(message);
  });
  try {
    await actor.applyDamage({...params,rollOptions:new Set([...(params.rollOptions ?? []),marker])});
  } finally {
    Hooks.off("preUpdateActor",updateHook);
    Hooks.off("createChatMessage",chatHook);
  }
  const after=vitality(actor);
  if (cards.length!==1 || nativeUpdates.length>1 ||
      (!nativeUpdates.length && (before.hp!==after.hp || before.temp!==after.temp)))
    throw Error("Foundry's damage card and actor update could not be matched. Verify the native result before proceeding.");
  const amount=nativeUpdates[0] ?? 0;
  const massive=actor.type==="character" && before.maxHP>0 && amount>=2*before.maxHP;
  const hit=damageConsequence(before,after,{amount,critical,nonlethal,mode,
    immuneToUnconscious:actor.isImmuneTo?.("unconscious"),
    immuneToDying:actor.isImmuneTo?.("dying"),
    adjudicate:special || (massive ? "Check the massive damage exception against the confirmed native damage." : "")});
  const result={amount,hpLost:before.hp-after.hp,tempLost:before.temp-after.temp,source:sourceId ?? key,
    message:cards[0].id,critical,nonlethal};
  if (hit?.review) {
    await flagIntervention(actor,state,key,"Resolve the effects of the confirmed damage",hit.review,"unsupported");
    return result;
  }
  if (hit) {
    if (after.dead) {
      await actor.toggleStatusEffect("dead",{active:false});
      if (vitality(actor).dead) throw Error("Review Foundry's automatic death marker.");
    }
    if (member?.isDefeated && !options.wasDefeated) await member.update({defeated:false});
    if (hit.dying && before.dying && before.hero>0 && actor.type==="character") {
      state.offer={key,dying:hit.dying,prior:before.dying};
    } else await applyDying(actor,member,hit);
    if (hit.initiative && combat) {
      try {await moveBeforeSource(combat,member,source);}
      catch(error) {await flagIntervention(actor,state,key,"Place the knocked-out combatant",error.message,"ambiguous");}
    }
  }
  const confirmed=vitality(actor);
  return {...result,dying:confirmed.dying,unconscious:confirmed.unconscious,dead:confirmed.dead};
}

export async function applyMedicineVitality(actor,member,state,{before,stabilize=false,increase=false,treat=false,key}) {
  const after=vitality(actor);
  if (stabilize && before.dying && after.dying===before.dying)
    await applyDying(actor,member,{dying:0,stabilized:true});
  if (increase && before.dying && after.dying===before.dying) {
    if (after.hero>0 && actor.type==="character") state.offer={key,dying:after.dying+1,prior:after.dying};
    else await applyDying(actor,member,{dying:after.dying+1});
  }
  if (before.hp===0 && after.hp>0) {
    if (after.dying) await applyDying(actor,member,{dying:0,stabilized:true});
    else await managedUnconscious(actor,false);
    delete state.offer;
  }
  if (treat && vitality(actor).wounded) await changeCondition(actor,"wounded",0);
}

export function vitalityTurn(combat,member) {
  if (!combat?.started || combat.combatant?.id!==member.id) return null;
  return `${combat.uuid}:${combat.round}:${member.id}`;
}

export function rollDyingRecovery(combat,member,turn) {
  const actor=member.actor;
  if (!turn || vitalityTurn(combat,member)!==turn || !vitality(actor).dying)
    throw Error("Recovery must be rolled at the start of this Dying combatant’s own turn.");
  const key=`recovery:${turn}`;
  return vitalityOperation(actor,key,"Roll the native PF2e Dying recovery check",async state=>{
    const prior=vitality(actor);
    if (prior.dead || prior.hp!==0 || !prior.dying) throw Error("The actor is no longer eligible for recovery.");
    const event=nativeRollEvent(false);
    const {Check,CheckModifier}=game.pf2e;
    const roll=typeof actor.rollRecovery==="function" ? await actor.rollRecovery(event) :
      typeof Check?.roll==="function" && typeof CheckModifier==="function" && Number.isFinite(prior.recoveryBase) ?
        await Check.roll(new CheckModifier("dying-recovery",{modifiers:[]}),{actor,token:member.token,
          type:"flat-check",title:"Recovery check",dc:{value:prior.recoveryBase+prior.dying},skipDialog:true}) : null;
    const degree=roll?.degreeOfSuccess;
    const change=recoveryConsequence(prior,degree);
    if (!change || vitalityTurn(combat,member)!==turn || vitality(actor).dying!==prior.dying)
      throw Error("The recovery roll or its turn could not be verified.");
    if (change.dying>prior.dying && prior.hero>0 && actor.type==="character")
      state.offer={key,dying:change.dying,prior:prior.dying};
    else await applyDying(actor,member,change);
    return {degree,dying:vitality(actor).dying};
  });
}

export function resolveHeroicRecovery(combat,member,spend,expected) {
  const actor=member.actor;
  const snapshot=vitalityState(actor);
  const offer=snapshot.offer;
  const turn=vitalityTurn(combat,member);
  if (expected !== (offer?.key ?? turn) || (!offer &&
      (!turn || snapshot.receipts[`recovery:${turn}`] || !spend || !vitality(actor).dying)))
    throw Error("That Heroic Recovery opportunity is no longer current.");
  return vitalityOperation(actor,`decision:${expected}`,"Resolve the Heroic Recovery decision",async state=>{
    const current=vitality(actor);
    if (current.dead || current.hp!==0 || (offer && current.dying!==offer.prior))
      throw Error("The creature’s conditions changed while waiting for the decision.");
    if (spend) {
      if (actor.type!=="character" || current.hero<1) throw Error("The character has no Hero Points to spend.");
      await actor.update({"system.resources.heroPoints.value":0});
      if (vitality(actor).hero!==0) throw Error("Foundry did not verify Hero Point expenditure.");
      await applyDying(actor,member,{dying:0,stabilized:true,heroic:true});
    } else await applyDying(actor,member,{dying:offer.dying});
    delete state.offer;
    return {spent:spend ? current.hero : 0};
  },{allowOffer:true});
}

export function confirmStabilization(member,expected) {
  const actor=member.actor;
  return vitalityOperation(actor,`stabilize:${expected}`,"Record GM-verified stabilization",async()=>{
    const dying=activeCondition(actor,"dying");
    const state=vitality(actor);
    if (!dying || `${dying.id}:${dying._stats?.modifiedTime}`!==expected || state.dead || state.hp!==0)
      throw Error("Dying changed before stabilization could be recorded.");
    await applyDying(actor,member,{dying:0,stabilized:true});
  });
}

export function persistentKey(combat,member,round,condition) {
  return `persistent:${combat.uuid}:${round}:${member.id}:${condition.id}`;
}

export async function resolvePersistentDamage(combat,member,condition,card,round,mode) {
  const {actor,token}=member;
  const key=persistentKey(combat,member,round,condition);
  if (card.getFlag(MODULE,"persistentKey")!==key || card.speaker?.token!==token.id ||
      card.flags.pf2e?.origin?.uuid!==condition.uuid || !Number.isFinite(card.rolls[0]?.total) ||
      typeof card.rolls[0]?.instances?.[Symbol.iterator]!=="function")
    throw Error("The native persistent damage roll does not match the combatant and turn.");
  const source=member;
  const result=await nativeDamage(actor,{damage:card.rolls[0],token,
    rollOptions:new Set(actor.getSelfRollOptions?.() ?? [])},
  {key,combat,member,source,sourceId:card.id,mode,wasDefeated:member.isDefeated});
  if (vitalityState(actor).offer || vitalityState(actor).intervention?.current || vitality(actor).dead) return result;
  await vitalityOperation(actor,`check:${key}`,"Roll the native PF2e persistent damage recovery check",async()=>{
    const item=actor.items.get(condition.id);
    if (!item || item.active===false) return;
    if (typeof item.rollRecovery!=="function") throw Error("This persistent condition does not expose a native recovery check.");
    await item.rollRecovery();
    return {remaining:Boolean(actor.items.get(condition.id))};
  });
  return result;
}

export function reconcileConsciousness(actor,previous,updateId) {
  const after=vitality(actor);
  const knockedOut=conditionDocuments(actor).some(item=>item.getFlag?.(MODULE,"knockout"));
  if (!(previous===0 && after.hp>0) || after.dead || (!after.dying && !knockedOut)) return null;
  return vitalityOperation(actor,`wake:${updateId}`,"Reconcile the confirmed return to positive HP",async state=>{
    const current=vitality(actor);
    if (current.hp<=0 || current.dead) throw Error("The actor's HP changed during wake-up.");
    if (current.dying) await applyDying(actor,null,{dying:0,stabilized:true});
    else await managedUnconscious(actor,false);
    delete state.offer;
  },{allowOffer:true});
}
