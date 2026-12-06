// SPDX-License-Identifier: AGPL-3.0-only
import {activityLimits,advanceTarget,calendarDefinition,checkedDuration,clockLabel,dateAt,dateSeconds,dueEvents,publicEvents,recoverAdvance}
  from "./campaign-calendar.mjs";
import {makeJourney,recordJourneyAdvance,travelState} from "./geographic-journey.mjs";
import {changeIntervention} from "./gm-intervention.mjs";
import {explorationOf,explorationPace,planExploration,publicExploration,recordExploration,travelTiming,
  visitExplorationSite} from "./exploration.mjs";
import {foundryExplorationParty,nativeExplorationXP,readExplorationMembers,readEncounterActors} from "./exploration-foundry.mjs";
import {viewedEncounter} from "./combat.mjs";

const MODULE="circe-pf2e-gm";
const endpoint="http://127.0.0.1:38765/tester";
const empty=()=>({events:[],operation:null,receipts:{},intervention:null,remaining:null});
let queue=Promise.resolve();
let scheduled=false;
let lastMirror=null;
let mirrorQueue=Promise.resolve();
let geography;
let geographyWithheld=false;
let explorationContext;
let lastExploration=null;
export const clockGM=()=>game.user?.isActiveGM===true;
export const worldTick=()=>Math.floor(game.time.worldTime);
export const clockConfig=()=>game.settings.get(MODULE,"campaignCalendar");
export const publicSchedule=()=>game.settings.get(MODULE,"campaignSchedule");
const activeCombat=()=>viewedEncounter(game)?.started ||
  Array.from(game.combats ?? []).some(combat=>combat.active && combat.started);

export function registerClock() {
  game.settings.register(MODULE,"campaignCalendar",{scope:"world",config:false,type:Object,default:{},
    onChange:()=>Hooks.callAll("circe.clock")});
  game.settings.register(MODULE,"campaignSchedule",{scope:"world",config:false,type:Object,default:{revision:0,events:[]},
    onChange:()=>Hooks.callAll("circe.clock")});
  game.settings.register(MODULE,"campaignClockJournal",{scope:"world",config:false,type:String,default:""});
  game.settings.register(MODULE,"geographyTravelDefaults",{scope:"world",config:false,type:Object,default:{}});
  game.settings.register(MODULE,"publicExploration",{scope:"world",config:false,type:Object,default:{},
    onChange:()=>Hooks.callAll("circe.exploration")});
}

export function travelDefaults() {return game.settings.get(MODULE,"geographyTravelDefaults") ?? {};}

export async function saveTravelDefaults(radius,speed) {
  if (!clockGM() || !Number.isFinite(radius) || radius<1 || radius>100000 ||
      !Number.isInteger(speed) || speed<5 || speed>200) throw Error("Set a valid world radius and party travel Speed as GM.");
  await game.settings.set(MODULE,"geographyTravelDefaults",{radius,speed});
}

function nativeClock() {
  const clock=game.pf2e?.worldClock;
  if (!clock?.worldTime?.isValid) throw Error("Set up the native PF2e World Clock first.");
  return clock;
}

export function displayTime(tick=worldTick(),config=clockConfig()) {
  if (!config.mode) return {tick,elapsed:tick};
  let parts,label;
  if (config.mode==="native") {
    const clock=nativeClock();
    const current=clock.worldTime;
    parts=current.plus({seconds:tick-game.time.worldTime});
    if (!parts.isValid) throw Error("This time is outside the native calendar.");
    const month=clock.dateTheme==="AR" || clock.dateTheme==="IC" || clock.dateTheme==="AG" ?
      game.i18n.localize(CONFIG.PF2E.worldClock.AR.Months[parts.setLocale("en-US").monthLong]) : parts.monthLong;
    label=`${parts.day} ${month} ${parts.year+clock.year-current.year}${clock.era ? " "+clock.era : ""}`;
  } else {
    parts=dateAt(config.calendar,tick+config.offset);
    label=`${parts.day} ${config.calendar.months[parts.month-1].name} ${parts.year} (${config.calendar.name})`;
  }
  const time=[parts.hour,parts.minute].map(value=>String(value).padStart(2,"0")).join(":");
  return {tick,elapsed:tick-config.origin,date:label,time,period:clockLabel(parts.hour)};
}

