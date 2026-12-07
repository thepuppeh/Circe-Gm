import { encounterState, viewedEncounter } from "./combat.mjs";
import { activityRestriction, canStand, conditionActive } from "./conditions.mjs";
import { showConditions } from "./conditions-ui.mjs";
import { cannotFight, resolutionBlocksActions, resolutionState } from "./encounter-resolution.mjs";
import { bindEncounterResolution, markWithdrawing, offerSurrender, showResolution } from "./encounter-resolution-ui.mjs";
import {
  ACTION_FLAG, actorConditions, applyCommand, encounterTurn, finishOperation, landSpeed, mayAct, newLedger,
  observeTurn, readLedger, reactionItems, remaining, syncStun, tokenAnchor, validateMovement,
} from "./combat-actions.mjs";
import { dealStrikeDamage, degrees, prepareStrike, preparedStrikes, reloadOptions, rollStrike, strikeVariant } from "./combat-strikes.mjs";
import {applyStrikeVitality, encounterVitalityBlocked, renderVitality} from "./vitality-ui.mjs";
import {checkTreatmentReady, executeHealingConsumable, executeMedicine, prepareMedicine} from "./medicine.mjs";
import {showMedicine} from "./medicine-ui.mjs";
import {planHealingConsumable} from "./inventory.mjs";
import {bindSpellCards, executeSpell, prepareSpell} from "./spellcasting.mjs";
import {showSpellcasting, spellContextMatches} from "./spellcasting-ui.mjs";
import {bindSpellResolution,mostRecentSpell,showSpellResolution} from "./spell-outcomes-ui.mjs";
import {executeSustain,prepareSustain} from "./spell-sustain.mjs";
import {npcSpellPositions,resolveNpcSpell,validateNpcSpellTargets} from "./tactical-spells.mjs";

import { hasTacticalTarget, reactiveThreats, measureTacticalPath, tacticalOptions } from "./tactical-foundry.mjs";
import { cachedCreatureTactics, creatureProfileOverride, prepareCreatureTactics } from "./creature-profiles.mjs";
import { reactionFingerprint, reactionStillMatches, remainingOffers } from "./reaction-window.mjs";
import { renderIntervention } from "./gm-intervention.mjs";
import { canAdvanceAutomatically, mayAutomate, tacticalModes, tacticalProfiles } from "./tactical-npc.mjs";

const MODULE = "circe-pf2e-gm";
let panel;
let mechanics = Promise.resolve();
let queued = 0;
const pendingMoves = new Map();
let reposition = null;
let selection = "";
let status = "";
let tacticalTimer;
let tacticalBusy = false;
let tacticalPlanning = false;
let tacticalHold = false;
let tacticalOffer = null;
let tacticalReasoning = [];
let reactionSending = false;
const selectedStrikes = new Map();

function writer() {
  return game.user?.isGM && game.users.activeGM?.id === game.user.id;
}

function read(combat) {
  return readLedger(combat?.getFlag(MODULE, ACTION_FLAG));
}

function notify(error) {
  status = error instanceof Error ? error.message : String(error);
  ui.notifications.warn(status);
  render();
}

function serialize(fn) {
  queued += 1;
  mechanics = mechanics.then(async () => {
    if (writer()) await fn();
  }).catch(notify).finally(() => {
    queued -= 1;
    render();
    scheduleTactics();
  });
  return mechanics;
}

function update(combat, ledger) {
  // A scalar replaces the whole journal, including fields cleared in this transition.
  return combat.setFlag(MODULE, ACTION_FLAG, JSON.stringify(ledger));
}

bindEncounterResolution({ledger:read,moving:()=>tacticalBusy || queued>0 || pendingMoves.size>0});

function getContext(combat, id) {
  const combatant = combat.combatants.get(id);
  const token = combatant?.token;
  const conditions = actorConditions(combatant?.actor);
  if (cannotFight(combatant,resolutionState(combat))) conditions.incapacitated=true;
  return {
    turn: encounterTurn(combat), combatant, token, anchor: tokenAnchor(token),
    conditions, speed: landSpeed(combatant?.actor),
    reactionIds: reactionItems(combatant?.actor).map(item => item.id),
  };
}

function reconcile(combat) {
  if (!writer() || !read(combat)) return;
  const turn = encounterTurn(combat);
  const conditions = actorConditions(combat.combatant?.actor);
  serialize(async () => {
    const ledger = read(combat);
    if (!ledger || viewedEncounter(game) !== combat) return;
    const previousActor = combat.combatants.get(ledger.turn?.id)?.actor;
    let next = observeTurn(ledger, turn, conditions, previousActor && actorConditions(previousActor));
    const entry = next.entries[turn?.id];
    if (next === ledger && entry?.round === turn?.round && turn) {
      next = structuredClone(ledger);
      syncStun(next.entries[turn.id], conditions);
    }
    if (JSON.stringify(next) !== JSON.stringify(ledger)) await update(combat, next);
  });
}

function command(kind, id, fields = {}, observation) {
  const combat = viewedEncounter(game);
  const turn = encounterTurn(combat);
  if (!writer() || !turn) return;
  const sequence = read(combat)?.sequence;
  const request = { ...fields, kind, actor: id, turn: turn.key, sequence,
    id: fields.id ?? foundry.utils.randomID() };
  const pending = serialize(async () => {
    if (viewedEncounter(game) !== combat || !read(combat)) throw new Error("The encounter changed.");
    const context = getContext(combat, id);
    if (!context.combatant) throw new Error("That combatant is no longer in the encounter.");
    const resolution = resolutionState(combat);
    if (resolutionBlocksActions(resolution)) throw Error("Resolve the pending encounter decision first.");
    const ledger = read(combat);
    const next = applyCommand(ledger, request, { ...context, observation });
    if (next !== ledger) await update(combat, next);
    status = "";
  });
  render();
  return pending;
}

function currentTarget() {
  const targets = Array.from(game.user.targets ?? []);
  return targets.length === 1 ? targets[0].document : null;
}

function reactiveStrike(combatant) {
  return reactionItems(combatant.actor).find(item =>
    ["reactive-strike", "attack-of-opportunity"].includes(item.slug));
}

