// SPDX-License-Identifier: AGPL-3.0-only
import {formatCurrency, parseCurrency} from "./currency.mjs";

const TRANSFERS = new Set(["buy", "sell", "loot", "gift", "drop"]);
const OPERATIONS = new Set([...TRANSFERS, "equip", "unequip", "switch", "use", "ammo", "receipt", "inventory-resolve"]);

export function parseInventoryCommand(text, {explicitOnly=false}={}) {
    const explicit = /^\(\s*([\w-]+)(?:\s+((?:[^()]|\([^()]*\))*?))?\s*\)$/i.exec(text);
    if (explicit && OPERATIONS.has(explicit[1].toLowerCase())) {
        return {kind:explicit[1].toLowerCase(), fields:(explicit[2] ?? "").split("|").map(value => value.trim())};
    }
    if (explicitOnly) return null;
    const transfer = /^I (buy|sell|loot|gift|drop)\s+(?:(\d+)\s+)?([^.!?,]+?)\s+(from|to|into)\s+([^.!?,]+)[.!]?$/i.exec(text);
    if (transfer) {
        const [, verb, quantity, item, link, recipient] = transfer;
        const kind = verb.toLowerCase();
        if ({buy:"from",sell:"to",loot:"from",gift:"to",drop:"into"}[kind] === link.toLowerCase()) {
            return {kind, fields:[item.trim(), recipient.trim(), quantity ?? "1"]};
        }
    }
    const equipment = /^I (equip|unequip)\s+([^.!?,]+)[.!]?$/i.exec(text);
    return equipment ? {kind:equipment[1].toLowerCase(), fields:[equipment[2].trim()]} : null;
}

function unique(documents, label, describe) {
    const normalized = label.toLowerCase();
    const exact = key => documents.filter(doc => [doc.name, doc.id, doc.slug].some(value => value?.toLowerCase() === key));
    const matches = exact(normalized);
    if (!matches.length && /^(?:a|an|the) /.test(normalized)) return unique(documents, normalized.replace(/^(?:a|an|the) /, ""), describe);
    if (matches.length !== 1) {
        throw new Error(matches.length ? `More than one ${describe} matches ${label}. Use its Foundry ID.` :
            `No ${describe} matches ${label}.`);
    }
    return matches[0];
}

function ownedItem(actor, label) {
    return unique(actor.items.contents.filter(item => item.isOfType("physical") && !item.isCurrency), label, `item in ${actor.name}'s inventory`);
}

function itemWords(name) {
    return (name.toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? []).filter(word => !["a", "an", "the", "my", "of"].includes(word)).sort();
}

function ownedConsumable(actor, label) {
    const items = actor.items.contents.filter(item => item.isOfType("consumable") && item.category !== "ammo");
    const wanted = itemWords(label);
    const exact = items.filter(item => item.id === label);
    if (exact.length === 1) return exact[0];
    let matches = items.filter(item => itemWords(item.name).join(" ") === wanted.join(" "));
    if (!matches.length && wanted.length) {
        matches = items.filter(item => wanted.every(word => itemWords(item.name).includes(word)));
    }
    if (matches.length === 1) return matches[0];
    // Same named stacks can coexist when a single unit has been drawn.
    const ready = matches.filter(item => item.isEquipped && !item.isStowed && item.quantity > 0 && item.system.uses?.value > 0);
    if (ready.length === 1 && matches.every(item => item.name === ready[0].name)) return ready[0];
    if (matches.length) throw new Error(`More than one consumable matches ${label}. Name its grade or use the Foundry item ID.`);
    throw new Error(`${actor.name} has no owned consumable matching ${label}.`);
}

export function remainingUses(item) {
    const uses = item?.system.uses;
    if (!uses || item.quantity < 1) return 0;
    return (item.quantity - 1) * uses.max + uses.value;
}

function copper(actor) {
    const value = actor.inventory?.coins?.copperValue;
    if (!Number.isSafeInteger(value) || value < 0) throw new Error(`Could not verify ${actor.name}'s PF2e coins.`);
    return value;
}

