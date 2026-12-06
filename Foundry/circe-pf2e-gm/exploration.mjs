// SPDX-License-Identifier: AGPL-3.0-only
// Travel progress, encounter draws and discoveries share the clock journal.
export const activities = Object.freeze({
  steady:"Travel steadily", "avoid-notice":"Avoid Notice", defend:"Defend", "detect-magic":"Detect Magic",
  investigate:"Investigate", "repeat-spell":"Repeat a Spell", scout:"Scout", search:"Search",
  "follow-expert":"Follow the Expert", hustle:"Hustle",
});

export const encounterKinds = Object.freeze({
  traveller:"Travellers or merchants", patrol:"A local patrol", wildlife:"Wildlife",
  hazard:"An environmental hazard", discovery:"A discovery", social:"A social encounter", hostile:"Potentially hostile creatures",
});

const defaults={chance:0, interval:60, threat:"moderate", dangerous:false, area:"settlement", region:"", terrain:""};
const xpByLevel=[10,15,20,30,40,60,80,120,160];
const threats={trivial:[40,10],low:[60,20],moderate:[80,20],severe:[120,30],extreme:[160,40]};
const areas=["settlement","wilderness","building","dungeon"];
const periods=["night","dawn","morning","afternoon","dusk","evening"];
const caution=new Set(["scout","avoid-notice","search","detect-magic"]);

const text=value=>String(value??"").trim().slice(0,120);
const key=value=>text(value).toLocaleLowerCase();
const whole=(value,min,max)=>Number.isInteger(value)&&value>=min&&value<=max;
export function explorationOf(state) {
  return state.exploration ??= {actors:{},config:{...defaults},cards:[],finds:[],encounters:[],
    visited:{},elapsed:0,nextAt:null,current:null};
}

export function configureExploration(exploration,input) {
  const {chance,interval,threat,area}=input;
  if (!whole(chance,0,100) || !whole(interval,10,480) || !Object.hasOwn(threats,threat) || !areas.includes(area))
    throw Error("Choose an area, threat, chance (0–100%) and interval (10–480 minutes).");
  const changed=exploration.config.chance===0 || exploration.config.interval!==interval;
  exploration.config={chance,interval,threat,dangerous:input.dangerous===true,area,region:text(input.region),terrain:text(input.terrain)};
  if (changed) exploration.nextAt=exploration.elapsed+interval*60;
}

export function setActivity(exploration,actor,input) {
  if (!Object.hasOwn(activities,input.kind)) throw Error("Choose a supported exploration activity.");
  const prior=exploration.actors[actor.id];
  exploration.actors[actor.id]={kind:input.kind,skill:text(input.skill),expert:text(input.expert),
    spell:text(input.spell),hustled:prior?.hustled??0,name:text(actor.name)};
}

export function explorationPace(exploration,journey,party) {
  if (!journey || !party.length || !Object.keys(exploration?.actors??{}).length) return {rate:1,limit:Infinity,hustle:[]};
  const allHustle=party.every(member=>exploration.actors[member.id]?.kind==="hustle");
  let limit=Infinity;
  const speeds=party.map(member=>{
    const activity=exploration.actors[member.id];
    const speed=member.speed;
    if (!Number.isFinite(speed) || speed<=0) throw Error("Read the party's usable movement speeds before travelling.");
    if (!activity || activity.kind==="steady") return speed;
    if (activity.kind==="hustle") {
      if (!allHustle) throw Error("Everyone travelling together must choose Hustle. Change activity or split the party manually.");
      if (!Number.isInteger(member.constitution)) throw Error("PF2e did not provide a Constitution modifier for Hustle.");
      limit=Math.min(limit,Math.max(1,member.constitution)*600-activity.hustled);
      return speed*2;
    }
    const half=speed/2;
    // Search and Detect Magic use the cautious cap. GM adjudicates feat-specific coverage.
    return ["search","detect-magic"].includes(activity.kind) ? Math.min(half,15) : half;
  });
  const base=journey.route.speed*(journey.route.pace==="half" ? .5 : 1);
  if (!Number.isFinite(base) || base<=0) throw Error("Replan the journey with a usable travel speed.");
  if (limit<=0) throw Error("The party has used its available Hustle. Choose a different activity.");
  const chosen=allHustle ? Math.min(...speeds) : Math.min(base,...speeds);
  return {rate:chosen/base,limit,hustle:allHustle ? party.map(member=>member.id) : []};
}

