// SPDX-License-Identifier: AGPL-3.0-only
import {clockSnapshot,registerClock} from "./campaign-clock.mjs";
import {installGameplayHub} from "./gameplay-hub.mjs";
import { requestGMIntervention } from "./gm-intervention.mjs";
import { bindEncounterResolution } from "./encounter-resolution-ui.mjs";
import {executeInventory, inventoryReceipt, inventoryRecovery, inventorySnapshot, inventoryWriteActive, parseInventoryCommand, planInventory} from "./inventory.mjs";
import {formatCurrency, merchandisePrice} from "./currency.mjs";
import {merchantWindowClass} from "./merchant-window.mjs";
import {eligibleMerchandise} from "./merchant-stock.mjs";
import {encounterCandidates, encounterScene, encounterSnapshot, observeEncounter, prepareEncounter, viewedEncounter} from "./combat.mjs";

const MODULE_ID = "circe-pf2e-gm";
const MODULE_VERSION = "9.29.0";
const LEGACY_MODULE_ID = "circe-pf2e-test";
const ACTOR_NAME = "Circe Potion Tester";
const POTION_SLUG = "healing-potion-minor";
const POTION_NAME = "Healing Potion (Minor)";
let busy = false;
let shopWindow;
const displayedMerchandise = new Map();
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
    registerClock();
    game.keybindings?.register(MODULE_ID,"merchantWindow",{
        name:"Open the current Circe shop", editable:[{key:"KeyM",modifiers:["Shift"]}],
        onDown:() => {
            if (game.user.id !== game.users.activeGM?.id) return false;
            void runCommand(reopenShop);
            return true;
        },
    });
    game.settings.register(MODULE_ID, "playerActorId", {
        name: "Circe player actor",
        scope: "world",
        config: false,
        type: String,
        default: "",
    });
    game.settings.register(MODULE_ID,"directChat",{name:"Direct Circe chat",scope:"world",config:true,type:Boolean,default:true});
    game.settings.register(MODULE_ID,"chatInterpretation",{
        name:"Chat Interpretation Mode",scope:"world",config:true,type:String,default:"automatic",
        choices:{automatic:"Automatic",structured:"Structured RP"},
    });
    game.settings.register(MODULE_ID, "retrievalBackend", {
        name:"Memory retrieval backend", scope:"world", config:true, type:String, default:"sqlite",
        choices:{sqlite:"SQLite", lancedb:"LanceDB semantic index"},
        hint:"LanceDB uses a local derived event index. Circe uses SQLite while the index is unavailable.",
    });
    game.settings.register(MODULE_ID, "narrationReview", {
        name:"Review narration for continuity", hint:"Also review scenes with campaign memory when no native clock snapshot is available.",
        scope:"world", config:true, type:Boolean, default:false,
    });
    game.settings.register(MODULE_ID,"combatSuggestions",{
        name:"Suggest encounters from narration", scope:"world", config:true, type:Boolean, default:true,
        hint:"Offer the active GM an encounter when Circe identifies a clash with known NPCs on this scene. The GM confirms, and Foundry handles initiative.",
    });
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
    game.settings.register(MODULE_ID,"publicHouseRules",{
        name:"Player-visible house rules",hint:"One rule per line. Circe can cite these in read-only rules answers.",
        scope:"world",config:true,type:String,default:"",
    });
    game.settings.register(MODULE_ID,"ruleChallenges",{
        name:"Established check challenges (JSON)",hint:"GM-authored challenge records. See the rules adjudication guide.",
        scope:"world",config:true,type:String,default:"",
    });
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
    guardConsumableRolls();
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
                const nativeRP = /^\/(?:me|emote|ic)\s+([\s\S]+)$/i.exec(text);
                const result = await originalProcessMessage.call(this,text,...args);
                if (result !== false && nativeRP && game.settings.get(MODULE_ID,"directChat") &&
                    game.settings.get(MODULE_ID,"chatInterpretation") === "structured" &&
                    game.users.activeGM?.id === game.user.id) {
                    queueCirceChat(() => sendToPython("gm",nativeRP[1],null,true));
                }
                return result;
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
    if (game.user.isActiveGM) {
        // Only redeliver confirmed receipts at startup. Uncertain actions are
        // reviewed when the GM next opens the inventory path.
        try {
            const actor=getActiveActor(), campaign=game.world.id, url="http://127.0.0.1:38765/tester";
            if (Object.keys(actor.getFlag(MODULE_ID,"inventoryJournal") ?? {}).length)
                void inventoryBridgeRequest(url,campaign,actor,undefined,"inventory-status").then(({open_id:id})=>{
                    const entry=actor.getFlag(MODULE_ID,"inventoryJournal")?.[id];
                    if (inventoryRecovery(entry)==="receipt") return deliverInventoryReceipt(url,campaign,actor,id,entry);
                }).catch(error=>console.warn("Circe inventory reconnect",error));
        } catch { /* No player character is bound yet. */ }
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
    CHAT_COMMANDS[MODULE_ID + "-appearance"] = {
        rgx: /^\/circe\s+appearance(?:\s+([\s\S]+))?$/i,
        async fn(_command,match) {
            await runCommand(async () => {
                const actor = getActiveActor();
                if (!match[1]) {
                    await say(formatChat(actor.getFlag(MODULE_ID,"appearance") || "No custom appearance recorded."),actor);
                    return;
                }
                await actor.setFlag(MODULE_ID,"appearance",
                    match[1].trim().toLowerCase() === "clear" ? "" : match[1].trim().slice(0,1200));
                ui.notifications.info("Character appearance updated.");
            });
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

function guardConsumableRolls() {
    const locked = message => Boolean(message?.flags?.[MODULE_ID]?.consumableRoll);
    const hideButtons = (message, html) => {
        const element = html?.querySelectorAll ? html : html?.[0];
        if (locked(message)) element?.querySelectorAll(".damage-application, [data-action='applyDamage']").forEach(button => button.remove());
    };
    Hooks.on?.("renderChatMessageHTML", hideButtons);
    Hooks.on?.("renderChatMessage", hideButtons);
    const prototype = ui.chat?.constructor?.prototype;
    const original = prototype?._getEntryContextOptions;
    if (typeof original !== "function") return;
    prototype._getEntryContextOptions = function(...args) {
        return original.apply(this,args).map(option => {
            if (!/^PF2E\.DamageButton\.(Full|Half|Double|Triple|Healing)Context$/.test(option.label)) return option;
            const isLocked = element => locked(game.messages.get(element.dataset.messageId));
            return {...option, visible:element => !isLocked(element) && option.visible(element),
                onClick:(event,element) => {if (!isLocked(element)) return option.onClick(event,element);}};
        });
    };
}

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
        ui.notifications.warn("Run Circe actions from the active GM session.");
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
        Hooks.callAll("circe.hubContext");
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
const DC_DEFENSES = ["fortitude", "reflex", "will", "perception", "stealth"];
const CHECK_ACTION_OPTIONS = new Set(["climb", "balance", "seek", "lie", "make-an-impression", "request",
    "recall-knowledge", "disable-a-device"].map(action => "action:" + action));
const DC_BASES = new Set(["established challenge DC", "GM-adjudicated challenge-level DC",
    "Foundry target statistic DC", "GM-adjudicated simple DC"]);

function targetDC(actor, key) {
    return (actor?.saves?.[key] ?? nativeStatistic(actor, key))?.dc?.value;
}

function adjudicationTargets(scene, actor) {
    return (scene?.tokens?.contents ?? []).filter(token => !token.hidden && token.actor &&
        token.actor.uuid !== actor?.uuid && (token.actor.type === "npc" || token.actor.type === "character"))
        .slice(0,40).map(token => ({
            id:token.uuid, name:token.name, dcs:Object.fromEntries(DC_DEFENSES.map(key => [key,targetDC(token.actor,key)])),
        }));
}

function ruleChallenges(scene) {
    const raw = game.settings.get(MODULE_ID,"ruleChallenges");
    if (typeof raw !== "string" || raw.length > 20000) return [];
    try {
        const entries = JSON.parse(raw);
        return Array.isArray(entries) ? entries.filter(entry => entry?.scene === scene?.id &&
            typeof entry.name === "string" && entry.name.length <= 120).slice(0,40) : [];
    } catch (error) {
        if (raw.trim()) console.warn("Circe rules: invalid established challenge configuration", error.message);
        return [];
    }
}

function currentCheckTarget(actor, plan) {
    if (!plan.native_target) return null;
    const {id,statistic} = plan.native_target;
    const scene = encounterScene(game);
    const token = scene?.tokens?.contents?.find(item => item.uuid === id);
    if (!DC_DEFENSES.includes(statistic) || !token?.actor || token.hidden || token.actor.uuid === actor.uuid
            || targetDC(token.actor,statistic) !== plan.dc) {
        throw new Error("The Foundry target or its DC changed. Review the unresolved attempt before rolling.");
    }
    // PF2e selects the active token from the supplied Actor. Verify the
    // selected token is the same one used when the bridge offered the DC.
    const nativeToken = token.actor.getActiveTokens(true,true).find(candidate =>
        candidate.actor?.isOfType("army","creature","hazard"));
    if (nativeToken?.uuid !== token.uuid) {
        throw new Error("Foundry cannot bind this roll to the selected target token. Use the native action instead.");
    }
    return token.actor;
}

const CHECK_DEGREES = ["critical failure", "failure", "success", "critical success"];

function basicCheckDegree(die, total, dc) {
    const margin = total - dc;
    const degree = margin >= 10 ? 3 : margin >= 0 ? 2 : margin <= -10 ? 0 : 1;
    return CHECK_DEGREES[Math.max(0, Math.min(3, degree + Number(die === 20) - Number(die === 1)))];
}

async function nativeSkillCheck(actor, plan) {
    if (actor.type !== "character" || !/^[a-z0-9][a-z0-9-]{0,63}$/.test(plan.statistic) ||
        !(DC_BASES.has(plan.dc_basis) ? Number.isInteger(plan.dc) && plan.dc >= 1 && plan.dc <= 100
            : [10, 15, 20, 30, 40].includes(plan.dc)) || !["public", "secret"].includes(plan.visibility)) {
        throw new Error("Circe received an invalid PF2e skill check.");
    }
    const statistic = nativeStatistic(actor, plan.statistic);
    const check = typeof statistic?.roll === "function" ? statistic : statistic?.check;
    if (typeof check?.roll !== "function") throw new Error("This character has no native statistic for the requested check.");
    const target = currentCheckTarget(actor,plan);
    const dc = target ? {value:plan.dc,slug:plan.native_target.statistic} : {value:plan.dc};
    const roll = await check.roll({dc, skipDialog:true, createMessage:false,
        ...(target ? {target} : {}),
        extraRollOptions:CHECK_ACTION_OPTIONS.has(plan.roll_option) ? [plan.roll_option] : [],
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
                currentCheckTarget(actor,plan);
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
            "<p>Roll " + escapeChat(label) + " against DC " + plan.dc + "?</p><p>" +
            escapeChat([plan.dc_basis, plan.reason].filter(Boolean).join(" · ")) + "</p>",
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
    const inventory = items.filter(i => ["ammo","armor","backpack","consumable","equipment","shield","treasure","weapon","kit"].includes(i.type)).slice(0,120).map(i => ({
        id: i.id, name: i.name, type: i.type, quantity: number(i.quantity ?? i.system.quantity) ?? 1,
        carry: scalar(i.system.equipped?.carryType), invested: scalar(i.system.equipped?.invested),
        category: scalar(i.system.category), uses: number(i.system.uses?.value),
        priceCp: number(i.price?.value?.copperValue), pricePer: number(i.price?.per),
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
    const biography = details.biography ?? {};
    const prose = value => typeof value === "string" ? chatInputText(value).slice(0,1200) : undefined;
    const worn = items.filter(item => item.system.equipped?.carryType === "worn" &&
        (item.type === "armor" && item.isEquipped || ["clothing","worn"].includes(item.system.usage?.type) && item.isEquipped))
        .map(item => item.name).slice(0,24);
    const hp = attr.hp ?? {};
    return {
        name: actor.name, type: actor.type, level: number(actor.level ?? details.level?.value),
        ancestry: namesOf(actor,"ancestry")[0], heritage: namesOf(actor,"heritage")[0],
        background: namesOf(actor,"background")[0], class: namesOf(actor,"class")[0],
        deity: namesOf(actor,"deity")[0], gender: scalar(details.gender), age: scalar(details.age),
        ethnicity: scalar(details.ethnicity), nationality: scalar(details.nationality),
        pronouns: scalar(details.pronouns),
        appearance: prose(actor.getFlag?.(MODULE_ID,"appearance")) || prose(biography.appearance ?? details.appearance),
        publicBiography: prose(biography.public),
        worn,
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
        ...(c.heritage ? ["Heritage: " + c.heritage] : []),
        ...(c.pronouns ? ["Pronouns: " + c.pronouns] : []),
        ...(c.appearance ? ["Appearance: " + c.appearance] : []),
        ...(c.worn.length ? ["Wearing: " + c.worn.join(", ")] : []),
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

async function inventoryBridgeRequest(url, campaign, actor, id, action, receipt, traceParent) {
    const response = await fetch(url,{method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({...testerSnapshot(actor), campaign, actor_uuid:actor.uuid,
            action, transaction_id:id, receipt, trace_parent:traceParent}), signal:AbortSignal.timeout(10000)});
    if (!response.ok) throw new Error("Circe could not contact the inventory ledger.");
    return response.json();
}

function reportNativeOutcome(url, campaign, actor, traceParent, kind, result) {
    if (!traceParent) return;
    void fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({...testerSnapshot(actor),campaign,actor_uuid:actor.uuid,action:"native-outcome",
            trace_parent:traceParent,kind,result}),signal:AbortSignal.timeout(5000)}).catch(() => {});
}

async function deliverInventoryReceipt(url, campaign, actor, id, entry, traceParent) {
    const answer=await inventoryBridgeRequest(url,campaign,actor,id,"inventory-receipt",entry.receipt,traceParent);
    if (!answer?.recorded) throw new Error(answer?.error ?? "The campaign ledger did not acknowledge the receipt.");
    return answer.text;
}

async function postInventoryReceipt(url, campaign, actor, id, entry, traceParent) {
    try {
        return await deliverInventoryReceipt(url,campaign,actor,id,entry,traceParent);
    } catch (error) {
        console.warn("Circe inventory receipt was not delivered", error);
        return "Foundry confirmed the transaction. Circe will sync the receipt when the ledger reconnects and inventory is used again.";
    }
}

async function settleInventory(url,campaign,actor) {
    const {open_id:id}=await inventoryBridgeRequest(url,campaign,actor,undefined,"inventory-status");
    if (id===null) return true;
    if (typeof id!=="string") throw new Error("The inventory ledger is unavailable. Try again after reconnecting.");
    const entry=actor.getFlag(MODULE_ID,"inventoryJournal")?.[id];
    switch (inventoryRecovery(entry)) {
        case "receipt":
            await deliverInventoryReceipt(url,campaign,actor,id,entry);
            return true;
        case "close":
            await closeInventoryWrite(url,campaign,actor,id,entry);
            return true;
        default:
            await reviewInventoryWrite(url,campaign,actor,id,entry?.receipt?.item ?? "interrupted inventory request");
            return false;
    }
}

async function runInventoryCommand(url, campaign, actor, command, traceParent, encounterLoot) {
    try {
        const receipt = await applyInventoryCommand(url,campaign,actor,command,traceParent,encounterLoot);
        reportNativeOutcome(url,campaign,actor,traceParent,command.kind,
            typeof receipt === "string" ? `Foundry verified receipt ${receipt}` : "No verified receipt was returned.");
        return receipt;
    } catch (error) {
        reportNativeOutcome(url,campaign,actor,traceParent,command.kind,error.message);
        throw error;
    }
}

const skippedInventoryReviews = new Set();

async function reviewInventoryWrite(url, campaign, actor, id, action) {
    if (skippedInventoryReviews.has(id)) {
        ui.notifications.warn("Inventory is held for GM review. Use (inventory-resolve " + id + ") when ready.");
        return;
    }
    const entry=actor.getFlag(MODULE_ID,"inventoryJournal")?.[id];
    const verified=entry?.confirmed?.length ? "Confirmed steps: " + entry.confirmed.join(", ") + ". " : "";
    const uncertain=entry?.issued ? "Last issued: " + entry.issued + ". " : "";
    const decision = await requestGMIntervention({
        key:id, category:"unverified", intent:"Resolve " + action + " for " + actor.name,
        reason:verified + uncertain + "Compare both Foundry inventories and affected currency or HP. Resume confirms your review. Skip dismisses this prompt and keeps the write on hold.",
    });
    if (decision === "intervention-resume") await reconcileInventoryWrite(url,campaign,actor,id);
    if (decision === "intervention-skip") skippedInventoryReviews.add(id);
}

async function closeInventoryWrite(url,campaign,actor,id,entry) {
    const result = await inventoryBridgeRequest(url,campaign,actor,id,"inventory-close");
    if (!result.closed) throw new Error(result.error ?? "The open request belongs to a different character.");
    const journal = actor.getFlag(MODULE_ID,"inventoryJournal") ?? {};
    if (journal[id]?.state !== "completed")
        await actor.setFlag(MODULE_ID,"inventoryJournal",{...journal,[id]:{...entry,state:"acknowledged"}});
    skippedInventoryReviews.delete(id);
}

async function reconcileInventoryWrite(url, campaign, actor, id) {
    if (inventoryWriteActive(actor)) throw new Error("Wait for the current inventory write before reviewing it.");
    const entry = actor.getFlag(MODULE_ID, "inventoryJournal")?.[id];
    if (entry?.state==="completed") return deliverInventoryReceipt(url,campaign,actor,id,entry);
    if (!await foundry.applications.api.DialogV2.confirm({window:{title:"Reconcile inventory transaction"},
        content:"<p>Confirm only after checking and reconciling both Foundry inventories and any affected currency or HP. This closes the interrupted request without reapplying it.</p>",
        rejectClose:false})) return;
    await closeInventoryWrite(url,campaign,actor,id,entry);
}

async function applyInventoryCommand(url, campaign, actor, command, traceParent, encounterLoot) {
    if (game.user.id !== game.users.activeGM?.id || !actor.isOwner) throw new Error("The active GM must confirm inventory changes.");
    if (inventoryWriteActive(actor)) throw new Error("An inventory write is still running.");
    const {kind, fields} = command;
    const combatBefore = combatView(actor);
    const journal = actor.getFlag(MODULE_ID, "inventoryJournal") ?? {};
    if (kind === "receipt" || kind === "inventory-resolve") {
        const id = fields[0];
        if (fields.length !== 1 || !/^[a-z0-9-]{16,64}$/i.test(id)) throw new Error("Supply a known transaction ID.");
        const entry = journal[id];
        if (kind === "receipt") {
            if (entry?.state !== "completed") throw new Error("No completed Foundry receipt has that ID.");
            return say(formatChat(await postInventoryReceipt(url,campaign,actor,id,entry)), actor);
        }
        return reconcileInventoryWrite(url,campaign,actor,id);
    }
    if (kind === "use" && game.combats?.some(combat => combat.started &&
        combat.combatants.some(combatant => combatant.actor?.id === actor.id))) {
        return say("Activate the item from the PF2e sheet in combat to handle the action cost.", actor);
    }
    if (combatBefore.state === "active" && combatBefore.participating) {
        return say("Use the native PF2e sheet for inventory changes during the encounter.", actor);
    }
    if (!await settleInventory(url,campaign,actor)) return;
    const latestJournal=actor.getFlag(MODULE_ID,"inventoryJournal") ?? {};
    const interrupted=Object.keys(latestJournal).find(id=>["pending","executing","review"].includes(latestJournal[id].state));
    if (interrupted) return reviewInventoryWrite(url,campaign,actor,interrupted,
        latestJournal[interrupted].receipt?.item ?? "interrupted inventory request");
    const plan = planInventory(actor, command, game.actors.contents,encounterLoot);
    const before = inventorySnapshot(plan);
    const receipt = inventoryReceipt(plan);
    if (command.expectedPrice !== undefined && receipt.price_cp !== command.expectedPrice) {
        throw new Error("The displayed price is out of date. Review the refreshed quote.");
    }
    const item = `${receipt.quantity} × ${receipt.item}`;
    const hp = before[0].hp;
    const details = [kind, item, receipt.source, receipt.target, receipt.replaced, receipt.price_cp ? formatCurrency(receipt.price_cp) : "",
        hp ? `Current HP ${hp.value}/${hp.max}` : ""].filter(Boolean).join(" · ");
    if (!await foundry.applications.api.DialogV2.confirm({window:{title:"Confirm PF2e inventory action"},
        content:`<p>${escapeChat(details)}</p>`, rejectClose:false})) return say("The inventory action was declined.", actor);
    if (command.authorize) await command.authorize();
    if (encounterChanged(combatBefore, actor)) throw new Error("The Foundry encounter changed. Review the action again.");
    const refreshed = planInventory(actor, command, game.actors.contents,encounterLoot);
    if (JSON.stringify(inventoryReceipt(refreshed)) !== JSON.stringify(receipt) || refreshed.item.id !== plan.item.id
        || refreshed.source.uuid !== plan.source.uuid || refreshed.target?.uuid !== plan.target?.uuid) {
        throw new Error("Inventory or price changed. Review a new quote.");
    }
    const id = foundry.utils.randomID(24);
    let entry;
    try {
        const claim = await inventoryBridgeRequest(url,campaign,actor,id,"inventory-begin",undefined,traceParent);
        if (!claim.claimed) return say(formatChat(claim.error ?? claim.text ?? "Inventory ledger is busy."),actor);
        if (encounterChanged(combatBefore, actor)) {
            await inventoryBridgeRequest(url,campaign,actor,id,"inventory-close",undefined,traceParent);
            return say("The Foundry encounter changed before the inventory action.", actor);
        }
        entry = await executeInventory(actor,id,refreshed,before,MODULE_ID);
        if (entry.state === "failed") {
            const result = await inventoryBridgeRequest(url,campaign,actor,id,"inventory-close",undefined,traceParent);
            if (!result.closed) throw new Error("The inventory ledger could not close the request.");
        }
    } catch (error) {
        console.error("Circe inventory", id, error);
        return reviewInventoryWrite(url,campaign,actor,id,item);
    }
    if (entry.state === "completed") {
        await say(formatChat(await postInventoryReceipt(url,campaign,actor,id,entry,traceParent)), actor);
        return id;
    }
    if (entry.state === "review") return reviewInventoryWrite(url,campaign,actor,id,item);
    return say("Foundry did not complete the inventory action. Review the sheet and try again.",actor);
}

bindEncounterResolution({loot:(source,item,qty,authorized)=>{
    const actor = getActiveActor();
    if (!actor || !authorized(actor)) throw Error("Bind an encounter participant and verify the source is still available.");
    return runInventoryCommand("http://127.0.0.1:38765/tester",game.world.id,actor,
        {kind:"loot",fields:[item,source.id,qty],authorize:()=>{
            if (!authorized(actor)) throw Error("The encounter loot is no longer available.");
        }},undefined,source);
}});

async function reportLiveInventory(actor) {
    const items = actor.items.contents.filter(item => item.isOfType("physical") && !item.isCurrency && item.quantity > 0);
    const coins = actor.inventory?.coins;
    const currency = formatCurrency(coins?.copperValue);
    const lines = [`${actor.name}'s live PF2e inventory`, `Currency: ${currency}`,
        ...(items.length ? items.map(item => `- ${item.name} × ${item.quantity}`) : ["No items carried."])];
    return say(formatChat(lines.join("\n")), actor);
}

const MERCHANT_SPECIALTIES = Object.freeze({
    outfitter: {staples:["torch","rope","backpack","bedroll","grappling-hook"],types:["backpack","equipment"]},
    smith: {staples:["dagger","longsword","spear","steel-shield"],types:["weapon","armor","shield"]},
    apothecary: {staples:["healing-potion-minor","antidote-lesser","antiplague-lesser"],types:["consumable"]},
});
const provisioningMerchants = new Map();

function merchantHash(value) {
    let hash = 2166136261;
    for (const char of value) hash = Math.imul(hash ^ char.codePointAt(0),16777619);
    return hash >>> 0;
}

async function generateMerchantItems(pack, profile, specialty, legacy=false) {
    const index = await pack.getIndex({fields:["system.slug","system.level.value","system.traits.rarity",
        "system.traits.value","system.category","system.group","system.stackGroup"]});
    const preferred = new Set([profile.context?.culture,profile.context?.resources,profile.context?.geography]
        .join(" ").toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? []);
    const score = entry => {
        const slug = entry.system?.slug;
        const traits = [...(entry.system?.traits?.value ?? []), ...(slug ?? "").split("-")];
        return (specialty.staples.includes(slug) ? 2 : 0) + Number(traits.some(trait => preferred.has(trait)));
    };
    const eligible = entry => eligibleMerchandise(entry,profile,specialty,legacy);
    const rank = entry => merchantHash(`${profile.seed}:${entry._id}`);
    const candidates = index.filter(eligible)
        .sort((left,right) => score(right)-score(left) || rank(left)-rank(right) || left._id.localeCompare(right._id));
    let budget = profile.stockBudgetCp;
    const items = [], lots = [], names = new Set(), slugs = new Set();
    for (const entry of candidates.slice(0,40)) {
        if (items.length >= Math.min(20,6 + 2 * profile.levelLimit) || budget <= 0) break;
        const source = await pack.getDocument(entry._id);
        const price = source?.price?.value?.copperValue;
        const slug = source?.slug ?? source?.system?.slug;
        if (!source?.isOfType("physical") || source.isCurrency || !eligible(source) ||
            !Number.isSafeInteger(price) || price < 1 || typeof source.name !== "string" ||
            !slug || slugs.has(slug) || names.has(source.name.toLowerCase())) continue;
        const per = source.price.per || 1;
        if (!Number.isSafeInteger(per) || per < 1) continue;
        const unit = Math.ceil(price / per);
        const quantity = Math.min(1 + rank(entry) % 6, Math.floor(budget / unit));
        if (quantity < 1) continue;
        const item = source.toObject();
        delete item._id;
        item.system.quantity = quantity;
        item.system.slug = slug;
        items.push(item);
        names.add(source.name.toLowerCase());
        slugs.add(slug);
        lots.push({compendiumId:entry._id,slug,quantity,priceCp:price,pricePer:per});
        budget -= quantity * unit;
    }
    if (!items.length) throw new Error("No validated compendium stock was found for this merchant.");
    let coin;
    for (const entry of index.filter(row => row.system?.slug === "gold-pieces" ||
            (row.type === "treasure" && row.system?.category === "coin") || row.system?.stackGroup === "coins")) {
        const candidate = await pack.getDocument(entry._id);
        if (candidate?.isCurrency && candidate.price?.value?.copperValue === 100) {
            coin = candidate;
            break;
        }
    }
    if (!coin) {
        throw new Error("The merchant purse could not be verified in the PF2e compendium.");
    }
    const purse = coin.toObject();
    delete purse._id;
    purse.system.quantity = profile.wealthGp;
    purse.system.slug = coin.slug ?? coin.system?.slug ?? "gold-pieces";
    return {items:[...items,purse],lots};
}

const canonicalActorIds = new Map();
const pendingActorFolders = new Map();

async function actorFolder(campaign, location, category) {
    const FolderDocument = CONFIG.Folder?.documentClass ?? globalThis.Folder;
    if (!FolderDocument || !game.folders) return undefined;
    const labels = [location?.region || "Unassigned region", location?.settlement || "Unassigned settlement", category];
    let parent = null;
    const path = [campaign];
    for (const label of labels) {
        path.push(label);
        const key = JSON.stringify(path);
        const name = String(label).slice(0,100);
        if (!pendingActorFolders.has(key)) {
            const existing = game.folders.contents.find(folder => folder.type === "Actor" &&
                folder.flags?.[MODULE_ID]?.organizationKey === key);
            pendingActorFolders.set(key, existing ? Promise.resolve(existing) : FolderDocument.create({
                name,type:"Actor",folder:parent,flags:{[MODULE_ID]:{organizationKey:key}},
            }));
        }
        try {
            const folder = await pendingActorFolders.get(key);
            if (!folder?.id) throw new Error("Foundry did not create an Actor folder.");
            parent = folder.id;
        } finally {
            pendingActorFolders.delete(key);
        }
    }
    return parent;
}

async function provisionMerchant(proposal, campaign) {
    const specialty = Object.hasOwn(MERCHANT_SPECIALTIES, proposal?.profile) ? MERCHANT_SPECIALTIES[proposal.profile] : null;
    if (!game.user?.isGM || (game.users?.activeGM && game.users.activeGM.id !== game.user.id) ||
        !campaign || !specialty || !Number.isSafeInteger(proposal.npc) || proposal.npc < 1 ||
        typeof proposal.name !== "string" || !proposal.name.trim() || proposal.name.length > 150) {
        throw new Error("The active GM could not verify the merchant profile.");
    }
    const key = `${campaign}:${proposal.npc}`;
    if (provisioningMerchants.has(key)) return provisioningMerchants.get(key);
    const operation = (async () => {
        const knownId = proposal.actorId || canonicalActorIds.get(key);
        const linked = knownId ? game.actors.get?.(knownId) : undefined;
        if (proposal.actorId && !linked) throw new Error("The linked Foundry merchant is missing. Restore the original Actor from a world backup.");
        const existing = linked ? [linked] : game.actors.contents.filter(actor =>
            actor.flags?.[MODULE_ID]?.merchantIdentity === key);
        if (existing.length > 1) throw new Error("More than one Foundry merchant is linked to this NPC.");
        const previous = existing[0];
        if (previous && (!previous.isMerchant || previous.flags?.[MODULE_ID]?.merchantIdentity !== key)) {
            throw new Error("The linked Foundry actor is not the expected PF2e Merchant.");
        }
        if (previous && previous.flags?.[MODULE_ID]?.provisionState !== "pending") {
            if (previous.id) canonicalActorIds.set(key,previous.id);
            return previous;
        }
        const profile = proposal.generation;
        if (profile?.version !== 1 || profile.specialization !== proposal.profile || !/^[a-f0-9]{16}$/.test(profile.seed) ||
            !Number.isInteger(profile.wealthGp) || profile.wealthGp < 1 || profile.wealthGp > 125 ||
            !Number.isInteger(profile.stockBudgetCp) || profile.stockBudgetCp < 1 || profile.stockBudgetCp > 18000 ||
            !Number.isInteger(profile.levelLimit) || profile.levelLimit < 0 || profile.levelLimit > 20 ||
            !Array.isArray(profile.rarity) || !profile.rarity.includes("common") ||
            profile.rarity.some(value => !["common","uncommon","rare"].includes(value))) {
            throw new Error("The merchant generation policy is invalid.");
        }
        const pack = game.packs.get("pf2e.equipment-srd");
        if (!pack) throw new Error("The PF2e equipment compendium is unavailable.");
        const legacy = Boolean(previous && !previous.flags?.[MODULE_ID]?.merchantProfile?.stockPolicy);
        const {items,lots} = await generateMerchantItems(pack,profile,specialty,legacy);
        if (previous && previous.flags?.[MODULE_ID]?.merchantProfile?.seed !== profile.seed) {
            throw new Error("The incomplete actor has a different opening stock seed.");
        }
        if (previous) {
            const opening = previous.flags[MODULE_ID].merchantProfile.initialLots;
            if (!Array.isArray(opening) || opening.length !== lots.length || !lots.every((lot,index) =>
                Object.keys(lot).every(key => lot[key] === opening[index]?.[key]))) {
                throw new Error("The equipment compendium now differs from this actor's opening manifest. Review the actor before retrying.");
            }
        }
        const folder = previous?.folder?.id ?? await actorFolder(campaign,
            proposal.location ?? profile.context,"Merchants");
        const portrait = typeof proposal.portrait === "string" &&
            /^art\/[a-zA-Z0-9_%./-]+\.png$/.test(proposal.portrait) && !proposal.portrait.split("/").includes("..")
                ? "http://127.0.0.1:38765/" + proposal.portrait : undefined;
        const flags = {merchantIdentity:key,merchantNpc:proposal.name,provisionState:"pending",linkPending:true,
            npcIdentity:{campaign,npc:proposal.npc,category:"merchant"},
            publicProfile:{occupation:String(proposal.publicProfile?.occupation ?? "").slice(0,150),
                shop:String(proposal.publicProfile?.shop ?? "").slice(0,150)},
            merchantProfile:{...profile,stockPolicy:2,compendium:"pf2e.equipment-srd",initialLots:lots}};
        const actor = previous ?? await CONFIG.Actor.documentClass.create({
            name: proposal.name,
            type: "loot",
            system: {lootSheetType:"Merchant",details:{description:
                [flags.publicProfile.occupation,flags.publicProfile.shop].filter(Boolean).map(escapeChat).join(" · ")}},
            folder, ...(portrait ? {img:portrait} : {}), ownership:{default:0},
            flags: {[MODULE_ID]:flags},
            items,
        });
        if (!actor?.isMerchant) throw new Error("Foundry did not verify the new merchant's native inventory.");
        const inventory = actor.items?.contents ?? actor.items;
        if (!Array.isArray(inventory)) throw new Error("Foundry did not return the merchant's embedded items.");
        const expected = new Map(items.map(item => [item.system.slug,item]));
        const actual = new Set();
        for (const item of inventory) {
            const slug = item.slug ?? item.system?.slug;
            const quantity = item.quantity ?? item.system?.quantity;
            if (actual.has(slug) || expected.get(slug)?.system.quantity !== quantity) {
                throw new Error("The incomplete merchant's inventory differs from its opening manifest. Review the actor before retrying.");
            }
            actual.add(slug);
        }
        const missing = items.filter(item => !actual.has(item.system.slug));
        if (missing.length) {
            if (!actor.createEmbeddedDocuments) throw new Error("Foundry did not persist all starting stock.");
            const created = await actor.createEmbeddedDocuments("Item",missing);
            if (created?.length !== missing.length || created.some(item =>
                expected.get(item.slug ?? item.system?.slug)?.system.quantity !== (item.quantity ?? item.system?.quantity))) {
                throw new Error("Foundry could not verify the recovered starting stock.");
            }
        }
        if (actor.setFlag) await actor.setFlag(MODULE_ID,"provisionState","ready");
        else actor.flags[MODULE_ID].provisionState = "ready";
        if (actor.id) canonicalActorIds.set(key,actor.id);
        return actor;
    })();
    provisioningMerchants.set(key, operation);
    try {
        return await operation;
    } finally {
        provisioningMerchants.delete(key);
    }
}

async function acknowledgeMerchant(url,campaign,player,merchant,proposal,traceParent) {
    if (!proposal.generation) return;
    const response = await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({...testerSnapshot(player),campaign,actor_uuid:player.uuid,action:"merchant-link",
            gmControl:game.user.isGM && game.users.activeGM?.id === game.user.id,
            npc:proposal.npc,merchant_id:merchant.id,seed:proposal.generation.seed,trace_parent:traceParent}),
        signal:AbortSignal.timeout(10000)});
    if (!response.ok) throw new Error("The merchant was created, but Circe could not confirm the campaign link. Ask again to retry.");
    const result = await response.json();
    if (!result.linked) throw new Error(result.error || "Circe could not confirm the merchant's campaign link.");
    if (merchant.flags?.[MODULE_ID]?.linkPending) await merchant.setFlag(MODULE_ID,"linkPending",false);
}

function snapshotActionActors(actor, preferred) {
    const priority = entry => entry.id === preferred ? 2 : Number(entry.isMerchant === true);
    return (game.actors?.contents ?? []).filter(entry => entry.isOwner && entry.uuid !== actor?.uuid &&
        entry.flags?.[MODULE_ID]?.provisionState !== "pending" && !entry.flags?.[MODULE_ID]?.linkPending &&
        entry.isOfType("character","npc","loot")).sort((left,right) => priority(right)-priority(left))
        .slice(0,40).map(entry => ({id:entry.id,name:entry.name,
        merchant:entry.isMerchant === true,loot:entry.isLoot === true,npc:entry.flags?.[MODULE_ID]?.merchantNpc,
        merchantIdentity:entry.flags?.[MODULE_ID]?.merchantIdentity,
        merchantSeed:entry.flags?.[MODULE_ID]?.merchantProfile?.seed,
        stock:entry.isMerchant ? entry.inventory.contents.filter(item => !item.isCurrency && item.quantity > 0)
            .slice(0,24).map(item=>({id:item.id,name:item.name,type:item.type,aliases:[item.slug].filter(Boolean),
                quantity:item.quantity,priceCp:item.price?.value?.copperValue,pricePer:item.price?.per})) : undefined}));
}

async function requestShop(actor, campaign, offer) {
    if (game.user.id !== game.users.activeGM?.id || getActiveActor().uuid !== actor.uuid || game.world.id !== campaign) {
        throw new Error("Reopen the shop with the current character and active GM.");
    }
    const response = await fetch("http://127.0.0.1:38765/tester",{
        method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({...testerSnapshot(actor), action:"shop-window", gmControl:true,campaign,
            actor_uuid:actor.uuid, offer, actionActors:snapshotActionActors(actor,offer?.merchant)}),
        signal:AbortSignal.timeout(10000),
    });
    if (!response.ok) throw new Error("The bridge could not verify the current shop.");
    const result = await response.json();
    if (!result.shop_window) throw new Error(result.error || result.text || "No verified shop is active.");
    return result.shop_window;
}

async function openShop(actor, campaign, offer) {
    const merchant = game.actors.get(offer.merchant);
    if (!merchant?.isMerchant || !merchant.isOwner) throw new Error("The active GM cannot verify this merchant.");
    if (shopWindow?.processing) return;
    shopWindow ??= new (merchantWindowClass(foundry.applications.api.ApplicationV2))();
    const session = {actor,merchant,offer,authorize:previous=>requestShop(actor,campaign,previous)};
    session.trade = async (kind,id,quantity,expectedPrice) => {
        if (busy) throw new Error("Finish the current Circe action before trading.");
        busy = true;
        try {
            const authorize = async () => {
                const current = await session.authorize(session.offer);
                const source = kind === "buy" ? merchant : actor;
                const item = source.items.get(id);
                if (!item || item.quantity < quantity) throw new Error("Available quantity changed. Review the refreshed stock.");
                if (merchandisePrice(item,quantity,kind,current.pricePercent) !== expectedPrice ||
                    current.pricePercent !== session.offer.pricePercent) {
                    throw new Error("The merchant's terms changed. Review the refreshed quote.");
                }
            };
            await authorize();
            const fields = [id,merchant.id,String(quantity),`${expectedPrice} cp`];
            const receipt = await runInventoryCommand("http://127.0.0.1:38765/tester",campaign,actor,
                {kind,fields,expectedPrice,authorize});
            return typeof receipt === "string" ? `Foundry confirmed the ${kind === "buy" ? "purchase" : "sale"} for ${formatCurrency(expectedPrice)}.` :
                "The trade was not confirmed. See the latest Foundry message.";
        } finally {
            busy = false;
        }
    };
    if (shopWindow.session?.merchant.id !== merchant.id || shopWindow.session?.actor.uuid !== actor.uuid) {
        shopWindow.kind = "buy";
        shopWindow.query = shopWindow.category = shopWindow.feedback = "";
    }
    shopWindow.session = session;
    await shopWindow.render({force:true});
    if (shopWindow.minimized) await shopWindow.maximize();
    shopWindow.bringToFront();
}

async function reopenShop() {
    const actor = getActiveActor();
    const campaign = game.world.id;
    await openShop(actor,campaign,await requestShop(actor,campaign));
}

installGameplayHub({
    gmActor:getActiveActor,
    openMerchant:async()=> {
        if (busy) throw Error("Finish the current Circe action before opening the shop.");
        return reopenShop();
    },
    shopContext:actor=>({actor_uuid:actor.uuid,actionActors:snapshotActionActors(actor)}),
    reviewInventory:async actor=>{
        if (!game.user.isActiveGM || !actor.isOwner || inventoryWriteActive(actor))
            throw Error("The active GM can review inventory once the current write finishes.");
        const url="http://127.0.0.1:38765/tester", campaign=game.world.id;
        const {open_id:id}=await inventoryBridgeRequest(url,campaign,actor,undefined,"inventory-status");
        if (id===null) return "No inventory transaction awaits review.";
        if (typeof id!=="string") throw Error("The inventory ledger is unavailable. Try again after reconnecting.");
        if (skippedInventoryReviews.has(id)) await reconcileInventoryWrite(url,campaign,actor,id);
        else await settleInventory(url,campaign,actor);
        return (await inventoryBridgeRequest(url,campaign,actor,undefined,"inventory-status")).open_id===null
            ? "Inventory review complete." : "The inventory transaction remains on hold.";
    },
});

let encounterRevision = 0;
for (const event of ["createCombat", "updateCombat", "deleteCombat", "createCombatant", "updateCombatant", "deleteCombatant"]) {
    Hooks.on(event, document => {
        const encounter = document.parent ?? document;
        const sceneId = encounter.scene?.id ?? encounter.scene;
        if (!sceneId || sceneId === encounterScene(game)?.id) encounterRevision += 1;
    });
}

function combatView(actor) {
    return {...observeEncounter(viewedEncounter(game), encounterScene(game)?.id, actor, game.world?.id), revision:encounterRevision};
}

function encounterChanged(previous, actor) {
    const current = combatView(actor);
    return previous.scene !== current.scene || previous.state !== current.state ||
        previous.key !== current.key || previous.revision !== current.revision;
}

async function prepareSelectedEncounter() {
    const tokenIds = (globalThis.canvas?.tokens?.controlled ?? []).map(token => token.document.id);
    await prepareEncounter({game, scene:encounterScene(game), tokenIds,
        CombatDocument:CONFIG.Combat.documentClass});
    ui.notifications.info("Combatants are ready in Foundry’s combat tracker.");
}

async function confirmEncounter(proposal, actor, requestScene) {
    const scene = encounterScene(game);
    if (!scene || proposal?.scene !== scene.id || requestScene !== scene.id || combatView(actor).state !== "none" ||
        typeof proposal.evidence !== "string" || !Number.isSafeInteger(proposal.turn) || proposal.turn < 1 ||
        !Array.isArray(proposal.opponents) || proposal.opponents.length < 1 || proposal.opponents.length > 6 ||
        !game.user.isGM || game.users.activeGM?.id !== game.user.id) return;
    const ids = [proposal.player, ...proposal.opponents.map(entry => entry?.token)];
    function validTokens() {
        const candidates = new Map(encounterCandidates(scene.tokens.contents, actor).map(entry => [entry.token, entry]));
        const verified = entry => {
            const candidate = candidates.get(entry?.token);
            return Number.isSafeInteger(entry?.npc) && entry.npc > 0 && candidate?.actor === entry.actor &&
                candidate.kind === "npc" && (!candidate.canonical || candidate.canonical === `${game.world.id}:${entry.npc}`);
        };
        return new Set(ids).size === ids.length && candidates.get(proposal.player)?.bound &&
            proposal.opponents.every(verified);
    }
    if (!validTokens()) {
        ui.notifications.warn("The suggested combatants changed. Select their tokens in Foundry.");
        return;
    }
    const names = ids.map(id => scene.tokens.get(id).name).map(escapeChat).join(", ");
    const accepted = await foundry.applications.api.DialogV2.confirm({
        window:{title:"Prepare a Foundry encounter"},
        content:`<p>${escapeChat(proposal.evidence)}</p><p>Prepare combat for ${names}?</p>`,
        rejectClose:false,
    });
    if (!accepted) return;
    try {
        if (!validTokens() || getActiveActor().uuid !== actor.uuid) throw new Error("The suggested combatants changed.");
        await prepareEncounter({game, scene:encounterScene(game), tokenIds:ids,
            expected:{scene:scene.id,combat:null}, CombatDocument:CONFIG.Combat.documentClass,
            origin:{campaign:game.world.id,turn:proposal.turn,opponents:proposal.opponents}});
        ui.notifications.info("Roll initiative in Foundry’s combat tracker.");
    } catch (error) {
        ui.notifications.warn(error.message);
    }
}

Hooks.on("getSceneControlButtons",controls => {
    const tools = controls.tokens?.tools;
    if (!tools || game.user.id !== game.users.activeGM?.id) return;
    tools.circeShop = {name:"circeShop",title:"Open the current Circe shop",icon:"fa-solid fa-store",
        order:Object.keys(tools).length,button:true,onChange:()=>void runCommand(reopenShop)};
    if (game.system?.id === "pf2e") {
        tools.circeEncounter = {name:"circeEncounter",title:"Prepare or join encounter with selected tokens",
            icon:"fa-solid fa-swords",order:Object.keys(tools).length,button:true,
            onChange:()=>void runCommand(prepareSelectedEncounter)};
    }
});

async function sendToPython(action, text, continuation=null, nativeRP=false) {
    const actor = action === "model-status" ? null : getActiveActor();
    const url = "http://127.0.0.1:38765/tester";
    const campaign = game.world?.id;
    const inventory = action === "gm" && !continuation ? parseInventoryCommand(text,{explicitOnly:true}) : null;
    if (inventory) return runInventoryCommand(url,campaign,actor,inventory);
    const snapshot = actor ? testerSnapshot(actor) : {};
    let history = action === "gm" ? (actor.getFlag(MODULE_ID, "dialogue") ?? actor.flags?.[LEGACY_MODULE_ID]?.dialogue ?? []) : undefined;
    const autoArtwork = game.settings.get(MODULE_ID, "automaticArtwork");
    const artwork = Object.fromEntries(Object.keys(ARTWORK_SETTINGS).map(key =>
        [key, game.settings.get(MODULE_ID, "artwork_" + key)]));
    const models = modelSettings();
    const displayed = displayedMerchandise.get(actor?.uuid) ?? actor?.getFlag(MODULE_ID,"displayedMerchandise");
    const actionActors = snapshotActionActors(actor,displayed?.merchant);
    const scene = encounterScene(game);
    const combatBefore = combatView(actor);
    const combatSuggestions = game.user.isGM === true && game.users.activeGM?.id === game.user.id &&
        game.settings.get(MODULE_ID,"combatSuggestions") === true;
    const combatState = encounterSnapshot(viewedEncounter(game), scene?.id, actor, campaign);
    const canAdjudicate = action === "gm" && game.user.isGM === true && game.users.activeGM?.id === game.user.id;
    const combatCandidates = combatSuggestions && combatState.state === "none" ?
        encounterCandidates(scene?.tokens?.contents ?? [], actor) : undefined;
    let response, request, indicator;
    const progress = action === "gm" && typeof ui.notifications?.info === "function" ?
        setTimeout(() => { indicator = ui.notifications.info(continuation ?
            "Circe is checking the previous outcome and continuing your actions…" :
            "Circe is interpreting your action or preparing a response…", {permanent:true}); }, 1800) : null;
    try {
        response = await fetch(url, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ ...snapshot, campaign, actor_uuid:actor?.uuid, skillChecks:actor?.type === "character",
                inCombat: combatState.state === "active", combatState, combatCandidates, combatSuggestions,
                gmControl:game.user.isGM === true && game.users.activeGM?.id === game.user.id,
                campaignClock:action==="gm" ? clockSnapshot() : undefined,
                publicHouseRules:action==="gm" ? game.settings.get(MODULE_ID,"publicHouseRules") : undefined,
                ...(canAdjudicate ? {adjudicationTargets:adjudicationTargets(scene,actor),
                    ruleChallenges:ruleChallenges(scene)} : {}),
                chatInterpretation:game.settings.get(MODULE_ID,"chatInterpretation"), nativeRP,
                merchandise:displayed,
                clientVersion:MODULE_VERSION, action:continuation ? "action-plan-next" : action, text, history,
                ...(continuation ? {plan_id:continuation.id, receipt_id:continuation.receipt,
                    plan_failed:continuation.failed, trace_parent:continuation.traceParent} : {}),
                autoArtwork, artwork, artworkAsync:true, models,
                retrievalBackend:game.settings.get(MODULE_ID, "retrievalBackend"),
                narrationReview:game.settings.get(MODULE_ID, "narrationReview"), inventoryActions:true, actionPlanning:1, actionActors }),
            signal: AbortSignal.timeout(action === "gm" ? 360000 : 5000),
        }).catch(() => { throw new Error("Start python circe_bridge.py on localhost, then retry."); });
        if (!response.ok) throw new Error("Python rejected the tester status (HTTP " + response.status + ").");
        if (response.status !== 204) request = await response.json();
    } finally {
        if (progress !== null) clearTimeout(progress);
        if (indicator?.id > 0) ui.notifications.remove?.(indicator);
    }
    if (response.status === 204) {
        ui.notifications.info("Python received the potion tester's status.");
        return;
    }
    if (action === "model-status" && typeof request.text === "string") {
        await say(formatChat(request.text), actor);
        return;
    }
    if (action === "gm") {
        let traceParent = response.headers?.get?.("X-Circe-Request");
        if (request.clear_dialogue === true) {
            history = [];
            await actor.setFlag(MODULE_ID, "dialogue", history);
        }
        if (typeof request.retired_exchange === "string" && /^[a-f0-9]{32}$/.test(request.retired_exchange)) {
            const retired = (game.messages?.contents ?? []).filter(message =>
                message.flags?.[MODULE_ID]?.exchange === request.retired_exchange);
            const updates = await Promise.allSettled(retired.map(message =>
                message.update({content:"<p><em>Circe withdrew this description.</em></p>"})));
            if (updates.some(update => update.status === "rejected")) {
                ui.notifications.warn("Campaign memory was corrected. An earlier Foundry chat card could not be withdrawn.");
            }
        }
        const display = async reply => {
            if (reply.action !== "reply" || typeof reply.text !== "string") return;
            if (reply.merchandise && actor) displayedMerchandise.set(actor.uuid,reply.merchandise);
            await say(formatChat(reply.text) + artHTML(reply.image), actor, reply.exchange);
            if (reply.rules_intervention && canAdjudicate) {
                const {category,intent,reason} = reply.rules_intervention;
                const decision = await requestGMIntervention({
                    key:JSON.stringify([campaign,actor?.uuid,intent,reason]),category,intent,reason,
                });
                if (decision === "intervention-resume" && actor) {
                    const refreshed = testerSnapshot(actor);
                    if (refreshed.character) ui.notifications.info("Foundry sheet refreshed. Circe will use the updated state on the next action.");
                }
            }
            if (reply.shop_window && actor) await openShop(actor,campaign,reply.shop_window);
            if (reply.encounter_proposal && combatSuggestions && !encounterChanged(combatBefore, actor)) {
                await confirmEncounter(reply.encounter_proposal, actor, scene?.id);
            }
            if ((autoArtwork || reply.manual_art === true) && typeof reply.art_job === "string" && /^[a-f0-9]{32}$/.test(reply.art_job)) {
                void watchPortrait(url, campaign, snapshot, reply.art_job, actor, reply.manual_art === true);
            }
        };
        for (const prior of request.prior_replies ?? []) await display(prior);
        if (["provision-merchant","inventory-command","drink"].includes(request.action) &&
            encounterChanged(combatBefore, actor)) {
            ui.notifications.warn("The Foundry encounter changed. Review the action again.");
            return;
        }
        if (request.action === "provision-merchant") {
            try {
                const merchant = await provisionMerchant(request.merchant, campaign);
                await acknowledgeMerchant(url,campaign,actor,merchant,request.merchant,traceParent);
                reportNativeOutcome(url,campaign,actor,traceParent,"merchant","Foundry verified merchant " + merchant.id);
                if (typeof request.introduction === "string") {
                    await display({action:"reply",text:request.introduction});
                    return;
                }
                if (request.sale && Number.isSafeInteger(request.sale.quantity) && request.sale.quantity > 0) {
                    const fields = [request.sale.itemId,merchant.id,String(request.sale.quantity)];
                    if (Number.isSafeInteger(request.sale.priceCp) && request.sale.priceCp > 0) {
                        fields.push(String(request.sale.priceCp) + " cp");
                    }
                    const receipt = await runInventoryCommand(url,campaign,actor,{kind:"sell",fields},traceParent);
                    if (request.continuation) {
                        return sendToPython("gm",text,{id:request.continuation,receipt,
                            failed:typeof receipt !== "string",traceParent});
                    }
                    return;
                }
                const stock = merchant.inventory.contents.filter(item => !item.isCurrency && item.quantity > 0 &&
                    (!request.merchant.stockKind || item.type === request.merchant.stockKind));
                const normalize = value => String(value ?? "").toLowerCase().replace(/^(?:(?:a|an|the|that|this)\s+)+/,"")
                    .replace(/[^\p{L}\p{N}]+/gu," ").trim();
                const label = normalize(request.merchant.item);
                const matched = stock.filter(item => [item.name, item.slug].some(value => normalize(value) === label));
                const percent = request.merchant.pricePercent ?? 100;
                if (request.purchase && matched.length === 1 && Number.isSafeInteger(request.purchase.quantity) &&
                    request.purchase.quantity > 0) {
                    const item = matched[0], count = request.purchase.quantity;
                    const fields = [item.id,merchant.id,String(count)];
                    if (percent !== 100) {
                        const base = Math.floor(item.price.value.copperValue * count / (item.price.per || 1));
                        fields.push(`${Math.max(1, Math.floor(base * percent / 100))} cp`);
                    }
                    const receipt = await runInventoryCommand(url,campaign,actor,{kind:"buy",fields},traceParent);
                    if (request.continuation) {
                        return sendToPython("gm",text,{id:request.continuation,receipt,
                            failed:typeof receipt !== "string",traceParent});
                    }
                    return;
                }
                if (request.purchase) throw new Error("The requested item was not uniquely verified in stock. Browse the shop to choose it.");
                const quoteItem = matched.length === 1 ? matched[0] : null;
                const count = request.merchant.quantity ?? 1;
                const price = quoteItem ? merchandisePrice(quoteItem,count,"buy",percent) : null;
                await display({action:"reply",merchandise:{
                    merchant:merchant.id,item:matched.length === 1 ? matched[0].name : "",scene:request.merchant.scene,
                },shop_window:{merchant:merchant.id,scene:request.merchant.scene,pricePercent:percent,
                    location:request.merchant.shopLocation},
                text:price ? `${merchant.name}: “${formatCurrency(price)} for ${count} × ${quoteItem.name}.”` :
                    `${merchant.name}: “Have a look.”`});
                if (request.continuation && !request.purchase) {
                    return sendToPython("gm",text,{id:request.continuation,traceParent});
                }
            } catch (error) {
                reportNativeOutcome(url,campaign,actor,traceParent,"merchant",error.message);
                await display({action:"reply",text:error.message});
            }
            if (request.continuation) return sendToPython("gm",text,{id:request.continuation,failed:true,traceParent});
            return;
        }
        if (["inventory-status", "inventory-use", "inventory-command"].includes(request.action)) {
            let receipt;
            try {
                receipt = await (request.action === "inventory-status" ? reportLiveInventory(actor) :
                    runInventoryCommand(url,campaign,actor,request.command ?? {kind:"use",fields:[request.item]},traceParent));
            } catch (error) {
                if (game.user.isActiveGM && request.action === "inventory-status") {
                    console.warn("Circe native inventory read",error);
                    const decision = await requestGMIntervention({
                        key:request.continuation ?? traceParent ?? foundry.utils.randomID(),
                        category:"temporary", intent:"Read the inventory for " + actor.name,
                        reason:"Check that the actor sheet is available, then resume to read it again.",
                    });
                    if (decision === "intervention-resume") {
                        await reportLiveInventory(actor);
                        if (request.continuation) return sendToPython("gm",text,{id:request.continuation,traceParent});
                        return;
                    }
                    if (!request.continuation) return;
                } else {
                    if (!request.continuation) throw error;
                    await display({action:"reply",text:error.message});
                }
                return sendToPython("gm",text,{id:request.continuation,failed:true,traceParent});
            }
            for (const reply of request.ooc_replies ?? []) await display(reply);
            if (request.continuation) {
                return sendToPython("gm",text,{id:request.continuation,receipt,
                    failed:request.action !== "inventory-status" && typeof receipt !== "string",traceParent});
            }
            return;
        }
        if (request.action === "check") {
            const offered = request;
            const started = Date.now();
            let result;
            try {
                if (encounterChanged(combatBefore, actor)) throw new Error("The Foundry encounter changed.");
                currentCheckTarget(actor, offered.check);
                const mode = game.settings.get(MODULE_ID, "rollHandling");
                if (mode === "manual") result = await waitForManualCheck(actor, offered.check);
                else if (mode === "automatic" || await confirmSkillCheck(actor, offered.check)) {
                    if (Date.now() - started > 175000 || getActiveActor().uuid !== actor.uuid || encounterChanged(combatBefore, actor)) {
                        throw new Error("The check expired or the active character changed. Repeat your action.");
                    }
                    result = await nativeSkillCheck(actor, offered.check);
                }
                if (encounterChanged(combatBefore, actor)) result = null;
            } catch (error) {
                ui.notifications.warn(error.message);
            }
            const next = await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},
                body:JSON.stringify({...testerSnapshot(actor),campaign,actor_uuid:actor.uuid,action:"check-result",
                    check_id:offered.check_id,result,cancelled:!result,trace_parent:traceParent,campaignClock:clockSnapshot()}),
                signal:AbortSignal.timeout(190000)});
            if (!next.ok) throw new Error("The bridge could not receive the Foundry check.");
            traceParent = next.headers?.get?.("X-Circe-Request");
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
        for (const reply of replies) await display(reply);
        if (request.action === "drink") return drink();
        if (request.action === "status") return status();
        // Style changes are settings, not events in the story.
        if (request.setting !== true) {
            await actor.setFlag(MODULE_ID, "dialogue", [...history, {
                player: (typeof request.history_player === "string" ? request.history_player : text).slice(0, 1500),
                gm: request.text.slice(0, 1500),
            }].slice(-4));
        }
        if (request.continuation) return sendToPython("gm",text,{id:request.continuation,traceParent});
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
    return runInventoryCommand("http://127.0.0.1:38765/tester",game.world?.id,actor,
        {kind:"use",fields:[potions.length === 1 ? potions[0].id : potions[0].name]});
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

async function say(content, actor, exchange) {
    const flags = typeof exchange === "string" && /^[a-f0-9]{32}$/.test(exchange) ?
        {[MODULE_ID]:{exchange}} : undefined;
    await CONFIG.ChatMessage.documentClass.create({ speaker: speaker(actor), content, flags });
}
