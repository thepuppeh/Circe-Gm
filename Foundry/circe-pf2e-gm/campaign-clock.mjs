// SPDX-License-Identifier: AGPL-3.0-only
import { bridgeEndpoint } from "./bridge-endpoint.mjs";
import {activityLimits,advanceTarget,calendarDefinition,checkedDuration,clockLabel,DAY,dateAt,dateSeconds,dueEvents,publicEvents,recoverAdvance,TREAT_WOUNDS_MINUTES}
  from "./campaign-calendar.mjs";
import {makeJourney,publicJourneyDeparture,recordJourneyAdvance,travelState} from "./geographic-journey.mjs";
import {changeIntervention} from "./gm-intervention.mjs";
import {explorationOf,explorationPace,planExploration,publicExploration,recordExploration,travelTiming,
  visitExplorationSite} from "./exploration.mjs";
import {foundryExplorationParty,nativeExplorationXP,readExplorationMembers,readEncounterActors} from "./exploration-foundry.mjs";
import {viewedEncounter} from "./combat.mjs";
import {configureSupplyRules,deprivation,fatigueRequired,forecastSupplies,nextDeprivation,nextSleepDeadline,planSupplyDay,
  recordExertion,recordIntake,recordSubsist,recordSupplyDay,sleepDeadline,SUBSIST_SECONDS,setSupplyProfile,
  supplyBoundary,supplyMember,survivalState} from "./survival.mjs";
import {confirmSupply,readSupplyStocks,reconcileSupplyFatigue,rollSubsist,spendNativeSupply,survivalParty,
  validateSubsist,verifiedSupplySpend} from "./survival-foundry.mjs";
import {campPublic,campWatcher,planCamp,preparationEligibility,recordCampTime,remainingCampTime,restEligibility}
  from "./rest-camp.mjs";
import {bindCampMembers,prepareCampActor,recoverCampActor,restCandidates,rollCampWatch} from "./rest-foundry.mjs";

