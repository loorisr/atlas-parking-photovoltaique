import * as maplibre from "./vendor/maplibre-gl.mjs";
import { LOI, contourFile, echeance, filesEquipees, partMax, placesPour, reserves, simuler } from "./regles.js";

const $ = (s) => document.querySelector(s);
// L'espace fine insécable de Intl manque dans la police : on prend l'espace insécable
const nombre = (v, d = 0) => new Intl.NumberFormat("fr-FR", { maximumFractionDigits: d, minimumFractionDigits: d })
  .format(v).replaceAll("\u202f", "\u00a0");
const GEOCODAGE = "https://data.geopf.fr/geocodage";
const TEINTES = { 2026: "#f0562b", 2028: "#ffc42e", aucune: "#b9b6c6" };
const ZOOM_CONTOUR = 13.5;
const ORIENTATIONS = ["le nord", "le nord-est", "l’est", "le sud-est", "le sud", "le sud-ouest", "l’ouest", "le nord-ouest"];

const petitEcran = matchMedia("(max-width: 800px)");
const sansMouvement = matchMedia("(prefers-reduced-motion: reduce)");

let donnees;
let hypotheses;
let parkings; // Map : numéro → propriétés
let carte;
let choisi = null;

async function lire(url) {
  const r = await fetch(url);
  if (!r.ok) throw new Error(`${url} : ${r.status}`);
  return r.json();
}

let effacement;
/** Message bref au-dessus de la page ; `durable` pour une erreur qui doit rester affichée. */
function annoncer(texte, durable = false) {
  clearTimeout(effacement);
  $("#message").textContent = texte;
  if (texte && !durable) effacement = setTimeout(() => { $("#message").textContent = ""; }, 5000);
}

// ---------------------------------------------------------------- Démarrage

async function demarrer() {
  try {
    donnees = await lire("data/parkings.json");
  } catch (e) {
    annoncer("Le fichier data/parkings.json manque. Lancez l’outil de calcul pour le produire.", true);
    throw e;
  }
  hypotheses = donnees.hypotheses;
  parkings = new Map(donnees.parkings.features.map((f) => {
    f.properties.echeance = echeance(f.properties.surface);
    return [f.id, { id: f.id, ...f.properties }];
  }));
  document.title = `Atlas parking photovoltaïque – ${donnees.nom}`;
  $("#territoire").textContent = `Prototype, ${donnees.nom}`;
  afficherTerritoire();
  creerCarte();
  brancherRecherche();
  brancherFiche();
}

function chiffres(cible, liste) {
  $(cible).innerHTML = liste.map(([v, u, l]) => `<div><dt>${l}</dt><dd>${v}${u ? ` <small>${u}</small>` : ""}</dd></div>`).join("");
}

/** Production si chaque parking concerné couvre la moitié de sa surface, ou tout ce qui tient. */
const obligation = (p) => simuler(p, placesPour(p, LOI.part, hypotheses), hypotheses);

