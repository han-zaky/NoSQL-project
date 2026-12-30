#!/bin/bash
# Jednorázová setup služba (idempotentní – lze spustit opakovaně, výsledek je pokaždé stejný):
#  1. nastaví heslo uživatele elastic a kibana_system,
#  2. vytvoří roli logstash_writer (zápis jen do indexů manga-*),
#  3. vytvoří/aktualizuje uživatele pro Logstash.
# ELASTIC_PASSWORD v kontejneru Elasticsearch je jen bootstrap heslo (bez něj by neprošel healthcheck, na který setup čeká);
# setup ho poté nastaví ještě jednou explicitně přes Security API.
# Všechna volání API jsou PUT/POST se stejným výsledkem při opakování.
set -euo pipefail

ES="http://elasticsearch:9200"
AUTH="elastic:${ELASTIC_PASSWORD}"

# volání API: opakuje se jen při dočasné chybě (503 – bezpečnostní index ještě není připraven), jinak musí vrátit 2xx
api() {
  local metoda="$1" cesta="$2" telo="$3"
  local kod
  kod=$(curl -s -o /tmp/odpoved.json -w '%{http_code}' --retry 15 --retry-delay 2 --retry-all-errors \
        -u "$AUTH" -X "$metoda" "$ES$cesta" -H 'Content-Type: application/json' -d "$telo")
  if [[ "$kod" != 2* ]]; then
    echo "CHYBA: $metoda $cesta -> HTTP $kod: $(cat /tmp/odpoved.json)" >&2
    exit 1
  fi
  echo "OK: $metoda $cesta -> HTTP $kod"
}

echo "== Nastavuji heslo uživatele elastic"
api POST /_security/user/elastic/_password "{\"password\":\"${ELASTIC_PASSWORD}\"}"

echo "== Nastavuji heslo uživatele kibana_system"
api POST /_security/user/kibana_system/_password "{\"password\":\"${KIBANA_PASSWORD}\"}"

echo "== Vytvářím roli logstash_writer (jen indexy manga-*)"
api PUT /_security/role/logstash_writer '{
  "cluster": ["monitor", "manage_index_templates"],
  "indices": [
    {
      "names": ["manga-*"],
      "privileges": ["create_index", "create", "index", "write", "view_index_metadata"]
    }
  ]
}'

echo "== Vytvářím uživatele ${LOGSTASH_USER}"
api PUT "/_security/user/${LOGSTASH_USER}" "{\"password\":\"${LOGSTASH_PASSWORD}\",\"roles\":[\"logstash_writer\"],\"full_name\":\"Logstash writer (manga-*)\"}"

echo "== Setup dokončen"
