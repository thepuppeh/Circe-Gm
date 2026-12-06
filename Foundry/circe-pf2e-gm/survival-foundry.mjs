// SPDX-License-Identifier: AGPL-3.0-only
import {foundryExplorationParty} from "./exploration-foundry.mjs";
import {conditionActive,conditionDocuments} from "./conditions.mjs";
import {remainingUses} from "./inventory.mjs";

const scope="circe-pf2e-gm";
const supplyFlag="supply";
const rationSource="Compendium.pf2e.equipment-srd.Item.L9ZV076913otGtiB";

const traits=actor=>actor.traits??new Set(actor.system?.traits?.value??[]);
const actorById=id=>game.actors.get(id);
const stamp=item=>item._stats?.modifiedTime??null;

export function survivalParty(exploration) {
  return foundryExplorationParty(exploration).filter(actor=>!actor.statuses?.has("dead")).map(actor=>({
    id:actor.id,name:actor.name,constitution:actor.system?.abilities?.con?.mod,
    fatigued:conditionActive(actor,"fatigued"),
    cannotEat:conditionActive(actor,"sickened")||conditionActive(actor,"unconscious"),
    unusual:[...traits(actor)].some(trait=>["undead","construct"].includes(trait)) ||
      !["sm","med","small","medium"].includes(actor.size??actor.system?.traits?.size?.value??""),
  }));
}

function isRation(item) {
  return item?.type==="consumable" && (item.slug==="rations"||item.sourceId===rationSource) &&
    item.system?.uses?.max===7 && !item.system?.damage;
}

export function isWaterskin(item) {
  return Boolean(item?.isOfType?.("physical") && item.slug==="waterskin");
}

function accessible(actor,item) {
  const box=item.container;
  return (!item.isStowed || Boolean(box)) && (!box || box.actor?.uuid===actor.uuid &&
    !box.container && !box.isLocked && !box.system?.traits?.value?.includes("extradimensional"));
}

export function actorSupplies(actor) {
  return Array.from(actor.inventory??[]).flatMap(item=>{
    if (!accessible(actor,item)) return [];
    const data=item.getFlag(scope,supplyFlag)??{};
    const qty=item.quantity;
    if (!Number.isSafeInteger(qty) || qty<1) return [];
    const base={owner:actor.id,item:item.id,name:item.name,shared:data.shared===true,qty,stamp:stamp(item)};
    if (isRation(item)) {
      const units=remainingUses(item);
      if (Number.isSafeInteger(units)&&units>0) return [{...base,kind:"food",units,max:7,uses:item.system.uses.value}];
    }
    if (isWaterskin(item) && Number.isSafeInteger(data.water) && data.water>0 && data.water<=qty)
      return [{...base,kind:"water",units:data.water}];
    return [];
  });
}

export function readSupplyStocks(party) {
  return party.flatMap(row=>actorSupplies(actorById(row.id)));
}

export function editableSupplies(actor) {
  return Array.from(actor?.inventory??[]).filter(item=>accessible(actor,item)&&(isRation(item)||isWaterskin(item)));
}

export async function confirmSupply(actor,id,{shared,fill=false}) {
  if (!game.user.isActiveGM || !actor?.isOwner) throw Error("The active GM must confirm the supply.");
  const item=editableSupplies(actor).find(row=>row.id===id);
  if (!item || !Number.isSafeInteger(item.quantity) || item.quantity<1 || fill&&!isWaterskin(item))
    throw Error("Select an accessible ration stack or a waterskin on its owner’s sheet.");
  const prior=item.getFlag(scope,supplyFlag)??{};
  const next={shared:shared===true,...(isWaterskin(item) ? {water:fill?item.quantity:Math.min(item.quantity,prior.water??0)} : {})};
  await item.setFlag(scope,supplyFlag,next);
  if (JSON.stringify(item.getFlag(scope,supplyFlag))!==JSON.stringify(next))
    throw Error("Foundry did not verify the supply update.");
}