function afficherTerritoire() {
  const tous = [...parkings.values()];
  const concernes = tous.filter((p) => p.echeance !== "aucune");
  const communes = new Map();
  let kwc = 0, kwh = 0;
  for (const p of concernes) {
    const s = obligation(p);
    kwc += s.kwc;
    kwh += s.kwh;
    const c = communes.get(p.commune) ?? { nom: donnees.communes[p.commune], n: 0, kwh: 0, points: [] };
    c.n += 1;
    c.kwh += s.kwh;
    c.points.push(p.point);
    communes.set(p.commune, c);
  }
  chiffres("#bilan", [
    [nombre(concernes.length), "", "parkings concernés"],
    [nombre(kwc / 1000), "MWc", "installables"],
    [nombre(kwh / 1e6), "GWh", "par an"],
  ]);
  document.querySelectorAll("#filtres label").forEach((l) => {
    const cle = l.querySelector("input").value;
    l.querySelector("i").style.background = TEINTES[cle];
    l.querySelector("b").textContent = nombre(tous.filter((p) => p.echeance === cle).length);
  });

  const tri = [...communes.values()].sort((a, b) => b.kwh - a.kwh);
  const lister = (visibles) => {
    $("#communes").innerHTML = tri.slice(0, visibles).map((c, i) => `<li><button type="button" data-commune="${i}" style="--part:${(100 * c.kwh) / tri[0].kwh}%">
      <span>${c.nom} <small>${nombre(c.n)} parking${c.n > 1 ? "s" : ""}</small></span><span>${nombre(c.kwh / 1e6, 1)}</span><i></i></button></li>`).join("");
    $("#plus").hidden = visibles >= tri.length;
  };
  lister(tri.length > 12 ? 8 : tri.length);
  $("#plus").textContent = `Voir les ${tri.length} communes`;
  $("#plus").addEventListener("click", () => { lister(tri.length); $("#communes li:nth-child(9) button").focus(); });
  $("#communes").addEventListener("click", (ev) => {
    const bouton = ev.target.closest("button");
    if (!bouton) return;
    const [lons, lats] = [0, 1].map((k) => tri[bouton.dataset.commune].points.map((p) => p[k]));
    if (petitEcran.matches) scrollTo({ top: 0 });
    carte.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]],
      { padding: 50, maxZoom: 16, animate: !sansMouvement.matches });
  });

  const date = new Date(donnees.date).toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" });
  $("#mise-a-jour").textContent = `Calcul du ${date}.`;
  $("[data-inclinaison]").textContent = `${nombre(hypotheses.inclinaison)}°`;
  $("[data-wc]").textContent = `${nombre(hypotheses.wc_m2)} Wc`;
  $("[data-annees]").textContent = `de ${hypotheses.annees[0]} à ${hypotheses.annees[1]}`;
  $("[data-pertes]").textContent = `${nombre((1 - hypotheses.ratio_performance) * 100)} %`;
}

// ---------------------------------------------------------------- Carte

function wmts(couche, format) {
  return "https://data.geopf.fr/wmts?SERVICE=WMTS&REQUEST=GetTile&VERSION=1.0.0&STYLE=normal&TILEMATRIXSET=PM"
    + `&LAYER=${couche}&FORMAT=${format}&TILEMATRIX={z}&TILEROW={y}&TILECOL={x}`;
}

