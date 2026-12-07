// SPDX-License-Identifier: AGPL-3.0-only
// Callers own their mechanical receipts. This controller records a hand-off
// and keeps an uncertain operation from automatically being dispatched again.
export const interventionKinds = Object.freeze({
  unsupported:"Unsupported mechanic",
  ambiguous:"Rule or action needs a decision",
  temporary:"Temporary execution problem",
  unverified:"Native result needs review",
});

export function changeIntervention(state, action) {
  const prior = state ?? {current:null,attempts:{},skipped:[]};
  const {current} = prior;
  if (action.kind === "intervention-open") {
    if (current || !interventionKinds[action.category] || !action.key || !action.intent || !action.reason) return prior;
    return {...prior, current:{id:action.id,key:action.key,category:action.category,intent:action.intent,
      reason:action.reason,status:"waiting"}, attempts:{...prior.attempts,[action.key]:(prior.attempts[action.key] ?? 0)+1}};
  }
  if (!current || action.ticket !== current.id) return prior;
  if (action.kind === "intervention-take-over") return {...prior,current:{...current,status:"manual"}};
  if (!["intervention-resume","intervention-skip"].includes(action.kind) || action.pending) return prior;
  const discard = action.kind === "intervention-skip" || current.category !== "temporary" ||
    prior.attempts[current.key] > 1 || action.alreadyIssued;
  return {...prior,current:null,skipped:discard ? [...new Set([...prior.skipped,current.key])] : prior.skipped};
}

export function renderIntervention(parent, ticket, onDecision, {waiting=false,resumeBlocked=false}={}) {
  const block = document.createElement("section");
  block.className = "circe-gm-intervention";
  const heading = document.createElement("strong");
  heading.textContent = ticket.status === "manual" ? "GM has control" : "GM intervention required";
  const intent = document.createElement("p");
  intent.textContent = ticket.intent;
  const reason = document.createElement("p");
  reason.textContent = interventionKinds[ticket.category] + " · " + ticket.reason;
  block.append(heading,intent,reason);
  for (const [label,kind] of [["Take Over","take-over"],["Resume","resume"],["Skip","skip"]]) {
    const button=document.createElement("button");
    button.type="button";
    button.textContent=label;
    button.disabled=kind==="take-over" ? ticket.status==="manual" : waiting || (kind==="resume" && resumeBlocked);
    button.onclick=()=>onDecision("intervention-"+kind,ticket.id);
    block.append(button);
  }
  parent.append(block);
  return block;
}

const clientTickets=new Map();

export function clientInterventions() {
  if (!game.user?.isActiveGM) return [];
  return [...clientTickets.values()].map(({intent,holder})=>({intent,focus:()=>holder.focus()}));
}

export function requestGMIntervention({key,category,intent,reason}) {
  if (clientTickets.has(key)) return clientTickets.get(key).result;
  const holder=document.createElement("section");
  holder.className="circe-combat-actions";
  holder.tabIndex=-1;
  holder.setAttribute("aria-label","Circe GM intervention");
  document.body.append(holder);
  const id=foundry.utils.randomID();
  let state=changeIntervention(null,{kind:"intervention-open",id,key,category,intent,reason});
  const result=new Promise(resolve=>{
    function draw() {
      holder.replaceChildren();
      renderIntervention(holder,state.current,(kind,ticket)=>{
        state=changeIntervention(state,{kind,ticket,alreadyIssued:true});
        if (state.current) return draw();
        holder.remove();
        resolve(kind);
      });
    }
    draw();
  }).finally(()=>{
    clientTickets.delete(key);
    Hooks.callAll("circe.hubRecovery");
  });
  clientTickets.set(key,{intent,holder,result});
  Hooks.callAll("circe.hubRecovery");
  return result;
}
