# SPDX-License-Identifier: AGPL-3.0-only
"""Read ordinary two-dimensional WGS84 GeoPackage feature layers."""
import base64
from pathlib import Path
import sqlite3
import struct
import tempfile
from contextlib import closing

TYPES = {1:"Point",2:"LineString",3:"Polygon",4:"MultiPoint",5:"MultiLineString",6:"MultiPolygon"}
ENVELOPE = {0:0,1:32,2:48,3:48,4:64}


def geopackage_geometry(blob):
    if not isinstance(blob, bytes) or len(blob) < 13 or blob[:3] != b"GP\0":
        raise ValueError("Invalid GeoPackage geometry.")
    flags = blob[3]
    env = ENVELOPE.get((flags >> 1)&7)
    if env is None or flags & 0x30:
        raise ValueError("Empty or extended GeoPackage geometry is unsupported.")
    srs = struct.unpack_from(("<" if flags&1 else ">")+"i",blob,4)[0]
    if srs != 4326:
        raise ValueError("Reproject the layer to EPSG:4326 before importing.")
    position = 8+env

    def unpack(order,pattern):
        nonlocal position
        fmt=order+pattern
        try:
            result=struct.unpack_from(fmt,blob,position)
        except struct.error as error:
            raise ValueError("Truncated GeoPackage geometry.") from error
        position+=struct.calcsize(fmt)
        return result

    def many(order,make):
        count=unpack(order,"I")[0]
        if not 0 < count <= 100000:
            raise ValueError("GeoPackage geometry has an invalid feature size.")
        return [make() for _ in range(count)]

    def read(expected=None):
        flag=unpack("<","B")[0]
        if flag not in (0,1):
            raise ValueError("Invalid geometry byte order.")
        order="<" if flag else ">"
        kind=unpack(order,"I")[0]
        if kind not in TYPES or expected is not None and kind!=expected:
            raise ValueError("Unsupported GeoPackage geometry type.")
        point=lambda: list(unpack(order,"dd"))
        if kind==1:
            coords=point()
        elif kind==2:
            coords=many(order,point)
        elif kind==3:
            coords=many(order,lambda:many(order,point))
        else:
            coords=many(order,lambda:read(kind-3)[1])
        return TYPES[kind],coords

    kind,coords=read()
    if position!=len(blob):
        raise ValueError("Unexpected trailing geometry data.")
    return {"type":kind,"coordinates":coords}


def unpack_layer(encoded,layer):
    if not isinstance(encoded,str) or len(encoded)>10_500_000 or not isinstance(layer,str) or len(layer)>120:
        raise ValueError("Choose a GeoPackage under 7.5 MB and an optional layer name.")
    content=base64.b64decode(encoded,validate=True)
    if not content.startswith(b"SQLite format 3\x00"):
        raise ValueError("Invalid GeoPackage file.")
    with tempfile.TemporaryDirectory(prefix="circe-map-") as root:
        path=Path(root)/"import.gpkg"
        path.write_bytes(content)
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro&immutable=1",uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.row_factory=sqlite3.Row
            layers=db.execute("""SELECT g.table_name,g.column_name,g.srs_id
              FROM gpkg_geometry_columns g JOIN gpkg_contents c USING(table_name)
              WHERE c.data_type='features' ORDER BY g.table_name""").fetchall()
            choices=[entry for entry in layers if entry["table_name"]==layer] if layer else layers
            if len(choices)!=1:
                names=", ".join(entry["table_name"] for entry in layers[:12])
                raise ValueError("Choose one GeoPackage layer by name: "+names)
            name,column,srs=choices[0]
            if srs!=4326:
                raise ValueError("Reproject this layer to EPSG:4326.")
            quoted='"'+name.replace('"','""')+'"'
            fields=db.execute("PRAGMA table_info("+quoted+")").fetchall()
            primary=next((entry["name"] for entry in fields if entry["pk"]==1),None)
            if not primary:
                raise ValueError("The GeoPackage layer requires a stable feature key.")
            result=[]
            for row in db.execute("SELECT * FROM "+quoted+" LIMIT 25001"):
                attributes=dict(row)
                geom=geopackage_geometry(attributes.pop(column))
                attributes={k:v for k,v in attributes.items() if not isinstance(v,bytes)}
                result.append({"type":"Feature","id":attributes.get("id",attributes.get(primary)),
                               "properties":attributes,"geometry":geom})
            return {"type":"FeatureCollection","features":result}