export function calendarTick(parts,config=clockConfig()) {
  if (!config.mode) throw Error("Configure the calendar before selecting a date.");
  if (config.mode==="custom") return dateSeconds(config.calendar,parts)-config.offset;
  const clock=nativeClock(), current=clock.worldTime;
  const year=parts.year-clock.year+current.year;
  const target=current.set({year,month:parts.month,day:parts.day,hour:parts.hour,minute:parts.minute,second:0,millisecond:0});
  if (!target.isValid || target.year!==year || target.month!==parts.month || target.day!==parts.day ||
      target.hour!==parts.hour || target.minute!==parts.minute)
    throw Error("Enter a valid PF2e calendar date and time.");
  return Math.round(game.time.worldTime+target.diff(current,"seconds").seconds);
}

export function clockSnapshot() {
  try {
    const display=displayTime();
    if (!display.date) return undefined;
    const {revision,events}=publicSchedule();
    if (clockGM() && revision) mirror({revision,events});
    const geographyDefaults=travelDefaults();
    const {snapshot,withheld,position}=game.settings.get(MODULE,"publicExploration")??{};
    const verifiedGeography=geography??position;
    return {...display,revision,events,geographyDefaults,geographyWithheld:geographyWithheld||withheld===true,exploration:snapshot,
      geography:verifiedGeography && {...verifiedGeography,...geographyDefaults}};
  } catch {return undefined;}
}

function serialized(run) {
  const next=queue.then(run);
  queue=next.catch(()=>{});
  return next;
}

async function journal({create=false}={}) {
  if (!clockGM()) throw Error("The active GM manages time and events.");
  const id=game.settings.get(MODULE,"campaignClockJournal");
  let doc=id ? game.journal.get(id) : null;
  if (id && !doc) throw Error("The private calendar journal is missing. Restore it before editing scheduled events.");
  if (!doc && create) {
    // All event details live in a permission-restricted document. World
    // settings and bridge messages contain only the explicit public projection.
    doc=await CONFIG.JournalEntry.documentClass.create({name:"Circe Campaign Calendar",
      ownership:{default:CONST.DOCUMENT_OWNERSHIP_LEVELS.NONE},flags:{[MODULE]:{clock:empty()}}});
    await game.settings.set(MODULE,"campaignClockJournal",doc.id);
  }
  if (doc && (doc.ownership.default>0 || Object.entries(doc.ownership).some(([user,level])=>
    user!=="default" && level>0 && !game.users.get(user)?.isGM)))
    throw Error("Set the Circe Campaign Calendar journal to GM-only access before managing its events.");
  return doc;
}

const stateOf=doc=>foundry.utils.deepClone(doc?.getFlag(MODULE,"clock") ?? empty());
export async function clockState() {return stateOf(await journal());}

export function explorationSite(state) {
  const scene=game.scenes?.viewed;
  if (state.exploration?.config.area==="wilderness") {
    const location=state.geographicPosition?.location;
    if (location) return {id:"map:"+location.id,name:location.name,withheld:state.geographicPosition.private===true||
      location.visibility==="hidden"};
    if (state.journey?.status==="underway") return {id:"journey:"+state.journey.id,name:"The current journey",
      withheld:state.journey.private===true};
  }
  return {id:"scene:"+(scene?.id??"unplaced"),name:scene?.name??"Unplaced exploration"};
}

export function journeyPace(state) {
  return explorationPace(state.exploration,state.journey,readExplorationMembers(state.exploration));
}

export function journeyDuration(state) {
  return travelTiming(state.journey,journeyPace(state));
}

export function updateExploration(change) {
  return serialized(async()=>{
    const doc=await journal({create:true}),state=stateOf(doc);
    if (state.operation?.status==="issued") throw Error("Finish the pending clock operation first.");
    const result=await change(explorationOf(state),state);
    await save(doc,state);
    return result;
  });
}

