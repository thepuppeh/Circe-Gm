// SPDX-License-Identifier: AGPL-3.0-only
import assert from "node:assert/strict";
import test from "node:test";
import {applyVerifiedHealing, capturedHealing, executeInventory, inventoryRecovery, inventorySnapshot, parseInventoryCommand, planInventory} from "../Foundry/circe-pf2e-gm/inventory.mjs";

class Coins {
    constructor(cp) { this.copperValue = cp; }
    static fromPrice(price, quantity) { return price.value.scale(quantity / price.per); }
    scale(count) { return new Coins(Math.floor(this.copperValue * count)); }
}
class Bulk {
    constructor(max) { this.max = max; }
    static computeTotalBulk(items) { return {normal:items.reduce((sum, item) => sum + item.quantity, 0)}; }
}
function item(name, quantity, type="weapon") {
    const doc = {name, id:name, quantity, isIdentified:true, type, isEquipped:false, handsHeld:0,
        price:{value:new Coins(100), per:1}, system:{usage:{type:"held", hands:1}, uses:{value:1,max:1}},
        isOfType:(...kinds) => kinds.includes("physical") || kinds.includes(type),
        clone(updates) { return {...this, quantity:updates["system.quantity"]}; }};
    doc.consume = async count => { doc.quantity -= count; };
    doc.isAmmoFor = other => other?.name === "Bow";
    return doc;
}
function actor(name, type, coins, max=20) {
    const journal = {};
    const contents = [];
    return {name, uuid:"Actor."+name, isOwner:true, handsFree:1, isMerchant:type === "merchant", isLoot:type === "pile",
        isOfType:(...kinds) => kinds.includes(type === "merchant" || type === "pile" ? "loot" : type),
        items:{contents}, getFlag:() => journal.value, setFlag:async (_scope, _key, value) => {journal.value=value;},
        inventory:{coins:new Coins(coins), bulk:new Bulk(max), filter:callback=>contents.filter(callback),
            async removeCoins(payment) {
                if (this.coins.copperValue < payment.cp) return false;
                this.coins.copperValue-=payment.cp;
                return true;
            },
            async addCoins(payment) { this.coins.copperValue+=payment.cp; }},
        async transferItemToActor(target, doc, quantity, _slot, _new, buy) {
            if (buy) {
                const payment={cp:doc.price.value.copperValue*quantity};
                if (!await target.inventory.removeCoins(payment)) return null;
                await this.inventory.addCoins(payment);
            }
            const existing = target.items.contents.find(entry => entry.id === doc.id);
            doc.quantity-=quantity;
            if (existing) { existing.quantity+=quantity; return existing; }
            const copy={...doc,quantity};
            target.items.contents.push(copy);
            return copy;
        },
        async changeCarryType(doc,{carryType,inSlot,handsHeld}) {
            doc.isEquipped=carryType === "held" || Boolean(inSlot);
            doc.handsHeld=handsHeld ?? 0;
        }};
}

test("trade quotes use live stock, native price and both balances", async () => {
    const hero=actor("Hero","character",400), shop=actor("Smith","merchant",100);
    shop.items.contents.push(item("Dagger",4));
    const buy=parseInventoryCommand("I buy 2 Dagger from Smith.");
    const plan=planInventory(hero,buy,[hero,shop]);
    const before=inventorySnapshot(plan);
    const receipt=await executeInventory(hero,"buy-1",plan,before,"circe");
    assert.equal(receipt.state,"completed");
    assert.equal(receipt.receipt.price_cp,200);
    assert.equal((await executeInventory(hero,"buy-1",plan,before,"circe")).state,"completed");
    assert.equal(hero.items.contents[0].quantity,2);
    assert.equal(hero.inventory.coins.copperValue,200);
    const sale=planInventory(hero,parseInventoryCommand("(sell Dagger | Smith | 1)"),[hero,shop]);
    assert.equal((await executeInventory(hero,"sell-1",sale,inventorySnapshot(sale),"circe")).state,"completed");
    assert.equal(hero.inventory.coins.copperValue,250);
    assert.equal(shop.items.contents[0].quantity,3);
    const negotiated=planInventory(hero,parseInventoryCommand("(buy Dagger | Smith | 1 | 7 sp)"),[hero,shop]);
    assert.equal((await executeInventory(hero,"buy-2",negotiated,inventorySnapshot(negotiated),"circe")).state,"completed");
    assert.equal(hero.inventory.coins.copperValue,180);
    assert.equal(shop.items.contents[0].quantity,2);
    assert.throws(()=>planInventory(hero,parseInventoryCommand("(buy Dagger | Smith | 1 | -1 cp)"),[hero,shop]), /Use/);
});

