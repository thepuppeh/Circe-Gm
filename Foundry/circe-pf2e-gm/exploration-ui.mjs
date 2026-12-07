// SPDX-License-Identifier: AGPL-3.0-only
import {addDiscovery,activities,configureExploration,encounterCard,encounterKinds,explorationOf,setActivity} from "./exploration.mjs";
import {advanceClock,clockGM,clockState,displayTime,explorationSite,interveneClock,journeyDuration,
  reviewExploration,updateExploration,worldTick} from "./campaign-clock.mjs";
import {availableExplorationSpells,beginExplorationCombat,foundryExplorationParty,prepareExplorationEncounter,rollDiscovery,
  rollExplorationInitiative,validateActivity,validateDiscoveryCheck} from "./exploration-foundry.mjs";
import {encounterScene,viewedEncounter} from "./combat.mjs";
import {renderIntervention} from "./gm-intervention.mjs";

const moduleId="circe-pf2e-gm";
let currentPanel;
const requestFlag="explorationRequest";
const enforceGM=()=>{if (!clockGM()) throw Error("The active GM must confirm this exploration change.");};
const actorOptions=actors=>actors.map(actor=>[actor.id,actor.name]);
const choices=Object.entries(activities);
const getActor=id=>game.actors.get(id);

function element(parent,tag,text) {
  const item=document.createElement(tag);
  if (text) item.textContent=text;
  parent.append(item);
  return item;
}

function field(parent,name,value="",type="text") {
  const control=element(element(parent,"label",name+" "),"input");
  control.setAttribute("aria-label",name);
  control.type=type;
  if (type==="checkbox") control.checked=Boolean(value);
  else control.value=value;
  return control;
}

function select(parent,name,options,value) {
  const control=element(element(parent,"label",name+" "),"select");
  control.setAttribute("aria-label",name);
  for (const [v,label] of options) control.add(new Option(label,v));
  if (value) control.value=value;
  return control;
}

function section(parent,title) {
  const node=element(parent,"details");
  element(node,"summary",title);
  return node;
}

async function nativeWork(kind,title,operation,saveResult) {
  enforceGM();
  const id=foundry.utils.randomID();
  await updateExploration((exploration,state)=>{
    if (["issued","review"].includes(exploration.work?.status))
      throw Error("Resolve the previous native exploration operation first.");
    operation.issue?.(exploration,state);
    exploration.work={id,kind,title,status:"issued"};
  });
  try {
    const result=await operation.roll();
    await updateExploration((exploration,state)=>{
      if (exploration.work?.id!==id || exploration.work.status!=="issued")
        throw Error("The pending operation changed. Review the native result before continuing.");
      saveResult(exploration,state,result);
      exploration.work.status="complete";
    });
  } catch (error) {
    await reviewExploration(error.message);
    throw error;
  }
}

function activityEditor(parent,actor,party,existing,onSave,addButton) {
  const old=existing??{};
  const type=select(parent,"Activity",choices,old.kind??"steady");
  const extra=element(parent,"div");
  let readExtra=()=>({});
  type.onchange=()=>{
    extra.replaceChildren();
    const kind=type.value;
    readExtra=()=>({});
    if (kind==="repeat-spell") {
      const spell=select(extra,"Repeat cantrip",availableExplorationSpells(actor).map(item=>[item.id,item.name]),old.spell);
      readExtra=()=>({spell:spell.value});
    }
    if (kind==="investigate" || kind==="follow-expert") {
      const available=Object.entries(actor.skills??{}).map(([id,skill])=>[skill.slug??id,skill.label??id]);
      const skill=select(extra,"Skill",available,old.skill);
      const expert=kind==="follow-expert" ? select(extra,"Willing expert",actorOptions(party.filter(other=>other.id!==actor.id)),old.expert) : null;
      readExtra=()=>({skill:skill.value,expert:expert?.value});
    }
  };
  type.onchange();
  addButton(parent,clockGM()?"Set activity":"Request activity",()=>onSave({kind:type.value,...readExtra()}));
}

