// SPDX-License-Identifier: AGPL-3.0-only
import { bridgeEndpoint } from "./bridge-endpoint.mjs";
const MODULE="circe-pf2e-gm";
const TEMPLATES={
  random:"Random origin",wanderer:"Wandering adventurer",noble:"Disgraced noble",mercenary:"Mercenary",
  prisoner:"Prisoner",frontier:"Frontier settler",survivor:"Survivor",fugitive:"Fugitive",
  estate:"Inherited estate",adventurer:"Local opportunities",governor:"Newly appointed governor",custom:"Custom opening",
};

async function request(action,data) {
  const response=await fetch(bridgeEndpoint,{
    method:"POST",headers:{"Content-Type":"application/json"},signal:AbortSignal.timeout(7000),
    body:JSON.stringify({action,campaign:game.world.id,gmControl:game.user.isActiveGM,...data}),
  });
  const result=await response.json();
  if (!response.ok || result.error) throw Error(result.error||"The bridge could not complete campaign setup.");
  return result;
}

function node(parent,tag,text="",attrs={}) {
  const result=document.createElement(tag);
  result.textContent=text;
  for (const [key,value] of Object.entries(attrs)) result.setAttribute(key,value);
  parent.append(result);
  return result;
}

function select(parent,label,options) {
  const input=node(node(parent,"label",label+" "),"select","",{"aria-label":label});
  for (const [value,name] of Object.entries(options)) node(input,"option",name,{value});
  return input;
}

function field(parent,label,tag="input",type="text") {
  return node(node(parent,"label",label+" "),tag,"",{"aria-label":label,...(tag==="input"?{type}:{rows:"3"})});
}

const STARTER_PACKS=["pf2e.paizo-pregens","pf2e-iconic-adventurers.IconicAdventurers"];

async function starterActors() {
  const packs=STARTER_PACKS.map(name=>game.packs.get(name)).filter(pack=>pack?.documentName==="Actor");
  if (!packs.length) throw Error("There are no starter character compendiums enabled.");
  const classes=await game.packs.get("pf2e.classes")?.getIndex();
  const names=new Set(Array.from(classes??[]).map(row=>row.name));
  const sources=(await Promise.all(packs.map(pack=>pack.getDocuments()))).flat()
    .filter(actor=>actor.type==="character" && actor.level===1 &&
      names.has(actor.itemTypes.class[0]?.name) && actor.itemTypes.ancestry[0] &&
      (actor.inventory?.contents??[]).some(item=>!item.isCurrency));
  return {names,sources};
}

export function selectStarters(sources) {
  const groups=new Map();
  for (const actor of sources) {
    const name=actor.itemTypes.class[0].name;
    if (!groups.has(name)) groups.set(name,[]);
    groups.get(name).push(actor);
  }
  const gender=actor=>String(actor.system.details?.gender?.value??"").split(/[ /]+/)[0].toLowerCase();
  const counted={men:0,women:0};
  const seen=new Set(), chosen=[];
  const balance=actor=>{
    const value=gender(actor);
    return Math.abs(counted.men+Number(["m","male","he","man"].includes(value))-
      counted.women-Number(["f","female","she","woman"].includes(value)));
  };
  // Lock classes without alternatives first, leaving diverse choices available for the others.
  for (const [,actors] of [...groups].sort(([a,x],[b,y])=>x.length-y.length||a.localeCompare(b))) {
    actors.sort((a,b)=>Number(seen.has(a.itemTypes.ancestry[0].name))-
      Number(seen.has(b.itemTypes.ancestry[0].name)) || balance(a)-balance(b) || a.name.localeCompare(b.name));
    const pick=actors[0];
    const value=gender(pick);
    counted.men+=Number(["m","male","he","man"].includes(value));
    counted.women+=Number(["f","female","she","woman"].includes(value));
    seen.add(pick.itemTypes.ancestry[0].name);
    chosen.push(pick);
  }
  return chosen.sort((a,b)=>a.itemTypes.class[0].name.localeCompare(b.itemTypes.class[0].name));
}