function creerCarte() {
  const [o, s, e, n] = donnees.bornes;
  const source = "© <a href='https://geoservices.ign.fr/'>IGN</a>, <a href='https://www.cmsaf.eu/'>EUMETSAT</a>";
  const vide = { type: "FeatureCollection", features: [] };
  const polygones = donnees.contour.type === "Polygon" ? [donnees.contour.coordinates] : donnees.contour.coordinates;
  const monde = [[-180, -85], [180, -85], [180, 85], [-180, 85], [-180, -85]];
  const points = donnees.parkings.features.map((f) => ({
    type: "Feature", id: f.id, properties: { echeance: f.properties.echeance, surface: f.properties.surface },
    geometry: { type: "Point", coordinates: f.properties.point },
  }));
  const teinte = ["match", ["get", "echeance"], "2026", TEINTES[2026], "2028", TEINTES[2028], TEINTES.aucune];
  const rayon = (min, max) => ["interpolate", ["linear"], ["sqrt", ["get", "surface"]], 22, min, 180, max];

  const ancre = new URLSearchParams(location.hash.slice(1)); // à lire avant de créer la carte, qui la réécrit
  carte = new maplibre.Map({
    container: "carte",
    hash: "carte",
    maxBounds: [[o - 1.5, s - 1], [e + 1.5, n + 1]],
    maxZoom: 21,
    pitchWithRotate: false,
    attributionControl: { compact: true },
    locale: {
      "NavigationControl.ZoomIn": "Zoomer", "NavigationControl.ZoomOut": "Dézoomer",
      "GeolocateControl.FindMyLocation": "Me localiser",
      "GeolocateControl.LocationNotAvailable": "Position indisponible",
      "AttributionControl.ToggleAttribution": "Afficher les sources",
    },
    style: {
      version: 8,
      sources: {
        photo: { type: "raster", tiles: [wmts("HR.ORTHOIMAGERY.ORTHOPHOTOS", "image/jpeg")], tileSize: 256, maxzoom: 19, attribution: source },
        plan: { type: "raster", tiles: [wmts("GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2", "image/png")], tileSize: 256, maxzoom: 19, attribution: source },
        parkings: { type: "geojson", data: donnees.parkings },
        points: { type: "geojson", data: { type: "FeatureCollection", features: points } },
        ombrieres: { type: "geojson", data: vide },
        hors: { type: "geojson", data: { type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [monde, ...polygones.map((p) => p[0])] } } },
      },
      layers: [
        { id: "fond", type: "background", paint: { "background-color": "#16141c" } },
        {
          id: "photo", type: "raster", source: "photo",
          paint: {
            "raster-brightness-max": ["interpolate", ["linear"], ["zoom"], 12, 0.62, 15, 1],
            "raster-saturation": ["interpolate", ["linear"], ["zoom"], 12, -0.5, 15, 0],
          },
        },
        { id: "plan", type: "raster", source: "plan", layout: { visibility: "none" }, paint: { "raster-saturation": -0.7 } },
        { id: "hors", type: "fill", source: "hors", paint: { "fill-color": "#0f0c18", "fill-opacity": ["interpolate", ["linear"], ["zoom"], 11, 0.82, 15, 0.5] } },
        { id: "limite", type: "line", source: "hors", paint: { "line-color": "#ffffff", "line-opacity": 0.7, "line-width": 1.5 } },
        {
          id: "points", type: "circle", source: "points", maxzoom: ZOOM_CONTOUR,
          layout: { "circle-sort-key": ["get", "surface"] },
          paint: {
            "circle-color": teinte, "circle-stroke-color": "#16141c", "circle-stroke-width": 1,
            "circle-radius": ["interpolate", ["linear"], ["zoom"], 8, rayon(1.5, 7), 13, rayon(4, 16)],
          },
        },
        {
          id: "parkings", type: "fill", source: "parkings", minzoom: ZOOM_CONTOUR,
          paint: { "fill-color": teinte, "fill-opacity": ["case", ["boolean", ["feature-state", "choisi"], false], 0.12, 0.5] },
        },
        {
          id: "contours", type: "line", source: "parkings", minzoom: ZOOM_CONTOUR,
          paint: { "line-color": ["case", ["boolean", ["feature-state", "choisi"], false], "#ffffff", teinte], "line-width": ["case", ["boolean", ["feature-state", "choisi"], false], 3, 1.5] },
        },
        { id: "ombrieres", type: "fill", source: "ombrieres", paint: { "fill-color": "#14213d", "fill-opacity": 0.85 } },
        { id: "cadres", type: "line", source: "ombrieres", paint: { "line-color": "#c9d6ea", "line-width": ["interpolate", ["linear"], ["zoom"], 16, 0.4, 20, 2] } },
      ],
    },
  });
  if (petitEcran.matches) carte.once("idle", () => { // laisse la place à la carte ; le bouton « i » la rouvre
    const mention = $(".maplibregl-ctrl-attrib");
    mention?.classList.remove("maplibregl-compact-show");
    mention?.removeAttribute("open");
  });
  window.carteParkings = carte; // accès depuis la console et les tests
  carte.addControl(new maplibre.NavigationControl({ showCompass: false }), "top-right");
  carte.addControl(new maplibre.GeolocateControl({ positionOptions: { enableHighAccuracy: true } }), "top-right");
  carte.touchZoomRotate.disableRotation();

  // Le volet recouvre une partie de la carte : le centre utile est décalé d'autant
  const degager = () => carte.setPadding(petitEcran.matches ? { top: 72, bottom: 24, left: 0, right: 0 } : { top: 0, bottom: 0, left: 432, right: 0 });
  petitEcran.addEventListener("change", degager);
  degager();
  if (!ancre.has("carte")) carte.fitBounds(donnees.bornes, { padding: 24, animate: false });

  for (const couche of ["points", "parkings"]) {
    carte.on("mouseenter", couche, () => { carte.getCanvas().style.cursor = "pointer"; });
    carte.on("mouseleave", couche, () => { carte.getCanvas().style.cursor = ""; });
  }
  carte.on("click", (ev) => {
    const r = petitEcran.matches ? 12 : 4;
    const cadre = [[ev.point.x - r, ev.point.y - r], [ev.point.x + r, ev.point.y + r]];
    const f = carte.queryRenderedFeatures(ev.point, { layers: ["parkings"] })[0]
      ?? carte.queryRenderedFeatures(cadre, { layers: ["parkings", "points"] })[0];
    if (f) choisir(f.id);
  });

  document.querySelectorAll("[data-fond]").forEach((b) => b.addEventListener("click", () => {
    document.querySelectorAll("[data-fond]").forEach((a) => a.setAttribute("aria-pressed", a === b));
    for (const f of ["photo", "plan"]) carte.setLayoutProperty(f, "visibility", f === b.dataset.fond ? "visible" : "none");
  }));
  $("#filtres").addEventListener("change", () => {
    const visibles = [...document.querySelectorAll("#filtres input:checked")].map((c) => c.value);
    for (const c of ["points", "parkings", "contours"]) carte.setFilter(c, ["in", ["get", "echeance"], ["literal", visibles]]);
  });

  const partage = Number(ancre.get("parking"));
  if (parkings.has(partage)) carte.once("load", () => choisir(partage));
}

