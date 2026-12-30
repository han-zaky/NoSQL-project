#!/bin/bash
# Inicializace replikační sady + vytvoření root uživatele (idempotentní).
# Použití: replica.sh <název_rs> <configsvr|shardsvr> <host1> <host2> <host3>
#
# Kontejner běží se sdílenou sítí prvního uzlu (network_mode: service:<host1>), takže "localhost" je
# přímo ten uzel a platí tzv. localhost exception: dokud neexistuje žádný uživatel, lze se z localhostu
# připojit bez hesla a provést rs.initiate a createUser.
set -e

RS="$1"; ROLE="$2"; shift 2
HOSTS=("$@")

LOCAL="mongodb://localhost:27017/admin?directConnection=true"
AUTH="mongodb://${MONGO_ROOT_USER}:${MONGO_ROOT_PASS}@localhost:27017/admin?authSource=admin&directConnection=true"

# už hotovo? Přihlášení správcem funguje jen tehdy, když sada i uživatel už existují. Po restartu kontejnerů ještě
# nemusí být zvolený primary, proto se jen počká na jeho zvolení (bez čekání by init selhal).
if mongosh "$AUTH" --quiet --eval 'db.runCommand({ connectionStatus: 1 }).authInfo.authenticatedUsers.length > 0 ? quit(0) : quit(1)' > /dev/null 2>&1; then
  until mongosh "$AUTH" --quiet --eval 'quit(db.hello().isWritablePrimary ? 0 : 1)' > /dev/null 2>&1; do
    echo "[$RS] Už inicializováno, čekám na zvolení primary..."
    sleep 2
  done
  echo "[$RS] Už inicializováno."
  exit 0
fi

CFG_FIELD=""
[ "$ROLE" = "configsvr" ] && CFG_FIELD="configsvr: true,"

MEMBERS=""
i=0
for h in "${HOSTS[@]}"; do
  # první uzel má vyšší prioritu: po výpadku a návratu se znovu stane PRIMARY (předvídatelné chování)
  PRIO=1; [ "$i" = "0" ] && PRIO=2
  MEMBERS+="{ _id: $i, host: '$h:27017', priority: $PRIO },"
  i=$((i + 1))
done

mongosh "$LOCAL" --quiet --eval "
try {
  rs.initiate({ _id: '$RS', $CFG_FIELD members: [ $MEMBERS ] });
  print('[$RS] Replikační sada vytvořena');
} catch (e) {
  print('[$RS] rs.initiate přeskočeno: ' + e.message);
}
"

until mongosh "$LOCAL" --quiet --eval 'quit(db.hello().isWritablePrimary ? 0 : 1)' > /dev/null 2>&1; do
  echo "[$RS] Čekám na zvolení primary..."
  sleep 2
done

mongosh "$LOCAL" --quiet --eval "
db.getSiblingDB('admin').createUser({
  user: process.env.MONGO_ROOT_USER,
  pwd: process.env.MONGO_ROOT_PASS,
  roles: [{ role: 'root', db: 'admin' }]
});
print('[$RS] Root uživatel vytvořen');
"

echo "[$RS] Replikační sada je připravená."
