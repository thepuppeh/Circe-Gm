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
    const context = vm.createContext({
        game: {world: {id:"test"}, user: {id:"gm"}, users: {activeGM:{id:"gm"}},
            settings: {get: (_module, key) => key === "automaticArtwork" ? enabled :
                saved.get(key) ?? settings.get(key)?.default,
                register: (_module, key, value) => settings.set(key, value)}},
        Hooks: {once: (name, callback) => {if (name === "init") callback();}},
        ui: {notifications: {info: text => notifications.push(text), warn: text => notifications.push(text)}},
        AbortSignal, console, setTimeout: queueMicrotask,
    });
    vm.runInContext(source, context);
    context.getActiveActor = () => actor;
    context.testerSnapshot = () => ({actor:"Test", hp:1, maxHp:2, potions:0});
    context.say = async content => { messages.push(content); };
    return {context, messages, notifications, settings};
}

const response = data => ({ok:true, status:200, json:async () => data});
const job = "a".repeat(32);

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