function noterDansLAdresse(id) {
  const p = new URLSearchParams(location.hash.slice(1));
  if (id) p.set("parking", id); else p.delete("parking");
  history.replaceState(null, "", `#${decodeURIComponent(p)}`);
}

// ---------------------------------------------------------------- Fiche d'un parking

const VERDICTS = {
  2026: ["Probablement concerné depuis le 1er juillet 2026", "Il fait 10 000 m² ou plus. Le propriétaire a pu obtenir un délai ou une dispense."],
  2028: ["Probablement concerné au 1er juillet 2028", "Il fait entre 1 500 et 10 000 m²."],
  aucune: ["Sous le seuil de la loi", "L’obligation vise les parkings existants de plus de 1 500 m². Elle peut s’appliquer dès 500 m² si le parking est refait ou lié à un bâtiment neuf."],
};

const RESERVES = {
  seuil: () => "Sa surface est proche de 1 500 m² : une mesure sur place peut changer la réponse.",
  grand: () => "Sa surface est proche de 10 000 m² : une mesure sur place peut changer l’échéance.",
  arbres: (p) => `Les arbres couvrent ${p.arbres} % du contour. À partir de la moitié, bien répartis, ils peuvent dispenser d’ombrières.`,
  couvert: (p) => `Le relevé montre un toit ou un étage sur ${p.couvert} % du contour. Des ombrières solaires comptent dans l’obligation ; un bâtiment ou un parking à étages change la surface à retenir.`,
  place: (p) => `L’implantation type ne couvre que ${nombre(100 * partMax(p, hypotheses))} % du parking, sous la moitié demandée. Il faudrait couvrir aussi des allées, ou ajouter des arbres.`,
  releve: () => "Le relevé laser est incomplet ici : des arbres ou des ombrières ont pu échapper au calcul.",
};

