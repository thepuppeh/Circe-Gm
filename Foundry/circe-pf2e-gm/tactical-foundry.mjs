// SPDX-License-Identifier: AGPL-3.0-only
import { ammunition, prepareStrike, preparedStrikes, reloadOptions, strikeVariant } from "./combat-strikes.mjs";
import { actorConditions, mayAct, reactionItems, validateMovement } from "./combat-actions.mjs";
import { behavior, moraleState, rankOptions } from "./tactical-npc.mjs";
import { cachedCreatureTactics } from "./creature-profiles.mjs";
import { cannotFight, combatantHealth, resolutionState } from "./encounter-resolution.mjs";
import { activityRestriction, canStand } from "./conditions.mjs";
import { npcSpellOptions } from "./tactical-spells.mjs";

const hiddenConditions = ["hidden", "undetected", "unnoticed", "concealed"];
const steps = [[-1, 0], [1, 0], [0, -1], [0, 1], [-1, -1], [-1, 1], [1, -1], [1, 1]];
const pointKey = ({x, y}) => x + ":" + y;

function hasLine(origin, target, from) {
  const end = target.document.getCenterPoint();
  return !origin.checkCollision(end, {origin: from, type: "move"}) &&
    !origin.checkCollision(end, {origin: from, type: "sight"});
}

function roomFor(token, point, canvas) {
  const {size} = canvas.scene.grid;
  const {width, height} = token;
  const room = canvas.dimensions.sceneRect;
  if (!room.contains(point.x + 1, point.y + 1) ||
      !room.contains(point.x + width * size - 1, point.y + height * size - 1)) return false;
  return !canvas.tokens.placeables.some(({document: other}) =>
    other !== token && other.level === token.level && other.elevation === token.elevation &&
    point.x < other.x + other.width * size && point.x + width * size > other.x &&
    point.y < other.y + other.height * size && point.y + height * size > other.y);
}

export function measureTacticalPath(token, path, context, entry, kind, canvas) {
  const placeable = token.object;
  const original = placeable && token.toObject();
  if (!original || placeable.isAnimating || !canvas.scene.grid.isSquare || token.movementAction !== "walk" ||
      original.elevation !== canvas.level?.elevation.base || !path.length) return null;
  let previous = original;
  const {size} = canvas.scene.grid;
  for (const point of path) {
    const dx = point.x - previous.x;
    const dy = point.y - previous.y;
    if (![dx,dy].every(value => value === 0 || Math.abs(value) === size) || (!dx && !dy) ||
        !roomFor(token, point, canvas) ||
        (dx && dy && (!roomFor(token, {x:point.x,y:previous.y}, canvas) ||
          !roomFor(token, {x:previous.x,y:point.y}, canvas)))) return null;
    previous = point;
  }
  const route = [original, ...path.map(point => ({...point, action:"walk"}))];
  const history = [...(token.movementHistory ?? [])];
  const last = history.at(-1);
  if (!last || !token.constructor.arePositionsEqual(last,original)) {
    history.push({...original, action:last ? "displace" : "walk", cost:0});
  }
  // Foundry carries alternating diagonal measurements across moves. Use
  // its recorded history for parity and price only this activity's suffix.
  const terrain = placeable.createTerrainMovementPath(route, {preview:false});
  const [constrained, blocked] = placeable.constrainMovementPath(terrain, {preview:false, history});
  if (blocked || pointKey(constrained.at(-1)) !== pointKey(path.at(-1))) return null;
  const measuredHistory = history.filter(waypoint=>!waypoint.intermediate);
  const measuredPath = token.measureMovementPath([...measuredHistory,...constrained.slice(1)]).waypoints;
  const distance = measuredPath.at(-1).distance - measuredPath[measuredHistory.length-1].distance;
  const fullPath = token.getCompleteMovementPath(constrained).slice(1);
  const costs = placeable.measureMovementPath([...history,...fullPath], {preview:false}).waypoints;
  const cost = costs.slice(history.length).reduce((total,waypoint)=>total+waypoint.backward.cost,0);
  try {
    validateMovement({...entry, movement:{kind, limit:kind === "step" ? 5 : context.speed,
      anchor:context.anchor, used:0}}, context, {distance,cost});
    return {distance,cost};
  } catch {
    return null;
  }
}

