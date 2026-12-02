const MODULE_ID = "circe-pf2e-gm";
const MODULE_VERSION = "9.3.0";
const LEGACY_MODULE_ID = "circe-pf2e-test";
const ACTOR_NAME = "Circe Potion Tester";
const POTION_SLUG = "healing-potion-minor";
const POTION_NAME = "Healing Potion (Minor)";
let busy = false;
const ARTWORK_SETTINGS = {
    coverage: {name:"Artwork clothing coverage", default:"modest",
        choices:{modest:"Modest", standard:"Standard", "artistic adult nudity":"Artistic adult nudity"}},
    pose: {name:"Artwork pose", default:"neutral",
        choices:{neutral:"Neutral", dynamic:"Dynamic", suggestive:"Suggestive (clothed adult)"}},
    realism: {name:"Artwork realism", default:"painted",
        choices:{stylized:"Stylized", painted:"Painted", realistic:"Realistic"}},
    detail: {name:"Artwork detail", default:"standard",
        choices:{simple:"Simple", standard:"Standard", high:"High"}},
    consistency: {name:"Artwork character consistency", default:true},
    positive: {name:"Artwork positive prompt", default:""},
    negative: {name:"Artwork negative prompt", default:""},
    useWorldStrengths: {name:"Override default LoRA strengths for this world", default:false},
    modelStrength: {name:"LoRA model strength", default:0.6, range:{min:-2,max:2,step:0.05}},
    clipStrength: {name:"LoRA CLIP strength", default:0.65, range:{min:-2,max:2,step:0.05}},
};

Hooks.once("init", () => {
    game.settings.register(MODULE_ID, "playerActorId", {
        name: "Circe player actor",
        scope: "world",
        config: false,
        type: String,
        default: "",
    });
    game.settings.register(MODULE_ID,"directChat",{name:"Direct Circe chat",scope:"world",config:true,type:Boolean,default:true});
    game.settings.register(MODULE_ID,"pdfEvidence",{name:"Show PDF evidence",scope:"world",config:true,type:Boolean,default:true});
    game.settings.register(MODULE_ID,"automaticArtwork",{
        name:"Automatic artwork", hint:"Generate a portrait at a first meaningful encounter. Manual renders stay available.",
        scope:"world", config:true, type:Boolean, default:true,
    });
    for (const [key, options] of Object.entries(ARTWORK_SETTINGS)) {
        game.settings.register(MODULE_ID, "artwork_" + key, {
            ...options, scope:"world", config:true,
            type:typeof options.default === "boolean" ? Boolean : typeof options.default === "number" ? Number : String,
        });
    }
});

