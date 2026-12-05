// SPDX-License-Identifier: AGPL-3.0-only
import {nativeRollEvent} from "./combat-strikes.mjs";
import {conditionActive} from "./conditions.mjs";
import {interruptedVitality,vitalityBusy,vitalityOperation,vitalityState} from "./vitality.mjs";
import {encounterTurn,tokenAnchor} from "./combat-actions.mjs";
import {snapshotSpellTargets,spellTargetRule,targetAllowed,withinSpellRange} from "./spell-targeting.mjs";

const MODULE="circe-pf2e-gm";
const castOption="origin:action:slug:cast-a-spell";
const supportedCategories=new Set(["prepared","spontaneous","innate","focus"]);
const uncertainVisibility=["hidden","undetected","unnoticed","concealed"];

export function fixedSpellCost(time) {
  const value=String(time ?? "").trim();
  return /^[123]$/.test(value) ? Number(value) : null;
}

export function spellResource(entry,spell,rank,slot) {
  if (!entry || !spell) return null;
  const focus=spell.system.cast?.focusPoints ?? 0;
  if (!Number.isSafeInteger(focus) || focus<0) return null;
  if (focus>0) return {kind:"focus",cost:focus,value:entry.actor?.system.resources?.focus?.value};
  if (spell.atWill || spell.isFocusSpell) return {kind:"at-will",cost:0,value:0};
  if (entry.isInnate) return {kind:"innate",cost:1,value:spell.system.location?.uses?.value};
  const slots=entry.system.slots?.[`slot${rank}`];
  if (!entry.isPrepared || entry.isFlexible) return {kind:"slots",cost:1,value:slots?.value};
  const prepared=slots?.prepared?.[slot];
  return prepared?.id===spell.id ? {kind:"prepared",cost:1,value:prepared.expended ? 0 : 1} : null;
}

function affordable(resource) {
  return resource && Number.isSafeInteger(resource.value) && resource.value>=resource.cost;
}

export async function nativeSpellChoices(actor) {
  const choices=[];
  for (const entry of actor?.spellcasting?.regular ?? []) {
    if (!supportedCategories.has(entry.category) || typeof entry.cast!=="function" || !entry.statistic) continue;
    const data=await entry.getSheetData();
    for (const group of data.groups ?? []) for (const [slot,row] of (group.active ?? []).entries()) {
      const base=row?.spell;
      if (!base || base.isRitual || base.parentItem || base.spellcasting?.id!==entry.id) continue;
      const rank=Number(row.castRank ?? base.computeCastRank(group.maxRank));
      if (!Number.isInteger(rank) || rank<1 || rank>10) continue;
      const overlays=(base.overlays?.overrideVariants ?? []).map(variant=>[...variant.appliedOverlays.values()]);
      for (const ids of [[],...overlays]) {
        const spell=base.loadVariant({castRank:rank,overlayIds:ids}) ?? (ids.length===0 ? base : null);
        const cost=fixedSpellCost(spell?.system.time?.value);
        if (!spell || cost===null || spell.system.cast?.focusPoints!==base.system.cast?.focusPoints) continue;
        const resource=spellResource(entry,base,rank,slot);
        const key=JSON.stringify([entry.id,base.id,rank,slot,ids]);
        const name=ids.length ? `${base.name} · ${spell.name}` : base.name;
        choices.push({key,entry,base,spell,rank,slot,cost,resource,overlays:ids,available:affordable(resource) &&
          (!row.expended || base.isCantrip),name});
      }
    }
  }
  return choices;
}

