# SPDX-License-Identifier: AGPL-3.0-only
"""Campaign-scoped geographic features and measured route planning."""
from collections import Counter
from contextlib import contextmanager
import hashlib
import heapq
import json
import math
import re
import sqlite3
from urllib.parse import urlparse

from geography_import import unpack_layer

KINDS = {"continent", "country", "region", "city", "town", "village", "settlement", "poi",
         "coast", "road", "trail", "river", "crossing", "mountain", "forest", "desert", "swamp", "terrain"}
NETWORK = {"road", "trail", "crossing"}
PACE = {"normal": 1, "half": 0.5}
DEPTH = {"Point": 0, "MultiPoint": 1, "LineString": 1, "MultiLineString": 2, "Polygon": 2, "MultiPolygon": 3}
SCHEMA = """
CREATE TABLE IF NOT EXISTS geo_sources(campaign TEXT, dataset TEXT, revision TEXT NOT NULL, url TEXT NOT NULL,
    origin TEXT NOT NULL, digest TEXT NOT NULL, PRIMARY KEY(campaign,dataset));
CREATE TABLE IF NOT EXISTS geo_features(rowid INTEGER PRIMARY KEY, campaign TEXT NOT NULL, id TEXT NOT NULL,
    dataset TEXT NOT NULL, parent TEXT, name TEXT NOT NULL, kind TEXT NOT NULL, geometry TEXT NOT NULL,
    reference TEXT, access TEXT NOT NULL, terrain INTEGER NOT NULL, retired INTEGER NOT NULL DEFAULT 0,
    UNIQUE(campaign,id));
CREATE INDEX IF NOT EXISTS geo_names ON geo_features(campaign,name COLLATE NOCASE);
CREATE TABLE IF NOT EXISTS geo_overrides(campaign TEXT, id TEXT, name TEXT, access TEXT,
    PRIMARY KEY(campaign,id));
CREATE VIRTUAL TABLE IF NOT EXISTS geo_bounds USING rtree(rowid, west, east, south, north);
"""


def label(value, n=120):
    if not isinstance(value, str) or not value.strip() or len(value) > n or any(ord(c) < 32 for c in value):
        raise ValueError("Invalid geographic label.")
    return value.strip()


def coord(value):
    if (not isinstance(value, list) or len(value) not in (2, 3) or
            any(type(n) not in (int, float) or not math.isfinite(n) for n in value) or
            not -180 <= value[0] <= 180 or not -90 <= value[1] <= 90):
        raise ValueError("Use longitude/latitude coordinates in decimal degrees.")
    return value[:2]


def geometry(value):
    points = []
    def visit(data, depth):
        if not depth:
            point = coord(data)
            points.append(point)
            return point
        if not isinstance(data, list) or not data:
            raise ValueError("Empty geographic geometry.")
        return [visit(child, depth - 1) for child in data]
    if not isinstance(value, dict) or not isinstance(value.get("type"), str) or value["type"] not in DEPTH:
        raise ValueError("Unsupported GeoJSON geometry.")
    kind = value["type"]
    coords = visit(value.get("coordinates"), DEPTH[kind])
    lines = {"LineString": [coords], "MultiLineString": coords}.get(kind, [])
    polygons = {"Polygon": [coords], "MultiPolygon": coords}.get(kind, [])
    if any(len(line) < 2 for line in lines) or any(
            len(ring) < 4 or ring[0] != ring[-1] for polygon in polygons for ring in polygon):
        raise ValueError("Invalid line or unclosed polygon.")
    x, y = zip(*points)
    return {"type": kind, "coordinates": coords}, (min(x), max(x), min(y), max(y))


def safe_url(value):
    return value if isinstance(value, str) and len(value) <= 500 and urlparse(value).scheme == "https" and urlparse(value).hostname else ""


def feature_id(namespace, value):
    return hashlib.sha256((namespace + "\0" + str(value)).encode()).hexdigest()[:32]


def distance(a, b, radius):
    ax, ay, bx, by = map(math.radians, [*a, *b])
    h = math.sin((by-ay)/2)**2 + math.cos(ay)*math.cos(by)*math.sin((bx-ax)/2)**2
    return 2 * radius * math.asin(math.sqrt(max(0, min(1, h))))