export function openExploration() {
  if (currentPanel?.isConnected) return currentPanel.querySelector("button")?.focus({preventScroll:true});
  const holder=element(document.body,"section");
  holder.className="circe-combat-actions";
  holder.setAttribute("aria-label","Circe Exploration");
  currentPanel=holder;
  element(holder,"strong","Exploration");
  const close=element(holder,"button","Close");
  const updates=["circe.clock","circe.exploration","canvasReady","createCombat","updateCombat","deleteCombat"];
  const refresh=()=>{
    if (!holder.isConnected) {
      for (const hook of updates) Hooks.off(hook,refresh);
    } else if (!busy) void render().catch(error=>{notice.textContent=error.message;});
  };
  for (const hook of updates) Hooks.on(hook,refresh);
  close.onclick=()=>{holder.remove();refresh();};
  const notice=element(holder,"p");
  notice.setAttribute("role","status");
  const body=element(holder,"div");
  let busy=false;
  let rememberedActor;
  const addButton=(parent,label,operation)=>{
    const control=element(parent,"button",label);
    control.type="button";
    control.onclick=()=>void run(operation);
    return control;
  };
  async function run(operation) {
    if (busy) return;
    busy=true;
    notice.textContent="";
    try {
      await operation();
      await render();
    } catch (error) {
      notice.textContent=error.message;
      await render().catch(()=>{});
    } finally {busy=false;}
  }
  async function render() {
    if (!holder.isConnected) return;
    const state=clockGM() ? await clockState() : {};
    const exploration=explorationOf(state);
    const gm=clockGM(),site=explorationSite(state);
    const party=foundryExplorationParty(exploration);
    const allowed=Array.from(game.actors).filter(actor=>actor.type==="character"&&(gm||actor.isOwner));
    body.replaceChildren();
    if (allowed.length) {
      const actorSelect=select(body,"Character",actorOptions(allowed),rememberedActor);
      actorSelect.onchange=()=>{
        rememberedActor=actorSelect.value;
        void render();
      };
      const actor=getActor(actorSelect.value),row=exploration.actors[actor.id];
      const requested=actor.getFlag(moduleId,requestFlag);
      if (gm && row) element(body,"p","Current activity · "+activities[row.kind]);
      if (requested) element(body,"p","Requested · "+(activities[requested.kind]??"Review activity"));
      if (gm && requested) addButton(body,"Approve requested activity",async()=>{
        await updateExploration(ex=>{
          validateActivity(actor,requested,ex);
          setActivity(ex,actor,requested);
        });
        await actor.unsetFlag(moduleId,requestFlag);
      });
      activityEditor(body,actor,party,gm ? row : requested,async input=>{
        if (!gm) {
          if (!actor.isOwner) throw Error("Only the character's owner may request an activity.");
          return actor.setFlag(moduleId,requestFlag,input);
        }
        await updateExploration(ex=>{
          validateActivity(actor,input,ex);
          setActivity(ex,actor,input);
        });
      },addButton);
      if (gm && row?.kind==="repeat-spell") element(body,"p","Confirm any spell effect in Foundry when it becomes relevant.");
    }
    if (!gm) return;
    element(body,"p",site.name+" · "+(displayTime().time??"Configure the Campaign Clock"));
    if (state.journey?.status==="underway") {
      try {element(body,"p",state.journey.route.destination.name+" · "+Math.ceil(journeyDuration(state)/60)+" travel minutes left at this pace");}
      catch(error) {element(body,"p",error.message);}
    }
    const minutes=field(body,"Exploration minutes",10,"number");
    addButton(body,"Explore here",()=>advanceClock({id:foundry.utils.randomID(),before:worldTick(),
      kind:"exploration",minutes:minutes.valueAsNumber}));
    addButton(body,"Reset Hustle allowance",async()=>{
      if (!await foundry.applications.api.DialogV2.confirm({window:{title:"Reset Hustle"},
        content:"Confirm the party has had the recovery you require.",rejectClose:false})) return;
      await updateExploration(ex=>{for (const activity of Object.values(ex.actors)) activity.hustled=0;});
    });

    const cfg=section(body,"Encounter settings");
    const area=select(cfg,"Area",[["settlement","Settlement"],["wilderness","Wilderness"],["building","Building"],["dungeon","Dungeon"]],exploration.config.area);
    const region=field(cfg,"Region override",exploration.config.region);
    const terrain=field(cfg,"Terrain override",exploration.config.terrain);
    const chance=field(cfg,"Encounter chance (%)",exploration.config.chance,"number");
    const interval=field(cfg,"Interval in minutes",exploration.config.interval,"number");
    const threat=select(cfg,"Preferred difficulty",["trivial","low","moderate","severe","extreme"].map(v=>[v,v]),exploration.config.threat);
    const dangerous=field(cfg,"Allow encounters above budget",exploration.config.dangerous,"checkbox");
    addButton(cfg,"Save encounter settings",()=>updateExploration(ex=>configureExploration(ex,{area:area.value,region:region.value,
      terrain:terrain.value,chance:chance.valueAsNumber,interval:interval.valueAsNumber,threat:threat.value,dangerous:dangerous.checked})));

    const cards=section(body,"Encounter roster");
    const title=field(cards,"Encounter name");
    const kind=select(cards,"Encounter type",Object.entries(encounterKinds));
    const areaFilter=select(cards,"Only in area",[["","Any"],["settlement","Settlement"],["wilderness","Wilderness"],
      ["building","Building"],["dungeon","Dungeon"]]);
    const regionFilter=field(cards,"Only in region");
    const terrainFilter=field(cards,"Only in terrain");
    const period=select(cards,"Only at time of day",[["","Any"],...["night","dawn","morning","afternoon","dusk","evening"].map(v=>[v,v])]);
    const route=field(cards,"Require active journey",false,"checkbox");
    const event=field(cards,"Only near scheduled event");
    const source=field(cards,"Habitat or lore source");
    const actors=select(cards,"Existing NPC actors",actorOptions(Array.from(game.actors).filter(actor=>actor.type==="npc"&&!actor.isMerchant&&!actor.isLoot)));
    actors.multiple=true;
    addButton(cards,"Add encounter",()=>updateExploration(ex=>{
      if (ex.cards.length>=64) throw Error("The roster supports 64 entries.");
      ex.cards.push({...encounterCard({title:title.value,kind:kind.value,area:areaFilter.value,region:regionFilter.value,
        terrain:terrainFilter.value,period:period.value,route:route.checked,event:event.value,source:source.value,
        actorIds:Array.from(actors.selectedOptions).map(option=>option.value)}),id:foundry.utils.randomID()});
    }));
    for (const card of exploration.cards) {
      const line=element(cards,"p",card.title);
      addButton(line,"Remove",()=>updateExploration(ex=>{ex.cards=ex.cards.filter(row=>row.id!==card.id);}));
    }

    const encounters=section(body,"Encounters");
    const pending=exploration.encounters.find(row=>row.id===exploration.current&&row.status==="open");
    if (pending) {
      encounters.open=true;
      element(encounters,"p",pending.title+" · "+(pending.confirmed?"Confirmed":"Awaiting GM confirmation"));
      if (pending.context.region) element(encounters,"p",pending.context.region+" · "+pending.context.terrain);
      if (pending.budget) element(encounters,"p",pending.budget.xp===null ? "Beyond the supported encounter budget. Consider avoidance." :
        pending.budget.xp+" XP · Preferred budget "+pending.budget.budget+(pending.budget.xp>pending.budget.budget?" · Above budget":""));
      if (!pending.confirmed) addButton(encounters,"Confirm encounter",()=>updateExploration(ex=>{
        const entry=ex.encounters.find(row=>row.id===ex.current&&row.id===pending.id);
        if (!entry || entry.status!=="open") throw Error("This encounter is no longer pending.");
        entry.confirmed=true;
      }));
    }
    if (!pending || pending.confirmed&&pending.kind==="hostile") {
      addButton(encounters,"Prepare selected exploration combat",async()=>{
        const scene=encounterScene(game);
        if (!scene) throw Error("Open the appropriate Foundry scene and select the participants.");
        if (!await foundry.applications.api.DialogV2.confirm({window:{title:"Prepare native combat"},
          content:"Confirm that you want to prepare a tracker for the selected tokens.",rejectClose:false})) return;
        const tokens=Array.from(canvas.tokens.controlled).map(token=>token.id);
        const combat=await prepareExplorationEncounter(scene,tokens,pending,exploration);
        if (pending) await updateExploration(ex=>{
          const row=ex.encounters.find(entry=>entry.id===pending.id&&entry.status==="open");
          if (row) row.combat=combat.id;
        });
      });
    }
    const combat=viewedEncounter(game);
    const profile=combat?.getFlag(moduleId,"explorationStart");
    if (profile&&!combat.started) {
      encounters.open=true;
      const member=Array.from(combat.combatants).find(row=>row.initiative==null&&!row.defeated);
      if (member) addButton(encounters,"Roll initiative for "+member.name,()=>nativeWork("initiative","Review initiative for "+member.name,
        {roll:()=>rollExplorationInitiative(combat,member,profile)},()=>{}));
      else addButton(encounters,"Begin native combat",()=>nativeWork("combat","Review the start of exploration combat",
        {roll:()=>beginExplorationCombat(combat)},()=>{}));
    }
    if (exploration.work?.status==="issued") addButton(encounters,"Review unfinished operation",
      ()=>reviewExploration("Reconcile the unfinished native action in Foundry. Circe will not roll it again."));
    if (state.intervention?.current) {
      encounters.open=true;
      renderIntervention(encounters,state.intervention.current,(kind,id)=>run(()=>interveneClock(kind,id)),
        {resumeBlocked:Boolean(pending&&(game.combats.get(pending.combat)||
          game.combats.find(combat=>combat.getFlag(moduleId,"explorationStart")?.id===pending.id)))});
    }
    for (const past of exploration.encounters.filter(row=>row.status!=="open").slice(-6).reverse())
      element(encounters,"p",past.title+" · "+past.status);

    const searches=section(body,"Discoveries at this site");
    const label=field(searches,"Discovery name");
    const clue=field(searches,"Evidence to reveal");
    const dc=field(searches,"Secret check DC",15,"number");
    const required=select(searches,"Discovery activity",[["search","Search"],["investigate","Investigate"],["detect-magic","Detect Magic"]]);
    const sense=select(searches,"Required sense",[["none","No special sense"],["darkvision","Darkvision"],["scent","Scent"]]);
    const skill=field(searches,"Required knowledge skill");
    const share=field(searches,"Share once discovered",false,"checkbox");
    addButton(searches,"Add hidden discovery",()=>updateExploration((ex,fresh)=>{
      addDiscovery(ex,explorationSite(fresh),{title:label.value,evidence:clue.value,dc:dc.valueAsNumber,activity:required.value,
        sense:sense.value,skill:skill.value,share:share.checked},foundry.utils.randomID());
    }));
    const character=getActor(rememberedActor??allowed[0]?.id);
    for (const find of exploration.finds.filter(row=>row.site.id===site.id)) {
      const line=element(searches,"p",find.title+" · "+find.state);
      if (!character || find.state==="discovered" || find.attempts[character.id]) continue;
      const detection=find.activity==="detect-magic";
      addButton(line,detection?"Confirm detected aura":"Secret check",async()=>{
        if (detection && !await foundry.applications.api.DialogV2.confirm({
          window:{title:"Confirm Detect Magic"},content:"Confirm the native spell was cast and this aura was in its detection range.",rejectClose:false
        })) return;
        await nativeWork("discovery","Review the exploration check",{
          issue:(ex,fresh)=>{
            const row=ex.finds.find(item=>item.id===find.id);
            if (!row || row.state!=="hidden" || row.attempts[character.id] || row.site.id!==explorationSite(fresh).id)
              throw Error("This discovery is no longer eligible for that attempt.");
            validateDiscoveryCheck(character,row,ex);
            row.attempts[character.id]={status:"issued",tick:worldTick()};
          },
          roll:()=>detection ? {success:true,source:"GM-confirmed native Detect Magic"} : rollDiscovery(character,find,exploration),
        },(ex,_fresh,result)=>{
          const row=ex.finds.find(item=>item.id===find.id);
          row.attempts[character.id]={status:"complete",tick:worldTick(),source:result.source};
          if (result.success) {
            row.state="discovered";
            row.tick=worldTick();
            notice.textContent=row.title+" · "+row.evidence;
          } else notice.textContent="The secret check is resolved.";
        });
      });
    }
    if (Object.hasOwn(exploration.visited,site.id)) element(searches,"p","Confirmed exploration time recorded here.");
  }
  void render().catch(error=>{notice.textContent=error.message;});
}

Hooks.on("getSceneControlButtons",controls=>{
  if (game.system?.id!=="pf2e" || !controls.tokens || !clockGM()&&!Array.from(game.actors).some(actor=>actor.type==="character"&&actor.isOwner)) return;
  controls.tokens.tools.circeExploration={name:"circeExploration",title:"Circe Exploration",icon:"fa-solid fa-compass",
    order:104,button:true,onChange:openExploration};
});