test("refuse empty stock, insufficient money, unsafe bulk and polite dialogue", () => {
    const hero=actor("Hero","character",20,1), shop=actor("Smith","merchant",50);
    shop.items.contents.push(item("Dagger",4));
    const plan=text=>planInventory(hero,parseInventoryCommand(text),[hero,shop]);
    assert.throws(()=>plan("(buy Rope | Smith)"), /No item/);
    assert.throws(()=>plan("(buy Dagger | Smith | 5)"), /only 4/);
    assert.throws(()=>plan("(buy Dagger | Smith | 2)"), /maximum Bulk/);
    assert.throws(()=>plan("(buy Dagger | Smith)"), /insufficient funds/);
    assert.equal(parseInventoryCommand("May I buy some rope from you?"),null);
    assert.equal(parseInventoryCommand('"I buy some rope from Smith," I joke.'),null);
});

test("native loot, gift and drop move one owned stack without recreating stock", async () => {
    const hero=actor("Hero","character",0), other=actor("Scout","npc",0), pile=actor("Cache","pile",0);
    pile.items.contents.push(item("Rope",3));
    for (const [index,text] of ["(loot Rope | Cache | 3)","(gift Rope | Scout)","(drop Rope | Cache)"].entries()) {
        const plan=planInventory(hero,parseInventoryCommand(text),[hero,other,pile]);
        assert.equal((await executeInventory(hero,String(index),plan,inventorySnapshot(plan),"circe")).state,"completed");
    }
    assert.equal(hero.items.contents[0].quantity,1);
    assert.equal(other.items.contents[0].quantity,1);
    assert.equal(pile.items.contents[0].quantity,1);
});

test("equipment switches use native carry changes and ammo requires a compatible equipped weapon", async () => {
    const hero=actor("Hero","character",0);
    const dagger=item("Dagger",1), bow=item("Bow",1), arrows=item("Arrows",4,"ammo");
    hero.items.contents.push(dagger,bow,arrows);
    const plan=text=>planInventory(hero,parseInventoryCommand(text),[hero]);
    assert.throws(()=>plan("(ammo Arrows | Bow)"), /compatible weapon/);
    for (const [index,text] of ["(equip Dagger)","(switch Dagger | Bow)","(ammo Arrows | Bow | 2)","(unequip Bow)"].entries()) {
        const action=plan(text);
        assert.equal((await executeInventory(hero,String(index),action,inventorySnapshot(action),"circe")).state,"completed");
    }
    assert.equal(arrows.quantity,2);
    assert.equal(dagger.isEquipped,false);
    assert.equal(bow.isEquipped,false);
});

test("a partial mutation is held for reconciliation and never replays", async () => {
    const hero=actor("Hero","character",500), shop=actor("Smith","merchant",10);
    shop.items.contents.push(item("Dagger",2));
    shop.transferItemToActor=async () => { await hero.inventory.removeCoins({cp:100}); throw new Error("offline"); };
    const plan=planInventory(hero,parseInventoryCommand("(buy Dagger | Smith)"),[hero,shop]);
    const before=inventorySnapshot(plan);
    assert.equal((await executeInventory(hero,"original",plan,before,"circe")).state,"review");
    assert.equal((await executeInventory(hero,"original",plan,before,"circe")).state,"review");
    assert.equal(hero.inventory.coins.copperValue,400);
    await assert.rejects(executeInventory(hero,"new",plan,before,"circe"),/reconciliation/);
});

