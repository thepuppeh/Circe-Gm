// SPDX-License-Identifier: AGPL-3.0-only
export function eligibleMerchandise(entry, profile, specialty, legacy=false) {
    const system = entry.system ?? {};
    const level = system.level?.value;
    const rarity = system.traits?.rarity;
    if (!Number.isInteger(level) || level < 0 || level > profile.levelLimit || !profile.rarity.includes(rarity)) return false;
    const staple = specialty.staples.includes(system.slug);
    if (!staple && (!specialty.types.includes(entry.type) ||
        (profile.specialization === "apothecary" && !["potion","elixir","oil"].includes(system.category)))) return false;
    if (legacy || profile.specialization !== "smith") return true;
    const traits = new Set(system.traits?.value);
    if (["alchemical","bomb","consumable","magical"].some(trait=>traits.has(trait))) return false;
    if (system.group === "bomb" || system.category === "advanced") {
        const training = [profile.craft,profile.context?.trade,profile.context?.trade_connections]
            .join(" ").toLowerCase().match(/[\p{L}\p{N}]+/gu) ?? [];
        return system.category === "advanced" && system.group !== "bomb" &&
            training.some(word=>["weaponsmith","weaponry","armaments"].includes(word));
    }
    if (profile.craft === "weaponsmith") return entry.type === "weapon";
    if (profile.craft === "armorer") return ["armor","shield"].includes(entry.type);
    return true;
}
