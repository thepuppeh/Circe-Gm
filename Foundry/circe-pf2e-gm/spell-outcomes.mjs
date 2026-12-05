// SPDX-License-Identifier: AGPL-3.0-only
import {tokenAnchor} from "./combat-actions.mjs";
import {activeCondition,conditionValue} from "./conditions.mjs";
import {linkedSpellRegions,snapshotSpellTargets,spellAreaTargets,spellTargetRule,targetAllowed,withinSpellRange} from "./spell-targeting.mjs";
import {applyMedicineVitality,knockoutMode,recordNativeDamage,vitality,vitalityOperation,vitalityState} from "./vitality.mjs";

const MODULE="circe-pf2e-gm";
const OUTCOME="spellOutcome";
const saves=new Set(["fortitude","reflex","will"]);
const locks=new Set();

export function spellMultiplier({basic=false,save=false,attack=false,degree}={}) {
  if (!save && !attack) return 1;
  if (!Number.isInteger(degree) || degree<0 || degree>3 || save && !basic) return null;
  return save ? [2,1,.5,0][degree] : [0,0,1,2][degree];
}

export function confirmedSpell(card) {
  const caster=card?.token;
  const flag=card?.getFlag(MODULE,"spellCast");
  const result=caster?.actor && flag && vitalityState(caster.actor).receipts[flag.key]?.result;
  const spell=card?.item;
  if (!caster || !result?.resolution || result.spellMessage!==card.id || !spell?.isOfType("spell") ||
      spell.rank!==result.rank || !spell.spellcasting?.statistic) return null;
  return {card,caster,actor:caster.actor,spell,result,key:flag.key};
}

export function inspectSpellTargets(source,{region,selected=[],excludeCaster=false,gmConfirmed=false}={}) {
  const {card,caster,spell,result}=source;
  const rule=spellTargetRule(spell.system.target?.value);
  if (rule.review && !gmConfirmed) throw Error("Confirm the native spell’s special target requirements before continuing.");
  if (canvas.scene!==caster.parent || tokenAnchor(caster)!==result.resolution.casterPosition)
    throw Error("Review the spell from its original caster position and scene.");
  let candidates;
  if (spell.system.area && !spell.isAttack) {
    const area=spellAreaTargets(card,region);
    if (excludeCaster && spell.system.area.type!=="emanation")
      throw Error("Only an emanation offers this caster exclusion.");
    candidates=area.filter(token=>(!excludeCaster || token.id!==caster.id) &&
      (!(rule.alliance || rule.living || rule.undead || rule.self) || targetAllowed(caster,token,rule)));
    if (rule.max && candidates.length>rule.max) {
      if (!selected.length || selected.some(token=>!candidates.includes(token)))
        throw Error("Select the permitted targets within the measured area.");
      candidates=selected;
    }
  } else if (result.resolution.targets.length) {
    candidates=result.resolution.targets.map(row=>{
      const token=caster.parent.tokens.get(row.id);
      if (!token || token.actor?.uuid!==row.actor || tokenAnchor(token)!==row.position)
        throw Error("A declared target moved or changed. Review the saved cast before applying outcomes.");
      return token;
    });
  } else candidates=rule.self ? [caster] : selected;
  if (!candidates.length) throw Error("Select a target or place the native spell area before resolving it.");
  if (rule.max && candidates.length>rule.max) throw Error("Too many targets for the native spell.");
  for (const token of candidates) {
    if (!targetAllowed(caster,token,rule))
      throw Error("The affected creature or its visibility requires GM adjudication.");
    if (!spell.system.area && !withinSpellRange(caster,token,spell))
      throw Error("A target is outside the spell’s verified range or path.");
  }
  return snapshotSpellTargets(caster,candidates);
}

function liveTarget(source,row) {
  const token=source.caster.parent.tokens.get(row.id);
  if (!token?.object || token.object.isAnimating || token.actor?.uuid!==row.actor || tokenAnchor(token)!==row.position)
    throw Error("A verified spell target has changed. Check its current native state before continuing.");
  return token;
}

function messageMode(card) {
  return card.blind ? "blind" : card.whisper?.length ? "gm" : "public";
}

async function nativeSave(source,target,id,save) {
  const {spell,actor,card}=source;
  const dc=spell.spellcasting.statistic.withRollOptions({item:spell}).dc.value;
  const check=target.actor.saves?.[save]?.check;
  if (!saves.has(save) || !check || !Number.isInteger(dc) || dc<1)
    throw Error("The native saving throw or spell DC is unavailable.");
  const marker=`circe:spell-save:${id}`;
  const messages=[];
  const listener=Hooks.on("createChatMessage",message=>{
    const c=message.flags.pf2e?.context;
    if (message.author?.id===game.user.id && message.speaker?.token===target.id &&
        message.speaker.scene===target.parent.id && c?.type==="saving-throw" &&
        c.dc?.value===dc && c.options?.includes(marker) && !c.isReroll) messages.push(message);
  });
  let roll;
  try {roll=await check.roll({dc:{value:dc,visible:false},item:spell,origin:actor,token:target,
    extraRollOptions:[marker],skipDialog:true,messageMode:messageMode(card)});}
  finally {Hooks.off("createChatMessage",listener);}
  const degree=roll?.degreeOfSuccess;
  if (messages.length!==1 || !Number.isInteger(degree) || degree<0 || degree>3)
    throw Error("The native save did not match the creature and spell DC.");
  return {degree,dc,total:roll.total,message:messages[0].id};
}

