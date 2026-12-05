// SPDX-License-Identifier: AGPL-3.0-only
import { viewedEncounter } from "./combat.mjs";
import { canLootParticipant, cannotFight, combatantHealth, encounterParticipants, encounterXP, escrowXP,
  outcomeIssue, outcomes, resolutionFlag, resolutionState } from "./encounter-resolution.mjs";
import { changeIntervention, renderIntervention, requestGMIntervention } from "./gm-intervention.mjs";

const scope = "circe-pf2e-gm";
const endpoint = "http://127.0.0.1:38765/tester";
const isGM = () => game.user?.isActiveGM === true;
let panel, busy = false, dockNotice = "", archive = [], archiveScene = "";
let nativeLoot, readActions, mechanicsBusy;
const getScene = combat => combat.scene ?? canvas.scene;
const encounterId = combat => combat.id + "-" + (combat._stats?.createdTime ?? 0);
const write = (combat,state) => combat.setFlag(scope,resolutionFlag,JSON.stringify(state));

export function bindEncounterResolution({loot, ledger, moving}) {
  if (loot) nativeLoot = loot;
  if (ledger) readActions = ledger;
  if (moving) mechanicsBusy = moving;
}

async function bridge(action, data={}) {
  if (!isGM()) throw Error("Use the active GM session to manage encounter records.");
  const answer = await fetch(endpoint,{method:"POST",headers:{"Content-Type":"application/json"},
    signal:AbortSignal.timeout(7000),body:JSON.stringify({action,gmControl:true,campaign:game.world.id,...data})});
  if (!answer.ok) throw Error("The campaign bridge could not save or load encounter information.");
  const result = await answer.json();
  if (result.error) throw Error(result.error);
  return result;
}

function el(parent,tag,text) {
  const child = document.createElement(tag);
  if (text) child.textContent = text;
  parent.append(child);
  return child;
}

function button(parent,label,fn,enabled=true) {
  const control = el(parent,"button",label);
  control.type = "button";
  control.disabled = !enabled || busy;
  control.onclick = () => {
    if (busy) return;
    busy = true;
    for (const control of panel.querySelectorAll("button")) control.disabled=true;
    dockNotice = "";
    // Keep the active form mounted until the handler has read it.
    void Promise.resolve().then(fn).catch(error => {
      dockNotice = error.message;
      console.warn("Circe encounter resolution",error);
    }).finally(() => {busy=false; render();});
  };
  return control;
}

function menu(parent,label,choices) {
  const select = el(parent,"select");
  select.setAttribute("aria-label",label);
  for (const [value,name] of choices) el(select,"option",name).value = value;
  return select;
}

function input(parent,label,type="text") {
  const field = el(parent,"input");
  field.type = type;
  field.setAttribute("aria-label",label);
  if (type !== "checkbox") field.placeholder = label;
  return field;
}

function requireCurrent(combat) {
  if (!isGM() || combat !== viewedEncounter(game) || !combat?.started) throw Error("Open the current encounter with the active GM.");
}

function resolutionLocked(combat) {
  const journal = readActions?.(combat);
  return mechanicsBusy?.() || journal?.operation?.status === "pending" || journal?.reactionWindow?.status === "resolving" ||
    Object.values(journal?.entries ?? {}).some(entry => entry.movement);
}

function pendingJournal(combat) {
  return game.journal.find(entry=>entry.getFlag(scope,"encounterPending")?.combat === encounterId(combat));
}