function routes(context, entry, token, canvas, mayStride, mayStep) {
  const {x,y} = token.toObject();
  const {size, distance} = canvas.scene.grid;
  const maxSteps = Math.min(7, Math.floor(context.speed / distance));
  const open = [{x,y,path:[],cost:0}];
  const best = new Map([[pointKey({x,y}),0]]);
  const found = [];
  for (let explored = 0; open.length && explored < 90; explored++) {
    open.sort((a,b) => a.cost - b.cost);
    const here = open.shift();
    if (here.path.length >= maxSteps) continue;
    for (const [dx,dy] of steps) {
      const point = {x:here.x + dx * size, y:here.y + dy * size};
      const key = pointKey(point);
      const path = [...here.path, point];
      if (path.length === 1 && mayStep) {
        const step = measureTacticalPath(token,path,context,entry,"step",canvas);
        if (step) found.push({point,path,kind:"step",travelCost:step.cost,distance:step.distance});
      }
      if (!mayStride || (best.has(key) && best.get(key) <= here.cost + distance)) continue;
      const stride = measureTacticalPath(token,path,context,entry,"stride",canvas);
      if (!stride || stride.cost >= (best.get(key) ?? Infinity)) continue;
      best.set(key,stride.cost);
      const option = {point,path,kind:"stride",travelCost:stride.cost,distance:stride.distance};
      found.push(option);
      open.push({...point,path,cost:stride.cost});
    }
  }
  return found;
}

function foesAndAllies(combat, combatant, canvas) {
  const alliance = combatant.actor.alliance;
  const origin = combatant.token;
  const teams = {foes:[],allies:[]};
  const resolution = resolutionState(combat);
  if (!["party","opposition"].includes(alliance) || combatant.actor.hasCondition("blinded")) return teams;
  for (const other of combat.combatants) {
    const token = other.token;
    if (other === combatant || !token?.object || token.hidden || other.hidden || cannotFight(other,resolution) ||
        token.actor === combatant.actor || token.parent !== canvas.scene || token.level !== origin.level ||
        token.elevation !== origin.elevation || !other.actor || other.actor.isDead ||
        hiddenConditions.some(slug => other.actor.hasCondition?.(slug))) continue;
    if (other.actor.alliance === alliance && hasLine(origin.object, token.object)) teams.allies.push(token);
    else if (["party","opposition"].includes(other.actor.alliance) && hasLine(origin.object, token.object)) teams.foes.push(token);
  }
  return teams;
}

export function hasTacticalTarget(combat, combatant, target, canvas) {
  return foesAndAllies(combat,combatant,canvas).foes.some(token=>token === target);
}