function rollKind(spell,chosen) {
  const kinds=spell.damageKinds;
  if (kinds?.size===2 && ["damage","healing"].includes(chosen) && kinds.has(chosen)) return chosen;
  if (kinds?.size!==1) return null;
  if (kinds.has("damage")) return "damage";
  if (kinds.has("healing")) return "healing";
  return null;
}

export function healingAppliesTo(actor,roll) {
  const voidHealing=actor.system.attributes.hp.negativeHealing===true;
  return roll.instances.every(instance=>instance.type==="untyped" ||
    (instance.type==="vitality" && !voidHealing) || (instance.type==="void" && voidHealing));
}

async function nativeEffectRoll(source,target) {
  const result=await source.spell.getDamage({target,skipDialog:true});
  const roll=result?.template.damage.roll;
  if (!roll) throw Error("The native spell has no verifiable damage or healing roll.");
  await roll.evaluate();
  if (!Number.isFinite(roll.total) || !roll.instances?.length)
    throw Error("Foundry did not return a typed spell roll.");
  return {roll,options:[...(result.context?.options ?? [])]};
}

async function applySpellHP(source,token,state,id,prepared,multiplier,kind,degree) {
  const {spell,caster,card,result}=source;
  const actor=token.actor;
  const before=vitality(actor);
  const combat=game.combats.get(result.resolution.combat);
  const member=combat?.combatants.find(entry=>entry.token?.uuid===token.uuid);
  const rollOptions=new Set([...spell.getRollOptions("item"),...prepared.options,...actor.getSelfRollOptions(),
    ...source.actor.getSelfRollOptions("origin")]);
  if (kind==="damage") {
    const roll=multiplier===1 ? prepared.roll : prepared.roll.alter(multiplier,0);
    const loss=await recordNativeDamage(actor,{damage:roll,token,item:spell,rollOptions},
      {key:id,combat,member,source:combat?.combatants.find(entry=>entry.token?.uuid===caster.uuid),
        sourceId:card.id,critical:spell.isAttack ? degree===3 : degree===0,nonlethal:spell.traits.has("nonlethal"),
        mode:knockoutMode(actor,game.settings.get(MODULE,"npcKnockout")),wasDefeated:member?.isDefeated,
        special:spell.traits.has("death") ? "Check the Death trait using the confirmed native damage." : ""},state);
    return {before:before.hp,after:vitality(actor).hp,amount:loss.amount,damageCard:loss.message};
  }
  if (before.dead || !healingAppliesTo(actor,prepared.roll))
    throw Error("This native healing type does not apply to the selected creature.");
  const healing=before.hp<before.maxHP ? await recordNativeDamage(actor,
    {damage:-prepared.roll.total,token,item:spell,rollOptions,skipIWR:true},
    {key:id,sourceId:card.id},state) : null;
  const after=vitality(actor);
  if (after.hp<before.hp || after.hp>before.maxHP || after.maxHP!==before.maxHP)
    throw Error("Foundry did not verify final spell healing.");
  await applyMedicineVitality(actor,member,state,{before,key:id});
  return {before:before.hp,after:after.hp,amount:after.hp-before.hp,healingCard:healing?.message ?? null};
}

async function resolveTarget(source,row,rollFor,chosen) {
  const token=liveTarget(source,row);
  const actor=token.actor;
  const {spell,card,result}=source;
  const id=`spell-target:${card.id}:${row.id}`;
  const receipt=vitalityState(actor).receipts[id];
  if (receipt?.status==="retired") return {token:row.id,...receipt.save,manual:true};
  return vitalityOperation(actor,id,`Resolve ${spell.name} for ${token.name}`,async state=>{
    const kind=rollKind(spell,chosen);
    const save=kind==="healing" && chosen==="healing" && spell.damageKinds.size===2 && !spell.isAttack ?
      null : spell.system.defense?.save;
    const resolution=save ? await nativeSave(source,token,id,save.statistic) :
      spell.isAttack ? {degree:result.degree,total:result.total,dc:result.dc,message:result.attackMessage} : {};
    state.receipts[id].save=resolution;
    await actor.setFlag(MODULE,"vitality",JSON.stringify(state));
    const multiplier=spellMultiplier({save:Boolean(save),basic:save?.basic===true,attack:spell.isAttack,degree:resolution.degree});
    const manual=multiplier===null || !kind || kind==="healing" && Boolean(save) ||
      spell.isAttack && (Boolean(save) || multiplier===2 && game.settings.get("pf2e","critRule")==="doubledice");
    if (manual) return {token:row.id,...resolution,manual:true};
    if (!multiplier) return {token:row.id,...resolution,amount:0};
    const roll=await rollFor(spell.isAttack ? token : undefined);
    liveTarget(source,row);
    return {token:row.id,...resolution,...await applySpellHP(source,token,state,id,roll,multiplier,kind,resolution.degree)};
  });
}

