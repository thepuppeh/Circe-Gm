// SPDX-License-Identifier: AGPL-3.0-only
import {advanceClock,campSite,clockGM,clockSnapshot,displayTime,inspectCamp,interveneClock,updateCamp,worldTick}
  from "./campaign-clock.mjs";
import {accommodations,campWatcher,PREPARATION_TIME,preparationEligibility,restEligibility} from "./rest-camp.mjs";
import {preparationEffects} from "./rest-foundry.mjs";
import {renderIntervention} from "./gm-intervention.mjs";

let panel;
const minutes=seconds=>Math.floor(seconds/60)+" min";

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

function select(parent,name,options) {
  const input=node(node(parent,"label",name+" "),"select");
  input.setAttribute("aria-label",name);
  for (const [id,label] of options) input.add(new Option(label,id));
  return input;
}

function planControls(body,people,button) {
  if (!people.length) {node(body,"p","Bind a native party or choose a character in Exploration first.");return;}
  const kind=select(body,"Accommodation",Object.entries(accommodations));
  const shelter=select(body,"Shelter",[["exposed","Exposed, reduced healing"],["sheltered","Verified shelter"]]);
  const confirmed=field(body,"Accommodation or other shelter verified",false,"checkbox");
  const exceptions=field(body,"Verified alternate sleep requirements",false,"checkbox");
  const chance=field(body,"Night encounter chance (%)",0);
  const selected=people.map(person=>{
    const row=node(body,"fieldset");
    node(row,"legend",person.name);
    if (person.gear.length) node(row,"p",person.gear.map(item=>item.name+" ×"+item.quantity).join(", "));
    if (person.armored) node(row,"p","Wearing armor");
    return {id:person.id,include:field(row,"Include "+person.name,true,"checkbox"),
      sleep:field(row,person.name+" required sleep (minutes)",480),
      watch:field(row,person.name+" watch order (0 for none)",0)};
  });
  button(body,"Set up camp",()=>{
    const participants=selected.filter(row=>row.include.checked);
    const ordering=participants.filter(row=>row.watch.valueAsNumber>0);
    if (new Set(ordering.map(row=>row.watch.valueAsNumber)).size!==ordering.length ||
        participants.some(row=>!Number.isInteger(row.watch.valueAsNumber)||row.watch.valueAsNumber<0))
      throw Error("Give each watcher a different positive order.");
    const watches=ordering.sort((a,b)=>a.watch.valueAsNumber-b.watch.valueAsNumber).map(row=>row.id);
    return updateCamp("plan",{kind:kind.value,shelter:shelter.value,confirmed:confirmed.checked,
      confirmedExceptions:exceptions.checked,chance:chance.valueAsNumber,members:participants.map(row=>row.id),watches,
      sleep:Object.fromEntries(participants.map(row=>[row.id,row.sleep.valueAsNumber]))});
  });
}

