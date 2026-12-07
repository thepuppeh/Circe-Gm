// SPDX-License-Identifier: AGPL-3.0-only
import { readFileSync } from "node:fs";
import test from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";
import { bridgeBase, bridgeEndpoint } from "../Foundry/circe-pf2e-gm/bridge-endpoint.mjs";
import * as inventory from "../Foundry/circe-pf2e-gm/inventory.mjs";
import * as currency from "../Foundry/circe-pf2e-gm/currency.mjs";
import * as stock from "../Foundry/circe-pf2e-gm/merchant-stock.mjs";
import * as shop from "../Foundry/circe-pf2e-gm/merchant-window.mjs";
import * as combat from "../Foundry/circe-pf2e-gm/combat.mjs";
import { requestGMIntervention } from "../Foundry/circe-pf2e-gm/gm-intervention.mjs";

const source = readFileSync(new URL("../Foundry/circe-pf2e-gm/circe-gm.mjs", import.meta.url), "utf8")
    .replace(/^import .*from "\.\/(?:inventory|currency|merchant-window|merchant-stock|combat|gm-intervention|encounter-resolution-ui|campaign-clock|gameplay-hub|bridge-endpoint)\.mjs";\r?\n/gm, "")
    .replace(/^import "\.\/(?:campaign-clock-ui|world-map|exploration-ui|rest-camp-ui)\.mjs";\r?\n/gm, "");
const actor = {getFlag: () => [], setFlag: async () => {}};

function fixture(enabled=true, saved=new Map()) {
    const messages = [];
    const notifications = [];
    const settings = new Map();
    let ready;
    const context = vm.createContext({
        bridgeBase, bridgeEndpoint, ...inventory, ...currency, ...stock, ...shop, ...combat, requestGMIntervention, bindEncounterResolution:()=>{}, registerClock:()=>{}, clockSnapshot:()=>undefined, installGameplayHub:()=>{},
        game: {world: {id:"test"}, user: {id:"gm"}, users: {activeGM:{id:"gm"}},
            settings: {get: (_module, key) => key === "automaticArtwork" ? enabled :
                saved.get(key) ?? settings.get(key)?.default,
                register: (_module, key, value) => settings.set(key, value)}},
        Hooks: {on:() => {},callAll:()=>{},once: (name, callback) => {
            if (name === "init") callback();
            if (name === "ready") ready = callback;
        }},
        ui: {notifications: {info: text => notifications.push(text), warn: text => notifications.push(text)}},
        AbortSignal, console, clearTimeout,
        setTimeout: (callback, delay) => delay === 1800 ? setTimeout(callback, delay) : queueMicrotask(callback),
    });
    vm.runInContext(source, context);
    context.getActiveActor = () => actor;
    context.testerSnapshot = () => ({actor:"Test", hp:1, maxHp:2, potions:0});
    context.say = async content => { messages.push(content); };
    return {context, messages, notifications, settings, ready};
}

const response = data => ({ok:true, status:200, json:async () => data});
const job = "a".repeat(32);

test("processing notification is removed on a reply or a failed request", async () => {
    for (const failed of [false,true]) {
        const {context} = fixture();
        const notices = [], cleared = [];
        context.setTimeout = callback => { callback(); return 17; };
        context.clearTimeout = id => cleared.push(id);
        context.ui.notifications.info = (_message,options) => {
            assert.equal(options.permanent,true);
            return {id:8};
        };
        context.ui.notifications.remove = notice => notices.push(notice.id);
        context.fetch = async () => {
            if (failed) throw new Error("offline");
            return response({action:"reply",text:"The smith nods.",setting:true});
        };
        if (failed) await assert.rejects(context.sendToPython("gm","/me nods."),/Start python/);
        else await context.sendToPython("gm","I nod.");
        assert.deepEqual(notices,[8]);
        assert.deepEqual(cleared,[17]);
    }
});

