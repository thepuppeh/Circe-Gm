// SPDX-License-Identifier: AGPL-3.0-only
import {foundryExplorationParty} from "./exploration-foundry.mjs";
import {conditionActive,conditionDocuments,conditionValue} from "./conditions.mjs";
import {vitality} from "./vitality.mjs";
import {EIGHT_HOURS} from "./rest-camp.mjs";

const gearSlugs=new Set(["bedroll","tent","tent-pup","tent-four-person","tent-pavilion","sleeping-bag"]);
const text=value=>String(value??"").slice(0,120);

function armorOn(actor) {
  const armor=actor.wornArmor;
  return Boolean(armor && (armor.category??armor.system?.category)!=="unarmored");
}

export function campEquipment(actor) {
  return Array.from(actor.inventory??[]).filter(item=>gearSlugs.has(item.slug) && item.quantity>0 &&
    (!item.isStowed||Boolean(item.container)) && !item.container?.isLocked &&
    !item.container?.system?.traits?.value?.includes("extradimensional")).map(item=>({
    id:item.id,name:item.name,quantity:item.quantity,providesShelter:item.slug.startsWith("tent"),
  }));
}

export function restCandidates(exploration) {
  return foundryExplorationParty(exploration).filter(actor=>actor.type==="character"&&!actor.statuses?.has("dead"))
    .map(actor=>({id:actor.id,name:actor.name,gear:campEquipment(actor),armored:armorOn(actor),
      conditions:conditionDocuments(actor).filter(item=>item.active!==false).map(item=>text(item.name)),
      hp:vitality(actor).hp,maxHP:vitality(actor).maxHP,
      perception:actor.getStatistic?.("perception")?.check?.mod,
      senses:Array.from(actor.system?.perception?.senses??[],sense=>text(sense.type)).filter(Boolean),
      standardHealing:restHP(actor,{shelter:"sheltered"}),
    }));
}

export function bindCampMembers(candidates,input) {
  const selected=new Set(input.members??[]);
  if (!selected.size || selected.size>24) throw Error("Select at least one known character.");
  const required=input.sleep??{};
  const result=candidates.filter(actor=>selected.has(actor.id)).map(actor=>{
    const minutes=required[actor.id]??480;
    if (!Number.isInteger(minutes)||minutes<0||minutes>480)
      throw Error("Enter a verified sleep requirement between 0 and 480 minutes.");
    if (minutes!==480 && input.confirmedExceptions!==true)
      throw Error("Confirm the rule or ability that changes a character’s sleep requirement.");
    return {...actor,sleep:minutes*60};
  });
  if (result.length!==selected.size) throw Error("A proposed participant is no longer available.");
  if (input.kind==="wilderness" && input.shelter==="sheltered" && input.confirmed!==true &&
      !result.some(member=>member.gear.some(item=>item.providesShelter)))
    throw Error("Choose confirmed shelter or use exposed camping. Bedrolls alone do not provide shelter.");
  return result;
}

export function restHP(actor,camp) {
  const con=actor.system?.abilities?.con?.mod,level=actor.level;
  const hit=actor.hitPoints;
  if (!Number.isInteger(con)||!Number.isInteger(level)||level<0||
      !Number.isFinite(hit?.recoveryMultiplier)||!Number.isFinite(hit?.recoveryAddend)) return null;
  const base=Math.max(0,Math.floor(Math.max(con,1)*level*hit.recoveryMultiplier+hit.recoveryAddend));
  return camp.shelter==="exposed"&&base ? Math.max(1,Math.floor(base/2)) : base;
}

export async function recoverCampActor(actor,camp,member,supply) {
  const before=vitality(actor);
  const amount=restHP(actor,camp);
  if (!actor.isOwner||!Number.isFinite(before.hp)||!Number.isFinite(before.maxHP)||before.hp<=0||
      before.dead||before.unconscious||before.dying||amount===null)
    throw Error("Review native HP, Dying or the character’s recovery rule before applying rest.");
  if (armorOn(actor)!==member.armored) throw Error("Confirm whether the character slept in armor.");
  if (supply && (supply.foodSince!=null&&supply.foodDamageAt!=null ||
                 supply.waterSince!=null&&supply.waterDamageAt!=null))
    throw Error("Resolve any unhealable deprivation damage in Foundry before crediting recovery.");
  const fatigue=conditionDocuments(actor).filter(item=>item.slug==="fatigued"&&item.active!==false);
  if (fatigue.length>1 || fatigue.some(item=>item.isLocked||item.inMemoryOnly))
    throw Error("Review overlapping or rule-granted Fatigued sources in Foundry.");

  const hp=Math.min(before.maxHP,before.hp+amount);
  if (hp!==before.hp) await actor.update({"system.attributes.hp.value":hp});
  if (vitality(actor).hp!==hp) throw Error("Foundry did not confirm the planned HP recovery.");
  for (const slug of ["doomed","drained"]) {
    const item=conditionDocuments(actor).find(row=>row.slug===slug&&row.active!==false);
    if (!item) continue;
    const prior=conditionValue(item);
    if (!Number.isInteger(prior)||item.isLocked||item.inMemoryOnly)
      throw Error("Review the source of "+item.name+" before continuing.");
    await actor.decreaseCondition(item);
    const updated=actor.items.get(item.id);
    if (prior===1 ? updated : conditionValue(updated)!==prior-1)
      throw Error("Foundry did not confirm the expected reduction to "+item.name+".");
  }
  const deprived=supply&&(supply.foodSince!=null||supply.waterSince!=null||supply.subsistFatigue===true);
  // Reduced-sleep features may still require eight continuous hours to clear independent fatigue.
  if (!member.armored&&!deprived&&member.longest>=EIGHT_HOURS&&fatigue[0]) {
    await fatigue[0].delete();
    if (actor.items.has(fatigue[0].id)) throw Error("Foundry did not confirm removal of Fatigued.");
  }
  if (member.armored&&!conditionActive(actor,"fatigued")) {
    await actor.increaseCondition("fatigued");
    if (!conditionActive(actor,"fatigued")) throw Error("Review fatigue from sleeping in armor.");
  }
  return {healed:hp-before.hp,fatigued:conditionActive(actor,"fatigued")};
}

