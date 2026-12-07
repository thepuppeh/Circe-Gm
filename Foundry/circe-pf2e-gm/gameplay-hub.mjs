import { bridgeEndpoint } from "./bridge-endpoint.mjs";
import {displayTime,clockState,interveneClock} from "./campaign-clock.mjs";
import {openClock} from "./campaign-clock-ui.mjs";
import {installCampaignOriginPrompt,openCampaignOrigins} from "./campaign-origins-ui.mjs";
import {openExploration} from "./exploration-ui.mjs";
import {openRest} from "./rest-camp-ui.mjs";
import {openMap} from "./world-map.mjs";
import {showConditions} from "./conditions-ui.mjs";
import {viewedEncounter} from "./combat.mjs";
import {combatHubStatus,openCombatActions,openSelectedSpellcasting,toggleReactionPause} from "./combat-actions-ui.mjs";
import {clientInterventions,renderIntervention} from "./gm-intervention.mjs";

const MODULE="circe-pf2e-gm";
const camping=new Set(["planned","resting","paused"]);

function node(parent,tag,value,attributes={}) {
  const part=document.createElement(tag);
  if (value) part.textContent=value;
  for (const [name,text] of Object.entries(attributes)) part.setAttribute(name,text);
  parent.append(part);
  return part;
}

export function hubOverview({gm,worldMap,sceneName,scene,clock,combat,tactics,camp,clockRecord}) {
  const geography=worldMap.position;
  const destination=!worldMap.withheld && geography?.destination;
  const place=worldMap.withheld ? "Location undisclosed" :
    geography?.location || (destination ? "On the road" : gm && scene?.location) || (gm && sceneName) || "No location confirmed";
  const remaining=destination && Number.isFinite(geography.remainingKm) ? " · "+geography.remainingKm.toFixed(1)+" km left" : "";
  const combatLabel=combat?.started ? "Round "+combat.round : combat ? "Initiative pending" : "No active encounter";
  return {
    entries:[
      ["Location",place],
      ["Campaign time",[clock?.date,clock?.time,clock?.period].filter(Boolean).join(" · ") || "Calendar unavailable"],
      ["Journey",destination ? destination+remaining : worldMap.withheld ? "Undisclosed" : "No active journey"],
      ["Combat",combatLabel+(gm && tactics.automation ? " · NPC automation "+tactics.automation.toLowerCase() : "")],
      ...(camping.has(camp?.status) ? [["Camp",camp.kind+" · "+camp.status]] : []),
    ],
    relevant:new Set([
      ...(combat ? ["combat","spells"] : []),
      ...(tactics.reaction ? ["reaction"] : []),
      ...(gm && scene?.merchant ? ["merchant"] : []),
      ...(destination || (gm && clockRecord?.journey?.status==="underway") ? ["map","exploration","supplies"] : []),
      ...(camping.has(camp?.status) ? ["rest"] : []),
    ]),
  };
}

function getLocalActor(activeGM,selected,character,gmActor) {
  if (selected.length===1 && selected[0].actor?.isOwner) return selected[0].actor;
  if (character?.isOwner) return character;
  if (activeGM) return gmActor();
  throw Error("Select a token you own or assign your character in Foundry.");
}

function openInventory(actor) {
  const sheet=actor.sheet;
  if (typeof sheet.activateTab!=="function") return sheet.render({force:true,tab:"inventory"});
  if (sheet.rendered) {
    sheet.activateTab("inventory");
  } else {
    const hook=Hooks.on("renderActorSheet",app=>{
      if (app!==sheet) return;
      Hooks.off("renderActorSheet",hook);
      sheet.activateTab("inventory");
    });
  }
  return sheet.render(true);
}

async function readMemory(view,fields={},signal=AbortSignal.timeout(6000)) {
  let response;
  try {
    response=await fetch(bridgeEndpoint,{method:"POST",
      headers:{"Content-Type":"application/json"},signal,
      body:JSON.stringify({action:"gameplay-hub",view,campaign:game.world.id,...fields})});
  } catch (error) {
    if (signal.aborted && error.name==="AbortError") throw error;
    throw Error("Campaign memory is unavailable. Check that the Circe bridge is running.");
  }
  if (!response.ok) throw Error("The bridge could not load campaign memory.");
  const answer=await response.json();
  if (answer.error) throw Error(answer.error);
  return answer;
}

