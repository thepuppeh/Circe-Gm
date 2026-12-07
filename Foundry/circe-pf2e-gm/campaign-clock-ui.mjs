// SPDX-License-Identifier: AGPL-3.0-only
import {activityLimits,durationLimits,parseDate} from "./campaign-calendar.mjs";
import {advanceClock,calendarTick,clockConfig,clockGM,clockSnapshot,clockState,configureClock,discardRemainingTime,displayTime,finishEvent,interveneClock,
  publicSchedule,requestCalendar,scheduleEvent,worldTick} from "./campaign-clock.mjs";
import {renderIntervention} from "./gm-intervention.mjs";

let panel;

function element(parent,tag,text) {
  const item=document.createElement(tag);
  if (text) item.textContent=text;
  parent.append(item);
  return item;
}

function field(parent,name,tag="input",type) {
  const item=element(element(parent,"label",name+" "),tag);
  item.setAttribute("aria-label",name);
  if (type) item.type=type;
  return item;
}

function select(parent,name,options) {
  const item=field(parent,name,"select");
  item.replaceChildren(...options.map(([value,label])=>new Option(label,value)));
  return item;
}

function button(parent,label,callback) {
  const item=element(parent,"button",label);
  item.type="button";
  item.onclick=callback;
  return item;
}

function dateText(tick) {
  try {
    const {date,time}=displayTime(tick);
    return date ? `${date} · ${time}` : `Campaign second ${tick}`;
  } catch {return `Campaign second ${tick}`;}
}

function details(parent,label) {
  const item=element(parent,"details");
  element(item,"summary",label);
  return item;
}