def route_graph(rows):
    graph = {}
    for row in rows:
        geom = row["geometry"]
        lines = [geom["coordinates"]] if geom["type"] == "LineString" else geom["coordinates"] if geom["type"] == "MultiLineString" else []
        for line in lines:
            for a, b in zip(line, line[1:]):
                a, b = tuple(a), tuple(b)
                if a != b:
                    graph.setdefault(a, []).append((b, row["terrain"], row["id"]))
                    graph.setdefault(b, []).append((a, row["terrain"], row["id"]))
    return graph


def line_parts(geometry):
    kind,points=geometry["type"],geometry["coordinates"]
    return [points] if kind=="LineString" else points if kind=="MultiLineString" else []


def crosses(a,b,c,d):
    x,y=a
    bx,by=b
    cx,cy=c
    dx,dy=d
    if max(y,by)<min(cy,dy) or max(cy,dy)<min(y,by):
        return False
    bx,cx,dx=((lon-x+180)%360-180 for lon in (bx,cx,dx))
    if max(0,bx)<min(cx,dx) or max(cx,dx)<min(0,bx):
        return False
    by,cy,dy=by-y,cy-y,dy-y
    u,v=dx-cx,dy-cy
    det=bx*v-by*u
    if not det:
        return False
    t,s=(cx*v-cy*u)/det,(cx*by-cy*bx)/det
    return 0<=t<=1 and 0<=s<=1


def calculate_route(rows, start, end, *, radius, speed, pace, style, approaches=False):
    if (type(radius) not in (int, float) or not 1 <= radius <= 100000 or
            type(speed) is not int or not 5 <= speed <= 200 or pace not in PACE or
            style not in ("mapped", "wilderness")):
        raise ValueError("Set the verified world radius, travel Speed, pace and route type.")
    origin, target = tuple(start), tuple(end)
    if origin == target:
        raise ValueError("Choose a destination away from the party's current position.")
    if style == "wilderness":
        edges = [(origin, target, 2, None)]
    else:
        graph = route_graph(rows)
        def terminal(point):
            if point in graph or not approaches or not graph:
                return point
            nearest = min(graph, key=lambda node:distance(point,node,radius))
            return nearest if distance(point,nearest,radius) <= .1 else point

        entry, exit_ = terminal(origin), terminal(target)
        best, parent, queue = {entry: 0}, {}, [(0, entry)]
        while queue:
            cost, a = heapq.heappop(queue)
            if a == exit_:
                break
            if cost != best[a]:
                continue
            for b, terrain, identifier in graph.get(a, []):
                new = cost + distance(a, b, radius)*terrain
                if new < best.get(b, math.inf):
                    best[b] = new
                    parent[b] = a, terrain, identifier
                    heapq.heappush(queue, (new, b))
        if exit_ not in parent or entry not in graph:
            raise ValueError("No verified connection. Choose connected route vertices or ask the GM to approve a wilderness estimate.")
        edges, node = [], exit_
        while node != entry:
            a, terrain, identifier = parent[node]
            edges.append((a, node, terrain, identifier))
            node = a
        edges.reverse()
        if origin != entry:
            edges.insert(0,(origin,entry,2,None))
        if exit_ != target:
            edges.append((exit_,target,2,None))
    # The PF2e travel table uses 1 mile/hour per 10 feet of Speed.
    # Convert its rate to km/hour and apply the selected pace and terrain.
    rate = speed * 0.1609344 * PACE[pace]
    legs = []
    for a,b,terrain,identifier in edges:
        km = distance(a,b,radius)
        legs.append({"from":a,"to":b,"km":km,"seconds":max(1,math.ceil(km*3600*terrain/rate)),
                     "terrain":terrain,"edge":identifier})
    return {"style":style,"speed":speed,"pace":pace,"legs":legs,"km":sum(x["km"] for x in legs),
            "seconds":sum(x["seconds"] for x in legs),"direct_km":distance(origin,target,radius)}


