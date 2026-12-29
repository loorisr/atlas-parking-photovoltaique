"""Contours OpenStreetMap à la place des points de la BD TOPO, sans réseau."""

import numpy as np
import pytest
import shapely
from atlas_parking import osm


def point(id_, x, y=0, nom=""):
    return {"id": id_, "nom": nom, "genre": "", "fictif": True, "geo": shapely.box(x - 2.5, y - 2.5, x + 2.5, y + 2.5)}


def dessine(id_, *cadre):
    return {"id": id_, "nom": "", "genre": "", "fictif": False, "geo": shapely.box(*cadre)}


def completer(parkings, contours, libre=None):
    geos = np.array(contours, object)
    return osm.completer(parkings, geos, np.array([True] * len(geos) if libre is None else libre))


def test_un_point_recoit_le_contour_qui_le_contient():
    lu = completer([point("1", 20, 20, "Mairie"), dessine("2", 500, 0, 550, 40)], [shapely.box(0, 0, 60, 40)])
    assert [(p["id"], p["geo"].area, p.get("osm", False)) for p in lu] == [("2", 2000, False), ("1", 2400, True)]
    assert lu[1]["nom"] == "Mairie"


@pytest.mark.parametrize("ecart, trouve", [(9, True), (11, False)])
def test_un_point_a_cote_du_contour(ecart, trouve):
    lu = completer([point("1", -ecart, 20), dessine("2", 500, 0, 550, 40)], [shapely.box(0, 0, 60, 40)])
    assert ("1" in [p["id"] for p in lu]) == trouve


def test_ni_souterrain_ni_doublon_de_l_ign():
    contours = [shapely.box(0, 0, 60, 40), shapely.box(100, 0, 160, 40), shapely.box(200, 0, 260, 40)]
    voisin = dessine("9", 130, 0, 180, 40)  # couvre la moitié du deuxième contour
    lu = completer([point("1", 20, 20), point("2", 110, 20), point("3", 220, 20), voisin], contours, [False, True, True])
    assert [p["id"] for p in lu] == ["9", "3"]


def test_deux_points_dans_un_contour_comptent_une_fois_avec_le_nom():
    lu = completer([point("1", 20, 20), point("2", 40, 20, "Gare"), dessine("3", 500, 0, 550, 40)],
                   [shapely.box(0, 0, 60, 40)])
    assert [p["id"] for p in lu] == ["3", "2"]


def test_sans_parking_dessine():
    assert [p["id"] for p in completer([point("1", 20, 20)], [shapely.box(0, 0, 60, 40)])] == ["1"]


@pytest.mark.parametrize("attributs, libre", [
    ({}, True), ({"parking": "surface"}, True), ({"parking": "underground"}, False), ({"parking": "street_side"}, False),
    ({"parking": "surface", "covered": "yes"}, False), ({"location": "underground"}, False),
])
def test_parking_exterieur(attributs, libre):
    assert osm.exterieur(attributs) == libre


def test_lecture_d_overture(tmp_path, monkeypatch):
    pa = pytest.importorskip("pyarrow")
    carre = shapely.box(5.90, 45.60, 5.91, 45.61)
    table = pa.table({"geometry": shapely.to_wkb([carre, shapely.Point(5.9, 45.6), carre]),
                      "source_tags": pa.array([[("parking", "surface")], None, [("parking", "underground")]],
                                              pa.map_(pa.string(), pa.string()))})
    appels = []
    monkeypatch.setattr(osm, "_telecharger", lambda: appels.append(1) or table)
    for _ in range(2):  # la seconde lecture vient du cache
        geos, libre = osm.contours(tmp_path)
        assert list(libre) == [True, False] and len(geos) == 2  # le point est ignoré
        assert geos[0].area == pytest.approx(780 * 1112, rel=0.01)  # 0,01° en mètres, à cette latitude
    assert len(appels) == 1