export function reviewExploration(message) {
  return serialized(async()=>{
    const doc=await journal(),state=stateOf(doc),work=state.exploration?.work;
    if (!work || !["issued","review"].includes(work.status)) return;
    work.status="review";
    ticket(state,work.id,work.title,message,"unverified");
    await save(doc,state);
  });
}

export function requestCalendar(action,data) {
  return fetch(endpoint,{method:"POST",headers:{"Content-Type":"application/json"},
    body:JSON.stringify({action,campaign:game.world.id,gmControl:clockGM(),...data}),
    signal:AbortSignal.timeout(action==="calendar-estimate" ? 35000 : 4500)})
    .then(async response=>{
      if (!response.ok) throw Error("The Circe bridge could not receive the calendar request.");
      const result=await response.json();
      if (result.error) throw Error(result.error);
      return result;
    });
}

function mirror(projection) {
  const key=JSON.stringify(projection);
  if (lastMirror===key) return;
  lastMirror=key;
  mirrorQueue=mirrorQueue.then(async()=>{
    try {await requestCalendar("calendar-sync",{schedule:projection});}
    catch {
      // The public SQLite copy is derived. Native scheduling continues when the bridge is offline.
      if (lastMirror===key) lastMirror=null;
    }
  });
}

async function publish(state) {
  const before=publicSchedule();
  const visible=publicEvents(state.events);
  const active=visible.filter(event=>["pending","due"].includes(event.status));
  const finished=visible.filter(event=>["done","skipped"].includes(event.status));
  const retained=Math.max(0,150-active.length);
  const events=[...active,...(retained ? finished.slice(-retained) : [])];
  const changed=JSON.stringify(before.events)!==JSON.stringify(events);
  const projection=changed ? {revision:before.revision+1,events} : before;
  if (changed) await game.settings.set(MODULE,"campaignSchedule",projection);
  if (projection.revision) mirror(projection);
}

function readGeography(state) {
  const pos=state.geographicPosition;
  const journey=state.journey?.status==="underway" ? state.journey : null;
  const seconds=journey ? journeySecondsForSnapshot(state) : undefined;
  geographyWithheld=Boolean(pos && (pos.private || pos.location?.visibility==="hidden" ||
    journey?.route.destination.visibility==="hidden"));
  geography=pos && !geographyWithheld ?
    {location:pos.location?.name ?? null,position:pos.point,
      ...(journey ? {destination:journey.route.destination.name,remainingSeconds:seconds,paceBlocked:seconds===undefined,
        remainingKm:journey.route.km-travelState(journey).km,routeType:journey.route.style,
        estimatedApproaches:journey.route.style==="mapped" && journey.route.legs.some(leg=>!leg.edge)} : {})} : undefined;
  explorationContext=publicExploration(state,geographyWithheld ? {name:"Undisclosed"} : explorationSite(state),
    {withheld:geographyWithheld});
}

async function publishExploration() {
  const {discoveries,...snapshot}=explorationContext??{};
  const value=JSON.parse(JSON.stringify({snapshot,withheld:geographyWithheld,position:geography}));
  if (JSON.stringify(value)!==JSON.stringify(game.settings.get(MODULE,"publicExploration")))
    await game.settings.set(MODULE,"publicExploration",value);
}

function journeySecondsForSnapshot(state) {
  try {return journeyDuration(state);}
  catch {return undefined;}
}

function mirrorExploration() {
  if (!explorationContext) return;
  const current=explorationContext;
  const key=JSON.stringify(current.discoveries);
  if (lastExploration===key) return;
  lastExploration=key;
  mirrorQueue=mirrorQueue.then(async()=>{
    try {await requestCalendar("exploration-sync",{discoveries:current.discoveries});}
    catch {if (lastExploration===key) lastExploration=null;}
  });
}

async function save(doc,state) {
  if (state.operation && state.operation.status!=="issued")
    state.receipts={...state.receipts,[state.operation.id]:state.operation};
  await doc.setFlag(MODULE,"clock",state);
  readGeography(state);
  await publishExploration();
  mirrorExploration();
  await publish(state);
  Hooks.callAll("circe.clock");
}