function verifyTarget(caster, target, spell) {
  if (!target?.actor || !target.object || target.parent!==caster.parent || target.hidden ||
      target.level!==caster.level || target.elevation!==caster.elevation ||
      target.object.isAnimating || target.actor.statuses?.has("dead") ||
      uncertainVisibility.some(slug=>conditionActive(target.actor,slug))) throw Error("The spell target or visibility needs adjudication.");
  if (caster.uuid===target.uuid && !spell.isAttack) return;
  if (!withinSpellRange(caster,target,spell))
    throw Error("Foundry cannot verify the spell’s range and clear path to this target.");
  if (spell.isAttack) {
    if (target.actor.getActiveTokens(true,true).find(token=>token.actor)?.uuid!==target.uuid)
      throw Error("Use the native spell card for a target with ambiguous linked tokens.");
    if (!Number.isFinite(target.actor.getStatistic?.("armor")?.dc?.value) && spell.system.defense?.passive?.statistic==="ac")
      throw Error("The spell target’s native AC is unavailable.");
  }
}

export async function prepareSpell({caster,key,targets=[],combat,attacks=0}) {
  const actor=caster?.actor;
  if (!actor?.isOwner || !caster.object || caster.hidden || caster.object.isAnimating ||
      actor.system.attributes?.hp?.value<=0 || actor.statuses?.has("dead") ||
      ["unconscious","dying","paralyzed","petrified","confused","blinded","fascinated","stupefied"].some(slug=>conditionActive(actor,slug)))
    throw Error("This caster’s position or condition needs native adjudication.");
  const tokens=actor.getActiveTokens(true,true);
  if ((tokens.find(token=>token.object?.controlled) ?? tokens[0])?.uuid!==caster.uuid)
    throw Error("Control the selected caster’s token so PF2e uses the correct speaker.");
  const state=vitalityState(actor);
  if (vitalityBusy(actor) || state.offer || state.intervention?.current || interruptedVitality(state))
    throw Error("Resolve the caster’s pending GM review before casting.");
  const choice=(await nativeSpellChoices(actor)).find(option=>option.key===key);
  if (!choice?.available) throw Error("That spell, prepared slot, or casting resource is no longer available.");
  const {spell}=choice;
  if (spell.traits.has("manipulate") && ["grabbed","restrained"].some(slug=>conditionActive(actor,slug)))
    throw Error("Resolve the condition’s Manipulate restrictions and any flat check on the native sheet.");
  if (spell.isAttack && (targets.length!==1 || targets[0].actor?.uuid===actor.uuid))
    throw Error("Select exactly one other target for this spell attack.");
  if (spell.traits.has("attack") && !spell.isAttack)
    throw Error("This spell’s Attack activity needs native adjudication.");
  const rule=spellTargetRule(spell.system.target?.value);
  if (!spell.system.area && rule.max && targets.length>rule.max)
    throw Error(`The native spell allows at most ${rule.max} targets.`);
  if (!spell.system.area || spell.isAttack) for (const target of targets) {
    if (!targetAllowed(caster,target,rule)) throw Error("The selected creature is not an eligible spell target.");
    verifyTarget(caster,target,spell);
  }
  return {...choice,caster,actor,targets,combat,attacks,attack:spell.isAttack};
}

export function matchesCastCard(message,plan,userId) {
  const flags=message.flags?.pf2e;
  return message.author?.id===userId && message.speaker?.scene===plan.caster.parent.id &&
    message.speaker?.token===plan.caster.id && message.speaker?.actor===plan.actor.id &&
    flags?.casting?.id===plan.entry.id && flags.origin?.uuid===plan.base.uuid &&
    flags.origin.castRank===plan.rank && flags.origin.rollOptions?.includes(castOption) &&
    JSON.stringify(flags.origin.variant?.overlays ?? [])===JSON.stringify(plan.overlays ?? []);
}

function currentResource(plan) {
  return spellResource(plan.actor.items.get(plan.entry.id),plan.actor.items.get(plan.base.id),plan.rank,plan.slot);
}

