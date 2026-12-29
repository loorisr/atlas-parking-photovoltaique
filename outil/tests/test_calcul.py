"""Chaîne complète sur un parking fictif, avec un climat simple et sans réseau."""

import dataclasses
import json

import numpy as np
import pytest
import shapely
from atlas_parking import calcul, donnees
from cadastre_solaire import calcul as toits
from cadastre_solaire import soleil
from cadastre_solaire.config import Parametres

X, Y = 930_000.0, 6_500_000.0


@pytest.fixture(scope="module")
def ctx(tmp_path_factory):
    lon, lat = toits.VERS_WGS84.transform(X, Y)
    t = np.arange("2021-01-01T01:00", "2022-01-01T01:00", np.timedelta64(1, "h"), dtype="datetime64[m]")
    debut = t - np.timedelta64(30, "m")
    jour = (debut.astype("datetime64[D]") - np.datetime64("2021-01-01")).astype(int) + 1
    heure = (debut - debut.astype("datetime64[D]")).astype(int) / 60
    _, s = soleil.position(jour, heure, lat, lon)
    s = np.maximum(s, 0)
    climat = soleil.climat_type([soleil.tables_horaires({"t": t, "g": 700 * s, "b": 500 * s, "d": 200 * s}, lat, lon)],
                                np.ones(1), lat, lon)
    commune = toits.Commune("73000", shapely.box(X - 5000, Y - 5000, X + 5000, Y + 5000), lat, lon, climat)
    relief = (np.zeros((400, 400), "f4"), X - 5000, Y + 5000, 25.0)
    return toits.Contexte(tmp_path_factory.mktemp("cache"), Parametres(), [commune], relief)


def parking(geo):
    return {"id": "1", "geo": geo, "nom": "", "genre": ""}


def plat(ctx, geo):
    _, _, lignes, colonnes = donnees.fenetre(geo, ctx.p.marge_m)
    return np.full((lignes, colonnes), 300.0, "f4")


def test_un_parking_degage_recoit_l_ensoleillement_du_plan(ctx):
    geo = shapely.box(X, Y, X + 60, Y + 42)
    r = calcul.traiter(ctx, parking(geo), plat(ctx, geo), plat(ctx, geo))
    lieu = ctx.communes[0]
    attendu = soleil.plan_degage(lieu.climat, calcul.INCLINAISON, r["vers"], ctx.p.albedo).sum()
    assert r["irr"] == pytest.approx(attendu, rel=0.01)
    assert sum(r["mois"]) == pytest.approx(r["irr"], abs=6)
    assert r["surface"] == 2520 and r["arbres"] == r["couvert"] == 0 and r["releve"] == 100
    assert r["places"] == sum(f[2] for f in r["files"]) and r["places"] * 12.5 < r["surface"]
    assert 90 <= r["vers"] <= 270  # penché vers le sud


def test_sans_releve_le_parking_garde_l_altitude_du_relief(ctx):
    geo = shapely.box(X, Y, X + 60, Y + 42)
    vide = np.full_like(plat(ctx, geo), -9999)
    plateau = (np.full((400, 400), 300.0, "f4"), *ctx.relief[1:])
    r = calcul.traiter(dataclasses.replace(ctx, relief=plateau), parking(geo), vide, vide)
    lieu = ctx.communes[0]
    attendu = soleil.plan_degage(lieu.climat, calcul.INCLINAISON, r["vers"], ctx.p.albedo).sum()
    assert r["irr"] == pytest.approx(attendu, rel=0.01)  # et non enterré sous le plateau
    assert r["releve"] == r["arbres"] == r["couvert"] == 0


def test_un_immeuble_au_sud_fait_de_l_ombre_et_classe_les_files(ctx):
    geo = shapely.box(X, Y, X + 61, Y + 43)  # des files est-ouest
    surface, terrain = plat(ctx, geo), plat(ctx, geo)
    x0, y0, _, _ = donnees.fenetre(geo, ctx.p.marge_m)
    haut, bas = int((y0 - Y + 5) * 2), int((y0 - Y + 20) * 2)
    surface[haut:bas] += 25
    degage = calcul.traiter(ctx, parking(geo), terrain, terrain)
    ombre = calcul.traiter(ctx, parking(geo), surface, terrain)
    assert ombre["irr"] < 0.85 * degage["irr"]
    rendements = [f[3] for f in ombre["files"]]
    assert rendements == sorted(rendements, reverse=True) and rendements[0] > 1.1 * rendements[-1]
    assert ombre["files"][0][1] > ombre["files"][-1][1]  # la file la plus au nord est la mieux exposée


def test_hors_territoire_ou_sous_un_toit(ctx):
    loin = shapely.box(X + 9000, Y, X + 9060, Y + 42)
    assert calcul.traiter(ctx, parking(loin), plat(ctx, loin), plat(ctx, loin)) is None
    geo = shapely.box(X, Y, X + 60, Y + 42)
    assert calcul.traiter(ctx, parking(geo), plat(ctx, geo) + 6, plat(ctx, geo)) is None


def test_lecture_des_parkings(tmp_path, monkeypatch):
    def objet(cle, nature="Parking", detail=None, etat="En service"):
        return {"geometry": {"type": "Polygon", "coordinates": [[[0, 0, 5], [50, 0, 5], [50, 40, 5], [0, 40, 5], [0, 0, 5]]]},
                "properties": {"cleabs": cle, "nature": nature, "nature_detaillee": detail, "toponyme": None,
                               "etat_de_l_objet": etat, "fictif": False, "inutile": 1}}

    class Reponse:
        def json(self):
            return {"features": [objet("EQ_RESEA0000000000000120"), objet("EQ_RESEA0000000000000121", "Carrefour"),
                                 objet("EQ_RESEA0000000000000122", detail="Parking souterrain"),
                                 objet("EQ_RESEA0000000000000123", etat="En projet")]}

    appels = []
    monkeypatch.setattr(donnees.sources, "_get", lambda *a, **k: appels.append(a) or Reponse())
    lus = donnees.parkings(tmp_path, (0, 0, 30_000, 10_000))
    assert [p["id"] for p in lus] == ["120"] and lus[0]["geo"].area == 2000  # vu dans deux blocs, gardé une fois
    assert len(appels) == 2
    donnees.parkings(tmp_path, (0, 0, 30_000, 10_000))
    assert len(appels) == 2  # relu dans le cache
    json.dumps(lus[0]["id"])


def test_un_parking_a_cheval_revient_a_la_commune_qui_en_a_le_plus(ctx):
    base = ctx.communes[0]
    ouest, est = (toits.Commune(code, shapely.box(xa, Y - 5000, xb, Y + 5000), base.lat, base.lon, base.climat)
                  for code, xa, xb in (("73001", X - 5000, X + 24), ("73002", X + 24, X + 5000)))
    deux = toits.Contexte(ctx.cache, ctx.p, [ouest, est], ctx.relief)
    geo = shapely.box(X, Y, X + 60, Y + 42)
    assert calcul.traiter(deux, parking(geo), plat(ctx, geo), plat(ctx, geo))["commune"] == "73002"