function ticket(state,key,intent,reason,category) {
  state.intervention=changeIntervention(state.intervention,{kind:"intervention-open",key,intent,reason,category,
    id:foundry.utils.randomID()});
}

function reconcile(state) {
  let changed=false;
  if (state.operation?.status==="issued") {
    state.operation=recoverAdvance(state.operation,worldTick());
    recordJourneyAdvance(state,state.operation);
    recordExploration(state,state.operation);
    visitExplorationSite(state,state.operation);
    changed=true;
    if (state.operation.status==="review") ticket(state,state.operation.id,"Review the interrupted clock advance",
      "Check Foundry’s current time. Resume keeps that time and clears the uncertain advance.", "unverified");
  }
  const previous=state.events;
  state.events=dueEvents(previous,worldTick());
  changed ||= state.events.some((event,i)=>event!==previous[i]);
  const blocker=state.events.find(event=>event.status==="due" && event.interrupt);
  if (blocker && !state.intervention?.current) {
    ticket(state,blocker.id,blocker.title,"This event is due. Resolve it in Foundry, then Resume, or Skip it.","unsupported");
    changed=true;
  }
  return changed;
}

export function refreshClock() {
  if (!clockGM() || scheduled || !game.ready) return;
  scheduled=true;
  void serialized(async()=>{
    scheduled=false;
    const doc=await journal();
    const state=stateOf(doc);
    readGeography(state);
    await publishExploration();
    mirrorExploration();
    if (!doc) return;
    if (reconcile(state)) await save(doc,state);
    else await publish(state);
  }).catch(error=>console.warn("Circe calendar reconciliation",error));
}

export function configureClock(input) {
  return serialized(async()=>{
    if (!clockGM()) throw Error("Only the active GM can change the calendar.");
    if (activeCombat()) throw Error("Finish the encounter before changing the calendar.");
    const now=worldTick(), prior=clockConfig();
    const limits=input.limits ?? prior.limits ?? {};
    for (const [kind,value] of Object.entries(limits))
      if (!(kind in activityLimits) || kind==="rest" || !Number.isSafeInteger(value) || value<1 || value>10080)
        throw Error("Activity limits must be 1–10080 minutes. Rest uses its fixed duration.");
    const config={mode:input.mode,origin:prior.origin ?? now,limits};
    if (input.mode==="native") nativeClock();
    else if (input.mode==="custom") {
      config.calendar=calendarDefinition(input.calendar);
      config.offset=dateSeconds(config.calendar,input.start)-now;
    } else throw Error("Choose the installed PF2e calendar or a custom calendar.");
    await game.settings.set(MODULE,"campaignCalendar",config);
    refreshClock();
  });
}

export function scheduleEvent(input) {
  return serialized(async()=>{
    const now=worldTick(), doc=await journal({create:true}), state=stateOf(doc);
    const title=input.title?.trim(), tick=input.tick;
    if (!clockConfig().mode || !title || title.length>120 || !Number.isSafeInteger(tick) || tick<=now)
      throw Error("Enter a name and a future date.");
    if (state.events.filter(event=>["pending","due"].includes(event.status)).length>=150)
      throw Error("Resolve open events before adding another. The calendar supports 150 open events.");
    displayTime(tick);
    const id=foundry.utils.randomID();
    state.events.push({id,title,tick,status:"pending",public:input.public===true,interrupt:input.interrupt===true});
    await save(doc,state);
    return id;
  });
}

export function finishEvent(id,status) {
  return serialized(async()=>{
    const doc=await journal(), state=stateOf(doc);
    const event=state.events.find(row=>row.id===id);
    if (!["done","skipped"].includes(status) || event?.status!=="due" || state.intervention?.current?.key===id)
      throw Error("Resolve the event from its current GM prompt.");
    event.status=status;
    await save(doc,state);
  });
}