function preparedChoices(actor) {
  return Object.fromEntries((actor.itemTypes.spellcastingEntry??[]).filter(item=>item.isPrepared)
    .map(item=>[item.id,Object.fromEntries(Object.entries(item.system.slots??{}).map(([rank,slot])=>
      [rank,Array.isArray(slot.prepared) ? slot.prepared.map(row=>row?.id??null) :
        Object.fromEntries(Object.entries(slot.prepared??{}).map(([id,row])=>[id,row?.id??null]))]))]));
}

const equal=(a,b)=>JSON.stringify(a)===JSON.stringify(b);

export function preparationEffects(actor) {
  return (actor.itemTypes.effect??[]).filter(item=>!item.fromAura&&!item.isLocked&&
    ["unlimited","encounter"].includes(item.system?.duration?.unit)).map(item=>({id:item.id,name:item.name}));
}

export async function prepareCampActor(actor,effects=[]) {
  if (!actor.isOwner||actor.type!=="character"||typeof actor.recharge!=="function")
    throw Error("Foundry does not expose a native daily recharge for this character.");
  if (actor.statuses?.has("dead")||actor.hasCondition?.("unconscious"))
    throw Error("The character cannot make daily preparations in their current condition.");
  const expected=preparedChoices(actor);
  const permitted=new Set(preparationEffects(actor).map(item=>item.id));
  if (!Array.isArray(effects)||new Set(effects).size!==effects.length||effects.some(id=>!permitted.has(id)))
    throw Error("Review which manually selected effects expire during preparations.");
  const result=await actor.recharge({duration:"day"});
  if (!result||!equal(preparedChoices(actor),expected))
    throw Error("Review the native recharge and prepared spells before retrying.");
  const {flattenObject,getProperty}=foundry.utils;
  for (const {src,patch} of [
    {src:actor._source??actor,patch:result.actorUpdates?.system ? {system:result.actorUpdates.system} : {}},
    ...(result.itemUpdates??[]).map(({_id,...patch})=>({src:actor.items.get(_id)?._source,patch})),
  ]) {
    if (!src||Object.entries(flattenObject(patch)).some(([key,value])=>!equal(getProperty(src,key),value)))
      throw Error("Foundry did not verify every resource change.");
  }
  const wands=(actor.itemTypes.consumable??[]).filter(item=>item.category==="wand"&&item.uses.value<item.uses.max);
  if (wands.length) {
    await actor.updateEmbeddedDocuments("Item",wands.map(item=>({_id:item.id,"system.uses.value":item.uses.max})));
    if (wands.some(item=>actor.items.get(item.id)?.uses.value!==item.uses.max))
      throw Error("Review the native wand charges before continuing.");
  }
  if (effects.length) {
    await actor.deleteEmbeddedDocuments("Item",effects);
    if (effects.some(id=>actor.items.has(id))) throw Error("Foundry did not verify all selected effect expirations.");
  }
  return {resources:result.affected?.resources??[],slots:result.affected?.spellSlots===true,
    frequencies:result.affected?.frequencies===true,wands:wands.length,expired:effects.length};
}

export async function rollCampWatch(actor,dc) {
  const stat=actor?.getStatistic?.("perception");
  if (!actor?.isOwner||actor.hasCondition?.("unconscious")||!Number.isInteger(dc)||dc<1||dc>60||!stat?.check?.roll)
    throw Error("Choose an alert watcher and a verified Perception DC.");
  const roll=await stat.check.roll({dc:{value:dc},messageMode:"blind",rollMode:"blindroll",
    createMessage:false,skipDialog:true,extraRollOptions:["secret","action:seek"]});
  const degree=roll?.degreeOfSuccess??roll?.options?.degreeOfSuccess;
  if (![0,1,2,3].includes(degree)) throw Error("The native watch roll needs GM review.");
  return {degree,detected:degree>=2};
}
