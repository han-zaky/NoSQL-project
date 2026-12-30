#!/bin/bash
# Jednorázová služba dashboard-import (idempotentní): naimportuje do Kibany data views, vizualizace a dashboard
# ze souboru results/dashboard.ndjson. Parametr overwrite=true zajistí, že opakované spuštění objekty jen přepíše
# (stejná ID), takže nevznikají duplicity.
set -euo pipefail

KIBANA="http://kibana:5601"
SOUBOR="/results/dashboard.ndjson"

kod=$(curl -s -o /tmp/odpoved.json -w '%{http_code}' --retry 15 --retry-delay 2 --retry-all-errors \
      -u "elastic:${ELASTIC_PASSWORD}" -H 'kbn-xsrf: true' \
      -X POST "${KIBANA}/api/saved_objects/_import?overwrite=true" --form "file=@${SOUBOR}")
if [[ "$kod" != 2* ]] || ! grep -q '"success":true' /tmp/odpoved.json; then
  echo "CHYBA: import dashboardu selhal (HTTP $kod): $(cat /tmp/odpoved.json)" >&2
  exit 1
fi
echo "OK: dashboard naimportován (HTTP $kod): $(grep -o '"successCount":[0-9]*' /tmp/odpoved.json)"