Hooks.once("ready", () => {
    if (game.system.id !== "pf2e" || !game.user.isGM) return;
    if (game.modules.get(LEGACY_MODULE_ID)?.active) {
        ui.notifications.error("Disable the old Circe test module before enabling Circe GM to prevent duplicate replies.");
        return;
    }
    const ChatLog = foundry.applications.sidebar.tabs.ChatLog;
    const { CHAT_COMMANDS } = ChatLog;

    // Route ordinary typed text directly. Foundry slash commands and inline rolls
    // go through the original processor, so macros, whispers and dice stay native.
    const originalProcessMessage = ChatLog.prototype.processMessage;
    if (typeof originalProcessMessage === "function") {
        ChatLog.prototype.processMessage = async function(message, ...args) {
            const text = chatInputText(message);
            // Foundry's rich-text composer supplies HTML, even for slash commands.
            // Give native commands their plain-text form, not the enclosing <p> tags.
            if (/^\/circe(?:\s|$)/i.test(text) && game.users.activeGM?.id === game.user.id) {
                // Handle our own commands before Foundry parses the rich-text input.
                for (const [key, command] of Object.entries(CHAT_COMMANDS)) {
                    if (key !== MODULE_ID && !key.startsWith(MODULE_ID + "-")) continue;
                    const match = text.match(command.rgx);
                    if (match) {
                        await command.fn.call(this, text, match);
                        return;
                    }
                }
                ui.notifications.info("Circe: /circe bind Morgana, /circe character, /circe chat on/off");
                return;
            }
            if (/^\/|^\[\[/.test(text)) {
                return originalProcessMessage.call(this,text,...args);
            }
            if (!text || !game.settings.get(MODULE_ID,"directChat") || game.users.activeGM?.id !== game.user.id) {
                return originalProcessMessage.call(this,message,...args);
            }
            await runCommand(async () => {
                await sayPlayer(text);
                if (/^i drink (it|the potion)\.?$/i.test(text)) await drink();
                else await sendToPython("gm",text);
            });
        };
    }
    console.info("Circe PF2e GM " + MODULE_VERSION + ": chat handler ready");
    CHAT_COMMANDS[MODULE_ID + "-mode"] = {
        rgx: /^\/circe\s+(chat|sources)\s+(on|off)\s*$/i,
        async fn(_command,match) {
            const key = match[1].toLowerCase() === "chat" ? "directChat" : "pdfEvidence";
            const enabled = match[2].toLowerCase() === "on";
            await game.settings.set(MODULE_ID,key,enabled);
            ui.notifications.info("Circe " + match[1] + " " + (enabled ? "enabled." : "disabled."));
            return false;
        },
    };
    CHAT_COMMANDS[MODULE_ID + "-bind"] = {
        rgx: /^\/circe\s+bind\s+(.+?)\s*$/i,
        async fn(_command, match) {
            await runCommand(() => bindCharacter(match[1].trim()));
            return false;
        },
    };
    CHAT_COMMANDS[MODULE_ID + "-player-status"] = {
        rgx: /^\/circe\s+(?:character|sheet)\s*$/i,
        async fn() {
            await runCommand(reportCharacter);
            return false;
        },
    };
    CHAT_COMMANDS[MODULE_ID + "-python-action"] = {
        rgx: /^\/circe\s+python\s+(drink|status)\s*$/i,
        async fn(_command, match) {
            await runCommand(() => sendToPython(match[1].toLowerCase()));
            return false;
        },
    };
    CHAT_COMMANDS[MODULE_ID] = {
        rgx: /^\/circe\s+(setup|status|python)\s*$/i,
        async fn(_command, match) {
            const commands = { setup, status, python: sendToPython };
            await runCommand(commands[match[1].toLowerCase()]);
            return false;
        },
    };
    CHAT_COMMANDS[MODULE_ID + "-drink"] = {
        rgx: /^i drink (it|the potion)\.?\s*$/i,
        async fn(_command, match) {
            await runCommand(async () => {
                await sayPlayer(match[0].trim());
                await drink();
            });
            return false;
        },
    };
    CHAT_COMMANDS[MODULE_ID + "-gm"] = {
        rgx: /^\/circe\s+([\s\S]+)$/i,
        async fn(_command, match) {
            await runCommand(async () => {
                const text = match[1].trim();
                if (!text) return;
                await sayPlayer(text);
                await sendToPython("gm", text);
            });
            return false;
        },
    };
});

// Parse composer markup in an inert document; never insert it into the live page.
function chatInputText(message) {
    if (typeof message !== "string") return "";
    if (!/^\s*<[a-z][\s\S]*>/i.test(message)) return message.trim();
    const doc = new DOMParser().parseFromString(message, "text/html");
    for (const node of doc.body.querySelectorAll("script, style")) node.remove();
    for (const node of doc.body.querySelectorAll("br")) node.replaceWith("\n");
    for (const node of doc.body.querySelectorAll("p, div, li, blockquote, h1, h2, h3, h4, h5, h6")) {
        node.append("\n");
    }
    return (doc.body.textContent ?? "").replace(/\u00a0/g, " ").trim();
}

async function runCommand(command) {
    if (game.users.activeGM?.id !== game.user.id) {
        ui.notifications.warn("Run the potion test from the active GM session.");
        return;
    }
    if (busy) {
        ui.notifications.info("Circe is still processing the previous command.");
        return;
    }
    busy = true;
    try {
        await command();
    } catch (error) {
        console.error("Circe PF2e GM", error);
        ui.notifications.error(error.message);
    } finally {
        busy = false;
    }
}

function findTestActor() {
    return game.actors.find((actor) => actor.type === "npc" && (actor.getFlag(MODULE_ID, "testActor") === true || actor.flags?.[LEGACY_MODULE_ID]?.testActor === true));
}

function getActiveActor() {
    const id = game.settings.get(MODULE_ID, "playerActorId");
    const bound = id ? game.actors.get(id) : null;
    if (bound?.type === "character") return bound;
    if (game.user.character?.type === "character") return game.user.character;
    const controlled = (globalThis.canvas?.tokens?.controlled ?? []).map(t => t.actor).filter(a => a?.type === "character");
    if (controlled.length === 1) return game.actors.get(controlled[0].id) ?? controlled[0];
    const pcs = game.actors.filter(a => a.type === "character");
    if (pcs.length === 1) return pcs[0];
    if (pcs.length > 1) throw new Error("Multiple player characters found. Type /circe bind Morgana (or your character's name).");
    const tester = findTestActor();
    if (tester) return tester;
    throw new Error("Create a PF2e Player Character actor, then type /circe bind Morgana.");
}

async function bindCharacter(name) {
    const matches = game.actors.filter(a => a.type === "character" && a.name.toLowerCase() === name.toLowerCase());
    if (matches.length !== 1) throw new Error("No unique player character named " + name + ". Check the Actors sidebar.");
    await game.settings.set(MODULE_ID, "playerActorId", matches[0].id);
    await say("✓ Circe connected to " + escapeChat(matches[0].name) + ".", matches[0]);
    await reportCharacter();
}

const number = v => typeof v === "number" && Number.isFinite(v) ? v : undefined;
function scalar(v) {
    if (typeof v === "string" || typeof v === "boolean") return v;
    if (typeof v === "number" && Number.isFinite(v)) return v;
    if (v && typeof v === "object" && "value" in v) return scalar(v.value);
    return undefined;
}
function statInfo(s) {
    if (!s) return undefined;
    return { mod: number(s.check?.mod ?? s.mod ?? s.totalModifier ?? s.value), rank: number(s.rank), dc: number(s.dc?.value ?? (typeof s.dc === "number" ? s.dc : undefined)) };
}
function attributesOf(actor) {
    return Object.fromEntries(Object.entries(actor.system.abilities ?? {}).map(([k,v]) => [k, number(v.mod ?? v.value)]));
}
function namesOf(actor,type) {
    return (actor.itemTypes[type] ?? []).map(i => i.name);
}
function characterSheet(actor) {
    const sys = actor.system, details = sys.details ?? {}, attr = sys.attributes ?? {};
    const items = actor.items.contents ?? Array.from(actor.items);
    const inventory = items.filter(i => ["armor","backpack","consumable","equipment","shield","treasure","weapon","kit"].includes(i.type)).slice(0,120).map(i => ({
        name: i.name, type: i.type, quantity: number(i.quantity ?? i.system.quantity) ?? 1,
        carry: scalar(i.system.equipped?.carryType), invested: scalar(i.system.equipped?.invested),
        category: scalar(i.system.category), uses: number(i.system.uses?.value),
    }));
    const coins = actor.inventory?.coins;
    const currency = coins ? Object.fromEntries(["pp","gp","sp","cp"].map(k => [k,number(coins[k]) ?? 0])) : undefined;
    const skillSource = actor.skills ?? sys.skills ?? {};
    const savesSource = actor.saves ?? sys.saves ?? {};
    const languages = details.languages?.value ?? sys.traits?.languages?.value ?? [];
    const entries = (actor.itemTypes.spellcastingEntry ?? []).map(entry => ({
        name: entry.name, tradition: scalar(entry.system.tradition), preparation: scalar(entry.system.prepared),
        modifier: statInfo(entry.statistic), slots: Object.fromEntries(Object.entries(entry.system.slots ?? {}).map(([rank,slot]) => [
            rank, { available: number(slot.value), max: number(slot.max), prepared: Object.values(slot.prepared ?? {}).filter(Boolean).map(p => ({
                name: p.id ? actor.items.get(p.id)?.name : undefined, expended: Boolean(p.expended),
            })) }
        ]))
    }));
    const spells = (actor.itemTypes.spell ?? []).slice(0,100).map(spell => ({
        name: spell.name, rank: number(spell.rank ?? spell.system.level?.value),
        entry: spell.system.location?.value ? actor.items.get(spell.system.location.value)?.name : undefined,
        cantrip: Boolean(spell.isCantrip), focus: Boolean(spell.isFocusSpell),
    }));
    const activeConditions = (actor.itemTypes.condition ?? []).filter(i => i.active !== false).map(i => ({name:i.name,value:number(i.badge?.value ?? i.system.value?.value)}));
    const hp = attr.hp ?? {};
    return {
        name: actor.name, type: actor.type, level: number(actor.level ?? details.level?.value),
        ancestry: namesOf(actor,"ancestry")[0], heritage: namesOf(actor,"heritage")[0],
        background: namesOf(actor,"background")[0], class: namesOf(actor,"class")[0],
        deity: namesOf(actor,"deity")[0], gender: scalar(details.gender), age: scalar(details.age),
        ethnicity: scalar(details.ethnicity), nationality: scalar(details.nationality),
        attributes: attributesOf(actor), ac: number(attr.ac?.value), perception: statInfo(actor.perception ?? attr.perception),
        hp: {current:number(hp.value),max:number(hp.max),temp:number(hp.temp),voidHealing:scalar(hp.negativeHealing)},
        speeds: {land:number(attr.speed?.total ?? attr.speed?.value),other:(attr.speed?.otherSpeeds ?? []).map(s=>({type:s.type,value:number(s.total ?? s.value)}))},
        skills: Object.fromEntries(Object.entries(skillSource).map(([k,v])=>[k,statInfo(v)])),
        saves: Object.fromEntries(Object.entries(savesSource).map(([k,v])=>[k,statInfo(v)])),
        classDC: number(actor.classDC?.dc?.value ?? attr.classDC?.value),
        focus: {value:number(sys.resources?.focus?.value),max:number(sys.resources?.focus?.max)},
        heroPoints: number(sys.resources?.heroPoints?.value),
        languages: Array.isArray(languages) ? languages.map(x=>typeof x==="string"?x:scalar(x)).filter(Boolean) : [],
        inventory, currency, conditions:activeConditions, feats:namesOf(actor,"feat"),
        spells, spellcasting: entries,
    };
}

async function reportCharacter() {
    const actor = getActiveActor();
    if (actor.type !== "character") return reportStatus(actor);
    const c = characterSheet(actor);
    const stats = Object.entries(c.attributes).map(([k,v])=>k.toUpperCase()+": "+(v>=0?"+":"")+v).join(" • ");
    const text = [
        "✓ Connected to " + c.name,
        "Level " + c.level + " " + (c.ancestry ?? "") + " " + (c.class ?? ""),
        "HP: " + c.hp.current + "/" + c.hp.max + " | AC: " + c.ac,
        stats,
        "Inventory: " + c.inventory.length + " item entries | Spells: " + c.spells.length + " | Feats: " + c.feats.length,
    ].join("\n");
    await say(formatChat(text), actor);
}

async function setup() {
    if (findTestActor()) {
        await status();
        return;
    }
    const equipment = game.packs.get("pf2e.equipment-srd");
    const index = await equipment?.getIndex({ fields: ["system.slug"] });
    const entry = index?.find((item) => item.system?.slug === POTION_SLUG || item.name === POTION_NAME);
    if (!entry) throw new Error("Circe could not find the minor healing potion in the PF2e equipment compendium.");
    const potion = (await equipment.getDocument(entry._id)).toObject();
    delete potion._id;
    potion.system.quantity = 1;
    potion.system.equipped = { carryType: "held", handsHeld: 1 };
    const actor = await CONFIG.Actor.documentClass.create({
        name: ACTOR_NAME,
        type: "npc",
        system: { attributes: { hp: { value: 4, max: 12 } } },
        flags: { [MODULE_ID]: { testActor: true } },
        items: [potion],
    });
    if (!actor) throw new Error("Foundry did not create the potion tester.");
    await reportStatus(actor);
}

function testPotions(actor) {
    return (actor.itemTypes.consumable ?? []).filter((item) =>
        item.category === "potion" &&
        item.system.damage?.kind === "healing" &&
        (item.slug === POTION_SLUG || item.name === POTION_NAME),
    );
}

async function status() {
    const actor = getActiveActor();
    if (actor.type === "character") return reportCharacter();
    await finishConsumption(actor);
    await reportStatus(actor);
}

function testerSnapshot(actor) {
    const { value, max } = actor.system.attributes.hp;
    const count = testPotions(actor).reduce((total, item) => total + item.quantity, 0);
    return { actor: actor.name, hp: value, maxHp: max, potions: count,
        character: actor.type === "character" ? characterSheet(actor) : null };
}

function escapeChat(text) {
    return text.replace(/[&<>"'\[@]/g, c => "&#" + c.charCodeAt(0) + ";");
}

// Only our own small set of formatting tags can enter Foundry's chat.
function formatChat(text) {
    const lines = text.replace(/\r\n?/g, "\n").split("\n");
    let html = "", paragraph = [], list = [], listType = "";
    const inline = (s) => escapeChat(s)
        .replace(/\*\*([^*\n]+)\*\*/g, "<strong>$1</strong>")
        .replace(/(?<!\*)\*([^*\n]+)\*(?!\*)/g, "<em>$1</em>");
    function flushParagraph() {
        if (paragraph.length) {
            html += "<p>" + paragraph.map(inline).join("<br>") + "</p>";
            paragraph = [];
        }
    }
    function flushList() {
        if (list.length) {
            html += "<" + listType + ">" + list.map(x => "<li>" + inline(x) + "</li>").join("") + "</" + listType + ">";
            list = [];
            listType = "";
        }
    }
    for (const line of lines) {
        if (!line.trim()) {
            flushParagraph(); flushList(); continue;
        }
        const unordered = line.match(/^\s*[-*•]\s+(.+)$/);
        const ordered = line.match(/^\s*\d+[.)]\s+(.+)$/);
        if (unordered || ordered) {
            flushParagraph();
            const nextType = unordered ? "ul" : "ol";
            if (listType && listType !== nextType) flushList();
            listType = nextType;
            list.push((unordered || ordered)[1]);
        } else {
            flushList();
            paragraph.push(line);
        }
    }
    flushParagraph(); flushList();
    return html || "<p>" + escapeChat(text) + "</p>";
}

function formatEvidence(sources) {
    if (!Array.isArray(sources) || !sources.length) return "";
    const valid = sources.slice(0,3).filter(s=>s && typeof s.book==="string" && typeof s.excerpt==="string" && Number.isInteger(s.pdf_page) && s.pdf_page>0);
    if (!valid.length) return "";
    const cited = valid.some(s=>s.cited === true);
    let html = "<hr><p><strong>" + (cited ? "📚 PDF evidence · GM cited" : "📚 Retrieved PDF references · not confirmed used") + "</strong></p>";
    for (const source of valid) {
        html += "<p><strong>" + escapeChat(source.book) + " · PDF page " + source.pdf_page + "</strong></p><blockquote>" + escapeChat(source.excerpt) + "</blockquote>";
    }
    return html;
}

async function sayPlayer(text) {
    await CONFIG.ChatMessage.documentClass.create({
        speaker: { alias: (() => { try { const a = getActiveActor(); return a.type === "character" ? a.name : game.user.name; } catch { return game.user.name; } })() },
        content: escapeChat(text).replace(/\r?\n/g, "<br>"),
    });
}

function artHTML(path) {
    if (typeof path !== "string") return "";
    let url="";
    if (/^art\/[a-z0-9_-]+\/[a-z0-9_-]+\.png$/.test(path)) url="http://127.0.0.1:38765/"+path;
    else if (/^circe-art\/[a-z0-9_-]+\/[a-z0-9_-]+\.png$/.test(path)) url=foundry.utils.getRoute(path);
    if (!url) return "";
    return '<p><img src="'+escapeChat(url)+'" alt="Circe illustration" style="max-width:100%;height:auto;"></p>';
}

async function watchPortrait(url, campaign, snapshot, jobId, actor, manual=false) {
    let announced = false;
    const deadline = Date.now() + 465000;
    try {
        while (Date.now() < deadline && game.world?.id === campaign && (manual || game.settings.get(MODULE_ID,"automaticArtwork"))) {
            const response = await fetch(url, {
                method:"POST", headers:{"Content-Type":"application/json"},
                body:JSON.stringify({actor:snapshot.actor,hp:snapshot.hp,maxHp:snapshot.maxHp,potions:snapshot.potions,
                    campaign,action:"auto-art",job_id:jobId}),
                signal: AbortSignal.timeout(6000),
            });
            if (!response.ok || response.status === 204) return;
            const art = await response.json();
            if (game.world?.id !== campaign || (!manual && !game.settings.get(MODULE_ID,"automaticArtwork"))) return;
            const name = art.portrait_name ?? (art.image ? art.text : null);
            if (!announced && typeof name === "string" && name) {
                ui.notifications.info("Generating portrait of " + name + "...");
                announced = true;
            }
            if (art.art_state === "pending" || art.art_state === "rendering") {
                await new Promise(resolve => setTimeout(resolve, 1250));
                continue;
            }
            const html = artHTML(art.image);
            if (html) await say("<p>"+escapeChat(String(art.text ?? "Illustration"))+"</p>"+html,actor);
            else if (art.art_error && (manual || announced)) ui.notifications.warn(art.art_error);
            return;
        }
        if ((manual || announced) && Date.now() >= deadline) ui.notifications.warn("Portrait timed out. Use (render NAME) to retry.");
    } catch (error) {
        if (announced) ui.notifications.warn("The automatic portrait could not be retrieved.");
        console.warn("Circe automatic illustration skipped", error);
    }
}

async function sendToPython(action, text) {
    const actor = getActiveActor();
    const snapshot = testerSnapshot(actor);
    const history = action === "gm" ? (actor.getFlag(MODULE_ID, "dialogue") ?? actor.flags?.[LEGACY_MODULE_ID]?.dialogue ?? []) : undefined;
    const url = "http://127.0.0.1:38765/tester";
    const campaign = game.world?.id;
    const autoArtwork = game.settings.get(MODULE_ID, "automaticArtwork");
    const artwork = Object.fromEntries(Object.keys(ARTWORK_SETTINGS).map(key =>
        [key, game.settings.get(MODULE_ID, "artwork_" + key)]));
    let response;
    try {
        response = await fetch(url, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ...snapshot, campaign, clientVersion:MODULE_VERSION, action, text, history,
                autoArtwork, artwork, artworkAsync:true }),
            signal: AbortSignal.timeout(action === "gm" ? (/^\(\s*render\s+/i.test(text ?? "") ? 360000 : 190000) : 5000),
        });
    } catch {
        throw new Error("Start python circe_bridge.py on localhost, then retry.");
    }
    if (!response.ok) throw new Error("Python rejected the tester status (HTTP " + response.status + ").");
    if (response.status === 204) {
        ui.notifications.info("Python received the potion tester's status.");
        return;
    }
    const request = await response.json();
    if (action === "gm") {
        const replies = [request, ...(Array.isArray(request.ooc_replies) ? request.ooc_replies : [])];
        if (!["drink", "status", "reply"].includes(request.action) ||
            (request.action === "reply" && typeof request.text !== "string")) {
            throw new Error("Circe returned an unreadable reply.");
        }
        for (const reply of replies) {
            if (reply.action !== "reply" || typeof reply.text !== "string") continue;
            await say(formatChat(reply.text) + artHTML(reply.image), actor);
            if ((autoArtwork || reply.manual_art === true) && typeof reply.art_job === "string" && /^[a-f0-9]{32}$/.test(reply.art_job)) {
                void watchPortrait(url, campaign, snapshot, reply.art_job, actor, reply.manual_art === true);
            }
        }
        if (request.action === "drink") return drink();
        if (request.action === "status") return status();
        // Style changes are settings, not events in the story.
        if (request.setting !== true) {
            await actor.setFlag(MODULE_ID, "dialogue", [...history, {
                player: (typeof request.history_player === "string" ? request.history_player : text).slice(0, 1500),
                gm: request.text.slice(0, 1500),
            }].slice(-4));
        }
        return;
    }
    if (request.action === "drink") {
        await drink();
    } else {
        throw new Error("Python requested an unknown action.");
    }
}

async function reportStatus(actor) {
    const { hp: value, maxHp: max, potions: count } = testerSnapshot(actor);
    const label = count === 1 ? "minor healing potion" : "minor healing potions";
    await say("✓ Potion tester has " + value + "/" + max + " HP and " + count + " " + label + ".", actor);
}

async function drink() {
    const actor = getActiveActor();
    if (actor.type === "character") {
        return drinkCharacterPotion(actor);
    }
    await finishConsumption(actor);
    const potions = testPotions(actor);
    if (potions.length === 0) {
        const message = actor.getFlag(MODULE_ID, "spentPotion")
            ? "You’ve already used your last healing potion."
            : "The potion tester has no healing potion to drink.";
        await say(message, actor);
        return;
    }
    const [potion] = potions;
    if (potions.length !== 1 || potion.quantity !== 1 || potion.uses.value !== 1 || !potion.isHeld) {
        throw new Error("This test uses one ready-to-drink minor healing potion held by the potion tester.");
    }
    const { value, max } = actor.system.attributes.hp;
    const inCombat = game.combats.some((combat) =>
        combat.started && combat.combatants.some((combatant) => combatant.actor?.id === actor.id),
    );
    const unableToDrink = ["unconscious", "paralyzed", "petrified", "sickened"].some((condition) =>
        actor.hasCondition(condition),
    );
    if (inCombat || value <= 0 || unableToDrink) {
        throw new Error("The potion tester must be conscious, able to drink, and outside combat.");
    }
    const roll = await new foundry.dice.Roll(potion.system.damage.formula, potion.getRollData()).evaluate();
    const newHp = Math.min(max, value + roll.total);
    const saved = await actor.update({
        "system.attributes.hp.value": newHp,
        ["flags." + MODULE_ID + ".spentPotion"]: potion.id,
    });
    if (saved?.getFlag(MODULE_ID, "spentPotion") !== potion.id) {
        throw new Error("Foundry did not save the potion use. Check the tester with /circe status.");
    }
    await finishConsumption(actor);
    await roll.toMessage({
        speaker: speaker(actor),
        flavor: "✓ Minor healing potion used. Recovered " + (newHp - value) + " HP. Now at " + newHp + "/" + max + " HP.",
    });
}

async function drinkCharacterPotion(actor) {
    const potions = testPotions(actor).filter(p => p.quantity > 0 && p.uses?.value > 0);
    if (!potions.length) {
        await say(escapeChat(actor.name + " has no minor healing potion available."), actor);
        return;
    }
    const inCombat = game.combats.some(c => c.started && c.combatants.some(combatant => combatant.actor?.id === actor.id));
    if (inCombat) {
        await say("Use the potion from your character sheet in combat so Foundry can handle action economy.",actor);
        return;
    }
    const unable = ["unconscious","paralyzed","petrified","sickened"].some(c=>actor.hasCondition(c));
    if (actor.system.attributes.hp.value <= 0 || unable) {
        await say("Your character is currently unable to drink a potion.",actor);
        return;
    }
    const potion = potions.find(p=>p.isHeld);
    if (!potion) {
        await say("Draw a minor healing potion from your inventory first, then retry.",actor);
        return;
    }
    if (typeof potion.consume !== "function") throw new Error("This Foundry version requires using the potion from the inventory.");
    await potion.consume();
    await say("✓ Used the potion through PF2e. Apply the healing roll to your character using Foundry's chat card.",actor);
}

async function finishConsumption(actor) {
    const itemId = actor.getFlag(MODULE_ID, "spentPotion");
    const potion = itemId ? actor.items.get(itemId) : undefined;
    if (!potion) return;
    if (!testPotions(actor).includes(potion) || potion.quantity !== 1) {
        throw new Error("The spent potion changed in the inventory. Check the potion tester’s sheet.");
    }
    const removed = await potion.delete();
    if (!removed || actor.items.has(itemId)) {
        throw new Error("The healing was saved. Type /circe status to retry removing the spent potion.");
    }
}

function speaker(actor) {
    return actor?.type === "character" ? { alias: "Circe" } : CONFIG.ChatMessage.documentClass.getSpeaker({ actor, alias: "Circe" });
}

async function say(content, actor) {
    await CONFIG.ChatMessage.documentClass.create({ speaker: speaker(actor), content });
}
