// SPDX-License-Identifier: AGPL-3.0-only
import { bridgeEndpoint } from "./bridge-endpoint.mjs";
import {advanceClock,changeJourney,clockGM,clockState,displayTime,interveneClock,journeyDuration,positionParty,saveTravelDefaults,
  travelDefaults,worldTick} from "./campaign-clock.mjs";
import {travelState} from "./geographic-journey.mjs";
import {renderIntervention} from "./gm-intervention.mjs";
import {renderSupplies} from "./survival-ui.mjs";

const svgNS="http://www.w3.org/2000/svg";
let panel;
async function geo(action,data={}) {
  if (!clockGM()) throw Error("The World Map is available to the active GM.");
  const response=await fetch(bridgeEndpoint,{method:"POST",
    headers:{"Content-Type":"application/json"},body:JSON.stringify({action:"geography-"+action,
      campaign:game.world.id,gmControl:true,...data}),signal:AbortSignal.timeout(30000)});
  if (!response.ok) throw Error("The geography request failed (HTTP "+response.status+").");
  const result=await response.json();
  if (result.error) throw Error(result.error);
  return result;
}

function el(parent,tag,label,attrs={}) {
  const item=document.createElement(tag);
  for (const [k,v] of Object.entries(attrs)) item.setAttribute(k,v);
  if (label) item.textContent=label;
  parent.append(item);
  return item;
}

function vector(parent,tag,attrs) {
  const item=document.createElementNS(svgNS,tag);
  for (const [k,v] of Object.entries(attrs)) item.setAttribute(k,v);
  parent.append(item);
  return item;
}

function field(parent,name,type="text") {
  return el(el(parent,"label",name+" "),"input",null,{type,"aria-label":name});
}

function select(parent,name,options) {
  const item=el(el(parent,"label",name+" "),"select",null,{"aria-label":name});
  for (const [value,label] of options) item.add(new Option(label,value));
  return item;
}

