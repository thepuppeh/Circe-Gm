// SPDX-License-Identifier: AGPL-3.0-only
import {viewedEncounter} from "./combat.mjs";
import {remainingUses} from "./inventory.mjs";
import {eligibleTiers, executeMedicine, medicineActions, prepareMedicine} from "./medicine.mjs";
import {decideVitalityIntervention, recoverInterruptedVitality, vitalityBusy, vitalityState} from "./vitality.mjs";
import {renderIntervention} from "./gm-intervention.mjs";

let panel;

function node(tag,parent,text) {
  const element=document.createElement(tag);
  if (text) element.textContent=text;
  parent.append(element);
  return element;
}

function select(parent,label,choices) {
  const field=node("label",parent,label);
  const element=node("select",field);
  element.setAttribute("aria-label",label);
  for (const [value,name] of choices) element.add(new Option(name,value));
  return element;
}

export function showMedicine(healer,combatAction) {
  if (!game.user.isActiveGM || !healer?.actor) return ui.notifications.warn("Select a healer as the active GM.");
  panel?.remove();
  panel=node("section",document.body);
  panel.className="circe-combat-actions";
  panel.setAttribute("aria-label","Circe Medicine");
  const holder=panel;
  node("strong",holder,`Medicine · ${healer.actor.name}`);
  node("button",holder,"Close").onclick=()=>holder.remove();
  const tokens=canvas.tokens.placeables.filter(token=>!token.document.hidden && token.actor?.isOwner);
  const recipient=select(holder,"Patient",tokens.map(token=>[token.id,token.name]));
  const targeted=game.user.targets.size===1 ? [...game.user.targets][0] : null;
  recipient.value=tokens.some(token=>token.id===targeted?.id) ? targeted.id : healer.id;
  const kinds=combatAction ? ["battle","stabilize","bleed"] : ["treat","battle","stabilize","bleed"];
  const action=select(holder,"Medicine activity",kinds.map(key=>[key,medicineActions[key].name]));
  const tiers=select(holder,"Proficiency DC",eligibleTiers(healer.actor.skills?.medicine?.rank).map(dc=>[dc,`DC ${dc}`]));
  const bleedRow=node("label",holder,"Verified DC of the bleed’s source ");
  const bleedDC=node("input",bleedRow);
  Object.assign(bleedDC,{type:"number",min:"1",max:"99"});
  const result=node("p",holder);
  const intervention=node("div",holder);
  const refresh=async()=>{
    tiers.parentElement.hidden=!["treat","battle"].includes(action.value);
    bleedRow.hidden=action.value!=="bleed";
    intervention.replaceChildren();
    const patient=canvas.scene.tokens.get(recipient.value)?.actor;
    if (!patient || vitalityBusy(patient)) return;
    await recoverInterruptedVitality(patient);
    const ticket=vitalityState(patient).intervention?.current;
    if (ticket) renderIntervention(intervention,ticket,async(kind,id)=>{
      await decideVitalityIntervention(patient,kind,id);
      await refresh();
    });
  };
  action.onchange=recipient.onchange=()=>void refresh();
  const roll=node("button",holder,"Resolve Medicine");
  roll.onclick=async()=>{
    roll.disabled=true;
    result.textContent="";
    try {
      const current=viewedEncounter(game);
      if (!combatAction && current?.started) throw Error("Use the Medicine button in Circe Combat Actions during an encounter.");
      const fields={kind:action.value,healer,patient:canvas.scene.tokens.get(recipient.value),tier:Number(tiers.value),
        bleedDC:bleedDC.valueAsNumber,combat:current?.started ? current : null};
      if (combatAction) {
        await combatAction("medicine",fields);
        result.textContent="Check the combat panel for the result or any GM review.";
      } else {
        const plan=prepareMedicine(fields);
        const verified=await executeMedicine(plan,foundry.utils.randomID(),()=>canvas.scene.tokens.get(fields.patient.id)===fields.patient &&
          canvas.scene.tokens.get(healer.id)===healer && !viewedEncounter(game)?.started);
        result.textContent=`${plan.action.name} · ${verified.before} → ${verified.after} HP`;
      }
    } catch(error) {result.textContent=error.message;}
    finally {roll.disabled=false;await refresh();}
  };
  if (combatAction) {
    const items=healer.actor.itemTypes.consumable.filter(item=>item.system.damage?.kind==="healing" && remainingUses(item)>0);
    if (items.length) {
      const item=select(holder,"Self-healing consumable",items.map(item=>[item.id,`${item.name} × ${remainingUses(item)}`]));
      const use=node("button",holder,"Activate consumable");
      use.onclick=async()=>{
        use.disabled=true;
        try {await combatAction("healing-consumable",{item:item.value});}
        catch(error) {result.textContent=error.message;}
        finally {use.disabled=false;}
      };
    }
  }
  void refresh();
}