class Geography:
    def __init__(self, path):
        self.path = path

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def import_collection(self, campaign, data):
        dataset, revision = label(data.get("dataset")), label(data.get("revision"))
        mode = data.get("profile")
        origin = data.get("origin", "imported")
        if mode not in ("custom", "wiki-settlements", "wiki-points") or origin not in ("imported", "generated"):
            raise ValueError("Choose a supported import profile and provenance.")
        raw = unpack_layer(data["geopackage"], data.get("layer","")) if "geopackage" in data else data.get("collection")
        if not isinstance(raw, dict) or raw.get("type") != "FeatureCollection" or raw.get("crs"):
            raise ValueError("Supply a GeoJSON FeatureCollection using geographic degrees without a custom CRS.")
        features = raw.get("features")
        if not isinstance(features, list) or not 0 < len(features) <= 25000:
            raise ValueError("A layer must contain 1 to 25,000 features.")
        def wiki_key(props):
            return (props.get("link") or props.get("labels"), props.get("labels"), props.get("type"))

        repeated = Counter(wiki_key(f["properties"]) for f in features
                           if isinstance(f,dict) and isinstance(f.get("properties"),dict)) if mode.startswith("wiki-") else {}
        rows = {}
        for feature in features:
            if not isinstance(feature, dict) or feature.get("type") != "Feature":
                raise ValueError("Invalid geographic feature.")
            props = feature.get("properties") or {}
            if not isinstance(props, dict):
                raise ValueError("Invalid feature properties.")
            raw_geometry=feature.get("geometry")
            if mode.startswith("wiki-") and isinstance(raw_geometry,dict) and raw_geometry.get("type") == "Point":
                xy=raw_geometry.get("coordinates")
                if isinstance(xy,list) and xy and type(xy[0]) in (int,float) and -360 <= xy[0] <= 360:
                    raw_geometry={**raw_geometry, "coordinates":[(xy[0]+180)%360-180 if abs(xy[0])>180 else xy[0],*xy[1:]]}
            geom, bounds = geometry(raw_geometry)
            name = label(props.get("labels") if mode.startswith("wiki-") else props.get("name"))
            ref = safe_url(props.get("link") if mode.startswith("wiki-") else props.get("reference"))
            stable = (ref or name) if mode.startswith("wiki-") else feature.get("id", props.get("id"))
            if not isinstance(stable, str) and type(stable) is not int:
                raise ValueError("Custom features require a stable string or integer ID.")
            # Wiki articles may place more than one point. Generated IDs stay
            # stable for article points with a unique label and location role.
            if mode.startswith("wiki-"):
                key = wiki_key(props)
                stable = (*key, geom["coordinates"]) if repeated[key] > 1 else key
            identifier = feature_id(dataset, stable)
            kind = {"wiki-settlements":"settlement", "wiki-points":"poi"}.get(mode, props.get("kind"))
            terrain = props.get("terrain_factor", 1)
            access = props.get("visibility", "known")
            parent = props.get("parent")
            if parent is not None and (not isinstance(parent, str) and type(parent) is not int):
                raise ValueError("A parent must refer to a stable feature ID.")
            if (not isinstance(kind, str) or kind not in KINDS or type(terrain) is not int or terrain not in (1,2,3) or
                    access not in ("known","discovered","hidden") or
                    kind in NETWORK and geom["type"] not in ("LineString","MultiLineString")):
                raise ValueError("Invalid geographic category, visibility or travel cost.")
            row = (name,kind,json.dumps(geom,separators=(",",":")),ref,access,terrain,
                   feature_id(dataset,parent) if parent is not None else None,bounds)
            if identifier in rows and rows[identifier] != row:
                raise ValueError(f"Two geographic features have the same source identity: {name}.")
            rows[identifier] = row
        for identifier,row in rows.items():
            parent, seen = row[6], {identifier}
            while parent:
                if parent not in rows or parent in seen:
                    raise ValueError("The geographic hierarchy has a missing parent or a cycle.")
                seen.add(parent)
                parent = rows[parent][6]
        digest = hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest()
        with self.connect() as db:
            db.executescript(SCHEMA)
            prior = db.execute("SELECT digest FROM geo_sources WHERE campaign=? AND dataset=? AND revision=?",
                               (campaign,dataset,revision)).fetchone()
            if prior and prior[0] != digest:
                raise ValueError("Change the revision when the source features change.")
            db.execute("INSERT OR REPLACE INTO geo_sources VALUES(?,?,?,?,?,?)",
                       (campaign,dataset,revision,safe_url(data.get("url")),origin,digest))
            db.execute("UPDATE geo_features SET retired=1 WHERE campaign=? AND dataset=?",(campaign,dataset))
            for identifier,(name,kind,geom,ref,access,terrain,parent,bounds) in rows.items():
                db.execute("""
                    INSERT INTO geo_features(campaign,id,dataset,name,kind,geometry,reference,access,terrain,parent)
                    VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(campaign,id) DO UPDATE SET
                    name=excluded.name,kind=excluded.kind,geometry=excluded.geometry,reference=excluded.reference,
                    access=excluded.access,terrain=excluded.terrain,parent=excluded.parent,retired=0
                """,(campaign,identifier,dataset,name,kind,geom,ref,access,terrain,parent))
                rowid = db.execute("SELECT rowid FROM geo_features WHERE campaign=? AND id=?",(campaign,identifier)).fetchone()[0]
                db.execute("INSERT OR REPLACE INTO geo_bounds VALUES(?,?,?,?,?)",(rowid,*bounds))
        return {"features":len(rows),"dataset":dataset,"revision":revision}

    def features(self,campaign, *, query="", box=None, all_rows=False, gm=True):
        query = label(query,120) if query else ""
        with self.connect() as db:
            db.executescript(SCHEMA)
            sql = """SELECT f.id,coalesce(o.name,f.name) name,f.kind,f.geometry,f.reference,f.parent,
                coalesce(o.access,f.access) visibility,f.terrain,f.dataset,s.revision,s.origin,s.url
                FROM geo_features f JOIN geo_sources s USING(campaign,dataset)
                LEFT JOIN geo_overrides o USING(campaign,id) """
            args = [campaign]
            if box:
                (w,s),(e,n)=map(coord,[box[:2],box[2:]])
                sql += "JOIN geo_bounds b ON f.rowid=b.rowid "
            sql += "WHERE f.campaign=? AND f.retired=0 "
            if box:
                sql += "AND b.west<=? AND b.east>=? AND b.south<=? AND b.north>=? "
                args += [e,w,n,s]
            if not gm:
                sql += "AND coalesce(o.access,f.access) IN ('known','discovered') "
            if query:
                sql += "AND instr(lower(coalesce(o.name,f.name)),lower(?))>0 "
                args.append(query)
            sql += "ORDER BY name COLLATE NOCASE"
            if not all_rows:
                sql += " LIMIT 100"
            return [{**dict(row),"geometry":json.loads(row["geometry"])} for row in db.execute(sql,args)]

    def nearby(self,campaign,position):
        x,y=position
        if not self.path.exists():
            return []
        rows=self.features(campaign,box=[max(-180,x-3),max(-90,y-3),min(180,x+3),min(90,y+3)],
                           all_rows=True,gm=False)
        points=[row for row in rows if row["geometry"]["type"]=="Point"]
        points.sort(key=lambda row:distance(position,row["geometry"]["coordinates"],1))
        return [{"name":row["name"],"type":row["kind"]} for row in points[:6]]

    def exploration_location(self,campaign,position):
        x,y = coord(position)
        if not self.path.exists():
            return {}
        rows = self.features(campaign,box=[x,y,x,y],all_rows=True,gm=False)
        containing = [row for row in rows if row["geometry"]["type"] in {"Polygon","MultiPolygon"}
                      and inside_polygons((x,y),row["geometry"])]
        region = next((row["name"] for kind in ("region","country") for row in containing
                       if row["kind"] == kind),"")
        terrain = next((row["kind"] for row in containing
                        if row["kind"] in {"forest","desert","swamp","mountain"}),"")
        if not terrain:
            terrain = next((row["name"] for row in containing if row["kind"] == "terrain"),"")
        return {"region":region,"terrain":terrain,"nearby":self.nearby(campaign,(x,y))}

    def override(self,campaign,data):
        access=data.get("visibility")
        if access not in ("known","discovered","hidden"):
            raise ValueError("Choose a valid discovery state.")
        name=label(data["name"]) if data.get("name") else None
        with self.connect() as db:
            db.executescript(SCHEMA)
            if not db.execute("SELECT 1 FROM geo_features WHERE campaign=? AND id=? AND retired=0",
                              (campaign,data.get("id"))).fetchone():
                raise ValueError("The source feature no longer exists.")
            db.execute("INSERT OR REPLACE INTO geo_overrides VALUES(?,?,?,?)",(campaign,data["id"],name,access))
        return {"updated":True}

    def route(self,campaign,data,*,public_only=False):
        rows=self.features(campaign,all_rows=True,gm=not public_only)
        places={row["id"]:row for row in rows if row["geometry"]["type"]=="Point"}
        dest=places.get(data.get("destination"))
        if not dest:
            raise ValueError("Select an imported point destination.")
        start=coord(data.get("from"))
        network=[row for row in rows if row["kind"] in NETWORK and row["id"] != data.get("avoid")]
        route=calculate_route(network,start,dest["geometry"]["coordinates"],
                              radius=data.get("radius"),speed=data.get("speed"),pace=data.get("pace"),style=data.get("style"),
                              approaches=data.get("approaches") is True)
        sources={row["id"]:row for row in network}
        for leg in route["legs"]:
            source=sources.get(leg["edge"])
            leg["provenance"] = source["origin"] if source else "estimated"
        unverified=[]
        for river in (row for row in rows if row["kind"]=="river"):
            if any(crosses(leg["from"],leg["to"],a,b)
                   for line in line_parts(river["geometry"]) for a,b in zip(line,line[1:])
                   for leg in route["legs"] if sources.get(leg["edge"],{}).get("kind")!="crossing"):
                unverified.append(river["name"])
        route["unverified_crossings"]=list(dict.fromkeys(unverified))[:15]
        method=data.get("method","walking")
        if method not in ("walking","mounted"):
            raise ValueError("Choose walking or mounted travel using the appropriate native Speed.")
        route["method"]=method
        route["destination"]={key:dest[key] for key in ("id","name","visibility","origin")}
        return route

    def public_atlas(self,campaign,text,projection=None):
        """Ground mentions and surrounding settlements in the public map."""
        if not self.path.exists():
            return {}
        rows=self.features(campaign,all_rows=True,gm=False)
        names=list(dict.fromkeys(row["name"] for row in rows))
        def mentioned(name):
            return re.search(r"(?<!\w)"+re.escape(name)+r"(?!\w)",text,re.IGNORECASE)

        named={name for name in names if mentioned(name)}
        matches=[row for row in rows if row["name"] in named and not any(
            name!=row["name"] and re.search(r"(?<!\w)"+re.escape(row["name"])+r"(?!\w)",name,re.I)
            for name in named)]
        projection=geography_context(projection) or {}
        position=projection.get("position")
        if position is None:
            return {"places":[public_place(row) for row in matches[:8]]} if matches else {}
        radius=projection.get("radius")
        places=[row for row in rows if row["geometry"]["type"]=="Point"
                and row["kind"] in {"settlement","city","town","village"}]
        nearby=sorted((row for row in places if distance(position,row["geometry"]["coordinates"],1) <= math.radians(3)
                       and row["name"] != projection.get("location")),
                      key=lambda row:distance(position,row["geometry"]["coordinates"],1))[:5]
        def describe(row):
            item=public_place(row)
            if row["geometry"]["type"]=="Point":
                point=row["geometry"]["coordinates"]
                item.update(id=row["id"],point=point)
                km=distance(position,point,radius or 1)
                item["direction"]=heading(position,point) if km>1e-10 else None
                if radius:
                    item["direct_km"]=round(km,2)
                containing=[r for r in rows if r["kind"] in {"region","country","continent"} and
                            inside_polygons(point,r["geometry"])]
                item["regions"]=[public_place(r) for r in containing[:4]]
            parent=next((r for r in rows if r["id"]==row["parent"]),None)
            if parent:
                item["parent"]=public_place(parent)
            return item
        position_regions=[public_place(row) for row in rows if row["kind"] in {"region","country","continent"}
                          and inside_polygons(position,row["geometry"])][:4]
        return {**projection,"places":[describe(row) for row in matches[:8]],"position_regions":position_regions,
                "nearby":[describe(row) for row in nearby]}