async function commitFinal(combat, pending) {
  const journal = pendingJournal(combat);
  const state = resolutionState(combat);
  const already = await bridge("encounter-history",{scene:pending.scene,id:pending.id});
  let record = already.record;
  if (!record) {
    const current = encounterParticipants(combat,state,readActions?.(combat));
    const issue = outcomeIssue(pending.kind,current,pending.terms);
    if (issue) throw Error(issue);
    const original = new Map(pending.participants.map(participant=>[participant.id,participant]));
    if (current.length !== original.size || current.some(p=>original.get(p.id)?.actor!==p.actor ||
        original.get(p.id)?.level!==p.level || original.get(p.id)?.side!==p.side)) {
      throw Error("The participant roster changed. Review the encounter before recording a conclusion.");
    }
    const refreshed = {...pending,participants:current.map(p=>({...p,overcome:original.get(p.id).overcome}))};
    ({record}=await bridge("encounter-resolve",{record:refreshed}));
  }
  if (game.combats.get(combat.id) === combat) {
    await write(combat,{...state,final:true,pending:false,intervention:null,announced:true});
    if (!state.announced && record.kind !== "interrupted") {
      const summary=record.kind === "victory" ? "The opposition is overcome. The fight ends." :
        record.kind === "defeat" ? "The party can no longer continue this fight." :
        record.kind === "surrender" ? "The surrender is accepted. The fighting stops." :
        record.kind === "ceasefire" ? "The agreed ceasefire brings the fighting to a halt." :
        record.kind === "capture" ? "The fight ends with captives." :
        record.kind.endsWith("retreat") ? "The pursuit ends after the confirmed escape." : "The fight is called off.";
      const paragraph=document.createElement("p");
      paragraph.textContent=summary;
      await ChatMessage.create({content:paragraph.outerHTML}).catch(error=>console.warn("Could not display the encounter ending",error));
    }
    await combat.delete({circeResolution:true});
  }
  if (journal) await journal.delete();
  archiveScene = record.scene;
  archive = [record,...archive.filter(row => row.id !== record.id)].slice(0,8);
  dockNotice = outcomes[record.kind] + " recorded. Return to roleplay when ready.";
}

async function finish(combat, kind, terms, publicTerms, award) {
  requireCurrent(combat);
  const state = resolutionState(combat);
  if (state.pending || state.final || pendingJournal(combat) || state.offer)
    throw Error("Finish reviewing the pending encounter decision or surrender offer first.");
  if (resolutionLocked(combat)) throw Error("Wait for the current roll, reaction or movement to finish.");
  const participants = encounterParticipants(combat,state,readActions?.(combat));
  const issue = outcomeIssue(kind,participants,terms);
  if (issue) throw Error(issue);
  const scene = getScene(combat);
  if (!scene?.id) throw Error("Foundry has no scene to attach to this outcome.");
  // For negotiated or interrupted fights the GM decides whether the objective was
  // achieved. Only the participating opposition contributes encounter XP.
  for (const participant of participants) {
    participant.overcome = participant.side === "opposition" && (award ||
      ["escaped","captured","surrendered"].includes(participant.disposition) ||
      !["active","unknown"].includes(participant.state));
  }
  const advancement = game.settings.get(scope,"encounterAdvancement");
  const xp = encounterXP(participants,kind,game.pf2e,award && advancement === "xp");
  if (xp === null) throw Error("Foundry could not calculate an award from these participants. Use manual advancement to record the outcome.");
  const pending = {id:encounterId(combat),scene:scene.id,place:scene.name,kind,participants,xp,terms,publicTerms};
  await CONFIG.JournalEntry.documentClass.create({
    name:"Circe · Pending encounter",ownership:{default:0},flags:{[scope]:{
      encounterPending:{combat:encounterId(combat),record:pending},
    }},
  });
  await write(combat,{...state,pending:true});
  await recoverFinal(combat);
}

async function recoverFinal(combat) {
  try {
    const pending = pendingJournal(combat)?.getFlag(scope,"encounterPending")?.record;
    if (!pending) throw Error("The GM-only encounter receipt is missing.");
    await commitFinal(combat,pending);
  } catch (error) {
    console.warn("Circe could not finalize combat",error);
    const state = resolutionState(combat);
    if (!game.combats.has(combat.id)) return;
    const intervention = changeIntervention(state.intervention,{kind:"intervention-open",id:foundry.utils.randomID(),
      key:"finish",category:"temporary",intent:"Record the encounter and close its native tracker",
      reason:"Check the campaign bridge and the participant states. Resume checks Foundry again before recording the conclusion or closing the tracker."});
    await write(combat,{...state,intervention});
  }
}

async function decideIntervention(combat,kind,ticket) {
  requireCurrent(combat);
  if (busy) return;
  busy = true;
  try {
    const state = resolutionState(combat);
    if (state.intervention?.current?.id !== ticket) return;
    const intervention = changeIntervention(state.intervention,{kind,ticket});
    if (kind === "intervention-skip") {
      // The bridge may already have committed the outcome. Keep the durable
      // receipt so skipping never silently reopens mechanical combat.
      await write(combat,{...state,intervention});
      dockNotice = "The saved conclusion remains paused. Resume it after reviewing the tracker and bridge.";
    } else {
      await write(combat,{...state,intervention});
      if (kind === "intervention-resume" && (state.pending || state.final)) await recoverFinal(combat);
    }
  } finally {busy=false; render();}
}