export function openClock() {
  if (panel?.holder.isConnected) return panel.holder.querySelector("button")?.focus({preventScroll:true});
  const holder=element(document.body,"section");
  holder.className="circe-combat-actions circe-campaign-clock";
  holder.setAttribute("aria-label","Circe Campaign Clock");
  element(holder,"strong","Campaign Clock");
  button(holder,"Close",()=>holder.remove());
  const current=element(holder,"p");
  const elapsed=element(holder,"p");
  const upcoming=element(holder,"div");
  const decision=element(holder,"div");
  const status=element(holder,"p");
  status.setAttribute("role","status");
  const gm=clockGM();
  let busy=false;
  async function refresh() {
    if (!holder.isConnected) return;
    try {
      const reading=displayTime();
      current.textContent=reading.date ? `${reading.date} · ${reading.time} · ${reading.period}` : "Choose a campaign calendar.";
      const minutes=Math.trunc(Math.abs(reading.elapsed)/60);
      elapsed.textContent=`Elapsed: ${reading.elapsed<0 ? "−" : ""}${Math.floor(minutes/1440)} d ${Math.floor(minutes/60)%24} h ${minutes%60} min`;
      const state=gm && clockGM() ? await clockState() : null;
      const source=state?.events ?? publicSchedule().events ?? [];
      const events=source.filter(event=>["pending","due"].includes(event.status)).sort((a,b)=>a.tick-b.tick);
      if (state) events.push(...source.filter(event=>["done","skipped"].includes(event.status)).slice(-10).reverse());
      upcoming.replaceChildren();
      for (const event of events) {
        const row=element(upcoming,"div");
        element(row,"span",`${event.title} · ${dateText(event.tick)}${event.status!=="pending" ? " · "+event.status : ""}`);
        if (state && !event.public) element(row,"span"," · GM only");
        if (event.status==="due" && state && state.intervention?.current?.key!==event.id)
          button(row,"Mark resolved",()=>run(()=>finishEvent(event.id,"done")));
      }
      decision.replaceChildren();
      if (state?.intervention?.current) renderIntervention(decision,state.intervention.current,
        (kind,id)=>run(()=>interveneClock(kind,id)),{waiting:busy});
      else if (state?.remaining) {
        button(decision,"Continue remaining time",()=>run(()=>advanceClock(operation({resume:true}))));
        button(decision,"Discard remaining time",()=>run(discardRemainingTime));
      }
    } catch (error) {status.textContent=error.message;}
  }

  const operation=fields=>({id:foundry.utils.randomID(),before:worldTick(),...fields});
  async function run(callback) {
    if (busy) return;
    busy=true;
    status.textContent="";
    try {
      const result=await callback();
      if (typeof result==="string") status.textContent=result;
    } catch (error) {status.textContent=error.message;}
    finally {busy=false;await refresh();}
  }

  if (gm) {
    const activity=details(holder,"Advance campaign time");
    activity.open=true;
    const kind=select(activity,"Activity",[["wait","Wait"],["conversation","Short interaction"],["exploration","Exploration"],
      ["rest","Rest"],["travel","Travel"],["downtime","Downtime"]]);
    const minutes=field(activity,"Minutes","input","number");
    const note=field(activity,"Activity details","textarea");
    note.maxLength=500;
    const estimate=button(activity,"Suggest duration",()=>run(async()=>{
      const selected=kind.value;
      const {suggested,ceiling,fixed}=durationLimits(clockConfig(),selected);
      if (fixed || !note.value.trim()) {
        minutes.value=String(suggested);
        return "Suggested duration ready for GM review.";
      }
      try {
        const result=await requestCalendar("calendar-estimate",{kind:selected,details:note.value.trim(),
          ceiling,suggested,clock:clockSnapshot(),models:{planner:game.settings.get("circe-pf2e-gm","model_planner")}});
        if (kind.value!==selected) return;
        minutes.value=String(result.minutes);
        return "Suggested duration ready for GM review.";
      } catch {
        if (kind.value!==selected) return;
        minutes.value=String(suggested);
        return "The bridge could not estimate the activity. Review the default duration.";
      }
    }));
    const apply=button(activity,"Advance time",()=>run(()=>{
      if (!clockConfig().mode) throw Error("Set up the calendar first.");
      return advanceClock(operation({kind:kind.value,minutes:minutes.valueAsNumber}));
    }));
    const setLimit=()=>{
      const limit=durationLimits(clockConfig(),kind.value);
      minutes.value=String(limit.suggested);
      minutes.min="1";
      minutes.max=String(limit.ceiling);
      minutes.disabled=limit.fixed;
      estimate.disabled=limit.fixed;
    };
    kind.onchange=setLimit;
    setLimit();

    const events=details(holder,"Schedule an event or deadline");
    const title=field(events,"Event name");
    title.maxLength=120;
    const after=field(events,"Minutes from now","input","number");
    const at=field(events,"Or schedule for year-month-day HH:MM");
    const visible=field(events,"Visible to players","input","checkbox");
    const interrupt=field(events,"Interrupt waits and travel","input","checkbox");
    button(events,"Schedule event",()=>run(async()=>{
      if (!clockConfig().mode) throw Error("Set up the calendar first.");
      if (Boolean(at.value.trim())===Boolean(after.value)) throw Error("Enter either a date or minutes from now.");
      if (!at.value.trim() && (!Number.isSafeInteger(after.valueAsNumber) || after.valueAsNumber<1))
        throw Error("Enter a positive number of minutes.");
      const tick=at.value.trim() ? calendarTick(parseDate(at.value)) : worldTick()+after.valueAsNumber*60;
      await scheduleEvent({title:title.value,tick,public:visible.checked,interrupt:interrupt.checked});
      title.value=after.value=at.value="";
      return "Scheduled.";
    }));

    const settings=details(holder,"Calendar settings and GM time adjustment");
    const mode=select(settings,"Calendar",[["native","Installed PF2e World Clock"],["custom","Custom calendar"]]);
    const definition=field(settings,"Custom calendar definition","textarea");
    definition.value=JSON.stringify(clockConfig().calendar ?? {name:"Custom calendar",months:[{name:"First Month",days:30}]},null,2);
    const start=field(settings,"Custom starting date, year-month-day HH:MM");
    const bounds=field(settings,"Optional activity limits in minutes","textarea");
    bounds.value=JSON.stringify(clockConfig().limits ?? {},null,2);
    mode.value=clockConfig().mode ?? "native";
    button(settings,"Save calendar",()=>run(async()=>{
      const limits=JSON.parse(bounds.value);
      await configureClock(mode.value==="native" ? {mode:"native",limits} :
        {mode:"custom",calendar:JSON.parse(definition.value),start:parseDate(start.value),limits});
      setLimit();
      return "Calendar saved.";
    }));
    const adjust=field(settings,"Set campaign date, year-month-day HH:MM");
    button(settings,"Set Foundry time",()=>run(async()=>{
      const stamp=operation({});
      const target=calendarTick(parseDate(adjust.value));
      if (!await foundry.applications.api.DialogV2.confirm({window:{title:"Adjust Foundry’s world time"},
        content:"Apply this GM adjustment to the native clock and its timed effects?",rejectClose:false})) return;
      await advanceClock({...stamp,kind:"adjust",target});
    }));
    apply.disabled=!clockGM();
  }
  panel={holder,refresh};
  void refresh();
}

Hooks.on("circe.clock",()=>panel?.refresh());
Hooks.on("getSceneControlButtons",controls=>{
  const tools=controls.tokens?.tools;
  if (!tools || game.system.id!=="pf2e") return;
  tools.circeCampaignClock={name:"circeCampaignClock",title:"Circe Campaign Clock",icon:"fa-solid fa-clock",
    order:102,button:true,onChange:openClock};
});
