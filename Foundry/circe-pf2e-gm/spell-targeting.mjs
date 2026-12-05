// SPDX-License-Identifier: AGPL-3.0-only
import {conditionActive} from "./conditions.mjs";
import {tokenAnchor} from "./combat-actions.mjs";

const hidden=["hidden","undetected","unnoticed","concealed"];
const counts={one:1,two:2,three:3,four:4,five:5,six:6};
const quantity="(\\d+|one|two|three|four|five|six)";
const areaTypes={burst:"circle",cone:"cone",line:"line",emanation:"emanation"};

export function spellTargetRule(value) {
  const text=String(value ?? "").trim().toLowerCase();
  if (text==="you" || text==="self") return {self:true,max:1};
  if (!text || text==="—") return {};
  const match=new RegExp(`^(?:up to )?${quantity}(?: or ${quantity})? ((?:(?:willing|living|undead) )*)(creatures?|all(?:y|ies)|enem(?:y|ies))$`).exec(text);
  if (match) {
    const number=match[2] ?? match[1];
    return {max:counts[number] ?? Number(number),alliance:match[4].startsWith("all") ? "allies" :
      match[4].startsWith("enem") ? "enemies" : null,living:match[3].includes("living"),undead:match[3].includes("undead"),
      review:match[3].includes("willing"),willing:match[3].includes("willing")};
  }
  const undead=new RegExp(`^(?:up to )?${quantity} (willing )?undead$`).exec(text);
  if (undead) return {max:counts[undead[1]] ?? Number(undead[1]),undead:true,
    review:Boolean(undead[2]),willing:Boolean(undead[2])};
  const alternatives=text.includes(" or ") ? text.split(" or ").map(spellTargetRule) : [];
  if (alternatives.length>1 && alternatives.every(rule=>rule.max===1 && !rule.self && (!rule.review || rule.willing))) {
    const willing=alternatives.some(rule=>rule.willing);
    return {max:1,alternatives,review:willing,willing};
  }
  const all=/^(?:all|each) (creatures?|all(?:y|ies)|enem(?:y|ies))(?: in the area)?$/.exec(text);
  if (all) return {alliance:all[1].startsWith("all") ? "allies" : all[1].startsWith("enem") ? "enemies" : null};
  return {review:true};
}

export function targetAllowed(caster,token,rule) {
  const target=token.actor;
  if (!target?.isOfType?.("creature") || target.statuses?.has("dead") || token.hidden ||
      hidden.some(slug=>conditionActive(target,slug))) return false;
  if (rule.alternatives) return rule.alternatives.some(alternative=>targetAllowed(caster,token,alternative));
  if (rule.self && caster.uuid!==token.uuid) return false;
  const ally=caster.actor.alliance && target.alliance===caster.actor.alliance;
  if (rule.alliance==="allies" && !(ally || caster.uuid===token.uuid)) return false;
  if (rule.alliance==="enemies" && (!caster.actor.alliance || !target.alliance || ally)) return false;
  if (rule.undead && target.modeOfBeing!=="undead") return false;
  if (rule.living && target.modeOfBeing!=="living") return false;
  return true;
}

export function withinSpellRange(caster,target,spell) {
  if (caster.uuid===target.uuid && !spell.isAttack) return true;
  const max=spell.range?.max;
  const distance=caster.object.distanceTo(target.object);
  return caster.parent.grid.isSquare && /^(?:ft|feet)$/i.test(caster.parent.grid.units) &&
    Number.isFinite(max) && max>0 && Number.isFinite(distance) && distance<=max &&
    !caster.object.checkCollision(target.getCenterPoint(),{type:"move",mode:"any"});
}

export function linkedSpellRegions(card) {
  return Array.from(card.token?.parent.regions ?? []).filter(region=>region.flags.pf2e?.messageId===card.id);
}

export function nativeSpellArea(caster,spell,{x,y},rotation=0) {
  const area=spell.system.area;
  const size=area.value/5*caster.parent.grid.size;
  const shapes={
    burst:{type:"circle",x,y,radius:size},
    cone:{type:"cone",x,y,angle:90,radius:size,rotation},
    line:{type:"line",x,y,length:size,width:(area.width ?? 5)/5*caster.parent.grid.size,rotation},
    emanation:{type:"emanation",x,y,radius:size,base:{type:"token",x:caster.x,y:caster.y,
      width:caster.width,height:caster.height,shape:caster.shape}},
  };
  return {name:spell.name,shapes:[shapes[area.type]],levels:canvas.level?.id ? [canvas.level.id] : [],
    flags:{pf2e:{areaShape:area.type,origin:spell.getOriginData()}}};
}

export function spellAreaTargets(card,regionId) {
  const caster=card.token;
  const area=card.item?.system.area;
  const region=typeof regionId==="string" ? linkedSpellRegions(card).find(candidate=>candidate.id===regionId) : regionId;
  const shape=region?.shapes?.[0];
  if (!canvas.ready || canvas.scene!==caster?.parent || !canvas.grid.isSquare || canvas.scene.grid.distance!==5 ||
      !caster.object || caster.object.isAnimating || !area || region?.areaShape!==area.type ||
      region.flags.pf2e.origin?.uuid!==card.item.uuid || region.flags.pf2e.origin?.castRank!==card.item.rank ||
      shape?.type!==areaTypes[area.type] || region.shapes.length!==1 || !region.includedInLevel(caster.level))
    throw Error("Place a matching burst, emanation, cone, or line using the native spell card on this square-grid scene.");
  const pixels=area.value/5*canvas.grid.size;
  const extent=shape.type==="line" ? shape.length : shape.radius;
  if (!Number.isFinite(extent) || Math.abs(extent-pixels)>1 ||
      (shape.type==="line" && Math.abs(shape.width-(area.width ?? 5)/5*canvas.grid.size)>1) ||
      (shape.type==="cone" && shape.angle!==90))
    throw Error("The area does not match the heightened spell’s native size.");
  const point={x:shape.x,y:shape.y};
  const center=caster.getCenterPoint();
  if (area.type==="burst") {
    const max=card.item.range?.max;
    if (!Number.isFinite(max) || canvas.grid.measurePath([center,point]).distance>max ||
        caster.object.checkCollision(point,{type:"move",mode:"any"}))
      throw Error("The spell’s point of origin is outside its range or blocked.");
  } else {
    const size=caster.getSize();
    if (point.x<caster.x || point.x>caster.x+size.width || point.y<caster.y ||
        point.y>caster.y+size.height)
      throw Error("Place the area’s origin on the caster’s occupied space.");
  }
  const coverage=region.getCoverage(canvas.level);
  if (!coverage && area.type!=="emanation") throw Error("PF2e could not measure this area.");
  return Array.from(caster.parent.tokens).filter(token=>token.actor && token.level===caster.level &&
    token.elevation===caster.elevation && (coverage ?
      token.getOccupiedGridSpaceOffsets().some(offset=>coverage.covers(offset)) :
      token.testInsideRegion(region) && !caster.object.checkCollision(token.getCenterPoint(),{type:"move",mode:"any"})));
}

export function snapshotSpellTargets(caster,tokens) {
  const actors=new Set();
  return tokens.map(token=>{
    if (!token.actor || !token.object || token.parent!==caster.parent || token.object.isAnimating ||
        token.level!==caster.level || token.elevation!==caster.elevation || actors.has(token.actor.uuid))
      throw Error("Review targets on another elevation, in motion, or sharing a linked actor.");
    actors.add(token.actor.uuid);
    return {id:token.id,actor:token.actor.uuid,position:tokenAnchor(token)};
  });
}