export async function spendNativeSupply(change) {
  const actor=actorById(change.owner), item=actor?.items.get(change.item);
  if (!actor?.isOwner || !item || stamp(item)!==change.stamp || item.quantity!==change.qty || !accessible(actor,item))
    throw Error("A planned supply stack changed. Check the actor inventory before resuming.");
  if (change.kind==="food") {
    if (!isRation(item) || remainingUses(item)!==change.units) throw Error("Native ration uses changed.");
    if (change.remaining===0) {
      await actor.deleteEmbeddedDocuments("Item",[item.id]);
      if (actor.items.has(item.id)) throw Error("Foundry did not confirm the exhausted ration stack.");
    } else {
      const quantity=Math.ceil(change.remaining/7), uses=change.remaining-(quantity-1)*7;
      await item.update({"system.quantity":quantity,"system.uses.value":uses});
      if (remainingUses(actor.items.get(item.id))!==change.remaining)
        throw Error("Foundry did not confirm the remaining ration uses.");
    }
  } else {
    const prior=item.getFlag(scope,supplyFlag);
    if (!isWaterskin(item) || prior?.water!==change.units) throw Error("Confirmed waterskin contents changed.");
    await item.setFlag(scope,supplyFlag,{...prior,water:change.remaining});
    if (actor.items.get(item.id)?.getFlag(scope,supplyFlag)?.water!==change.remaining)
      throw Error("Foundry did not confirm the remaining water.");
  }
}

export function verifiedSupplySpend(change) {
  const actor=actorById(change.owner), item=actor?.items.get(change.item);
  if (!actor?.isOwner) return false;
  if (change.kind==="food")
    return change.remaining===0 ? !item : isRation(item)&&remainingUses(item)===change.remaining;
  return isWaterskin(item) && item.quantity===change.qty && item.getFlag(scope,supplyFlag)?.water===change.remaining;
}

export async function reconcileSupplyFatigue(actor,member,required) {
  const owned=member.fatigueId?actor.items.get(member.fatigueId):null;
  if (required && !owned && !conditionActive(actor,"fatigued")) {
    const item=await actor.increaseCondition("fatigued");
    if (!item?.id || !conditionDocuments(actor).some(row=>row.id===item.id&&row.slug==="fatigued"))
      throw Error("PF2e could not confirm Fatigued. Check immunity or the character’s current conditions.");
    member.fatigueId=item.id;
  } else if (!required && owned?.slug==="fatigued" && !owned.isLocked) {
    await owned.delete();
    if (actor.items.has(owned.id)) throw Error("Foundry did not confirm recovery from supply-related Fatigued.");
    member.fatigueId=null;
  }
}

export function validateSubsist(actor,input,member,tick) {
  const statistic=actor?.getStatistic?.(input.skill);
  if (!actor?.isOwner || !["survival","society"].includes(input.skill) ||
      !Number.isInteger(input.dc) || input.dc<1 || input.dc>60 ||
      !Number.isInteger(input.rank) || input.rank<0 || input.rank>4 ||
      !Number.isInteger(statistic?.rank) || statistic.rank<input.rank || !statistic.check?.roll)
    throw Error("Choose an eligible character, a native skill, the task DC and minimum proficiency.");
  if (member.subsisted!==null && tick-member.subsisted<86400)
    throw Error("This character has already attempted Subsist in the last campaign day.");
  if (member.effort>28800) throw Error("More than eight hours of exploration preceded this attempt. Review the day with the GM.");
  return statistic;
}

export async function rollSubsist(actor,task,tick) {
  const stat=actor.getStatistic(task.skill);
  if (stat?.rank!==task.rankAtStart || !stat.check?.roll)
    throw Error("The native statistic changed while Subsist was in progress.");
  const Modifier=game.pf2e?.Modifier;
  if (typeof Modifier!=="function") throw Error("Native PF2e modifiers are unavailable.");
  const adjustments=[];
  if (task.afterExploration) adjustments.push(new Modifier({label:"Subsist after exploration",modifier:-5,type:"untyped"}));
  if (task.penaltyUntil>tick) adjustments.push(new Modifier({label:"Subsist critical failure",modifier:-2,type:"circumstance"}));
  const result=await stat.check.roll({dc:{value:task.dc},skipDialog:true,modifiers:adjustments,
    extraRollOptions:["action:subsist"]});
  const degree=result?.degreeOfSuccess??result?.options?.degreeOfSuccess;
  const order=["critical failure","failure","success","critical success"];
  return typeof degree==="string" ? order.indexOf(degree) : degree;
}