async function nativeCard(plan,key) {
  const cards=[];
  const pre=Hooks.on("preCreateChatMessage",(message,_data,_options,user)=>{
    if (user===game.user.id && matchesCastCard(message,plan,user)) message.updateSource({
      [`flags.${MODULE}.spellCast`]:{key,attack:plan.attack},
    });
  });
  const created=Hooks.on("createChatMessage",message=>{
    if (message.getFlag(MODULE,"spellCast")?.key===key) cards.push(message);
  });
  try {await plan.entry.cast(plan.spell,{rank:plan.rank,slotId:plan.slot});}
  finally {
    Hooks.off("preCreateChatMessage",pre);
    Hooks.off("createChatMessage",created);
  }
  const after=currentResource(plan);
  if (cards.length!==1 || after?.kind!==plan.resource.kind || after.value!==plan.resource.value-plan.resource.cost)
    throw Error("Verify the native spell card and casting resource before resuming.");
  return cards[0];
}

async function nativeAttack(plan,key,card) {
  const [target]=plan.targets;
  const marker=`circe:spell-attack:${key}`;
  const matches=[];
  const attackNumber=Math.min(3,plan.attacks+1);
  const listener=Hooks.on("createChatMessage",message=>{
    const context=message.flags.pf2e?.context;
    if (message.author?.id===game.user.id && context?.type==="attack-roll" && context.action==="cast-a-spell" &&
        !context.isReroll && context.options?.includes(marker) && context.origin?.token===plan.caster.uuid &&
        context.target?.token===target.uuid && Number.isFinite(context.dc?.value) && message.rolls?.length===1) matches.push(message);
  });
  let roll;
  try {
    roll=await plan.spell.rollAttack(nativeRollEvent(!plan.tactical && game.user.settings?.showCheckDialogs,card.blind),attackNumber,{
      token:plan.caster,target:target.actor,extraRollOptions:[marker],
      ...(card.blind ? {messageMode:"blind"} : card.whisper?.length ? {messageMode:"gm"} : {}),
    });
  } finally {Hooks.off("createChatMessage",listener);}
  if (!Number.isInteger(roll?.degreeOfSuccess) || roll.degreeOfSuccess<0 || roll.degreeOfSuccess>3 ||
      !Number.isFinite(roll.total) || matches.length!==1) throw Error("The spell was cast. Match or finish its attack roll in native Foundry.");
  return {degree:roll.degreeOfSuccess,total:roll.total,dc:matches[0].flags.pf2e.context.dc.value,attackMessage:matches[0].id,
    private:matches[0].blind || Boolean(matches[0].whisper?.length)};
}

export function executeSpell(plan,id,stillValid) {
  const key=`spell:${id}`;
  return vitalityOperation(plan.actor,key,`Cast ${plan.name}`,async state=>{
    if (!stillValid() || JSON.stringify(currentResource(plan))!==JSON.stringify(plan.resource))
      throw Error("The caster, targets, turn, or selected spell resource changed.");
    const card=await nativeCard(plan,key);
    state.receipts[key].nativeCard=card.id;
    await plan.actor.setFlag(MODULE,"vitality",JSON.stringify(state));
    if (!stillValid()) throw Error("The spell was cast. Its targeting changed before resolution.");
    const attack=plan.attack ? await nativeAttack(plan,key,card) : {};
    const turn=encounterTurn(plan.combat);
    return {spellMessage:card.id,rank:plan.rank,resource:plan.resource.kind,
      ...attack,private:attack.private || card.blind || Boolean(card.whisper?.length),
      resolution:{casterPosition:tokenAnchor(plan.caster),combat:plan.combat?.id ?? null,
        round:turn?.round ?? null,sustained:plan.spell.system.duration?.sustained===true,
        targets:plan.spell.system.area && !plan.attack ? [] : snapshotSpellTargets(plan.caster,plan.targets)}};
  });
}

export function bindSpellCards() {
  Hooks.on("renderChatMessageHTML",(message,html)=>{
    if (!message.getFlag(MODULE,"spellCast")?.attack) return;
    html.querySelectorAll('[data-action="spell-attack"],[data-action="spell-attack-2"],[data-action="spell-attack-3"]')
      .forEach(element=>element.remove());
  });
}
