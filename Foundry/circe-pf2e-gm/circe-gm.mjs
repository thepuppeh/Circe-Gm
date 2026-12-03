const MODULE_ID = "circe-pf2e-gm";
const MODULE_VERSION = "9.5.0";
const LEGACY_MODULE_ID = "circe-pf2e-test";
const ACTOR_NAME = "Circe Potion Tester";
const POTION_SLUG = "healing-potion-minor";
const POTION_NAME = "Healing Potion (Minor)";
let busy = false;
const AI_MODEL_SETTINGS = {
    narration: {name:"Narration model", default:"circe-rp"},
    planner: {name:"Action planning model", default:"qwen3:8b"},
    memory: {name:"Memory extraction model", default:"qwen3:8b"},
};
const MODEL_STATUS = /^\(\s*(?:models|model status)\s*\)$/i;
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
    game.settings.register(MODULE_ID, "rollHandling", {
        name: "Roll Handling", scope: "world", config: true, type: String, default: "confirm",
        choices: {automatic: "Automatic", confirm: "Confirm", manual: "Manual"},
    });
    for (const [role, setting] of Object.entries(AI_MODEL_SETTINGS)) {
        game.settings.register(MODULE_ID, "model_" + role, {
            ...setting, scope:"world", config:false, type:String,
        });
    }
    if (game.settings.registerMenu) registerModelMenu();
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

async function requestModelSettings(action, fields = {}) {
    const response = await fetch("http://127.0.0.1:38765/tester", {
        method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({action,...fields}), signal:AbortSignal.timeout(30000),
    });
    if (!response.ok) throw new Error("The Circe bridge could not load Ollama models.");
    const result = await response.json();
    if (result.error) throw new Error(result.error);
    return result;
}

function modelSettings() {
    return Object.fromEntries(Object.keys(AI_MODEL_SETTINGS).map(role =>
        [role, game.settings.get(MODULE_ID, "model_" + role)]));
}

function fillModelChoices(select, catalog, role, saved) {
    const normalize = name => {
        const value = String(name ?? "").trim().toLowerCase();
        return value.split("/").at(-1).includes(":") ? value : value + ":latest";
    };
    const defaultName = catalog.defaults[role];
    const defaultInstalled = catalog.compatible.some(name => normalize(name) === normalize(defaultName));
    select.replaceChildren(new Option("Default (" + defaultName + (defaultInstalled ? ")" : ", unavailable)"), ""));
    const available = catalog.compatible.find(name => normalize(name) === normalize(saved));
    for (const name of catalog.compatible) select.add(new Option(name, name));
    if (saved && !available && normalize(saved) !== normalize(defaultName)) {
        const unavailable = new Option(saved + " (unavailable)", saved);
        unavailable.disabled = true;
        select.add(unavailable);
        select.value = saved;
    } else {
        select.value = normalize(saved) === normalize(defaultName) ? "" : available ?? "";
    }
}