export function travelTiming(journey,pace) {
  const remaining=journey.route.seconds-journey.spent-(journey.remainder??0);
  return Math.max(0,Math.ceil(remaining/pace.rate-1e-8));
}

export function encounterBudget(levels,enemyLevels,threat,calculateXP) {
  if (!levels.length || levels.some(level=>!whole(level,0,25)) || !Object.hasOwn(threats,threat)) return null;
  const partyLevel=Math.round(levels.reduce((sum,value)=>sum+value,0)/levels.length);
  const xp=enemyLevels.map(level=>Number.isInteger(level) ? xpByLevel[level-partyLevel+4] : undefined);
  const [base,adjust]=threats[threat];
  const budget=Math.max(0,base+(levels.length-4)*adjust);
  const known=!xp.includes(undefined);
  const nativeXP=known ? calculateXP?.(partyLevel,levels.length,enemyLevels) : undefined;
  return {partyLevel,budget,xp:!known ? null : Number.isSafeInteger(nativeXP) ? nativeXP : xp.reduce((sum,n)=>sum+n,0),
    aboveRange:enemyLevels.some(level=>Number.isInteger(level)&&level>partyLevel+4)};
}

function random(seed,window,salt) {
  let hash=2166136261;
  for (const char of `${seed}:${window}:${salt}`) hash=Math.imul(hash^char.charCodeAt(0),16777619);
  hash=Math.imul(hash^(hash>>>16),0x7feb352d);
  hash=Math.imul(hash^(hash>>>15),0x846ca68b);
  return ((hash^(hash>>>16))>>>0)/4294967296;
}

export function encounterCard(input) {
  const title=text(input.title), kind=input.kind;
  if (!title || !Object.hasOwn(encounterKinds,kind)) throw Error("Name the encounter and choose a type.");
  const actorIds=Array.isArray(input.actorIds) ? [...new Set(input.actorIds)].slice(0,12) : [];
  if (kind==="hostile" && !actorIds.length) throw Error("Select the native actors that could become hostile.");
  const area=input.area||"",period=input.period||"";
  if (area&&!areas.includes(area) || period&&!periods.includes(period)) throw Error("Invalid encounter filters.");
  return {title,kind,area,period,region:text(input.region),terrain:text(input.terrain),route:input.route===true,
    event:text(input.event),actorIds,source:text(input.source)};
}

function fits(card,context) {
  return (!card.area || card.area===context.area) && (!card.period || card.period===context.period) &&
    (!card.region || key(card.region)===key(context.region)) && (!card.terrain || key(card.terrain)===key(context.terrain)) &&
    (!card.route || context.route) && (!card.event || context.events.some(title=>key(title)===key(card.event)));
}

function candidates(exploration,context,party,actors,calculateXP) {
  const matches=[];
  for (const card of exploration.cards) {
    if (!fits(card,context) || card.actorIds.some(id=>!actors[id])) continue;
    const budget=card.kind==="hostile" ? encounterBudget(party.map(member=>member.level),
      card.actorIds.map(id=>actors[id].level),exploration.config.threat,calculateXP) : null;
    if (card.kind==="hostile") {
      if (!budget || budget.xp===null && !budget.aboveRange) continue;
      if ((budget.aboveRange || budget.xp>budget.budget) && !exploration.config.dangerous) continue;
    }
    matches.push({...card,budget,participants:card.actorIds.map(id=>actors[id])});
  }
  if (matches.length) return matches;
  const night=context.period==="night";
  const kinds=context.area==="settlement" ? ["patrol",night?"patrol":"traveller","social","discovery"] :
    context.area==="wilderness" ? ["wildlife","hazard","discovery",
      ...(["forest","swamp"].includes(context.terrain) ? ["wildlife"] : []),
      ...(["mountain","desert"].includes(context.terrain) ? ["hazard"] : []),
      ...(context.route && !night ? ["traveller"] : []),
      ...(context.nearby?.some(place=>["settlement","city","town","village"].includes(place.type)) ? ["patrol"] : [])
    ] : ["hazard","discovery"];
  if (context.activities?.some(kind=>caution.has(kind))) kinds.push("discovery");
  return kinds.map(kind=>({kind,title:encounterKinds[kind],actorIds:[],participants:[]}));
}

