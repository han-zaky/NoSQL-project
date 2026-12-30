#!/bin/bash
# Spustí JS soubor v mongosh přes router mongos. Použití: run_js.sh <soubor.js>
set -e
URI="mongodb://${MONGO_ROOT_USER}:${MONGO_ROOT_PASS}@mongos:27017/pivo?authSource=admin"
mongosh "$URI" --quiet --file "$1"
