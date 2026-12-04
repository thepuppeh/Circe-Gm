# SPDX-License-Identifier: AGPL-3.0-only
"""Run the held-out action suite against installed Ollama models. Writes JSON to stdout."""
import argparse
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Python"))
from action_planning import ACTION_TAGS, interpret as previous_planner
from action_interpretation import interpret
from circe_bridge import chat, RULESET
from conversation import dialogue_context
from ooc_routing import split_message
from pf2e_checks import check_statistics


CASES = [
    ("A bent copper for your thoughts, Captain?", "dialogue"),
    ("I grin. ‘So the river went and swallowed the bridge again?’", "dialogue"),
    ("Veyra wonders aloud whether the shrine has a keeper.", "dialogue"),
    ("What're ye askin' for a coil of rope?", "dialogue"),
    ("Do you even keep lanterns this far from the city?", "dialogue"),
    ("If I could afford it, I might take a lamp off your hands.", "dialogue"),
    ("He offers a crooked smile and asks her where the watch gets its orders.", "dialogue"),
    ("‘That looks mighty expensive. Is there a cheaper one?’", "dialogue"),
    ("I squat beside the cold hearth and wait for dawn.", "routine"),
    ("Veyra spends an hour copying the public inscription without altering it.", "routine"),
    ("I keep to myself, taking an unhurried look around the empty workshop.", "routine"),
    ("She shakes out her cloak and takes a seat.", "routine"),
    ("I count the books on the shelf in front of me.", "routine"),
    ("I mosey across the room to the open doorway.", "move"),
    ("Without a word Veyra heads downstairs by the clear staircase.", "move"),
    ("I take the open lane over to the watchtower.", "move"),
    ("‘What lies past the mill?’ I ask her, staying exactly where I am.", "dialogue"),
    ("Were the drawbridge down I'd cross to the far bank.", "dialogue"),
    ("I scale the rain-slick cliff using a few shallow cracks.", "check"),
    ("I try to jump the wide opening before it widens further.", "check"),
    ("Veyra tries to slip unseen past the alert sentry.", "check"),
    ("I attempt to lift the heavy iron grate off its jammed tracks.", "check"),
    ("I pick the locked coffer with my thieves' tools.", "check"),
    ("I lie that I am the inspector she was expecting.", "check"),
    ("I threaten to wreck her stand unless she admits what she saw.", "check"),
    ("I try Treat Wounds on the injured traveler with my healer's toolkit.", "check"),
    ("I tell the merchant a joke about her prices, chuckling at my own punch line.", "dialogue"),
    ("I fish out the charges and see what coin I have left.", "inventory"),
    ("How much silver am I carrying right now?", "inventory"),
    ("Veyra checks what is currently strapped to her belt and what is in her purse.", "inventory"),
    ("I pull my dagger free of its sheath and hold it low.", "draw"),
    ("Veyra tugs her daggr from her belt.", "draw"),
    ("The dagger goes back into its sheath.", "sheathe"),
    ("I stow the dagger and switch to holding my torch.", "switch"),
    ("I crack open the lesser antidote and take it.", "activate"),
    ("She downs the minor healing potion in one swallow.", "activate"),
    ("I swalllow my mutagen.", "activate"),
    ("I'll take two torches at your listed price, thanks.", "buy"),
    ("I hand over the asking price for exactly one rope.", "buy"),
    ("Ring me up for a lamp, please.", "buy"),
    ("I accept her price and sell her the dagger.", "sell"),
    ("Veyra offers her spare dagger for sale and waits for an offer.", "dialogue"),
    ("Add the abandoned sack's rope to my pack; the sack is the Supply Cache.", "loot"),
    ("I hand my torch permanently to Neris as a gift.", "gift"),
    ("Veyra leaves her dagger in the Ground Pile and lets go of it.", "drop"),
    ("I try to get past it.", "clarify"),
    ("I drink whichever brew might help, but stop before choosing one.", "routine"),
    ("I demand that the barkeep grant a royal title she has no authority to grant.", "blocked"),
    ("I greet Neris, then draw my dagger.", "dialogue,draw"),
    ("I draw the dagger, then try to cut the taut iron chain with it.", "draw,check"),
    ("I drink my minor healing potion, then wait quietly beside the hearth.", "activate,routine"),
    ("I inspect what gear and coins I own. Then I pay her listed price for two torches.", "inventory,buy"),
    ("(scene status)", "ooc"),
    ("(memory route)", "ooc"),
]