function registerModelMenu() {
    class ModelSettingsDialog extends foundry.applications.api.DialogV2 {
        constructor() {
            super({
                window:{title:"Circe Ollama Models"},
                form:{closeOnSubmit:false},
                buttons:[
                    {action:"save", label:"Save", default:true, disabled:true,
                        callback:(_event, _button, dialog) => dialog.saveModels()},
                    {action:"cancel", label:"Cancel", callback:(_event, _button, dialog) => dialog.close()},
                ],
            });
        }

        async _renderHTML(context, options) {
            const form = await super._renderHTML(context, options);
            const content = document.createElement("section");
            content.className = "standard-form";
            content.innerHTML = Object.entries(AI_MODEL_SETTINGS).map(([role, setting]) =>
                '<div class="form-group"><label for="circe-model-' + role + '">' + setting.name +
                '</label><select name="' + role + '" id="circe-model-' + role + '" disabled></select></div>'
            ).join("") + '<button type="button" class="circe-refresh-models">Refresh models</button><p role="status"></p>';
            form.prepend(content);
            const refresh = content.querySelector(".circe-refresh-models");
            refresh.addEventListener("click", () => void this.refreshModels(form, true));
            content.addEventListener("change", () => this.updateSave(form));
            void this.refreshModels(form, false);
            return form;
        }

        updateSave(form) {
            form.querySelector('[data-action="save"]').disabled =
                [...form.querySelectorAll("select")].some(select => select.disabled || select.selectedOptions[0]?.disabled);
        }

        async refreshModels(form, refresh) {
            const selects = [...form.querySelectorAll("select")];
            const previous = modelSettings();
            if (refresh) for (const select of selects) {
                if (select.options.length) previous[select.name] = select.value;
            }
            const button = form.querySelector(".circe-refresh-models");
            const status = form.querySelector('[role="status"]');
            button.disabled = true;
            selects.forEach(select => { select.disabled = true; });
            this.updateSave(form);
            status.textContent = "Reading installed Ollama models…";
            try {
                const catalog = await requestModelSettings("model-catalog", {refresh});
                for (const select of selects) {
                    fillModelChoices(select, catalog, select.name, previous[select.name]);
                    select.disabled = false;
                }
                const hasMissing = selects.some(select => select.selectedOptions[0]?.disabled);
                status.textContent = hasMissing ? "Choose a replacement for any unavailable model. Gameplay uses the role default."
                    : catalog.compatible.length ? "Choose an installed model or use a role default." : "Ollama reports no installed text models.";
            } catch (error) {
                status.textContent = "Could not read models. Verify the Circe bridge and Ollama are running, then refresh. " + error.message;
            } finally {
                button.disabled = false;
                this.updateSave(form);
            }
        }

        async saveModels() {
            const form = this.element.querySelector("form");
            const controls = [...form.querySelectorAll("select, .circe-refresh-models")];
            const choices = Object.fromEntries([...form.querySelectorAll("select")].map(select => [select.name, select.value]));
            controls.forEach(control => { control.disabled = true; });
            try {
                const result = await requestModelSettings("model-validate", {models:choices});
                for (const [role, value] of Object.entries(result.models)) {
                    await game.settings.set(MODULE_ID, "model_" + role, value);
                }
                await this.close();
            } catch (error) {
                form.querySelector('[role="status"]').textContent = error.message;
            } finally {
                controls.forEach(control => { control.disabled = false; });
            }
        }
    }
    game.settings.registerMenu(MODULE_ID, "ollamaModels", {
        name:"Ollama models", label:"Configure Ollama models", icon:"fas fa-brain",
        hint:"Choose the narration, action planning, and memory extraction models for this world.",
        type:ModelSettingsDialog, restricted:true,
    });
}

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
                        queueCirceChat(() => command.fn.call(this, text, match));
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
            if (MODEL_STATUS.test(text)) {
                queueCirceChat(() => sendToPython("model-status"));
                return;
            }
            queueCirceChat(() => runCommand(async () => {
                await sayPlayer(text);
                await sendToPython("gm",text);
            }));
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
    CHAT_COMMANDS[MODULE_ID + "-cancel-check"] = {
        rgx: /^\/circe\s+cancel-check\s*$/i,
        fn() {
            if (game.user.isGM && game.users.activeGM?.id === game.user.id) {
                if (pendingManualCheck) pendingManualCheck(null);
                else ui.notifications.info("No manual Circe check is pending.");
            }
            return false;
        },
    };
    CHAT_COMMANDS[MODULE_ID + "-gm"] = {
        rgx: /^\/circe\s+([\s\S]+)$/i,
        async fn(_command, match) {
            if (MODEL_STATUS.test(match[1].trim())) {
                await sendToPython("model-status");
                return false;
            }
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

function queueCirceChat(command) {
    // Foundry clears the submitting editor after processMessage returns.
    // A roll or chat document can rerender that editor while a command waits.
    setTimeout(async () => {
        try {
            await command();
        } catch (error) {
            ui.notifications.error(error.message);
            console.error(error);
        }
    }, 0);
}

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
    const mod = [s.check?.mod, s.check?.totalModifier, s.mod, s.totalModifier, s.value].map(number).find(v => v !== undefined);
    return { mod, rank: number(s.rank ?? s.proficiency?.rank), dc: number(s.dc?.value ?? (typeof s.dc === "number" ? s.dc : undefined)) };
}
const STATISTIC_ALIASES = {
    acr:"acrobatics", arc:"arcana", ath:"athletics", cra:"crafting", dec:"deception", dip:"diplomacy",
    itm:"intimidation", med:"medicine", nat:"nature", occ:"occultism", prf:"performance", rel:"religion",
    soc:"society", ste:"stealth", sur:"survival", thi:"thievery", prc:"perception", per:"perception",
};

function statisticSlug(value) {
    const slug = typeof value === "string" ? value.trim().toLowerCase().replace(/[\s_]+/g, "-") : "";
    return STATISTIC_ALIASES[slug] ?? slug;
}

function skillEntries(actor) {
    const source = actor.skills ?? actor.system?.skills ?? {};
    return typeof source.entries === "function" ? [...source.entries()] : Object.entries(source);
}

function nativeStatistic(actor, requested) {
    const slug = statisticSlug(requested);
    const entries = skillEntries(actor);
    const aliasKeys = Object.keys(STATISTIC_ALIASES).filter(key => STATISTIC_ALIASES[key] === slug);
    for (const key of [slug, ...aliasKeys]) {
        const found = actor.getStatistic?.(key);
        if (found) return found;
    }
    if (slug === "perception") return actor.perception ?? actor.system?.attributes?.perception;
    return entries.find(([key, stat]) => statisticSlug(stat?.slug ?? key) === slug)?.[1];
}
const CHECK_DEGREES = ["critical failure", "failure", "success", "critical success"];

function basicCheckDegree(die, total, dc) {
    const margin = total - dc;
    const degree = margin >= 10 ? 3 : margin >= 0 ? 2 : margin <= -10 ? 0 : 1;
    return CHECK_DEGREES[Math.max(0, Math.min(3, degree + Number(die === 20) - Number(die === 1)))];
}

async function nativeSkillCheck(actor, plan) {
    if (actor.type !== "character" || !/^[a-z0-9][a-z0-9-]{0,63}$/.test(plan.statistic) ||
        ![10, 15, 20, 30, 40].includes(plan.dc) || !["public", "secret"].includes(plan.visibility)) {
        throw new Error("Circe received an invalid PF2e skill check.");
    }
    const statistic = nativeStatistic(actor, plan.statistic);
    const check = typeof statistic?.roll === "function" ? statistic : statistic?.check;
    if (typeof check?.roll !== "function") throw new Error("This character has no native statistic for the requested check.");
    const roll = await check.roll({dc:{value:plan.dc}, skipDialog:true, createMessage:false,
        extraRollOptions:plan.roll_option === "action:climb" ? ["action:climb"] : [],
        rollMode:plan.visibility === "secret" ? "blindroll" : "publicroll",
        messageMode:plan.visibility === "secret" ? "blind" : "public"});
    return roll ? nativeCheckResult(roll, plan, true) : null;
}

function nativeCheckResult(roll, plan, nativeDC) {
    const dice = roll.dice?.filter(term => term.faces === 20) ?? [];
    const results = dice.length === 1 ? dice[0].results.filter(result => result.active !== false && !result.discarded) : [];
    const die = results.length === 1 ? results[0].result : undefined;
    if (!Number.isInteger(die) || die < 1 || die > 20 || !Number.isInteger(roll.total)) {
        throw new Error("Foundry did not return a usable native d20 check.");
    }
    const native = nativeDC ? (roll.degreeOfSuccess ?? roll.options?.degreeOfSuccess) : undefined;
    const degree = Number.isInteger(native) ? CHECK_DEGREES[native] :
        CHECK_DEGREES.includes(native) ? native : undefined;
    return {statistic:plan.statistic, dc:plan.dc, die, total:roll.total, modifier:roll.total-die,
        degree:degree ?? basicCheckDegree(die, roll.total, plan.dc), source:degree ? "native" : "basic"};
}

let pendingManualCheck = null;
function waitForManualCheck(actor, plan) {
    const secret = plan.visibility === "secret";
    const recipients = game.users.filter(user => user.isGM).map(user => user.id);
    const matches = (message, authorId) => {
        const context = message.flags?.pf2e?.context;
        return authorId === game.user.id &&
            context?.origin?.actor === actor.uuid && message.speaker?.actor === actor.id &&
            ["skill-check", "perception-check"].includes(context.type) && !context.isReroll &&
            Array.isArray(context.options) && context.options.includes("check:statistic:" + plan.statistic) &&
            (context.dc == null || context.dc.value === plan.dc) &&
            message.rolls?.length === 1 && !message.rolls[0].isReroll;
    };
    return new Promise(resolve => {
        const finish = result => {
            if (pendingManualCheck !== finish) return;
            pendingManualCheck = null;
            clearTimeout(timer);
            Hooks.off("preCreateChatMessage", before);
            Hooks.off("createChatMessage", after);
            resolve(result);
        };
        const before = Hooks.on("preCreateChatMessage", (message, _data, _options, authorId) => {
            if (secret && matches(message, authorId)) {
                if (!recipients.length) return false;
                try {
                    message.updateSource({whisper: recipients, blind: true});
                } catch {
                    ui.notifications.warn("Foundry could not make the requested roll secret.");
                    return false;
                }
            }
        });
        const after = Hooks.on("createChatMessage", (message, _options, authorId) => {
            if (!matches(message, authorId)) return;
            const privateRoll = message.blind || message.whisper?.length;
            if (secret ? (!message.blind || !message.whisper?.length ||
                !message.whisper.every(id => recipients.includes(id))) : privateRoll) return;
            let stillBound = false;
            try {
                stillBound = game.users.activeGM?.id === game.user.id && getActiveActor().uuid === actor.uuid;
            } catch {
                // The actor may have been deleted or unbound while the check was pending.
            }
            if (!stillBound) {
                ui.notifications.warn("The active character or GM changed. Repeat your action.");
                finish(null);
                return;
            }
            try {
                finish(nativeCheckResult(message.rolls[0], plan, message.flags.pf2e.context.dc != null));
            } catch (error) {
                ui.notifications.warn(error.message);
            }
        });
        const timer = setTimeout(() => {
            ui.notifications.warn("The Circe check expired. Repeat your action to try again.");
            finish(null);
        }, 175000);
        pendingManualCheck = finish;
        const label = nativeStatistic(actor, plan.statistic)?.label ?? plan.statistic;
        ui.notifications.info("Roll " + label + " on the bound character sheet" +
            (secret ? "" : " using Public Roll") + ", or enter /circe cancel-check.");
    });
}

async function confirmSkillCheck(actor, plan) {
    const secret = plan.visibility === "secret";
    const label = nativeStatistic(actor, plan.statistic)?.label ?? plan.statistic;
    return foundry.applications.api.DialogV2.confirm({
        window:{title:"Circe PF2e check"},
        content:secret ? "<p>Continue with a secret PF2e check?</p>" :
            "<p>Roll " + escapeChat(label) + " against DC " + plan.dc + "?</p><p>" + escapeChat(plan.reason ?? "") + "</p>",
        rejectClose:false,
    });
}

async function reportSkillCheck(actor, plan, result) {
    const label = nativeStatistic(actor, plan.statistic)?.label ?? plan.statistic;
    const mod = result.modifier >= 0 ? "+" + result.modifier : String(result.modifier);
    const content = formatChat("Verified PF2e " + label + " check\n" +
        "d20 " + result.die + ", modifier " + mod + ", total " + result.total + ", DC " + result.dc +
        "\n**" + result.degree + "**");
    if (plan.visibility === "secret") {
        const recipients = game.users.filter(user => user.isGM).map(user => user.id);
        if (!recipients.length) throw new Error("No GM is available to receive the secret check.");
        await CONFIG.ChatMessage.documentClass.create({content, whisper:recipients,
            speaker:{actor:actor.id,alias:"Circe (secret check)"}});
    } else {
        await say(content, actor);
    }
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
        attributes: attributesOf(actor), ac: number(attr.ac?.value), perception: statInfo(nativeStatistic(actor,"perception")),
        hp: {current:number(hp.value),max:number(hp.max),temp:number(hp.temp),voidHealing:scalar(hp.negativeHealing)},
        speeds: {land:number(attr.speed?.total ?? attr.speed?.value),other:(attr.speed?.otherSpeeds ?? []).map(s=>({type:s.type,value:number(s.total ?? s.value)}))},
        skills: Object.fromEntries(skillEntries(actor).map(([key,value]) => {
            const slug = statisticSlug(value?.slug ?? key);
            return [slug, statInfo(nativeStatistic(actor,slug) ?? value)];
        })),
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
    const actor = action === "model-status" ? null : getActiveActor();
    const snapshot = actor ? testerSnapshot(actor) : {};
    const history = action === "gm" ? (actor.getFlag(MODULE_ID, "dialogue") ?? actor.flags?.[LEGACY_MODULE_ID]?.dialogue ?? []) : undefined;
    const url = "http://127.0.0.1:38765/tester";
    const campaign = game.world?.id;
    const autoArtwork = game.settings.get(MODULE_ID, "automaticArtwork");
    const artwork = Object.fromEntries(Object.keys(ARTWORK_SETTINGS).map(key =>
        [key, game.settings.get(MODULE_ID, "artwork_" + key)]));
    const models = modelSettings();
    let response;
    try {
        response = await fetch(url, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ...snapshot, campaign, actor_uuid:actor?.uuid, skillChecks:actor?.type === "character",
                inCombat: game.combat?.started === true,
                clientVersion:MODULE_VERSION, action, text, history,
                autoArtwork, artwork, artworkAsync:true, models }),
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
    let request = await response.json();
    if (action === "model-status" && typeof request.text === "string") {
        await say(formatChat(request.text), actor);
        return;
    }
    if (action === "gm") {
        if (request.action === "check") {
            const offered = request;
            const started = Date.now();
            let result;
            try {
                const mode = game.settings.get(MODULE_ID, "rollHandling");
                if (mode === "manual") result = await waitForManualCheck(actor, offered.check);
                else if (mode === "automatic" || await confirmSkillCheck(actor, offered.check)) {
                    if (Date.now() - started > 175000 || getActiveActor().uuid !== actor.uuid) {
                        throw new Error("The check expired or the active character changed. Repeat your action.");
                    }
                    result = await nativeSkillCheck(actor, offered.check);
                }
            } catch (error) {
                ui.notifications.warn(error.message);
            }
            const next = await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},
                body:JSON.stringify({...testerSnapshot(actor),campaign,actor_uuid:actor.uuid,action:"check-result",
                    check_id:offered.check_id,result,cancelled:!result}),
                signal:AbortSignal.timeout(190000)});
            if (!next.ok) throw new Error("The bridge could not receive the Foundry check.");
            request = {...await next.json(), history_player:offered.history_player ?? text,
                ooc_replies:offered.ooc_replies};
            if (result && request.setting !== true) {
                if (offered.check.retry_seconds === 6) await game.time.advance(6);
                await reportSkillCheck(actor, offered.check, result);
            }
        }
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