function combatOperation(id, kind, key, details = {}) {
  const combat = viewedEncounter(game);
  const initial = read(combat);
  const stampedTurn = encounterTurn(combat);
  const automatic = details.tactical;
  const interrupt = details.window;
  const target = kind === "strike" ? (automatic || interrupt ? details.target : currentTarget()) : null;
  const resolution = resolutionState(combat);
  if (resolutionBlocksActions(resolution)) return notify("Resolve the pending encounter decision first.");
  const targetMember = target && Array.from(combat?.combatants ?? []).find(member=>member.token?.uuid===target.uuid);
  if (["escaped","surrendered","captured"].includes(resolution.dispositions?.[targetMember?.id])) {
    return notify("That combatant is no longer fighting. Reopen their disposition in the resolution panel first.");
  }
  const targetMatches = () => automatic || interrupt ? target?.parent?.tokens.get(target.id) === target :
    currentTarget()?.uuid === target?.uuid;
  if (!writer() || (queued && !interrupt) || pendingMoves.size || !stampedTurn || !initial) return;
  const request = {
    kind, actor: id, id: details.id ?? foundry.utils.randomID(), turn: stampedTurn.key, sequence: initial.sequence,
    reactionItem: details.reactionItem, event: details.event, tactical: Boolean(automatic), tacticKey:details.tacticKey,
  };
  const pending = serialize(async () => {
    const isCurrent = () => viewedEncounter(game) === combat && encounterTurn(combat)?.key === request.turn &&
      read(combat)?.sequence === request.sequence;
    if (!isCurrent() || (automatic && !tacticalContext())) throw new Error("The encounter changed. Choose the attack again.");
    const context = getContext(combat, id);
    const combatant = context.combatant;
    if (!combatant?.actor) throw new Error("The attacking combatant is no longer available.");
    const previous = read(combat);
    if (interrupt && (previous.reactionWindow?.id !== interrupt ||
        previous.reactionWindow.pending?.operation !== request.id || previous.reactionWindow.pending.actor !== id)) {
      throw new Error("The player’s reaction opportunity changed.");
    }
    const isReaction = Boolean(request.reactionItem);
    const count = isReaction ? 0 : previous.entries[id]?.attacks ?? 0;
    if (kind === "strike" && !measuredScene(canvas.scene)) {
      throw new Error("Strikes require a PF2e scene measured in feet.");
    }
    const plan = () => {
      if (automatic && !hasTacticalTarget(combat,combatant,target,canvas)) {
        throw new Error("The intended opponent is no longer a visible foe.");
      }
      return prepareStrike({ combat, combatant, target, key, count, scene: canvas.scene });
    };
    let strike, reload, supply, care, casting, spellStillValid, sustain;
    if (kind === "strike") {
      if (!target || !targetMatches()) throw new Error("Target exactly one token in Foundry.");
      strike = plan();
      if (isReaction) {
        const trigger = previous.events.find(event => event.id === request.event && event.sequence === previous.sequence);
        if (reactiveStrike(combatant)?.id !== request.reactionItem || strike.ranged || !trigger ||
            (trigger.actor && combat.combatants.get(trigger.actor)?.token?.uuid !== target.uuid)) {
          throw new Error("Reactive Strike requires an owned reaction, a verified trigger and the triggering target within melee reach.");
        }
      }
      request.label = strike.action.label;
      request.target = target.uuid;
      request.targetName = target.name;
    } else if (kind === "stand") {
      if (!canStand(combatant.actor) || typeof game.pf2e.actions.get("stand")?.use !== "function") {
        throw new Error("Open the native actor sheet to resolve the source of Prone.");
      }
      request.label = "Stand";
    } else if (kind==="medicine" || kind==="healing-consumable") {
      checkTreatmentReady(combatant.actor);
      if (reactiveThreats(combat,context,previous,canvas,{kind}).length)
        throw Error("Resolve any Reactive Strike and the interrupted treatment in native Foundry, then record the action here.");
      care=kind==="medicine" ? prepareMedicine({...details.care,healer:combatant.token,combat}) :
        planHealingConsumable(combatant.token,details.care.item);
      request.cost=care.action?.cost ?? care.cost;
      request.label=care.action?.name ?? care.item.name;
      request.target=care.patient?.uuid ?? combatant.token.uuid;
      request.targetName=care.patient?.name ?? combatant.name;
    } else if (kind==="spell") {
      const {caster,targets,positions}=details.casting;
      spellStillValid=()=>isCurrent() && caster.uuid===combatant.token.uuid && (automatic ? npcSpellPositions : spellContextMatches)(caster,targets,positions);
      if (!spellStillValid()) throw Error("The caster, targets, or turn changed. Choose the spell again.");
      casting=await prepareSpell({...details.casting,combat,attacks:count});
      casting.tactical=Boolean(automatic);
      if (!automatic && casting.spell.traits.has("manipulate") &&
          reactiveThreats(combat,context,previous,canvas,{kind:"spell"}).length)
        throw Error("Resolve the potential reaction through native Foundry, then record the action here.");
      if (!spellStillValid()) throw Error("The caster, targets, or turn changed. Choose the spell again.");
      if (automatic) validateNpcSpellTargets(details.option,casting);
      request.cost=casting.cost;
      request.spellAttack=casting.attack;
      request.label=`${casting.name} · Rank ${casting.rank}`;
      request.target=casting.targets[0]?.uuid;
      request.targetName=casting.targets.map(token=>token.name).join(", ");
    } else if (kind==="sustain") {
      sustain=prepareSustain(details.card,combat,combatant);
      request.label=`Sustain ${sustain.source.spell.name}`;
    } else {
      const prepared = preparedStrikes(combatant.actor).find(candidate => candidate.key === key);
      reload = reloadOptions(prepared, combatant.actor);
      supply = reload?.choices.find(ammo => ammo.id === details.ammo);
      if (!reload?.hands || !supply || reload.loaded >= reload.capacity) {
        throw new Error("Reload needs a ready weapon, room in the weapon, an available hand and compatible accessible ammunition.");
      }
      request.cost = reload.cost;
      request.label = reload.item.name;
    }

    await update(combat, applyCommand(previous, request, context));
    const finish = async (result, fields) => {
      const latest = read(combat);
      if (latest?.operation?.id === request.id) await update(combat, finishOperation(latest, request.id, result, fields));
    };
    let issued = false;
    try {
      if (!isCurrent() || (automatic && !tacticalContext())) throw new Error("The turn or automation mode changed before execution.");
      const current = getContext(combat,id);
      const restriction = activityRestriction(current.conditions,kind);
      if (restriction || current.conditions.incapacitated) throw new Error(restriction || "This combatant cannot act right now.");
      if (kind === "stand") {
        if (!canStand(combatant.actor)) throw new Error("The native Prone condition changed before Stand.");
        issued = true;
        await game.pf2e.actions.get("stand").use({actors:[combatant.actor]});
        if (conditionActive(combatant.actor,"prone")) throw new Error("Foundry did not clear Prone. Review its source.");
        await finish("complete",{summary:"Stood up"});
      } else if (kind==="medicine") {
        const healerAnchor=tokenAnchor(care.healer), patientAnchor=tokenAnchor(care.patient);
        const valid=()=>isCurrent() && tokenAnchor(care.healer)===healerAnchor && tokenAnchor(care.patient)===patientAnchor &&
          care.patient.parent.tokens.get(care.patient.id)===care.patient;
        issued=true;
        await finish("complete",await executeMedicine(care,request.id,valid));
      } else if (kind==="healing-consumable") {
        issued=true;
        await finish("complete",await executeHealingConsumable(care,request.id));
      } else if (kind==="spell") {
        issued=true;
        const {resolution:_context,...outcome}=await executeSpell(casting,request.id,spellStillValid);
        if (automatic) try {
          await resolveNpcSpell(details.option,casting,outcome.spellMessage,spellStillValid);
        } catch(error) {
          await finish("review",{...outcome,summary:error.message});
          throw error;
        }
        await finish("complete",outcome);
      } else if (kind==="sustain") {
        issued=true;
        await finish("complete",await executeSustain(sustain,request.id,isCurrent));
      } else if (kind === "reload") {
        const fresh = reloadOptions(preparedStrikes(combatant.actor).find(candidate => candidate.key === key), combatant.actor);
        const ammo = fresh?.choices.find(item => item.id === supply.id);
        if (!fresh?.hands || !ammo || fresh.loaded >= fresh.capacity || fresh.cost !== reload.cost) {
          throw new Error("The weapon or ammunition changed before reloading.");
        }
        issued = true;
        await fresh.item.attach(ammo, { quantity: 1, stack: true });
        const updated = reloadOptions(preparedStrikes(combatant.actor).find(candidate => candidate.key === key), combatant.actor);
        if (updated?.loaded !== fresh.loaded + 1) throw new Error("Foundry did not verify the reload. Check the actor’s inventory.");
        await finish("complete", { summary: "Reloaded", cost: request.cost });
      } else {
        const checked = plan();
        if (!targetMatches() || checked.originPosition !== strike.originPosition ||
            checked.targetPosition !== strike.targetPosition || checked.targetActor !== strike.targetActor) {
          throw new Error("Targeting or token position changed before the Strike.");
        }
        issued = true;
        const attack = await rollStrike(checked, request.id);
        if (!attack) {
          await finish("cancelled", { summary: "Strike cancelled by Foundry" });
          return;
        }
        const result = {
          degree: attack.degree, total: attack.roll.total, dc: attack.dc, message: attack.message.id, distance: checked.distance,
          private: attack.message.blind || Boolean(attack.message.whisper?.length),
        };
        if (attack.degree < 2 || checked.item.dealsDamage === false) {
          await finish("complete", result);
        } else {
          try {
            const targetStillValid = () => isCurrent() && targetMatches() &&
              tokenAnchor(checked.origin) === checked.originPosition && tokenAnchor(target) === checked.targetPosition &&
              target.parent.tokens.get(target.id) === target && target.actor?.uuid === checked.targetActor;
            await finish("complete", { ...result, ...await dealStrikeDamage(checked, attack, targetStillValid,
              (actor,params)=>applyStrikeVitality(combat,combatant,checked,attack,actor,params)) });
          } catch (error) {
            await finish("review", { ...result, summary: error.message });
            throw error;
          }
        }
      }
      status = "";
    } catch (error) {
      await finish(issued ? "review" : "cancelled", { summary: error.message });
      throw error;
    }
  });
  render();
  return pending;
}

