import test from "node:test";
import assert from "node:assert/strict";
import {
  actorConditions, applyCommand, encounterTurn, landSpeed, mayAct, newLedger, observeTurn,
  reactionItems, readLedger, remaining, syncStun, validateMovement,
} from "../Foundry/circe-pf2e-gm/combat-actions.mjs";

const turnFor = (id, round = 1) => ({ id, round, key: `${round}:${id}` });
const speed = 25;
const setup = (conditions = {}) => observeTurn(newLedger(), turnFor("ash"), conditions);
const context = { speed, anchor: "t:0:0:0", conditions: {}, reactionIds: ["owned"] };
let serial = 0;
const run = (ledger, kind, props = {}, changes = {}) => applyCommand(ledger, {
  kind, id: `req-${++serial}`, actor: ledger.turn.id, turn: ledger.turn.key, sequence: ledger.sequence, ...props,
}, { ...context, turn: ledger.turn, ...changes });

test("the tracker-selected started encounter and combat status agree regardless of the native active flag", async () => {
  const { observeEncounter, viewedEncounter } = await import("../Foundry/circe-pf2e-gm/combat.mjs");
  const combatant = { id: "ash", name: "Ash" };
  const encounter = { id: "forest-fight", scene: { id: "forest" }, started: true, active: false,
    round: 1, turn: 0, combatant, combatants: [combatant] };
  const game = { combat: encounter, scenes: { viewed: { id: "forest" } } };
  assert.equal(viewedEncounter(game), encounter);
  assert.equal(observeEncounter(viewedEncounter(game), "forest").state, "active");
  assert.deepEqual(encounterTurn(viewedEncounter(game)), turnFor("ash"));
  assert.equal(encounterTurn({ ...encounter, combatant: null }), null);
  assert.equal(encounterTurn({ ...encounter, started: false, round: 0 }), null);
  game.scenes.viewed = { id: "city" };
  assert.equal(viewedEncounter(game), null);
  assert.equal(observeEncounter(viewedEncounter(game), "city").state, "none");
});

test("one, two, three and free actions account for their cost and never spend twice", () => {
  let ledger = setup();
  const original = ledger;
  ledger = run(ledger, "activity", { cost: 0 });
  assert.equal(remaining(ledger.entries.ash), 3);
  ledger = run(ledger, "activity", { cost: 2, id: "sustain-combination" });
  assert.equal(run(ledger, "activity", { cost: 2, id: "sustain-combination" }), ledger);
  assert.throws(() => run(ledger, "activity", { cost: 3 }), /enough/);
  ledger = run(ledger, "activity", { cost: 1 });
  assert.equal(ledger.entries.ash.spent, 3);
  assert.equal(remaining(ledger.entries.ash), 0);
  assert.equal(remaining(run(original, "activity", { cost: 3 }).entries.ash), 0);
});

test("restarts, next turns and tracker rewinds cannot mint more actions", () => {
  let ledger = run(setup(), "activity", { cost: 2 });
  ledger = readLedger(JSON.stringify(ledger));
  assert.equal(observeTurn(ledger, turnFor("ash")), ledger);
  ledger = observeTurn(ledger, turnFor("birch"));
  assert.equal(ledger.entries.ash.expired, 1);
  assert.throws(() => run(ledger, "activity", { actor: "ash", cost: 0 }), /current combatant/);
  assert.throws(() => run(ledger, "activity", { turn: "1:ash", cost: 1 }), /turn changed/);
  ledger = observeTurn(ledger, turnFor("ash"));
  assert.equal(remaining(ledger.entries.ash), 0);
  assert.throws(() => run(ledger, "activity", { sequence: ledger.sequence - 2, cost: 0 }), /turn changed/);
  ledger = observeTurn(ledger, turnFor("ash", 2));
  assert.equal(remaining(ledger.entries.ash), 3);
});

