"""Estimation simplifiée et fichiers du site, sans réseau."""

import json
from types import SimpleNamespace

import numpy as np
import pytest
import shapely
from atlas_parking import calcul, donnees, ensoleillement, france, publication
from cadastre_solaire import calcul as toits
from cadastre_solaire import noyaux, soleil
from cadastre_solaire.config import Parametres

X, Y = 930_000.0, 6_500_000.0
N = (len(ensoleillement.LATITUDES), len(ensoleillement.LONGITUDES))


@pytest.fixture(scope="module")
def tables():
    """Ciel identique partout, soleil calculé pour chaque maille autour du parking."""
    lon, lat = toits.VERS_WGS84.transform(X, Y)
    t = np.arange("2021-01-01T00:00", "2022-01-01T00:00", np.timedelta64(1, "h"), dtype="datetime64[m]")
    debut = t - np.timedelta64(30, "m")
    jour = (debut.astype("datetime64[D]") - np.datetime64("2021-01-01")).astype(int) % 365 + 1
    heure = (debut - debut.astype("datetime64[D]")).astype(int) / 60
    _, s = soleil.position(jour, heure, lat, lon)
    s = np.maximum(s, 0)
    france._series = {2021: {"g": np.broadcast_to(700 * s, (*N, len(t))), "b": np.broadcast_to(500 * s, (*N, len(t)))}}
    un = france._tables_point((int((lat - ensoleillement.LATITUDES[0]) * 4), int((lon - ensoleillement.LONGITUDES[0]) * 4)))
    france._series = {}
    return {c: np.broadcast_to(v, (*N, 12, 24)) for c, v in un.items()}


def etat(tables, relief):
    p = Parametres()
    return SimpleNamespace(p=p, relief=relief, tables=tables, rayons=noyaux.rayons_proches(p.azimuts, p.marge_m),
                           plat=np.zeros((3, 3), "f4"))


def plaine():
    return np.zeros((400, 400), "i2"), X - 10_000, Y + 10_000, 50.0


def parking(geo, **k):
    return {"id": "7", "geo": geo, "nom": "", "genre": ""} | k


GEO = shapely.box(X, Y, X + 61, Y + 43)


def test_climat_entre_quatre_mailles():
    base = np.ones((12, 24))
    t = {c: np.zeros((*N, 12, 24)) for c in ("direct_h", "diffus", "global_h")}
    t["global_h"][4, 8], t["global_h"][5, 8] = base, 3 * base
    lat, lon = ensoleillement.LATITUDES[4] + 0.125, ensoleillement.LONGITUDES[8]
    assert france.climat(t, lat, lon).global_h == pytest.approx(2 * 24 * soleil.JOURS_MOIS)


def test_terrain_degage_comme_le_calcul_complet_sans_obstacle(tables):
    r = france.estimer(etat(tables, plaine()), parking(GEO))
    lon, lat = toits.VERS_WGS84.transform(X, Y)
    climat = france.climat(tables, lat, lon)
    assert r["irr"] == pytest.approx(soleil.plan_degage(climat, calcul.INCLINAISON, r["vers"], 0.2).sum(), rel=0.01)
    ctx = toits.Contexte(None, Parametres(), [toits.Commune("73000", GEO.buffer(2000), lat, lon, climat)],
                         (np.zeros((400, 400), "f4"), X - 5000, Y + 5000, 25.0))
    _, _, h, w = donnees.fenetre(GEO, 120)
    plat = np.zeros((h, w), "f4")
    complet = calcul.traiter(ctx, parking(GEO), plat, plat)
    assert r["places"] == complet["places"] and r["irr"] == pytest.approx(complet["irr"], rel=0.005)


def test_une_montagne_au_sud_fait_de_l_ombre(tables):
    z, *reste = plaine()
    z[240:, :] = 2500  # à 2 km au sud
    assert france.estimer(etat(tables, (z, *reste)), parking(GEO))["irr"] < 0.7 * france.estimer(etat(tables, plaine()), parking(GEO))["irr"]


def test_rattachement_a_la_commune_majoritaire():
    communes = [("2A004", shapely.box(X, Y, X + 100, Y + 100)), ("2A005", shapely.box(X + 100, Y, X + 200, Y + 100))]
    p = [parking(shapely.box(X + a, Y, X + a + 50, Y + 50)) for a in (10, 70, 80, 500)]
    assert france.rattacher(p, communes) == ["2A004", "2A004", "2A005", None]


def resultat(id_, surface, commune="73001", **k):
    return {"id": id_, "geo": GEO, "nom": "", "genre": "", "surface": surface, "places": 100, "irr": 1000, "commune": commune} | k


COMMUNES = [("73001", GEO.buffer(500)), ("2A004", GEO.buffer(500))]
NOMS = {"73001": "Un", "2A004": "Deux"}


def test_une_estimation_simple_ne_remplace_pas_le_laser(tmp_path):
    files = [[5.9, 45.6, 40, 1200], [5.9, 45.6, 60, 900]]
    publication.departements([resultat("1", 2000, files=files, arbres=3)], COMMUNES, NOMS, tmp_path, "lidar", (2014, 2023))
    publication.departements([resultat("1", 2000), resultat("2", 12_000, "2A004"), resultat("3", 900, "2A004")],
                             COMMUNES, NOMS, tmp_path, "simple", (2012, 2021))
    publication.index(tmp_path, {"73": "Savoie", "2A": "Corse-du-Sud"})
    f = json.loads((tmp_path / "france.json").read_text())
    assert [(d["code"], d["precision"], d["n"]) for d in f["departements"]] == [("2A", "simple", [1, 0, 1]), ("73", "lidar", [0, 1, 0])]
    assert f["points"]["surface"] == [12_000, 2000, 900] and f["points"]["dep"] == [0, 1, 0]
    # La moitié de 2 000 m² : 80 places, les 40 meilleures puis 40 des autres
    assert f["departements"][1]["gwh"] == pytest.approx(12.5 * 0.21 * 0.8 * (40 * 1200 + 40 * 900) / 1e6, abs=0.006)
    assert publication.moitie({"places": 100, "surface": 12_000, "irr": 1000}, 0.8) == pytest.approx((262.5, 210_000))
