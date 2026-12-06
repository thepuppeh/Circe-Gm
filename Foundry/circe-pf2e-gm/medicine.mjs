// SPDX-License-Identifier: AGPL-3.0-only
import {activeCondition} from "./conditions.mjs";
import {nativeRollEvent} from "./combat-strikes.mjs";
import {executeInventory, inventorySnapshot} from "./inventory.mjs";
import {
  applyMedicineVitality, interruptedVitality, knockoutMode, recordNativeDamage, vitality,
  vitalityBusy, vitalityOperation, vitalityState,
} from "./vitality.mjs";

const MODULE="circe-pf2e-gm";
const tiers=[null,{rank:"trained",dc:15,bonus:0},{rank:"expert",dc:20,bonus:10},
  {rank:"master",dc:30,bonus:30},{rank:"legendary",dc:40,bonus:50}];
export const medicineActions={treat:{name:"Treat Wounds",cost:0},battle:{name:"Battle Medicine",cost:1},
  stabilize:{name:"Stabilize",cost:2},bleed:{name:"Stop Bleeding",cost:2}};

const has = (actor,slug) => actor.itemTypes.feat.some(feat=>feat.slug===slug);

export function eligibleTiers(rank) {
  return tiers.slice(1,1+Math.min(4,Math.max(0,rank))).map(entry=>entry.dc);
}

export function medicineImmunity(kind,healer,{continual=false}={}) {
  if (kind==="treat") return {key:"treat",seconds:continual ? 600 : 3600};
  if (kind==="battle") return {key:`battle:${healer}`,seconds:86400};
  return null;
}

export function medicineResult(kind,degree) {
  if (!Number.isInteger(degree) || degree<0 || degree>3) return null;
  if (kind==="stabilize") return {stabilize:degree>=2,increase:degree===0};
  if (kind==="bleed") return {assist:degree>=2,damage:degree===0};
  return {heal:degree>=2,damage:kind==="treat" && degree===0,treat:kind==="treat" && degree>=2};
}

export function checkTreatmentReady(actor) {
  const state=vitalityState(actor);
  if (vitalityBusy(actor) || state.offer || state.intervention?.current || interruptedVitality(state))
    throw Error("Resolve the patient’s pending vitality decision first.");
}

function toolkit(actor) {
  return actor.itemTypes.equipment.find(item=>
    ["healers-toolkit","healers-toolkit-expanded"].includes(item.baseType ?? item.slug) &&
    item.quantity>0 && item.isEquipped && !item.isStowed && !item.container &&
    ((item.handsHeld ?? 0)>=2 || ((actor.handsReallyFree ?? actor.handsFree ?? 0) +
      (item.handsHeld ?? 0))>=(item.system.equipped?.carryType==="worn" ? 1 : 2)));
}

function distance(healer,patient) {
  if (healer.uuid===patient.uuid) return 0;
  if (!healer.object || !patient.object || healer.parent!==patient.parent || healer.level!==patient.level ||
      healer.elevation!==patient.elevation || patient.hidden || !healer.parent.grid.isSquare ||
      !/^(?:ft|feet)$/i.test(healer.parent.grid.units) ||
      healer.object.checkCollision(patient.getCenterPoint(),{type:"move",mode:"any"})) return Infinity;
  return healer.object.distanceTo(patient.object);
}

export function prepareMedicine({kind,healer,patient,combat,tier=15,bleedDC}) {
  const action=medicineActions[kind];
  const actor=healer?.actor;
  const target=patient?.actor;
  if (!action || !actor?.isOwner || !target?.isOwner || !healer.object || !patient.object ||
      !Number.isFinite(vitality(target).hp) || vitality(actor).dead || vitality(target).dead)
    throw Error("Choose a healer and living patient on this scene.");
  if (healer.object.isAnimating || patient.object.isAnimating)
    throw Error("Wait for the healer and patient to finish moving.");
  if (distance(healer,patient)>5) throw Error("The patient must be adjacent and reachable.");
  checkTreatmentReady(target);
  if (vitality(actor).hp<=0 || ["dying","unconscious","stunned","restrained","confused","grabbed","blinded"]
      .some(slug=>actor.hasCondition(slug)))
    throw Error("The healer’s condition needs a GM ruling before using Medicine.");
  if (kind==="treat" && combat?.started) throw Error("Treat Wounds takes ten minutes and is available outside encounters.");
  const stat=actor.skills?.medicine;
  if (!stat || (["treat","battle"].includes(kind) && !stat.proficient))
    throw Error("Foundry could not verify the required Medicine proficiency.");
  if (kind==="battle" && !has(actor,"battle-medicine")) throw Error("This healer does not have Battle Medicine.");
  if (!toolkit(actor)) throw Error("Wear a healer’s toolkit and free one hand, or hold the toolkit in both hands.");
  const before=vitality(target);
  const chosen=tiers.find(entry=>entry?.dc===tier);
  const bleed=kind==="bleed" ? activeCondition(target,"persistent-damage-bleed") : null;
  if (["treat","battle"].includes(kind) &&
      (!eligibleTiers(stat.rank).includes(tier) || target.system.attributes.hp.negativeHealing ||
       target.traits?.has("construct") || target.traits?.has("undead")))
    throw Error("Check this proficiency tier or adjudicate Medicine for a nonliving patient.");
  if (kind==="stabilize" && (before.hp!==0 || !before.dying || !Number.isFinite(before.recoveryBase)))
    throw Error("Stabilize requires a Dying patient at zero HP with a verified recovery DC.");
  if (kind==="bleed" && (!bleed || !Number.isInteger(bleedDC) || bleedDC<1))
    throw Error("Stop Bleeding requires active persistent bleed damage and the GM's verified DC for its source.");
  const immunity=medicineImmunity(kind,actor.uuid,{continual:has(actor,"continual-recovery")});
  const started=game.time.worldTime;
  if (immunity && (vitalityState(target).medicineImmunity?.[immunity.key] ?? -Infinity)>started)
    throw Error(`The patient is still temporarily immune to ${action.name}.`);
  const dc=kind==="stabilize" ? 5+before.recoveryBase+before.dying : kind==="bleed" ? bleedDC : chosen.dc;
  return {kind,action,healer,patient,actor,target,stat,before,chosen,bleed,immunity,started,dc,combat};
}

