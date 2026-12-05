// SPDX-License-Identifier: AGPL-3.0-only
import {viewedEncounter} from "./combat.mjs";
import {degrees} from "./combat-strikes.mjs";
import {renderIntervention} from "./gm-intervention.mjs";
import {applyLinkedSpellEffect,confirmedSpell,inspectSpellTargets,linkedSpellEffects,linkedSpellRegions,OUTCOME,resolveSpellCard}
  from "./spell-outcomes.mjs";
import {prepareSustain} from "./spell-sustain.mjs";
import {decideVitalityIntervention,recoverInterruptedVitality,vitalityState} from "./vitality.mjs";

const MODULE="circe-pf2e-gm";
let panel, sustain, updatePanel;

function node(parent,tag,text) {
  const element=document.createElement(tag);
  if (text) element.textContent=text;
  parent.append(element);
  return element;
}

function field(parent,label,tag) {
  const control=node(node(parent,"label",label),tag);
  control.setAttribute("aria-label",label.trim());
  return control;
}

export function mostRecentSpell(token) {
  return token && [...game.messages].reverse().find(card=>card.speaker.scene===token.parent.id &&
    card.speaker.token===token.id && card.getFlag(MODULE,"spellCast") && confirmedSpell(card));
}

export async function showSpellResolution(card) {
  const source=confirmedSpell(card);
  if (!game.user.isActiveGM || !source) throw Error("The native cast has no verified Circe receipt.");
  panel?.remove();
  const holder=panel=node(document.body,"section");
  holder.className="circe-combat-actions";
  holder.setAttribute("aria-label","Circe Spell Resolution");
  node(holder,"strong",`${source.spell.name} · Rank ${source.result.rank}`);
  node(holder,"button","Close").onclick=()=>holder.remove();
  const status=node(holder,"p");
  const input=node(holder,"div");
  const outcomes=node(holder,"div");
  const review=node(holder,"div");
  const area=source.spell.system.area;
  const region=area ? field(input,"Native area ","select") : null;
  if (area) node(input,"button","Place native area").onclick=()=>source.spell.placeTemplate(card);
  const exclude=area?.type==="emanation" ? field(input,"Exclude caster ","input") : null;
  if (exclude) exclude.type="checkbox";
  const confirm=field(input,"I checked target restrictions and any effects already applied ","input");
  confirm.type="checkbox";
  const mode=source.spell.damageKinds.size===2 ? field(input,"Native damage or healing mode ","select") : null;
  if (mode) mode.replaceChildren(new Option("GM adjudication",""),new Option("Damage","damage"),new Option("Healing","healing"));
  const preview=node(input,"p");
  const resolve=node(input,"button","Resolve through Foundry");
  const effects=await linkedSpellEffects(source.spell);
  let busy=false;
  const selection=()=>({region:region?.value,excludeCaster:exclude?.checked,kind:mode?.value || null,gmConfirmed:confirm.checked,
    selected:Array.from(game.user.targets,token=>token.document)});
  function report(error) {status.textContent=error.message;}
  async function refresh() {
    if (!holder.isConnected) return;
    const saved=card.getFlag(MODULE,OUTCOME);
    if (region) {
      const current=region.value;
      region.replaceChildren(...linkedSpellRegions(card).map(doc=>new Option(doc.name,doc.id)));
      if (Array.from(region.options).some(option=>option.value===current)) region.value=current;
    }
    if (!saved) {
      try {
        const targets=inspectSpellTargets(source,selection());
        preview.textContent=targets.map(row=>source.caster.parent.tokens.get(row.id).name).join(", ");
      } catch(error) {preview.textContent=error.message;}
    }
    input.hidden=Boolean(saved?.complete);
    confirm.parentElement.hidden=Boolean(saved);
    resolve.disabled=busy || (!saved && !confirm.checked);
    outcomes.replaceChildren();
    for (const result of saved?.rows ?? []) {
      const target=source.caster.parent.tokens.get(result.token);
      if (!target) continue;
      const health=Number.isFinite(result.before) ? `${result.before} → ${result.after} HP` :
        result.amount===0 ? "No damage" : "";
      node(outcomes,"p",[target.name,degrees[result.degree],health,result.manual && "GM adjudication"].filter(Boolean).join(" · "));
      if (effects.length) {
        const row=node(outcomes,"div");
        const effect=field(row,"Native linked effect ","select");
        effect.replaceChildren(...effects.map(item=>new Option(item.name,item.uuid)));
        const value=field(row,"Condition value, if specified ","input");
        value.type="number";
        value.min="1";
        node(row,"button","Confirm effect for this outcome").onclick=async()=>{
          try {
            if (!await foundry.applications.api.DialogV2.confirm({window:{title:"Apply native spell effect"},
              content:"Confirm that the spell lists this effect for this target and outcome.",rejectClose:false})) return;
            await applyLinkedSpellEffect(card,target.id,effect.value,value.valueAsNumber);
            status.textContent="Native effect recorded.";
          } catch(error) {report(error);}
          await refresh();
        };
      }
    }
    const combat=viewedEncounter(game);
    const member=combat?.combatants.find(entry=>entry.token?.uuid===source.caster.uuid);
    if (sustain && member && source.result.resolution.sustained) {
      const button=node(outcomes,"button","Sustain · 1 action");
      try {prepareSustain(card,combat,member);}
      catch(error) {button.disabled=true;button.title=error.message;}
      button.onclick=async()=>{await sustain(member.id,card);await refresh();};
    }
    review.replaceChildren();
    const actors=new Set([source.actor,...(saved?.targets ?? []).map(row=>source.caster.parent.tokens.get(row.id)?.actor)].filter(Boolean));
    for (const actor of actors) {
      await recoverInterruptedVitality(actor);
      const ticket=vitalityState(actor).intervention?.current;
      if (ticket) renderIntervention(review,ticket,async(kind,id)=>{
        await decideVitalityIntervention(actor,kind,id);
        await refresh();
      },{waiting:busy});
    }
  }
  input.onchange=()=>void refresh().catch(report);
  updatePanel=()=>void refresh().catch(report);
  resolve.onclick=async()=>{
    busy=true;
    resolve.disabled=true;
    try {await resolveSpellCard(card,selection());status.textContent="Native outcomes recorded.";}
    catch(error) {report(error);}
    finally {busy=false;await refresh();}
  };
  await refresh();
}

export function bindSpellResolution(onSustain) {
  sustain=onSustain;
  for (const hook of ["targetToken","createRegion","updateRegion","deleteRegion"]) Hooks.on(hook,()=>updatePanel?.());
  Hooks.on("renderChatMessageHTML",(card,html)=>{
    if (!card.getFlag(MODULE,"spellCast")) return;
    if (card.getFlag(MODULE,OUTCOME)) {
      html.querySelectorAll('[data-action="spell-save"],[data-action="spell-damage"]')
        .forEach(element=>element.remove());
    }
    if (!game.user.isActiveGM) return;
    const area=html.querySelector(".card-buttons") ?? html.querySelector(".message-content");
    if (area) node(area,"button","Review or resolve in Circe").onclick=()=>showSpellResolution(card)
      .catch(error=>ui.notifications.warn(error.message));
  });
}