export function interveneClock(kind,id) {
  return serialized(async()=>{
    const doc=await journal(), state=stateOf(doc);
    const current=state.intervention?.current;
    const exploration=state.exploration;
    const encounter=exploration?.encounters.find(row=>row.id===current?.key && row.status==="open");
    const linked=encounter && (game.combats?.get(encounter.combat) ||
      game.combats?.find(combat=>combat.getFlag(MODULE,"explorationStart")?.id===encounter.id));
    if (linked && kind!=="intervention-take-over")
      throw Error("Conclude or remove the linked encounter in Foundry before continuing travel.");
    const next=changeIntervention(state.intervention,{kind,ticket:id,alreadyIssued:true});
    if (next===state.intervention) return;
    state.intervention=next;
    if (!next.current) {
      const event=state.events.find(row=>row.id===current.key && row.status==="due");
      if (event) event.status=kind==="intervention-skip" ? "skipped" : "done";
      if (encounter) {
        encounter.status=event?.status??"done";
        exploration.current=null;
      }
      if (exploration?.work?.id===current.key && exploration.work.status==="review") {
        exploration.work.status="closed";
      }
      if (state.operation?.id===current.key) {
        state.operation.status="reconciled";
        state.operation.actual=worldTick();
        state.remaining=null;
      }
      reconcile(state);
    }
    await save(doc,state);
  });
}

export function discardRemainingTime() {
  return serialized(async()=>{
    const doc=await journal(), state=stateOf(doc);
    if (!doc || !state.remaining) return;
    if (state.intervention?.current) throw Error("Resolve the open GM decision first.");
    state.remaining=null;
    await save(doc,state);
  });
}

export function positionParty(place) {
  return serialized(async()=>{
    const doc=await journal({create:true}),state=stateOf(doc);
    if (activeCombat() || state.journey?.status==="underway" || state.intervention?.current ||
        state.operation?.status==="issued") throw Error("Resolve the current encounter or journey first.");
    const point=place?.geometry?.coordinates;
    if (place?.geometry?.type!=="Point" || !Array.isArray(point) || point.length!==2 ||
        !point.every(Number.isFinite)) throw Error("Choose a verified map point.");
    state.geographicPosition={point,location:{id:place.id,name:place.name,visibility:place.visibility}};
    await save(doc,state);
  });
}

export function changeJourney(action,route) {
  return serialized(async()=>{
    const doc=await journal({create:true}),state=stateOf(doc);
    if (activeCombat() || state.intervention?.current || state.operation?.status==="issued" || state.remaining)
      throw Error("Resolve the current encounter, clock activity or GM decision first.");
    if (!state.geographicPosition || !clockConfig().mode) throw Error("Set the party’s map position and configure the clock first.");
    if (action==="cancel") {
      if (state.journey?.status==="underway") state.journey.status="cancelled";
    } else if (action==="start") {
      state.journey=makeJourney(foundry.utils.randomID(),route,state.geographicPosition.point,worldTick());
      state.journey.private=state.geographicPosition.private || state.geographicPosition.location?.visibility==="hidden" ||
        route.destination.visibility==="hidden";
    } else throw Error("Unknown journey action.");
    await save(doc,state);
  });
}

async function explorationContextForAdvance(state,tick,site) {
  const config=state.exploration.config;
  const position=state.geographicPosition?.point;
  let geographyResult={};
  if (position) {
    try {geographyResult=await requestCalendar("exploration-geography",{position});}
    catch { /* The GM's scene information still works offline. */ }
  }
  const region=config.region||geographyResult.region||"";
  const terrain=config.terrain||geographyResult.terrain||"";
  return allowance=>({site,area:state.journey?.status==="underway" ? "wilderness" : config.area,region,terrain,
    route:state.journey?.status==="underway",
    period:displayTime(tick+allowance).period,
    activities:Object.values(state.exploration.actors).map(actor=>actor.kind),
    nearby:geographyResult.nearby??[],
    events:state.events.filter(event=>event.tick<=tick+allowance&&["pending","due"].includes(event.status)).map(event=>event.title)});
}

