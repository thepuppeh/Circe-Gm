import test from "node:test";
import assert from "node:assert/strict";
import {
  ammunition, attackMarker, dealStrikeDamage, matchesStrikeMessage, prepareStrike, preparedStrikes, reloadOptions,
  rollStrike, strikeVariant,
} from "../Foundry/circe-pf2e-gm/combat-strikes.mjs";
import { applyCommand, finishOperation, newLedger, observeTurn, readLedger, remaining } from
  "../Foundry/circe-pf2e-gm/combat-actions.mjs";

function fixture() {
  const scene = { id: "pond" };
  const make = (name, actor, x) => ({
    name, id: name, uuid: "Scene.pond.Token." + name, parent: scene, actor, x, y: 0, elevation: 0,
    object: { distanceTo: () => 5 },
  });
  const actor = { type: "character", uuid: "Actor.lark", getReach: () => 5, getActiveTokens: () => [origin] };
  const origin = make("Lark", actor, 0);
  const target = make("Hag", { uuid: "Actor.hag", getStatistic: name => name === "armor" && { dc: { value: 17 } } }, 100);
  const dagger = { id: "dagger", name: "Dagger", slug: "dagger", type: "weapon", traits: new Set(["agile"]) };
  const maul = { ...dagger, id: "maul", name: "Maul", slug: "maul", traits: new Set() };
  const bow = { ...dagger, id: "bow", name: "Bow", slug: "bow", isRanged: true, range: { max: 360 }, system: { expend: 1 } };
  const fist = { id: "unarmed", name: "Fist", slug: "basic-unarmed", type: "weapon" };
  const action = (item, penalties = [0, -5, -10], props = {}) => ({
    type: "strike", ready: true, item, label: item.name, ...props, variants: penalties.map(penalty => ({
      penalty, label: "Native modifier " + (9 + penalty), roll() {},
    })),
  });
  actor.system = { actions: [action(dagger, [0, -4, -8]), action(maul), action(fist),
    action(bow), action({ ...maul, id: "stowed" }, [], { ready: false })] };
  const combatant = { id: "pc", actor, token: origin };
  const combat = { combatants: new Map([[combatant.id, combatant]]) };
  const plan = (id, count = 0, targetDoc = target) => prepareStrike({
    scene, combat, combatant, target: targetDoc, count, key: preparedStrikes(actor).find(s => s.item.id === id)?.key,
  });
  return { combat, actor, origin, target, bow, plan, action };
}

test("prepared PC strikes include fists, exclude stowed weapons and preserve native agile and NPC MAP variants", () => {
  const { actor, plan, action } = fixture();
  assert.deepEqual(preparedStrikes(actor).map(({ item }) => item.id), ["dagger", "maul", "unarmed", "bow"]);
  assert.equal(plan("unarmed").item.slug, "basic-unarmed");
  assert.deepEqual([0, 1, 2, 5].map(count => plan("dagger", count).variant.penalty), [0, -4, -8, -8]);
  assert.deepEqual([0, 1, 2].map(count => plan("maul", count).variant.penalty), [0, -5, -10]);
  actor.type = "npc";
  actor.system.actions = [action({ id: "tail", type: "melee", name: "Tail Sweep" }, [0])];
  assert.equal(strikeVariant(preparedStrikes(actor)[0], 3).index, 0);
});

test("get real target AC and PF2e distance, reject unreachable, off-scene, ambiguous attacker and hidden tokens", () => {
  const { actor, origin, target, bow, plan } = fixture();
  let measured;
  origin.object.distanceTo = (_, options) => { measured = options; return 10; };
  assert.throws(() => plan("dagger"), /beyond melee reach/);
  assert.deepEqual(measured, { reach: 5 });
  target.object.isAnimating = true;
  assert.throws(() => plan("dagger"), /finish moving/);
  target.object.isAnimating = false;
  actor.getReach = () => 10;
  assert.equal(plan("maul").distance, 10);
  origin.object.distanceTo = () => 130;
  bow.ammo = { quantity: 3, isAmmoFor: () => true };
  assert.equal(plan("bow").distance, 130);
  origin.object.distanceTo = () => 361;
  assert.throws(() => plan("bow"), /out of range/);
  assert.throws(() => plan("bow", 0, { ...target, parent: {} }), /visible, living token/);
  assert.throws(() => plan("bow", 0, { ...target, actor }), /visible, living token/);
  target.actor.hasCondition = slug => slug === "concealed";
  assert.throws(() => plan("bow"), /visibility/);
  target.actor.hasCondition = () => false;
  target.actor.getStatistic = () => null;
  assert.throws(() => plan("bow"), /verify the target’s AC/);
  actor.getActiveTokens = () => [{ uuid: "other", object: { controlled: true } }, origin];
  assert.throws(() => plan("bow"), /correct attacker/);
});