function acknowledgeInterrupted(combat) {
  if (!writer() || queued) return;
  serialize(async () => {
    const ledger = read(combat);
    if (viewedEncounter(game) === combat && ledger?.operation?.status === "pending") {
      await update(combat, finishOperation(ledger, ledger.operation.id, "review",
        { summary: "Interrupted operation retained for GM reconciliation" }));
    }
  });
}

function strikeControls(combat, ledger, context, id, editable, active, canAct) {
  if (game.system.id !== "pf2e" || game.release.generation < 14 || !context.combatant?.actor) return;
  const attacks = ledger.entries[id]?.attacks ?? 0;
  const strikeList = preparedStrikes(context.combatant.actor);
  const operation = ledger.operation;
  const controls = row();
  node("strong", `Strikes · ${attacks} attack${attacks === 1 ? "" : "s"} this turn`, controls);
  const target = currentTarget();
  node("p", target ? `Target · ${target.name}` : "Target one token on the canvas.", panel);
  const penalty = activityRestriction(context.conditions,"strike");
  if (penalty) node("p",penalty,panel);
  if (operation) {
    const degree = degrees[operation.degree];
    const result=degree && (operation.kind==="strike" || operation.kind==="spell" ?
      `${degree} · ${operation.total} vs ${operation.kind==="strike" ? "AC" : "DC"} ${operation.dc}` : degree);
    const damage = Number.isFinite(operation.rolled)
      ? ` · ${operation.rolled} damage rolled · ${operation.hpLost} HP lost${operation.tempLost ? ` · ${operation.tempLost} temporary HP lost` : ""}` : "";
    const {before,after}=operation.healing ?? operation;
    const recovered=Number.isFinite(before) && Number.isFinite(after) ? `${before} → ${after} HP` : "";
    node("p", [operation.label, operation.targetName, result && `${result}${damage}`,recovered,
      operation.summary].filter(Boolean).join(" · "), panel);
    if (operation.status === "pending" && !queued) {
      node("p", "An interrupted action may already have taken effect. Review Foundry before continuing.", panel);
      button(panel, "Acknowledge interrupted operation", () => acknowledgeInterrupted(combat), editable);
    }
  }
  if (!strikeList.length) {
    node("p", "No ready PF2e Strikes for this combatant.", panel);
    return;
  }
  const picked = select(controls, "Prepared Strike", strikeList.map(strike => {
    const variant = strikeVariant(strike, active ? attacks : 0).variant;
    const penalty = variant?.penalty;
    return [strike.key, `${strike.action.label} · ${variant?.label ?? "unavailable"}${penalty ? ` · MAP ${penalty}` : ""}`];
  }), selectedStrikes.get(id));
  if (!picked.value) picked.value = strikeList[0].key;
  picked.addEventListener("change", () => { selectedStrikes.set(id, picked.value); render(); });
  const selected = strikeList.find(strike => strike.key === picked.value);
  const available = editable && operation?.status !== "pending";
  const entry = ledger.entries[id];
  const quickened = entry?.extra && ["any", "strike"].includes(ledger.quickened[id]);
  button(controls, "Strike · 1 action", () => combatOperation(id, "strike", picked.value),
    available && canAct && !penalty && Boolean(target) && (entry.normal > 0 || quickened));
  if (canAct) {
    const line = row();
    const cost = select(line, "Already resolved attack activity cost", [[1, "1 action"], [2, "2 actions"], [3, "3 actions"], [0, "Free"]]);
    button(line, "Record resolved attack activity", () => command("attack-activity", id, { cost: Number(cost.value) }),
      available);
  }
  const reload = reloadOptions(selected, context.combatant.actor);
  if (reload && canAct && reload.loaded < reload.capacity) {
    const line = row();
    const ammo = select(line, "Reload ammunition", reload.choices.map(item => [item.id, `${item.name} (${item.quantity})`]));
    button(line, `Reload · ${reload.cost} action${reload.cost === 1 ? "" : "s"}`,
      () => combatOperation(id, "reload", picked.value, { ammo: ammo.value }),
      available && !activityRestriction(context.conditions,"reload") && reload.hands && Boolean(ammo.value) && entry.normal >= reload.cost);
  }
  const reaction = !active && reactiveStrike(context.combatant);
  const triggers = ledger.events.filter(event => event.sequence === ledger.sequence && !event.usedBy.includes(id));
  if (reaction && target && !selected?.item.isRanged && triggers.length) {
    const line = row();
    const trigger = select(line, "Reactive Strike trigger", triggers.map(event => [event.id,
      event.description ?? `${combat.combatants.get(event.actor)?.name ?? "Combatant"} moved ${event.distance} ft`]));
    node("span", "Confirm only if this target triggered the reaction at the position shown.", line);
    button(line, "Confirm Reactive Strike",
      () => combatOperation(id, "strike", picked.value, { event: trigger.value, reactionItem: reaction.id }),
      available && Boolean(entry?.reaction) && mayAct(entry, context.conditions));
  }
}

function npcEligible(combatant, enrolled) {
  return mayAutomate(combatant,enrolled,game.settings.get(MODULE,"playerActorId"),Array.from(game.users),
    CONST.DOCUMENT_OWNERSHIP_LEVELS.OWNER);
}

function reactionUsers(member) {
  const bound = game.settings.get(MODULE,"playerActorId");
  return Array.from(game.users).filter(user=>{
    const assigned = user.character?.id === member.actor.id;
    if (user.isGM) return user.isActiveGM && (assigned || bound === member.actor.id || bound === member.actorId);
    return (assigned || member.actor.type === "character") && member.actor.testUserPermission(user,"OWNER");
  });
}

function availableReactions(state,option) {
  const {combat,context,ledger}=state;
  const offers=[];
  let manual=false;
  for (const {member,atStart} of reactiveThreats(combat,context,ledger,canvas,option)) {
    const controllers=reactionUsers(member);
    const users=controllers.filter(user=>user.active && user.getFlag(MODULE,"pauseForReaction") === true).map(user=>user.id);
    if (!controllers.length) { manual=true; continue; }
    if (!users.length) continue;
    if (!atStart || context.combatant.hidden || context.token.hidden) { manual=true; continue; }
    const strikes=preparedStrikes(member.actor).filter(strike=>{
      if (strike.item.isRanged) return false;
      try {
        prepareStrike({combat,combatant:member,target:context.token,key:strike.key,count:0,scene:canvas.scene});
        return true;
      } catch {
        return false;
      }
    }).map(strike=>({key:strike.key,label:strike.action.label}));
    if (strikes.length) offers.push({actor:member.id,users,strikes});
    else manual=true;
  }
  return {offers,manual};
}

async function refreshCreature(actor) {
  try {
    const result=await prepareCreatureTactics(actor,{refresh:true});
    status=result?.origin === "inferred" ? "Creature profile prepared. Its preferences are interpretations of the cited lore." :
      result?.reason ?? "Using the deterministic creature profile.";
    render();
  } catch (error) {
    notify(error);
  }
}

async function submitReaction(combat,window,key) {
  if (reactionSending) return;
  reactionSending=true;
  try {
    await game.user.setFlag(MODULE,"reactionAnswer",{combat:combat.id,window:window.id,key,nonce:foundry.utils.randomID()});
    // A GM client is both the UI and executor. The document hook is the
    // normal transport for a separate, authenticated player client.
    if (writer()) await handleReactionAnswer(game.user);
  } catch (error) {
    notify(error);
  } finally {
    reactionSending=false;
    render();
  }
}