function choisir(id) {
  if (choisi) carte.setFeatureState({ source: "parkings", id: choisi.id }, { choisi: false });
  const p = choisi = parkings.get(id);
  carte.setFeatureState({ source: "parkings", id }, { choisi: true });
  noterDansLAdresse(id);

  const commune = donnees.communes[p.commune];
  $("#titre").textContent = p.nom || "Parking";
  $("#sous-titre").textContent = `${nombre(p.surface)} m², ${commune}`;
  // Le nom de la rue, sans numéro : l'adresse la plus proche peut être celle du voisin
  if (!p.nom) lire(`${GEOCODAGE}/reverse?lon=${p.point[0]}&lat=${p.point[1]}&index=address&limit=1`).then((r) => {
    const a = r.features[0]?.properties;
    const rue = a?.street ?? a?.name;
    if (rue && a.distance < 200 && choisi?.id === id) $("#titre").textContent = `Parking, ${rue}`;
  }).catch(() => {}); // sans adresse, le titre par défaut suffit

  const [titre, texte] = VERDICTS[p.echeance];
  $("#verdict i").style.background = TEINTES[p.echeance];
  $("#verdict h3").innerHTML = titre.replace("1er", "1<sup>er</sup>");
  $("#verdict p").textContent = texte;

  const points = reserves(p, hypotheses);
  $("#a-verifier").hidden = !points.length;
  $("#a-verifier ul").replaceChildren(...points.map((cle) => {
    const li = document.createElement("li");
    li.textContent = RESERVES[cle](p);
    return li;
  }));

  $("#releves").innerHTML = [
    ["Places qui tiennent sous des ombrières", nombre(p.places)],
    ["Arbres", `${p.arbres} %`],
    ["Toit ou étage", `${p.couvert} %`],
    ...(p.places ? [["Ombrières penchées vers", ORIENTATIONS[Math.round(p.vers / 45) % 8]], ["Soleil reçu", `${nombre(p.irr)} kWh/m² par an`]] : []),
  ].map(([l, v]) => `<div><dt>${l}</dt><dd>${v}</dd></div>`).join("");

  $("#installation").hidden = !p.places;
  $("#impossible").hidden = Boolean(p.places);
  $("#part").max = p.places;
  $("#part").value = placesPour(p, LOI.part, hypotheses);
  afficherSimulation();

  $("#accueil").hidden = true;
  $("#fiche").hidden = false;
  document.body.classList.add("parking");
  $("#contenu").scrollTop = 0;
  if (petitEcran.matches) scrollTo({ top: 0 });
  carte.resize();
  cadrer(p);
}

function cadrer(p) {
  const f = donnees.parkings.features.find((x) => x.id === p.id);
  const xy = f.geometry.coordinates.flat(f.geometry.type === "Polygon" ? 1 : 2);
  const [lons, lats] = [0, 1].map((k) => xy.map((c) => c[k]));
  carte.fitBounds([[Math.min(...lons), Math.min(...lats)], [Math.max(...lons), Math.max(...lats)]],
    { padding: petitEcran.matches ? 24 : 70, maxZoom: 19, duration: sansMouvement.matches ? 0 : 1200 });
}

function afficherSimulation() {
  const p = choisi;
  const places = p.places ? Number($("#part").value) : 0;
  const s = simuler(p, places, hypotheses);
  $("#part").style.setProperty("--part", `${p.places ? (100 * places) / p.places : 0}%`);
  $("#part-valeur").textContent = `${nombre(100 * s.part)} % du parking`;
  $("#part").setAttribute("aria-valuetext", `${nombre(100 * s.part)} % du parking, ${nombre(s.places)} places`);
  let conseil = "Réglez la part du parking à couvrir.";
  if (p.echeance !== "aucune") {
    if (s.part >= LOI.part - 1e-9) conseil = "C’est la moitié du parking ou plus, comme le demande la loi.";
    else if (s.part + p.couvert / 100 >= LOI.part) conseil = `Avec les ${p.couvert} % déjà sous un toit, s’il est solaire, la moitié du parking est couverte.`;
    else if (s.part >= LOI.partMixte) conseil = "Suffisant si des arbres ombragent le reste, jusqu’à la moitié du parking.";
    else conseil = "C’est moins que le minimum de la loi, 17,5 % même avec des arbres.";
  }
  $("#conseil").textContent = conseil;
  chiffres("#essentiel", [
    [nombre(s.kwh / 1000), "MWh", "produits par an"],
    [nombre(s.kwc), "kWc", "installés"],
    [nombre(s.places), "", "places à l’ombre"],
  ]);
  carte.getSource("ombrieres")?.setData({
    type: "FeatureCollection",
    features: filesEquipees(p, places).map((f) => ({ type: "Feature", properties: {}, geometry: { type: "Polygon", coordinates: [contourFile(f, p.axe, hypotheses)] } })),
  });
}