test("native ammo supply, accessible reload stock and hands are checked independently", () => {
  const { actor, bow, plan } = fixture();
  const compatible = { id: "bolts", quantity: 6, isAmmoFor: item => item === bow };
  const inaccessible = { ...compatible, id: "pack", isStowed: true };
  const spent = { ...compatible, id: "spent", quantity: 0 };
  const different = { ...compatible, id: "stones", isAmmoFor: () => false };
  assert.throws(() => plan("bow"), /Select compatible ammunition/);
  bow.ammo = different;
  assert.throws(() => plan("bow"), /incompatible/);
  bow.ammo = compatible;
  assert.equal(ammunition(plan("bow")).units, 6);
  bow.system.ammo = { capacity: 1 };
  bow.attach = () => {};
  bow.reload = "1";
  actor.inventory = [compatible, inaccessible, spent, different];
  actor.handsFree = 0;
  let reload = reloadOptions(preparedStrikes(actor).find(s => s.item === bow), actor);
  assert.deepEqual(reload.choices, [compatible]);
  assert.equal(reload.hands, false);
  assert.equal(reload.loaded, 0);
  bow.handsHeld = 2;
  bow.subitems = [{ ...compatible, quantity: 1 }];
  reload = reloadOptions(preparedStrikes(actor).find(s => s.item === bow), actor);
  assert.deepEqual([reload.hands, reload.loaded, reload.capacity, reload.cost], [true, 1, 1, 1]);
  bow.traits = new Set(["repeating"]);
  assert.equal(reloadOptions(preparedStrikes(actor).find(s => s.item === bow), actor), null);
});

test("only the exact native attack card author, token pair, operation and verified DC qualify", async () => {
  const { plan, origin, target } = fixture();
  const strike = plan("dagger");
  const marker = attackMarker("test-hit");
  let handler;
  globalThis.Hooks = { on(_, fn) { handler = fn; return 1; }, off() { handler = null; } };
  globalThis.game = { user: { id: "GM", settings: { showCheckDialogs: true } } };
  const context = { type: "attack-roll", action: "strike", origin: { token: origin.uuid },
    target: { token: target.uuid }, options: [marker], dc: { value: 17 } };
  for (const degree of [0, 1, 2, 3]) {
    const roll = { total: 14 + degree, degreeOfSuccess: degree };
    const card = { author: { id: "GM" }, flags: { pf2e: { context } }, rolls: [roll] };
    assert(!matchesStrikeMessage(card, strike, "other", "GM"));
    assert(!matchesStrikeMessage(card, strike, "test-hit", "player"));
    assert(!matchesStrikeMessage(card, { ...strike, target: origin }, "test-hit", "GM"));
    strike.variant.roll = async options => {
      assert.equal(options.target, target.object);
      assert.deepEqual(options.options, [marker]);
      assert.equal(options.event.shiftKey, true);
      handler({ ...card, author: { id: "player" } });
      handler(card);
      return roll;
    };
    assert.equal((await rollStrike(strike, "test-hit")).degree, degree);
    assert.equal(handler, null);
  }
  strike.variant.roll = async () => ({ total: 24, degreeOfSuccess: 2 });
  await assert.rejects(rollStrike(strike, "test-hit"), /could not be matched/);
});

