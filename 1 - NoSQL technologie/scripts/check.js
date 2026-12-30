// Kontrola clusteru (spouští check.sh přes mongos).
const user = process.env.MONGO_ROOT_USER;
const pass = process.env.MONGO_ROOT_PASS;
let chyby = 0;

function stavRs(popis, hosty, rsName) {
  const conn = new Mongo(`mongodb://${user}:${pass}@${hosty}/?replicaSet=${rsName}&authSource=admin`);
  const st = conn.getDB("admin").runCommand({ replSetGetStatus: 1 });
  print(`\n== ${popis} (${rsName}) ==`);
  let primary = 0;
  for (const m of st.members) {
    print(`  ${m.name.padEnd(12)} ${m.stateStr.padEnd(10)} health=${m.health}`);
    if (m.stateStr === "PRIMARY") primary++;
    if (m.health !== 1) chyby++;
  }
  if (primary !== 1) chyby++;
}

// 1) config servery a shardy
stavRs("Config servery", "cfg1:27017,cfg2:27017,cfg3:27017", "cfg");
for (const s of db.getSiblingDB("admin").runCommand({ listShards: 1 }).shards) {
  stavRs("Shard", s.host.split("/")[1], s._id);
}

// 2) rozložení dat – $collStats se vyhodnotí na každém shardu zvlášť
print("\n== Dokumenty podle shardů (pohyby_zasob) ==");
let soucet = 0;
db.pohyby_zasob
  .aggregate([{ $collStats: { storageStats: {} } }])
  .forEach((s) => {
    print(`  ${s.shard.padEnd(8)} dokumentů: ${s.storageStats.count}`);
    soucet += s.storageStats.count;
  });
print(`  celkem: ${soucet}`);

// 3) chunky
print("\n== Chunky ==");
const cfg = db.getSiblingDB("config");
const kol = cfg.collections.findOne({ _id: "pivo.pohyby_zasob" });
if (kol) {
  cfg.chunks.aggregate([{ $match: { uuid: kol.uuid } }, { $group: { _id: "$shard", chunku: { $sum: 1 } } }, { $sort: { _id: 1 } }]).forEach((c) => print(`  ${c._id}: ${c.chunku} chunků`));
} else {
  print("  kolekce pohyby_zasob není sharded");
  chyby++;
}
print("  balancer zapnutý: " + sh.getBalancerState());

// 4) počty záznamů
print("\n== Počty záznamů ==");
for (const [k, ocekavano] of [["sklady", 14], ["produkty", 300], ["pohyby_zasob", 10000]]) {
  const n = db.getCollection(k).countDocuments({});
  print(`  ${k.padEnd(14)} ${n} (očekáváno ${ocekavano}) ${n === ocekavano ? "OK" : "CHYBA"}`);
  if (n !== ocekavano) chyby++;
}

print(chyby === 0 ? "\nCluster je v pořádku." : `\nNalezeno problémů: ${chyby}`);