function quitter() {
  carte.setFeatureState({ source: "parkings", id: choisi.id }, { choisi: false });
  carte.getSource("ombrieres").setData({ type: "FeatureCollection", features: [] });
  choisi = null;
  noterDansLAdresse(null);
  $("#fiche").hidden = true;
  $("#accueil").hidden = false;
  document.body.classList.remove("parking");
  carte.resize();
  $("#contenu").focus({ preventScroll: true });
}

function brancherFiche() {
  $("#retour").addEventListener("click", quitter);
  $("#part").addEventListener("input", afficherSimulation);
  $("#ouvrir-methode").addEventListener("click", () => $("#methode").showModal());
  $("#partager").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(location.href);
      annoncer("Lien copié");
    } catch {
      annoncer("Copiez l’adresse de la page pour partager ce parking.");
    }
  });
}

// ---------------------------------------------------------------- Recherche d'adresse

function brancherRecherche() {
  const champ = $("#adresse");
  const liste = $("#propositions");
  const departements = [...new Set(Object.keys(donnees.communes).map((c) => c.slice(0, c.startsWith("97") ? 3 : 2)))];
  let resultats = [];
  let actif = -1;
  let attente;
  let numero = 0;

  const fermer = () => { liste.hidden = true; champ.setAttribute("aria-expanded", "false"); champ.removeAttribute("aria-activedescendant"); actif = -1; };
  const surligner = (k) => {
    actif = k;
    [...liste.children].forEach((li, i) => li.setAttribute("aria-selected", i === k));
    if (k >= 0) champ.setAttribute("aria-activedescendant", `proposition-${k}`);
  };

  async function chercher() {
    const texte = champ.value.trim();
    const moi = ++numero;
    if (texte.length < 3) { resultats = []; fermer(); return; }
    const { lat, lng } = carte.getCenter();
    const r = await lire(`${GEOCODAGE}/search?${new URLSearchParams({ q: texte, limit: 6, autocomplete: 1, index: "address", lat, lon: lng, depcode: departements.join(",") })}`);
    if (moi !== numero) return;
    resultats = r.features;
    liste.replaceChildren(...resultats.map((f, i) => {
      const li = document.createElement("li");
      li.id = `proposition-${i}`;
      li.setAttribute("role", "option");
      li.textContent = f.properties.label;
      li.addEventListener("mousedown", (ev) => { ev.preventDefault(); aller(f); });
      return li;
    }));
    liste.hidden = !resultats.length;
    champ.setAttribute("aria-expanded", String(resultats.length > 0));
    surligner(-1);
    annoncer(resultats.length ? "" : `Aucune adresse trouvée en ${donnees.nom}.`);
  }
  const chercherSansEchec = () => chercher().catch(() => {
    annoncer("La recherche d’adresse ne répond pas. Vous pouvez naviguer directement sur la carte.");
  });

  function aller(f) {
    clearTimeout(attente);
    numero++;
    champ.value = f.properties.label;
    fermer();
    champ.blur();
    if (petitEcran.matches) scrollTo({ top: 0 });
    if (choisi) quitter();
    const zoom = { housenumber: 17, street: 16, locality: 16 }[f.properties.type] ?? 14;
    carte.flyTo({ center: f.geometry.coordinates, zoom, duration: sansMouvement.matches ? 0 : 1600 });
    annoncer("Choisissez un parking sur la carte.");
  }

  champ.addEventListener("input", () => { clearTimeout(attente); attente = setTimeout(chercherSansEchec, 250); });
  champ.addEventListener("blur", fermer);
  champ.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape") fermer();
    if ((ev.key === "ArrowDown" || ev.key === "ArrowUp") && resultats.length) {
      ev.preventDefault();
      liste.hidden = false;
      surligner((actif + (ev.key === "ArrowDown" ? 1 : -1) + resultats.length) % resultats.length);
    }
  });
  $("#recherche").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    clearTimeout(attente);
    if (actif < 0) await chercherSansEchec();
    const f = resultats[Math.max(actif, 0)];
    if (f) aller(f);
  });
}

demarrer();