const MODULE="circe-pf2e-gm";
const endpoint=bridgeEndpoint;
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
  game.settings.register(MODULE,"publicSurvival",{scope:"world",config:false,type:Object,default:{}});
  game.settings.register(MODULE,"publicCamp",{scope:"world",config:false,type:Object,default:{},
    onChange:()=>Hooks.callAll("circe.clock")});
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
    const supplies=game.settings.get(MODULE,"publicSurvival");
    const camp=game.settings.get(MODULE,"publicCamp");
    return {...display,revision,events,geographyDefaults,geographyWithheld:geographyWithheld||withheld===true,exploration:snapshot,
      ...(supplies?.mode ? {supplies} : {}),
      ...(camp?.status ? {camp} : {}),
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

export function campSite(state,inputKind=state.camp?.kind) {
  const scene=game.scenes?.viewed;
  const place=state.geographicPosition?.location;
  const privatePlace=state.geographicPosition?.private || place?.visibility==="hidden";
  if (inputKind==="wilderness" && state.geographicPosition?.point) {
    const point=state.geographicPosition.point;
    return {id:place ? "map:"+place.id : "map-point:"+point.join(","),name:place?.name??"The current campsite",
      withheld:Boolean(privatePlace),area:"wilderness"};
  }
  return {id:"scene:"+(scene?.id??"unplaced"),name:scene?.name??place?.name??"Unplaced campsite",
    withheld:Boolean(privatePlace),area:inputKind==="dungeon"?"dungeon":inputKind==="wilderness"?"wilderness":
      inputKind==="safe"?"building":"settlement"};
}

function campIsOpen(camp) {
  return camp && ["planned","resting","paused"].includes(camp.status);
}

function confirmCampSite(state) {
  if (!state.camp || campSite(state).id!==state.camp.site.id)
    throw Error("Return to the recorded campsite before continuing this rest.");
}

export async function inspectCamp() {
  const state=await clockState();
  return {state,people:restCandidates(state.exploration),site:campSite(state),supplies:supplyOverview(state)};
}

export function updateCamp(kind,input={}) {
  return serialized(async()=>{
    const doc=await journal({create:true}),state=stateOf(doc),now=worldTick();
    if (!clockConfig().mode || activeCombat() || state.operation?.status==="issued")
      throw Error("Configure the campaign clock and finish the current encounter or time advance first.");
    if (kind==="plan") {
      if (campIsOpen(state.camp) || state.camp?.pending || state.intervention?.current || state.remaining)
        throw Error("Resolve the current camp, activity or GM decision first.");
      const members=bindCampMembers(restCandidates(state.exploration),input);
      state.camp=planCamp(input,campSite(state,input.kind),members,foundry.utils.randomID(),now,state.camp);
    } else {
      const camp=state.camp;
      if (!camp || input.camp!==camp.id) throw Error("The camp changed. Reopen the current plan.");
      if (kind==="pause" && campIsOpen(camp)) {
        camp.status="paused";
        for (const member of camp.participants) member.streak=0;
      }
      else if (kind==="abandon" && !camp.pending && !state.intervention?.current) camp.status="abandoned";
      else if (["recover","prepare","watch"].includes(kind)) {
        await applyCampWork(doc,state,kind,input,now);
        return;
      } else throw Error("Choose an available action for this camp.");
    }
    await save(doc,state);
  });
}

async function applyCampWork(doc,state,kind,input,now) {
  const camp=state.camp;
  if (camp.pending || (state.intervention?.current && kind!=="watch"))
    throw Error("Resolve the current GM decision or pending native operation.");
  confirmCampSite(state);
  const member=camp.participants.find(row=>row.id===input.actor);
  const actor=game.actors.get(member?.id);
  if (!member || !actor?.isOwner) throw Error("Choose an owned participant from this camp.");
  if (kind==="watch") {
    const encounter=state.exploration?.encounters.find(row=>row.id===camp.encounter&&row.status==="open");
    if (camp.detection || !encounter || campWatcher(camp,Math.max(0,camp.progress-1))?.id!==member.id ||
        !Number.isInteger(input.dc) || input.dc<1 || input.dc>60)
      throw Error("Choose the assigned watcher and a valid DC for this pending disturbance.");
  }
  const ledger=state.campHistory??={};
  const past=ledger[member.id]??={};
  const blocked=kind==="recover" ? restEligibility(camp,member,past,now) :
    kind==="prepare" ? preparationEligibility(camp,member,past,now) : "";
  if (blocked) throw Error(blocked);
  const receipts=kind==="recover" ? camp.rest : kind==="prepare" ? camp.prep : null;
  const operation={id:"camp-"+kind+"-"+camp.id+"-"+member.id,kind,actor:member.id};
  camp.pending=operation;
  if (receipts) {
    receipts[member.id]={status:"issued",tick:now};
    past[kind==="recover"?"restAt":"prepAt"]=now;
  }
  await save(doc,state);
  try {
    if (!clockGM() || activeCombat() || worldTick()!==now) throw Error("The clock, encounter or active GM changed.");
    const supply=state.survival?.mode!=="disabled" ? state.survival?.members[member.id] : undefined;
    if (kind==="watch") camp.detection=await rollCampWatch(actor,input.dc);
    else {
      const result=kind==="recover" ? await recoverCampActor(actor,camp,member,supply) :
        await prepareCampActor(actor,input.effects);
      receipts[member.id]={...result,status:"complete",tick:now};
      if (kind==="recover" && supply) {
        supply.awakeSince=now;
        if (member.completed>=28800) {
          if (member.longest>=28800) supply.sleepFatigue=false;
          supply.hustle=0;
          if (state.exploration?.actors[member.id]) state.exploration.actors[member.id].hustled=0;
        }
      }
    }
    camp.pending=null;
  } catch (error) {
    camp.pending.reason=error.message;
    if (!state.intervention?.current)
      ticket(state,operation.id,"Review camp "+kind,error.message,"unverified");
    throw error;
  } finally {await save(doc,state);}
}

export function journeyPace(state) {
  const blocked=survivalParty(state.exploration).filter(actor=>actor.fatigued &&
    state.exploration?.actors[actor.id] && state.exploration.actors[actor.id].kind!=="steady");
  if (state.journey?.status==="underway" && blocked.length)
    throw Error(blocked.map(actor=>actor.name).join(", ")+" must travel steadily while Fatigued.");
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
    {location:pos.location?.name ?? null,position:pos.point,departure:publicJourneyDeparture(state.journey,pos),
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

export function supplyOverview(state,tick=worldTick(),duration=0) {
  const survival=state.survival;
  if (!survival || survival.mode==="disabled") return {};
  const party=survivalParty(state.exploration);
  const data=forecastSupplies(survival,party,readSupplyStocks(party),tick,duration);
  const people=party.map(actor=>{
    const member=survival.members[actor.id];
    return {name:actor.name,fatigued:actor.fatigued,
      hungry:member?.foodSince!=null,thirsty:member?.waterSince!=null,
      ...(survival.mode==="detailed" ? {effort:member?.effort??0,hustle:member?.hustle??0} : {})};
  });
  return {mode:survival.mode,...data,people,...(survival.lastCheck ? {lastCheck:survival.lastCheck} : {})};
}

async function publishSupplies(state) {
  let duration=0;
  try {if (state.journey?.status==="underway") duration=journeyDuration(state);}
  catch { /* The current pace can be blocked by a native condition. */ }
  const {shortages,...publicState}=supplyOverview(state,worldTick(),duration);
  if (shortages) publicState.shortages=shortages.map(({name,missing,unknown})=>({name,missing,unknown}));
  if (JSON.stringify(game.settings.get(MODULE,"publicSurvival"))!==JSON.stringify(publicState))
    await game.settings.set(MODULE,"publicSurvival",publicState);
}

async function publishCamp(state) {
  const snapshot=campPublic(state.camp,{withheld:state.camp?.site.withheld===true});
  if (state.camp) {
    const current=restCandidates(state.exploration);
    for (const [index,member] of state.camp.participants.entries()) {
      const actor=current.find(row=>row.id===member.id);
      if (!actor) continue;
      Object.assign(snapshot.participants[index],{conditions:actor.conditions,hp:actor.hp,maxHP:actor.maxHP,
        gear:actor.gear.map(({name,quantity})=>({name,quantity}))});
    }
  }
  if (JSON.stringify(game.settings.get(MODULE,"publicCamp"))!==JSON.stringify(snapshot))
    await game.settings.set(MODULE,"publicCamp",snapshot);
}

async function save(doc,state) {
  if (state.operation && state.operation.status!=="issued")
    state.receipts={...state.receipts,[state.operation.id]:state.operation};
  await doc.setFlag(MODULE,"clock",state);
  readGeography(state);
  await publishExploration();
  await publishSupplies(state);
  await publishCamp(state);
  mirrorExploration();
  await publish(state);
  Hooks.callAll("circe.clock");
}

function ticket(state,key,intent,reason,category) {
  state.intervention=changeIntervention(state.intervention,{kind:"intervention-open",key,intent,reason,category,
    id:foundry.utils.randomID()});
}

function supplyIntervention(state) {
  const survival=state.survival;
  if (!survival || survival.mode==="disabled" || state.intervention?.current) return false;
  const now=worldTick();
  if (survival.pending) {
    ticket(state,survival.pending.id,"Review interrupted supply operation",
      "Compare the inventory, conditions or native check with the recorded attempt. Circe will not repeat an uncertain operation.","unverified");
    return true;
  }
  const due=survival.next===now ? [] : survivalParty(state.exploration).flatMap(actor=>deprivation(survival,actor,now)
    .filter(need=>need.due).map(need=>({...need,id:actor.id,name:actor.name})));
  if (due.length) {
    survival.damage=due;
    const actions=due.map(need=>need.name+" · "+(need.unknown ? "verify Constitution" :
      need.damage+" "+(need.kind==="water"?"dehydration":"starvation")+" damage. Prevent healing this damage until sufficient intake."));
    ticket(state,"supply-damage:"+now,"Review deprivation in Foundry",actions.join(" "), "unsupported");
    return true;
  }
  if (survival.next<now) {
    ticket(state,"supply-time:"+now,"Reconcile the campaign clock and supplies",
      "Foundry advanced past a supply boundary outside confirmed Circe time. Review meals and missed consequences before resuming.","ambiguous");
    return true;
  }
  return false;
}

function recoverCampTime(state,operation) {
  const camp=state.camp;
  if (!camp || operation.camp!==camp.id || operation.status!=="complete") return;
  recordCampTime(camp,operation);
  if (!operation.campEncounter) return;
  const exploration=explorationOf(state);
  const id="camp-encounter-"+camp.id;
  if (exploration.encounters.some(row=>row.id===id)) return;
  camp.encounter=id;
  exploration.current=id;
  exploration.encounters.push({...operation.campEncounter,id,status:"open",tick:operation.target});
  state.events.push({id,title:"Disturbance at camp · "+operation.campEncounter.title,tick:operation.target,
    public:false,interrupt:true,status:"pending"});
}

function campIntervention(state) {
  const pending=state.camp?.pending;
  if (!pending || state.intervention?.current) return false;
  ticket(state,pending.id,"Review interrupted camp "+pending.kind,
    pending.reason??"Check the actor sheet and native result. Circe will not repeat an uncertain operation.","unverified");
  return true;
}


async function settleSupplyDay(doc,state) {
  const survival=state.survival,now=worldTick();
  if (!survival || survival.mode==="disabled" || survival.pending || survival.next!==now || activeCombat() ||
      state.intervention?.current || !clockGM()) return;
  const party=survivalParty(state.exploration);
  const plan=planSupplyDay(survival,party,readSupplyStocks(party),now);
  const pending={id:"supply-day:"+now,kind:"daily",plan};
  survival.pending=pending;
  await save(doc,state);
  for (const change of plan.changes) {
    if (!clockGM() || activeCombat() || worldTick()!==now) throw Error("Authority, combat or time changed during supply consumption.");
    await spendNativeSupply(change);
  }
  await finishSupplyDay(survival,plan);
  survival.pending=null;
  const shortages=plan.rows.filter(row=>row.missing.length||row.unknown.length);
  if (shortages.length && (survival.pause||shortages.some(row=>row.unknown.length))) {
    const names=shortages.map(row=>row.name+" ("+[...row.missing,...row.unknown].join(", ")+")");
    ticket(state,pending.id,"Review insufficient provisions",names.join(", ")+
      " need provisions or a GM decision. Restocking alone does not count as a meal.","ambiguous");
  }
  await save(doc,state);
}

async function finishSupplyDay(survival,plan) {
  // The day marker is the receipt for the whole settlement. Do not advance it
  // if any actor's native fatigue change is still waiting for GM reconciliation.
  const projected=foundry.utils.deepClone(survival);
  recordSupplyDay(projected,plan);
  for (const row of plan.rows) {
    const member=supplyMember(projected,row.id),actor=game.actors.get(row.id);
    if (!actor?.isOwner || !clockGM()) throw Error("Check who can update the affected actor’s Fatigued condition.");
    await reconcileSupplyFatigue(actor,member,fatigueRequired(member));
    supplyMember(survival,row.id).fatigueId=member.fatigueId;
  }
  Object.assign(survival,projected);
}

export function updateSurvival(kind,input={}) {
  return serialized(async()=>{
    const doc=await journal({create:true}),state=stateOf(doc),now=worldTick();
    const survival=state.survival??=survivalState(now);
    if (activeCombat() || survival.pending || state.operation?.status==="issued")
      throw Error("Finish the current combat or pending clock operation first.");
    const actor=input.actor?game.actors.get(input.actor):null;
    const eligible=actor && survivalParty(state.exploration).some(row=>row.id===actor.id);
    if (kind==="settings") configureSupplyRules(survival,input,now);
    else if (!eligible) throw Error("Choose a member of the travelling party.");
    else if (kind==="profile") {
      setSupplyProfile(survival,actor.id,input.food,input.water,input.sleepExempt);
      const member=supplyMember(survival,actor.id);
      await reconcileSupplyFatigue(actor,member,fatigueRequired(member));
    }
    else if (kind==="stock") await confirmSupply(actor,input.item,input);
    else if (kind==="intake") {
      const member=supplyMember(survival,actor.id);
      recordIntake(member,input.need,now);
      if (input.need==="food" && input.shelter) member.subsistFatigue=false;
      await reconcileSupplyFatigue(actor,member,fatigueRequired(member));
    } else if (kind==="sleep") {
      const member=supplyMember(survival,actor.id);
      member.awakeSince=now;
      member.sleepFatigue=false;
      await reconcileSupplyFatigue(actor,member,fatigueRequired(member));
    } else throw Error("Choose a supported supply action.");
    await save(doc,state);
  });
}

function startSubsist(state,input,now) {
  const survival=state.survival;
  if (!survival || survival.mode==="disabled" || survival.task)
    throw Error("Enable survival and resolve the previous Subsist attempt.");
  if (state.journey?.status==="underway" && input.skill==="society")
    throw Error("Use Society in a settlement. This journey is still underway.");
  const people=survivalParty(state.exploration), actor=game.actors.get(input.actor);
  if (!people.some(row=>row.id===actor?.id)) throw Error("Choose a member of the travelling party.");
  const member=supplyMember(survival,actor.id);
  const stat=validateSubsist(actor,input,member,now);
  const guests=[...new Set(input.guests??[])].filter(id=>id!==actor.id && people.some(row=>row.id===id));
  survival.task={actor:actor.id,name:actor.name,skill:input.skill,dc:input.dc,rankAtStart:stat.rank,
    guests,water:input.water===true,afterExploration:member.effort>0,penaltyUntil:member.penaltyUntil,
    forager:input.skill==="survival"&&actor.itemTypes.feat.some(item=>item.slug==="forager"),target:now+SUBSIST_SECONDS};
  member.subsisted=now;
  return survival.task.target;
}

async function finishSubsist(doc,state) {
  const survival=state.survival,task=survival?.task,now=worldTick();
  if (!task || task.target!==now || state.remaining || state.operation?.kind!=="subsist") return;
  const actor=game.actors.get(task.actor);
  survival.pending={id:"subsist:"+state.operation.id,kind:"subsist"};
  await save(doc,state);
  if (!clockGM() || activeCombat() || worldTick()!==now) throw Error("Authority, combat or time changed during Subsist.");
  const degree=await rollSubsist(actor,task,now);
  const fed=recordSubsist(survival,task,degree,now);
  for (const id of new Set([task.actor,...fed])) {
    const member=supplyMember(survival,id);
    await reconcileSupplyFatigue(game.actors.get(id),member,fatigueRequired(member));
  }
  survival.task=null;
  survival.pending=null;
  if (survival.lastCheck.degree===0)
    ticket(state,"subsist-failure:"+state.operation.id,"Review the Subsist critical failure",
      "The native check found nothing and applied the weekly Subsist penalty. Determine what additional trouble occurred.","unsupported");
  await save(doc,state);
}

async function settleSleep(doc,state) {
  const survival=state.survival,now=worldTick();
  if (survival.pending || state.intervention?.current || activeCombat() || !clockGM()) return;
  const sleeping=state.operation?.kind==="camp"&&state.operation.target===now ? state.camp : null;
  const due=survivalParty(state.exploration).filter(actor=>{
    if (sleeping?.participants.some(member=>member.id===actor.id) &&
        campWatcher(sleeping,Math.max(0,sleeping.progress-1))?.id!==actor.id) return false;
    const deadline=sleepDeadline(survival,actor);
    return deadline!==null&&deadline<=now;
  });
  if (!due.length) return;
  survival.pending={id:"supply-sleep:"+now,kind:"sleep",people:due.map(actor=>actor.id)};
  await save(doc,state);
  for (const actor of due) {
    if (!clockGM() || activeCombat() || worldTick()!==now) throw Error("Authority, combat or time changed during fatigue application.");
    const member=supplyMember(survival,actor.id);
    member.sleepFatigue=true;
    await reconcileSupplyFatigue(game.actors.get(actor.id),member,true);
  }
  survival.pending=null;
  await save(doc,state);
}

async function finishSurvivalAdvance(doc,state) {
  if (!state.survival || state.survival.mode==="disabled" || state.intervention?.current) return;
  try {
    await finishSubsist(doc,state);
    await settleSupplyDay(doc,state);
    await settleSleep(doc,state);
    if (supplyIntervention(state)) await save(doc,state);
  } catch (error) {
    console.warn("Circe supply operation requires review",error);
    supplyIntervention(state);
    if (!state.intervention?.current) ticket(state,"supply-error:"+worldTick(),"Review the supply operation",
      "Check the actual party supplies and native results before continuing.","unverified");
    await save(doc,state);
  }
}

function reconcile(state) {
  let changed=false;
  if (state.operation?.status==="issued") {
    state.operation=recoverAdvance(state.operation,worldTick());
    recordJourneyAdvance(state,state.operation);
    recordExploration(state,state.operation);
    visitExplorationSite(state,state.operation);
    recoverCampTime(state,state.operation);
    if (state.survival?.mode!=="disabled" && state.survival)
      recordExertion(state.survival,survivalParty(state.exploration),state.operation);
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
  return campIntervention(state)||supplyIntervention(state)||changed;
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
    else {
      await publish(state);
      await publishSupplies(state);
      await publishCamp(state);
    }
    if (state.operation?.status==="complete" && state.operation.kind!=="adjust" && state.operation.target===worldTick())
      await finishSurvivalAdvance(doc,state);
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
        if (state.camp?.encounter===encounter.id && state.camp.progress>=state.camp.duration)
          state.camp.status="complete";
      }
      if (exploration?.work?.id===current.key && exploration.work.status==="review") {
        exploration.work.status="closed";
      }
      if (state.operation?.id===current.key) {
        state.operation.status="reconciled";
        state.operation.actual=worldTick();
        state.remaining=null;
      }
      const survival=state.survival;
      const camp=state.camp;
      if (camp?.pending?.id===current.key) {
        const {kind:work,actor}=camp.pending;
        if (work==="recover") camp.rest[actor].status="reconciled";
        if (work==="prepare") camp.prep[actor].status="reconciled";
        if (work==="watch") camp.detection={reviewed:true};
        camp.pending=null;
      }
      if (survival?.pending?.id===current.key) {
        if (survival.pending.kind==="daily") {
          const plan=survival.pending.plan;
          if (![plan.tick,plan.tick+DAY].includes(survival.next))
            throw Error("The supply boundary changed. Review the current clock and supplies.");
          if (kind==="intervention-resume") {
            if (!plan.changes.every(verifiedSupplySpend))
              throw Error("Match the planned consumption to the current native inventory, or Skip the unverified meal.");
            await finishSupplyDay(survival,plan);
          } else survival.next=plan.tick+DAY;
        }
        if (survival.pending.kind==="subsist") survival.task=null;
        if (survival.pending.kind==="sleep")
          for (const id of survival.pending.people) supplyMember(survival,id).sleepFatigue=true;
        survival.pending=null;
      }
      if (survival && current.key.startsWith("supply-time:")) {
        survival.next=worldTick()+DAY;
        survival.task=null;
        state.remaining=null;
      }
      if (survival && current.key.startsWith("supply-damage:")) {
        for (const need of survival.damage??[]) {
          const member=supplyMember(survival,need.id);
          if (member[need.kind+"Since"]!=null) member[need.kind+"DamageAt"]=worldTick();
        }
        survival.damage=null;
      }
      reconcile(state);
    }
    await save(doc,state);
    if (!state.intervention?.current && state.operation?.status==="complete" && state.operation.kind!=="adjust" &&
        state.operation.target===worldTick()) await finishSurvivalAdvance(doc,state);
  });
}

