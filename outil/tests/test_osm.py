"""Contours OpenStreetMap à la place des points de la BD TOPO et pour les parkings qu'elle ignore, sans réseau."""

import numpy as np
import pytest
import shapely
from atlas_parking import osm


def point(id_, x, y=0, nom=""):
    return {"id": id_, "nom": nom, "genre": "", "fictif": True, "geo": shapely.box(x - 2.5, y - 2.5, x + 2.5, y + 2.5)}


def dessine(id_, *cadre):
    return {"id": id_, "nom": "", "genre": "", "fictif": False, "geo": shapely.box(*cadre)}


def contours(*cadres, libre=None, ferme=None, noms=None):
    n = len(cadres)
    return osm.Contours(np.array([shapely.box(*c) for c in cadres], object), np.array(libre or [True] * n),
                        np.array(ferme or [False] * n),
                        np.arange(100, 100 + n), np.array(noms or [""] * n, object))


LOIN = dessine("9", 500, 0, 550, 40)


def ids(parkings):
    return [p["id"] for p in parkings]


def test_un_point_recoit_le_contour_qui_le_contient():
    lu = osm.completer([point("1", 20, 20, "Mairie"), LOIN], contours((0, 0, 60, 40)))
    assert [(p["id"], p["geo"].area, p.get("osm", False)) for p in lu] == [("9", 2000, False), ("1", 2400, True)]
    assert lu[1]["nom"] == "Mairie"


@pytest.mark.parametrize("ecart, trouve", [(9, True), (11, False)])
def test_un_point_a_cote_du_contour(ecart, trouve):
    assert ("1" in ids(osm.completer([point("1", -ecart, 20), LOIN], contours((0, 0, 60, 40))))) == trouve


def test_ni_souterrain_ni_doublon_de_l_ign():
    c = contours((0, 0, 60, 40), (100, 0, 160, 40), (200, 0, 260, 40), libre=[False, True, True])
    voisin = dessine("8", 130, 0, 180, 40)  # couvre la moitié du deuxième contour
    assert ids(osm.completer([point("1", 20, 20), point("2", 110, 20), point("3", 220, 20), voisin], c)) == ["8", "3"]


def test_deux_points_dans_un_contour_comptent_une_fois_avec_le_nom():
    lu = osm.completer([point("1", 20, 20), point("2", 40, 20, "Gare"), LOIN], contours((0, 0, 60, 40)))
    assert ids(lu) == ["9", "2"]


def test_sans_parking_dessine():
    assert ids(osm.completer([point("1", 20, 20)], contours((0, 0, 60, 40)))) == ["1"]


def test_les_parkings_inconnus_de_l_ign_s_ajoutent():
    c = contours((0, 0, 60, 40), (100, 0, 130, 40), (200, 0, 260, 40), (490, -100, 700, 200), libre=[True, True, False, True],
                 noms=["Gare", "", "", ""])
    lu = osm.ajouter([LOIN], c)
    # Le deuxième fait 1 200 m², le troisième est couvert, et le quatrième contient tout le parking de l'IGN
    assert ids(lu) == ["9", "100"]
    assert lu[1] | {"geo": None} == {"id": "100", "geo": None, "nom": "Gare", "genre": "", "fictif": False, "osm": True}


def test_un_pre_ne_s_ajoute_pas_mais_l_ign_peut_le_confirmer():
    c = contours((0, 0, 60, 40), ferme=[True])
    assert osm.ajouter([LOIN], c) == [LOIN]
    assert ids(osm.completer([point("1", 20, 20), LOIN], c)) == ["9", "1"]


def test_un_contour_deja_donne_a_un_point_ne_s_ajoute_pas():
    c = contours((0, 0, 60, 40))
    assert ids(osm.ajouter(osm.completer([point("1", 20, 20), LOIN], c), c)) == ["9", "1"]


def test_les_contours_qui_se_touchent_forment_un_parking():
    c = osm.regrouper(contours((0, 0, 20, 40), (20.3, 0, 60, 40), (30, 10, 70, 40), (80, 0, 90, 40), (60, 0, 80, 40),
                               libre=[True, True, True, True, False], noms=["Gare", "", "", "", ""]))
    reuni = {int(i): (round(g.area), n, bool(l)) for g, l, _, i, n in zip(*c)}
    # Les trois premiers sont réunis sans compter deux fois leur partie commune ; un parking couvert ne relie rien
    assert reuni == {101: (20 * 40 + round(39.7 * 40) + 300, "Gare", True), 103: (400, "", True), 104: (800, "", False)}


def test_identifiants_hors_de_ceux_de_l_ign():
    assert osm.numero("w85396321@1") == 10_085_396_321 and osm.numero("r12@34") == 20_000_000_012


@pytest.mark.parametrize("attributs, libre", [
    ({}, True), ({"parking": "surface"}, True), ({"parking": "underground"}, False), ({"parking": "street_side"}, False),
    ({"parking": "surface", "covered": "yes"}, False), ({"location": "underground"}, False), ({"building": "yes"}, False),
])
def test_parking_exterieur(attributs, libre):
    assert osm.exterieur(attributs) == libre


@pytest.mark.parametrize("attributs, ferme", [
    ({}, False), ({"access": "private", "surface": "gravel"}, False), ({"surface": "grass"}, True), ({"access": "no"}, True),
])
def test_parking_ferme(attributs, ferme):
    assert osm.ferme(attributs) == ferme


def test_lecture_d_overture(tmp_path, monkeypatch):
    pa = pytest.importorskip("pyarrow")
    carre, voisin = shapely.box(5.90, 45.60, 5.91, 45.61), shapely.box(5.92, 45.60, 5.93, 45.61)
    table = pa.table({"geometry": shapely.to_wkb([carre, shapely.Point(5.9, 45.6), voisin]), "nom": ["Gare", None, None],
                      "objet": ["w5@1", "n6@1", "r7@2"],
                      "source_tags": pa.array([[("parking", "surface")], None, [("parking", "underground")]],
                                              pa.map_(pa.string(), pa.string()))})
    appels = []
    monkeypatch.setattr(osm, "_telecharger", lambda: appels.append(1) or table)
    for _ in range(2):  # la seconde lecture vient du cache
        c = osm.contours(tmp_path)
        assert list(c.libre) == [True, False] and list(c.id) == [10_000_000_005, 20_000_000_007]  # le point est ignoré
        assert list(c.nom) == ["Gare", ""] and not c.ferme.any()
        assert c.geo[0].area == pytest.approx(780 * 1112, rel=0.01)  # 0,01° en mètres, à cette latitude
    assert len(appels) == 1
