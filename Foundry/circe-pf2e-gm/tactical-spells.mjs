// SPDX-License-Identifier: AGPL-3.0-only
import {mayAutomate} from "./tactical-npc.mjs";
import {tokenAnchor} from "./combat-actions.mjs";
import {activityRestriction,conditionActive} from "./conditions.mjs";
import {nativeSpellChoices} from "./spellcasting.mjs";
import {prepareSustain} from "./spell-sustain.mjs";
import {confirmedSpell,inspectSpellTargets,resolveSpellCard} from "./spell-outcomes.mjs";
import {linkedSpellRegions,nativeSpellArea,spellAreaTargets,spellTargetRule,targetAllowed,withinSpellRange} from "./spell-targeting.mjs";

const incapacitated=["unconscious","dying","paralyzed","petrified","confused","blinded","fascinated","stupefied"];

function injured(token) {
  const {value,max}=token.actor.system.attributes.hp;
  return max>0 ? (max-value)/max : 0;
}

function visible(caster,target) {
  return caster===target || !caster.object.checkCollision(target.getCenterPoint(),{type:"sight",mode:"any"});
}

export function spellTactics(spell) {
  const save=spell.system.defense?.save;
  const rule=spellTargetRule(spell.system.target?.value);
  if (spell.damageKinds?.has("healing")) return {kind:"heal",mode:"healing",willing:rule.willing,manual:(rule.review && !rule.willing) ||
    (Boolean(save) && spell.damageKinds.size!==2) || spell.isAttack || spell.system.area && spell.damageKinds.size===2};
  const direct=rule.max===1 && spell.damageKinds?.size===1 && spell.damageKinds.has("damage") &&
    !spell.system.duration?.value && !spell.system.area && Object.keys(spell.system.damage ?? {}).length===1;
  if (spell.isAttack || save || direct)
    return {kind:"offense",mode:"damage",manual:rule.review || (save ? save.basic!==true : false) ||
      !spell.damageKinds?.has("damage") || spell.system.duration?.sustained===true ||
      /@UUID\[Compendium\.pf2e\.(?:conditionitems|spell-effects)\./i.test(spell.system.description?.value)};
  if (rule.self || rule.alliance==="allies" || spell.system.duration?.sustained)
    return {kind:spell.system.duration?.sustained ? "control" : "support",manual:true};
  return null;
}

function healEligible(target,spell) {
  if (injured(target)<.3 || target.actor.isDead) return false;
  const types=Object.values(spell.system.damage ?? {}).map(part=>part.type?.value ?? part.type);
  const actual=types.filter(Boolean);
  return actual.length>0 && actual.every(type=>type==="untyped" ||
    (target.actor.system.attributes.hp.negativeHealing ? type==="void" : type==="vitality"));
}

function placements(caster,spell,foes) {
  const center=caster.getCenterPoint();
  switch (spell.system.area.type) {
  case "emanation": return [nativeSpellArea(caster,spell,center)];
  case "burst": {
    const {size}=caster.parent.grid;
    const nearEdge=Math.floor(spell.system.area.value/5);
    return foes.slice(0,8).flatMap(token=>{
      const aim=token.getCenterPoint();
      const direction=Math.atan2(aim.y-center.y,aim.x-center.x);
      const points=[[0,0],[size,0],[0,size],[size,size],
        [Math.round(Math.cos(direction)*nearEdge)*size,Math.round(Math.sin(direction)*nearEdge)*size]];
      return points.map(([x,y])=>nativeSpellArea(caster,spell,{x:token.x+x,y:token.y+y}));
    });
  }
  case "cone":
  case "line": return Array.from({length:8},(_,i)=>nativeSpellArea(caster,spell,center,i*45));
  default: return [];
  }
}

function areaTargets(caster,spell,data) {
  const region=new CONFIG.Region.documentClass(data,{parent:caster.parent});
  return spellAreaTargets({token:caster,item:spell},region,null);
}

function formation(caster,spell,region,foes) {
  let targets;
  try { targets=areaTargets(caster,spell,region); } catch {return null;}
  const exclude=spell.system.area.type==="emanation";
  const rule=spellTargetRule(spell.system.target?.value);
  const hits=targets.filter(token=>(!exclude || token!==caster) &&
    (!(rule.alliance || rule.living || rule.undead || rule.self) || targetAllowed(caster,token,rule)));
  if (!hits.length || hits.some(token=>!foes.includes(token)) ||
      (rule.max && hits.length>rule.max) || new Set(hits.map(token=>token.actor.uuid)).size!==hits.length) return null;
  return hits;
}

function optionsForChoice(choice,caster,foes,allies,entry,consents) {
  const {spell,cost,rank,resource}=choice;
  const intent=spellTactics(spell);
  if (!choice.available || !intent || cost>entry.normal ||
      spell.traits.has("attack") && !spell.isAttack ||
      spell.traits.has("manipulate") && ["grabbed","restrained"].some(slug=>conditionActive(caster.actor,slug))) return [];
  const id="spell:"+choice.base.id;
  const rule=spellTargetRule(spell.system.target?.value);
  const enemies=foes.filter(target=>targetAllowed(caster,target,rule) && visible(caster,target));
  const friends=[caster,...allies].filter(target=>targetAllowed(caster,target,rule) && visible(caster,target));
  const threatened=foes.some(token=>caster.object.distanceTo(token.object)<=5);
  const base={id,kind:intent.manual ? "adjudicate" : "spell",purpose:intent.kind,mode:intent.mode,manual:intent.manual,
    name:choice.name,key:choice.key,rank,cost,manipulate:spell.traits.has("manipulate"),threatened,
    atWill:!resource.cost,scarce:resource.kind!=="prepared" && resource.cost>0 && resource.value<=resource.cost,
    attacks:spell.isAttack ? entry.attacks : 0};
  const propose=(targets,region)=>{
    const names=targets.map(token=>token.name).join(", ");
    const positions=new Map([caster,...targets].map(token=>[token.uuid,tokenAnchor(token)]));
    return {...base,targets,region,positions,label:choice.name+(names ? " → "+names : ""),
      aim:JSON.stringify([choice.key,Array.from(positions),region?.shapes]),
      affected:targets.length,distance:targets.length ? Math.min(...targets.map(token=>caster.object.distanceTo(token.object))) : 0,
      injury:Math.max(0,...targets.filter(token=>friends.includes(token)).map(injured)),self:targets.includes(caster)};
  };
  if (spell.system.area && !spell.isAttack) {
    if (intent.kind==="offense") return placements(caster,spell,enemies).flatMap(region=>{
      const hits=formation(caster,spell,region,enemies);
      return hits ? [propose(hits,region)] : [];
    });
    const target=friends.filter(token=>healEligible(token,spell)).sort((a,b)=>injured(b)-injured(a))[0];
    return intent.kind==="heal" ? (target ? [{...propose([target]),kind:"adjudicate",manual:true}] : []) :
      foes.length ? [propose([])] : [];
  }
  const inRange=targets=>targets.filter(target=>withinSpellRange(caster,target,spell));
  if (intent.kind==="heal") return inRange(friends.filter(token=>healEligible(token,spell))).map(target=>{
    const option=propose([target]);
    return intent.willing && !consents.has(target) ? {...option,kind:"adjudicate",manual:true} : option;
  });
  if (intent.kind==="offense") {
    const legal=inRange(enemies).sort((a,b)=>caster.object.distanceTo(a.object)-caster.object.distanceTo(b.object));
    if (!legal.length) return [];
    if (!spell.isAttack && rule.max>1 && new Set(legal.map(token=>token.actor.uuid)).size===legal.length)
      return [propose(legal.slice(0,rule.max))];
    return legal.map(target=>propose([target]));
  }
  return foes.length ? inRange(friends).filter(target=>!target.actor.itemTypes.effect.some(effect=>
    effect.system.context?.origin?.item===spell.uuid)).map(target=>propose([target])) : [];
}

export async function npcSpellOptions(combat,context,entry,foes,allies) {
  const {combatant,token,conditions}=context;
  if (!entry.normal || activityRestriction(conditions,"spell") ||
      incapacitated.some(slug=>conditionActive(combatant.actor,slug))) return {options:[],reach:[]};
  const choices=await nativeSpellChoices(combatant.actor);
  if (!choices.length) return {options:[],reach:[]};
  const consents=new Set([token,...allies.filter(ally=>combat.combatants.some(member=>member.token===ally &&
    mayAutomate(member,true,game.settings.get("circe-pf2e-gm","playerActorId"),Array.from(game.users))))]);
  const options=choices.flatMap(choice=>optionsForChoice(choice,token,foes,allies,entry,consents));
  const reach=choices.filter(({spell,available,cost})=>available && cost<entry.normal && spellTactics(spell)?.kind==="offense" &&
    !spellTactics(spell).manual && !spell.system.area && Number.isFinite(spell.range?.max) && spell.range.max>0)
    .map(({spell})=>spell.range.max);
  if (foes.length) for (const card of Array.from(game.messages).reverse()) {
    if (card.speaker.scene!==token.parent.id || card.speaker.token!==token.id || !card.getFlag("circe-pf2e-gm","spellCast")) continue;
    const source=confirmedSpell(card);
    if (!source?.result.resolution.sustained || source.result.resolution.combat!==combat.id) continue;
    try {
      prepareSustain(card,combat,combatant);
      const regions=linkedSpellRegions(card);
      if (regions.length!==1) continue;
      const shape=regions[0].toObject();
      const hits=formation(token,source.spell,shape,foes);
      if (hits) options.push({kind:"sustain",id:"sustain:"+card.id,key:card.id,cost:1,affected:hits.length,
        aim:hits.map(target=>target.uuid).join("|"),label:"Sustain "+source.spell.name,card});
    } catch { /* The native spell or its region expired or no longer gives a safe benefit. */ }
  }
  return {options:options.map(option=>({...option,reason:option.manual ?
    "Review the native spell’s specific targets, save consequences or effects. Circe has not spent its actions or casting resource." : undefined})),reach};
}

export function npcSpellPositions(caster,targets,positions) {
  const scene=caster.parent;
  return scene===canvas.scene && [caster,...targets].every(token=>scene.tokens.get(token.id)===token &&
    token.object && !token.object.isAnimating && tokenAnchor(token)===positions.get(token.uuid));
}

export function validateNpcSpellTargets(option,plan) {
  if (option.targets.some(target=>!visible(plan.caster,target) || target.actor.isDead ||
      !["party","opposition"].includes(target.actor.alliance) ||
      (target.actor.alliance===plan.actor.alliance)!==(option.mode==="healing")))
    throw Error("The spell's visible targets or allegiances changed.");
  if (!option.region) return;
  const hits=formation(plan.caster,plan.spell,option.region,option.targets);
  if (!hits || hits.length!==option.targets.length) throw Error("The spell’s affected area changed before casting.");
}

export async function resolveNpcSpell(option,plan,message,stillValid) {
  const card=game.messages.get(message);
  const source=confirmedSpell(card);
  if (!source || !stillValid())
    throw Error("The confirmed native spell requires GM resolution.");
  validateNpcSpellTargets(option,plan);
  const region=option.region;
  let regionId;
  if (region) {
    const flags={...region.flags,pf2e:{...region.flags.pf2e,messageId:card.id,origin:source.spell.getOriginData()}};
    const [placed]=await plan.caster.parent.createEmbeddedDocuments("Region",[{...region,flags}]);
    regionId=placed?.id;
    if (!regionId) throw Error("Verify the spell’s native region before resolving it.");
  }
  if (!stillValid()) throw Error("The spell was cast, but the turn or targets changed before resolution.");
  const selection={region:regionId,selected:option.targets,kind:option.mode,gmConfirmed:true,
    excludeCaster:source.spell.system.area?.type==="emanation"};
  const expected=option.targets.map(target=>target.id).sort().join("|");
  const actual=inspectSpellTargets(source,selection).map(row=>row.id).sort().join("|");
  if (actual!==expected) throw Error("The spell was cast, but its measured targets changed. Review the native card.");
  return resolveSpellCard(card,selection);
}
