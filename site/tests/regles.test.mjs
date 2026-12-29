import assert from "node:assert/strict";
import { test } from "node:test";
import { completer, contourFile, echeance, filesEquipees, partMax, placesPour, reserves, simuler } from "../regles.js";

const H = { place: [2.5, 5], wc_m2: 210, ratio_performance: 0.8 };
const parking = (v = {}) => ({
  surface: 2000, couvert: 0, arbres: 0, releve: 100, places: 100, files: [[5.9, 45.7, 60, 1300], [5.901, 45.7, 40, 1000]], ...v,
});

test("échéance : 10 000 m² compris en 2026, 1 500 m² exclus", () => {
  assert.deepEqual([500, 1500, 1501, 9999, 10000].map(echeance), ["aucune", "aucune", "2028", "2028", "2026"]);
});

test("les files les mieux exposées sont équipées d'abord, la dernière en partie", () => {
  assert.deepEqual(filesEquipees(parking(), 70).map((f) => f[2]), [60, 10]);
  assert.deepEqual(filesEquipees(parking(), 0), []);
  assert.equal(filesEquipees(parking(), 500).reduce((s, f) => s + f[2], 0), 100);
});

test("couvrir la moitié d'un parking", () => {
  const p = parking();
  assert.equal(placesPour(p, 0.5, H), 80); // 1 000 m² ÷ 12,5
  const s = simuler(p, 80, H);
  assert.equal(s.part, 0.5);
  assert.ok(Math.abs(s.kwc - 210) < 1e-9);
  assert.ok(Math.abs(s.kwh - (60 * 1300 + 20 * 1000) * 2.625 * 0.8) < 1e-6);
});

test("on ne dépasse jamais les places qui tiennent", () => {
  const p = parking({ places: 40, files: [[5.9, 45.7, 40, 1200]] });
  assert.equal(placesPour(p, 0.5, H), 40);
  assert.equal(partMax(p, H), 0.25);
  assert.deepEqual(reserves(p, H), ["place"]);
  assert.deepEqual(reserves({ ...p, couvert: 30 }, H), ["couvert"]); // 25 % possibles et 30 % déjà couverts
});

test("réserves : seuils, arbres, déjà couvert, relevé incomplet", () => {
  assert.deepEqual(reserves(parking(), H), []);
  assert.deepEqual(reserves(parking({ surface: 1400 }), H), ["seuil"]);
  assert.deepEqual(reserves(parking({ surface: 10500, places: 600 }), H), ["grand"]);
  assert.deepEqual(reserves(parking({ arbres: 60, couvert: 12, releve: 40 }), H), ["arbres", "couvert", "releve"]);
  assert.deepEqual(reserves(parking({ surface: 700, places: 0, files: [] }), H), []); // trop petit pour l'obligation
});

test("une file de 10 places mesure 25 × 5 m et part dans la bonne direction", () => {
  const c = contourFile([5.9, 45.7, 10], 90, H); // vers l'est, donc 5 m vers le sud
  const m = ([a, b], [x, y]) => Math.hypot((x - a) * 77880, (y - b) * 111146);
  assert.ok(Math.abs(m(c[0], c[1]) - 25) < 0.05 && Math.abs(m(c[1], c[2]) - 5) < 0.02);
  assert.ok(c[1][0] > c[0][0] && c[2][1] < c[1][1]);
  assert.deepEqual(c[0], c[4]);
});

test("une estimation sans relevé laser se simule comme une seule file, et se signale", () => {
  const p = completer({ precision: "simple", surface: 2000, places: 100, irr: 1000, point: [5.9, 45.6] });
  const h = { place: [2.5, 5], wc_m2: 210, ratio_performance: 0.8 };
  const s = simuler(p, placesPour(p, 0.5, h), h);
  assert.equal(s.places, 80);
  assert.ok(Math.abs(s.kwh - 80 * 12.5 * 0.21 * 1000 * 0.8) < 1e-6);
  assert.equal(reserves(p, h)[0], "simple");
  const laser = completer({ precision: "lidar", surface: 2000, places: 100, arbres: 12, couvert: 0, releve: 100, files: [[5.9, 45.6, 100, 900]], point: [5.9, 45.6] });
  assert.equal(laser.arbres, 12);
  assert.ok(!reserves(laser, h).includes("simple"));
});
