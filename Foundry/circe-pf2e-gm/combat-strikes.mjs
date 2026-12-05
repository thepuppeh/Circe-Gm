import { tokenAnchor } from "./combat-actions.mjs";

export const attackMarker = id => `circe:strike:${id}`;
export const degrees = ["Critical failure", "Failure", "Success", "Critical success"];

function requireRule(condition, message) {
  if (!condition) throw new Error(message);
}

export function preparedStrikes(actor) {
  if (!["character", "npc"].includes(actor?.type)) return [];
  return (actor.system?.actions ?? []).flatMap(action => [action, ...action.altUsages ?? []]).filter(action =>
    action.type === "strike" && action.ready && action.canAttack !== false && action.item &&
    ["weapon", "melee"].includes(action.item.type) && typeof action.variants?.[0]?.roll === "function"
  ).map(action => ({
    action,
    item: action.item,
    key: JSON.stringify([action.item.id, action.item.slug, action.item.altUsageType ?? null,
      Boolean(action.item.isRanged), Boolean(action.item.isThrown)]),
  }));
}

export function strikeVariant(strike, count) {
  const variants = strike.action.variants;
  // A native NPC attack can explicitly opt out of MAP.
  const index = variants.length === 1 ? 0 : Math.min(Math.max(count, 0), 2);
  return { index, variant: variants[index] };
}

function ammoUnits(ammo) {
  return ammo?.uses?.max > 1 ? ammo.uses.value : ammo?.quantity ?? 0;
}

function ammunitionWeapon(strike) {
  const item = strike?.item;
  return item?.type === "melee" && item.isRanged ? item.linkedWeapon : item;
}

export function ammunition(strike) {
  const item = ammunitionWeapon(strike);
  if (!item) return { expend: 0 };
  if (item.type !== "weapon" || !item.isRanged || item.system?.ammo?.builtIn) return { expend: 0 };
  const expend = item.system?.expend ?? 0;
  if (!expend) return { expend: 0 };
  const ammo = item.ammo;
  return { expend, ammo, units: ammoUnits(ammo), loaded: Number(item.system.ammo?.capacity) > 0, weapon:item };
}

export function reloadOptions(strike, actor) {
  const item = ammunitionWeapon(strike);
  if (strike?.item.type === "melee" && !item?.isEquipped) return null;
  const cost = Number(item?.reload);
  const capacity = Number(item?.system?.ammo?.capacity);
  if (!item?.isRanged || item.type !== "weapon" || typeof item.attach !== "function" ||
      !Number.isInteger(cost) || cost < 1 || cost > 3 || !Number.isInteger(capacity) || capacity < 1 ||
      item.traits?.has("repeating") || item.system.ammo?.builtIn) return null;
  const loaded = Array.from(item.subitems ?? []).filter(ammo => ammo.isAmmoFor?.(item))
    .reduce((sum, ammo) => sum + (ammoUnits(ammo) ? ammo.quantity : 0), 0);
  const choices = Array.from(actor.inventory ?? []).filter(ammo => ammo.isAmmoFor?.(item) && !ammo.isStowed &&
    !ammo.isMagazine && ammoUnits(ammo) > 0 && !ammo.parentItem);
  return { item, cost, loaded, capacity, choices, hands: actor.handsFree > 0 || item.handsHeld >= 2 };
}