function owner(member,user) {
  return member?.actor?.type === "character" && member.actor.alliance === "party" &&
    member.actor.testUserPermission(user,"OWNER");
}

async function answerOffer(combat,offerId,character,response,user) {
  requireCurrent(combat);
  const state = resolutionState(combat);
  const offer = state.offer;
  if (offer?.id !== offerId || !["accept","reject"].includes(response) ||
      !owner(combat.combatants.get(character),user)) return;
  const dispositions = {...state.dispositions};
  if (response === "accept") {
    for (const id of offer.members) {
      if (combat.combatants.get(id)?.actor?.alliance === "opposition") dispositions[id] = "surrendered";
    }
  }
  await write(combat,{...state,dispositions,offer:null,
    rejected:response === "reject" ? [...new Set([...(state.rejected ?? []),...offer.members])] : state.rejected,
    accepted:response === "accept" ? [...(state.accepted ?? []),offer.terms].slice(-6) : state.accepted});
  dockNotice = response === "accept" ? "The player accepted the surrender." : "The player rejected the offer.";
}

export async function offerSurrender(combat, members, terms) {
  requireCurrent(combat);
  const state = resolutionState(combat);
  if (state.offer || state.pending || state.final || !members.length) return;
  if (members.some(id => {const member=combat.combatants.get(id); return member?.actor?.alliance !== "opposition" ||
      member.hidden || member.token?.hidden || cannotFight(member,state);})) throw Error("Choose visible opponents still able to surrender.");
  await write(combat,{...state,offer:{id:foundry.utils.randomID(),members,terms:terms.trim().slice(0,350)}});
  showResolution();
}

export async function markWithdrawing(combat,id) {
  const state = resolutionState(combat);
  if (!state.dispositions?.[id]) await write(combat,{...state,dispositions:{...state.dispositions,[id]:"retreating"}});
}

function showOffer(combat,state) {
  if (!state.offer) return;
  const offer = state.offer;
  const row = el(panel,"section");
  const members = offer.members.map(id => combat.combatants.get(id)?.name).filter(Boolean);
  el(row,"p",members.join(", ") + " offer to surrender." + (offer.terms ? " " + offer.terms : ""));
  const owned = Array.from(combat.combatants).filter(member => owner(member,game.user));
  if (owned.length && (!isGM() || !Array.from(game.users).some(user => !user.isGM && user.active &&
      Array.from(combat.combatants).some(member=>owner(member,user))))) {
    const picked = menu(row,"Character answering the surrender",owned.map(member=>[member.id,member.name]));
    for (const response of ["accept","reject"]) {
      button(row,response === "accept" ? "Accept surrender" : "Reject surrender",async () => {
        if (isGM()) {
          await answerOffer(combat,offer.id,picked.value,response,game.user);
        } else {
          await game.user.setFlag(scope,"encounterAnswer",{combat:combat.id,offer:offer.id,
            character:picked.value,response,nonce:foundry.utils.randomID()});
        }
      });
    }
  }
  if (isGM()) button(row,"Withdraw offer",async () => {
    requireCurrent(combat);
    const current = resolutionState(combat);
    if (current.offer?.id === offer.id) await write(combat,{...current,offer:null});
  });
}

function updateDispositions(combat,state) {
  const members = Array.from(combat.combatants).filter(member=>member.actor);
  const group = el(panel,"details");
  el(group,"summary","Participants and dispositions");
  const selected = members.map(member => {
    const label = el(group,"label");
    const box = input(label,"Select "+member.name,"checkbox");
    const health = combatantHealth(member);
    el(label,"span",member.name + " · " + (state.dispositions?.[member.id] ?? health.state));
    el(group,"br");
    return [member.id,box];
  });
  const marked = () => selected.filter(([,box])=>box.checked).map(([id])=>id);
  const choice = menu(group,"Confirmed disposition",[
    ["","Still in encounter"],["retreating","Withdrawing"],["escaped","Escape confirmed"],["captured","Capture confirmed"],
  ]);
  button(group,"Record disposition",async ()=>{
    requireCurrent(combat);
    const fresh=resolutionState(combat), ids=marked();
    if (fresh.pending || fresh.final || fresh.offer || resolutionLocked(combat) || !ids.length)
      throw Error("Select participants and finish the pending operation first.");
    const dispositions={...fresh.dispositions};
    for (const id of ids) dispositions[id]=choice.value;
    await write(combat,{...fresh,dispositions});
  },!state.offer);
  const offerTerms = input(group,"Surrender offer");
  offerTerms.maxLength = 350;
  button(group,"Offer surrender",()=>offerSurrender(combat,marked(),offerTerms.value),!state.offer);
}