function describeStarter(actor) {
  const details=actor.system.details;
  const biography=details?.biography;
  const html=biography?.appearance||biography?.public||"";
  const prose=new DOMParser().parseFromString(html,"text/html").body.textContent?.trim();
  const gear=(actor.inventory?.contents??[]).filter(item=>!item.isCurrency)
    .map(item=>item.name).slice(0,18);
  return [
    [actor.name,actor.itemTypes.ancestry[0]?.name,actor.itemTypes.class[0]?.name,details.gender?.value]
      .filter(Boolean).join(" · "),
    prose?.slice(0,600)||"This sheet has no public appearance description.",
    "Starting gear includes "+gear.join(", ")+".",
  ].join("\n\n");
}

async function importStarter(source) {
  if (!game.user.isActiveGM || !source || !STARTER_PACKS.includes(source.pack)) throw Error("Select an available PF2e pregen.");
  const already=game.actors.find(actor=>actor.getFlag(MODULE,"originPregen")===source.uuid);
  if (already) {
    await game.settings.set(MODULE,"playerActorId",already.id);
    return already;
  }
  const data=game.actors.fromCompendium(source);
  foundry.utils.setProperty(data,"flags.circe-pf2e-gm.originPregen",source.uuid);
  const actor=await Actor.create(data);
  if (!actor) throw Error("Foundry did not import the selected character.");
  await game.settings.set(MODULE,"playerActorId",actor.id);
  return actor;
}

export function installCampaignOriginPrompt() {
  Hooks.once("init",()=>{
    game.settings.register(MODULE,"offerCampaignOrigin",{
      name:"Offer campaign setup in new worlds",scope:"world",config:true,type:Boolean,default:true,
    });
  });
  Hooks.once("ready",async()=>{
    if (!game.user.isActiveGM || game.system.id!=="pf2e" ||
        !game.settings.get(MODULE,"offerCampaignOrigin")) return;
    const clientKey=MODULE+".originPrompt."+game.world.id;
    try {
      if (sessionStorage.getItem(clientKey)) return;
      const current=await request("origin-status",{});
      if (current.active || current.opening) return;
      openCampaignOrigins();
      sessionStorage.setItem(clientKey,"shown");
    } catch (error) {
      // The manual hub entry stays available if the bridge starts later.
      console.debug("Circe could not check for a new campaign",error);
    }
  });
}