function checkBulk(actor, item, count) {
    if (!actor.isOfType("character")) return;
    const bulk = actor.inventory.bulk;
    const incoming = item.clone({"system.quantity":count, "system.containerId":null,
        "system.equipped.carryType":"worn", "system.equipped.inSlot":false}, {parent:actor});
    const current = actor.inventory.filter(entry => !entry.isInContainer);
    const projected = bulk.constructor.computeTotalBulk([...current, incoming], actor);
    if (projected.normal > bulk.max) throw new Error(`${actor.name} would exceed maximum Bulk.`);
}

function prepareConsumable(actor, item) {
    const usage = item.system.usage?.type;
    const container = item.container;
    if ((item.isStowed && !container) || (container && (container.actor?.uuid !== actor.uuid ||
        !container.isOfType("backpack") || container.container || container.isLocked ||
        container.system.traits?.value?.includes("extradimensional")))) {
        throw new Error(`${item.name} is in storage Circe cannot reach. Retrieve it on the PF2e sheet first.`);
    }
    if (["worn", "attached", "installed"].includes(usage) && !item.isEquipped) {
        throw new Error(`Equip ${item.name} as specified on its PF2e sheet before activation.`);
    }
    const draw = usage === "held" && !item.isEquipped;
    const hands = item.system.usage?.hands ?? 1;
    if (draw && (actor.handsReallyFree ?? actor.handsFree ?? 0) + (item.handsHeld ?? 0) < hands) {
        throw new Error(`${item.name} requires ${hands} free hand(s). Free your hands on the PF2e sheet first.`);
    }
    if (draw && container && container.bulkIgnored?.toLightUnits() > 0) checkBulk(actor, item, item.quantity);
    if (container && !draw && item.isStowed) throw new Error(`Retrieve ${item.name} on the PF2e sheet first.`);
    const effect = item.system.damage;
    if (effect && effect.kind !== "healing") throw new Error("Use the native item sheet to resolve this consumable's targeted or damage effect.");
    const healing = effect?.kind === "healing";
    const voidHealing = actor.system?.attributes?.hp?.negativeHealing;
    if (healing && ((effect.type === "vitality" && voidHealing) || (effect.type === "void" && !voidHealing))) {
        throw new Error(`This ${effect.type} healing does not apply to ${actor.name}.`);
    }
    if (healing && (typeof actor.applyDamage !== "function" || !actor.prototypeToken ||
        actor.system.attributes.hp.max < 1)) throw new Error("Foundry cannot verify the recipient's healing capacity.");
    return {draw, hands, healing};
}

