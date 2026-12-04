// SPDX-License-Identifier: AGPL-3.0-only
// Foundry owns encounter membership, initiative, round and turn advancement.
const MODULE_ID = "circe-pf2e-gm";
const roster = combat => combat?.combatants?.contents ?? combat?.combatants ?? [];
const sceneOf = combat => combat?.scene?.id ?? combat?.scene;
const actorOf = token => token?.actor;
const eligible = token => token?.id && ["character", "npc"].includes(actorOf(token)?.type) &&
    !actorOf(token).isMerchant && !actorOf(token).isLoot;

function inScene(combat, sceneId) {
    return combat && (!sceneOf(combat) || sceneOf(combat) === sceneId);
}

export function encounterScene(game) {
    return game.scenes?.viewed ?? globalThis.canvas?.scene;
}

export function viewedEncounter(game, sceneId = encounterScene(game)?.id) {
    const combat = game.combat;
    return inScene(combat, sceneId) ? combat : null;
}

export function encounterState(combat) {
    if (!combat) return "none";
    return combat.started ? "active" : "preparing";
}

function represents(combatant, actor) {
    if (!actor) return false;
    if (actor.isToken) return combatant.actor?.uuid === actor.uuid;
    return (combatant.actorId ?? combatant.actor?.id) === actor.id;
}

export function observeEncounter(combat, sceneId, actor, campaign) {
    if (!inScene(combat, sceneId)) return {scene:sceneId ?? "", state:"none"};
    const current = combat.combatant;
    const participants = roster(combat);
    const bound = participants.filter(entry => represents(entry, actor));
    const visible = entry => entry && !entry.hidden && !entry.token?.hidden;
    const order = (combat.turns ?? participants).filter(visible).map(entry => ({
        name:entry.name ?? entry.actor?.name,
        initiative:Number.isFinite(entry.initiative) ? entry.initiative : null,
    }));
    const saved = combat.flags?.[MODULE_ID]?.origin;
    return {
        scene:sceneId ?? "", id:combat.id, state:encounterState(combat),
        round:combat.round ?? 0, turn:combat.turn ?? null,
        current:visible(current) ? current.name ?? current.actor?.name : null,
        participating:bound.length > 0,
        playerTurn:combat.started === true && bound.length === 1 && current?.id === bound[0].id,
        order,
        // A private signature is used only on the client to reject an outdated operation.
        key:JSON.stringify([sceneId, combat.id, combat._stats?.createdTime, combat.round, combat.turn, current?.id,
            participants.map(entry => [entry.id, entry.tokenId, entry.initiative])]),
        ...(saved && saved.campaign === campaign && Number.isSafeInteger(saved.turn) ? {originTurn:saved.turn} : {}),
    };
}

export function encounterSnapshot(combat, sceneId, actor, campaign) {
    const {key, ...snapshot} = observeEncounter(combat, sceneId, actor, campaign);
    return snapshot;
}

export function encounterCandidates(tokens, actor) {
    return tokens.filter(token => eligible(token) && !token.hidden).map(token => ({
        token:token.id, actor:actorOf(token).id, name:actorOf(token).name, label:token.name,
        bound:represents({actorId:token.actorId, actor:actorOf(token)}, actor),
        kind:actorOf(token).type,
        canonical:actorOf(token).flags?.[MODULE_ID]?.npcIdentity ??
            actorOf(token).flags?.[MODULE_ID]?.merchantIdentity,
    })).slice(0, 60);
}

export async function prepareEncounter({
    game, scene, tokenIds, expected, origin, CombatDocument,
}) {
    const authorize = () => {
        if (game.system?.id !== "pf2e" || !game.user?.isGM || game.users?.activeGM?.id !== game.user.id) {
            throw new Error("Use the active GM session in a Pathfinder 2e world to prepare combat.");
        }
        if (!scene?.id || game.scenes?.viewed?.id !== scene.id) {
            throw new Error("Open the encounter scene before changing its combatants.");
        }
    };
    authorize();
    if (expected && (expected.scene !== scene.id ||
        expected.combat !== (inScene(game.combat, scene.id) ? game.combat.id : null))) {
        throw new Error("The Foundry encounter changed. Select the combatants again.");
    }
    const ids = [...new Set(tokenIds)];
    const tokens = ids.map(id => scene.tokens.get(id));
    if (!tokens.length || tokens.some(token => !eligible(token))) {
        throw new Error("Select existing character or NPC tokens in this scene.");
    }
    let combat = inScene(game.combat, scene.id) ? game.combat : null;
    if (!combat) {
        const linked = (game.combats?.contents ?? []).filter(entry => sceneOf(entry) === scene.id);
        if (linked.length > 1) throw new Error("Select the intended encounter in Foundry's combat tracker.");
        combat = linked[0];
    }
    if (expected && combat) throw new Error("An encounter already exists. Use the tracker or select tokens to join it.");
    if (!combat) {
        if (tokens.length < 2) throw new Error("Select at least two tokens to prepare an encounter.");
        const flags = origin ? {[MODULE_ID]:{origin}} : {};
        // The world collection enforces unique IDs even if the active GM has two tabs open.
        combat = await CombatDocument.create({_id:scene.id, scene:scene.id, flags}, {keepId:true});
        if (!combat?.id) throw new Error("Foundry did not create an encounter.");
    }
    authorize();
    if (game.combat?.id !== combat.id) await combat.activate();
    authorize();
    const enrolled = new Set(roster(combat).map(entry => entry.tokenId));
    const additions = tokens.filter(token => !enrolled.has(token.id)).map(token => ({
        _id:token.id, tokenId:token.id, actorId:token.actorId ?? actorOf(token).id,
        hidden:token.hidden === true,
    }));
    if (additions.length) await combat.createEmbeddedDocuments("Combatant", additions, {keepId:true});
    const retained = new Set(roster(combat).map(entry => entry.tokenId));
    if (ids.some(id => !retained.has(id))) {
        throw new Error("PF2e could not add every selected token. Check the native tracker before retrying.");
    }
    return combat;
}