export function matchesMedicineEffect(roll,kind) {
  if (!roll || !Number.isSafeInteger(roll.total) || roll.total<=0) return false;
  if (kind==="healing") return roll.kinds?.has("healing") && !roll.kinds.has("damage");
  // The PF2e critical-failure card is untyped and can be applied as either
  // damage or healing by its native controls. The verified outcome selects damage.
  return roll.kinds?.has("damage") && (!roll.kinds.has("healing") ||
    (roll.instances.length>0 && roll.instances.every(instance=>instance.type==="untyped")));
}

async function treatRoll(plan,key) {
  const {actor,healer,patient,chosen}=plan;
  const action=game.pf2e.actions.get("treat-wounds");
  if (!action?.use) throw Error("This PF2e version does not expose native Treat Wounds.");
  const marker=`circe:medicine:${key}`;
  const cards=[];
  const pre=Hooks.on("preCreateChatMessage",(message,_data,_options,user)=>{
    if (user!==game.user.id || !message.flags.pf2e?.origin?.messageId ||
        !message.flags.pf2e.context?.options?.includes(marker)) return;
    message.updateSource({"flags.pf2e.suppressDamageButtons":true});
  });
  let wake;
  const hook=Hooks.on("createChatMessage",message=>{
    if (message.flags.pf2e?.origin?.messageId && message.flags.pf2e.context?.options?.includes(marker)) {
      cards.push(message);
      wake?.();
    }
  });
  let timer;
  try {
    const [result]=await action.use({actors:[actor],token:healer,target:patient.object,
      selection:{rank:chosen.rank,skill:"medicine",modifier:0,feats:{}},
      rollOptions:[marker],event:nativeRollEvent(game.user.settings?.showCheckDialogs)});
    if (!result?.message?.id) throw Error("Foundry did not return a Treat Wounds check.");
    const degree=result.roll?.degreeOfSuccess;
    if (degree===1) return {degree,message:result.message.id};
    if (!cards.length) await new Promise(resolve=>{wake=resolve;timer=setTimeout(resolve,5000);});
    const matches=cards.filter(card=>card.flags.pf2e.origin.messageId===result.message.id &&
      card.flags.pf2e.context?.outcome===result.message.flags.pf2e.context?.outcome);
    const effect=matches.length===1 && matchesMedicineEffect(matches[0].rolls[0],degree===0 ? "damage" : "healing")
      ? matches[0].rolls[0] : null;
    return {degree,message:result.message.id,effect};
  } finally {
    clearTimeout(timer);
    Hooks.off("preCreateChatMessage",pre);
    Hooks.off("createChatMessage",hook);
  }
}

async function nativeMedicineCheck(plan,key) {
  const {stat,healer,patient,kind,dc,action}=plan;
  const option=kind==="battle" ? "battle-medicine" : `administer-first-aid:${kind==="bleed" ? "stop-bleeding" : kind}`;
  const marker=`circe:medicine:${key}`;
  const card=[];
  const hook=Hooks.on("createChatMessage",message=>{
    if (message.flags.pf2e?.context?.options?.includes(marker)) card.push(message);
  });
  try {
    const roll=await stat.roll({token:healer,target:patient.actor,dc:{value:dc,visible:true},
      label:action.name,extraRollOptions:[`action:${option}`,marker],skipDialog:true});
    if (!roll || card.length!==1) throw Error("Foundry did not verify the Medicine check.");
    return {degree:roll.degreeOfSuccess,message:card[0].id};
  } finally {Hooks.off("createChatMessage",hook);}
}

async function rollEffect(formula,plan) {
  const DamageRoll=CONFIG.Dice.rolls.find(clazz=>clazz.name==="DamageRoll");
  if (!DamageRoll) throw Error("Foundry did not expose typed damage and healing rolls.");
  const roll=await (typeof formula==="string" ? new DamageRoll(formula) : formula).evaluate();
  await roll.toMessage({speaker:ChatMessage.getSpeaker({actor:plan.actor,token:plan.healer}),
    flavor:plan.action.name,flags:{pf2e:{suppressDamageButtons:true}}});
  return roll;
}