export async function resolveSpellCard(card,selection) {
  const source=confirmedSpell(card);
  if (!game.user.isActiveGM || !source) throw Error("The active GM needs a verified Circe spell cast.");
  if (locks.has(card.id)) throw Error("This cast is already being resolved.");
  locks.add(card.id);
  try {
    const existing=card.getFlag(MODULE,OUTCOME);
    if (existing?.complete) return existing.rows;
    const targets=existing?.targets ?? inspectSpellTargets(source,selection);
    const chosen=existing ? existing.chosen : selection?.kind ?? null;
    if (!existing && chosen && !selection.gmConfirmed) throw Error("Confirm the spell’s damage or healing mode.");
    const rows=[...(existing?.rows ?? [])];
    const save=(complete=false)=>card.setFlag(MODULE,OUTCOME,{targets,rows,chosen,roll:shared ?? null,complete});
    let shared=existing?.roll;
    await save();
    const rollFor=async target=>{
      if (target) return nativeEffectRoll(source,target);
      if (!shared) {
        const prepared=await nativeEffectRoll(source);
        shared={data:prepared.roll.toJSON(),options:prepared.options};
        await save();
        return prepared;
      }
      return {roll:Roll.fromData(shared.data),options:shared.options};
    };
    for (const target of targets) {
      if (rows.some(row=>row.token===target.id)) continue;
      try {rows.push(await resolveTarget(source,target,rollFor,chosen));}
      catch(error) {
        await save();
        throw error;
      }
      await save();
    }
    await save(true);
    if (rows.some(row=>row.manual)) await vitalityOperation(source.actor,`spell-review:${card.id}`,
      `Adjudicate ${source.spell.name}`,async()=>{
        throw Error("The native outcomes are recorded. Review the spell’s specific consequences or apply an approved linked effect.");
      },{category:"unsupported"});
    return rows;
  } finally {locks.delete(card.id);}
}

export async function linkedSpellEffects(spell) {
  const description=spell.system.description?.value ?? "";
  const ids=new Set(Array.from(description.matchAll(/@UUID\[(Compendium\.pf2e\.[\w-]+\.Item\.[\w-]+)\]/g),match=>match[1]));
  const items=await Promise.all([...ids].map(uuid=>fromUuid(uuid)));
  return items.filter(item=>item?.isOfType?.("condition","effect"));
}

export async function applyLinkedSpellEffect(card,targetId,uuid,value) {
  const source=confirmedSpell(card);
  const outcome=card.getFlag(MODULE,OUTCOME);
  const row=outcome?.targets.find(target=>target.id===targetId);
  if (!game.user.isActiveGM || !source || !row || !outcome.rows.some(result=>result.token===targetId))
    throw Error("Choose an affected target with a recorded native outcome.");
  const target=liveTarget(source,row);
  const actor=target.actor;
  const item=(await linkedSpellEffects(source.spell)).find(item=>item.uuid===uuid);
  if (!item) throw Error("The spell does not link to this native PF2e effect.");
  const key=`spell-linked:${card.id}:${row.id}:${item.id}`;
  const manualTicket=vitalityState(actor).intervention?.current;
  return vitalityOperation(actor,key,`Apply ${item.name}`,async()=>{
    if (actor.isImmuneTo?.(item)) return {immune:true};
    if (item.type==="condition") {
      const current=activeCondition(actor,item.slug);
      if (item.system.value.isValued) {
        if (!Number.isInteger(value) || value<1) throw Error("Confirm the condition value specified by the spell.");
        if ((conditionValue(current) ?? 0)>=value) return {condition:item.slug};
        if (current?.isLocked || current?.inMemoryOnly) throw Error("Review the current native condition source.");
        await actor.increaseCondition(current ?? item.slug,{value:current ? value-conditionValue(current) : value,max:value});
        if (conditionValue(activeCondition(actor,item.slug))!==value) throw Error("Foundry did not verify the native condition value.");
      } else if (!current) await actor.increaseCondition(item.slug);
      if (!activeCondition(actor,item.slug)) throw Error("Foundry did not verify the native condition.");
      return {condition:item.slug};
    }
    const data=item.toObject();
    delete data._id;
    data.system.context={origin:{actor:source.actor.uuid,token:source.caster.uuid,item:source.spell.uuid},
      target:{actor:actor.uuid,token:target.uuid}};
    data.flags={...data.flags,[MODULE]:{spellCastCard:card.id}};
    const [effect]=await actor.createEmbeddedDocuments("Item",[data]);
    if (!effect?.id || !actor.items.has(effect.id)) throw Error("Foundry did not verify the linked effect.");
    return {effect:effect.id};
  },{manualTicket:manualTicket?.key===`spell-review:${card.id}` ? manualTicket.id : null});
}

export {linkedSpellRegions,OUTCOME};
