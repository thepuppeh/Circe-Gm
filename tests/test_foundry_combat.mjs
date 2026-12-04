// SPDX-License-Identifier: AGPL-3.0-only
import assert from "node:assert/strict";
import test from "node:test";
import {encounterCandidates, encounterSnapshot, observeEncounter, prepareEncounter} from "../Foundry/circe-pf2e-gm/combat.mjs";

function fixture() {
    const make = (id, actorId, type, hidden=false) => ({id, actorId, name:id, hidden,
        actor:{id:actorId, uuid:"Actor." + actorId, name:actorId, type}});
    const hero = make("heroToken","hero","character");
    const rival = make("rivalToken","rival","npc");
    const reserve = make("reserveToken","reserve","npc",true);
    const scene = {id:"harbor", tokens:new Map([hero,rival,reserve].map(token => [token.id,token]))};
    const game = {user:{id:"gm",isGM:true},users:{activeGM:{id:"gm"}},
        scenes:{viewed:scene},combats:{contents:[]},system:{id:"pf2e"}};
    const created = [];
    let createBatches = 0;
    const CombatDocument = {
        create:async (data, options) => {
            assert.equal(options.keepId,true);
            assert.equal(data._id,scene.id);
            assert.ok(!game.combats.contents.some(entry => entry.id === data._id),"Combat IDs are unique");
            const combat = {id:data._id,scene, flags:data.flags, combatants:{contents:[]}, round:0,turn:null,
                activate:async () => { game.combat = combat; },
                createEmbeddedDocuments:async (kind, rows, options) => {
                    assert.equal(kind,"Combatant");
                    assert.equal(options.keepId,true);
                    createBatches += 1;
                    for (const row of rows) {
                        assert.ok(!combat.combatants.contents.some(entry => entry.id === row._id));
                        combat.combatants.contents.push({...row,id:row._id, actor:scene.tokens.get(row.tokenId).actor});
                    }
                },
                rollInitiative:() => assert.fail("Circe must not roll initiative"),
                startCombat:() => assert.fail("Circe must not start rounds"),
                nextTurn:() => assert.fail("Circe must not advance turns"),
            };
            game.combats.contents.push(combat);
            created.push(data);
            return combat;
        },
    };
    return {scene,game,hero,rival,reserve,created,count:()=>createBatches,CombatDocument};
}

test("preparation uses existing token documents, preserves origin and can be safely retried", async () => {
    const f=fixture();
    const origin={campaign:"tideward",turn:52};
    const result=await prepareEncounter({...f,tokenIds:[f.hero.id,f.rival.id,f.rival.id],origin});
    const same=await prepareEncounter({...f,tokenIds:[f.hero.id,f.rival.id]});
    assert.equal(result,same);
    assert.deepEqual(f.created,[{_id:f.scene.id,scene:f.scene.id,flags:{"circe-pf2e-gm":{origin}}}]);
    assert.equal(f.count(),1);
    assert.equal(result.combatants.contents.length,2);
    assert.ok(result.combatants.contents.every(entry => entry.initiative === undefined));
    assert.equal(encounterSnapshot(result,f.scene.id,f.hero.actor,"tideward").originTurn,52);
    assert.equal(encounterSnapshot(result,f.scene.id,f.hero.actor,"other").originTurn,undefined);
});

test("join adds only missing tokens and keeps the existing round and turn", async () => {
    const f=fixture();
    const combat=await prepareEncounter({...f,tokenIds:[f.hero.id,f.rival.id]});
    Object.assign(combat,{started:true,round:4,turn:1});
    combat.combatants.contents[0].initiative=22;
    await prepareEncounter({...f,tokenIds:[f.rival.id,f.reserve.id]});
    assert.equal(f.created.length,1);
    assert.equal(combat.combatants.contents.length,3);
    assert.equal(combat.combatants.contents.at(-1).hidden,true);
    assert.equal(combat.round,4);
    assert.equal(combat.turn,1);
    assert.equal(combat.combatants.contents[0].initiative,22);
});

