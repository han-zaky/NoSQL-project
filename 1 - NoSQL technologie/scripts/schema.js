const kolekce = {
  sklady: {
    bsonType: "object",
    required: [
      "nazev",
      "mesto",
      "kraj",
      "typ",
      "kapacita_palet",
      "chlazeny",
      "rok_zalozeni",
      "poloha",
    ],
    properties: {
      nazev: { bsonType: "string" },
      mesto: { bsonType: "string" },
      kraj: { bsonType: "string" },
      typ: { enum: ["centrální", "regionální", "cross-dock"] },
      kapacita_palet: { bsonType: "int", minimum: 1, maximum: 100000 },
      chlazeny: { bsonType: "bool" },
      rok_zalozeni: { bsonType: "int", minimum: 1900, maximum: 2030 },
      poloha: {
        bsonType: "object",
        required: ["type", "coordinates"],
        properties: {
          type: { enum: ["Point"] },
          coordinates: {
            bsonType: "array",
            minItems: 2,
            maxItems: 2,
            items: { bsonType: "number" },
          },
        },
      },
    },
  },

  produkty: {
    bsonType: "object",
    required: [
      "nazev",
      "pivovar",
      "styl",
      "abv",
      "baleni",
      "objem_l",
      "kusu_v_baleni",
      "na_palete",
      "trvanlivost_dni",
      "cena_nakup_kc",
      "min_zasoba",
      "aktivni",
    ],
    properties: {
      nazev: { bsonType: "string" },
      pivovar: { bsonType: "string" },
      styl: { bsonType: "string" },
      stupnovitost: { bsonType: "int", minimum: 0, maximum: 30 },
      abv: { bsonType: "number", minimum: 0, maximum: 100 },
      baleni: { enum: ["KEG30", "KEG50", "BED20", "TRAY24"] },
      objem_l: { bsonType: "number", minimum: 0 },
      kusu_v_baleni: { bsonType: "int", minimum: 1 },
      na_palete: { bsonType: "int", minimum: 1 },
      vaha_kg: { bsonType: "number", minimum: 0 },
      trvanlivost_dni: { bsonType: "int", minimum: 1, maximum: 1000 },
      cena_nakup_kc: { bsonType: "int", minimum: 1 },
      min_zasoba: { bsonType: "int", minimum: 0 },
      aktivni: { bsonType: "bool" },
    },
  },

  pohyby_zasob: {
    bsonType: "object",
    required: ["sklad_id", "sku", "typ", "mnozstvi", "cas"],
    properties: {
      sklad_id: { bsonType: "string", pattern: "^S[0-9]{2}$" },
      sku: { bsonType: "string", pattern: "^PIV-[0-9]{4}$" },
      typ: {
        enum: [
          "PRIJEM",
          "VYDEJ",
          "PRESUN_ODCHOZI",
          "PRESUN_PRIJATY",
          "KOREKCE",
        ],
      },
      mnozstvi: { bsonType: "int", minimum: -1000, maximum: 1000 },
      cas: { bsonType: "date" },
      doklad: { bsonType: "string" },
      sarze: { bsonType: "string" },
      datum_expirace: { bsonType: "date" },
      odberatel_typ: {
        enum: [
          "hospoda",
          "maloobchod",
          "restaurace",
          "velkoobchod",
          "festival",
        ],
      },
      protistrana_sklad_id: { bsonType: "string", pattern: "^S[0-9]{2}$" },
      duvod: {
        enum: [
          "prošlá trvanlivost",
          "rozbité zboží",
          "inventurní rozdíl",
          "inventurní přebytek",
        ],
      },
    },
  },
};

// Idempotentní: existující kolekci (i sharded) jen aktualizujeme přes collMod, data se nemažou.
const existujici = db.getCollectionNames();
for (const [jmeno, schema] of Object.entries(kolekce)) {
  const validator = { $jsonSchema: schema };
  if (existujici.includes(jmeno)) {
    db.runCommand({ collMod: jmeno, validator, validationLevel: "strict", validationAction: "error" });
    print("Aktualizována validace kolekce " + jmeno);
  } else {
    db.createCollection(jmeno, { validator, validationLevel: "strict", validationAction: "error" });
    print("Vytvořena kolekce " + jmeno + " s validací");
  }
}

// Aplikační uživatelé s omezenými právy nad databází pivo (autorizace / RBAC, idempotentní).
const uzivatele = [
  { user: process.env.MONGO_READER_USER, pwd: process.env.MONGO_READER_PASS, roles: [{ role: "read", db: "pivo" }] },
  { user: process.env.MONGO_WRITER_USER, pwd: process.env.MONGO_WRITER_PASS, roles: [{ role: "readWrite", db: "pivo" }] },
];
for (const u of uzivatele) {
  if (!u.user || !u.pwd) continue;
  if (db.getUser(u.user)) {
    db.updateUser(u.user, { pwd: u.pwd, roles: u.roles });
    print("Aktualizován uživatel " + u.user + " (role " + u.roles[0].role + " na pivo)");
  } else {
    db.createUser({ user: u.user, pwd: u.pwd, roles: u.roles });
    print("Vytvořen uživatel " + u.user + " (role " + u.roles[0].role + " na pivo)");
  }
}