export function installGameplayHub({gmActor,openMerchant,shopContext,reviewInventory}) {
  installCampaignOriginPrompt();
  let hub, opening;
  const hubClass=ApplicationV2=>class GameplayHub extends ApplicationV2 {
    static DEFAULT_OPTIONS={id:"circe-gameplay-hub",classes:["circe-hub"],
      window:{title:"Circe Gameplay Hub",resizable:true,minimizable:true},
      position:{width:392,height:"auto"}};

    controls=new Map();
    running=new Set();
    contextRequest;
    closingForPanel;
    localRefresh=0;
    scene;
    root;
    summary;
    intervention;
    feedback;

    async _renderHTML() {
      const root=document.createElement("section");
      root.className="circe-hub-content";
      this.controls.clear();
      this.summary=node(root,"dl",null,{"aria-label":"Campaign status"});
      const tools=node(root,"div",null,{class:"circe-hub-tools","aria-label":"Gameplay controls"});
      const gm=game.user.isActiveGM;
      const actor=()=>getLocalActor(game.user.isActiveGM,canvas.tokens?.controlled ?? [],game.user.character,gmActor);
      const launch=(label,action)=>this.button(tools,label,async()=>{
        await action();
        await this.hideForPanel();
      });
      const tile=(key,label,title,operation)=>{
        const item=launch(label,operation);
        item.title=title;
        this.controls.set(key,item);
      };
      tile("combat","Combat Actions","Actions, initiative, reactions and encounter resolution",()=>openCombatActions());
      if (gm) tile("spells","Spellcasting","Open spellcasting for the selected caster or current encounter",openSelectedSpellcasting);
      tile("inventory","Inventory","Open the native sheet for your selected or assigned character",()=>openInventory(actor()));
      if (gm) tile("merchant","Current Shop","Open the verified merchant from the current conversation or shop",openMerchant);
      if (gm) tile("map","World Map & Travel","Plan or continue a journey on the existing World Map",()=>openMap());
      tile("exploration","Exploration","Open activities, search and discoveries",openExploration);
      if (gm) tile("supplies","Supplies & Survival","Jump to supplies in the World Map",()=>openMap({supplies:true}));
      tile("rest","Rest & Camp","Open watches, recovery and daily preparations",openRest);
      tile("clock","Campaign Clock","Open the calendar and scheduled events",openClock);
      if (gm) tile("origins","New Campaign","Preview a starting origin and optional PF2e character",openCampaignOrigins);
      tile("conditions","Conditions & Effects","View native PF2e conditions and timed effects",()=>showConditions(actor()));
      const reaction=this.button(tools,"Pause for Reaction",toggleReactionPause);
      reaction.title="Change your existing reaction prompt preference";
      this.controls.set("reaction",reaction);
      const memory=node(root,"details",null,{class:"circe-hub-memory"});
      node(memory,"summary","Campaign Memory");
      const memoryTools=node(memory,"div",null,{class:"circe-hub-tools"});
      const result=node(memory,"pre",null,{role:"status"});
      let latestRead=0;
      const memoryRead=async(view,fields)=>{
        const id=++latestRead;
        result.textContent="Reading campaign memory…";
        try {
          const answer=await readMemory(view,fields);
          if (id===latestRead) result.textContent=answer.text ?? "No matching memory.";
        } catch (error) {
          if (id===latestRead) result.textContent=error.message;
        }
      };
      this.button(memoryTools,"Recent Events",()=>memoryRead("recap"));
      this.button(memoryTools,"Known NPCs",()=>memoryRead("people"));
      const form=node(memory,"form",null,{class:"circe-hub-recall"});
      const topic=node(form,"input",null,{type:"search",maxlength:"160",placeholder:"Memory topic","aria-label":"Memory topic"});
      const recall=node(form,"button","Recall",{type:"submit"});
      form.addEventListener("submit",event=>{
        event.preventDefault();
        if (recall.disabled) return;
        if (!topic.value.trim()) {topic.focus();return;}
        recall.disabled=true;
        void memoryRead("recall",{subject:topic.value.trim()}).finally(()=>{recall.disabled=false;});
      });
      memory.append(result);
      const recovery=node(root,"details",null,{class:"circe-hub-recovery"});
      recovery.hidden=!gm;
      node(recovery,"summary","GM Intervention & Recovery");
      this.intervention=node(recovery,"div");
      if (gm) {
        this.button(recovery,"Review Inventory Ledger",()=>reviewInventory(gmActor()));
        this.button(recovery,"Open Campaign Clock",async()=>{openClock();await this.hideForPanel();});
      }
      this.feedback=node(root,"p",null,{role:"status",class:"circe-hub-feedback"});
      this.button(root,"Refresh Status",()=>this.refresh({bridge:true}));
      this.root=root;
      return root;
    }

    hideForPanel() {
      if (!this.closingForPanel && this.rendered)
        this.closingForPanel=this.close({animate:false}).finally(()=>{this.closingForPanel=null;});
      return this.closingForPanel;
    }

    _replaceHTML(result,content) {
      content.replaceChildren(result);
    }

    async refresh({bridge=false}={}) {
      if (!this.root?.isConnected) return;
      const revision=++this.localRefresh;
      const gm=game.user.isActiveGM;
      const worldMap=game.settings.get(MODULE,"publicExploration") ?? {};
      const camp=game.settings.get(MODULE,"publicCamp");
      const combat=viewedEncounter(game);
      const tactics=combatHubStatus(combat);
      let clock,clockRecord,clockFailed=false;
      try {clock=displayTime();} catch { /* The native calendar may be unconfigured. */ }
      if (gm) {
        try {clockRecord=await clockState();} catch {clockFailed=true;}
      }
      if (revision!==this.localRefresh || !this.root?.isConnected || gm!==game.user.isActiveGM) return;
      this.drawOverview({gm,worldMap,sceneName:canvas.scene?.navName ?? canvas.scene?.name,clock,combat,tactics,camp,clockRecord});
      this.drawRecovery(gm,clockRecord,tactics,clockFailed);
      if (!bridge || !gm) return;
      this.contextRequest?.abort();
      const request=new AbortController();
      this.contextRequest=request;
      let actor;
      try {actor=gmActor();} catch { /* Read the scene even if the party lacks a bound character. */ }
      const fields=actor?.isOwner ? shopContext(actor) : {};
      let scene;
      try {
        scene=await readMemory("scene",{gmControl:true,...fields},AbortSignal.any([request.signal,AbortSignal.timeout(6000)]));
      } catch { /* Continue with native and public status if the bridge is offline. */ }
      if (request.signal.aborted || this.contextRequest!==request || !game.user.isActiveGM || !this.root?.isConnected) return;
      this.scene=scene;
      await this.refresh();
    }

    drawOverview(state) {
      const {entries,relevant}=hubOverview({...state,scene:this.scene});
      this.summary.replaceChildren();
      for (const [label,value] of entries) {
        node(this.summary,"dt",label);
        node(this.summary,"dd",value);
      }
      for (const [key,item] of this.controls) item.classList.toggle("circe-relevant",relevant.has(key));
      const reaction=this.controls.get("reaction");
      const enabled=game.user.getFlag(MODULE,"pauseForReaction")===true;
      reaction.textContent="Pause for Reaction · "+(enabled ? "On" : "Off");
      reaction.setAttribute("aria-pressed",String(enabled));
      if (state.tactics.reaction) {
        node(this.summary,"dt","Reaction");
        this.button(node(this.summary,"dd"),"Review Reaction",async()=>{openCombatActions("reaction");await this.hideForPanel();});
      }
    }

    drawRecovery(gm,clockRecord,tactics,clockFailed) {
      const parent=this.intervention;
      parent.replaceChildren();
      parent.parentElement.hidden=!gm;
      if (!gm) return;
      const ticket=clockRecord?.intervention?.current;
      const local=clientInterventions();
      if (ticket || tactics.review || local.length) parent.parentElement.open=true;
      if (ticket) renderIntervention(parent,ticket,(kind,id)=>void this.perform("clock-review",()=>interveneClock(kind,id)),
        {waiting:this.running.has("clock-review")});
      else if (clockRecord?.operation?.status==="issued") node(parent,"p","A campaign time operation is awaiting confirmation.");
      else if (clockRecord?.remaining) node(parent,"p","An interrupted time activity can be continued from the Campaign Clock.");
      if (tactics.review) this.button(parent,"Review Combat Operation",async()=>{openCombatActions("intervention");await this.hideForPanel();});
      for (const {intent,focus} of local) {
        this.button(parent,intent,async()=>{focus();await this.hideForPanel();});
      }
      if (clockFailed) node(parent,"p","The campaign clock journal is unavailable. Open the Campaign Clock to review it.");
      if (!parent.childElementCount) node(parent,"p","No pending clock or combat review.");
    }

    button(parent,label,operation) {
      const item=node(parent,"button",label,{type:"button"});
      item.addEventListener("click",()=>void this.perform(item,operation,item));
      return item;
    }

    async perform(key,operation,item) {
      if (this.running.has(key)) return;
      this.running.add(key);
      if (item) item.disabled=true;
      this.feedback.textContent="";
      try {
        const notice=await operation();
        if (typeof notice==="string") this.feedback.textContent=notice;
      } catch (error) {this.feedback.textContent=error.message;}
      finally {
        if (item) item.disabled=false;
        this.running.delete(key);
        void this.refresh();
      }
    }
  };

  function openHub() {
    opening ??= (async()=>{
      hub ??= new (hubClass(foundry.applications.api.ApplicationV2))();
      await hub.closingForPanel;
      if (!hub.rendered) await hub.render({force:true});
      if (hub.minimized) await hub.maximize();
      hub.bringToFront();
      void hub.refresh({bridge:true});
    })().finally(()=>{opening=null;});
    return opening;
  }
  Hooks.on("getSceneControlButtons",controls=>{
    if (game.system?.id!=="pf2e" || !controls.tokens?.tools) return;
    controls.tokens.tools.circeGameplayHub={name:"circeGameplayHub",title:"Circe Gameplay Hub",icon:"fa-solid fa-compass-drafting",
      order:94,button:true,onChange:()=>void openHub().catch(error=>ui.notifications.error(error.message))};
  });
  for (const event of ["canvasReady","controlToken","updateUser","createCombat","updateCombat","deleteCombat",
    "createCombatant","updateCombatant","deleteCombatant","circe.clock","circe.exploration","circe.hubRecovery"])
    Hooks.on(event,()=>{if (hub?.rendered) void hub.refresh();});
  Hooks.on("circe.hubContext",()=>{if (hub?.rendered) void hub.refresh({bridge:true});});
}