test("a disconnected quoted trade preserves confirmed coin movements for GM reconciliation", async () => {
    const hero=actor("Hero","character",302), shop=actor("Smith","merchant",50);
    shop.items.contents.push(item("Dagger",4));
    shop.transferItemToActor = async () => { throw new Error("item write failed"); };
    const command=parseInventoryCommand("(buy Dagger | Smith | 2 | 2 gp 5 sp)");
    const plan=planInventory(hero,command,[hero,shop]);
    assert.equal(plan.price,250);
    const before=inventorySnapshot(plan);
    const interrupted=await executeInventory(hero,"quote-rollback",plan,before,"circe");
    assert.equal(interrupted.state,"review");
    assert.deepEqual(interrupted.confirmed,["payer debit","payee credit"]);
    assert.equal(interrupted.issued,"item transfer");
    assert.equal(inventoryRecovery(interrupted),"review");
    assert.equal(hero.inventory.coins.copperValue,52);
    assert.equal(shop.inventory.coins.copperValue,300);
    assert.equal(shop.items.contents[0].quantity,4);
    hero.items.contents.push(item("Sword",1));
    assert.throws(()=>planInventory(hero,parseInventoryCommand("(sell Sword | Smith | 1 | 4 gp)"),[hero,shop]),
        /Smith has insufficient funds for 4 gp/);
});
test("natural potion labels resolve to owned consumables and verify native activation", async () => {
    const hero=actor("Hero","character",0);
    const potion=item("Healing Potion (Minor)",2,"consumable");
    potion.category="potion";
    hero.items.contents.push(potion);
    const command={kind:"use",fields:["minor healing potion"]};
    const plan=()=>planInventory(hero,command,[hero]);
    hero.handsFree=0;
    assert.throws(plan, /free hand/);
    hero.handsFree=1;
    assert.equal(plan().activation.draw,true);
    potion.container={actor:hero,isOfType:()=>true,system:{traits:{value:["extradimensional"]}}};
    assert.throws(plan, /cannot reach/);
    delete potion.container;
    potion.isHeld=true;
    potion.isEquipped=true;
    hero.hasCondition=(...conditions)=>conditions.includes("sickened");
    assert.throws(plan, /sickened/);
    hero.hasCondition=()=>false;
    const action=plan();
    assert.equal((await executeInventory(hero,"potion",action,inventorySnapshot(action),"circe")).state,"completed");
    assert.equal(potion.quantity,1);
    potion.consume=async ()=>{};
    assert.equal((await executeInventory(hero,"noop",action,inventorySnapshot(action),"circe")).state,"review");
    assert.equal(potion.quantity,1);
    potion.quantity=0;
    assert.throws(plan, /No Healing Potion/);
});

test("native roll provenance and final HP are checked at low, nearly full, and full HP", async () => {
    const hero=actor("Hero","character",0);
    hero.id="hero";
    const potion={uuid:"Actor.hero.Item.potion"};
    const roll={total:7,kinds:new Set(["healing"])};
    const message={id:"card",speaker:{actor:"other"},flags:{pf2e:{origin:{uuid:potion.uuid}}},rolls:[roll],
        updateSource:patch=>{message.update=patch;}};
    assert.equal(capturedHealing(message,hero,potion,"circe","abc"),false);
    message.speaker.actor=hero.id;
    assert.equal(capturedHealing(message,hero,potion,"circe","abc"),true);
    assert.equal(message.update["flags.pf2e.suppressDamageButtons"],true);
    for (const [value,after] of [[1,8],[9,10],[10,10]]) {
        hero.system={attributes:{hp:{value,max:10}}};
        let applied=0;
        hero.applyDamage=async ({damage,item})=>{
            assert.equal(item,potion);
            applied++;
            hero.system.attributes.hp.value=Math.min(10,value-damage);
        };
        assert.deepEqual(await applyVerifiedHealing(hero,potion,message,{value,max:10}),
            {rolled:7,before:value,after,max:10,message_id:"card"});
        assert.equal(applied, value===10 ? 0 : 1);
    }
    await assert.rejects(applyVerifiedHealing(hero,potion,message,{value:3,max:10}), /HP changed/);
});

test("losing the final journal acknowledgement preserves an executing intent without replaying native writes", async () => {
    const hero=actor("Hero","character",500), shop=actor("Smith","merchant",10);
    shop.items.contents.push(item("Dagger",2));
    const plan=planInventory(hero,parseInventoryCommand("(buy Dagger | Smith)"),[hero,shop]);
    const before=inventorySnapshot(plan), persist=hero.setFlag;
    hero.setFlag=async (scope,key,value)=>{
        if (value.restarted.state==="completed") throw Error("process lost after native write");
        await persist(scope,key,value);
    };
    await assert.rejects(executeInventory(hero,"restarted",plan,before,"circe"),/process lost/);
    const entry=hero.getFlag().restarted;
    assert.equal(entry.state,"executing");
    assert.equal(inventoryRecovery(entry),"review");
    assert.equal((await executeInventory(hero,"restarted",plan,before,"circe")).state,"executing");
    assert.equal(hero.items.contents[0].quantity,1);
    assert.equal(hero.inventory.coins.copperValue,400);
    assert.equal(inventoryRecovery({state:"pending",protocol:2}),"close");
    assert.equal(inventoryRecovery({state:"pending"}),"review");
});
