// Sharding kolekce pohyby_zasob. Běží po schema.js (kolekce už existuje i s validací) a před importem.
//
// Shard key { sklad_id: 1, cas: 1 } (range):
//  - dotazy filtrované podle skladu jdou jen na jeden shard (targeted query),
//  - sklad_id má jen 14 hodnot, proto je složený s časem – chunk se dá dělit i uvnitř jednoho skladu,
//  - cas sám o sobě by byl monotónní a všechny zápisy by šly na poslední chunk (hot shard).
//
// Počty pohybů: S01-S02 = 3320, S03-S07 = 3532, S08-S14 = 3148  -> 3 přibližně stejné chunky.
const NS = "pivo.pohyby_zasob";

try {
  sh.enableSharding("pivo");
} catch (e) {
  print("enableSharding přeskočen: " + e.message);
}
try {
  printjson(sh.shardCollection(NS, { sklad_id: 1, cas: 1 }));
} catch (e) {
  print("shardCollection přeskočen: " + e.message);
}

// Předdělení prázdné kolekce (jinak by 10 000 malých dokumentů zůstalo v jediném chunku).
for (const hranice of ["S03", "S08"]) {
  try {
    sh.splitAt(NS, { sklad_id: hranice, cas: MinKey() });
  } catch (e) {
    print("splitAt " + hranice + " přeskočen: " + e.message);
  }
}

// Každý chunk na jiný shard (kolekce je prázdná, takže přesun je okamžitý).
const rozmisteni = [
  ["S01", "shard1"],
  ["S03", "shard2"],
  ["S08", "shard3"],
];
for (const [sklad, shard] of rozmisteni) {
  try {
    sh.moveChunk(NS, { sklad_id: sklad, cas: ISODate("2025-01-01T00:00:00Z") }, shard);
  } catch (e) {
    print("moveChunk " + sklad + " -> " + shard + " přeskočen: " + e.message);
  }
}
print("Kolekce " + NS + " je rozdělena do shardů.");
