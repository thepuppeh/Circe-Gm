// SPDX-License-Identifier: AGPL-3.0-only
import {advanceClock,discardRemainingTime,journeyDuration,supplyOverview,updateSurvival,worldTick} from "./campaign-clock.mjs";
import {editableSupplies,isWaterskin,survivalParty} from "./survival-foundry.mjs";
import {supplyProfile,survivalState} from "./survival.mjs";

function node(parent,tag,text) {
  const element=document.createElement(tag);
  if (text) element.textContent=text;
  parent.append(element);
  return element;
}

function field(parent,name,value,type="number") {
  const input=node(node(parent,"label",name+" "),"input");
  input.type=type;
  input.setAttribute("aria-label",name);
  if (type==="checkbox") input.checked=Boolean(value);
  else input.value=value;
  return input;
}

function select(parent,name,options,value) {
  const input=node(node(parent,"label",name+" "),"select");
  input.setAttribute("aria-label",name);
  for (const [id,label] of options) input.add(new Option(label,id));
  if (value) input.value=value;
  return input;
}

function confirm(title,content) {
  return foundry.applications.api.DialogV2.confirm({window:{title},content,rejectClose:false});
}

export function renderSupplies(parent,state,addButton,plannedDuration) {
  const details=node(parent,"details");
  const rules=state.survival??survivalState(worldTick());
  details.open=rules.mode!=="disabled";
  node(details,"summary","Supplies");
  const mode=select(details,"Survival mode",[["disabled","Disabled"],["standard","Standard"],["detailed","Detailed"]],rules.mode);
  const pause=field(details,"Pause for shortages",rules.pause,"checkbox");
  const warning=field(details,"Detailed exertion warning (hours)",rules.effortWarning);
  addButton(details,"Save survival settings",()=>updateSurvival("settings",{mode:mode.value,pause:pause.checked,effortWarning:warning.valueAsNumber}));
  if (rules.mode==="disabled") return;
  let duration=plannedDuration??0;
  try {if (state.journey?.status==="underway") duration=journeyDuration(state);}
  catch { /* The map shows why the selected pace is blocked. */ }
  const overview=supplyOverview(state,worldTick(),duration);
  node(details,"p",overview.totals.food+" food portions · "+overview.totals.water+" drinking-water portions · "+
    (overview.provisionDays===366 ? "At least 366" : overview.provisionDays)+" fully provisioned days");
  if (duration) node(details,"p","Remaining journey at this pace · about "+overview.requirements.food+
    " food and "+overview.requirements.water+" water portions");
  node(details,"p","Buy rations through the native merchant window. Confirm safe water before filling a waterskin.");
  for (const row of overview.shortages)
    node(details,"p",row.name+" · "+[...row.missing.map(need=>"short of "+need),
      ...row.unknown.map(need=>"verify "+need+" requirements")].join(", "));
  for (const row of overview.people) {
    const labels=[row.hungry&&"hungry",row.thirsty&&"thirsty",row.fatigued&&"Fatigued"].filter(Boolean);
    if (rules.mode==="detailed" && row.effort>0) labels.push(Math.round(row.effort/60)+" min exertion");
    if (rules.mode==="detailed" && row.hustle>0) labels.push(Math.round(row.hustle/60)+" min Hustle");
    if (row.effort>=rules.effortWarning*3600) labels.push("review rest and travel plans");
    if (labels.length) node(details,"p",row.name+" · "+labels.join(" · "));
  }
  if (overview.lastCheck) {
    const result=overview.lastCheck;
    node(details,"p",result.actor+" · "+["Critical failure","Failure","Success","Critical success"][result.degree]+
      " · "+result.people+" supplied");
  }
  const party=survivalParty(state.exploration);
  if (state.remaining?.kind==="subsist"&&!state.intervention?.current) {
    addButton(details,"Continue Subsist",()=>advanceClock({id:foundry.utils.randomID(),before:worldTick(),resume:true}));
    addButton(details,"Abandon Subsist",discardRemainingTime);
  }
  if (!party.length) return;
  const choices=party.map(row=>[row.id,row.name]);
  const person=select(details,"Supply character",choices);
  const editor=node(details,"div");
  person.onchange=()=>{
    editor.replaceChildren();
    const id=person.value,actor=game.actors.get(id),row=party.find(entry=>entry.id===id);
    const profile=supplyProfile(rules,row);
    const food=field(editor,"Daily food portions",profile.food??"");
    const water=field(editor,"Daily water portions",profile.water??"");
    const sleepExempt=field(editor,"Verified sleep exemption",profile.sleepExempt,"checkbox");
    addButton(editor,"Save requirements",()=>updateSurvival("profile",{actor:id,food:food.valueAsNumber,
      water:water.valueAsNumber,sleepExempt:sleepExempt.checked}));
    addButton(editor,"Record waking after sleep",async()=>{
      if (await confirm("Confirm sleep","Confirm the character slept and can recover from sleep-related fatigue."))
        await updateSurvival("sleep",{actor:id});
    });
    const stockItems=editableSupplies(actor);
    const stock=select(editor,"Supply item",stockItems.map(item=>[item.id,item.name]));
    const shared=field(editor,"Share this stack with party",false,"checkbox");
    stock.onchange=()=>{shared.checked=actor.items.get(stock.value)?.getFlag("circe-pf2e-gm","supply")?.shared===true;};
    stock.onchange();
    if (stockItems.length) {
      addButton(editor,"Save supply ownership",()=>updateSurvival("stock",{actor:id,item:stock.value,shared:shared.checked}));
      addButton(editor,"Confirm waterskin refill",async()=>{
        if (!isWaterskin(actor.items.get(stock.value))) throw Error("Select an owned waterskin.");
        if (await confirm("Confirm waterskin refill","Confirm that the character has reached safe drinking water and filled the selected waterskins."))
          await updateSurvival("stock",{actor:id,item:stock.value,shared:shared.checked,fill:true});
      });
    }
    const need=select(editor,"Confirmed intake",[["food","Food"],["water","Water"]]);
    const shelter=field(editor,"Sufficient shelter verified",false,"checkbox");
    addButton(editor,"Record manual intake",async()=>{
      if (await confirm("Record actual food or water","Confirm the character consumed enough and any inventory costs were already recorded in Foundry."))
        await updateSurvival("intake",{actor:id,need:need.value,shelter:shelter.checked});
    });

    const activity=node(editor,"details");
    node(activity,"summary","Forage or Subsist");
    node(activity,"p","Use Survival for wilderness foraging or Society in a settlement. Set the task DC and minimum proficiency from conditions at this site.");
    const skill=select(activity,"Subsist skill",[["survival","Survival"],["society","Society"]]);
    const dc=field(activity,"Task DC",10);
    const rank=select(activity,"Minimum proficiency",["Untrained","Trained","Expert","Master","Legendary"].map((label,i)=>[i,label]));
    const guests=select(activity,"Other creatures to support",choices.filter(([other])=>other!==id));
    guests.multiple=true;
    for (const option of guests.options) option.selected=false;
    const source=field(activity,"Safe water available as part of this task",false,"checkbox");
    addButton(activity,"Confirm eight hours of Subsist",async()=>{
      if (!await confirm("Subsist","Confirm this site has a plausible food source and sufficient time. The native check comes after the activity.")) return;
      await advanceClock({id:foundry.utils.randomID(),before:worldTick(),kind:"subsist",subsist:{actor:id,skill:skill.value,
        dc:dc.valueAsNumber,rank:Number(rank.value),guests:Array.from(guests.selectedOptions,option=>option.value),water:source.checked}});
    });
  };
  person.onchange();
}