test("Quickened is a restricted single action and Slowed is sampled at turn start", () => {
  let ledger = setup({ quickened: true, slowed: 1 });
  assert.deepEqual([ledger.entries.ash.normal, ledger.entries.ash.extra], [3, 0]);
  ledger = observeTurn(ledger, turnFor("ash", 2), { quickened: true });
  ledger = run(ledger, "quickened", { policy: "stride" });
  ledger = run(ledger, "activity", { cost: 3 }, { conditions: { slowed: 2 } });
  assert.throws(() => run(ledger, "step"), /enough/);
  assert.throws(() => run(ledger, "activity", { cost: 1 }), /enough/);
  ledger = run(ledger, "stride");
  assert.equal(remaining(ledger.entries.ash), 0);
});

test("Stunned counts toward Slowed, tracks excess across restarts and supports duration", () => {
  const conditions = { slowed: 2, stunned: { id: "condition", value: 4 } };
  let ledger = setup(conditions);
  assert.equal(ledger.entries.ash.stun.owed, 1);
  assert.equal(ledger.entries.ash.lost, 3);
  assert.equal(mayAct(ledger.entries.ash, conditions), false);
  ledger = readLedger(JSON.stringify(ledger));
  ledger = observeTurn(ledger, turnFor("ash", 2), conditions);
  assert.equal(ledger.entries.ash.stun.owed, 0);
  assert.equal(remaining(ledger.entries.ash), 1);
  assert.equal(mayAct(ledger.entries.ash, conditions), true);
  ledger = observeTurn(ledger, turnFor("ash", 3), { stunned: { id: "timed", duration: true } });
  assert.equal(remaining(ledger.entries.ash), 0);
  assert.throws(() => run(ledger, "activity", { cost: 0 }, { conditions: { stunned: { id: "timed", duration: true } } }), /cannot act/);
});

test("native PF2e Slowed overridden by Stunned still contributes to action loss", () => {
  const stunned = { id: "native-stun", value: 1 };
  const hidden = (value, id) => ({ value, system: { references: { overriddenBy: [{ id }] } } });
  const actor = { conditions: {
    bySlug: (slug, { active }) => {
      if (slug === "stunned") return active ? [stunned] : [];
      if (slug === "slowed" && !active) return [hidden(2, stunned.id), hidden(3, "unrelated")];
      return [];
    },
  } };
  const conditions = actorConditions(actor);
  assert.equal(conditions.slowed, 2);
  assert.equal(remaining(setup(conditions).entries.ash), 1);
});

test("mid-turn Stunned loses actions after the current movement activity finishes", () => {
  let ledger = run(setup(), "stride");
  const conditions = { stunned: { id: "new", value: 4 } };
  syncStun(ledger.entries.ash, conditions);
  assert.equal(remaining(ledger.entries.ash), 2);
  ledger = observeTurn(ledger, turnFor("birch"), {}, conditions);
  assert.equal(ledger.entries.ash.lost, 2);
  assert.equal(ledger.entries.ash.stun.owed, 2);
});

test("a Stride spends one action across split drags including native diagonal and terrain cost", () => {
  let ledger = run(setup(), "stride");
  const activity = ledger.entries.ash.movement.id;
  const move = (props, geometry) => { ledger = run(ledger, "move", { activity, ...props }, { observation: geometry }); };
  move({ id: "move-1" }, { cost: 15, distance: 15, before: context.anchor, after: "t:10:10:0" });
  assert.equal(remaining(ledger.entries.ash), 2);
  assert.equal(ledger.entries.ash.movement.used, 15);
  assert.throws(() => validateMovement(ledger.entries.ash, { ...context, anchor: "t:10:10:0" },
    { distance: 10, cost: 20 }), /exceeds/);
  move({ id: "move-2" }, { cost: 10, distance: 5, before: "t:10:10:0", after: "t:15:10:0" });
  assert.equal(ledger.entries.ash.movement, null);
  assert.equal(ledger.events.length, 2);
  assert.equal(run(ledger, "move", { id: "move-2", activity }), ledger);
  assert.equal(ledger.entries.ash.spent, 1);
});

test("Step enforces 5 feet, good terrain, 10-foot land Speed, and no movement reaction event", () => {
  assert.throws(() => run(setup(), "step", {}, { speed: 5 }), /land Speed/);
  const ledger = run(setup(), "step");
  const activity = ledger.entries.ash.movement.id;
  for (const [distance, cost] of [[5, 10], [10, 10]]) {
    assert.throws(() => validateMovement(ledger.entries.ash, context, { distance, cost }), /Step allows/);
  }
  const next = run(ledger, "move", { activity }, { observation: {
    distance: 5, cost: 5, before: context.anchor, after: "t:5:0:0",
  } });
  assert.equal(next.events.length, 0);
  assert.equal(next.entries.ash.movement, null);
});