async function loadArchive() {
  const scene = canvas.scene?.id;
  if (!scene) throw Error("Open the encounter scene to load its rewards.");
  const {records} = await bridge("encounter-history",{scene});
  if (canvas.scene?.id === scene) {archiveScene=scene; archive=records;}
}

async function applyAward(record) {
  if (!isGM() || viewedEncounter(game)?.started) throw Error("Finish the native encounter before awarding XP.");
  const actors = [...new Set(record.participants.filter(p=>p.pc).map(p=>p.actor))];
  for (const uuid of actors) {
    const actor = await fromUuid(uuid);
    const update = escrowXP(actor,record.id,record.xp);
    if (update) await actor.update(update);
    if (actor.getFlag(scope,"encounterXP")?.[record.id] !== record.xp) throw Error("Foundry did not verify the XP receipt.");
    await bridge("encounter-reward",{encounter:record.id,reward:"xp-"+actor.id,actor:uuid,kind:"xp"});
  }
  dockNotice = record.xp + " XP per participant verified in Foundry.";
}

function authorizedLoot(record,participant,document,agreement) {
  return isGM() && !viewedEncounter(game)?.started && canvas.scene?.id === record.scene && document?.parent?.id === record.scene &&
    canLootParticipant(participant,{actor:document.actor,isDefeated:participant.state === "defeated"},agreement);
}

function showLoot(holder,record) {
  for (const member of record.participants) {
    if (!member.token || member.hidden || member.side !== "opposition") continue;
    const token = canvas.scene.tokens.find(doc=>doc.uuid===member.token);
    if (!token?.actor || token.actor.uuid !== member.actor) continue;
    const body = el(holder,"details");
    el(body,"summary","Inspect possessions · "+member.name);
    const agreement = input(body,"GM permits searching a surrendered or captured creature","checkbox");
    const label = el(body,"span"," GM permits searching a surrendered or captured creature");
    if (!["surrendered","captured"].includes(member.disposition)) {agreement.hidden=true; label.hidden=true;}
    const possessions = token.actor.items.filter(item=>item.isOfType("physical") && !item.isCurrency && item.quantity>0);
    if (!possessions.length) el(body,"p","No transferable item stacks listed.");
    for (const item of possessions) {
      const row = el(body,"div");
      el(row,"span",item.name+" × "+item.quantity+" ");
      const qty = input(row,"Quantity of "+item.name,"number");
      qty.min=1; qty.max=item.quantity; qty.value=1;
      button(row,"Transfer "+item.name,async ()=>{
        if (!nativeLoot || !authorizedLoot(record,member,token,agreement.checked)) throw Error("Review whether the party can access those possessions.");
        const receipt = await nativeLoot(token.actor,item.id,qty.value,recipient => authorizedLoot(record,member,token,agreement.checked) &&
          record.participants.some(p=>p.pc && p.actor === recipient?.uuid));
        if (receipt) await bridge("encounter-reward",{encounter:record.id,reward:receipt,kind:"loot"});
      });
    }
  }
}

function showArchive() {
  button(panel,"Load encounter rewards",loadArchive);
  if (archiveScene !== canvas.scene?.id) return;
  for (const record of archive) {
    const row=el(panel,"details");
    el(row,"summary",outcomes[record.kind] + " · " + record.place);
    if (record.terms) el(row,"p",record.terms);
    if (record.xp>0) button(row,"Award "+record.xp+" XP per participant",async ()=>{
      try {await applyAward(record);}
      catch(error) {
        console.warn("Encounter reward needs review",error);
        const decision = await requestGMIntervention({key:"xp-"+record.id,category:"unverified",
          intent:"Reconcile encounter XP",reason:"Check the participant sheets and campaign bridge. Verified Foundry XP receipts are kept and will not award twice."});
        if (decision === "intervention-resume") await applyAward(record);
      }
    });
    showLoot(row,record);
  }
}