async function handleReactionAnswer(user) {
  if (!writer()) return;
  if (queued) await mechanics;
  if (tacticalBusy) return;
  const answer=user.getFlag(MODULE,"reactionAnswer");
  const combat=viewedEncounter(game);
  const ledger=read(combat);
  const window=ledger?.reactionWindow;
  const next=remainingOffers(window)[0];
  const turn=encounterTurn(combat);
  const member=next && combat.combatants.get(next.actor);
  if (!answer || !member?.actor || answer.combat!==combat.id || answer.window!==window?.id ||
      window.status!=="open" || window.sequence!==ledger.sequence || window.actor!==turn?.id ||
      !next.users.includes(user.id) || !reactionUsers(member).some(controller=>controller.id===user.id) ||
      user.getFlag(MODULE,"pauseForReaction")!==true) return;
  const key=answer.key;
  if (key!=="pass" && !next.strikes.some(strike=>strike.key===key)) return;
  tacticalBusy=true;
  try {
    const state=tacticalContext();
    if (!state || state.combat !== combat) return;
    if (key !== "pass") {
      const current=chooseTactic(state);
      if (!reactionStillMatches(window,ledger.sequence,current,state.context,ledger.entries[turn.id])) {
        await command("reaction-window-dismiss",turn.id,{window:window.id});
        return;
      }
    }
    const item=key==="pass" ? null : reactiveStrike(member);
    if (key!=="pass") {
      if (!item || !ledger.entries[member.id]?.reaction || !mayAct(ledger.entries[member.id],actorConditions(member.actor))) {
        throw new Error("This character cannot use Reactive Strike now. Pass or ask the GM.");
      }
      prepareStrike({combat,combatant:member,target:combat.combatant.token,key,count:0,scene:canvas.scene});
    }
    const requestId=foundry.utils.randomID();
    await command("reaction-window-answer",member.id,{operation:requestId,window:window.id,user:user.id,key});
    if (item && read(combat)?.reactionWindow?.pending?.operation===requestId) {
      await combatOperation(member.id,"strike",key,{window:window.id,id:requestId,
        reactionItem:item.id,event:window.id,target:combat.combatant.token});
    }
  } catch (error) {
    notify(error);
  } finally {
    tacticalBusy=false;
    render();
    scheduleTactics();
  }
}

function playerReactionControls(combat,ledger) {
  const related=Array.from(combat.combatants).filter(member=>member.actor &&
    reactionUsers(member).some(user=>user.id===game.user.id));
  const enabled=game.user.getFlag(MODULE,"pauseForReaction")===true;
  if (related.length || writer()) {
    const line=row();
    button(line,"Pause for Reaction · " + (enabled ? "On" : "Off"),
      ()=>game.user.setFlag(MODULE,"pauseForReaction",!enabled).catch(notify));
    if (related.length) node("span",related.map(member=>member.name +
      (ledger.entries[member.id]?.reaction && mayAct(ledger.entries[member.id],actorConditions(member.actor))
        ? " · reaction available" : " · reaction unavailable")).join(", "),line);
  }
  const manual = related.flatMap(member=>reactionItems(member.actor)
    .filter(item=>!["reactive-strike","attack-of-opportunity"].includes(item.slug))
    .map(item=>member.name + " · " + item.name));
  if (manual.length) {
    const details=node("details","",panel);
    node("summary","Other owned reactions · GM adjudication",details);
    for (const ability of manual) node("p",ability,details);
  }
  const window=ledger.reactionWindow;
  if (!window || window.sequence!==ledger.sequence || window.status==="ready") return;
  const offer=remainingOffers(window)[0];
  if (!offer) return;
  const line=row();
  if (window.status==="open" && offer.users.includes(game.user.id) && enabled) {
    line.dataset.circeFocus="reaction";
    line.tabIndex=-1;
    node("span","Reactive Strike before the NPC’s " + window.action + ".",line);
    const strike=select(line,"Reactive Strike weapon",offer.strikes.map(entry=>[entry.key,entry.label]));
    button(line,"Use Reactive Strike",()=>submitReaction(combat,window,strike.value),!reactionSending);
    button(line,"Pass reaction",()=>submitReaction(combat,window,"pass"),!reactionSending);
  }
  if (writer()) {
    node("span",window.status==="resolving" ? "Resolving player reaction. Review any interruption." :
      "Waiting for " + (combat.combatants.get(offer.actor)?.name ?? "the player") + " to react or pass.",line);
    button(line,"Take over reaction",async ()=>{
      await stopTactics(null,window.actor);
      await command("reaction-window-dismiss",window.actor,{window:window.id});
    },!tacticalBusy && !queued && ledger.operation?.status!=="pending");
  }
}

function tacticalContext() {
  const combat = viewedEncounter(game);
  const ledger = read(combat);
  const turn = encounterTurn(combat);
  const profile = ledger?.tactics?.profiles[turn?.id];
  const resolution = resolutionState(combat);
  const combatant = turn && combat.combatants.get(turn.id);
  if (!writer() || resolution.offer || resolution.pending || resolution.final || tacticalHold || game.paused || !measuredScene(canvas.scene) || !canvas.ready ||
      !turn || ledger?.turn?.key !== turn.key || turn.round < ledger.newestRound ||
      !ledger.tactics || ledger.tactics.mode === "manual" || ledger.tactics.paused || ledger.intervention?.current ||
      combatant?.token?.parent !== canvas.scene || !npcEligible(combatant,profile) || encounterVitalityBlocked(combat)) return null;
  return {combat, ledger, turn, profile, context:getContext(combat,turn.id)};
}

function tacticalStamp({combat,turn,ledger}) {
  return [combat.id,turn.key,ledger.sequence].join(":");
}

function scheduleTactics() {
  if (tacticalTimer || tacticalBusy || queued || pendingMoves.size || !game.ready) return;
  if (!tacticalContext()) {
    tacticalOffer = null;
    return;
  }
  tacticalTimer = setTimeout(() => {
    tacticalTimer = null;
    void considerTactics();
  },50);
}

function describeOption(option) {
  if (["spell","sustain"].includes(option.kind)) return option.label;
  if (option.kind === "strike") return option.label + " against " + option.target.name;
  if (option.kind === "reload") return "Reload " + option.label;
  if (option.kind === "end") return "End turn";
  if (option.kind === "surrender") return "Offer terms of surrender";
  if (option.kind === "stand") return "Stand";
  if (option.kind === "adjudicate") return option.label;
  if (option.kind === "review") return "Reconcile the interrupted NPC activity";
  return (option.kind === "step" ? "Step" : "Stride") + " · " + option.distance + " ft";
}

async function chooseTactic(state) {
  const options = await availableTactics(state);
  tacticalReasoning = options.slice(0,5).map(option=>describeOption(option) + " · " + option.score.toFixed(1));
  const {combat,context} = state;
  const record=resolutionState(combat);
  if (!record.rejected?.includes(context.combatant.id) && options[0]?.kind === "surrender") return options[0];
  return options.find(option=>option.kind!=="surrender") ?? {id:"end",kind:"end"};
}

async function availableTactics({combat,context,ledger,profile}) {
  const preference = profile === "native" ? creatureProfileOverride(context.combatant.actor) ?? profile : profile;
  const skipped = ledger.intervention?.skipped ?? [];
  if (skipped.includes("*")) return [];
  return (await tacticalOptions(combat,context,ledger,canvas,preference)).filter(option=>!skipped.includes(option.id));
}

async function stopTactics(message, id) {
  tacticalHold = true;
  tacticalOffer = null;
  if (id) await command("tactics",id,{paused:true});
  if (message) notify(message);
}

async function askGMIntervention(state,category,option,reason,error) {
  const {combat,turn} = state;
  if (viewedEncounter(game)!==combat || encounterTurn(combat)?.key!==turn.key) return;
  tacticalOffer=null;
  if (error) console.warn("Circe NPC automation",error);
  status="";
  await command("intervention-open",turn.id,{category,key:option?.id ?? "*",
    intent:option ? describeOption(option) : "Continue the NPC’s current action",reason});
}

function showCombatIntervention(combat,ledger) {
  const ticket=ledger.intervention?.current;
  if (!ticket || !writer()) return;
  const waiting=ledger.operation?.status==="pending" || queued || tacticalBusy;
  const resumeBlocked = ticket.key === "manual-movement" && Boolean(ledger.entries[ledger.turn.id]?.movement);
  const intervention=renderIntervention(panel,ticket,(kind,id)=>{
    void command(kind,ledger.turn.id,{ticket:id});
  },{waiting,resumeBlocked});
  intervention.tabIndex=-1;
  intervention.dataset.circeFocus="intervention";
  if (ledger.operation?.status==="pending") {
    node("p","Check the native chat, position, HP or inventory. Acknowledge the interrupted operation below before continuing.",panel);
  }
}

async function considerTactics() {
  if (tacticalPlanning) return;
  tacticalPlanning=true;
  try {await planTactic();}
  finally {tacticalPlanning=false;}
}

