// Génère donnees/pays_carte.json : tracé SVG de chaque pays, même projection que donnees/carte.json
// Usage : npm install world-atlas@2 topojson-client@3 d3-geo@3 world-countries@5 (dans un dossier à part), puis
// node outils/generer_pays_carte.mjs <dossier>/node_modules donnees/carte.json collecteur/pays.json donnees/pays_carte.json
import { createRequire } from "module";
import fs from "fs";
const [modules, carteChemin, paysChemin, sortie] = process.argv.slice(2);
const require = createRequire(modules + "/");
const topo = require("topojson-client"), d3 = require("d3-geo");
const atlas = require("world-atlas/countries-110m.json"), pays = require("world-countries");
const carte = JSON.parse(fs.readFileSync(carteChemin, "utf8"));
const nomsFr = JSON.parse(fs.readFileSync(paysChemin, "utf8")).noms_fr;

// cadre de la carte existante (Antarctique exclu)
let X = [], Y = [];
for (const z of Object.values(carte.zones)) {
  const n = z.d.match(/-?\d+\.?\d*/g).map(Number);
  for (let i = 0; i < n.length; i += 2) { X.push(n[i]); Y.push(n[i + 1]); }
}
const cible = [[Math.min(...X), Math.min(...Y)], [Math.max(...X), Math.max(...Y)]];

const tous = topo.feature(atlas, atlas.objects.countries).features.filter(f => f.id !== "010");
const fc = { type: "FeatureCollection", features: tous };
const proj = d3.geoNaturalEarth1().fitExtent(cible, fc);
const brut = d3.geoNaturalEarth1().scale(1).translate([0, 0]), b = d3.geoPath(brut).bounds(fc);
console.error("échelles x/y :", ((cible[1][0] - cible[0][0]) / (b[1][0] - b[0][0])).toFixed(2),
              ((cible[1][1] - cible[0][1]) / (b[1][1] - b[0][1])).toFixed(2));
const chemin = d3.geoPath(proj).digits(1);
const parNum = Object.fromEntries(pays.map(p => [p.ccn3, p]));
const sortieJson = { _commentaire: "Tracé des pays (Natural Earth 1:110 M via world-atlas, domaine public), même projection " +
  "et même repère 960 x 480 que carte.json. Clé : code ISO 3166-1 alpha-3. Généré par un script, ne pas modifier à la main.", pays: {} };
for (const f of tous) {
  const p = parNum[f.id], iso = p ? p.cca3 : (f.properties.name === "Kosovo" ? "XKX" : null);
  if (!iso) continue;   // territoires sans code (Chypre du Nord, Somaliland…)
  const d = chemin(f); if (!d) continue;
  const c = chemin.centroid(f).map(v => Math.round(v));
  sortieJson.pays[iso] = { nom: nomsFr[iso] || p?.translations?.fra?.common || f.properties.name,
                           nom_en: p?.name?.common || f.properties.name, d, centre: c };
}
fs.writeFileSync(sortie, JSON.stringify(sortieJson));
console.error(Object.keys(sortieJson.pays).length, "pays,", (fs.statSync(sortie).size / 1024).toFixed(0), "ko");