export function advanceClock(request) {
  return serialized(async()=>{
    if (!clockGM()) throw Error("The active GM manages time and events.");
    const now=worldTick(), config=clockConfig();
    const existing=await journal(), state=stateOf(existing);
    if (state.receipts && Object.hasOwn(state.receipts,request.id)) return state.receipts[request.id];
    if (state.operation?.id===request.id) return state.operation;
    if (now!==request.before || activeCombat()) throw Error("The clock or encounter changed. Review the current time.");
    if (!config.mode || typeof request.id!=="string" || !/^[A-Za-z0-9_-]{1,60}$/.test(request.id))
      throw Error("Set up the calendar and use a valid clock operation.");
    const doc=existing ?? await journal({create:true});
    if (reconcile(state)) await save(doc,state);
    if (state.intervention?.current) throw Error("Resolve the open GM decision before advancing the clock.");
    if (!request.resume && state.remaining && request.kind!=="adjust")
      throw Error("Continue or discard the interrupted activity before starting another.");
    const carry=state.remaining;
    const kind=request.resume ? carry?.kind : request.kind;
    const explicit=kind==="adjust";
    const journey=kind==="journey" ? state.journey : null;
    if (kind==="journey" && (journey?.status!=="underway" || request.journey!==journey.id || request.progress!==journey.spent ||
        !Number.isSafeInteger(request.minutes) || request.minutes<1 || request.minutes>480))
      throw Error("The journey changed. Select up to eight hours of confirmed travel.");
    const party=kind==="journey" || kind==="exploration" ? foundryExplorationParty(state.exploration) : [];
    const pace=journey ? explorationPace(state.exploration,journey,readExplorationMembers(state.exploration)) : null;
    const intended=request.resume ? carry?.target : explicit ? request.target : journey ?
      now+Math.min(request.minutes*60,travelTiming(journey,pace),pace.limit) : now+checkedDuration(config,kind,request.minutes);
    if (!Number.isSafeInteger(intended) || intended===now || request.resume && intended<now)
      throw Error("There is no remaining time to advance. Review the current date.");
    displayTime(intended,config);
    let target=advanceTarget(state.events,now,intended,{interrupt:!explicit});
    const site=kind==="exploration" || kind==="journey" ? explorationSite(state) : null;
    let explorationPlan,environment;
    if (site && state.exploration && target>now) {
      const context=await explorationContextForAdvance(state,now,site);
      if (state.exploration.config.chance) {
        state.exploration.seed??=foundry.utils.randomID();
        explorationPlan=planExploration(state.exploration,target-now,context,party,
          readEncounterActors(state.exploration.cards),nativeExplorationXP);
        if (explorationPlan?.entry) target=now+explorationPlan.spent;
      }
      const {area,terrain}=context(target-now);
      environment={area,terrain};
    }
    const operation={id:request.id,before:now,target,kind,status:"issued",
      ...(journey ? {journey:journey.id,progress:journey.spent,fraction:journey.remainder??0,rate:pace.rate,hustle:pace.hustle} : {}),
      ...(site ? {explorationSite:site,explorationEnvironment:environment} : {}),
      ...(explorationPlan ? {exploration:explorationPlan} : {})};
    state.remaining=!journey && target<intended ? {target:intended,kind} : null;
    state.operation=operation;
    await save(doc,state);
    if (now!==worldTick() || activeCombat() || !clockGM()) {
      if (!clockGM()) throw Error("The active GM changed while the clock advance was pending.");
      operation.status="review";
      ticket(state,operation.id,"Review the clock advance",
        "Foundry’s clock or combat changed before Circe issued this advance. Compare the current time before resuming.","unverified");
      await save(doc,state);
      return operation;
    }
    try {
      if (now!==target) await game.time.advance(target-now);
      if (worldTick()!==target) throw Error("Foundry’s clock did not reach the expected tick.");
      operation.status="complete";
      recordJourneyAdvance(state,operation);
      recordExploration(state,operation);
      visitExplorationSite(state,operation);
    } catch (error) {
      operation.status="review";
      ticket(state,operation.id,"Review the clock advance",error.message,"unverified");
    }
    reconcile(state);
    await save(doc,state);
    return operation;
  });
}

for (const hook of ["updateWorldTime","updateUser","ready"]) Hooks.on(hook,()=>{
  Hooks.callAll("circe.clock");
  refreshClock();
});