async function assistBleed(plan) {
  const {Check,CheckModifier}=game.pf2e;
  const dc=Math.min(10,plan.bleed.system.persistent.dc);
  if (!Number.isInteger(dc) || dc<1) throw Error("The persistent damage has no verified recovery DC.");
  const roll=await Check.roll(new CheckModifier("assisted-bleed",{modifiers:[]}),{actor:plan.target,token:plan.patient,
    title:"Assisted Bleeding Recovery",type:"flat-check",dc:{value:dc},skipDialog:true});
  if (!Number.isInteger(roll?.degreeOfSuccess)) throw Error("Foundry did not verify the assisted recovery roll.");
  if (roll.degreeOfSuccess>=2) await plan.target.decreaseCondition(plan.bleed);
}

export function executeMedicine(plan,id,stillValid) {
  const {actor,target,patient,combat,kind,action,before}=plan;
  const key=`medicine:${id}`;
  const member=Array.from(combat?.combatants ?? []).find(entry=>entry.token?.uuid===patient.uuid);
  return vitalityOperation(target,key,action.name,async state=>{
    if (!stillValid() || JSON.stringify(vitality(target))!==JSON.stringify(before))
      throw Error("The turn, patient or verified HP changed.");
    const roll=kind==="treat" ? await treatRoll(plan,key) : await nativeMedicineCheck(plan,key);
    const result=medicineResult(kind,roll.degree);
    if (!result || !stillValid() || JSON.stringify(vitality(target))!==JSON.stringify(before))
      throw Error("The check or the patient’s current state needs GM review.");
    if (plan.immunity) {
      state.medicineImmunity={...state.medicineImmunity,[plan.immunity.key]:plan.started+plan.immunity.seconds};
      // Save immunity before native writes. Neither a crash nor resuming a ticket permits another attempt.
      await target.setFlag(MODULE,"vitality",JSON.stringify(state));
    }
    if (kind==="treat") {
      const {advanceMedicineTime}=await import("./campaign-clock.mjs");
      await advanceMedicineTime(plan.started,id);
      if (!stillValid() || JSON.stringify(vitality(target))!==JSON.stringify(before))
        throw Error("The patient changed during Treat Wounds. Review the recorded roll before applying its effect.");
      if ((result.heal || result.damage) && !roll.effect)
        throw Error("The Treat Wounds check is recorded. Match its native effect card to the patient before applying HP changes.");
    }
    const damage=async effect=>recordNativeDamage(target,{damage:effect,token:patient},
      {key,combat,member,source:combat?.combatant,sourceId:roll.message,wasDefeated:member?.isDefeated,
        mode:knockoutMode(target,game.settings.get(MODULE,"npcKnockout")),critical:kind==="treat"},state);
    if (result.damage) {
      const effect=kind==="treat" ? roll.effect : await rollEffect(plan.bleed.system.persistent.damage.clone(),plan);
      await damage(effect);
    }
    if (result.assist) await assistBleed(plan);
    if (result.heal) {
      const bonus=plan.chosen.bonus+(has(actor,"medic-dedication") ? (tiers.indexOf(plan.chosen)-1)*5 : 0);
      const effect=roll.effect ?? await rollEffect(`{(${roll.degree===3 ? 4 : 2}d8+${bonus})[healing]}`,plan);
      if (!matchesMedicineEffect(effect,"healing")) throw Error("Foundry did not return a verified healing roll.");
      await target.applyDamage({damage:-effect.total,token:patient,skipIWR:true,
        rollOptions:new Set([...target.getSelfRollOptions(),`origin:action:${kind==="battle" ? "battle-medicine" : "treat-wounds"}`,
          `circe:vitality:${key}`])});
      if (vitality(target).hp<before.hp || vitality(target).hp>before.maxHP)
        throw Error("The native healing did not produce verifiable HP.");
    }
    await applyMedicineVitality(target,member,state,{before,key,...result});
    return {activity:kind,degree:roll.degree,message:roll.message,before:before.hp,after:vitality(target).hp};
  });
}

export function executeHealingConsumable(plan,id) {
  const {source,item}=plan;
  return vitalityOperation(source,`healing-consumable:${id}`,`Activate ${item.name}`,async()=>{
    const entry=await executeInventory(source,id,plan,inventorySnapshot(plan),MODULE);
    if (entry.state!=="completed")
      throw Error("Review native HP and item uses. Resume acknowledges the checked result without applying it again.");
    return {healing:entry.receipt.healing};
  });
}

export async function acknowledgeHealingConsumable(actor,ticket) {
  const prefix="healing-consumable:";
  if (!ticket.key.startsWith(prefix)) return;
  const id=ticket.key.slice(prefix.length);
  const journal=actor.getFlag(MODULE,"inventoryJournal") ?? {};
  const entry=journal[id];
  if (["pending","review"].includes(entry?.state))
    await actor.setFlag(MODULE,"inventoryJournal",{...journal,[id]:{...entry,state:"acknowledged"}});
}
