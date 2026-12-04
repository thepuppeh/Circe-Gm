// SPDX-License-Identifier: AGPL-3.0-only
import test from "node:test";
import assert from "node:assert/strict";
import {formatCurrency, merchandisePrice, parseCurrency} from "../Foundry/circe-pf2e-gm/currency.mjs";
import {merchandiseRows, merchandiseSource, merchantWindowClass} from "../Foundry/circe-pf2e-gm/merchant-window.mjs";
import {eligibleMerchandise} from "../Foundry/circe-pf2e-gm/merchant-stock.mjs";

class Coins {
    constructor(copperValue) { this.copperValue = copperValue; }
    static fromPrice(price, quantity) { return new Coins(Math.floor(price.value.copperValue * quantity / price.per)); }
    scale(multiplier) { return new Coins(Math.floor(this.copperValue * multiplier)); }
}

function item(name,type,price=250,quantity=4,per=1) {
    return {name,type,quantity,isIdentified:true,isOfType:kind=>kind==="physical",
        slug:name.toLowerCase(),price:{value:new Coins(price),per}};
}

test("PF2e quotable totals and denominations use exact copper under both trade directions",()=>{
    const sword = item("Steel sword","weapon");
    assert.equal(formatCurrency(1257),"1 pp 2 gp 5 sp 7 cp");
    assert.equal(formatCurrency(250),"2 gp 5 sp");
    assert.equal(formatCurrency(0),"0 cp");
    assert.equal(formatCurrency(null),"Unavailable");
    assert.equal(parseCurrency("1 pp 2 gp 5 sp 7 cp"),1257);
    assert.equal(parseCurrency("2 gp 5 sp"),250);
    assert.equal(parseCurrency("2 gp and 5 sp"),null);
    assert.equal(parseCurrency("1 gp 1 gp"),null);
    assert.equal(merchandisePrice(sword,2,"buy",100),500);
    assert.equal(merchandisePrice(sword,2,"sell",100),250);
    assert.equal(merchandisePrice(sword,2,"buy",90),450);
    assert.equal(merchandisePrice(sword,2,"sell",90),275);
    assert.equal(merchandisePrice(item("Arrows","consumable",10,8,2),3,"buy",100),15);
});

test("merchant rows sort by category then name and exclude coin, depleted and unidentified items",()=>{
    const rows = merchandiseRows({inventory:{contents:[
        item("Sword","weapon"),item("Dagger","weapon"),item("Hide","armor"),
        item("Empty","weapon",300,0),{...item("Gold","treasure"),isCurrency:true},
        {...item("Unknown","equipment"),isIdentified:false},
    ]}},"buy",100);
    assert.deepEqual(rows.map(({item,category})=>[category,item.name]),
        [["Armor","Hide"],["Weapons","Dagger"],["Weapons","Sword"]]);
});

test("compendium links require a resolved item matching the live item's type and slug",async()=>{
    const dagger = {...item("Dagger","weapon"),sourceId:"Compendium.pf2e.equipment-srd.Item.dagger"};
    const source = {uuid:dagger.sourceId, documentName:"Item", type:"weapon",slug:"dagger"};
    assert.equal(await merchandiseSource(dagger,null,new Map(),async()=>source),source);
    assert.equal(await merchandiseSource(dagger,null,new Map(),async()=>({...source,slug:"torch"})),null);
    assert.equal(await merchandiseSource(dagger,null,new Map(),async()=>{throw Error("missing");}),null);
    const merchant = {flags:{"circe-pf2e-gm":{merchantProfile:{compendium:"pf2e.equipment-srd",
        initialLots:[{slug:"dagger",compendiumId:"dagger"}]}}}};
    const packs = new Map([["pf2e.equipment-srd",{getDocument:async()=>source}]]);
    assert.equal(await merchandiseSource(item("Dagger","weapon"),merchant,packs,async()=>null),source);
});

test("window serializes checkout and refreshes the offer only after the outcome",async()=>{
    const Base = class { rendered=true; renders=0; async render(){this.renders++;} };
    const Window = merchantWindowClass(Base);
    const shop = new Window();
    const order = [];
    let confirmed;
    shop.session = {offer:{merchant:"a"},trade:()=>{order.push("trade");return new Promise(ok=>confirmed=ok);},
        authorize:async offer=>{order.push("refresh");return {...offer,pricePercent:100};}};
    const pending = shop.checkout("dagger",2,40);
    await shop.checkout("dagger",2,40);
    assert.deepEqual(order,["trade"]);
    assert.equal(shop.processing,true);
    confirmed("Foundry confirmed the purchase.");
    await pending;
    assert.deepEqual(order,["trade","refresh"]);
    assert.equal(shop.processing,false);
    assert.equal(shop.feedback,"Foundry confirmed the purchase.");
    assert.equal(shop.renders,2);
});

test("smith stock excludes bombs and unusual advanced weapons without changing legacy opening manifests",()=>{
    const specialty = {staples:["dagger"],types:["weapon","armor","shield"]};
    const smith = {specialization:"smith",levelLimit:4,rarity:["common"],context:{}};
    const entry = (slug,group,category,traits=[])=>({type:"weapon",system:{slug,group,category,
        traits:{rarity:"common",value:traits},level:{value:1}}});
    const bomb = entry("bottled-lightning","bomb","martial",["alchemical","bomb"]);
    const advanced = entry("advanced-axe","axe","advanced");
    assert.equal(eligibleMerchandise(bomb,smith,specialty),false);
    assert.equal(eligibleMerchandise(bomb,smith,specialty,true),true);
    assert.equal(eligibleMerchandise(advanced,smith,specialty),false);
    assert.equal(eligibleMerchandise(advanced,{...smith,craft:"weaponsmith"},specialty),true);
    assert.equal(eligibleMerchandise(entry("dagger","knife","simple"),smith,specialty),true);
});