function progressControls(body,info,button) {
  const {state,people,supplies}=info,camp=state.camp,now=worldTick();
  const blocked=Boolean(state.intervention?.current||camp.pending);
  node(body,"p",camp.site.name+" · "+accommodations[camp.kind]+" · "+camp.shelter+" · "+camp.status);
  node(body,"p",minutes(camp.progress)+" of "+minutes(camp.duration)+" planned elapsed");
  if (supplies.totals) node(body,"p",supplies.totals.food+" food portions · "+supplies.totals.water+" drinking-water portions");
  if (!camp.watches.length) node(body,"p","No watch is assigned.");
  for (const watch of camp.watches) {
    const member=camp.participants.find(row=>row.id===watch.id);
    const senses=member.senses.length ? " · "+member.senses.join(", ") : "";
    node(body,"p",member.name+" on watch · "+minutes(watch.start)+" to "+minutes(watch.end)+
      (Number.isFinite(member.perception)?" · Perception "+member.perception:"")+senses);
  }
  const activity=(kind,interval)=>advanceClock({id:foundry.utils.randomID(),before:worldTick(),
    kind,camp:camp.id,minutes:interval?.valueAsNumber});
  if (["planned","resting","paused"].includes(camp.status)) {
    const interval=field(body,"Sleep interval (minutes)",Math.ceil((camp.duration-camp.progress)/60));
    if (!blocked && camp.progress<camp.duration) button(body,camp.status==="paused"?"Resume rest":"Advance rest",()=>{
      if (!Number.isInteger(interval.valueAsNumber)||interval.valueAsNumber<1)
        throw Error("Enter a positive interval.");
      return activity("camp",interval);
    });
    if (!blocked && camp.status!=="paused") button(body,"Interrupt rest",()=>updateCamp("pause",{camp:camp.id}));
    if (!blocked) button(body,"Abandon rest",()=>updateCamp("abandon",{camp:camp.id}));
  }
  if (camp.encounter && state.intervention?.current?.key===camp.encounter) {
    node(body,"p","Use Exploration to confirm the disturbance and prepare combat if needed.");
    const watcher=campWatcher(camp,Math.max(0,camp.progress-1));
    if (watcher && !camp.pending && !camp.detection) {
      const dc=field(body,"GM-confirmed watch DC",15);
      button(body,"Secret Perception check for "+watcher.name,
        ()=>updateCamp("watch",{camp:camp.id,actor:watcher.id,dc:dc.valueAsNumber}));
    }
    if (camp.detection && !camp.detection.reviewed)
      node(body,"p",camp.detection.detected?"The watcher detected the disturbance.":"The watcher did not detect the disturbance.");
  }
  if (state.intervention?.current)
    renderIntervention(body,state.intervention.current,(kind,id)=>button.run(()=>interveneClock(kind,id)),{waiting:false});
  if (camp.status==="complete" && Object.values(camp.rest).some(row=>row?.status==="complete")) {
    node(body,"p",minutes(camp.prepProgress)+" of 60 min for preparations");
    if (!blocked && camp.prepProgress<PREPARATION_TIME)
      button(body,camp.prepProgress?"Continue preparations":"Spend the preparation hour",()=>activity("preparations"));
  }
  for (const member of camp.participants) {
    const actor=game.actors.get(member.id),current=people.find(person=>person.id===member.id),prior=state.campHistory?.[member.id];
    if (!current || !actor) continue;
    const row=node(body,"fieldset");
    node(row,"legend",member.name);
    node(row,"p",minutes(member.completed)+" asleep · "+current.hp+"/"+current.maxHP+" HP"+
      (current.conditions.length?" · "+current.conditions.join(", "):""));
    const healing=current.standardHealing;
    if (healing!=null && !camp.rest[member.id]) {
      const gain=camp.shelter==="exposed"&&healing>0 ? Math.max(1,Math.floor(healing/2)) : healing;
      node(row,"p","Expected healing · up to "+gain+" HP, subject to eligibility");
    }
    if (camp.rest[member.id]?.status==="complete") node(row,"p","Confirmed recovery · "+camp.rest[member.id].healed+" HP");
    const restReason=restEligibility(camp,member,prior,now);
    if (camp.status==="complete" && restReason && !camp.rest[member.id]) node(row,"p",restReason);
    if (!blocked&&!restReason) button(row,"Apply recovery for "+member.name,
      ()=>updateCamp("recover",{camp:camp.id,actor:member.id}));
    if (camp.prep[member.id]?.status==="complete") node(row,"p","Daily preparations complete");
    if (camp.status==="complete") button(row,"Open "+member.name+"’s sheet",()=>actor.sheet.render(true));
    if (!blocked&&!preparationEligibility(camp,member,prior,now)) {
      const choices=preparationEffects(actor).map(effect=>[effect.id,effect.name]);
      const effects=select(row,"GM-confirmed effects ending at preparations",choices);
      effects.multiple=true;
      for (const option of effects.options) option.selected=false;
      button(row,"Confirm daily preparations for "+member.name,
        ()=>updateCamp("prepare",{camp:camp.id,actor:member.id,effects:Array.from(effects.selectedOptions,option=>option.value)}));
    }
  }
}

export function openRest() {
  if (panel?.isConnected) return panel.querySelector("button")?.focus({preventScroll:true});
  const holder=node(document.body,"section");
  holder.className="circe-combat-actions";
  holder.setAttribute("aria-label","Circe Rest and Camp");
  panel=holder;
  node(holder,"strong","Rest and Camp");
  const close=node(holder,"button","Close");
  close.onclick=()=>holder.remove();
  const notice=node(holder,"p");
  notice.setAttribute("role","status");
  const body=node(holder,"div");
  let busy=false;
  async function render() {
    if (!holder.isConnected) return;
    body.replaceChildren();
    const clock=displayTime();
    node(body,"p",[clock.date,clock.time].filter(Boolean).join(" ")||"Configure the Campaign Clock first.");
    if (!clockGM()) {
      const camp=clockSnapshot()?.camp;
      if (camp?.status) node(body,"p",[camp.kind,camp.place,camp.status].filter(Boolean).join(" · "));
      for (const person of camp?.participants??[]) {
        const actor=game.actors.find(row=>row.name===person.name&&row.isOwner&&row.type==="character");
        if (actor) button(body,"Open my PF2e sheet",()=>actor.sheet.render(true));
      }
      return;
    }
    const info=await inspectCamp();
    const camp=info.state.camp;
    if (camp?.status!=="abandoned" && camp) progressControls(body,info,button);
    if (!camp || ["abandoned","complete"].includes(camp.status)) {
      const setup=camp?.status==="complete" ? node(body,"details") : body;
      if (setup!==body) node(setup,"summary","Plan another rest");
      node(setup,"p",campSite(info.state).name);
      planControls(setup,info.people,button);
    }
  }
  function button(parent,label,operation) {
    const item=node(parent,"button",label);
    item.type="button";
    item.onclick=()=>void button.run(operation);
  }
  button.run=async(operation)=>{
    if (busy) return;
    busy=true;
    notice.textContent="";
    try {await operation();await render();}
    catch(error) {notice.textContent=error.message;await render().catch(()=>{});}
    finally {busy=false;}
  };
  void render().catch(error=>{notice.textContent=error.message;});
}

Hooks.on("getSceneControlButtons",controls=>{
  if (!controls.tokens || game.system?.id!=="pf2e") return;
  controls.tokens.tools.circeCamp={name:"circeCamp",title:"Circe Rest and Camp",icon:"fa-solid fa-campground",
    order:105,button:true,onChange:openRest};
});