export function planExploration(exploration,maxSeconds,context,party,actors,calculateXP) {
  if (!exploration?.config.chance || !exploration.seed || maxSeconds<=0) return null;
  const before=exploration.elapsed;
  const interval=exploration.config.interval*60;
  const limit=before+maxSeconds;
  let next=exploration.nextAt??before+interval;
  while (next<=limit) {
    if (random(exploration.seed,next,"chance")<exploration.config.chance/100) {
      const current=typeof context==="function" ? context(next-before) : context;
      const pool=candidates(exploration,current,party,actors,calculateXP);
      const entry=pool[Math.floor(random(exploration.seed,next,"selection")*pool.length)];
      return {before,spent:next-before,nextAt:next+interval,entry:{...entry,
        id:"explore-"+next,status:"open",context:current}};
    }
    next+=interval;
  }
  return {before,spent:maxSeconds,nextAt:next};
}

export function recordExploration(state,operation) {
  const plan=operation.exploration;
  if (!plan || operation.status!=="complete") return;
  const exploration=explorationOf(state);
  if (exploration.elapsed!==plan.before || plan.spent!==operation.target-operation.before) return;
  exploration.elapsed+=plan.spent;
  exploration.nextAt=plan.nextAt;
  if (plan.entry && !exploration.encounters.some(record=>record.id===plan.entry.id)) {
    const entry={...plan.entry,tick:operation.target};
    exploration.encounters.push(entry);
    exploration.current=entry.id;
    state.events.push({id:entry.id,title:"Exploration encounter: "+entry.title,tick:entry.tick,
      public:false,interrupt:true,status:"pending"});
  }
}

export function visitExplorationSite(state,operation) {
  if (operation.status!=="complete" || !operation.explorationSite) return;
  const exploration=explorationOf(state);
  const site=operation.explorationSite;
  exploration.visited[site.id]={site,tick:operation.target};
}

export function addDiscovery(exploration,site,input,id) {
  const title=text(input.title), evidence=text(input.evidence), dc=Number(input.dc);
  if (!title || !evidence || !whole(dc,1,60) || !["none","darkvision","scent"].includes(input.sense) ||
      !["search","investigate","detect-magic"].includes(input.activity)) throw Error("Enter a discovery, its evidence, a DC and requirements.");
  if (exploration.finds.some(find=>find.site.id===site.id && key(find.title)===key(title)))
    throw Error("This site already has a discovery with that name.");
  const find={id,site,title,evidence,dc,sense:input.sense,activity:input.activity,skill:text(input.skill),
    share:input.share===true && !site.withheld,state:"hidden",attempts:{}};
  exploration.finds.push(find);
  return find;
}

export function publicExploration(state,site,{withheld=false}={}) {
  const exploration=state.exploration;
  if (!exploration) return undefined;
  const active=exploration.encounters.find(row=>row.id===exploration.current&&row.status==="open"&&row.confirmed);
  const confirmed=state.operation?.status==="complete" && state.operation.explorationSite?.id===site.id;
  const environment=confirmed ? state.operation.explorationEnvironment : null;
  return {site:site.name,...(!withheld ? {siteId:site.id,area:environment?.area??exploration.config.area,
    terrain:exploration.config.terrain||environment?.terrain||""} : {}),
    actors:Object.values(exploration.actors).map(({name,kind})=>({name,activity:activities[kind]})),
    discoveries:exploration.finds.filter(row=>row.state==="discovered"&&row.share)
      .map(row=>({id:row.id,site:row.site.name,siteId:row.site.id,title:row.title,evidence:row.evidence,tick:row.tick})),
    encounter:active && !withheld ? {title:active.title,kind:active.kind,participants:active.participants.map(actor=>actor.name)} : undefined};
}
