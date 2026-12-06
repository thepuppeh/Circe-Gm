// SPDX-License-Identifier: AGPL-3.0-only
import {DAY} from "./campaign-calendar.mjs";

export const MODES=["disabled","standard","detailed"];
const HOUR=3600;
const needs=["food","water"];
export const SUBSIST_SECONDS=8*HOUR;
const SLEEP_LIMIT=16*HOUR+1;

export const fatigueRequired=member=>member.foodSince!=null||member.waterSince!=null||
  member.subsistFatigue===true||member.sleepFatigue===true;

export function sleepDeadline(state,actor) {
  const member=state.members[actor.id];
  if (!member || member.sleepFatigue || !Number.isInteger(member.awakeSince) || state.profiles[actor.id]?.sleepExempt)
    return null;
  return member.awakeSince+SLEEP_LIMIT;
}

export function nextSleepDeadline(state,actors,now,target) {
  if (!state || state.mode==="disabled" || target<=now) return target;
  return actors.reduce((end,actor)=>{
    const deadline=sleepDeadline(state,actor);
    return deadline===null ? end : Math.min(end,Math.max(now,deadline));
  },target);
}

export function survivalState(tick) {
  return {mode:"disabled",pause:true,effortWarning:8,profiles:{},members:{},next:tick+DAY,pending:null};
}

export function configureSupplyRules(state,input,tick) {
  if (!MODES.includes(input.mode) || !Number.isInteger(input.effortWarning) ||
      input.effortWarning<1 || input.effortWarning>24) throw Error("Choose a survival mode and an exertion warning from 1 to 24 hours.");
  if (state.pending) throw Error("Resolve the pending supply operation first.");
  if (state.mode==="disabled") {
    state.next=tick+DAY;
    for (const member of Object.values(state.members)) {
      member.foodSince=null;
      member.waterSince=null;
      member.foodCovered=0;
      member.waterCovered=0;
      member.foodLastIntake=null;
      member.waterLastIntake=null;
      member.foodDamageAt=null;
      member.waterDamageAt=null;
      member.awakeSince=null;
      member.effort=0;
    }
  }
  Object.assign(state,{mode:input.mode,pause:input.pause===true,effortWarning:input.effortWarning});
}

export function supplyMember(state,id) {
  return state.members[id]??={foodSince:null,waterSince:null,foodCovered:0,waterCovered:0,effort:0,hustle:0,
    penaltyUntil:0,subsisted:null};
}

export function supplyProfile(state,actor) {
  const profile=state.profiles[actor.id];
  if (profile) return profile;
  return {food:actor.unusual ? null : 1,water:actor.unusual ? null : 1};
}

export function setSupplyProfile(state,id,food,water,sleepExempt=false) {
  if (![food,water].every(value=>Number.isSafeInteger(value)&&value>=0&&value<=12))
    throw Error("Enter 0–12 daily portions for each need. Zero records a verified exemption.");
  state.profiles[id]={food,water,sleepExempt:sleepExempt===true};
  const member=supplyMember(state,id);
  if (!food) member.foodSince=null;
  if (!water) member.waterSince=null;
  if (sleepExempt) member.sleepFatigue=false;
}

export function supplyBoundary(state,now,target) {
  return state?.mode!=="disabled" && state && target>now ? Math.min(target,Math.max(now,state.next)) : target;
}

export function deprivation(state,actor,tick) {
  const row=state.members[actor.id];
  if (!row) return [];
  return needs.flatMap(kind=>{
    const since=row[kind+"Since"];
    if (since==null || !supplyProfile(state,actor)[kind]) return [];
    if (!Number.isInteger(actor.constitution)) return [{kind,unknown:true,due:tick>=(row[kind+"DamageAt"]??since)+DAY}];
    const onset=since+Math.max(0,actor.constitution+1)*DAY;
    const cadence=kind==="water" ? HOUR : DAY;
    const next=Math.max(onset+cadence,(row[kind+"DamageAt"]??onset)+cadence);
    return [{kind,since,onset,next,due:tick>=next,damage:kind==="water"?"1d4":"1",cadence}];
  });
}

export function nextDeprivation(state,actors,now,target) {
  if (!state || state.mode==="disabled" || target<=now) return target;
  for (const actor of actors) for (const need of deprivation(state,actor,now))
    if (need.next!==undefined) target=Math.min(target,Math.max(now,need.next));
  return target;
}