async function planTactic() {
  const state = tacticalContext();
  if (!state || tacticalBusy || queued || pendingMoves.size) return;
  try {
    const {turn, ledger, context} = state;
    if (ledger.operation?.status === "pending" || ledger.entries[turn.id]?.movement?.tactical) {

      const key=ledger.operation?.status==="pending" ? ledger.operation.tacticKey : ledger.entries[turn.id].movement.tacticKey;
      await askGMIntervention(state,"unverified",key ? {id:key,kind:"review"} : null,
        "Foundry may already have applied this action. Check its recorded result before continuing.");
      return;
    }
    if (ledger.entries[turn.id]?.movement) {
      await askGMIntervention(state,"temporary",{id:"manual-movement",kind:"review"},
        "Finish or end the manually opened movement activity before resuming.");
      return;
    }
    const option = await chooseTactic(state);
    const current=tacticalContext();
    if (!current || tacticalStamp(current)!==tacticalStamp(state) || current.ledger.tactics.mode!==ledger.tactics.mode ||
        current.ledger.entries[turn.id]?.spent!==ledger.entries[turn.id]?.spent || queued || tacticalBusy) {
      scheduleTactics();
      return;
    }
    if (context.token.object?.isAnimating) return scheduleTactics();
    const window = ledger.reactionWindow;
    const fingerprint = reactionFingerprint(option,context,ledger.entries[turn.id]);
    if (window?.sequence === ledger.sequence) {
      if (window.status === "resolving" && !tacticalBusy) {
        const operation = ledger.operation;
        if (operation?.id === window.pending.operation && operation.status === "complete") {
          await command("reaction-window-result",window.pending.actor,{window:window.id});
        }
        else await askGMIntervention(state,"unverified",{id:window.tacticKey ?? "*",kind:"review"},
          "Check the player’s native reaction and resolve the held NPC activity manually.");
        return render();
      }
      if (window.status === "open") {
        tacticalOffer = null;
        if (!reactionStillMatches(window,ledger.sequence,option,context,ledger.entries[turn.id])) {
          await command("reaction-window-dismiss",turn.id,{window:window.id});
          return;
        }
        const offer = remainingOffers(window)[0];
        if (offer && !offer.users.some(id=>{
          const user=game.users.get(id);
          return user?.active && user.getFlag(MODULE,"pauseForReaction")===true;
        })) {
          await command("reaction-window-answer",offer.actor,{window:window.id,user:offer.users[0],key:"pass"});
        }
        return render();
      }
      if (window.disrupted) {
        if (window.action==="spell") {
          await askGMIntervention(state,"unsupported",{kind:"spell",id:window.tacticKey,label:window.label},
            "A critical Reactive Strike disrupted the spell. Record its action and spell resource costs in Foundry before resuming.");
          return;
        }
        await command("activity",turn.id,{cost:window.cost,disruptedWindow:window.id});
        notify("The critical Reactive Strike disrupted the NPC’s reload.");
        return;
      }
      if (window.fingerprint !== fingerprint) {
        await command("reaction-window-dismiss",turn.id,{window:window.id});
        return;
      }
    }
    if (option.kind==="adjudicate") {
      await askGMIntervention(state,"unsupported",option,option.reason);
      return;
    }
    const {offers,manual} = availableReactions(state,option);
    if (!window && offers.length) {
      await command("reaction-window-open",turn.id,{fingerprint,offers,action:option.kind,cost:option.cost,tacticKey:option.id,label:option.label});
      return;
    }
    if (ledger.tactics.mode === "confirm" || manual) {
      tacticalOffer = {stamp:tacticalStamp(state),option,reaction:manual};
      render();
    } else await executeTactic(state,option);
  } catch (error) {
    await askGMIntervention(state,"temporary",null,"Check the encounter and resume from its current state.",error);
  }
}

async function finishTacticalTurn(state) {
  const {combat,turn,context,ledger} = state;
  const entry = ledger.entries[turn.id];
  if (!entry?.tacticalNarrated) {
    await command("tactics-end",turn.id);
    const notes = entry?.tacticalLog ?? [];
    const moves = notes.filter(note=>["step","stride"].includes(note.kind));
    const attacks = notes.filter(note=>note.kind==="strike");
    const reload = notes.some(note=>note.kind==="reload");
    const spells=notes.filter(note=>["spell","sustain"].includes(note.kind));
    const summary = [
      moves.length && (moves.length===1 && moves[0].kind==="step" ? "steps into a new position" : "moves across the field"),
      reload && "reloads",
      spells.length && (spells.length===1 ? (spells[0].kind==="sustain" ? "keeps a spell going" : "casts "+spells[0].label) : "weaves several spells"),
      attacks.length && (attacks.every(note=>note.target===attacks[0].target)
        ? "strikes at " + attacks[0].target : "turns their attacks on several foes"),
    ].filter(Boolean);
    if (summary.length && !context.combatant.hidden && !context.token.hidden &&
        tacticalContext()?.combat === combat && encounterTurn(combat)?.key === turn.key) {
      const line = document.createElement("p");
      line.textContent = context.combatant.name + " " + game.i18n.getListFormatter({type:"conjunction"}).format(summary) + ".";
      await ChatMessage.create({speaker:ChatMessage.getSpeaker({token:context.token}),content:line.outerHTML});
    }
  }
  const current = tacticalContext();
  if (current && tacticalStamp(current) === tacticalStamp(state) && read(combat).entries[turn.id]?.tacticalNarrated) {
    if (current.ledger.tactics.mode === "automatic" && !canAdvanceAutomatically(combat.turns,turn.id,
      member=>npcEligible(member,current.ledger.tactics.profiles[member.id]))) {
      await stopTactics("This round has no manually controlled combatant left. Use the tracker to advance before resuming automation.",turn.id);
      return;
    }
    await combat.nextTurn();
  }
}

async function executeTactic(state, option, approved = false) {
  if (tacticalBusy || queued || pendingMoves.size) return;
  tacticalBusy = true;
  tacticalOffer = null;
  const {combat,turn,context} = state;
  const isCurrent = () => {
    const now = tacticalContext();
    return now && tacticalStamp(now) === tacticalStamp(state);
  };
  let nativeAttempt = false;
  try {
    if (!isCurrent()) return;
    if (!approved && availableReactions(state,option).manual) return;
    if (option.kind === "end") {
      await finishTacticalTurn(state);
    } else if (option.kind === "surrender") {
      await offerSurrender(combat,[turn.id],"They offer to stop fighting if spared.");
    } else if (["strike","reload","stand","spell","sustain"].includes(option.kind)) {
      const before = read(combat).operation?.id;
      const casting=option.kind==="spell" ? {caster:context.token,key:option.key,targets:option.targets,
        positions:option.positions} : undefined;
      await combatOperation(turn.id,option.kind,option.key,{tactical:true,target:option.target,ammo:option.ammo,
        tacticKey:option.id,casting,option,card:option.card});
      const operation = read(combat)?.operation;
      nativeAttempt = operation?.id !== before && operation?.status !== "cancelled";
      if (isCurrent() && (operation?.id === before || operation?.status !== "complete")) {
        throw new Error("NPC operation needs GM review. Automation is paused.");
      }
    } else {
      const {token} = context;
      const requestId = foundry.utils.randomID();
      if (!measureTacticalPath(token,option.path,context,read(combat).entries[turn.id],option.kind,canvas)) {
        throw new Error("The NPC’s path changed before movement.");
      }
      const last = option.path.at(-1);
      const visits = read(combat).entries[turn.id].tacticalLog?.length ?? 0;
      await command(option.kind,turn.id,{id:requestId,tactical:true,tacticKey:option.id});
      if (!isCurrent() || read(combat).entries[turn.id].movement?.id !== requestId) {
        if (read(combat)?.entries[turn.id]?.movement?.id === requestId && encounterTurn(combat)?.key === turn.key) {
          await command("end-movement",turn.id);
        }
        return;
      }
      nativeAttempt = true;
      const moved = await token.move(option.path,{method:"dragging",animate:false});
      await mechanics;
      const result = token.toObject();
      if (moved !== true || result.x !== last.x || result.y !== last.y ||
          read(combat)?.entries[turn.id]?.tacticalLog?.length !== visits+1) {
        throw new Error("Foundry did not verify the NPC’s planned movement. Review its position before resuming.");
      }
      if (option.withdrawing) await markWithdrawing(combat,turn.id);
    }
  } catch (error) {
    const operation=read(combat)?.operation;
    nativeAttempt ||= operation?.status==="review" && operation.tacticKey===option.id && operation.sequence===state.ledger.sequence;
    const spellName=option.name ? " " + option.name + "." : "";
    await askGMIntervention(state,nativeAttempt ? "unverified" : "temporary",option,nativeAttempt ?
      "Check which effects Foundry applied."+spellName+" Continuing will skip this operation rather than replay it." :
      "Check the target, position or equipment, then resume to plan from the current state.",error);
  } finally {
    tacticalBusy = false;
    render();
    scheduleTactics();
  }
}