export function discardRemainingTime() {
  return serialized(async()=>{
    const doc=await journal(), state=stateOf(doc);
    if (!doc || !state.remaining) return;
    if (state.intervention?.current) throw Error("Resolve the open GM decision first.");
    state.remaining=null;
    if (state.survival) state.survival.task=null;
    await save(doc,state);
  });
}

export function positionParty(place) {
  return serialized(async()=>{
    const doc=await journal({create:true}),state=stateOf(doc);
    if (activeCombat() || campIsOpen(state.camp) || state.journey?.status==="underway" || state.intervention?.current ||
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
    if (activeCombat() || campIsOpen(state.camp) || state.intervention?.current || state.operation?.status==="issued" || state.remaining)
      throw Error("Resolve the current encounter, clock activity or GM decision first.");
    if (!state.geographicPosition || !clockConfig().mode) throw Error("Set the party’s map position and configure the clock first.");
    if (action==="cancel") {
      if (state.journey?.status==="underway") state.journey.status="cancelled";
    } else if (action==="start") {
      const {point,location}=state.geographicPosition;
      state.journey=makeJourney(foundry.utils.randomID(),route,point,worldTick(),location);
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

async function drawCampEncounter(state,now,limit,party) {
  const camp=state.camp;
  if (camp.encounterChecked || now+camp.window-camp.progress>limit) return null;
  const exploration=explorationOf(state);
  const scene=await explorationContextForAdvance(state,now,camp.site);
  const elapsed=camp.window-camp.progress;
  const setup={...exploration,config:{...exploration.config,chance:camp.chance},elapsed:0,nextAt:elapsed,seed:camp.id};
  const watcher=campWatcher(camp,Math.max(0,camp.window-1));
  const plan=planExploration(setup,elapsed,()=>({...scene(elapsed),area:camp.site.area,
    route:false,watch:watcher?.id??null}),party,readEncounterActors(exploration.cards),nativeExplorationXP);
  return {draw:true,entry:plan?.entry,target:now+elapsed};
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
    if (!state.intervention?.current && request.kind!=="adjust") await finishSurvivalAdvance(doc,state);
    if (state.intervention?.current) throw Error("Resolve the open GM decision before advancing the clock.");
    if (!request.resume && state.remaining && request.kind!=="adjust")
      throw Error("Continue or discard the interrupted activity before starting another.");
    const carry=state.remaining;
    const kind=request.resume ? carry?.kind : request.kind;
    const explicit=kind==="adjust";
    const camping=["camp","preparations"].includes(kind);
    const camp=camping ? state.camp : null;
    if (camping) {
      confirmCampSite(state);
      if (request.camp!==camp.id || camp.pending || !(kind==="camp" ? campIsOpen(camp) :
          camp.status==="complete" && Object.values(camp.rest).some(row=>row?.status==="complete")))
        throw Error("The active camp or preparation status changed.");
    } else if (campIsOpen(state.camp) && state.camp.status!=="paused" && !explicit) {
      throw Error("Pause or finish sleeping before another time-consuming activity.");
    } else if (campIsOpen(state.camp) && kind==="journey") {
      throw Error("Finish or abandon camp before resuming the journey.");
    }
    const journey=kind==="journey" ? state.journey : null;
    if (kind==="journey" && (journey?.status!=="underway" || request.journey!==journey.id || request.progress!==journey.spent ||
        !Number.isSafeInteger(request.minutes) || request.minutes<1 || request.minutes>480))
      throw Error("The journey changed. Select up to eight hours of confirmed travel.");
    const party=kind==="journey" || kind==="exploration" ? foundryExplorationParty(state.exploration) : [];
    const pace=journey ? journeyPace(state) : null;
    const campSeconds=camping ? remainingCampTime(camp,kind) : 0;
    const intended=camping ? now+(Number.isInteger(request.minutes)&&request.minutes>0 ?
      Math.min(campSeconds,request.minutes*60) : campSeconds) :
      request.resume ? carry?.target : explicit ? request.target : kind==="subsist" ?
      startSubsist(state,request.subsist??{},now) : journey ?
      now+Math.min(request.minutes*60,travelTiming(journey,pace),pace.limit) : now+checkedDuration(config,kind,request.minutes);
    if (!Number.isSafeInteger(intended) || intended===now || request.resume && intended<now)
      throw Error("There is no remaining time to advance. Review the current date.");
    displayTime(intended,config);
    let target=advanceTarget(state.events,now,intended,{interrupt:!explicit});
    const survival=state.survival, supplyActors=survival && survival.mode!=="disabled" ? survivalParty(state.exploration) : [];
    if (!explicit) {
      target=supplyBoundary(survival,now,target);
      target=nextDeprivation(survival,supplyActors,now,target);
      const awake=kind==="camp" ? supplyActors.filter(actor=>!camp.participants.some(member=>member.id===actor.id)) : supplyActors;
      target=nextSleepDeadline(survival,awake,now,target);
    }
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
    const draw=kind==="camp"&&target>now ?
      await drawCampEncounter(state,now,target,foundryExplorationParty(state.exploration)) : null;
    if (draw?.entry) target=draw.target;
    const operation={id:request.id,before:now,target,kind,status:"issued",
      ...(camping ? {camp:camp.id,campProgress:kind==="camp"?camp.progress:camp.prepProgress,
        campDraw:draw?.draw===true,campEncounter:draw?.entry} : {}),
      ...(journey ? {journey:journey.id,progress:journey.spent,fraction:journey.remainder??0,rate:pace.rate,hustle:pace.hustle} : {}),
      ...(site ? {explorationSite:site,explorationEnvironment:environment} : {}),
      ...(explorationPlan ? {exploration:explorationPlan} : {})};
    state.remaining=!journey && !camping && target<intended ? {target:intended,kind} : null;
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
      recoverCampTime(state,operation);
      recordExertion(survival,supplyActors,operation);
    } catch (error) {
      operation.status="review";
      ticket(state,operation.id,"Review the clock advance",error.message,"unverified");
    }
    reconcile(state);
    await save(doc,state);
    if (!explicit && operation.status==="complete") await finishSurvivalAdvance(doc,state);
    return operation;
  });
}

export async function advanceMedicineTime(started,id) {
  const duration=TREAT_WOUNDS_MINUTES*60, expected=started+duration;
  if (worldTick()!==started) throw Error("The time changed during Treat Wounds. Review the native roll and elapsed time.");
  if (!clockConfig().mode) {
    await game.time.advance(duration);
    if (worldTick()!==expected) throw Error("Foundry did not verify the ten-minute Medicine activity.");
    return;
  }
  // Use the ordinary clock path so meals, fatigue and timed events are settled
  // even when a Medicine activity is the action crossing their boundary.
  for (let segment=0;segment<10;segment++) {
    const operation=await advanceClock({id:"medicine-"+id+"-"+segment,before:worldTick(),
      kind:"medicine",minutes:TREAT_WOUNDS_MINUTES,resume:segment>0});
    const state=await clockState();
    if (operation.status==="complete" && !state.intervention?.current) {
      if (operation.target===expected && worldTick()===expected) return;
      if (state.remaining?.kind==="medicine" && state.remaining.target===expected && worldTick()===operation.target) continue;
    }
    break;
  }
  throw Error("Treat Wounds was interrupted. Resolve the Campaign Clock prompt and review the recorded Medicine roll before applying its effect.");
}

for (const hook of ["updateWorldTime","updateUser","ready"]) Hooks.on(hook,()=>{
  Hooks.callAll("circe.clock");
  refreshClock();
});

for (const hook of ["createItem","updateItem","deleteItem"]) Hooks.on(hook,item=>{
  if (item.parent?.type==="character" && game.ready) refreshClock();
});

Hooks.on("pf2e.restForTheNight",actor=>{
  if (!clockGM() || actor.type!=="character") return;
  void serialized(async()=>{
    if (!clockConfig().mode) return;
    const doc=await journal({create:true}),state=stateOf(doc);
    (state.campHistory??={})[actor.id]={restAt:worldTick(),prepAt:worldTick()};
    await save(doc,state);
  }).catch(error=>console.warn("Circe could not record the external Foundry rest",error));
});
