// SPDX-License-Identifier: AGPL-3.0-only
const COINS = {pp:1000,gp:100,sp:10,cp:1};

export function formatCurrency(copper) {
    if (!Number.isSafeInteger(copper) || copper < 0) return "Unavailable";
    const parts = [];
    for (const [label, value] of Object.entries(COINS)) {
        const quantity = Math.floor(copper / value);
        if (quantity) parts.push(`${quantity} ${label}`);
        copper %= value;
    }
    return parts.join(" ") || "0 cp";
}

export function parseCurrency(value) {
    if (typeof value !== "string" ||
        !/^\d{1,8}\s*(?:pp|gp|sp|cp)(?:\s+\d{1,8}\s*(?:pp|gp|sp|cp)){0,3}$/i.test(value.trim())) return null;
    const seen = new Set();
    let copper = 0;
    for (const [,quantity,label] of value.toLowerCase().matchAll(/(\d{1,8})\s*(pp|gp|sp|cp)/g)) {
        if (seen.has(label)) return null;
        seen.add(label);
        copper += Number(quantity) * COINS[label];
    }
    return copper > 0 && Number.isSafeInteger(copper) ? copper : null;
}

export function merchandisePrice(item, quantity, kind, percent) {
    if (!item.isIdentified || !Number.isSafeInteger(quantity) || quantity < 1 ||
        !Number.isInteger(percent) || percent < 1 || percent > 199) return null;
    const value = item.price?.value;
    if (!value || typeof value.constructor.fromPrice !== "function") return null;
    const quote = value.constructor.fromPrice(item.price, quantity);
    const price = percent === 100
        ? (kind === "sell" ? quote.scale(0.5) : quote).copperValue
        : Math.floor(quote.copperValue * (kind === "sell" ? 200-percent : percent) / (kind === "sell" ? 200 : 100));
    if (!Number.isSafeInteger(price) || price < 0) return null;
    return kind === "buy" && percent !== 100 ? Math.max(1,price) : price || null;
}