export async function tacticalOptions(combat, context, ledger, canvas, profile) {
  const {combatant, token, conditions, speed} = context;
  const entry = ledger.entries[combatant.id];
  if (!entry || !token?.object || token.object.isAnimating || entry.round !== context.turn?.round || !mayAct(entry,conditions)) return [];
  const help = (kind,label,reason) => [{kind:"adjudicate",id:"condition:"+kind,label,reason,score:100}];
  if (conditions.confused) return help("confused","Adjudicate Confused",activityRestriction(conditions,"strike"));
  if (conditions.blinded) return help("blinded","Adjudicate Blinded",activityRestriction(conditions,"strike"));
  if (conditions.restrained) return help("restrained","Resolve Escape","Restrained prevents ordinary attacks and movement. Confirm the source and use the native Escape activity.");
  const {foes,allies} = foesAndAllies(combat,combatant,canvas);
  const actor = combatant.actor;
  const lore = profile === "native" ? cachedCreatureTactics(actor)?.profile : null;
  const policy = ledger.quickened[combatant.id];
  const canPay = kind => entry.normal > 0 || (entry.extra > 0 &&
    (policy === "any" || policy === kind || (policy === "move" && ["stride","step"].includes(kind))));
  const options = [];
  const strikes = preparedStrikes(actor);
  const ranged = strikes.filter(strike=>strike.item.isRanged && strike.item.range?.max);
  const meleeReach = Math.max(0, ...strikes.filter(strike=>!strike.item.isRanged)
    .map(strike=>actor.getReach({action:"attack",weapon:strike.item})));
  const usableRanged = ranged.filter(strike => {
    const linked = strike.item.type === "melee" && strike.item.linkedWeapon;
    if (linked && (!linked.isEquipped || !(linked.handsHeld > 0))) return false;
    const ammo = ammunition(strike);
    const reload = reloadOptions(strike,actor);
    return ammo.expend === 0 || ammo.units >= ammo.expend || (reload?.hands && reload.choices.length);
  });
  const distances = foes.map(enemy=>token.object.distanceTo(enemy.object));
  const fallen = Array.from(combat.combatants).filter(member=>
    member !== combatant && !member.hidden && member.token?.object && !member.token.hidden &&
    member.actor?.alliance===actor.alliance && member.token.level===token.level &&
    member.token.elevation===token.elevation && !hiddenConditions.some(slug=>member.actor.hasCondition?.(slug)) &&
    hasLine(token.object,member.token.object) && ["dying","unconscious","down"].includes(combatantHealth(member).state));
  const threatenedAllies = new Set(foes.filter(foe=>fallen.some(member=>foe.object.distanceTo(member.token.object)<=5)));
  const nearest = Math.min(...distances);
  const holdRange = usableRanged.some(strike =>
    nearest <= (strike.item.range.increment ?? strike.item.range.max));
  const threatened = nearest <= 5;
  for (const strike of strikes) {
    const variant = strikeVariant(strike,entry.attacks ?? 0).variant;
    if (canPay("strike") && variant && !activityRestriction(conditions,"strike")) for (const target of foes) {
      try {
        const checked = prepareStrike({combat, combatant, target, key:strike.key,
          count:entry.attacks ?? 0, scene:canvas.scene});
        const allyPressure = allies.filter(ally=>ally.object.distanceTo(target.object) <= 5).length;
        const increment = strike.item.range?.increment;
        const rangePenalty = increment ? Math.max(0, Math.ceil(checked.distance/increment)-1) * 2 : 0;
        options.push({kind:"strike", id:"strike:"+strike.key+":"+target.id, key:strike.key,
          target, label:strike.action.label, distance:checked.distance, ranged:checked.ranged, threatened, allyPressure,
          threatensAlly:threatenedAllies.has(target),
          vulnerable:["prone","grabbed","restrained"].some(slug=>target.actor.hasCondition?.(slug)),
          modifier:(strike.action.totalModifier ?? 0)+(variant.penalty ?? 0)-rangePenalty});
      } catch {
        // This pair cannot use the same validated Strike the GM panel would use.
      }
    }
    const supply = reloadOptions(strike,actor);
    if (!activityRestriction(conditions,"reload") && supply?.hands && supply.choices.length && !supply.loaded && entry.normal >= supply.cost &&
        foes.some((_,i)=>distances[i] <= strike.item.range?.max)) {
      options.push({kind:"reload", id:"reload:"+strike.key, key:strike.key, ammo:supply.choices[0].id,
        label:supply.item.name, cost:supply.cost, threatened});
    }
  }
  const mayStep = canPay("step") && speed >= 10 && !activityRestriction(conditions,"step");
  const mayStride = canPay("stride") && speed > 0 && !activityRestriction(conditions,"stride");
  const spells=await npcSpellOptions(combat,context,entry,foes,[...allies,...fallen.map(member=>member.token)]);
  options.push(...spells.options);
  const spellRange=Math.max(0,...spells.reach);
  const hasOffensiveSpell=spells.options.some(option=>option.kind==="spell" && option.purpose==="offense");
  if (foes.length && (mayStep || mayStride) && canvas.scene.grid.isSquare) {
    const desiredRange = {far:40,mixed:25,close:15}[lore?.distance] ?? 25;
    const effectiveRange = usableRanged.length
      ? Math.max(10, Math.min(desiredRange, ...usableRanged.map(s => s.item.range.increment ?? desiredRange))) : Math.max(meleeReach || 5,spellRange);
    for (const route of routes(context,entry,token,canvas,mayStride,mayStep)) {
      if (entry.tacticalVisited?.includes(pointKey(route.point))) continue;
      const from = token.getCenterPoint(route.point);
      const after = foes.filter(enemy=>hasLine(token.object,enemy.object,from)).map(enemy=>{
        // Hypothetical spacing only ranks paths. Actual Strike legality is re-measured after moving.
        const center = enemy.getCenterPoint();
        return canvas.grid.measurePath([from,center]).distance;
      });
      const afterDistance = Math.min(...after);
      const safety = (Number.isFinite(afterDistance) ? afterDistance : nearest+10)-nearest;
      options.push({...route, id:route.kind+":"+pointKey(route.point), progress:nearest-afterDistance,
        afterDistance, safety, threatened, entersReach:afterDistance<=effectiveRange,
        holdRange:holdRange || hasOffensiveSpell,
        opensSpell:spellRange>0 && !hasOffensiveSpell && afterDistance<=spellRange,
        keepDistance:usableRanged.length > 0 && meleeReach < 10 && threatened && afterDistance <= effectiveRange,
        exposed:afterDistance<=5});
    }
  }
  const hp=actor.system.attributes.hp;
  const health=hp?.max>0 ? hp.value/hp.max : 1;
  const frightened=conditions.frightened ?? 0;
  const fearless=Boolean(actor.traits?.has("mindless") || actor.system.attributes.immunities?.some(item=>item.type==="frightened"));
  const casualties=Array.from(combat.combatants).filter(member=>
    member !== combatant && !member.hidden && member.token?.object && !member.token.hidden &&
    member.actor?.alliance===actor.alliance && (fallen.includes(member) || member.isDefeated || combatantHealth(member).state==="dead") &&
    member.token.level===token.level && hasLine(token.object,member.token.object)).length;
  const wounded=allies.filter(ally=>{
    const allyHp=ally.actor.system.attributes.hp;
    return allyHp?.max>0 && allyHp.value/allyHp.max<=.5;
  }).length;
  const leader=Math.max(0,...allies.filter(ally=>token.object.distanceTo(ally.object)<=30)
    .map(ally=>cachedCreatureTactics(ally.actor)?.profile.leadership ?? 0));
  const morale=moraleState(lore,{hp:health,frightened,casualties,wounded,allies:allies.length,foes:foes.length,leader,fearless});
  const preference = behavior(profile,actor.system.abilities?.int?.mod ?? lore?.intelligence);
  const ranked = rankOptions(options,preference,{
    hp:health, frightened, actions:entry.normal+entry.extra, lore, morale, fearless,
  });
  if (conditions.prone && entry.normal>0 && !activityRestriction(conditions,"stand")) {
    if (!canStand(actor)) return help("prone","Review the source of Prone","This condition is granted or has multiple sources. Use the native sheet to resolve it.");
    ranked.unshift({kind:"stand",id:"stand",score:85,cost:1});
  }
  if (!ranked.length && foes.length && conditions.grabbed) {
    return help("grabbed","Review Escape or Reload","Check the actual grab source and any required flat check in PF2e.");
  }
  const capableOfNegotiating = (lore?.intelligence ?? actor.system.abilities?.int?.mod ?? -4) > -4 &&
    actor.alliance === "opposition" && !combatant.hidden && !token.hidden;
  if (capableOfNegotiating && morale.retreat && morale.resolve < .22 && !fearless &&
      preference !== "bold" && preference !== "instinctive" &&
      foes.some(foe=>foe.actor.type === "character" && foe.actor.alliance === "party") &&
      !ranked.some(option=>option.withdrawing)) {
    ranked.unshift({kind:"surrender",id:"surrender",score:90});
  }
  return ranked;
}