test("unauthorized, missing, wrong scene and stale proposals do not create an encounter", async () => {
    const f=fixture(), tokenIds=[f.hero.id,f.rival.id];
    await assert.rejects(prepareEncounter({...f,tokenIds:[f.hero.id,"missing"]}),/existing/);
    await assert.rejects(prepareEncounter({...f,tokenIds:[f.hero.id]}),/at least two/);
    await assert.rejects(prepareEncounter({...f,tokenIds,expected:{scene:"other",combat:null}}),/changed/);
    f.game.user.isGM=false;
    await assert.rejects(prepareEncounter({...f,tokenIds}),/active GM/);
    f.game.user.isGM=true;
    f.game.users.activeGM.id="second";
    await assert.rejects(prepareEncounter({...f,tokenIds}),/active GM/);
    assert.equal(f.created.length,0);
});

test("manual prep reuses an existing tracker and a later suggestion does not add combatants", async () => {
    const f=fixture();
    const combat=await prepareEncounter({...f,tokenIds:[f.hero.id,f.rival.id]});
    delete f.game.combat;
    assert.equal(await prepareEncounter({...f,tokenIds:[f.hero.id]}),combat);
    await assert.rejects(prepareEncounter({...f,tokenIds:[f.hero.id,f.reserve.id],
        expected:{scene:f.scene.id,combat:null}}),/changed/);
    assert.equal(combat.combatants.contents.length,2);
});

test("tracker observation follows native turn, restart, removal and scene without leaking hidden names", async () => {
    const f=fixture();
    const combat=await prepareEncounter({...f,tokenIds:[f.hero.id,f.rival.id,f.reserve.id]});
    const [hero,rival,hidden]=combat.combatants.contents;
    Object.assign(hero,{name:"Nia",initiative:24});
    Object.assign(rival,{name:"Rival",initiative:18});
    Object.assign(hidden,{name:"Secret opposition",initiative:14});
    const turns=[hero,rival,hidden];
    Object.assign(combat,{started:true,round:2,turn:0,combatant:hero,turns});
    const before=observeEncounter(combat,f.scene.id,f.hero.actor,"tideward");
    assert.equal(before.playerTurn,true);
    assert.deepEqual(before.order.map(row=>row.name),["Nia","Rival"]);
    const reloaded={...combat,round:3,turn:2,combatant:hidden};
    const result=encounterSnapshot(reloaded,f.scene.id,f.hero.actor,"tideward");
    assert.equal(result.round,3);
    assert.equal(result.current,null);
    assert.equal(result.playerTurn,false);
    assert.equal(result.key,undefined);
    assert.notEqual(observeEncounter(reloaded,f.scene.id,f.hero.actor,"tideward").key,before.key);
    assert.equal(encounterSnapshot(combat,"other-scene",f.hero.actor,"tideward").state,"none");
    assert.equal(encounterSnapshot(undefined,f.scene.id,f.hero.actor,"tideward").state,"none");
    combat.combatants.contents.shift();
    assert.equal(encounterSnapshot(combat,f.scene.id,f.hero.actor,"tideward").participating,false);
});

test("candidates exclude hidden tokens and use canonical IDs without conflating token copies", () => {
    const {hero,rival,reserve}=fixture();
    rival.actor.flags={"circe-pf2e-gm":{npcIdentity:"tideward:71"}};
    const twin={...rival,id:"twinToken"};
    const merchant={...rival,id:"merchantToken",actor:{...rival.actor,isMerchant:true}};
    const rows=encounterCandidates([hero,rival,reserve,twin,merchant],hero.actor);
    assert.deepEqual(rows.map(row=>[row.token,row.bound,row.canonical]),
        [[hero.id,true,undefined],[rival.id,false,"tideward:71"],[twin.id,false,"tideward:71"]]);
});
