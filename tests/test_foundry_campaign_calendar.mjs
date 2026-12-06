import test from "node:test";
import assert from "node:assert/strict";
import {activityLimits,advanceTarget,calendarDefinition,checkedDuration,clockLabel,dateAt,dateSeconds,dueEvents,parseDate,publicEvents,recoverAdvance}
  from "../Foundry/circe-pf2e-gm/campaign-calendar.mjs";

const calendar=calendarDefinition({name:"Test calendar",months:[{name:"Rain",days:30},{name:"Light",days:31}],
  leap:{cycle:4,month:1}});
const date=value=>dateSeconds(calendar,parseDate(value));

test("valid calendar configuration protects month lengths and leap dates",()=>{
  assert.throws(()=>calendarDefinition({name:"x",months:[{name:"same",days:1},{name:"Same",days:1}]}),/distinct/);
  assert.throws(()=>calendarDefinition({...calendar,leap:{cycle:1,month:1}}),/cycle/);
  assert.throws(()=>date("3-1-31 00:00"),/valid/);
  assert.equal(date("4-2-1 00:00")-date("4-1-31 23:59"),60);
  assert.throws(()=>dateAt(calendar,-1),/outside/);
});

test("rollovers use authoritative seconds regardless of midnight, year or leap cycle",()=>{
  for (const [before,after] of [["3-1-30 23:59","3-2-1 00:00"],["3-2-31 23:59","4-1-1 00:00"],
    ["4-1-30 23:59","4-1-31 00:00"],["4-2-31 23:59","5-1-1 00:00"]]) {
    assert.equal(date(before)+60,date(after),before);
    assert.deepEqual(dateAt(calendar,date(after)),{...parseDate(after),second:0});
  }
  assert.equal(clockLabel(5),"dawn");
  assert.equal(clockLabel(22),"night");
});

test("activity caps allow estimates while rest uses its fixed duration",()=>{
  assert.equal(checkedDuration({}, "rest",480),480*60);
  assert.equal(checkedDuration({limits:{medicine:1}}, "medicine",10),600);
  assert.throws(()=>checkedDuration({}, "medicine",9),/10 minutes/);
  assert.throws(()=>checkedDuration({}, "rest",60),/480/);
  assert.throws(()=>checkedDuration({limits:{travel:30}}, "travel",31),/1–30/);
  assert.throws(()=>checkedDuration({}, "inventory",3),/supported/);
  assert.equal(checkedDuration({}, "conversation",activityLimits.conversation[0]),60);
});

test("advance stops at the first blocker, detects every crossed event and excludes private content",()=>{
  const reminder={id:"public",title:"A public meeting",tick:70,status:"pending",public:true};
  const trap={id:"private",title:"Hidden event",tick:120,status:"pending",interrupt:true};
  const nested={id:"other",tick:180,status:"pending",interrupt:true};
  const events=[nested,trap,reminder];
  assert.equal(advanceTarget(events,50,200),120);
  const due=dueEvents(events,120);
  assert.deepEqual(due.map(row=>row.status),["pending","due","due"]);
  assert.equal(advanceTarget(due,120,200),120);
  assert.deepEqual(publicEvents(due),[{id:"public",title:"A public meeting",tick:70,status:"due"}]);
  const resolved=due.map(row=>row.id==="private" ? {...row,status:"done"} : row);
  assert.equal(advanceTarget(resolved,120,200),180);
  assert.equal(advanceTarget(resolved,120,200,{interrupt:false}),200);
  assert.equal(dueEvents(resolved,50)[1].status,"done");
});

test("recovering an interrupted write never reissues or changes verified outcomes",()=>{
  const pending={id:"one",before:100,target:200,status:"issued"};
  assert.equal(recoverAdvance(pending,200).status,"complete");
  assert.equal(recoverAdvance(pending,100).status,"review");
  assert.equal(recoverAdvance(pending,160).status,"review");
  const done=recoverAdvance(pending,200);
  assert.equal(recoverAdvance(done,50),done);
});