async function confirmTactic() {
  const state = tacticalContext();
  const offer = tacticalOffer;
  if (!offer || !state || tacticalStamp(state)!==offer.stamp ||
      (state.ledger.tactics.mode!=="confirm" && !offer.reaction)) return;
  let current;
  try {current=await chooseTactic(state);}
  catch(error) {
    await askGMIntervention(state,"temporary",offer.option,"Review the native actor and targets before resuming.",error);
    return;
  }
  const fresh=tacticalContext();
  if (!fresh || tacticalOffer!==offer || tacticalStamp(fresh)!==offer.stamp ||
      fresh.ledger.tactics.mode!==state.ledger.tactics.mode || queued || tacticalBusy) return;
  const {offers,manual:reaction} = availableReactions(state,current);
  if (offers.length && state.ledger.reactionWindow?.status !== "ready") {
    scheduleTactics();
    return;
  }
  if (current.id !== offer.option.id || current.aim!==offer.option.aim || reaction !== offer.reaction ||
      JSON.stringify(current.path) !== JSON.stringify(offer.option.path)) {
    tacticalOffer = {stamp:tacticalStamp(state),option:current,reaction};
    render();
    scheduleTactics();
    return;
  }
  void executeTactic(state,current,true);
}

function tacticalControls(ledger, id, context) {
  const line = row();
  const config = ledger.tactics;
  const mode = select(line,"NPC automation mode",tacticalModes.map(value=>[value,value[0].toUpperCase()+value.slice(1)]),
    config?.mode ?? "manual");
  mode.addEventListener("change",()=>{
    tacticalHold = false;
    tacticalOffer = null;
    void command("tactics",id,{mode:mode.value,paused:false});
  });
  const held = tacticalHold || config?.paused;
  button(line,held ? "Resume NPC automation" : "Pause NPC automation",()=>{
    if (!held) { tacticalHold=true; tacticalOffer=null; }
    else tacticalHold=false;
    void command("tactics",id,{paused:!held});
  },config?.mode!=="manual" && Boolean(config));
  if (npcEligible(context.combatant,true)) {
    const profile = select(line,"NPC tactical profile",[["","Manual control"],...tacticalProfiles.map(value=>[value,
      value==="native" ? "Use NPC intelligence" : value[0].toUpperCase()+value.slice(1)])],config?.profiles[id]);
    profile.addEventListener("change",()=>{
      void command("tactics",id,{profile:profile.value});
      if (profile.value === "native") void prepareCreatureTactics(context.combatant.actor).then(render).catch(()=>{});
    });
    const cached = cachedCreatureTactics(context.combatant.actor);
    node("p",cached ? "Inferred from " + cached.sources.map(source=>source.reference).join(", ") :
      "Using the deterministic creature profile.",panel);
    button(line,"Prepare creature profile",()=>refreshCreature(context.combatant.actor));
    if (profile.value) button(line,"Remember individual profile",()=>{
      creatureProfileOverride(context.combatant.actor,profile.value);
      status="Individual NPC preference saved for this GM client.";
      render();
    });
  }
  if (tacticalOffer && (config?.mode === "confirm" || tacticalOffer.reaction) && !held) {
    const proposal = row();
    node("span",describeOption(tacticalOffer.option),proposal);
    if (tacticalOffer.reaction) node("span","Possible Reactive Strike. Check reactions before approving.",proposal);
    button(proposal,"Approve NPC action",confirmTactic,!queued && !tacticalBusy);
  }
  if (config?.mode && config.mode!=="manual") {
    const debug = node("details","",panel);
    node("summary","NPC tactical diagnostics",debug);
    const details = tacticalReasoning.length ? tacticalReasoning.join(" | ") : "No available tactical action.";
    node("p",details,debug);
  }
}

function forToken(document) {
  const combat = viewedEncounter(game);
  const ledger = read(combat);
  if (!ledger || encounterState(combat) !== "active") return {};
  const combatant = Array.from(combat.combatants).find(entry => entry.token?.uuid === document.uuid);
  return { combat, ledger, combatant };
}

function measuredScene(scene) {
  return game.release.generation >= 14 && Number(scene?.grid?.distance) > 0 &&
    /^(?:ft\.?|feet|foot)$/i.test(String(scene.grid.units).trim());
}

function blocking(message) {
  notify(message);
  return false;
}

function beforeMove(document, movement) {
  const { combat, ledger, combatant } = forToken(document);
  if (!combatant) return;
  const resolution=resolutionState(combat);
  if (resolutionBlocksActions(resolution)) return blocking("Resolve the pending encounter decision before moving tokens.");
  if (!writer()) return blocking("Ask the active GM to move this combat token in Circe's combat panel.");
  if (pendingMoves.has(document.uuid) || queued) return blocking("A combat update is pending. Try again in a moment.");
  try {
    const context = getContext(combat, combatant.id);
    const isOverride = reposition?.combat === combat && reposition.token === document.uuid;
    // Foundry has already constrained the segment about to be written. "Pending"
    // describes remaining preview legs beyond this update, often an empty path.
    const distance = movement.passed?.distance;
    const cost = movement.passed?.cost;
    if (!isOverride) {
      if (!["dragging", "keyboard"].includes(movement.method)) {
        throw new Error("Use a token drag or arrow keys for Stride and Step. Other position changes require GM reposition.");
      }
      if (!measuredScene(document.parent)) throw new Error("Tracked movement requires a Foundry 14 scene measured in feet.");
      if (ledger.turn?.key !== context.turn?.key || context.turn?.id !== combatant.id) {
        throw new Error("Start movement during this combatant's own turn.");
      }
      validateMovement(ledger.entries[combatant.id], context, { distance, cost });
    }
    if (!movement.id) throw new Error("Foundry did not identify this movement.");
    const id = "move:" + movement.id + ":" + (movement.history?.recorded?.waypoints?.length ?? 0);
    if (ledger.entries[combatant.id]?.receipts.includes(id)) {
      throw new Error("This segment has already been recorded.");
    }
    const destination = movement.destination && tokenAnchor({ ...movement.destination, id: document.id });
    const receipt = { id, movementId: movement.id, combat, actor: combatant.id, before: context.anchor, destination,
      reason: isOverride ? reposition.reason : null, sequence: ledger.sequence,
      activity: ledger.entries[combatant.id]?.movement?.id, turn: context.turn?.key, cost, distance, isOverride };
    pendingMoves.set(document.uuid, receipt);
    setTimeout(() => {
      if (pendingMoves.get(document.uuid) === receipt) {
        pendingMoves.delete(document.uuid);
        notify("Foundry did not confirm the token move. Check the token position before continuing.");
      }
    }, 5000);
    if (isOverride) reposition = null;
    return undefined;
  } catch (error) {
    return blocking(error);
  }
}

function afterMove(document, movement, _operation, user) {
  if (!writer() || user?.id !== game.user.id) return;
  const receipt = pendingMoves.get(document.uuid);
  if (!receipt || receipt.movementId !== movement.id) return;
  pendingMoves.delete(document.uuid);
  const { id, combat, actor, activity, before, destination, distance, cost, turn, isOverride, reason, sequence } = receipt;
  if (viewedEncounter(game) !== combat || encounterTurn(combat)?.key !== turn || read(combat)?.sequence !== sequence) {
    notify("The turn changed during the token update. Check its position in the tracker.");
    return;
  }
  const after = tokenAnchor(document);
  if (isOverride) command("reposition", actor, { id, reason });
  else if (!after || (destination && after !== destination) || movement.passed?.distance !== distance ||
    movement.passed?.cost !== cost || (after === before && !destination)) {
    command("end-movement", actor, { id });
    notify("Foundry applied a different path. The movement activity was closed for GM review.");
  } else command("move", actor, { activity, id }, { before, after, distance, cost });
}

function node(tag, label, parent) {
  const element = document.createElement(tag);
  element.textContent = label;
  parent.append(element);
  return element;
}

function button(parent, label, fn, enabled = true) {
  const element = node("button", label, parent);
  element.type = "button";
  element.disabled = !enabled;
  element.addEventListener("click", fn);
  return element;
}