test("merchant provisioning uses compendium stock once for a canonical identity", async () => {
    const {context} = fixture();
    const created = [];
    const folders = [];
    context.game.user.isGM = true;
    context.game.actors = {contents:created,get:id=>created.find(actor=>actor.id===id)};
    context.game.folders = {contents:folders};
    const make = (_id,slug,type,level,rarity,coins) => ({
        _id,type,name:slug,system:{slug,level:{value:level},traits:{rarity,value:[]}},
        isOfType:label => label === "physical",isCurrency:coins === 100,
        price:{value:{copperValue:coins},per:1},
        toObject() { return {_id,system:structuredClone(this.system)}; },
    });
    const pack = [
        make("stock","dagger","weapon",0,"common",20),
        make("rare","rare-blade","weapon",0,"rare",25),
        make("high","high-blade","weapon",4,"common",40),
        make("coins","gold-pieces","treasure",0,"common",100),
    ];
    context.game.packs = new Map([["pf2e.equipment-srd", {
        getIndex:async () => pack,
        getDocument:async id => pack.find(item => item._id === id),
    }]]);
    context.CONFIG = {Folder:{documentClass:{create:async source=>{
        const folder = {...source,id:"folder-" + (folders.length + 1)};
        folders.push(folder);
        return folder;
    }}},Actor:{documentClass:{create:async source => {
        const actor = {...source,isMerchant:true,id:"actor-" + (created.length + 1)};
        created.push(actor);
        return actor;
    }}}};
    const proposal = {npc:4,name:"Doria",profile:"smith",location:{region:"High Range",settlement:"Copper Ridge"},
        publicProfile:{occupation:"Smith & trader",shop:"The Forge",secret:"Unpublished"},
        portrait:"art/example/portraits/doria.png",generation:{
        version:1,seed:"8123456789abcdef",specialization:"smith",context:{resources:"iron"},
        stockBudgetCp:90,wealthGp:12,levelLimit:1,rarity:["common"],
    }};
    const [first,second] = await Promise.all([
        context.provisionMerchant(proposal,"test"), context.provisionMerchant(proposal,"test"),
    ]);
    assert.equal(first,second);
    assert.deepEqual(folders.map(folder=>folder.name),["High Range","Copper Ridge","Merchants"]);
    assert.equal(folders[2].folder,folders[1].id);
    assert.equal(first.folder,folders[2].id);
    assert.equal(first.flags["circe-pf2e-gm"].npcIdentity.npc,4);
    assert.equal(first.ownership.default,0);
    assert.match(first.system.details.description,/&(?:amp|#38);/);
    assert.equal(first.flags["circe-pf2e-gm"].publicProfile.secret,undefined);
    assert.match(first.img,/doria\.png$/);
    assert.equal(await context.provisionMerchant({...proposal,name:"Doria Stone"},"test"),first);
    assert.ok(first.items[0].system.quantity >= 1 && first.items[0].system.quantity <= 4);
    assert.equal(first.items[0]._id,undefined);
    assert.deepEqual(Array.from(first.items,item => item.system.slug),["dagger","gold-pieces"]);
    assert.equal(first.items[1].system.quantity,12);
    const metadata = first.flags["circe-pf2e-gm"].merchantProfile;
    assert.equal(metadata.seed,proposal.generation.seed);
    assert.equal(metadata.initialLots[0].priceCp,20);
    assert.equal(metadata.initialLots[0].quantity,first.items[0].system.quantity);
    first.items[0].system.quantity = 0;
    const later = await context.provisionMerchant({...proposal,actorId:first.id},"test");
    assert.equal(later.items[0].system.quantity,0);
    assert.equal(created.length,1);
    const recovering = {...first,id:"actor-interrupted",items:[],flags:structuredClone(first.flags)};
    recovering.flags["circe-pf2e-gm"].merchantIdentity = "test:5";
    recovering.flags["circe-pf2e-gm"].provisionState = "pending";
    recovering.createEmbeddedDocuments = async (_type,items)=>{
        recovering.items.push(...items);
        return items;
    };
    created.push(recovering);
    const recovered = await context.provisionMerchant({...proposal,npc:5},"test");
    assert.equal(recovered,recovering);
    assert.equal(recovered.items.length,2);
    assert.equal(created.length,2);
});

test("withdrawal clears dialogue and replaces only the linked narration card", async () => {
    const {context, messages} = fixture();
    const withdrawn = [];
    const saved = [];
    context.getActiveActor = () => ({
        getFlag:() => [{player:"I rest.",gm:"It starts to rain."}],
        setFlag:async (_namespace,key,data) => saved.push([key,JSON.stringify(data)]),
    });
    const message = (exchange,id) => ({
        flags:{"circe-pf2e-gm":{exchange}},
        update:async () => withdrawn.push(id),
    });
    context.game.messages = {contents:[message(job,"original"),message("b".repeat(32),"other")]};
    context.fetch = async () => response({action:"reply",text:"Exchange withdrawn.",setting:true,
        clear_dialogue:true,retired_exchange:job});
    await context.sendToPython("gm","(cancel that)");
    assert.deepEqual(withdrawn,["original"]);
    assert.deepEqual(saved,[["dialogue","[]"]]);
    assert.match(messages[0],/Exchange withdrawn/);
});

test("model roles are world settings and status works before binding an actor", async () => {
    const saved = new Map([["model_narration", "alternate:latest"]]);
    const {context, settings, messages} = fixture(true, saved);
    context.getActiveActor = () => { throw new Error("No bound actor"); };
    for (const role of ["narration", "planner", "memory"]) {
        assert.equal(settings.get("model_" + role).scope, "world");
        assert.equal(settings.get("model_" + role).config, false);
    }
    context.fetch = async (_url, options) => {
        const request = JSON.parse(options.body);
        assert.deepEqual(request.models, {narration:"alternate:latest", planner:"qwen3:8b", memory:"qwen3:8b"});
        assert.equal(request.action, "model-status");
        return response({action:"reply", text:"Narration: alternate:latest (idle)", setting:true});
    };
    await context.sendToPython("model-status");
    assert.match(messages[0], /alternate:latest/);
});

test("model dropdowns preserve installed choices and flag an unavailable preference", () => {
    const {context} = fixture();
    context.Option = class {
        constructor(label, value) { Object.assign(this, {label, value, disabled:false}); }
    };
    const select = {
        replaceChildren(option) { this.options = [option]; },
        add(option) { this.options.push(option); },
    };
    const catalog = {compatible:["circe-rp:latest", "new:latest"], defaults:{narration:"circe-rp"}};
    context.fillModelChoices(select, catalog, "narration", "new");
    assert.equal(select.value, "new:latest");
    assert.equal(select.options.length, 3);
    context.fillModelChoices(select, catalog, "narration", "removed:latest");
    assert.equal(select.value, "removed:latest");
    assert.equal(select.options.at(-1).disabled, true);
    context.fillModelChoices(select, catalog, "narration", "circe-rp");
    assert.equal(select.value, "");
});

test("combat consumables defer to the native sheet without an inventory mutation", async () => {
    const {context, messages} = fixture();
    const bound={id:"hero",isOwner:true,getFlag:()=>({})};
    context.game.combats=[{started:true,combatants:[{actor:bound}]}];
    context.fetch=()=>{throw new Error("An in-combat use must not claim a transaction");};
    await context.runInventoryCommand("http://test", "campaign", bound, {kind:"use",fields:["Healing Potion (Minor)"]});
    assert.match(messages[0], /native|PF2e sheet/);
});

test("Circe releases the editor before gameplay and leaves native chat processing intact", async () => {
    const {context, ready} = fixture();
    const queued = [];
    let release;
    let posted = 0;
    class ChatLog {
        static CHAT_COMMANDS = {};
        async processMessage(text) { return "native " + text; }
    }
    context.game.user.isGM = true;
    context.game.system = {id:"pf2e"};
    context.game.modules = new Map();
    context.foundry = {applications:{sidebar:{tabs:{ChatLog}}}};
    context.setTimeout = callback => queued.push(callback);
    context.sayPlayer = async () => { posted++; };
    context.sendToPython = () => new Promise(resolve => { release = resolve; });
    ready();
    const chat = new ChatLog();
    await chat.processMessage("/circe I climb a wall.");
    assert.equal(posted, 0);
    assert.equal(await chat.processMessage("/roll 1d20"), "native /roll 1d20");
    const gameplay = queued.shift()();
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(posted, 1);
    release();
    await gameplay;
});

test("structured mode leaves a native emote intact and forwards its content once", async () => {
    const saved = new Map([["chatInterpretation","structured"]]);
    const {context,ready,settings} = fixture(true,saved);
    const queued = [], native = [], sent = [];
    class ChatLog {
        static CHAT_COMMANDS = {};
        async processMessage(text) { native.push(text); return true; }
    }
    Object.assign(context.game.user,{isGM:true});
    context.game.system = {id:"pf2e"};
    context.game.modules = new Map();
    context.foundry = {applications:{sidebar:{tabs:{ChatLog}}}};
    context.setTimeout = callback => queued.push(callback);
    context.sendToPython = (...args) => sent.push(args);
    ready();
    assert.equal(settings.get("chatInterpretation").default,"automatic");
    const chat = new ChatLog();
    const words = `grasps the rail, then says, "I'm ready."`;
    await chat.processMessage("/me " + words);
    assert.deepEqual(native,["/me " + words]);
    await queued.shift()();
    assert.deepEqual(sent,[["gm",words,null,true]]);
    saved.set("chatInterpretation","automatic");
    await chat.processMessage("/ic Another message");
    assert.equal(queued.length,0);
    assert.equal(native.length,2);
});

test("the sheet separates stable identity from equipped items and current conditions", () => {
    const {context} = fixture();
    const clothing = (name, carryType, isEquipped) => ({name,type:"equipment",isEquipped,
        system:{equipped:{carryType},usage:{type:"worn"}}});
    const bound = {
        name:"Veyra",type:"character",system:{details:{gender:"woman",pronouns:"she/her",
            biography:{appearance:"Brown eyes",public:"Sailor",private:"Hidden"}},attributes:{hp:{value:8,max:14}}},
        items:{contents:[clothing("Travel coat","worn",true),clothing("Spare hat","stowed",false)]},
        itemTypes:{ancestry:[{name:"Human"}],heritage:[{name:"Versatile"}],condition:[{name:"Frightened",active:true,system:{}}]},
        getFlag:(_module,key) => key === "appearance" ? "Gray streak in black hair" : undefined,
    };
    const sheet = context.characterSheet(bound);
    assert.equal(sheet.appearance,"Gray streak in black hair");
    assert.equal(sheet.pronouns,"she/her");
    assert.equal(sheet.ancestry,"Human");
    assert.equal(sheet.heritage,"Versatile");
    assert.equal(sheet.publicBiography,"Sailor");
    assert.deepEqual(Array.from(sheet.worn),["Travel coat"]);
    assert.equal(sheet.conditions[0].name,"Frightened");
    assert.equal(JSON.stringify(sheet).includes("Hidden"),false);
    bound.getFlag = () => undefined;
    bound.system.details = {};
    bound.items.contents = [];
    assert.equal(context.characterSheet(bound).appearance,undefined);
    assert.equal(context.characterSheet(bound).pronouns,undefined);
    assert.equal(context.characterSheet(bound).worn.length,0);
});

test("a purchase that provisions a merchant first hands verified stock to native inventory", async () => {
    const {context} = fixture();
    const operations = [];
    context.game.user.isGM = true;
    context.provisionMerchant = async () => ({id:"created-merchant",inventory:{contents:[
        {id:"new-dagger",name:"Dagger",slug:"dagger",quantity:6,price:{value:{copperValue:20}}},
    ]}});
    context.fetch = async () => response({action:"provision-merchant",merchant:{item:"a dagger",inclination:0},
        purchase:{item:"a dagger",quantity:2},setting:true});
    context.runInventoryCommand = async (_url,_campaign,_actor,command) => operations.push(JSON.stringify(command));
    await context.sendToPython("gm","I buy two daggers.");
    assert.deepEqual(operations,[JSON.stringify({kind:"buy",fields:["new-dagger","created-merchant","2"]})]);
});

test("first commercial contact confirms the link before quoting or selling", async () => {
    const {context} = fixture();
    const events = [];
    context.game.user.isGM = true;
    context.game.users = {activeGM:{id:context.game.user.id}};
    context.provisionMerchant = async () => ({
        id:"abcdefghijklmnop", name:"Avi", flags:{"circe-pf2e-gm":{linkPending:true}},
        setFlag:async () => events.push("ready"),
        inventory:{contents:[]},
    });
    context.fetch = async (_url, request) => {
        const body = JSON.parse(request.body);
        if (body.action === "merchant-link") {
            assert.equal(body.seed,"1234567890abcdef");
            assert.equal(body.merchant_id,"abcdefghijklmnop");
            events.push("verified link");
            return response({linked:true});
        }
        return response({action:"provision-merchant",merchant:{npc:7,generation:{seed:"1234567890abcdef"}},
            sale:{itemId:"owned-item",quantity:2,priceCp:15},setting:true});
    };
    context.runInventoryCommand = async (_url,_campaign,_actor,command) => events.push(JSON.parse(JSON.stringify(command)));
    await context.sendToPython("gm","I sell the two spare torches at your offer.");
    assert.deepEqual(events,["verified link","ready",{kind:"sell",fields:["owned-item","abcdefghijklmnop","2","15 cp"]}]);
});

test("declining native inventory resumes independent answers without a receipt", async () => {
    const {context} = fixture();
    const sent = [];
    context.runInventoryCommand = async () => undefined;
    context.fetch = async (_url, request) => {
        const body = JSON.parse(request.body);
        sent.push(body);
        if (body.action === "gm") return response({action:"inventory-command",command:{kind:"buy",fields:["rope"]},
            continuation:"remaining",setting:true});
        return response({action:"reply",text:"The gate closes at dusk.",setting:true});
    };
    await context.sendToPython("gm","I buy a rope. When does the gate close?");
    assert.equal(sent.length,2);
    assert.equal(sent[1].plan_id,"remaining");
    assert.equal(sent[1].plan_failed,true);
    assert.equal(sent[1].receipt_id,undefined);
});

test("manual checks accept one matching native roll and protect secret visibility", async () => {
    const {context, settings} = fixture();
    assert.equal(settings.get("rollHandling").scope, "world");
    assert.equal(settings.get("rollHandling").default, "confirm");
    assert.equal(settings.get("retrievalBackend").scope, "world");
    assert.equal(settings.get("retrievalBackend").default, "sqlite");
    assert.ok(settings.get("retrievalBackend").choices.lancedb);
    assert.equal(settings.get("narrationReview").default, false);
    const callbacks = new Map();
    context.Hooks.on = (name, callback) => callbacks.set(name, callback);
    context.Hooks.off = name => callbacks.delete(name);
    context.setTimeout = setTimeout;
    context.clearTimeout = clearTimeout;
    context.game.users = Object.assign([{id:"gm", isGM:true}, {id:"player", isGM:false}], {activeGM:{id:"gm"}});
    const actor = {id:"hero", uuid:"Actor.hero", type:"character"};
    context.getActiveActor = () => actor;
    const result = context.waitForManualCheck(actor, {statistic:"athletics", dc:15, visibility:"secret"});
    const before = callbacks.get("preCreateChatMessage");
    const after = callbacks.get("createChatMessage");
    const pf2e = {context:{type:"skill-check", origin:{actor:actor.uuid},
        options:["check:statistic:athletics"], dc:null}};
    const message = {speaker:{actor:actor.id}, flags:{pf2e}, whisper:[], blind:false,
        rolls:[{dice:[{faces:20, results:[{result:11}]}], total:15}],
        updateSource(fields) {Object.assign(this, fields);}};
    after(message, {}, "player");
    after({...message, speaker:{actor:"other"}}, {}, "gm");
    after({...message, flags:{pf2e:{context:{...pf2e.context, dc:{value:20}}}}}, {}, "gm");
    after({...message, flags:{pf2e:{context:{...pf2e.context, isReroll:true}}}}, {}, "gm");
    after(message, {}, "gm");
    assert.equal(callbacks.size, 2);
    before(message, {}, {}, "gm");
    assert.equal(message.blind, true);
    assert.equal(message.whisper.join(","), "gm");
    after(message, {}, "gm");
    after(message, {}, "gm");
    assert.equal((await result).degree, "success");
    assert.equal(callbacks.size, 0);
    const cancelled = context.waitForManualCheck(actor, {statistic:"athletics", dc:15, visibility:"public"});
    callbacks.get("createChatMessage")(message, {}, "gm");
    assert.equal(callbacks.size, 2, "a private roll must not resolve a public check");
    vm.runInContext("pendingManualCheck(null)", context);
    assert.equal(await cancelled, null);
    assert.equal(callbacks.size, 0);
});

test("narration releases gameplay before the portrait finishes and announces progress once", async () => {
    const {context, messages, notifications, settings} = fixture();
    let finishRender;
    let polls = 0;
    context.fetch = async (_url, request) => {
        const payload = JSON.parse(request.body);
        if (payload.action === "gm") return response({action:"reply", text:"Alden greets you.", art_job:job});
        if (++polls === 1) return response({art_state:"rendering", portrait_name:"Alden"});
        return new Promise(resolve => {finishRender = resolve;});
    };
    assert.equal(settings.get("automaticArtwork").scope, "world");
    await context.runCommand(() => context.sendToPython("gm", "I greet Alden."));
    await new Promise(resolve => setImmediate(resolve));
    assert.deepEqual(notifications, ["Generating portrait of Alden..."]);
    assert.equal(messages.length, 1);
    let anotherCommandRan = false;
    await context.runCommand(async () => {anotherCommandRan = true;});
    assert.equal(anotherCommandRan, true);
    finishRender(response({art_state:"ready", text:"Alden", image:"art/test/npc-1.png"}));
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(messages.length, 2);
    assert.match(messages[1], /npc-1\.png/);
    assert.equal(notifications.length, 1);
});

test("disabling the world setting skips polling and preserves manual artwork", async () => {
    const {context, messages, notifications} = fixture(false);
    let posts = 0;
    context.fetch = async (_url, request) => {
        const payload = JSON.parse(request.body);
        assert.equal(payload.action, "gm");
        assert.equal(payload.autoArtwork, false);
        if (++posts === 1) return response({action:"reply", text:"The story continues.", art_job:job});
        return response({action:"reply", text:"Manual render", setting:true, image:"art/test/npc-1.png"});
    };
    await context.sendToPython("gm", "I enter the room");
    await context.sendToPython("gm", "(render Alden)");
    assert.equal(posts, 2);
    assert.equal(notifications.length, 0);
    assert.match(messages[1], /npc-1\.png/);
});

test("world artwork preferences survive a fresh client and manual rendering polls with auto artwork disabled", async () => {
    const saved = new Map([["artwork_detail","high"],["artwork_consistency",false],["artwork_negative","fog"]]);
    const first = fixture(false, saved);
    for (const key of ["coverage","pose","realism","detail","consistency","positive","negative"]) {
        assert.equal(first.settings.get("artwork_" + key).scope, "world");
    }
    const {context, messages} = fixture(false, saved);
    context.fetch = async (_url, request) => {
        const payload = JSON.parse(request.body);
        if (payload.action === "gm") {
            assert.deepEqual(payload.artwork, {coverage:"modest",pose:"neutral",realism:"painted",detail:"high",
                consistency:false,positive:"",negative:"fog",useWorldStrengths:false,modelStrength:0.6,clipStrength:0.65});
            assert.equal(payload.artworkAsync, true);
            return response({action:"reply", text:"Artwork queued.", setting:true, manual_art:true, art_job:job});
        }
        assert.equal(payload.action, "auto-art");
        return response({art_state:"ready", text:"Stone", image:"art/test/npc-1.png"});
    };
    await context.sendToPython("gm", "(render Stone)");
    await new Promise(resolve => setImmediate(resolve));
    assert.match(messages[1], /npc-1\.png/);
});

test("Foundry sends model commands verbatim and persists independent strength sliders", async () => {
    const saved = new Map([["artwork_useWorldStrengths",true],["artwork_modelStrength",0.35],["artwork_clipStrength",0.8]]);
    const {context, settings} = fixture(true, saved);
    assert.notEqual(settings.get("artwork_modelStrength"), settings.get("artwork_clipStrength"));
    assert.equal(settings.get("artwork_modelStrength").scope, "world");
    const commands = ["(list loras)", "(load lora Incase | 0.6 | 0.7)", "(load checkpoint v6)"];
    const sent = [];
    context.fetch = async (_, request) => {
        const payload = JSON.parse(request.body);
        assert.equal(payload.artwork.modelStrength, 0.35);
        assert.equal(payload.artwork.clipStrength, 0.8);
        sent.push(payload.text);
        return response({action:"reply", text:"Updated", setting:true});
    };
    for (const command of commands) await context.sendToPython("gm", command);
    assert.deepEqual(sent, commands);
});

test("Foundry displays OOC separately and saves only the RP history", async () => {
    const {context, messages} = fixture(false);
    const updates = [];
    context.getActiveActor = () => ({...actor, setFlag: async (_module, _key, value) => updates.push(value)});
    context.fetch = async () => response({
        action:"reply", text:"You cross the bridge.", history_player:"I cross the bridge.",
        ooc_replies:[{action:"reply", text:"Use a skill check.", setting:true}],
    });
    await context.sendToPython("gm", "I cross (Which skill?) the bridge.");
    assert.match(messages[0], /cross the bridge/);
    assert.match(messages[1], /skill check/);
    assert.deepEqual(JSON.parse(JSON.stringify(updates)), [[{player:"I cross the bridge.", gm:"You cross the bridge."}]]);
});

test("PF2e checks use the native statistic and degree, then fall back to natural shifts only if needed", async () => {
    const {context} = fixture();
    const plan = {statistic:"athletics", dc:15, visibility:"secret"};
    let options;
    const roller = {type:"character", getStatistic:() => ({roll:async args => {
        options = args;
        return {total:21, degreeOfSuccess:3, dice:[{faces:20,results:[{result:12,active:true}]}]};
    }})};
    const result = await context.nativeSkillCheck(roller, plan);
    assert.equal(options.createMessage,false);
    assert.equal(options.rollMode,"blindroll");
    assert.equal(options.dc.value,15);
    assert.equal(result.modifier,9);
    assert.equal(result.degree,"critical success");
    assert.equal(result.source,"native");
    assert.equal(context.basicCheckDegree(1,16,15),"failure");
    assert.equal(context.basicCheckDegree(20,20,25),"success");
    await assert.rejects(() => context.nativeSkillCheck({type:"character"},plan),/no native statistic/);
});

test("native skill lookup supports an abbreviated Foundry skill collection", async () => {
    const {context} = fixture();
    let rollOptions;
    const skill = {slug:"ath",mod:4,rank:1,roll:async options => {
        rollOptions = options.extraRollOptions;
        return {total:18,degreeOfSuccess:2,dice:[{faces:20,results:[{result:14,active:true}]}]};
    }};
    const actor = {type:"character",skills:new Map([["ath",skill]])};
    const found = context.nativeStatistic(actor,"Athletics");
    assert.equal(found,skill);
    const result = await context.nativeSkillCheck(actor,{statistic:"athletics",dc:15,visibility:"public",roll_option:"action:climb"});
    assert.equal(rollOptions[0],"action:climb");
    assert.equal(result.modifier,4);
    assert.equal(result.degree,"success");
});

test("a native turn change cancels a stale bridge inventory operation", async () => {
    const {context, notifications} = fixture();
    const hero = {id:"hero",uuid:"Actor.hero",type:"character",getFlag:()=>[],setFlag:async()=>{}};
    context.getActiveActor=()=>hero;
    const combatant={id:"current",actor:hero,name:"Hero",initiative:18};
    context.game.scenes={viewed:{id:"scene"}};
    context.game.combat={id:"combat",scene:"scene",started:true,round:1,turn:0,combatant,
        turns:[combatant],combatants:{contents:[combatant]}};
    context.fetch=async (_url,request)=>{
        const sent=JSON.parse(request.body);
        assert.equal(sent.combatState.round,1);
        assert.equal(sent.combatState.playerTurn,true);
        assert.equal(sent.combatState.key,undefined);
        context.game.combat.round=2;
        return response({action:"inventory-command",command:{kind:"drop",fields:["Torch"]}});
    };
    context.runInventoryCommand=async()=>assert.fail("A stale operation cannot execute");
    await context.sendToPython("gm","I drop my torch.");
    assert.ok(notifications.some(text=>text.includes("Foundry encounter changed")));
});

test("the active GM can decline a combat suggestion and confirmation rechecks canonical tokens", async () => {
    const {context, notifications} = fixture();
    const hero = {id:"hero",uuid:"Actor.hero",name:"Hero",type:"character",getFlag:()=>[]};
    const foe = {id:"foe",uuid:"Actor.foe",name:"Kestrel",type:"npc",
        flags:{"circe-pf2e-gm":{npcIdentity:"test:7"}}};
    const tokens = [{id:"heroToken",actorId:hero.id,actor:hero,name:hero.name},
        {id:"foeToken",actorId:foe.id,actor:foe,name:foe.name}];
    context.getActiveActor=()=>hero;
    context.game.user.isGM=true;
    context.game.scenes={viewed:{id:"scene",tokens:{contents:tokens,get:id=>tokens.find(token=>token.id===id)}}};
    context.game.system={id:"pf2e"};
    context.game.combats={contents:[]};
    const proposal={scene:"scene",turn:9,player:"heroToken",evidence:"Kestrel rushes you.",
        opponents:[{npc:7,actor:"foe",token:"foeToken"}]};
    context.CONFIG={Combat:{documentClass:{create:async()=>assert.fail("No encounter should be written")}}};
    context.foundry={applications:{api:{DialogV2:{confirm:async()=>false}}}};
    await context.confirmEncounter(proposal,hero,"scene");
    context.foundry.applications.api.DialogV2.confirm=async()=>{
        foe.flags["circe-pf2e-gm"].npcIdentity="test:8";
        return true;
    };
    await context.confirmEncounter(proposal,hero,"scene");
    assert.ok(notifications.some(text=>text.includes("suggested combatants changed")));
});

test("inventory intervention leaves uncertain writes alone and reconciles only with GM confirmation", async () => {
    const {context} = fixture();
    const id = "unverified-inventory";
    const records = {[id]:{state:"review"}};
    const actions = [];
    context.requestGMIntervention = async () => "intervention-skip";
    context.inventoryBridgeRequest = async (_url,_campaign,_actor,key,kind) => {
        actions.push([key,kind]);
        return {closed:true};
    };
    context.foundry = {applications:{api:{DialogV2:{confirm:async () => true}}}};
    const sourceActor = {
        name:"Test",
        getFlag:() => records,
        setFlag:async (_module,_name,latest) => Object.assign(records,latest),
    };
    await context.reviewInventoryWrite("bridge","world",sourceActor,id,"Reload supplies");
    assert.equal(records[id].state,"review");
    assert.deepEqual(actions,[]);
    let repeated = false;
    context.requestGMIntervention = async () => { repeated = true; return "intervention-resume"; };
    await context.reviewInventoryWrite("bridge","world",sourceActor,id,"Reload supplies");
    assert.equal(repeated,false);
    assert.deepEqual(actions,[]);
    context.inventoryWriteActive = () => true;
    await assert.rejects(context.reconcileInventoryWrite("bridge","world",sourceActor,id),/current inventory write/);
    context.inventoryWriteActive = () => false;
    await context.reconcileInventoryWrite("bridge","world",sourceActor,id);
    assert.equal(records[id].state,"acknowledged");
    assert.deepEqual(actions,[[id,"inventory-close"]]);
});