function transferPlan(actor, kind, fields, actors, encounterLoot) {
    const [label, name, count = "1", agreed] = fields;
    const trade = kind === "buy" || kind === "sell";
    const quote = parseCurrency(agreed);
    if (!label || !name || fields.length > (trade ? 4 : 3) || !/^\d{1,4}$/.test(count) || Number(count) < 1
        || (agreed !== undefined && !quote)) {
        throw new Error(`Use (${kind} ITEM | FOUNDRY ACTOR | QUANTITY).`);
    }
    const other = encounterLoot && kind === "loot" ? encounterLoot : unique(actors, name, "Foundry actor");
    if (encounterLoot && (kind !== "loot" || other.type !== "npc" || other.id !== name)) {
        throw new Error("The confirmed encounter loot source changed.");
    }
    if (other.uuid === actor.uuid || !other.isOwner) throw new Error("Choose a separate actor the active GM can update.");
    if (trade && !(other.isOfType("loot") && other.isMerchant)) throw new Error(`${other.name} is not a PF2e merchant.`);
    if (["loot", "drop"].includes(kind) && !encounterLoot && !(other.isOfType("loot") && other.isLoot)) {
        throw new Error(`${other.name} is not a PF2e loot pile.`);
    }
    if (kind === "gift" && !other.isOfType("character", "npc")) throw new Error("Choose a character or NPC to receive the gift.");
    const receive = kind === "buy" || kind === "loot";
    const source = receive ? other : actor;
    const target = receive ? actor : other;
    const item = ownedItem(source, label);
    const quantity = Number(count);
    if (!Number.isSafeInteger(item.quantity) || item.quantity < quantity) throw new Error(`${source.name} has only ${item.quantity} × ${item.name}.`);
    if (item.isInvested || item.system.temporary || item.system.usage?.type === "installed"
        || item.subitems?.length || item.contents?.size) {
        throw new Error("Use the native inventory sheet for invested, temporary, installed, loaded, or filled items.");
    }
    if (item.getFlag?.("circe-pf2e-gm","supply")?.water>0 ||
        item.slug==="rations" && item.system.uses?.value<item.system.uses?.max)
        throw new Error("Resolve the contents of the filled waterskin or opened ration pack before transferring it.");
    checkBulk(target, item, quantity);
    const payer = trade ? target : null;
    let price = 0;
    if (payer) {
        if (!item.isIdentified) throw new Error("Identify the item before pricing a trade.");
        const quoted = item.price.value.constructor.fromPrice(item.price, quantity);
        price = quote ??
            (kind === "sell" ? quoted.scale(0.5) : quoted).copperValue;
        if (!Number.isSafeInteger(price) || price < 1) throw new Error("No positive PF2e price is available for this trade.");
        if (copper(payer) < price) throw new Error(`${payer.name} has insufficient funds for ${formatCurrency(price)}.`);
        copper(source);
    }
    return {kind, source, target, item, quantity, price, nativePurchase:kind === "buy" && !quote};
}

function equipmentPlan(actor, kind, fields) {
    const [label, second, count] = fields;
    const expected = kind === "switch" ? 2 : kind === "ammo" ? (count === undefined ? 2 : 3) : 1;
    if (fields.length !== expected || fields.some(field => !field)) {
        throw new Error("Name the owned item. Switch needs OLD ITEM | NEW ITEM; ammo needs AMMUNITION | WEAPON | USES.");
    }
    const first = kind === "use" ? ownedConsumable(actor, label) : ownedItem(actor, label);
    const item = kind === "switch" ? ownedItem(actor, second) : first;
    if (item.quantity < 1) throw new Error(`No ${item.name} remains.`);
    if (kind === "use" || kind === "ammo") {
        const quantity = Number(count ?? "1");
        const type = kind === "ammo" ? "ammo" : "consumable";
        const isAmmo = item.isOfType("ammo") || (item.isOfType("consumable") && item.category === "ammo");
        if ((kind === "ammo" ? !isAmmo : isAmmo || !item.isOfType("consumable"))
            || typeof item.consume !== "function" || (kind === "ammo" && item.isStowed)) {
            throw new Error(`Take the ${type} out of storage and verify it on the PF2e sheet.`);
        }
        const uses = item.system.uses;
        if (!uses || uses.value < 1 || (count !== undefined && !/^\d{1,4}$/.test(count)) || !Number.isSafeInteger(quantity) || quantity < 1
            || quantity > (uses.max > 1 ? uses.value : item.quantity)) {
            throw new Error("There are insufficient uses remaining.");
        }
        let activation;
        if (kind === "use") {
            if (actor.hasCondition?.("paralyzed", "petrified")) throw new Error(`${actor.name} is currently unable to activate ${item.name}.`);
            if ((item.category === "potion" || /\b(?:elixir|mutagen)\b/i.test(item.name)) && actor.hasCondition?.("sickened")) {
                throw new Error(`${actor.name} cannot voluntarily ingest ${item.name} while sickened.`);
            }
            activation = prepareConsumable(actor, item);
        }
        const weapon = kind === "ammo" ? ownedItem(actor, second) : null;
        if (weapon && (!weapon.isEquipped || !item.isAmmoFor?.(weapon))) throw new Error("Equip a compatible weapon first.");
        return {kind, source:actor, item, quantity, price:0, weapon, activation};
    }
    const removal = kind === "switch" || kind === "unequip" ? first : null;
    const equip = kind !== "unequip";
    if (removal && (!removal.isEquipped || removal.isInvested || (removal.system.usage.type === "worn" && !removal.system.usage.where))) {
        throw new Error("Choose equipped gear that can be removed here. Manage investment or stowing on the PF2e sheet.");
    }
    const usage = item.system.usage;
    if (equip && (item.isEquipped || item.isBroken || item.isDestroyed || !["held", "worn"].includes(usage.type))) {
        throw new Error(`${item.name} cannot be equipped with this command. Check its usage and condition.`);
    }
    const hands = usage.type === "held" ? usage.hands ?? 1 : 0;
    if (equip && hands && (actor.handsReallyFree ?? actor.handsFree ?? 0) + (removal?.handsHeld ?? 0) < hands) {
        throw new Error(`${item.name} needs ${hands} free hand(s).`);
    }
    return {kind, source:actor, item, quantity:1, price:0, removal, equip, hands};
}