def public_place(row):
    result={key:row[key] for key in ("id","name","kind","origin","reference","dataset")}
    if row["geometry"]["type"]=="Point":
        result["point"]=row["geometry"]["coordinates"]
    return result


def matching_places(atlas,target):
    rows=[row for row in atlas.get("places",[]) if target.casefold() in (row["name"].casefold(),row["id"])]
    return [row for row in rows if row.get("point")] or rows


def geography_answer(atlas, target="", origin="",topic="route"):
    """Render factual map answers without letting the language model supply facts."""
    if topic=="journey":
        if not atlas.get("destination"):
            return "There is no confirmed public journey underway."
        mode=("Approved wilderness estimate" if atlas["route_type"]=="wilderness" else
              "Mapped roads with approved estimated approaches" if atlas.get("estimated_approaches") else "Mapped road journey")
        departure = f" from {atlas['departure']}" if atlas.get("departure") else ""
        if atlas.get("pace_blocked"):
            return (f"{mode}{departure} to {atlas['destination']}. About {atlas['remaining_km']:.2f} km remain. "
                    "Choose a usable exploration pace before estimating the rest of the trip.")
        return (f"{mode}{departure} to {atlas['destination']}. About {atlas['remaining_km']:.2f} km and "
                f"{moving_time(atlas['remaining_seconds'])} of moving time remain. The party is still en route.")
    if topic=="position":
        point=atlas.get("position")
        if point is None:
            return "There is no confirmed public map position for the party."
        bearing=f"{point[1]:.4f}° latitude, {point[0]:.4f}° longitude"
        if atlas.get("location"):
            detail="Settlement map anchor" if atlas.get("scene_anchor") else "Current party position"
            answer=f"{detail} is {atlas['location']} ({bearing})."
        else:
            answer=f"Current party position is {bearing}."
        if atlas.get("position_regions"):
            names=", ".join(r["name"] for r in atlas["position_regions"])
            answer+=f" Map boundary overlap on the imported layers: {names}."
        if atlas.get("destination"):
            answer+=" "+geography_answer(atlas,topic="journey")
        elif atlas.get("departure") and atlas.get("location"):
            answer+=f" The confirmed journey from {atlas['departure']} ended here."
        return answer
    places=atlas.get("places",[])
    chosen=matching_places(atlas,target) if target else places
    available=atlas.get("nearby",[]) if topic=="nearby" or not target and not places else chosen
    if not available:
        return "I don't have a public map entry for that place or a confirmed position for this inquiry."
    if topic!="nearby" and target and len(chosen)>1:
        return "The public atlas has more than one place with that name. Specify the region or choose the location in the World Map."
    lines=[f"Party position: {atlas['location']}."] if topic=="nearby" and atlas.get("location") else []
    for place in available[:5]:
        name=place["name"]
        provenance="campaign-generated" if place["origin"]=="generated" else "imported"
        line=f"{name} ({provenance} · {place['dataset']})"
        regions=place.get("regions")
        if regions:
            line+=". Imported map boundary overlap: "+", ".join(f"{r['name']} ({r['origin']})" for r in regions)
        if place.get("parent"):
            parent=place["parent"]
            line+=f". Source hierarchy: {parent['name']} ({parent['origin']})"
        if place.get("direction"):
            line+=f". {place['direction'].capitalize()} of {origin or 'the party'}"
            if "direct_km" in place:
                line+=f", approximately {place['direct_km']:g} km in a straight line"
        if place.get("reference"):
            line+=f". Source: {place['reference']}"
        lines.append(line)
    if atlas.get("route_quote"):
        lines.append(atlas["route_quote"])
    return "\n".join(lines)


