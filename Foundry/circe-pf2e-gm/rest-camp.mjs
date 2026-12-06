// SPDX-License-Identifier: AGPL-3.0-only
import {DAY} from "./campaign-calendar.mjs";

export const EIGHT_HOURS=8*3600;
export const PREPARATION_TIME=3600;
export const accommodations=Object.freeze({
  wilderness:"Wilderness campsite",inn:"Inn or rented room",home:"Private residence",
  dungeon:"Dungeon or hazardous site",safe:"Established safe location",
});

export function watchPlan(members,ordered) {
  const ids=new Set(members.map(member=>member.id));
  if (!members.length || ids.size!==members.length || !Array.isArray(ordered) ||
      new Set(ordered).size!==ordered.length || ordered.some(id=>!ids.has(id)) ||
      members.some(member=>!Number.isSafeInteger(member.sleep)||member.sleep<0||member.sleep>EIGHT_HOURS))
    throw Error("Choose distinct participating characters and valid sleep requirements.");
  const sleeping=Math.max(0,...members.filter(member=>ordered.length!==1||member.id!==ordered[0]).map(member=>member.sleep));
  const watch=ordered.length>1 ? Math.ceil(sleeping/(ordered.length-1)) : sleeping;
  const duration=ordered.length ? Math.max(sleeping,watch*ordered.length) : sleeping;
  const watches=ordered.map((id,index)=>({id,start:index*watch,end:(index+1)*watch}));
  return {duration,watches};
}

export function planCamp(input,site,members,id,tick,previous) {
  if (!Object.hasOwn(accommodations,input.kind) || !site?.id || site.id==="scene:unplaced" ||
      !["sheltered","exposed"].includes(input.shelter) ||
      !Number.isInteger(input.chance)||input.chance<0||input.chance>100)
    throw Error("Choose the accommodation, verified shelter and encounter chance.");
  if (input.kind!=="wilderness" && input.confirmed!==true)
    throw Error("Confirm this accommodation is available before settling in.");
  const {duration,watches}=watchPlan(members,input.watches??[]);
  if (!duration) throw Error("The selected itinerary has no sleeping time.");
  const draws=duration>0 && input.chance>0;
  let seed=0;
  for (const char of id) seed=(Math.imul(seed,31)+char.charCodeAt(0))>>>0;
  return {id,site,kind:input.kind,shelter:input.shelter,started:tick,status:"planned",
    participants:members.map(member=>({...member,completed:0,streak:0,longest:0})),watches,duration,progress:0,
    // Foundry merges nested flag fields. Clear old per-camp receipts explicitly.
    prepProgress:0,
    rest:Object.fromEntries(Object.keys(previous?.rest??{}).map(id=>[id,null])),
    prep:Object.fromEntries(Object.keys(previous?.prep??{}).map(id=>[id,null])),
    chance:input.chance,window:draws ? 1+(seed%duration) : null,
    encounterChecked:!draws,detection:null,encounter:null,pending:null,lastSleepTick:null};
}

export function campWatcher(camp,offset) {
  const assignment=camp.watches.find(row=>row.start<=offset&&offset<row.end);
  return assignment ? camp.participants.find(member=>member.id===assignment.id) : null;
}

export function remainingCampTime(camp,kind) {
  if (kind==="camp") return Math.max(0,camp.duration-camp.progress);
  if (kind==="preparations") return Math.max(0,PREPARATION_TIME-camp.prepProgress);
  throw Error("Choose a supported camp activity.");
}

export function recordCampTime(camp,operation) {
  if (!camp || operation.status!=="complete" || operation.camp!==camp.id) return;
  const elapsed=operation.target-operation.before;
  if (elapsed<0) return;
  if (operation.kind==="camp" && camp.progress===operation.campProgress) {
    const start=camp.progress,end=Math.min(camp.duration,start+elapsed);
    for (const member of camp.participants) {
      if (camp.lastSleepTick!==operation.before) member.streak=0;
      const duty=camp.watches.find(row=>row.id===member.id&&row.start<end&&row.end>start);
      const asleep=seconds=>{
        member.completed+=seconds;
        member.streak+=seconds;
        member.longest=Math.max(member.streak,member.longest);
      };
      if (duty) {
        asleep(Math.max(0,duty.start-start));
        member.streak=0;
        asleep(Math.max(0,end-duty.end));
      } else asleep(end-start);
      if (operation.campEncounter) member.streak=0;
    }
    camp.lastSleepTick=operation.target;
    camp.progress=end;
    if (operation.campDraw) camp.encounterChecked=true;
    camp.status=operation.campEncounter ? "paused" : end===camp.duration ? "complete" : "resting";
  } else if (operation.kind==="preparations" && camp.prepProgress===operation.campProgress) {
    camp.prepProgress=Math.min(PREPARATION_TIME,camp.prepProgress+elapsed);
  }
}

export function restEligibility(camp,member,previous,tick) {
  if (camp.status==="abandoned") return "This rest was abandoned.";
  if (camp.status!=="complete") return "Complete the planned sleep first.";
  if (member.completed<member.sleep) return "This character did not complete enough sleep.";
  if (member.completed===0&&member.sleep===0) return "A sleepless character’s recovery needs a GM ruling.";
  if (camp.rest[member.id]) return "This rest already has a recovery receipt.";
  if (Number.isSafeInteger(previous?.restAt)&&tick-previous.restAt<DAY) return "This character already recovered from rest within 24 hours.";
  return "";
}

export function preparationEligibility(camp,member,previous,tick) {
  if (camp.rest[member.id]?.status!=="complete") return "Confirm the character’s recovery first.";
  if (camp.prepProgress<PREPARATION_TIME) return "Complete the preparation hour first.";
  if (camp.prep[member.id]) return "This character already has a preparation receipt.";
  if (Number.isSafeInteger(previous?.prepAt)&&tick-previous.prepAt<DAY) return "This character already prepared within 24 hours.";
  return "";
}

export function campPublic(camp,{withheld=false}={}) {
  if (!camp) return {};
  const watch=campWatcher(camp,camp.progress);
  return {status:camp.status,kind:accommodations[camp.kind],shelter:camp.shelter,
    ...(!withheld ? {place:camp.site.name} : {}),
    minutes:Math.floor(camp.progress/60),plannedMinutes:Math.ceil(camp.duration/60),
    ...(watch&&["planned","resting","paused"].includes(camp.status) ? {watch:watch.name} : {}),
    participants:camp.participants.map(member=>({
      name:member.name,sleepMinutes:Math.floor(member.completed/60),
      ...(camp.rest[member.id]?.status==="complete" ? {healed:camp.rest[member.id].healed} : {}),
      prepared:camp.prep[member.id]?.status==="complete",
    })),
    preparationMinutes:Math.floor(camp.prepProgress/60)};
}