function render() {
  if (!panel) return;
  panel.replaceChildren();
  el(panel,"strong","Circe Encounter Resolution");
  button(panel,"Close",()=>{panel.remove(); panel=null;});
  if (dockNotice) el(panel,"p",dockNotice);
  const combat = viewedEncounter(game);
  if (!combat?.started) {
    if (isGM() && canvas.scene) showArchive();
    else el(panel,"p","No active encounter to resolve.");
    return;
  }
  const state = resolutionState(combat);
  showOffer(combat,state);
  if (!isGM()) return;
  if (state.intervention?.current) {
    renderIntervention(panel,state.intervention.current,(kind,id)=>void decideIntervention(combat,kind,id).catch(console.warn));
    return;
  }
  if (state.pending || state.final || pendingJournal(combat)) {
    button(panel,"Resume recorded conclusion",()=>recoverFinal(combat));
    return;
  }
  updateDispositions(combat,state);
  const outcome = menu(panel,"Encounter outcome",Object.entries(outcomes));
  const terms = input(panel,"Agreed terms or consequences");
  terms.maxLength=700;
  terms.value=(state.accepted ?? []).join(" ").slice(0,700);
  const witnessed = input(el(panel,"label"),"Share terms with the campaign","checkbox");
  witnessed.parentNode.append(" Share terms with the campaign");
  const award = input(el(panel,"label"),"Party overcame this encounter","checkbox");
  award.parentNode.append(" Party overcame this encounter");
  if (game.settings.get(scope,"encounterAdvancement") !== "xp") award.parentNode.hidden=true;
  button(panel,"Conclude encounter",()=>finish(combat,outcome.value,terms.value,witnessed.checked,award.checked),!state.offer);
}

export function showResolution() {
  if (!panel) {
    panel = el(document.body,"section");
    panel.className = "circe-combat-actions circe-encounter-resolution";
    panel.setAttribute("aria-label","Circe Encounter Resolution");
  }
  render();
}

Hooks.once("init",()=>{
  game.settings.register(scope,"encounterAdvancement",{name:"Encounter advancement",hint:"Use verified PF2e XP awards, track advancement manually, or use milestones.",
    scope:"world",config:true,type:String,choices:{manual:"Manual",xp:"PF2e XP",milestone:"Milestones"},default:"manual"});
});
for (const hook of ["updateCombat","deleteCombat","canvasReady"]) Hooks.on(hook,render);
Hooks.on("updateCombat",combat=>{
  const offer=resolutionState(combat).offer;
  if (!isGM() && offer && combat===viewedEncounter(game) &&
      Array.from(combat.combatants).some(member=>owner(member,game.user))) showResolution();
});
Hooks.on("updateUser",(user,changes,options,userId)=>{
  if (!isGM() || user.id!==userId || !changes.flags?.[scope]?.encounterAnswer) return;
  const payload = user.getFlag(scope,"encounterAnswer"), combat = viewedEncounter(game);
  if (payload?.combat === combat?.id) void answerOffer(combat,payload.offer,payload.character,payload.response,user).catch(console.warn);
});
Hooks.on("preDeleteCombat",(combat,options,userId)=>{
  if (isGM() && userId===game.user.id && !options?.circeResolution && pendingJournal(combat)) {
    showResolution();
    ui.notifications.warn("Finish the pending encounter conclusion in the Circe panel.");
    return false;
  }
});
Hooks.on("deleteCombat",(combat,options,userId)=>{
  if (!isGM() || userId!==game.user.id || !combat.started || options.circeResolution || resolutionState(combat).final) return;
  const scene=getScene(combat);
  if (!scene?.id || !combat.combatants.size) return;
  const record={id:encounterId(combat),scene:scene.id,place:scene.name,kind:"interrupted",xp:0,terms:"",publicTerms:false,
    participants:encounterParticipants(combat,resolutionState(combat),readActions?.(combat))};
  void bridge("encounter-resolve",{record}).catch(error=>{
    console.warn("Circe could not archive native tracker closure",error);
    ui.notifications.warn("The tracker closed before Circe could save its encounter outcome.");
  });
});