def moving_time(seconds):
    hours,minutes=divmod(math.ceil(seconds/60),60)
    return f"{hours} h {minutes:02} min"


def travel_quote(engine,campaign,atlas,target):
    position=atlas.get("position")
    if position is None or not target.get("point"):
        return "A confirmed map origin and a point destination are needed to measure travel."
    if position==target["point"]:
        return ""
    radius,speed=atlas.get("radius"),atlas.get("speed")
    if not radius or not speed:
        return "A world radius and party travel Speed set by the GM are needed to quote travel time."
    request={"from":position,"destination":target["id"],"radius":radius,"speed":speed,"pace":"normal","style":"mapped"}
    try:
        route=engine.route(campaign,request,public_only=True)
        name="Mapped road route"
    except ValueError:
        try:
            route=engine.route(campaign,{**request,"approaches":True},public_only=True)
            name="Mapped roads with estimated approaches"
        except ValueError:
            direct=target.get("direct_km")
            return (f"No connected public road route is verified. Straight-line distance: about {direct:g} km. "
                    if direct is not None else "No connected public road route is verified. ")+(
                    "The GM can approve a wilderness estimate in the World Map. Passability and travel time are unconfirmed.")
    note=(" GM review is needed at mapped river intersections: "+", ".join(route["unverified_crossings"])+"."
          if route["unverified_crossings"] else "")
    return (f"{name}: {route['km']:.1f} km, about {moving_time(route['seconds'])} of moving time "
            f"at Speed {speed} feet. This map calculation excludes rests and delays."+note)


