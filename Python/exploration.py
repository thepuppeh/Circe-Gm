# SPDX-License-Identifier: AGPL-3.0-only
"""Validate the public Foundry exploration projection and mirror revealed discoveries."""
import re

SCHEMA = """
CREATE TABLE IF NOT EXISTS campaign_exploration(
  campaign TEXT NOT NULL, id TEXT NOT NULL, site TEXT NOT NULL, site_id TEXT NOT NULL,
  title TEXT NOT NULL, evidence TEXT NOT NULL, tick INTEGER NOT NULL,
  PRIMARY KEY(campaign,id));
CREATE INDEX IF NOT EXISTS exploration_site ON campaign_exploration(campaign,site_id);
"""
ID = re.compile(r"[A-Za-z0-9_:-]{1,120}\Z")
ACTIVITIES = {"Travel steadily","Avoid Notice","Defend","Detect Magic","Investigate","Repeat a Spell",
              "Scout","Search","Follow the Expert","Hustle"}
ENCOUNTERS = {"traveller","patrol","wildlife","hazard","discovery","social","hostile"}


def label(value, limit=120):
    return value.strip() if isinstance(value,str) and 0<len(value.strip())<=limit and all(ord(c)>=32 for c in value) else ""


def verified_discovery(value):
    required={"id","site","siteId","title","evidence","tick"}
    if not isinstance(value,dict) or set(value)!=required:
        raise ValueError("Only confirmed, public discovery fields are accepted.")
    if not all(isinstance(value[k],str) and ID.fullmatch(value[k]) for k in ("id","siteId")):
        raise ValueError("Invalid discovery identity.")
    site,title,evidence=(label(value[k]) for k in ("site","title","evidence"))
    tick=value["tick"]
    if not all((site,title,evidence)) or type(tick) is not int or abs(tick)>9_000_000_000_000_000:
        raise ValueError("Invalid public discovery record.")
    return value["id"],site,value["siteId"],title,evidence,tick


def sync_discoveries(db,campaign,values):
    if not isinstance(campaign,str) or not ID.fullmatch(campaign) or not isinstance(values,list) or len(values)>500:
        raise ValueError("Invalid exploration discovery snapshot.")
    rows=[verified_discovery(value) for value in values]
    if len({row[0] for row in rows})!=len(rows):
        raise ValueError("A discovery occurs twice in the projection.")
    db.executescript(SCHEMA)
    db.execute("DELETE FROM campaign_exploration WHERE campaign=?",(campaign,))
    db.executemany("INSERT INTO campaign_exploration VALUES(?,?,?,?,?,?,?)",[(campaign,*row) for row in rows])


def public_exploration(value):
    if not isinstance(value,dict):
        return {}
    actors=[]
    for row in value.get("actors",[])[:32] if isinstance(value.get("actors"),list) else []:
        if isinstance(row,dict) and label(row.get("name")) and label(row.get("activity")) in ACTIVITIES:
            actors.append({"name":label(row["name"]),"activity":row["activity"]})
    context={k:label(value.get(k)) for k in ("site","area","terrain")}
    site_id=value.get("siteId")
    if isinstance(site_id,str) and ID.fullmatch(site_id):
        context["site_id"] = site_id
    context={k:v for k,v in context.items() if v}
    if actors:
        context["activities"]=actors
    encounter=value.get("encounter")
    if isinstance(encounter,dict) and label(encounter.get("title")) and label(encounter.get("kind")) in ENCOUNTERS:
        participants=encounter.get("participants")
        names=[label(item) for item in participants[:12]] if isinstance(participants,list) else []
        context["encounter"]={"title":label(encounter["title"]),"kind":encounter["kind"],
                              "participants":[name for name in names if name]}
    return context


def recall_discoveries(db,campaign,context,text,site_id=None):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='campaign_exploration'").fetchone():
        return []
    rows=db.execute("""SELECT site,site_id,title,evidence,tick FROM campaign_exploration
                       WHERE campaign=? ORDER BY tick DESC LIMIT 500""",(campaign,))
    query=text.casefold()
    site=context.get("site","").casefold()
    return [{"site":row[0],"title":row[2],"evidence":row[3],"tick":row[4]} for row in rows
            if (site_id and site_id==row[1]) or (not site_id and site==row[0].casefold()) or
               any(re.search(r"(?<!\w)"+re.escape(item.casefold())+r"(?!\w)",query) for item in (row[0],row[2]))][:6]