export function openCampaignOrigins() {
  if (!game.user.isActiveGM) throw Error("The active GM sets up the campaign.");
  const existing=document.querySelector("#circe-origins");
  if (existing) {existing.querySelector("button")?.focus();return;}
  const panel=node(document.body,"section","",{id:"circe-origins",class:"circe-combat-actions","aria-label":"Circe New Campaign"});
  node(panel,"strong","New Campaign");
  node(panel,"button","Close",{type:"button"}).onclick=()=>panel.remove();
  node(panel,"p","Each preset comes with a starting location. Choose Custom opening to pick your own.");
  const origin=select(panel,"Origin",TEMPLATES);
  const customFields=node(panel,"div");
  customFields.hidden=true;
  const region=field(customFields,"Region (optional)");
  const settlement=field(customFields,"Starting settlement");
  const custom=field(customFields,"Custom opening","textarea");
  const date=field(panel,"Preferred starting date");
  const tone=select(panel,"Tone",{light:"Light",balanced:"Balanced",grim:"Grim"});
  tone.value="balanced";
  const difficulty=select(panel,"Difficulty",{forgiving:"Forgiving",standard:"Standard",challenging:"Challenging"});
  difficulty.value="standard";
  const hooks=field(panel,"Suggest a private story hook","input","checkbox");
  const controls=node(panel,"div");
  const previewButton=node(controls,"button","Preview or regenerate",{type:"button"});
  const approval=node(controls,"button","Approve opening",{type:"button",disabled:""});
  const draft=node(panel,"pre");
  const status=node(panel,"p","",{role:"status"});
  const character=node(panel,"details");
  character.hidden=true;
  node(character,"summary","Choose an optional pregenerated character");
  node(character,"p","These are level 1 sheets from the starter compendiums enabled in this world.");
  const roster=node(node(character,"label","Character "),"select");
  const characterPreview=node(character,"pre");
  const create=node(character,"button","Import and bind this character",{type:"button",disabled:""});
  let saved=null,busy=false,finished=false,sources;
  const inputs=[origin,region,settlement,date,tone,difficulty,custom,hooks];
  const setBusy=value=>{
    busy=value;
    previewButton.disabled=value||finished;
    for (const input of inputs) input.disabled=value||finished;
    approval.disabled=value||!saved;
    create.disabled=value||!sources?.length;
  };
  const run=async work=>{
    if (busy) return;
    setBusy(true);
    status.textContent="";
    try{await work();}catch(error){status.textContent=error.message;}finally{setBusy(false);}
  };
  for (const item of inputs) item.addEventListener("input",()=>{
    saved=null;
    approval.disabled=true;
    draft.textContent="";
  });
  origin.addEventListener("change",()=>{customFields.hidden=origin.value!=="custom";});
  previewButton.onclick=()=>run(async()=>{
    saved=null;
    const data={template:origin.value,starting_date:date.value,tone:tone.value,difficulty:difficulty.value,hooks:hooks.checked};
    if (origin.value==="custom") Object.assign(data,{region:region.value,settlement:settlement.value,opening:custom.value});
    const result=await request("origin-preview",data);
    draft.textContent=[result.title,result.opening,result.hook&&"GM hook: "+result.hook,
      result.contact&&"GM motive: "+result.contact.name+" "+result.contact.motivation+"."].filter(Boolean).join("\n\n");
    saved={...data,seed:result.seed,fingerprint:result.fingerprint};
  });
  async function showCharacterChoice(result, startingDate) {
    finished=true;
    draft.textContent=result.opening;
    status.textContent="Opening saved. Choose a character or keep using your existing sheet."+
      (startingDate ? " Set "+startingDate+" in Campaign Clock when ready." : "");
    saved=null;
    character.hidden=false;
    const starters=await starterActors();
    sources=selectStarters(starters.sources);
    roster.replaceChildren();
    node(character,"p",new Set(sources.map(actor=>actor.itemTypes.class[0].name)).size+
      " of "+starters.names.size+" installed classes have compatible level 1 sheets in this pack.");
    for (const actor of sources) node(roster,"option",actor.itemTypes.class[0].name+" · "+actor.name,{value:actor.uuid});
    const provided=new Set(sources.map(actor=>actor.itemTypes.class[0].name));
    const missing=[...starters.names].filter(name=>!provided.has(name)).sort();
    if (missing.length) node(character,"p","No complete starter sheet for "+missing.join(", ")+".");
    roster.onchange=()=>{
      const selected=sources.find(actor=>actor.uuid===roster.value);
      characterPreview.textContent=selected?describeStarter(selected):"No complete pregen is available.";
    };
    roster.onchange();
  }
  approval.onclick=()=>run(async()=>{
    if (!saved) return;
    const result=await request("origin-approve",saved);
    await showCharacterChoice(result,saved.starting_date);
  });
  void run(async()=>{
    const result=await request("origin-status",{});
    if (result.opening) await showCharacterChoice(result,result.starting_date);
    else if (result.active) {
      finished=true;
      status.textContent="This campaign already has a scene or exchanges. Its history and characters are unchanged.";
    }
  });
  create.onclick=()=>run(async()=>{
    const source=sources?.find(actor=>actor.uuid===roster.value);
    const actor=await importStarter(source);
    status.textContent=actor.name+" is bound to this campaign.";
    actor.sheet?.render(true);
  });
}