def heading(start,end):
    lon1,lat1,lon2,lat2=map(math.radians,[*start,*end])
    delta=lon2-lon1
    degrees=math.degrees(math.atan2(math.sin(delta)*math.cos(lat2),
        math.cos(lat1)*math.sin(lat2)-math.sin(lat1)*math.cos(lat2)*math.cos(delta)))
    return ("north","northeast","east","southeast","south","southwest","west","northwest")[round(degrees/45)%8]


def inside_polygons(point,geom):
    kind,coords=geom["type"],geom["coordinates"]
    polys=[coords] if kind=="Polygon" else coords if kind=="MultiPolygon" else []
    x,y=point
    def inside(ring):
        # Unwrap consecutive vertices across the antimeridian before ray casting.
        unwrapped=[(x+(ring[0][0]-x+180)%360-180,ring[0][1])]
        for a,b in ring[1:]:
            last=unwrapped[-1][0]
            unwrapped.append((last+(a-last+180)%360-180,b))
        return sum((y1>y)!=(y2>y) and x < x1+(x2-x1)*(y-y1)/(y2-y1)
                   for (x1,y1),(x2,y2) in zip(unwrapped,unwrapped[1:]))%2
    return any(inside(poly[0]) and not any(inside(ring) for ring in poly[1:]) for poly in polys)

