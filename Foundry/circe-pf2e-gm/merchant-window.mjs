// SPDX-License-Identifier: AGPL-3.0-only
import {formatCurrency, merchandisePrice} from "./currency.mjs";

const CATEGORIES = {armor:"Armor", backpack:"Containers", consumable:"Consumables",
    equipment:"Equipment", shield:"Shields", treasure:"Treasure", weapon:"Weapons"};

export function merchandiseRows(actor, kind, percent) {
    return (actor.inventory?.contents ?? []).filter(item =>
        item.isOfType("physical") && !item.isCurrency && item.isIdentified &&
        Number.isSafeInteger(item.quantity) && item.quantity > 0 && item.price?.value?.copperValue > 0)
        .map(item => ({item, category:CATEGORIES[item.type] ?? "Other",
            unit:merchandisePrice(item,1,kind,percent)}))
        .sort((a,b) => a.category.localeCompare(b.category) || a.item.name.localeCompare(b.item.name));
}

export async function merchandiseSource(item, merchant, packs, resolveUuid) {
    try {
        const uuid = item._stats?.compendiumSource ?? item.sourceId ?? item.flags?.core?.sourceId;
        const manifest = merchant?.flags?.["circe-pf2e-gm"]?.merchantProfile;
        const lot = manifest?.initialLots?.find(row => row.slug === item.slug);
        const source = uuid?.startsWith("Compendium.") ? await resolveUuid(uuid) :
            lot ? await packs.get(manifest.compendium)?.getDocument(lot.compendiumId) : null;
        return source?.uuid?.startsWith("Compendium.") && source.documentName === "Item" &&
            source.type === item.type && source.slug === item.slug ? source : null;
    } catch {
        return null;
    }
}

function node(tag, text, attrs = {}) {
    const element = document.createElement(tag);
    if (text) element.textContent = text;
    for (const [attribute,value] of Object.entries(attrs)) element.setAttribute(attribute,value);
    return element;
}

