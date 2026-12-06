# SPDX-License-Identifier: AGPL-3.0-only
import base64
import sqlite3
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"Python"))
from geography import Geography, calculate_route, distance, geography_answer, geography_context, travel_quote


def feature(identifier,name,kind,coords,shape="Point",**extras):
    return {"type":"Feature","id":identifier,"properties":{"name":name,"kind":kind,**extras},
            "geometry":{"type":shape,"coordinates":coords}}


class GeographyTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/"map.sqlite3"
        self.geo=Geography(self.path)

    def importing(self,*items,rev="1",campaign="world",profile="custom"):
        return self.geo.import_collection(campaign,{"dataset":"atlas","revision":rev,"profile":profile,
            "collection":{"type":"FeatureCollection","features":list(items)}})

    def test_exploration_context_uses_public_region_and_terrain_containment(self):
        bounds=[[[0,0],[4,0],[4,4],[0,4],[0,0]]]
        self.importing(feature("country","River Coast","country",bounds,"Polygon"),
            feature("forest","Pinewoods","forest",bounds,"Polygon",terrain_factor=2),
            feature("secret","Private marsh","swamp",bounds,"Polygon",visibility="hidden"),
            feature("harbor","Harbor","town",[2,2]),
            feature("lodge","Hidden lodge","poi",[1,1],visibility="hidden"))
        self.assertEqual(self.geo.exploration_location("world",[2,2]),{
            "region":"River Coast","terrain":"forest","nearby":[{"name":"Harbor","type":"town"}]})
        self.assertEqual(self.geo.exploration_location("other",[2,2]),{"region":"","terrain":"","nearby":[]})

    def test_import_identity_spatial_lookup_separate_campaigns_and_overrides(self):
        parent=feature("country","Costal","country",[[[1,1],[5,1],[5,5],[1,1]]],"Polygon")
        village=feature("village","Bluff","village",[3,2],parent="country")
        hidden=feature("secret","Refuge","poi",[4,4],visibility="hidden")
        self.importing(parent,village,hidden)
        places=self.geo.features("world",box=[2.5,1.9,3.5,2.1],query="bluff")
        self.assertEqual(len(places),1)
        place=places[0]["id"]
        self.geo.override("world",{"id":place,"name":"New Bluff","visibility":"discovered"})
        village["geometry"]["coordinates"]=[3.5,2]
        self.importing(parent,village,hidden,rev="2")
        fresh=Geography(self.path)
        self.assertEqual(fresh.features("world",query="New Bluff")[0]["id"],place)
        self.assertEqual(fresh.features("world",query="Refuge",gm=False),[])
        self.assertEqual(fresh.features("another"),[])
        self.importing(parent,village,rev="3")
        self.assertEqual(fresh.features("world",query="Refuge"),[])

    def test_bad_geometry_revision_and_hierarchy_are_rejected_without_replacing_data(self):
        point=feature("a","A","city",[5,2])
        self.importing(point)
        with self.assertRaises(ValueError):
            self.importing(feature("a","B","city",[201,0]),rev="2")
        with self.assertRaises(ValueError):
            self.importing(feature("a","B","city",[7,0]))
        with self.assertRaises(ValueError):
            self.importing(feature("a","B","city",[7,0],parent="a"),rev="2")
        self.assertEqual(self.geo.features("world")[0]["name"],"A")

    def test_routes_use_only_explicit_transport_edges_and_compare_terrain(self):
        end=feature("end","End","city",[.3,0])
        slog=feature("slog","Fen","trail",[[0,0],[.3,0]],"LineString",terrain_factor=3)
        bypass=feature("bypass","Causeway","road",[[0,0],[.15,.1],[.3,0]],"LineString")
        river=feature("river","Water","river",[[.3,0],[.4,0]],"LineString")
        far=feature("far","Across","city",[.4,0])
        self.importing(end,slog,bypass,river,far)
        target=self.geo.features("world",query="End")[0]["id"]
        request={"destination":target,"from":[0,0],"radius":6371,"speed":25,"pace":"normal","style":"mapped"}
        road=self.geo.route("world",request)
        alternative=self.geo.route("world",{**request,"avoid":road["legs"][0]["edge"]})
        self.assertLess(road["seconds"],alternative["seconds"])
        self.assertGreater(road["km"],alternative["km"])
        self.assertGreaterEqual(self.geo.route("world",{**request,"pace":"half"})["seconds"],2*road["seconds"]-2)
        with self.assertRaisesRegex(ValueError,"No verified connection"):
            self.geo.route("world",{**request,"destination":self.geo.features("world",query="Across")[0]["id"]})
        estimate=self.geo.route("world",{**request,"style":"wilderness"})
        self.assertEqual(estimate["legs"][0]["provenance"],"estimated")

    def test_imports_geopackage_features_and_rejects_unverified_crs(self):
        blob=bytes([71,80,0,1])+struct.pack("<iBIdd",4326,1,1,12.0,41.0)
        source=self.path.with_name("source.gpkg")
        db=sqlite3.connect(source)
        db.executescript("""
            CREATE TABLE gpkg_contents(table_name TEXT,data_type TEXT);
            CREATE TABLE gpkg_geometry_columns(table_name TEXT,column_name TEXT,srs_id INTEGER);
            CREATE TABLE settlements(fid INTEGER PRIMARY KEY,name TEXT,kind TEXT,geom BLOB);
            INSERT INTO gpkg_contents VALUES('settlements','features');
            INSERT INTO gpkg_geometry_columns VALUES('settlements','geom',4326);
        """)
        db.execute("INSERT INTO settlements VALUES(?,?,?,?)",(3,"Hillcrest","town",blob))
        db.commit()
        db.close()
        request={"dataset":"geopackage","revision":"1","profile":"custom",
                 "geopackage":base64.b64encode(source.read_bytes()).decode()}
        self.assertEqual(self.geo.import_collection("world",request)["features"],1)
        self.assertEqual(self.geo.features("world")[0]["geometry"]["coordinates"],[12,41])
        with self.assertRaisesRegex(ValueError,"Choose one GeoPackage"):
            self.geo.import_collection("world",{**request,"layer":"nonexistent"})

    def test_antimeridian_distance_and_allowlisted_prompt_fields(self):
        self.assertAlmostEqual(distance([179,0],[-179,0],6371),222.39,places=1)
        result=geography_context({"position":[1,2],"location":None,"destination":"Camp","remainingSeconds":30,
                                  "remainingKm":.2,"routeType":"mapped","secret":"never use"})
        self.assertEqual(result["destination"],"Camp")
        self.assertNotIn("secret",result)

    def test_current_position_and_confirmed_journey_are_separate_from_nearby(self):
        atlas=geography_context({"position":[-1.28,31.11],"location":"Arbo","radius":6371,"speed":25})
        self.assertIn("Current party position is Arbo",geography_answer(atlas,topic="position"))
        self.assertIn("no confirmed public journey",geography_answer(atlas,topic="journey"))
        current={"position":[-1.28,31.11],"location":None,"destination":"Ferny","remainingKm":21.45,
                 "remainingSeconds":3615,"routeType":"mapped","estimatedApproaches":True}
        approved=geography_context(current)
        remaining=geography_answer(approved,topic="journey")
        self.assertIn("Mapped roads with approved estimated approaches to Ferny",remaining)
        self.assertIn("21.45 km and 1 h 01 min",remaining)
        travel=geography_answer(geography_context({**current,"routeType":"wilderness"}),topic="position")
        self.assertIn("Approved wilderness estimate to Ferny",travel)
        self.assertIn("31.1100° latitude",travel)

    def test_journey_departure_only_comes_from_confirmed_public_projection(self):
        on_road = {"position":[12,5],"location":None,"departure":"West Quay","destination":"Flintgate",
                   "remainingKm":15,"remainingSeconds":3600,"routeType":"mapped"}
        self.assertIn("from West Quay to Flintgate",geography_answer(geography_context(on_road),topic="journey"))
        arrived = {"position":[12,5],"location":"Flintgate","departure":"West Quay"}
        answer = geography_answer(geography_context(arrived),topic="position")
        self.assertIn("The confirmed journey from West Quay ended here",answer)
        self.assertNotIn("West Quay",geography_answer(geography_context({"position":[12,5],"location":"Flintgate"}),topic="position"))

    def test_settlement_approaches_are_opt_in_and_river_intersections_need_review(self):
        destination=feature("target","Spire","town",[.031,0])
        road=feature("track","Track","road",[[0,0],[.0309,0]],"LineString")
        river=feature("stream","Silver Beck","river",[[.02,-.01],[.02,.01]],"LineString")
        self.importing(destination, road, river)
        request={"destination":self.geo.features("world",query="Spire")[0]["id"],"from":[0,0],
                 "radius":6371,"speed":25,"pace":"normal","style":"mapped"}
        with self.assertRaisesRegex(ValueError,"No verified connection"):
            self.geo.route("world",request)
        route=self.geo.route("world",{**request,"approaches":True})
        self.assertEqual([leg["provenance"] for leg in route["legs"]],["imported","estimated"])
        self.assertEqual(route["unverified_crossings"],["Silver Beck"])
        self.assertLess(route["legs"][-1]["km"],.1)
        self.importing(destination,{**road,"properties":{**road["properties"],"kind":"crossing"}},river,rev="2")
        self.assertEqual(self.geo.route("world",{**request,"approaches":True})["unverified_crossings"],[])

    def test_public_atlas_attributes_region_and_hides_private_locations(self):
        outer=[[1,1],[4,1],[4,4],[1,4],[1,1]]
        hole=[[2,2],[3,2],[3,3],[2,3],[2,2]]
        country=feature("country","Brightland","country",[outer,hole],"Polygon")
        self.importing(country,feature("settlement","Light's Rest","village",[1.5,1.5]),
                       feature("enclave","Enclave","village",[2.5,2.5]),
                       feature("shadow","Hidden Post","village",[1.4,1.4],visibility="hidden"))
        raw=self.geo.public_atlas("world","Does Light's Rest border Enclave or Hidden Post?",
                                  {"position":[1.25,1.25],"radius":6371,"speed":25,"location":"Camp"})
        first,second=sorted(raw["places"],key=lambda row:row["name"],reverse=True)
        self.assertEqual(first["regions"][0]["name"],"Brightland")
        self.assertEqual(second["regions"],[])
        self.assertEqual(first["direction"],"northeast")
        self.assertNotIn("Hidden Post",str(raw))
        quote=travel_quote(self.geo,"world",raw,first)
        self.assertIn("No connected public road",quote)
        self.assertIn("GM can approve",quote)
        self.assertIn("Brightland",geography_answer(raw,"Light's Rest"))
