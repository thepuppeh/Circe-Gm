// SPDX-License-Identifier: AGPL-3.0-only
import {viewedEncounter} from "./combat.mjs";
import {tokenAnchor} from "./combat-actions.mjs";
import {renderIntervention} from "./gm-intervention.mjs";
import {executeSpell,nativeSpellChoices,prepareSpell} from "./spellcasting.mjs";
import {decideVitalityIntervention,recoverInterruptedVitality,vitalityState} from "./vitality.mjs";

let panel;
export const targetedTokens=()=>Array.from(game.user.targets,token=>token.document);

export function spellContextMatches(caster,targets,positions) {
  const scene=caster.parent;
  const current=targetedTokens().map(token=>token.uuid).sort();
  return canvas.scene===scene && current.join("|")===targets.map(token=>token.uuid).sort().join("|") &&
    [caster,...targets].every(token=>scene.tokens.get(token.id)===token && token.object && !token.object.isAnimating &&
      tokenAnchor(token)===positions.get(token.uuid));
}

function node(parent,tag,text) {
  const element=document.createElement(tag);
  if (text) element.textContent=text;
  parent.append(element);
  return element;
}

export async function showSpellcasting(caster,combatCast) {
  if (!game.user.isActiveGM || !caster?.actor) return ui.notifications.warn("Select a caster as the active GM.");
  panel?.remove();
  const holder=panel=node(document.body,"section");
  holder.className="circe-combat-actions";
  holder.setAttribute("aria-label","Circe Spellcasting");
  node(holder,"strong",`Spellcasting · ${caster.name}`);
  node(holder,"button","Close").onclick=()=>holder.remove();
  const select=node(node(holder,"label","Spell "),"select");
  select.setAttribute("aria-label","Prepared or known spell");
  const resource=node(holder,"p");
  const result=node(holder,"p");
  const review=node(holder,"div");
  const button=node(holder,"button","Cast through Foundry");
  let choices=[];
  let busy=false;
  function describe() {
    const choice=choices.find(item=>item.key===select.value);
    const target=targetedTokens().map(token=>token.name).join(", ");
    const parts=[target ? `Selected targets: ${target}` : "No targets selected"];
    if (choice) {
      const {kind,value,cost}=choice.resource;
      if (kind!=="at-will") parts.push(`${value ?? 0} available · ${cost} ${kind==="focus" ? "Focus Points" : "use"} to cast`);
      const statistic=choice.entry.statistic.withRollOptions({item:choice.spell});
      if (choice.spell.isAttack) parts.push(`Spell attack ${statistic.check.mod>=0 ? "+" : ""}${statistic.check.mod}`);
      if (choice.spell.system.defense?.save) parts.push(`Spell DC ${statistic.dc.value}`);
    }
    resource.textContent=parts.join(" · ");
    button.disabled=busy || !choice;
  }
  async function refresh() {
    const value=select.value;
    await recoverInterruptedVitality(caster.actor);
    choices=(await nativeSpellChoices(caster.actor)).filter(item=>item.available);
    select.replaceChildren(...choices.map(choice=>new Option(
      `${choice.name} · Rank ${choice.rank} · ${choice.cost} action${choice.cost===1 ? "" : "s"} · ${choice.entry.name}`,choice.key)));
    if (choices.some(choice=>choice.key===value)) select.value=value;
    review.replaceChildren();
    const ticket=vitalityState(caster.actor).intervention?.current;
    if (ticket) renderIntervention(review,ticket,async(kind,id)=>{
      await decideVitalityIntervention(caster.actor,kind,id);
      await refresh();
    },{waiting:busy});
    if (!choices.length) result.textContent="No supported spells with an available casting resource. Open the native sheet for other spells.";
    describe();
    if (ticket) button.disabled=true;
  }
  select.onchange=describe;
  button.onclick=async()=>{
    busy=true;
    describe();
    try {
      const combat=viewedEncounter(game);
      if (!combatCast && combat?.started) throw Error("Use Spellcasting in Circe Combat Actions during an encounter.");
      const targets=targetedTokens();
      const positions=new Map([caster,...targets].map(token=>[token.uuid,tokenAnchor(token)]));
      const input={caster,key:select.value,targets,positions,combat:combat?.started ? combat : null};
      if (combatCast) {
        await combatCast(input);
        result.textContent="Check the combat panel and native spell card for the result.";
      } else {
        const plan=await prepareSpell(input);
        await executeSpell(plan,foundry.utils.randomID(),()=>!viewedEncounter(game)?.started && spellContextMatches(caster,targets,positions));
        result.textContent="Cast recorded on the native spell card.";
      }
    } catch(error) {result.textContent=error.message;}
    finally {
      busy=false;
      try {await refresh();}
      catch(error) {result.textContent=error.message;}
    }
  };
  await refresh();
}