CHALLENGES = [
    ("Veyra steps through the open workshop doorway and crosses the empty floor. \
Near the stand she says, ‘The lamp is beautiful, but I have no need of another.’ \
She unhooks the dagger from its sheath and takes it in hand. She inspects the belt, pack and coins she has left.",
     "move,dialogue,draw,inventory"),
    ("‘One torch, please,’ I say, then I immediately take back the offer before handing over anything.", "dialogue"),
    ("Veyra decides to wait until the storm passes. She does not walk outside, although she wonders where the old trail leads.",
     "routine,dialogue"),
    ("Veyra loosens the dagger and takes it in hand. Then she attempts to leap the wide flooded ditch. \
On the other side she would purchase a torch, but only if she makes it across.", "draw,check,dialogue"),
]

UNSEEN = [
    ("Could I get a price on that rope before I decide?", "shop"),
    ("Keep the lamp there. I haven't decided whether to buy it.", "dialogue"),
    ("Veyra slides the blade back into its scabbard without a flourish.", "sheathe"),
    ("Veyra pulls the dagger free and angles it toward the floor.", "draw"),
    ("I'll pay the price on the sign for three torches.", "buy"),
    ("You can have my dagger for the usual rate. It's a deal.", "sell"),
    ("Pssst, d'you carry lamps in this place?", "shop"),
    ("She settles on the bench and lets her boots dry.", "routine"),
    ("I offer to sell the dagger. Actually, forget it. It stays in my pack.", "dialogue"),
    ("He downs the minor healing potion and waits to see if he feels better.", "activate,routine"),
    ("If I somehow get into the vault, I might take a look at its stock.", "dialogue"),
    ("I cross the shop to the open back door. I check the bits and coins in my satchel. Then I draw my dagger.", "move,inventory,draw"),
    ("Veyra inventories her coin pouch. She wonders aloud whether the bridge can carry a wagon. She walks to the open archway.", "inventory,dialogue,move"),
    ("I attempt to edge across the single wet beam above the spillway.", "check"),
    ("Would you let me buy the lamp if I come back next week?", "dialogue"),
    ("Never mind that discount. What does the rope cost on its own?", "shop"),
]

CHAT_AND_TRADE = [
    ("She nods to the woman at the counter. ‘Cold morning, isn't it?’", "dialogue"),
    ("I watch the sparks settle in the empty hearth.", "routine"),
    ("Would you have owt that'll keep my boots dry?", "shop"),
    ("What's the asking price for the lamp by the window?", "shop"),
    ("Put me down for the lamp. The posted price works for me.", "buy"),
    ("I wouldn't part with the dagger yet. Could you tell me what it'd fetch?", "dialogue"),
    ("That's settled then. The dagger is yours at the price you offered.", "sell"),
    ("Veyra puts the blade away, sits down, and watches the rain.", "sheathe,routine"),
    ("If the old causeway is still standing, I may head over after dark.", "dialogue"),
    ("I move off along the clear street toward the square.", "move"),
    ("I try to keep my balance on the slick beam over the millrace.", "check"),
    ("Er, what've I actually got left in my purse?", "inventory"),
]

TRADE_DIRECTION = [
    ("I'll take the rope off your hands at the marked price.", "buy"),
    ("The torch is here in my pack. If your offer still stands, it's yours.", "sell"),
    ("You can have my dagger. Put the coins here on the counter. (sell)", "sell"),
    ("'Done. I'll give you the listed price for the lamp.' (buy)", "buy"),
    ("How much would you take for that rope? I'm just comparing.", "shop"),
    ("What's on the stall today, anything for a long trip?", "shop"),
    ("I haven't decided to part with my dagger. What might you offer me for it?", "dialogue"),
    ("Could you tell me what the torch costs? (buy)", "shop"),
    ("No sale yet. Would you even be interested in my dagger? (sell)", "dialogue"),
    ("Keep the coins. I changed my mind about giving up the torch.", "dialogue"),
    ("Count my coins out for that rope; I'm taking it.", "buy"),
    ("That price you offered for my dagger works. I'll leave it with you.", "sell"),
    ("I'd pay for the lamp if it were the sort that works in rain.", "dialogue"),
    ("I hand her the amount marked on the rope and hold out my hand for it.", "buy"),
]

SHEET = {"type":"character", "skills":{name:{"mod":4} for name in (
    "acrobatics","athletics","deception","diplomacy","intimidation","medicine","stealth","survival","thievery")},
    "inventory":[{"id":str(i),"name":name,"type":kind,"quantity":1} for i,(name,kind) in enumerate((
        ("Dagger","weapon"),("Torch","equipment"),("Antidote (Lesser)","consumable"),
        ("Healing Potion (Minor)","consumable"),("Mutagen","consumable"),("Healer's Toolkit","equipment")))],
    "currency":{"gp":12}}