export function prepareStrike({ combat, combatant, target, key, count, scene }) {
  const actor = combatant?.actor;
  const origin = combatant?.token;
  requireRule(actor && origin?.object && origin.parent === scene, "Select a combatant with a token on the viewed scene.");
  requireRule(target?.actor && target.object && target.parent === scene && target.uuid !== origin.uuid &&
    target.actor.uuid !== actor.uuid && !target.hidden && !(target.actor.statuses?.has("dead") ?? target.actor.isDead),
    "Target a different, visible, living token on this scene.");
  requireRule(!origin.object.isAnimating && !target.object.isAnimating,
    "Wait for the attacker and target to finish moving.");
  // Native PF2e selects the first controlled token for a linked actor, or the
  // first on the active scene. Verify its choice rather than retargeting the user.
  const candidates = actor.getActiveTokens?.(true, true);
  const nativeOrigin = candidates?.find(token => token.object?.controlled) ?? candidates?.[0];
  requireRule(nativeOrigin?.uuid === origin.uuid, "Control this combatant’s token so PF2e uses the correct attacker.");
  requireRule(!["concealed", "hidden", "undetected", "unnoticed"].some(slug => target.actor.hasCondition?.(slug)) &&
    !actor.hasCondition?.("blinded") && origin.level === target.level,
    "Resolve special visibility or a required flat check in Foundry before recording this attack.");
  requireRule(Number.isFinite(target.actor.getStatistic?.("armor")?.dc?.value), "PF2e could not verify the target’s AC.");
  requireRule(combat.combatants.get(combatant.id) === combatant, "The attacker is no longer in this encounter.");
  const strike = preparedStrikes(actor).find(candidate => candidate.key === key);
  requireRule(strike, "That Strike is no longer ready on the PF2e sheet.");
  const { item } = strike;
  requireRule(!item.traits?.has("splash"), "Resolve splash attacks in Foundry and record the attack activity here.");
  const ranged = Boolean(item.isRanged);
  const reach = ranged ? null : actor.getReach?.({ action: "attack", weapon: item });
  const distance = origin.object.distanceTo?.(target.object, ranged ? {} : { reach });
  const max = ranged ? item.range?.max : reach;
  requireRule(Number.isFinite(distance) && distance >= 0 && Number.isFinite(max) && max > 0,
    "PF2e could not verify distance, range or reach.");
  requireRule(distance <= max, ranged ? `Target is out of range (${distance} ft, maximum ${max} ft).`
    : `Target is beyond melee reach (${distance} ft, reach ${max} ft).`);
  if (ranged && item.type === "melee" && item.linkedWeapon) {
    requireRule(item.linkedWeapon.isEquipped && item.linkedWeapon.handsHeld > 0,
      "The NPC’s linked ranged weapon is not held.");
  }
  const ammo = ammunition(strike);
  requireRule(ammo.expend <= ammo.units || !ammo.expend, ammo.loaded || Number(item.reload) > 0
    ? "This weapon needs compatible loaded ammunition. Reload before firing." : "Select compatible ammunition on the PF2e sheet.");
  requireRule(!ammo.ammo || ammo.ammo.isAmmoFor?.(ammo.weapon) !== false, "The selected ammunition is incompatible.");
  const { index, variant } = strikeVariant(strike, count);
  requireRule(variant, "PF2e did not prepare a Strike with this multiple attack penalty.");
  return {
    ...strike, variant, index, origin, target, ammo, distance, ranged,
    originPosition: tokenAnchor(origin), targetPosition: tokenAnchor(target), targetActor: target.actor.uuid,
  };
}

export function matchesStrikeMessage(message, strike, id, userId) {
  const context = message?.flags?.pf2e?.context;
  return message?.author?.id === userId && context?.type === "attack-roll" && context.action === "strike" &&
    !context.isReroll && context.options?.includes(attackMarker(id)) &&
    context.origin?.token === strike.origin.uuid && context.target?.token === strike.target.uuid &&
    Number.isFinite(context.dc?.value) && message.rolls?.length === 1;
}

export function nativeRollEvent(showDialog, secret = false) {
  // Native check/damage code treats Shift as an inversion of the user's dialog preference.
  return { shiftKey: Boolean(showDialog), ctrlKey: secret, metaKey: false };
}