test("lost movement receipts, changed positions and GM repositioning fail safely", () => {
  let ledger = run(setup(), "stride");
  ledger = readLedger(JSON.stringify(ledger));
  assert.throws(() => validateMovement(ledger.entries.ash, { ...context, anchor: "t:99:0:0" },
    { distance: 5, cost: 5 }), /token changed/);
  ledger = run(ledger, "reposition", { reason: "Undo accidental placement" });
  assert.equal(ledger.entries.ash.movement, null);
  assert.equal(ledger.entries.ash.spent, 1);
  assert.equal(ledger.lastOverride.reason, "Undo accidental placement");
  assert.throws(() => run(ledger, "override", { actions: 3 }), /reason/);
  ledger = run(ledger, "override", { actions: 3, reason: "Correct mistaken debit" });
  assert.equal(remaining(ledger.entries.ash), 3);
});

test("reactions are per combatant, usable off-turn with a verified trigger and granted ability", () => {
  let ledger = observeTurn(setup(), turnFor("birch"));
  ledger = run(ledger, "trigger", { id: "signal", description: "An ally tripped the bridge alarm." });
  assert.throws(() => run(ledger, "reaction", { actor: "ash", event: "signal", item: "invented" }), /does not have/);
  const command = { actor: "ash", event: "signal", item: "owned" };
  ledger = run(ledger, "reaction", command);
  assert.equal(ledger.entries.ash.reaction, false);
  assert.equal(ledger.entries.birch.reaction, true);
  assert.throws(() => run(ledger, "reaction", command), /already used/);
  ledger = readLedger(JSON.stringify(ledger));
  ledger = observeTurn(ledger, turnFor("ash", 2));
  assert.equal(ledger.entries.ash.reaction, true);
  assert.throws(() => run(ledger, "reaction", command), /stale/);
});

test("reads prepared PF2e condition, Speed and owned reaction sources", () => {
  const actor = {
    system: { movement: { speeds: { land: { base: 25, value: 15 } } }, attributes: { speed: { total: 25 } } },
    conditions: {
      bySlug: (slug, options) => options.active && slug === "slowed" ? [{ value: 2 }] : [],
      hasType: slug => slug === "quickened",
    },
    items: [
      { id: "spell", type: "spell", system: { actionType: { value: "reaction" } } },
      { id: "ready", type: "feat", system: { actionType: { value: "reaction" } } },
      { id: "suppressed", type: "feat", suppressed: true, system: { actionType: { value: "reaction" } } },
    ],
  };
  assert.equal(landSpeed(actor), 15);
  assert.equal(landSpeed({ system: { attributes: { speed: { total: 20 } } } }), 20);
  assert.equal(landSpeed({ system: { attributes: { speed: { value: 25 } } } }), null);
  assert.equal(actorConditions(actor).slowed, 2);
  assert.equal(actorConditions(actor).quickened, true);
  assert.deepEqual(reactionItems(actor).map(item => item.id), ["ready"]);
});