export function reactiveThreats(combat, context, ledger, canvas, option) {
  if (!(["stride","stand","reload","medicine","healing-consumable","spell"].includes(option.kind) ||
      (option.kind === "strike" && option.ranged)) || (option.kind==="spell" && option.manipulate===false)) return [];
  const {token, combatant} = context;
  const threats=[];
  const resolution=resolutionState(combat);
  for (const foe of combat.combatants) {
    const entry = ledger.entries[foe.id];
    const other = foe.token;
    if (!entry?.reaction || !other?.object || other.hidden || foe.hidden || cannotFight(foe,resolution) ||
        !foe.actor || foe.actor.isDead || foe.actor.alliance === combatant.actor.alliance ||
        !["party","opposition"].includes(foe.actor.alliance) || other.level !== token.level ||
        other.elevation !== token.elevation || !mayAct(entry,actorConditions(foe.actor)) || activityRestriction(actorConditions(foe.actor),"reaction") ||
        !reactionItems(foe.actor).some(item=>["reactive-strike","attack-of-opportunity"].includes(item.slug))) continue;
    const reach = Math.max(0,...preparedStrikes(foe.actor).filter(strike=>!strike.item.isRanged)
      .map(strike=>foe.actor.getReach({action:"attack",weapon:strike.item})));
    if (!reach) continue;
    const atStart = other.object.distanceTo(token.object,{reach}) <= reach && hasLine(other.object,token.object);
    const later = !atStart && option.kind === "stride" && option.path.slice(0,-1).some(point => {
      const from = other.getCenterPoint();
      const to = token.getCenterPoint(point);
      return canvas.grid.measurePath([from,to]).distance <= reach &&
        !other.object.checkCollision(to,{type:"move"});
    });
    if (atStart || later) threats.push({member:foe,atStart});
  }
  return threats;
}