export async function rollStrike(strike, id) {
  const { variant, target } = strike;
  const messages = [];
  const listener = Hooks.on("createChatMessage", message => {
    if (matchesStrikeMessage(message, strike, id, game.user.id)) messages.push(message);
  });
  try {
    const roll = await variant.roll({
      target: target.object, altUsage: strike.item.altUsageType, event: nativeRollEvent(game.user.settings?.showCheckDialogs),
      options: [attackMarker(id)], createMessage: true,
    });
    if (!roll && !messages.length) return null;
    requireRule(messages.length === 1 && roll, "The native Strike could not be matched to the intended tokens. Review Foundry chat.");
    const message = messages[0];
    const degree = roll.degreeOfSuccess ?? roll.options?.degreeOfSuccess;
    requireRule(Number.isInteger(degree) && degree >= 0 && degree <= 3 && Number.isFinite(roll.total),
      "PF2e did not return a verified attack result.");
    // NPC statblock Strikes don't consume physical ammunition. An explicitly
    // linked native weapon does, using PF2e's item mutation after a verified roll.
    const { ammo } = strike;
    if (strike.item.type === "melee" && ammo?.expend) {
      const {weapon, units, expend, ammo:supply} = ammo;
      requireRule(weapon.ammo?.id === supply.id && ammoUnits(weapon.ammo) === units &&
        typeof weapon.consumeAmmo === "function", "The NPC’s ammunition changed during the Strike.");
      await weapon.consumeAmmo();
      const remaining = (supply.parentItem ? weapon.subitems : weapon.actor.items).get(supply.id);
      requireRule(ammoUnits(remaining) === units - expend, "Foundry did not verify NPC ammunition consumption.");
    }
    return { roll, message, degree, dc: message.flags.pf2e.context.dc.value };
  } finally {
    Hooks.off("createChatMessage", listener);
  }
}

export async function dealStrikeDamage(strike, attack, targetStillValid, applyNative) {
  const verifyTarget = () => requireRule(targetStillValid(),
    "The encounter or target changed after the Strike. Review before applying damage.");
  verifyTarget();
  const critical = attack.degree === 3;
  const rollDamage = critical ? strike.action.critical : strike.action.damage;
  requireRule(typeof rollDamage === "function" && strike.item.dealsDamage !== false, "This Strike has no supported damage roll.");
  const context = attack.message.flags.pf2e.context;
  const outcome = critical ? "criticalSuccess" : "success";
  const roll = await rollDamage({
    target: strike.target.object, mapIncreases: strike.index, checkContext: context, createMessage: false,
    event: nativeRollEvent(game.user.settings?.showDamageDialogs, Boolean(attack.message.blind)),
  });
  requireRule(Number.isFinite(roll?.total) && typeof roll.instances?.[Symbol.iterator] === "function",
    "PF2e did not return a typed damage roll.");
  verifyTarget();
  const actor = strike.target.actor;
  requireRule(actor && typeof actor.applyDamage === "function" && Number.isFinite(actor.system.attributes?.hp?.value),
    "The target cannot receive verified PF2e damage.");
  // Preserve typed damage and native IWR. Convert the attack's self roll
  // options into origin options, mirroring PF2e's native damage-card path.
  const relevant = (context.options ?? []).filter(option => !/^(?:self|target):/.test(option));
  const origin = (context.options ?? []).filter(option => option.startsWith("self:"))
    .map(option => option.replace(/^self:/, "origin:"));
  const rollOptions = new Set([...relevant, ...origin, ...(actor.getSelfRollOptions?.() ?? [])]);
  const params={damage:roll,token:strike.target,item:strike.item,rollOptions,outcome};
  if (applyNative) return {rolled:roll.total,...await applyNative(actor,params)};
  const before = actor.system.attributes.hp.value;
  const temporary = actor.system.attributes.hp.temp ?? 0;
  await actor.applyDamage(params);
  return {
    rolled: roll.total, hpLost: before - actor.system.attributes.hp.value,
    tempLost: temporary - (actor.system.attributes.hp.temp ?? 0),
  };
}
