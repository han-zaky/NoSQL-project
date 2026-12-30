// Registrace shardů v clusteru (idempotentní – addShard na už přidaný shard nic nezmění).
const shardy = [
  "shard1/s1n1:27017,s1n2:27017,s1n3:27017",
  "shard2/s2n1:27017,s2n2:27017,s2n3:27017",
  "shard3/s3n1:27017,s3n2:27017,s3n3:27017",
];

for (const s of shardy) {
  printjson(sh.addShard(s));
}
print("Shardy v clusteru: " + db.getSiblingDB("admin").runCommand({ listShards: 1 }).shards.map((s) => s._id).join(", "));