test("critical damage passes a typed roll and native options to the exact target actor", async () => {
  const { target, plan } = fixture();
  const strike = plan("maul", 1);
  globalThis.game = { user: { settings: {} } };
  const roll = { total: 12, instances: [{ type: "bludgeoning" }] };
  const context = { options: ["self:trait:orc", "target:ignored", "critical-specialization"] };
  strike.action.critical = options => {
    assert.equal(options.target, target.object);
    assert.equal(options.checkContext, context);
    assert.equal(options.mapIncreases, 1);
    assert.equal(options.createMessage, false);
    return roll;
  };
  target.actor.system = { attributes: { hp: { value: 29, temp: 3 } } };
  target.actor.applyDamage = async options => {
    assert.equal(options.token, target);
    assert.equal(options.damage, roll);
    assert.equal(options.outcome, "criticalSuccess");
    assert.deepEqual([...options.rollOptions], ["critical-specialization", "origin:trait:orc"]);
    target.actor.system.attributes.hp = { value: 27, temp: 0 };
  };
  const attack = { degree: 3, message: { flags: { pf2e: { context } } } };
  let validations = 0;
  await assert.rejects(dealStrikeDamage(strike, attack, () => ++validations === 1), /target changed/);
  assert.equal(target.actor.system.attributes.hp.value, 29);
  assert.deepEqual(await dealStrikeDamage(strike, attack, () => true), { rolled: 12, hpLost: 2, tempLost: 3 });
});

const turn = (id, round = 1) => ({ id, round, key: round + ":" + id });
const start = () => observeTurn(newLedger(), turn("pc"), {});
function run(ledger, kind, id, fields = {}) {
  return applyCommand(ledger, { kind, id, actor: ledger.turn.id, turn: ledger.turn.key,
    sequence: ledger.sequence, ...fields }, { turn: ledger.turn, conditions: {}, reactionIds: ["interrupt"] });
}

test("durable reservation spends once, cancelled rolls refund and uncertain rolls never replay", () => {
  let ledger = run(start(), "strike", "request-1");
  ledger = readLedger(JSON.stringify(ledger));
  assert.equal(run(ledger, "strike", "request-1"), ledger);
  assert.throws(() => run(ledger, "strike", "request-2"), /interrupted/);
  assert.equal(remaining(ledger.entries.pc), 2);
  assert.equal(ledger.entries.pc.attacks, 1);
  ledger = finishOperation(ledger, "request-1", "cancelled");
  assert.equal(remaining(ledger.entries.pc), 3);
  assert.equal(ledger.entries.pc.attacks, 0);
  ledger = run(ledger, "strike", "request-2");
  ledger = finishOperation(ledger, "request-2", "review");
  assert.equal(finishOperation(ledger, "request-2", "cancelled"), ledger);
  assert.equal(remaining(ledger.entries.pc), 2);
  ledger = run(ledger, "attack-activity", "grapple", { cost: 1 });
  ledger = run(ledger, "reload", "load", { cost: 1 });
  assert.equal(ledger.entries.pc.attacks, 2);
  ledger = finishOperation(ledger, "load", "complete");
  assert.throws(() => run(ledger, "strike", "dry"), /Not enough/);
  ledger = observeTurn(ledger, turn("pc", 2), {});
  assert.equal(ledger.entries.pc.attacks, 0);
  assert.equal(remaining(ledger.entries.pc), 3);
});

test("authorized reaction spends no normal action or MAP and cannot repeat after reload", () => {
  let ledger = finishOperation(run(start(), "strike", "initial"), "initial", "complete");
  ledger = observeTurn(ledger, turn("enemy"), {});
  ledger = run(ledger, "trigger", "passing", { description: "Leaves threatened space" });
  assert.throws(() => run(ledger, "strike", "off", { actor: "pc" }), /current combatant/);
  ledger = run(ledger, "strike", "interrupt", { actor: "pc", reactionItem: "interrupt", event: "passing" });
  ledger = readLedger(JSON.stringify(finishOperation(ledger, "interrupt", "complete")));
  assert.equal(ledger.entries.pc.attacks, 1);
  assert.equal(ledger.entries.pc.spent, 1);
  assert.equal(ledger.entries.pc.reaction, false);
  assert.throws(() => run(ledger, "strike", "repeat", { actor: "pc", reactionItem: "interrupt", event: "passing" }), /already used/);
});
