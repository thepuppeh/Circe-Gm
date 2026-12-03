import { readFileSync } from "node:fs";
import test from "node:test";
import assert from "node:assert/strict";
import vm from "node:vm";

const source = readFileSync(new URL("../Foundry/circe-pf2e-gm/circe-gm.mjs", import.meta.url), "utf8");
const actor = {getFlag: () => [], setFlag: async () => {}};

function fixture(enabled=true, saved=new Map()) {
    const messages = [];
    const notifications = [];
    const settings = new Map();
    let ready;
    const context = vm.createContext({
        game: {world: {id:"test"}, user: {id:"gm"}, users: {activeGM:{id:"gm"}},
            settings: {get: (_module, key) => key === "automaticArtwork" ? enabled :
                saved.get(key) ?? settings.get(key)?.default,
                register: (_module, key, value) => settings.set(key, value)}},
        Hooks: {once: (name, callback) => {
            if (name === "init") callback();
            if (name === "ready") ready = callback;
        }},
        ui: {notifications: {info: text => notifications.push(text), warn: text => notifications.push(text)}},
        AbortSignal, console, setTimeout: queueMicrotask,
    });
    vm.runInContext(source, context);
    context.getActiveActor = () => actor;
    context.testerSnapshot = () => ({actor:"Test", hp:1, maxHp:2, potions:0});
    context.say = async content => { messages.push(content); };
    return {context, messages, notifications, settings, ready};
}

const response = data => ({ok:true, status:200, json:async () => data});
const job = "a".repeat(32);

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

test("manual checks accept one matching native roll and protect secret visibility", async () => {
    const {context, settings} = fixture();
    assert.equal(settings.get("rollHandling").scope, "world");
    assert.equal(settings.get("rollHandling").default, "confirm");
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
