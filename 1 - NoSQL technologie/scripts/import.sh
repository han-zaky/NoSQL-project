#!/bin/bash
# Import dat přes mongos. Kolekce, které už obsahují data, se přeskakují (opakované spuštění nic nezdvojí).
set -e

URI="mongodb://${MONGO_ROOT_USER}:${MONGO_ROOT_PASS}@mongos:27017/pivo?authSource=admin"

for kolekce in sklady produkty pohyby_zasob; do
  pocet=$(mongosh "$URI" --quiet --eval "db.getCollection('${kolekce}').countDocuments({})")
  if [ "$pocet" -gt 0 ]; then
    echo "Kolekce ${kolekce} už obsahuje ${pocet} dokumentů, přeskakuji."
    continue
  fi
  echo "Importuji ${kolekce}..."
  mongoimport --uri "$URI" --collection "$kolekce" --file "/data-in/${kolekce}.json" --jsonArray
done

echo "Hotovo."
