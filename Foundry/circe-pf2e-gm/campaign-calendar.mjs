// SPDX-License-Identifier: AGPL-3.0-only
// Dates are labels on Foundry's world ticks. No wall-clock time enters this module.
export const DAY=86400;
export const TREAT_WOUNDS_MINUTES=10;
export const activityLimits=Object.freeze({
  conversation:[1,15],exploration:[10,240],wait:[10,1440],rest:[480,480],
  travel:[60,1440],downtime:[480,10080],
});

const integer=(n,min,max)=>Number.isSafeInteger(n) && n>=min && n<=max;
export function calendarDefinition(input) {
  const name=typeof input?.name==="string" ? input.name.trim() : "";
  const months=input?.months;
  if (!name || name.length>60 || !Array.isArray(months) || !integer(months.length,1,24))
    throw Error("Give the calendar a name and a list of 1–24 months.");
  const clean=months.map(row=>{
    const label=typeof row?.name==="string" ? row.name.trim() : "";
    if (!label || label.length>32 || !integer(row.days,1,100))
      throw Error("Each month needs a name and 1–100 days.");
    return {name:label,days:row.days};
  });
  if (new Set(clean.map(month=>month.name.toLowerCase())).size!==clean.length)
    throw Error("Month names must be distinct.");
  const leap=input.leap ?? null;
  if (leap && (!integer(leap.cycle,2,1000) || !integer(leap.month,1,clean.length)))
    throw Error("A leap rule needs a cycle of 2–1000 years and a valid month.");
  return {name,months:clean,leap:leap ? {cycle:leap.cycle,month:leap.month} : null};
}

function monthDays(calendar,year,month) {
  const leap=calendar.leap;
  return calendar.months[month-1].days+(leap?.month===month && year%leap.cycle===0 ? 1 : 0);
}

function yearStart(calendar,year) {
  const elapsed=year-1;
  return elapsed*calendar.months.reduce((sum,row)=>sum+row.days,0)+
    (calendar.leap ? Math.floor(elapsed/calendar.leap.cycle) : 0);
}

export function dateSeconds(calendar,{year,month,day,hour=0,minute=0,second=0}) {
  if (!integer(year,1,999999) || !integer(month,1,calendar.months.length) ||
      !integer(day,1,monthDays(calendar,year,month)) || !integer(hour,0,23) ||
      !integer(minute,0,59) || !integer(second,0,59)) throw Error("Enter a valid calendar date and time.");
  let days=yearStart(calendar,year);
  for (let i=1;i<month;i++) days+=monthDays(calendar,year,i);
  return (days+day-1)*DAY+hour*3600+minute*60+second;
}

export function dateAt(calendar,seconds) {
  if (!Number.isSafeInteger(seconds) || seconds<0 || seconds>=yearStart(calendar,1000000)*DAY)
    throw Error("This time is outside the configured calendar.");
  const elapsed=Math.floor(seconds/DAY);
  let min=1,max=1000000;
  while (min+1<max) {
    const year=Math.floor((min+max)/2);
    if (yearStart(calendar,year)<=elapsed) min=year;
    else max=year;
  }
  let day=elapsed-yearStart(calendar,min),month=1;
  while (day>=monthDays(calendar,min,month)) day-=monthDays(calendar,min,month++);
  const time=seconds%DAY;
  return {year:min,month,day:day+1,hour:Math.floor(time/3600),minute:Math.floor(time/60)%60,second:time%60};
}

export function clockLabel(hour) {
  if (hour<5 || hour>=21) return "night";
  if (hour<7) return "dawn";
  if (hour<12) return "morning";
  if (hour<17) return "afternoon";
  return hour<19 ? "dusk" : "evening";
}

export function parseDate(value) {
  const match=/^(\d{1,6})-(\d{1,2})-(\d{1,3})[ T](\d{1,2}):(\d{2})$/.exec(value.trim());
  if (!match) throw Error("Enter the date as year-month-day HH:MM.");
  const [year,month,day,hour,minute]=match.slice(1).map(Number);
  return {year,month,day,hour,minute};
}

export function durationLimits(config,kind) {
  if (kind==="medicine") return {suggested:TREAT_WOUNDS_MINUTES,ceiling:TREAT_WOUNDS_MINUTES,fixed:true};
  const [suggested,ceiling]=activityLimits[kind] ?? [];
  if (!suggested) throw Error("Choose a supported timed activity.");
  const limit=config?.limits?.[kind];
  if (limit!==undefined && !integer(limit,1,10080)) throw Error("Set each activity limit to 1–10080 minutes.");
  const fixed=kind==="rest";
  return {suggested:fixed ? suggested : Math.min(suggested,limit ?? ceiling), ceiling:fixed ? ceiling : limit ?? ceiling,fixed};
}

export function checkedDuration(config,kind,minutes) {
  const limits=durationLimits(config,kind);
  if (!integer(minutes,1,limits.ceiling) || limits.fixed && minutes!==limits.suggested)
    throw Error(limits.fixed ? `This activity takes ${limits.suggested} minutes.` : `Enter 1–${limits.ceiling} minutes.`);
  return minutes*60;
}

export function dueEvents(events,tick) {
  return events.map(event=>event.status==="pending" && event.tick<=tick ? {...event,status:"due"} : event);
}

export function advanceTarget(events,tick,intended,{interrupt=true}={}) {
  if (!Number.isSafeInteger(tick) || !Number.isSafeInteger(intended)) throw Error("Foundry’s clock returned an invalid tick.");
  if (!interrupt || intended<=tick) return intended;
  const blocker=events.filter(event=>event.interrupt && ["pending","due"].includes(event.status))
    .sort((a,b)=>a.tick-b.tick)[0];
  return blocker && blocker.tick<=intended ? Math.max(tick,blocker.tick) : intended;
}

export function publicEvents(events) {
  return events.filter(event=>event.public===true).map(({id,title,tick,status})=>({id,title,tick,status}));
}

export function recoverAdvance(operation,tick) {
  if (operation?.status!=="issued") return operation;
  return {...operation,status:tick===operation.target ? "complete" : "review"};
}