export function openMap({supplies=false}={}) {
  if (!clockGM()) return;
  if (panel?.holder.isConnected) {
    if (supplies) void panel.showSupplies();
    else panel.holder.querySelector("[type=search]")?.focus({preventScroll:true});
    return;
  }
  const holder=el(document.body,"section",null,{class:"circe-combat-actions circe-world-map","aria-label":"Circe World Map"});
  el(holder,"strong","World Map");
  const close=el(holder,"button","Close");
  close.onclick=()=>holder.remove();
  const status=el(holder,"p",null,{role:"status"});
  const views=el(holder,"div");
  const query=field(views,"Find a place","search");
  const locations=select(views,"Matching locations",[]);
  const layers=select(views,"Layers",[["all","All layers"],["places","Places"],["terrain","Terrain and borders"],["routes","Roads and crossings"]]);
  const svg=vector(holder,"svg",{viewBox:"0 0 720 360",role:"img","aria-label":"Geography map"});
  const details=el(holder,"p");
  const actions=el(holder,"div");
  const progress=el(holder,"div");
  const travel=el(holder,"div");
  let rows=[],selected=null,route=null,state=null,view=[0,0,720,360],pointer=null,moved=false,busy=false,supplySectionOpen=supplies;
  async function run(callback) {
    if (busy) return;
    busy=true;
    status.textContent="";
    try {await callback();}
    catch(error) {status.textContent=error.message;}
    finally {busy=false;}
  }
  const button=(container,label,cb)=>{
    const item=el(container,"button",label);
    item.onclick=()=>void run(cb);
    return item;
  };
  button(views,"Reset map",async()=>{view=[0,0,720,360];draw();});
  const imported=el(holder,"details");
  el(imported,"summary","Import a geographic layer");
  const file=field(imported,"Geographic file","file");
  file.accept=".geojson,.json,.gpkg";
  const layer=field(imported,"GeoPackage layer name");
  const dataset=field(imported,"Dataset ID");
  const revision=field(imported,"Dataset version");
  const source=field(imported,"Source URL","url");
  const profile=select(imported,"Import profile",[["custom","Custom"],["wiki-settlements","PathfinderWiki cities"],
    ["wiki-points","PathfinderWiki points of interest"]]);
  const origin=select(imported,"Provenance",[["imported","Imported"],["generated","Generated"]]);
  button(imported,"Import layer",async()=>{
    const input=file.files?.[0];
    if (!input || input.size>10000000) throw Error("Choose a GeoJSON file up to 10 MB or a GeoPackage up to 7.5 MB.");
    let payload;
    if (input.name.toLowerCase().endsWith(".gpkg")) {
      if (input.size>7_500_000) throw Error("Export a GeoPackage layer under 7.5 MB or use GeoJSON.");
      const bytes=new Uint8Array(await input.arrayBuffer());
      const chunks=[];
      for(let i=0;i<bytes.length;i+=16384) chunks.push(String.fromCharCode(...bytes.subarray(i,i+16384)));
      payload={geopackage:btoa(chunks.join("")),layer:layer.value.trim()};
    } else payload={collection:JSON.parse(await input.text())};
    const result=await geo("import",{dataset:dataset.value,revision:revision.value,url:source.value,
      profile:profile.value,origin:origin.value,...payload});
    status.textContent=`Imported ${result.features} features.`;
    await load();
  });
  const visibility=select(actions,"Visibility",[["known","Known"],["discovered","Discovered"],["hidden","GM only"]]);
  button(actions,"Save visibility",async()=>{
    if (!selected) return;
    await geo("discover",{id:selected.id,visibility:visibility.value});
    await load();
    chosen(rows.find(row=>row.id===selected.id));
  });
  button(actions,"Set party location",async()=>{await positionParty(selected);await refresh();});
  const routeType=select(travel,"Route",[["mapped","Mapped roads and trails"],["wilderness","Wilderness estimate"]]);
  const method=select(travel,"Method",[["walking","Walking"],["mounted","Mounted"]]);
  const pace=select(travel,"Pace",[["normal","Normal"],["half","Half speed"]]);
  const speed=field(travel,"Travel Speed (feet)","number");
  const radius=field(travel,"World radius (km)","number");
  // PF2e's walk speed is useful only when the GM has chosen the slowest traveler.
  speed.placeholder="Slowest traveler or mount";
  radius.placeholder="Verify your setting’s scale";
  const defaults=travelDefaults();
  speed.value=defaults.speed ?? "";
  radius.value=defaults.radius ?? "";
  button(travel,"Save travel defaults",async()=>{
    await saveTravelDefaults(radius.valueAsNumber,speed.valueAsNumber);
    status.textContent="Saved the map scale and party Speed for out-of-combat travel inquiries.";
  });
  const approaches=field(travel,"Allow short estimated road approaches","checkbox");
  async function plan(avoid) {
    if (selected?.geometry.type!=="Point" || !state?.geographicPosition) throw Error("Choose the party’s origin and a destination point.");
    route=await geo("route",{destination:selected.id,from:state.geographicPosition.point,style:routeType.value,
      pace:pace.value,method:method.value,speed:speed.valueAsNumber,radius:radius.valueAsNumber,
      approaches:approaches.checked,avoid});
    await refresh();
    const type=route.style!=="mapped" ? "Estimated" : route.legs.some(leg=>!leg.edge) ?
      "Mapped with estimated approaches" : "Mapped";
    const crossings=route.unverified_crossings ?? [];
    status.textContent=`${type} route · ${route.km.toFixed(1)} km · ${Math.ceil(route.seconds/60)} min. Straight line ${route.direct_km.toFixed(1)} km.`
      + (crossings.length ? ` Confirm crossings at ${crossings.join(", ")}.` : "");
  }
  button(travel,"Plan route",()=>plan());
  button(travel,"Try an alternative",async()=>{
    const edge=route?.legs.find(leg=>leg.edge)?.edge;
    if (!edge || routeType.value!=="mapped") throw Error("Plan a mapped route first.");
    await plan(edge);
  });
  button(travel,"Start or change journey",async()=>{
    if (!route) throw Error("Plan a route first.");
    if ((route.legs.some(leg=>!leg.edge) || route.unverified_crossings?.length) &&
      !await foundry.applications.api.DialogV2.confirm({
      window:{title:"Approve estimated travel"},content:"Confirm that the party can cross the estimated segments and any obstacles.",
      rejectClose:false})) return;
    await changeJourney("start",route);route=null;await refresh();
  });
  const minutes=field(travel,"Confirmed travel minutes","number");
  minutes.value="60";
  button(travel,"Travel",async()=>{
    const j=state?.journey;
    await advanceClock({id:foundry.utils.randomID(),before:worldTick(),kind:"journey",minutes:minutes.valueAsNumber,
      journey:j?.id,progress:j?.spent});
    await refresh();
  });
  button(travel,"Cancel journey",async()=>{await changeJourney("cancel");route=null;await refresh();});

  const pixel=point=>[(point[0]+180)*2,(90-point[1])*2];
  const path=points=>points.map((point,i)=>{
    const wrap=i && Math.abs(point[0]-points[i-1][0])>180;
    return (i && !wrap ? "L" : "M")+pixel(point).join(" ");
  }).join(" ");
  function mark(point,row,party=false) {
    const [cx,cy]=pixel(point);
    const item=vector(svg,"circle",{cx,cy,r:Math.max(.15,view[2]/260) *(party ? 1.8 : 1),
      class:party ? "party" : row?.visibility==="hidden" ? "hidden-location" : "place"});
    if (row) {
      vector(item,"title",{}).textContent=row.name;
      item.addEventListener("click",()=>{if (!moved) chosen(row);});
    }
  }
  function draw() {
    if (!holder.isConnected) return;
    svg.setAttribute("viewBox",view.join(" "));
    svg.replaceChildren();
    for (const row of rows) {
      const {geometry:g,kind}=row;
      const group=["road","trail","crossing"].includes(kind) ? "routes" :
        ["Point","MultiPoint"].includes(g.type) ? "places" : "terrain";
      if (layers.value!=="all" && layers.value!==group) continue;
      if (g.type==="Point") mark(g.coordinates,row);
      else if (g.type==="MultiPoint") g.coordinates.forEach(p=>mark(p,row));
      else {
        const lines=g.type==="LineString" ? [g.coordinates] : g.type==="MultiPolygon" ? g.coordinates.flat() : g.coordinates;
        const item=vector(svg,"path",{d:lines.map(path).join(" "),class:group,fill:"none","vector-effect":"non-scaling-stroke"});
        vector(item,"title",{}).textContent=row.name;
        item.addEventListener("click",()=>{if (!moved) chosen(row);});
      }
    }
    const active=route ?? (state?.journey?.status==="underway" ? state.journey.route : null);
    if (active) vector(svg,"path",{d:path([active.legs[0].from,...active.legs.map(leg=>leg.to)]),
      class:"planned","vector-effect":"non-scaling-stroke",fill:"none"});
    if (state?.geographicPosition) mark(state.geographicPosition.point,null,true);
  }
  function chosen(row) {
    selected=row ?? null;
    route=null;
    if (!row) return;
    locations.value=row.id;
    visibility.value=row.visibility;
    details.replaceChildren();
    el(details,"span",`${row.name} · ${row.kind} · ${row.dataset} / ${row.revision} · ${row.origin} · ${row.visibility}`);
    if (row.parent) {
      const parent=rows.find(item=>item.id===row.parent);
      if (parent) el(details,"span"," · In "+parent.name);
    }
    if (row.geometry.type==="Point") el(details,"span"," · "+row.geometry.coordinates.map(n=>n.toFixed(4)).join(", "));
    if (/^https:\/\//.test(row.reference)) el(details,"a"," Source",{href:row.reference,target:"_blank",rel:"noopener noreferrer"});
    draw();
  }
  async function refresh() {
    if (!holder.isConnected || !clockGM()) return;
    state=await clockState();
    const previous=progress.querySelector("details");
    if (previous) supplySectionOpen=previous.open;
    progress.replaceChildren();
    const j=state.journey,p=travelState(j);
    if (state.geographicPosition) {
      const label=state.geographicPosition.location?.name ?? state.geographicPosition.point.map(n=>n.toFixed(3)).join(", ");
      el(progress,"p","Party position · "+label);
    }
    if (p) {
      let eta="", remaining=p.remaining;
      if (p.remaining && j.status==="underway") {
        try {
          remaining=journeyDuration(state);
          const display=displayTime(worldTick()+remaining);
          eta=" · ETA "+display.date+" "+display.time+" at current pace";
        } catch {remaining=null;}
      }
      const timing=remaining===null ? " · Choose a usable exploration pace" : ` · ${Math.ceil(remaining/60)} min remaining${eta}`;
      el(progress,"p",`${j.route.destination.name} · ${j.route.method} · ${j.status} · ${p.km.toFixed(1)} of ${j.route.km.toFixed(1)} km${timing}`);
    }
    if (state.intervention?.current) renderIntervention(progress,state.intervention.current,
      (kind,id)=>run(async()=>{await interveneClock(kind,id);await refresh();}),{waiting:false});
    renderSupplies(progress,state,(parent,label,operation)=>button(parent,label,async()=>{
      await operation();
      await refresh();
    }),route?.seconds);
    if (supplySectionOpen) progress.querySelector("details").open=true;
    draw();
  }
  async function load(focusSupplies=false) {
    await refresh();
    if (focusSupplies) await showSupplies();
    rows=(await geo("features",{all:true})).features;
    filter();
    draw();
  }
  function filter() {
    const term=query.value.trim().toLowerCase();
    locations.replaceChildren(new Option("Select a location",""));
    for (const row of rows.filter(row=>row.name.toLowerCase().includes(term)).slice(0,100))
      locations.add(new Option(row.name,row.id));
  }
  query.oninput=filter;
  locations.onchange=()=>{
    const row=rows.find(row=>row.id===locations.value);
    chosen(row);
    if (row?.geometry.type==="Point") {
      const [x,y]=pixel(row.geometry.coordinates);
      view=[x-60,y-30,120,60];
      draw();
    }
  };
  layers.onchange=draw;
  svg.addEventListener("wheel",event=>{
    event.preventDefault();
    const box=svg.getBoundingClientRect();
    const x=(event.clientX-box.x)/box.width,y=(event.clientY-box.y)/box.height;
    const width=Math.max(2,Math.min(720,view[2]*(event.deltaY>0 ? 1.25 : .8)));
    const change=view[2]-width;
    view=[view[0]+x*change,view[1]+y*change/2,width,width/2];
    draw();
  },{passive:false});
  svg.onpointerdown=event=>{pointer=[event.clientX,event.clientY];moved=false;};
  svg.onpointermove=event=>{
    if (!pointer || !event.buttons) return;
    const dx=event.clientX-pointer[0],dy=event.clientY-pointer[1];
    if (!moved && Math.abs(dx)+Math.abs(dy)<4) return;
    moved=true;
    const ratio=view[2]/svg.getBoundingClientRect().width;
    view[0]-=dx*ratio;view[1]-=dy*ratio;
    pointer=[event.clientX,event.clientY];draw();
  };
  svg.onpointerup=()=>{pointer=null;};
  async function showSupplies() {
    try {
      supplySectionOpen=true;
      if (!state) await refresh();
      const section=progress.querySelector("details");
      if (section) {
        section.open=true;
        section.querySelector("summary")?.focus();
        section.scrollIntoView({block:"nearest"});
      }
    } catch (error) {status.textContent=error.message;}
  }
  panel={holder,refresh,showSupplies};
  void run(()=>load(supplies));
}

Hooks.on("circe.clock",()=>void panel?.refresh().catch(error=>console.warn("Circe World Map",error)));
Hooks.on("getSceneControlButtons",controls=>{
  if (!controls.tokens?.tools || !clockGM()) return;
  controls.tokens.tools.circeWorldMap={name:"circeWorldMap",title:"Circe World Map",icon:"fa-solid fa-map",
    order:103,button:true,onChange:()=>openMap()};
});
