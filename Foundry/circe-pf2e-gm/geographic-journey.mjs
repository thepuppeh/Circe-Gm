// SPDX-License-Identifier: AGPL-3.0-only
const point=value=>Array.isArray(value) && value.length===2 && Number.isFinite(value[0]) &&
  Number.isFinite(value[1]) && Math.abs(value[0])<=180 && Math.abs(value[1])<=90;

export function makeJourney(id,route,start,departure,location) {
  const legs=route?.legs;
  if (!point(start) || !Array.isArray(legs) || !legs.length || legs.length>2500 ||
    !["mapped","wilderness"].includes(route.style) || typeof route.destination?.name!=="string" ||
    typeof route.destination?.id!=="string" ||
    !legs.every((leg,i)=>point(leg.from) && point(leg.to) && Number.isSafeInteger(leg.seconds) && leg.seconds>0 &&
      Number.isFinite(leg.km) && leg.km>0 &&
      JSON.stringify(leg.from)===JSON.stringify(i===0 ? start : legs[i-1].to)))
    throw Error("The measured route does not match the party’s current position.");
  const seconds=legs.reduce((sum,leg)=>sum+leg.seconds,0);
  if (!Number.isSafeInteger(seconds) || seconds<1) throw Error("The route has an invalid duration.");
  const origin=location?.id&&location.name ? {id:location.id,name:location.name,visibility:location.visibility} : null;
  return {id,route:{...route,seconds},started:departure,origin,spent:0,status:"underway"};
}

export function publicJourneyDeparture(journey,position) {
  if (!journey?.origin || journey.private || position?.private || journey.origin.visibility==="hidden") return undefined;
  if (journey.status==="underway" || (journey.status==="arrived" &&
      position?.location?.id===journey.route.destination.id)) return journey.origin.name;
  return undefined;
}

export function travelState(journey) {
  if (!journey) return null;
  const progress=journey.spent+(journey.remainder??0);
  let time=progress, km=0, position=journey.route.legs[0].from;
  for (const leg of journey.route.legs) {
    const fraction=Math.min(1,time/leg.seconds);
    km+=leg.km*fraction;
    const [lon,lat]=leg.from;
    const delta=((leg.to[0]-lon+540)%360)-180;
    position=fraction===1 ? leg.to : [((lon+delta*fraction+540)%360)-180,lat+(leg.to[1]-lat)*fraction];
    time-=Math.min(time,leg.seconds);
    if (!time) break;
  }
  return {position,km,remaining:journey.route.seconds-progress};
}

export function recordJourneyAdvance(state,operation) {
  const journey=state.journey;
  if (!journey || operation.journey!==journey.id || operation.status!=="complete" ||
      journey.spent!==operation.progress || (journey.remainder??0)!==(operation.fraction??0)) return;
  const elapsed=Math.max(0,operation.target-operation.before);
  const total=Math.min(journey.route.seconds,journey.spent+(journey.remainder??0)+elapsed*(operation.rate??1)+1e-8);
  journey.spent=Math.floor(total);
  journey.remainder=total-journey.spent;
  if (journey.remainder<1e-6) journey.remainder=0;
  for (const id of operation.hustle??[]) {
    const activity=state.exploration?.actors[id];
    if (activity) activity.hustled+=elapsed;
  }
  const progress=travelState(journey);
  if (!progress.remaining) journey.status="arrived";
  state.geographicPosition={point:progress.position,location:journey.status==="arrived" ? journey.route.destination : null,
    private:journey.status==="arrived" ? journey.route.destination.visibility==="hidden" : journey.private};
}
