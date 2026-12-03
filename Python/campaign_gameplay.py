"""Campaign-scoped workflow state, separate from narrated campaign events."""
import json
from ai_models import DEFAULT_MODELS

ATTITUDE_LABELS = {"hostile":-2, "unfriendly":-1, "indifferent":0, "friendly":1, "helpful":2}


def established_attitude(facts):
    label = str(facts.get("attitude") or facts.get("disposition") or "").strip().casefold()
    return ATTITUDE_LABELS.get(label, 0)


class CampaignGameplay:
    def __init__(self, connect):
        self.connect = connect
        with connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS pending_actions (
                    campaign TEXT, actor TEXT, original TEXT NOT NULL, answers TEXT NOT NULL,
                    question TEXT NOT NULL, roll_request TEXT, PRIMARY KEY(campaign, actor));
                CREATE TABLE IF NOT EXISTS campaign_ai_models (
                    campaign TEXT PRIMARY KEY, models TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS npc_attitudes (
                    campaign TEXT, actor TEXT, npc INTEGER, inclination INTEGER NOT NULL,
                    PRIMARY KEY(campaign, actor, npc));
            """)
            if "roll_request" not in {row["name"] for row in db.execute("PRAGMA table_info(pending_actions)")}:
                db.execute("ALTER TABLE pending_actions ADD COLUMN roll_request TEXT")

    def pending(self, campaign, actor):
        with self.connect() as db:
            return db.execute("SELECT * FROM pending_actions WHERE campaign=? AND actor=?", (campaign, actor)).fetchone()

    def ask(self, campaign, actor, original, answers, question, roll_request=None):
        with self.connect() as db:
            db.execute("""
                INSERT INTO pending_actions(campaign,actor,original,answers,question,roll_request) VALUES (?,?,?,?,?,?)
                ON CONFLICT(campaign,actor) DO UPDATE SET original=excluded.original,
                    answers=excluded.answers,question=excluded.question,roll_request=excluded.roll_request
            """, (campaign, actor, original, json.dumps(answers), question, roll_request))

    def cancel(self, campaign, actor):
        with self.connect() as db:
            return bool(db.execute("DELETE FROM pending_actions WHERE campaign=? AND actor=?", (campaign, actor)).rowcount)

    def model_preferences(self, campaign, models=None):
        with self.connect() as db:
            if models is not None:
                db.execute("""
                    INSERT INTO campaign_ai_models VALUES (?,?)
                    ON CONFLICT(campaign) DO UPDATE SET models=excluded.models WHERE models<>excluded.models
                """, (campaign, json.dumps(models, sort_keys=True)))
                return models
            row = db.execute("SELECT models FROM campaign_ai_models WHERE campaign=?", (campaign,)).fetchone()
            return json.loads(row[0]) if row else dict(DEFAULT_MODELS)

    def attitudes(self, campaign, actor):
        with self.connect() as db:
            return {row["npc"]: row["inclination"] for row in db.execute(
                "SELECT npc,inclination FROM npc_attitudes WHERE campaign=? AND actor=?", (campaign, actor))}

    def adjust_attitude(self, campaign, actor, npc, change, initial=0):
        if not change:
            return
        with self.connect() as db:
            db.execute("""
                INSERT INTO npc_attitudes VALUES (?,?,?,?)
                ON CONFLICT(campaign,actor,npc) DO UPDATE SET
                    inclination=max(-2,min(2,inclination+?))
            """, (campaign, actor, npc, max(-2, min(2, initial + change)), change))