export function planInventory(actor, command, actors, encounterLoot) {
    if (!actor?.isOwner || !actor.isOfType("character")) throw new Error("Bind an owned PF2e player character first.");
    if (actor.hasCondition?.("unconscious", "dead")) throw new Error(`${actor.name} cannot act while unconscious or dead.`);
    return TRANSFERS.has(command.kind) ? transferPlan(actor, command.kind, command.fields, actors, encounterLoot) :
        equipmentPlan(actor, command.kind, command.fields);
}

export function planHealingConsumable(token,id) {
    const actor=token?.actor;
    const item=actor?.items.get(id);
    if (!actor?.isOwner || !item?.isOfType("consumable") || item.category==="ammo" ||
        item.system.damage?.kind!=="healing" || remainingUses(item)<1 || typeof item.consume!=="function") {
        throw new Error("Choose an owned healing consumable with a remaining native use.");
    }
    if (actor.system.attributes.hp.value<=0 || actor.statuses?.has("dead") ||
        ["unconscious","dying","paralyzed","petrified","restrained","grabbed","sickened","blinded","confused"]
            .some(slug=>actor.hasCondition(slug))) throw new Error("The actor cannot safely activate this consumable.");
    if (!["potion","elixir"].includes(item.category) || item.system.usage?.type!=="held")
        throw new Error("Resolve this consumable’s activation requirements on its native sheet.");
    const activation=prepareConsumable(actor,item);
    return {kind:"use",source:actor,item,quantity:1,price:0,activation,token,cost:activation.draw ? 2 : 1};
}

export function inventorySnapshot(plan) {
    return [plan.source, plan.target].filter(Boolean).map(actor => ({
        coins:plan.price ? copper(actor) : null,
        hp:plan.activation?.healing ? {value:actor.system.attributes.hp.value,max:actor.system.attributes.hp.max} : null,
        items:Object.fromEntries(actor.items.contents.filter(item => item.isOfType("physical") && !item.isCurrency)
            .sort((a,b) => a.id.localeCompare(b.id)).map(item => [item.id, {
                quantity:item.quantity, uses:item.system.uses?.value ?? null, equipped:item.isEquipped,
                hands:item.handsHeld, container:item.system.containerId,
            }])),
    }));
}

export function capturedHealing(message, actor, item, scope, id) {
    const roll = message.rolls?.[0];
    if (message.flags.pf2e?.origin?.uuid !== item.uuid || message.speaker.actor !== actor.id ||
        (actor.isToken && message.speaker.token !== actor.token?.id) || message.rolls?.length !== 1 ||
        !roll?.kinds?.has("healing") || roll.kinds.has("damage")) return false;
    message.updateSource({"flags.pf2e.suppressDamageButtons":true, [`flags.${scope}.consumableRoll`]:{id,actor:actor.uuid}});
    return true;
}