export function merchantWindowClass(ApplicationV2) {
    return class MerchantWindow extends ApplicationV2 {
        static DEFAULT_OPTIONS = {id:"circe-merchant-window", classes:["circe-merchant"],
            window:{title:"Merchant", resizable:true, minimizable:true}, position:{width:720,height:545}};

        kind = "buy";
        category = "";
        query = "";
        feedback = "";
        processing = false;

        async _renderHTML() {
            const {actor,merchant,offer} = this.session;
            const heading = node("h2",merchant.name);
            const funds = node("p",`${actor.name} · Available: ${formatCurrency(actor.inventory?.coins?.copperValue)}`);
            const root = node("div",null,{class:"circe-merchant-content"});
            const tabs = node("nav",null,{class:"tabs",role:"tablist","aria-label":"Trade"});
            for (const kind of ["buy","sell"]) {
                const button = node("button",kind === "buy" ? "Buy" : "Sell",
                    {type:"button",role:"tab","aria-selected":String(this.kind===kind)});
                button.disabled = this.processing;
                button.onclick = () => {
                    this.kind = kind;
                    this.category = this.query = "";
                    this.feedback = "";
                    void this.render();
                };
                tabs.append(button);
            }
            const feedback = node("p",this.feedback,{role:"status"});
            const toolbar = node("div",null,{class:"circe-merchant-filters"});
            const search = node("input",null,{type:"search",placeholder:"Search merchandise","aria-label":"Search merchandise"});
            search.value = this.query;
            const category = node("select",null,{"aria-label":"Merchandise category"});
            category.add(new Option("All categories",""));
            const source = this.kind === "buy" ? merchant : actor;
            const rows = merchandiseRows(source,this.kind,offer.pricePercent);
            for (const group of new Set(rows.map(row=>row.category))) category.add(new Option(group,group));
            const refresh = node("button","Refresh",{type:"button"});
            refresh.disabled = this.processing;
            refresh.onclick = () => void this.refreshOffer();
            category.value = this.category;
            toolbar.append(search,category,refresh);
            const table = node("table");
            const header = node("tr");
            for (const name of ["Item","Available","Unit price","Quantity","Total","Trade"]) {
                header.append(node("th",name,{scope:"col"}));
            }
            table.append(node("thead"));
            table.tHead.append(header);
            const body = table.createTBody();
            const presentations = await Promise.all(rows.map(row=>this.renderRow(row)));
            const sections = new Map();
            for (let index=0; index<rows.length; index++) {
                const group = rows[index].category;
                if (!sections.has(group)) {
                    const head = body.insertRow();
                    head.append(node("th",group,{scope:"rowgroup",colspan:"6"}));
                    sections.set(group,head);
                }
                body.append(presentations[index]);
            }
            const empty = node("p","No matching merchandise.");
            const filter = () => {
                this.query = search.value;
                this.category = category.value;
                const visible = new Set();
                rows.forEach(({item,category:group}, index) => {
                    const match = (!this.category || this.category === group) &&
                        item.name.toLocaleLowerCase().includes(this.query.trim().toLocaleLowerCase());
                    presentations[index].hidden = !match;
                    if (match) visible.add(group);
                });
                for (const [group,head] of sections) head.hidden = !visible.has(group);
                empty.hidden = visible.size > 0;
            };
            search.oninput = category.onchange = filter;
            filter();
            root.append(heading);
            if (offer.location) root.append(node("p",offer.location));
            root.append(funds,tabs,toolbar,feedback,table,empty);
            return root;
        }

        _replaceHTML(result, content) {
            content.replaceChildren(result);
        }

        async renderRow({item,unit}) {
            const {merchant,offer} = this.session;
            const row = node("tr");
            const title = row.insertCell();
            const label = node("span",null,{class:"circe-merchant-item"});
            if (item.img) label.append(node("img",null,{alt:"",src:item.img,width:"28",height:"28"}));
            const source = await merchandiseSource(item,this.kind === "buy" ? merchant : null,game.packs,globalThis.fromUuid);
            const link = source?.toAnchor?.() ?? node("span");
            link.textContent = item.name;
            link.setAttribute("aria-label",item.name);
            label.append(link);
            title.append(label);
            row.insertCell().textContent = String(item.quantity);
            row.insertCell().textContent = formatCurrency(unit);
            const quantity = node("input",null,{type:"number",min:"1",max:String(Math.min(9999,item.quantity)),
                step:"1","aria-label":`Quantity for ${item.name}`});
            quantity.value = "1";
            row.insertCell().append(quantity);
            const total = row.insertCell();
            const trade = node("button",this.kind === "buy" ? "Buy" : "Sell",{type:"button"});
            row.insertCell().append(trade);
            const price = () => quantity.validity.valid ? merchandisePrice(item,quantity.valueAsNumber,this.kind,offer.pricePercent) : null;
            const update = () => {
                const amount = price();
                total.textContent = formatCurrency(amount);
                trade.disabled = amount === null || this.processing;
                quantity.disabled = this.processing;
            };
            quantity.oninput = update;
            trade.onclick = () => {
                const amount = price();
                if (amount === null || this.processing) return;
                void this.checkout(item.id,quantity.valueAsNumber,amount);
            };
            update();
            return row;
        }

        async refreshOffer() {
            try {
                this.session.offer = await this.session.authorize(this.session.offer);
                this.feedback = "";
            } catch (error) {
                this.feedback = error.message;
            }
            if (this.rendered) await this.render();
        }

        async checkout(itemId, quantity, total) {
            if (this.processing) return;
            this.processing = true;
            this.feedback = "Verifying the transaction…";
            try {
                await this.render();
                this.feedback = await this.session.trade(this.kind,itemId,quantity,total);
            } catch (error) {
                this.feedback = error.message;
            } finally {
                try {
                    this.session.offer = await this.session.authorize(this.session.offer);
                } catch (error) {
                    this.feedback += " " + error.message;
                }
                this.processing = false;
                if (this.rendered) await this.render();
            }
        }
    };
}
