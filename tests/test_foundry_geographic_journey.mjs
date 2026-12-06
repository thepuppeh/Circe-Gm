import test from "node:test";
import assert from "node:assert/strict";
import {makeJourney,publicJourneyDeparture,recordJourneyAdvance,travelState} from "../Foundry/circe-pf2e-gm/geographic-journey.mjs";

const route={style:"mapped",destination:{id:"inn",name:"Inn",visibility:"known"},legs:[
  {from:[179,0],to:[-179,0],seconds:120,km:2},
  {from:[-179,0],to:[-178,0],seconds:60,km:1},
]};

test("interrupted travel credits only the verified elapsed seconds and stays en route",()=>{
  const journey=makeJourney("j",route,[179,0],180);
  const state={journey};
  const first={journey:"j",progress:0,before:180,target:240,status:"complete"};
  recordJourneyAdvance(state,first);
  assert.equal(travelState(journey).remaining,120);
  assert.equal(Math.abs(state.geographicPosition.point[0]),180);
  assert.equal(state.geographicPosition.location,null);
  recordJourneyAdvance(state,first);
  assert.equal(journey.spent,60);
  recordJourneyAdvance(state,{...first,progress:60,before:240,target:360,status:"review"});
  assert.equal(journey.spent,60);
  recordJourneyAdvance(state,{...first,progress:60,before:240,target:360});
  assert.equal(journey.status,"arrived");
  assert.equal(state.geographicPosition.location.name,"Inn");
});

test("rerouting starts at the confirmed party position and rejects stale geometry",()=>{
  assert.throws(()=>makeJourney("new",route,[1,2],0),/current position/);
  const journey=makeJourney("new",route,[179,0],0);
  recordJourneyAdvance({journey},{journey:"old",progress:0,status:"complete",before:0,target:180});
  assert.equal(journey.spent,0);
});

test("the verified departure survives arrival and restart but an old or hidden departure stays private",()=>{
  const origin={id:"quay",name:"West Quay",visibility:"known"};
  const journey=makeJourney("j",route,[179,0],180,origin);
  const state={journey};
  assert.equal(publicJourneyDeparture(journey,{location:origin}),"West Quay");
  recordJourneyAdvance(state,{journey:"j",progress:0,before:180,target:360,status:"complete"});
  const restored=structuredClone(state);
  assert.equal(publicJourneyDeparture(restored.journey,restored.geographicPosition),"West Quay");
  assert.equal(publicJourneyDeparture(restored.journey,{location:{id:"other"}}),undefined);
  assert.equal(publicJourneyDeparture({...restored.journey,private:true},restored.geographicPosition),undefined);
  assert.equal(publicJourneyDeparture({...restored.journey,origin:{...origin,visibility:"hidden"}},restored.geographicPosition),undefined);
  assert.equal(publicJourneyDeparture(makeJourney("old",route,[179,0],180),{location:origin}),undefined);
});