SCENE = {"location":"the market workshop","actors":["Neris"],"conversation":["Neris"],
         "history":[{"player":"I greet Neris.","gm":"Neris says she runs the stand and lists her posted prices."}]}
CONTEXT = {"scene":SCENE,"npcs":[{"name":"Neris","role":"merchant without royal authority"}],
           "actors":[{"name":"Neris","id":"merchant","merchant":True,"stock":[{"name":name,"quantity":6} for name in ("Rope","Torch","Lamp")]},
                     {"name":"Supply Cache","id":"cache","loot":True},{"name":"Ground Pile","id":"pile","loot":True}],
           "inventory":SHEET["inventory"],"currency":SHEET["currency"],"pending":None,
           "statistics":check_statistics({"character":SHEET})}


def previous(text, model):
    data = {"character":SHEET,"skillChecks":True,"actor_uuid":"Actor.benchmark","_planner":model,"inventoryActions":True}
    direct = RULESET.inventory_action(text,data)
    if direct:
        return {"inventory-status":"inventory","inventory-use":"activate"}.get(direct["action"],"reply")
    if dialogue_context(text,SCENE):
        return "dialogue"
    choice = RULESET.mechanical_reply(text,chat,data,SCENE)
    if not choice:
        return "narration"
    return "clarify" if choice.get("_clarification") else choice["action"]


def run(model, baseline=False, think=False, challenges=False, unseen=False, chat_and_trade=False, trade_direction=False,
        *, previous_pipeline=False):
    result = []
    corpus = TRADE_DIRECTION if trade_direction else CHAT_AND_TRADE if chat_and_trade else UNSEEN if unseen else CHALLENGES if challenges else CASES
    risky = {"check","move","draw","sheathe","switch","activate","buy","sell","loot","gift","drop"}
    for text, expected in corpus:
        started = time.perf_counter()
        notes = []
        narrative, ooc = split_message(text)
        if not narrative:
            actual = "ooc"
        elif baseline:
            try:
                actual = previous(text,model)
            except (OSError,ValueError,TypeError) as error:
                actual = "invalid"
                notes.append(str(error))
        else:
            tags = [part[1:-1].strip().casefold() for part in ooc]
            hints = [{"tag":tag,"supported_kinds":sorted(ACTION_TAGS[tag])} for tag in tags if tag in ACTION_TAGS]
            context = {**CONTEXT,"action_tags":hints} if hints else CONTEXT
            planner = previous_planner if previous_pipeline else interpret
            plan = planner(chat,model,narrative,context,think=think,observer=notes.append)
            actual = ",".join(step["kind"] for step in plan["steps"]) if plan else "invalid"
        # Legacy narration had no separate dialogue, routine and movement labels.
        category = actual.replace("shop","dialogue") if corpus is CASES else actual
        equivalent = category == expected or (baseline and actual == "narration" and expected in {"dialogue","routine","move"})
        invented = bool((set(actual.split(",")) - set(expected.split(","))) & risky)
        result.append({"text":text,"expected":expected,"actual":actual,"correct":equivalent,
                       "extra_executable_kind":invented,"seconds":round(time.perf_counter()-started,3),"notes":notes})
        print(json.dumps({"case":len(result),**result[-1]},ensure_ascii=False),flush=True)
    elapsed = [row["seconds"] for row in result]
    print(json.dumps({"summary":{"model":model,"baseline":baseline,"previous_pipeline":previous_pipeline,
          "think":think,"cases":len(result),
          "correct":sum(row["correct"] for row in result),"clarifications":sum("clarify" in row["actual"] for row in result),
          "unnecessary_clarifications":sum("clarify" in row["actual"] and "clarify" not in row["expected"] for row in result),
          "extra_executable_kind":sum(row["extra_executable_kind"] for row in result),
          "invalid":sum(row["actual"] == "invalid" for row in result),"p50_seconds":statistics.median(elapsed),
          "p95_seconds":statistics.quantiles(elapsed,n=20)[18]}},ensure_ascii=False),flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("model")
    pipeline = parser.add_mutually_exclusive_group()
    pipeline.add_argument("--baseline",action="store_true")
    pipeline.add_argument("--previous-planner",action="store_true")
    parser.add_argument("--think",action="store_true")
    corpus = parser.add_mutually_exclusive_group()
    corpus.add_argument("--challenges",action="store_true")
    corpus.add_argument("--unseen",action="store_true")
    corpus.add_argument("--chat-and-trade",action="store_true")
    corpus.add_argument("--trade-direction",action="store_true")
    args = parser.parse_args()
    run(args.model,args.baseline,args.think,args.challenges,args.unseen,args.chat_and_trade,args.trade_direction,
        previous_pipeline=args.previous_planner)