function allocate(actors,stocks,state,tick) {
  const working=stocks.map(stock=>({...stock,remaining:stock.units}));
  const rows=[];
  const requests=[];
  // Personal inventory is spent first, then explicitly shared stock.
  for (const actor of actors) {
    const profile=supplyProfile(state,actor), history=state.members[actor.id];
    const record={id:actor.id,name:actor.name,missing:[],unknown:[]};
    for (const kind of needs) {
      const required=profile[kind];
      if (required===null) {record.unknown.push(kind);continue;}
      if (!required || (history?.[kind+"Covered"]??0)>=tick) continue;
      if (actor.cannotEat) {record.missing.push(kind);continue;}
      requests.push({record,kind,required});
    }
    rows.push(record);
  }
  const spend=(request,shared)=>{
    const {record,kind,required}=request;
    const match=stock=>stock.kind===kind&&stock.remaining>0;
    const ordered=working.filter(stock=>match(stock)&&stock.owner===record.id);
    if (shared) ordered.push(...working.filter(stock=>match(stock)&&stock.owner!==record.id&&stock.shared));
    if (ordered.reduce((total,row)=>total+row.remaining,0)<required) return false;
    let left=required;
    for (const row of ordered) {
      const take=Math.min(row.remaining,left);
      row.remaining-=take;
      left-=take;
      if (!left) break;
    }
    return true;
  };
  for (const request of requests.filter(row=>!spend(row,false)))
    if (!spend(request,true)) request.record.missing.push(request.kind);
  return {rows,changes:working.filter(stock=>stock.remaining!==stock.units)};
}

export function planSupplyDay(state,actors,stocks,tick) {
  if (state.next!==tick || state.pending || state.mode==="disabled") throw Error("The daily supply boundary changed.");
  return {...allocate(actors,stocks,state,tick),tick,status:"planned"};
}

export function recordSupplyDay(state,plan) {
  if (state.next!==plan.tick) return;
  for (const row of plan.rows) {
    const member=supplyMember(state,row.id);
    for (const kind of needs) {
      if (row.unknown.includes(kind)) continue;
      if (row.missing.includes(kind)) member[kind+"Since"]??=member[kind+"LastIntake"]??plan.tick-DAY;
      else {
        member[kind+"Since"]=null;
        member[kind+"DamageAt"]=null;
        if (member[kind+"Covered"]<plan.tick) member[kind+"LastIntake"]=plan.tick;
      }
    }
    member.effort=0;
  }
  state.next=plan.tick+DAY;
  state.last=plan.tick;
}

export function forecastSupplies(state,actors,stocks,tick,duration) {
  const totals=Object.fromEntries(needs.map(kind=>[kind,stocks.filter(row=>row.kind===kind)
    .reduce((sum,row)=>sum+row.units,0)]));
  const days=Math.max(0,1+Math.floor((tick+Math.max(0,duration)-state.next)/DAY));
  const requirements=Object.fromEntries(needs.map(kind=>[kind,actors.reduce((sum,actor)=>
    sum+(supplyProfile(state,actor)[kind]??0),0)*days]));
  const working=stocks.map(row=>({...row}));
  let provisionDays=0;
  if (actors.some(actor=>needs.some(kind=>supplyProfile(state,actor)[kind]>0))) {
    for (;provisionDays<366;provisionDays++) {
      const plan=allocate(actors,working,state,state.next+provisionDays*DAY);
      if (plan.rows.some(row=>row.missing.length||row.unknown.length)) break;
      for (const change of plan.changes) working.find(row=>row.owner===change.owner&&row.item===change.item).units=change.remaining;
    }
  }
  return {totals,requirements,days,provisionDays,
    shortages:allocate(actors,stocks,state,state.next).rows.filter(row=>row.missing.length||row.unknown.length)};
}

export function recordExertion(state,actors,operation) {
  if (!state || state.mode==="disabled" || operation.status!=="complete" ||
      !["exploration","journey","travel"].includes(operation.kind) || state.lastExertion===operation.id) return;
  const elapsed=operation.target-operation.before;
  for (const actor of actors) {
    const member=supplyMember(state,actor.id);
    member.effort+=elapsed;
    if (operation.hustle?.includes(actor.id)) member.hustle+=elapsed;
  }
  state.lastExertion=operation.id;
}

export function subsistCapacity(degree,rank,forager) {
  if (![0,1,2,3].includes(degree)) throw Error("Foundry did not return a confirmed degree of success.");
  if (forager && rank>=1) return {degree:Math.max(degree,2),people:1+(4*2**(rank-1))*(degree===3 ? 2 : 1)};
  return {degree,people:degree===3 ? 2 : degree===2 ? 1 : 0};
}

export function recordIntake(member,kind,tick) {
  if (!needs.includes(kind)) throw Error("Choose food or water.");
  member[kind+"Since"]=null;
  member[kind+"DamageAt"]=null;
  member[kind+"LastIntake"]=tick;
  member[kind+"Covered"]=tick+DAY;
}

export function recordSubsist(state,task,degree,tick) {
  const member=supplyMember(state,task.actor);
  const result=subsistCapacity(degree,task.rankAtStart,task.forager);
  member.subsisted=tick;
  if (result.degree<=1) member.subsistFatigue=true;
  if (result.degree===0) member.penaltyUntil=tick+7*DAY;
  const fed=[task.actor,...task.guests].slice(0,result.people);
  for (const id of fed) {
    const row=supplyMember(state,id);
    recordIntake(row,"food",tick);
    row.subsistFatigue=false;
    if (task.water) recordIntake(row,"water",tick);
  }
  state.lastCheck={actor:task.name,skill:task.skill,degree:result.degree,people:fed.length,water:task.water&&fed.length>0,tick};
  return fed;
}