function select(parent, label, options, value) {
  const el = node("select", "", parent);
  el.setAttribute("aria-label", label);
  for (const [id, name] of options) {
    const option = node("option", name, el);
    option.value = id;
  }
  if (value) el.value = value;
  return el;
}

function textInput(parent, label) {
  const element = node("input", "", parent);
  element.type = "text";
  element.maxLength = 200;
  element.placeholder = label;
  element.setAttribute("aria-label", label);
  return element;
}

function row() {
  const element = node("div", "", panel);
  element.className = "circe-combat-row";
  return element;
}

function render() {
  if (!panel) return;
  panel.replaceChildren();
  const header = row();
  node("strong", "Circe Combat Actions", header);
  button(header, "Close", () => { panel.remove(); panel = null; });
  button(header, "Encounter resolution",showResolution);
  const combat = viewedEncounter(game);
  const turn = encounterTurn(combat);
  if (!turn) {
    const message = encounterState(combat) === "active"
      ? "This encounter has started, but Foundry has no current combatant. Check initiative and the current turn."
      : "Start an encounter in the Foundry combat tracker.";
    node("p", message, panel);
    return;
  }
  if (game.release.generation < 14) {
    node("p", "Circe combat actions require Foundry 14. Use the native tracker in this version.", panel);
    return;
  }
  const ledger = read(combat);
  if (!ledger) {
    if (combat.getFlag(MODULE, ACTION_FLAG)) node("p", "This encounter's action journal could not be read.", panel);
    else if (writer()) button(panel, "Enable for this encounter", () => {
      const first = getContext(combat, turn.id);
      if (encounterTurn(combat)?.key !== turn.key) return render();
      serialize(async () => {
        if (viewedEncounter(game) === combat && encounterTurn(combat)?.key === turn.key && !read(combat)) {
          await update(combat, observeTurn(newLedger(), turn, first.conditions));
        }
      });
      render();
    }, !queued);
    else node("p", "The active GM can enable action tracking.", panel);
    return;
  }

  const resolution=resolutionState(combat);
  const editable = writer() && !queued && !pendingMoves.size && ledger.turn?.key === turn.key &&
    !resolutionBlocksActions(resolution);
  const visible = Array.from(combat.combatants).filter(actor => writer() || actor.actor?.isOwner);
  if (!visible.length) {
    node("p", "You have no controlled combatant in this encounter.", panel);
    return;
  }
  if (!visible.some(actor => actor.id === selection)) selection = visible.some(actor => actor.id === turn.id)
    ? turn.id : visible[0].id;
  const chosen = select(row(), "Combatant", visible.map(actor => [actor.id, actor.name]), selection);
  chosen.addEventListener("change", () => { selection = chosen.value; render(); });
  const id = selection;
  const entry = ledger.entries[id];
  const context = getContext(combat, id);
  button(panel,"Conditions & Effects",()=>showConditions(context.combatant.actor));
  renderVitality(panel,combat,context.combatant);
  const active = editable && id === turn.id && entry?.round === turn.round && turn.round >= ledger.newestRound;
  const canAct = active && mayAct(entry, context.conditions);
  if (writer()) button(panel,"Medicine & Healing",()=>showMedicine(context.token,
    (kind,care)=>combatOperation(id,kind,null,{care})),canAct);
  if (writer() && context.combatant.actor.spellcasting?.regular?.length) {
    const spells=button(panel,"Spellcasting",()=>showSpellcasting(context.token,
      casting=>combatOperation(id,"spell",null,{casting})).catch(notify),canAct);
    spells.dataset.circeFocus="spellcasting";
  }
  const lastSpell=writer() ? mostRecentSpell(context.token) : null;
  if (lastSpell) button(panel,"Review last spell",()=>showSpellResolution(lastSpell).catch(notify));
  const reaction = entry?.reaction ? (mayAct(entry, context.conditions) && !activityRestriction(context.conditions,"reaction") ? "available" : "blocked by condition") : "unavailable";
  node("p", `Round ${turn.round} \u00b7 ${turn.id === id ? "Current turn" : "Off turn"} \u00b7 Reaction ${reaction}`, panel);
  node("p", entry ? `Actions ${remaining(entry)} left of ${entry.budget} \u00b7 ${entry.spent} spent \u00b7 ${entry.lost} lost \u00b7 ${entry.expired} expired` :
    "This combatant has yet to start a turn.", panel);
  if (entry?.extra) node("p", `Quickened action \u00b7 ${ledger.quickened[id] ?? "GM must set eligible activities"}`, panel);
  if (entry?.stun?.owed > 0) node("p", `Stunned actions still owed · ${entry.stun.owed}`, panel);
  if (entry?.movement) {
    const { kind, limit, used, anchor } = entry.movement;
    if (anchor !== context.anchor) node("p", "The token changed outside this activity. End movement and review its position.", panel);
    node("p", `${kind === "stride" ? "Stride" : "Step"} \u00b7 ${Math.max(0, limit - used)} ft of movement budget left`, panel);
  }
  if (status) node("p", status, panel);
  playerReactionControls(combat,ledger);
  if (!writer()) {
    node("p", "Ask the active GM to spend actions and move combat tokens. End your turn in Foundry's tracker.", panel);
    return;
  }
  showCombatIntervention(combat,ledger);
  tacticalControls(ledger,id,context);
  const actions = row();
  for (const [cost, label] of [[0, "Free"], [1, "1 action"], [2, "2 actions"], [3, "3 actions"]]) {
    button(actions, label, () => command("activity", id, { cost }), canAct && (cost <= entry.normal || (cost === 1 && entry.extra && ledger.quickened[id] === "any")));
  }
  const movement = row();
  const trustedGrid = measuredScene(context.token?.parent);
  for (const [kind, label] of [["stride", "Stride"], ["step", "Step"]]) {
    button(movement, label, () => command(kind, id), canAct && trustedGrid && !activityRestriction(context.conditions,kind));
  }
  if (context.conditions.prone) button(movement,"Stand · 1 action",()=>{
    if (reactiveThreats(combat,context,ledger,canvas,{kind:"stand"}).length) {
      return notify("Resolve any Reactive Strike and Stand in PF2e, then record the action.");
    }
    return combatOperation(id,"stand");
  }, canAct && entry.normal>0 && canStand(context.combatant.actor) && !activityRestriction(context.conditions,"stand"));
  if (context.conditions.grabbed || context.conditions.restrained || context.conditions.sickened) {
    node("p","Resolve Escape against its actual source or Retch against the effect’s save DC in PF2e. Record only the action you took.",panel);
  }
  button(movement, "End movement", () => command("end-movement", id), active && Boolean(entry?.movement));
  if (!trustedGrid) node("p", "Stride and Step require a combat token on a scene measured in feet.", panel);

  const triggers = row();
  const evidence = textInput(triggers, "GM-verified trigger");
  button(triggers, "Record trigger", () => command("trigger", id, { description: evidence.value }), editable);
  const reactions = reactionItems(context.combatant.actor);
  const events = ledger.events.filter(event => event.sequence === ledger.sequence && !event.usedBy.includes(id));
  if (reactions.length && events.length) {
    const controls = row();
    const picked = select(controls, "Trigger", events.map(event => [event.id, event.description ??
      `${combat.combatants.get(event.actor)?.name ?? "Combatant"} moved ${event.distance} ft`]));
    const item = select(controls, "Reaction", reactions.map(item => [item.id, item.name]));
    button(controls, "Confirm reaction", () => command("reaction", id, { event: picked.value, item: item.value }),
      editable && reaction === "available");
    node("p", "Confirm only if the selected reaction's trigger and requirements were met.", panel);
  }

  strikeControls(combat, ledger, context, id, editable, active, canAct);

  const overrides = node("details", "", panel);
  node("summary", "GM overrides", overrides);
  const reason = textInput(overrides, "Reason for override");
  const withReason = fn => () => {
    if (!reason.value.trim()) return notify("Enter a reason for the override.");
    fn(reason.value.trim());
  };
  const actionOverride = select(overrides, "Actions left", [0, 1, 2, 3].map(n => [String(n), String(n)]));
  button(overrides, "Set actions left", withReason(reason => command("override", id, {
    actions: Number(actionOverride.value), reason,
  })), editable && turn.id === id);
  const mapOverride = select(overrides, "Attacks this turn", [[0, "0"], [1, "1"], [2, "2 or more"]]);
  button(overrides, "Set attack count", withReason(reason => command("override", id, {
    attacks: Number(mapOverride.value), reason,
  })), active);
  button(overrides, entry?.reaction ? "Remove reaction" : "Grant reaction",
    withReason(reason => command("override", id, { reaction: !entry?.reaction, reason })), editable);
  if (reposition?.combat === combat) button(overrides, "Cancel reposition", () => {
    reposition = null;
    status = "";
    render();
  });
  else button(overrides, "Allow next reposition", withReason(reason => {
    reposition = { combat, token: context.token.uuid, reason };
    status = "GM reposition armed for the selected token's next move.";
    render();
  }), editable && Boolean(context.token));
  const quickened = select(overrides, "Quickened eligibility",
    [["stride", "Stride only"], ["step", "Step only"], ["move", "Stride or Step"], ["strike", "Strike only"], ["any", "Any single action"]],
    ledger.quickened[id]);
  button(overrides, "Set Quickened eligibility", () => command("quickened", id, { policy: quickened.value }), editable);
}