function watchHealingRoll(actor, item, scope, id) {
    let resolve;
    const result = new Promise(done => { resolve = done; });
    let tagged = false;
    const before = Hooks.on("preCreateChatMessage", (message, _data, _options, userId) => {
        if (!tagged && userId === game.user.id) tagged = capturedHealing(message,actor,item,scope,id);
    });
    const created = Hooks.on("createChatMessage", message => {
        if (message.flags[scope]?.consumableRoll?.id === id) resolve(message);
    });
    let timer;
    return {
        async wait() {
            return Promise.race([result,new Promise(done => {timer = setTimeout(()=>done(null),8000);})]);
        },
        close() { clearTimeout(timer); Hooks.off("preCreateChatMessage",before); Hooks.off("createChatMessage",created); },
    };
}

export async function applyVerifiedHealing(actor, item, message, before, recipient) {
    const roll = message?.rolls[0];
    if (!roll || !Number.isSafeInteger(roll.total) || roll.total <= 0 || !roll.kinds?.has("healing") || roll.kinds.has("damage")) {
        throw new Error("No verified native healing roll was available.");
    }
    const hp = actor.system.attributes.hp;
    if (hp.value !== before.value || hp.max !== before.max) throw new Error("HP changed while the consumable was activating.");
    if (before.value < before.max) {
        if (recipient && recipient.actor?.uuid!==actor.uuid) throw new Error("The recipient token changed.");
        const token = recipient ?? actor.token ?? actor.getActiveTokens?.()[0]?.document ?? actor.prototypeToken;
        const options=new Set(actor.getSelfRollOptions?.() ?? []);
        if (recipient) options.add(`circe:vitality:consumable:${message.id}`);
        await actor.applyDamage({damage:-roll.total,token,item,skipIWR:true,rollOptions:options});
    }
    const final = actor.system.attributes.hp;
    if (!Number.isSafeInteger(final.value) || final.max !== before.max || final.value < before.value || final.value > before.max) {
        throw new Error("Foundry did not verify final HP.");
    }
    return {rolled:roll.total,before:before.value,after:final.value,max:final.max,message_id:message.id};
}

export function inventoryReceipt(plan) {
    return {kind:plan.kind, item:plan.item.name, quantity:plan.quantity, price_cp:plan.price,
        source:plan.source.name, target:plan.target?.name ?? plan.weapon?.name ?? "",
        replaced:plan.kind === "switch" ? plan.removal.name : ""};
}

export function inventoryRecovery(entry) {
    if (!entry) return "review";
    if (entry.state === "acknowledged") return "close";
    if (entry.state === "completed") return "receipt";
    if (entry.protocol === 2 && ["pending", "failed"].includes(entry.state)) return "close";
    return "review";
}

const executingActors = new Set();
export const inventoryWriteActive = actor => executingActors.has(actor.uuid);

export async function executeInventory(actor, id, plan, before, flagScope) {
    if (executingActors.has(actor.uuid)) throw new Error("An inventory operation is already running on this actor.");
    executingActors.add(actor.uuid);
    try {
        return await runInventoryWrite(actor,id,plan,before,flagScope);
    } finally {
        executingActors.delete(actor.uuid);
    }
}

