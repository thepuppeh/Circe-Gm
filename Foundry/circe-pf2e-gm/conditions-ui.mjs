// SPDX-License-Identifier: AGPL-3.0-only
import { actorsNeedingClockRefresh, changeNativeCondition, conditionDocuments, conditionRevision, conditionValue, effectDuration } from "./conditions.mjs";
import { requestGMIntervention } from "./gm-intervention.mjs";

let panel, selectedActor, pending=false, notice="", conditionChoice="";
const canEdit = actor => game.user?.isActiveGM === true && actor?.isOwner;
const visibleTo = (actor,item) => canEdit(actor) || (item.isIdentified !== false && !item.system?.unidentified);

function node(parent,tag,text) {
  const part = document.createElement(tag);
  if (text) part.textContent=text;
  parent.append(part);
  return part;
}

function control(parent,label,fn,enabled=true) {
  const button=node(parent,"button",label);
  button.type="button";
  button.disabled=!enabled || pending;
  button.onclick=fn;
}

async function edit(actor,intent,run) {
  if (pending || selectedActor!==actor || !canEdit(actor)) return;
  pending=true;
  for (const button of panel?.querySelectorAll("button") ?? []) button.disabled=true;
  notice="";
  try {
    const result=await run();
    notice=result?.reason ?? "";
  } catch(error) {
    console.warn("Circe native condition or effect",error);
    await requestGMIntervention({key:"condition:"+actor.uuid,category:"unverified",intent,
      reason:"Review the actor’s native sheet. Resume refreshes the panel without repeating the change."});
  } finally {pending=false; render();}
}

function render() {
  if (!panel) return;
  const actor=selectedActor;
  panel.replaceChildren();
  const heading=node(panel,"div");
  heading.className="circe-combat-row";
  node(heading,"strong","Conditions & Effects");
  control(heading,"Close",()=>{panel.remove();panel=null;});
  if (!actor?.isOwner) {
    node(panel,"p","Select a token you own or open this from Circe Combat Actions.");
    return;
  }
  node(panel,"p",actor.name);
  control(panel,"Open native actor sheet",()=>actor.sheet.render({force:true}));
  if (notice) node(panel,"p",notice);
  if (canEdit(actor)) {
    const controls=node(panel,"div");
    controls.className="circe-combat-row";
    const choices=node(controls,"select");
    choices.setAttribute("aria-label","PF2e condition to apply");
    const options=Object.entries(CONFIG.PF2E.conditionTypes).map(([slug,name])=>[slug,game.i18n.localize(name)])
      .sort((a,b)=>a[1].localeCompare(b[1]));
    for (const [slug,name] of options) node(choices,"option",name).value=slug;
    if (conditionChoice) choices.value=conditionChoice;
    choices.onchange=()=>{conditionChoice=choices.value;};
    control(controls,"Apply condition",()=>edit(actor,"Apply a native PF2e condition",
      ()=>changeNativeCondition(actor,{kind:"apply",slug:choices.value})));
  }
  for (const item of conditionDocuments(actor).filter(item=>visibleTo(actor,item))) {
    const row=node(panel,"div");
    row.className="circe-combat-row";
    const value=conditionValue(item);
    const granted=item.isLocked || item.inMemoryOnly;
    node(row,"span",item.name + (Number.isInteger(value) && !/ \d+$/.test(item.name) ? " "+value : "") +
      (item.active===false ? " · Suppressed" : "") + (granted ? " · Managed by its source" : ""));
    if (canEdit(actor) && !granted && item.slug!=="persistent-damage") {
      for (const [kind,label] of [["increase","Increase"],["reduce","Reduce"],["remove","Remove"]]) {
        if (kind!=="remove" && !Number.isInteger(value)) continue;
        const expected=conditionRevision(item);
        control(row,label+" "+item.slug,()=>edit(actor,"Change "+item.name,()=>changeNativeCondition(actor,{kind,id:item.id,expected})));
      }
    }
  }
  node(panel,"h3","Native effects");
  for (const item of (actor.itemTypes?.effect ?? []).filter(item=>visibleTo(actor,item))) {
    const row=node(panel,"div");
    row.className="circe-combat-row";
    node(row,"span",[item.name,effectDuration(item)].filter(Boolean).join(" · "));
    control(row,"Open "+item.name,()=>item.sheet.render({force:true}));
  }
}

export function showConditions(actor) {
  if (pending && actor!==selectedActor) return;
  if (selectedActor!==actor) conditionChoice="";
  selectedActor=actor;
  notice="";
  if (!panel) {
    panel=node(document.body,"section");
    panel.className="circe-combat-actions circe-condition-panel";
    panel.setAttribute("aria-label","Conditions & Effects");
  }
  render();
}

Hooks.on("getSceneControlButtons",controls=>{
  const tools=controls.tokens?.tools;
  if (!tools || game.system.id!=="pf2e") return;
  tools.circeConditions={name:"circeConditions",title:"Circe Conditions & Effects",icon:"fa-solid fa-list-check",
    order:101,button:true,onChange:()=>{
      const tokens=canvas.tokens.controlled;
      showConditions(tokens.length===1 ? tokens[0].actor : game.user.character);
    }};
});
for (const hook of ["updateCombat","deleteCombat"]) Hooks.on(hook,render);
Hooks.on("updateWorldTime",()=>{
  // PF2e skips its world-clock refresh when a tracker is running. Actors
  // outside every active encounter still need native effect preparation.
  if (game.system.id === "pf2e" && game.combat?.started) {
    const effects=game.pf2e?.effectTracker?.effects;
    if (Array.isArray(effects)) {
      for (const actor of actorsNeedingClockRefresh(effects,Array.from(game.combats))) actor.reset();
    }
  }
  render();
});
for (const hook of ["createItem","updateItem","deleteItem"]) Hooks.on(hook,item=>{
  if (selectedActor?.uuid===item.actor?.uuid && ["condition","effect"].includes(item.type)) render();
});