test("Foundry hook adapter uses native updates, blocks non-GM movement and survives duplicate broadcasts", async () => {
  const handlers = new Map();
  const warnings = [];
  globalThis.Hooks = { on: (hook, fn) => handlers.set(hook, fn), once: () => {} };
  globalThis.ui = { notifications: { warn: message => warnings.push(message) } };
  const scene = { grid: { units: "ft", distance: 5 } };
  const saved = { x: 0, y: 0, elevation: 0 };
  const token = { id: "token", uuid: "Scene.test.Token.token", ...saved, parent: scene,
    toObject: source => {
      assert.equal(source, true);
      return { ...saved };
    } };

  const other = { ...token, uuid: "Scene.test.Token.other" };
  const ash = { id: "ash", token, actor: { system: { attributes: { speed: { total: 25 } } } } };
  const birch = { id: "birch" };
  const initial = run(setup(), "stride", {}, { anchor: "token:0:0:0" });
  let flag = JSON.stringify(initial);
  const combatants = [ash, birch];
  combatants.get = id => combatants.find(actor => actor.id === id);
  const combat = {
    started: true, active: false, round: 1, combatant: ash, combatants,
    getFlag: () => flag, setFlag: async (_module, _key, value) => { flag = value; },
  };
  const gm = { id: "gm", isGM: true };
  globalThis.game = { combat, user: gm, users: { activeGM: gm }, release: { generation: 14 } };
  const setTimeout = globalThis.setTimeout;
  globalThis.setTimeout = () => {};
  try {
    await import("../Foundry/circe-pf2e-gm/combat-actions-ui.mjs");
    const before = handlers.get("preMoveToken");
    const after = handlers.get("moveToken");
    const path = { id: "tested-path", method: "dragging", passed: { distance: 5, cost: 10 },
      pending: { distance: 0, cost: 0 }, destination: { x: 100, y: 0, elevation: 0 } };
    assert.equal(before(other, path), undefined);
    game.user = { id: "player", isGM: false };
    assert.equal(before(token, path), false);
    game.user = gm;
    assert.equal(before(token, { ...path, passed: { distance: 10, cost: 30 } }), false);
    assert.equal(before(token, path), undefined);
    assert.equal(before(token, { ...path, id: "second-drag" }), false);
    // Native Foundry updates the saved coordinates first while the canvas
    // animation leaves the prepared document at the origin or in flight.
    saved.x = 100;
    after(token, path, {}, gm);
    after(token, path, {}, gm);
    await new Promise(resolve => setImmediate(resolve));
    const updated = readLedger(flag);
    assert.equal(updated.entries.ash.movement.used, 10);
    assert.equal(updated.entries.ash.spent, 1);
    assert.equal(updated.events.length, 1);
    assert.equal(before(token, path), false);
    const checkpoint = { ...path, history: { recorded: { waypoints: [1, 2] } },
      passed: { distance: 5, cost: 5 }, pending: { distance: 5, cost: 5 },
      destination: { x: 200, y: 0, elevation: 0 } };
    assert.equal(before(token, checkpoint), undefined);
    token.x = 50;
    saved.x = 200;
    after(token, checkpoint, {}, gm);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(readLedger(flag).entries.ash.movement.used, 15);
    const rerouted = { ...path, id: "rerouted", destination: { x: 250, y: 0, elevation: 0 } };
    assert.equal(before(token, rerouted), undefined);
    saved.y = 25;
    after(token, rerouted, {}, gm);
    await new Promise(resolve => setImmediate(resolve));
    const rejected = readLedger(flag);
    assert.equal(rejected.entries.ash.movement, null);
    assert.equal(rejected.events.length, 2);
    assert.match(warnings.at(-1), /different path/);
    combat.combatant = birch;
    handlers.get("combatTurnChange")(combat);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(readLedger(flag).entries.ash.movement, null);
    assert.equal(before(token, { ...path, id: "off-turn" }), false);
    assert.equal(warnings.length, 6);
    combat.round = 2;
    combat.combatant = ash;
    handlers.get("combatTurnChange")(combat);
    await new Promise(resolve => setImmediate(resolve));
    flag = JSON.stringify(run(readLedger(flag), "step", {}, { anchor: "token:200:25:0" }));
    const step = { ...path, id: "legal-step", passed: { distance: 5, cost: 5 },
      destination: { x: 200, y: 30, elevation: 0 } };
    assert.equal(before(token, step), undefined);
    saved.y = 30;
    after(token, step, {}, gm);
    await new Promise(resolve => setImmediate(resolve));
    assert.equal(readLedger(flag).entries.ash.movement, null);
    assert.equal(readLedger(flag).entries.ash.spent, 1);
    assert.equal(readLedger(flag).events.length, 2);
    assert.equal(warnings.length, 6);
    game.combat = null;
    handlers.get("deleteCombat")(combat);
    assert.equal(before(token, path), undefined);
  } finally {
    globalThis.setTimeout = setTimeout;
    for (const key of ["Hooks", "ui", "game"]) delete globalThis[key];
  }
});