async function runInventoryWrite(actor, id, plan, before, flagScope) {
    const journal = {...actor.getFlag(flagScope, "inventoryJournal")};
    if (journal[id]) return journal[id];
    if (Object.values(journal).some(entry => ["pending", "executing", "review"].includes(entry.state))) {
        throw new Error("An earlier inventory transaction needs reconciliation. Review it before another write.");
    }
    const receipt = inventoryReceipt(plan);
    const confirmed = [];
    let issued = "";
    async function save(state) {
        const entry = {state,receipt,protocol:2,
            ...(["pending","executing","review"].includes(state) ? {issued, confirmed:[...confirmed]} : {})};
        const latest = actor.getFlag(flagScope,"inventoryJournal") ?? {};
        await actor.setFlag(flagScope,"inventoryJournal",{...latest,[id]:entry});
        return entry;
    }
    async function write(label, action, verify) {
        issued=label;
        await save("executing");
        const result=await action();
        if (verify && !verify(result)) throw new Error("Foundry did not verify " + label + ".");
        if (verify) confirmed.push(label);
        return result;
    }
    await save("pending");
    const {source, target, item, quantity, kind, price, removal, equip, hands, nativePurchase, activation} = plan;
    let healingRoll;
    try {
        if (JSON.stringify(inventorySnapshot(plan)) !== JSON.stringify(before)) throw new Error("Inventory changed after confirmation.");
        let moved;
        if (target) {
            if (price && !nativePurchase) {
                const payment = {cp:price};
                await write("payer debit",()=>target.inventory.removeCoins(payment),
                    result=>result && copper(target)===before[1].coins-price);
                await write("payee credit",()=>source.inventory.addCoins(payment),
                    ()=>copper(source)===before[0].coins+price);
            }
            moved = await write(nativePurchase ? "native purchase and transfer" : "item transfer",
                ()=>source.transferItemToActor(target,item,quantity,undefined,false,nativePurchase));
            const after = inventorySnapshot(plan);
            if (!moved || (after[0].items[item.id]?.quantity ?? 0) !== before[0].items[item.id].quantity - quantity
                || after[1].items[moved.id]?.quantity !== (before[1].items[moved.id]?.quantity ?? 0) + quantity
                || (price && (after[0].coins !== before[0].coins + price || after[1].coins !== before[1].coins - price))) {
                throw new Error("Foundry did not verify both sides of the transfer.");
            }
            confirmed.push(issued);
        } else if (kind === "use" || kind === "ammo") {
            if (activation?.draw) {
                prepareConsumable(source, source.items.get(item.id));
                await write("ready consumable",()=>source.changeCarryType(item,{carryType:"held",handsHeld:activation.hands}),
                    ()=>source.items.get(item.id)?.isEquipped && !source.items.get(item.id)?.isStowed);
                if (!source.items.get(item.id)?.isEquipped || source.items.get(item.id)?.isStowed) throw new Error("Foundry did not ready the consumable.");
                if (source.inventory.bulk.isOverMax) throw new Error("Readying the consumable exceeded maximum Bulk.");
            }
            if (activation?.healing) healingRoll = watchHealingRoll(source,item,flagScope,id);
            await write("consume item",()=>(source.items.get?.(item.id) ?? item).consume(quantity));
            const after = inventorySnapshot(plan)[0].items[item.id];
            const previous = before[0].items[item.id];
            const max = item.system.uses.max;
            const spent = (previous.quantity - (after?.quantity ?? 0)) * max +
                (previous.uses ?? max) - (after?.uses ?? max);
            if (spent !== quantity) throw new Error("Foundry did not verify consumption.");
            confirmed.push(issued);
            if (healingRoll) {
                const rollMessage=await healingRoll.wait();
                receipt.healing = await write("apply native healing",
                    ()=>applyVerifiedHealing(source,item,rollMessage,before[0].hp,plan.token));
                if (remainingUses(source.items.get(item.id)) !== (previous.quantity - 1) * max + previous.uses - quantity) {
                    throw new Error("Inventory changed while healing was being applied.");
                }
            }
        } else {
            if (removal) await write("stow equipment",()=>source.changeCarryType(removal,{carryType:"worn",inSlot:false}),
                ()=>inventorySnapshot(plan)[0].items[removal.id]?.equipped===false);
            if (equip) await write("ready equipment",()=>source.changeCarryType(item,
                {carryType:item.system.usage.type,handsHeld:hands,inSlot:true}),
                ()=>inventorySnapshot(plan)[0].items[item.id]?.equipped===true);
            const after = inventorySnapshot(plan)[0].items;
            if ((removal && after[removal.id]?.equipped !== false) || (equip && after[item.id]?.equipped !== true)) {
                throw new Error("Foundry did not verify the equipment change.");
            }
        }
    } catch (error) {
        console.error("Circe inventory", id, error);
        // A rejected or disconnected write may have reached Foundry. Preserve
        // earlier steps and let the GM reconcile rather than compensating blindly.
        return save(issued ? "review" : "failed");
    } finally {
        healingRoll?.close();
    }
    return save("completed");
}