def geography_context(value):
    if not isinstance(value, dict):
        return None
    try:
        position = coord(value.get("position"))
        location = label(value["location"]) if value.get("location") is not None else None
        context = {"position": position, "location": location}
        if value.get("departure") is not None:
            context["departure"]=label(value["departure"])
        radius,speed=value.get("radius"),value.get("speed")
        if type(radius) in (int,float) and 1 <= radius <= 100000:
            context["radius"]=radius
        if type(speed) is int and 5 <= speed <= 200:
            context["speed"]=speed
        if value.get("destination") is not None:
            seconds, km = value.get("remainingSeconds"), value.get("remainingKm")
            blocked=value.get("paceBlocked") is True
            if ((not blocked and (type(seconds) is not int or seconds < 0)) or type(km) not in (int,float) or
                    not math.isfinite(km) or km < 0 or value.get("routeType") not in ("mapped","wilderness")):
                return None
            context.update(destination=label(value["destination"]), remaining_seconds=seconds,
                           remaining_km=round(km,2), route_type=value["routeType"])
            if blocked:
                context.update(pace_blocked=True, remaining_seconds=None)
            if value.get("estimatedApproaches") is True and value["routeType"]=="mapped":
                context["estimated_approaches"]=True
        return context
    except ValueError:
        return None
