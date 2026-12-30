#!/bin/bash
# Kontrolní skript: stav config serverů a shardů, rozložení dat. Spuštění: docker compose run --rm check
set -e
URI="mongodb://${MONGO_ROOT_USER}:${MONGO_ROOT_PASS}@mongos:27017/pivo?authSource=admin"
mongosh "$URI" --quiet --file /scripts-in/check.js
