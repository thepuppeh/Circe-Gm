// SPDX-License-Identifier: AGPL-3.0-only
import {encounterTurn} from "./combat-actions.mjs";
import {conditionActive} from "./conditions.mjs";
import {confirmedSpell,linkedSpellRegions} from "./spell-outcomes.mjs";
import {vitalityOperation} from "./vitality.mjs";

const MODULE="circe-pf2e-gm";
const FLAG="spellSustain";

export function sustainWindow(castRound,lastRound,round,limit=100) {
  if (!Number.isInteger(castRound) || !Number.isInteger(round)) return false;
  const prior=lastRound ?? castRound;
  return Number.isInteger(prior) && round===prior+1 && round-castRound<limit;
}

export function sustainLimit(duration) {
  const text=String(duration ?? "").trim().toLowerCase();
  if (text==="" || text==="sustained") return 100;
  const match=/^(?:sustained(?: up to)? )?(\d+) (rounds?|minutes?|hours?)$/.exec(text);
  if (!match) return null;
  return Number(match[1])*(match[2].startsWith("round") ? 1 : match[2].startsWith("minute") ? 10 : 600);
}

function linkedEffects(source) {
  const actors=new Set(Array.from(source.caster.parent.tokens,token=>token.actor).filter(Boolean));
  return [...actors].flatMap(actor=>actor.itemTypes.effect.filter(effect=>
    effect.getFlag(MODULE,"spellCastCard")===source.card.id && !effect.system.expired && !effect.remainingDuration?.expired));
}

export function prepareSustain(card,combat,member) {
  const source=confirmedSpell(card);
  const turn=encounterTurn(combat);
  const limit=sustainLimit(source?.spell.system.duration?.value);
  if (!source?.result.resolution.sustained || source.result.resolution.combat!==combat.id ||
      source.caster.uuid!==member.token?.uuid || turn?.id!==member.id ||
      !limit || !sustainWindow(source.result.resolution.round,card.getFlag(MODULE,FLAG)?.round,turn.round,limit))
    throw Error("This spell has no eligible Sustain on the current turn.");
  if (["confused","fascinated","unconscious"].some(slug=>conditionActive(member.actor,slug)))
    throw Error("The caster needs GM adjudication before using this Concentrate action.");
  if (!linkedEffects(source).length && !linkedSpellRegions(card).length)
    throw Error("Link a verified native effect or place the spell’s native region before using Circe’s Sustain.");
  return {source,turn,combat,member,limit};
}

export function executeSustain(plan,id,stillValid) {
  const {source,turn,member}=plan;
  return vitalityOperation(source.actor,`sustain:${id}`,`Sustain ${source.spell.name}`,async()=>{
    if (!stillValid() || !sustainWindow(source.result.resolution.round,source.card.getFlag(MODULE,FLAG)?.round,turn.round,plan.limit))
      throw Error("The turn or sustained spell changed.");
    const native=game.pf2e.actions.get("sustain");
    const [result]=typeof native?.use==="function" ? await native.use({actors:[member.actor]}) : [];
    if (!result?.message?.id || !stillValid()) throw Error("Verify the native Sustain action before continuing.");
    const effects=linkedEffects(source).filter(effect=>effect.origin?.uuid===source.actor.uuid &&
      effect.system.duration.unit==="rounds" && effect.system.duration.value===1 && effect.system.duration.expiry==="turn-end");
    for (const effect of effects) await effect.update({
      "system.start.value":game.time.worldTime,"system.start.initiative":member.initiative,
    });
    await source.card.setFlag(MODULE,FLAG,{round:turn.round,message:result.message.id});
    return {spellMessage:source.card.id,sustainMessage:result.message.id,extended:effects.length};
  });
}