export function openCombatActions(focus) {
  if (!panel) {
    panel = node("section", "", document.body);
    panel.className = "circe-combat-actions";
    panel.setAttribute("aria-label", "Circe Combat Actions");
  }
  render();
  const control=focus && panel.querySelector(`[data-circe-focus="${focus}"]`);
  if (control) {
    control.scrollIntoView({block:"nearest"});
    control.focus();
  }
}

export function openSelectedSpellcasting() {
  if (!writer()) throw Error("The active GM opens Circe Spellcasting.");
  if (viewedEncounter(game)?.started) return openCombatActions("spellcasting");
  if (canvas.tokens.controlled.length!==1) throw Error("Select exactly one caster token.");
  return showSpellcasting(canvas.tokens.controlled[0].document);
}

export function toggleReactionPause() {
  return game.user.setFlag(MODULE,"pauseForReaction",game.user.getFlag(MODULE,"pauseForReaction")!==true);
}

export function combatHubStatus(combat) {
  if (!combat?.started) return {};
  const ledger=read(combat), window=ledger?.reactionWindow;
  const offer=remainingOffers(window)[0];
  const member=offer && combat.combatants.get(offer.actor);
  const reaction=window?.status==="open" && window.sequence===ledger.sequence &&
    offer?.users.includes(game.user.id) && game.user.getFlag(MODULE,"pauseForReaction")===true &&
    member && reactionUsers(member).some(user=>user.id===game.user.id);
  if (!writer()) return {reaction:Boolean(reaction)};
  return {reaction:Boolean(reaction),review:Boolean(ledger?.intervention?.current || ledger?.operation?.status==="pending"),
    automation:ledger?.tactics ? (tacticalHold || ledger.tactics.paused ? "Paused" : ledger.tactics.mode) : null};
}

Hooks.on("getSceneControlButtons", controls => {
  const tools = controls.tokens?.tools;
  if (!tools || game.system.id !== "pf2e") return;
  tools.circePlayerReaction = {
    name:"circePlayerReaction",title:"Pause for Reaction",icon:"fa-solid fa-hand",order:98,button:true,
    onChange:()=>toggleReactionPause()
      .then(()=>ui.notifications.info("Pause for Reaction " + (game.user.getFlag(MODULE,"pauseForReaction") ? "on" : "off")))
      .catch(notify),
  };
  if (game.user.isActiveGM) tools.circePrepareCreature = {
    name:"circePrepareCreature", title:"Prepare selected creature profiles",icon:"fa-solid fa-book-open",order:97,button:true,
    onChange:async ()=>{
      for (const token of canvas.tokens.controlled) if (token.actor?.type==="npc") await refreshCreature(token.actor);
    },
  };
  if (game.user.isActiveGM) tools.circeMedicine = {
    name:"circeMedicine",title:"Circe Medicine",icon:"fa-solid fa-kit-medical",order:96,button:true,
    onChange:()=>{
      if (viewedEncounter(game)?.started) return notify("Open Medicine & Healing in Circe Combat Actions during an encounter.");
      if (canvas.tokens.controlled.length!==1) return notify("Select exactly one healer token.");
      showMedicine(canvas.tokens.controlled[0].document);
    },
  };
  if (game.user.isActiveGM) tools.circeSpellcasting = {
    name:"circeSpellcasting",title:"Circe Spellcasting",icon:"fa-solid fa-wand-sparkles",order:95,button:true,
    onChange:()=>Promise.resolve().then(openSelectedSpellcasting).catch(notify),
  };
  tools.circeEncounterResolution = {
    name:"circeEncounterResolution",title:"Circe Encounter Resolution",icon:"fa-solid fa-flag",
    order:100,button:true,onChange:showResolution,
  };
  tools.circeCombatActions = {
    name: "circeCombatActions", title: "Circe Combat Actions", icon: "fa-solid fa-hourglass-half",
    order: 99, button: true, onChange: () => openCombatActions(),
  };
});

Hooks.on("preMoveToken", beforeMove);
bindSpellCards();
bindSpellResolution((id,card)=>combatOperation(id,"sustain",null,{card}));
Hooks.on("moveToken", afterMove);
let panelEncounter;
function refreshEncounter() {
  const combat = viewedEncounter(game);
  if (combat !== panelEncounter) {
    panelEncounter = combat;
    selection = "";
    reposition = null;
    tacticalHold = false;
    tacticalOffer = null;
  }
  if (combat) reconcile(combat);
  render();
  scheduleTactics();
}

for (const hook of ["createCombat", "deleteCombat", "canvasReady"]) Hooks.on(hook, refreshEncounter);
Hooks.on("updateCombat", (combat, changes) => {
  if ("active" in changes || "scene" in changes || "round" in changes || "turn" in changes) {
    if (combat === viewedEncounter(game)) reposition = null;
    refreshEncounter();
  } else if (combat === viewedEncounter(game)) {
    render();
    if (changes.flags?.[MODULE] && Object.hasOwn(changes.flags[MODULE],"encounterResolution")) scheduleTactics();
  }
});
Hooks.on("combatTurnChange", combat => {
  if (combat === viewedEncounter(game)) refreshEncounter();
});
Hooks.on("renderCombatTracker", () => {
  if (viewedEncounter(game) !== panelEncounter) refreshEncounter();
});
for (const hook of ["createCombatant", "updateCombatant", "deleteCombatant"]) {
  Hooks.on(hook, combatant => {
    if (combatant.parent === viewedEncounter(game)) refreshEncounter();
  });
}
function actorUpdated(actor) {
  const combat = viewedEncounter(game);
  if (actor === combat?.combatant?.actor && combat) reconcile(combat);
  if (panel) render();
  scheduleTactics();
}

for (const hook of ["createItem", "updateItem", "deleteItem"]) {
  Hooks.on(hook, item => {
    if (["condition", "effect"].includes(item.type)) actorUpdated(item.actor);
    else if (panel && item.actor) render();
  });
}
Hooks.on("updateActor", actorUpdated);
Hooks.on("circe.vitalitySettled", actorUpdated);
Hooks.on("pf2e.startTurn",(combatant,combat)=>{
  if (combat===viewedEncounter(game)) actorUpdated(combatant.actor);
});
Hooks.on("updateUser", (user,changes,_options,userId)=>{
  const path="flags." + MODULE + ".reactionAnswer";
  if (writer() && user.id===userId && (foundry.utils.hasProperty(changes,path) || Object.hasOwn(changes,path))) {
    void handleReactionAnswer(user);
  }
  refreshEncounter();
});
Hooks.on("pauseGame", () => { render(); scheduleTactics(); });
Hooks.once("ready", refreshEncounter);


// A managed hit applies damage to its bound target. Keep the native attack
// card and its check details without also offering an independent damage roll.
Hooks.on("renderChatMessageHTML", (message, html) => {
  const options = message.flags?.pf2e?.context?.options;
  if (message.flags?.pf2e?.context?.action !== "strike" ||
      !options?.some(option => option.startsWith("circe:strike:"))) return;
  for (const button of html.querySelectorAll?.('button[data-action="strike-damage"], button[data-action="strike-critical"]') ?? []) {
    button.remove();
  }
});
Hooks.on("targetToken", user => { if (user.id === game.user.id) render(); });
