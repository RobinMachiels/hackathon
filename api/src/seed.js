const fs = require("node:fs");
const path = require("node:path");
const mysql = require("mysql2/promise");
const { dbConfig } = require("./db");

const MIME_TYPES = {
  ".dds": "image/vnd.ms-dds",
  ".ini": "text/plain; charset=utf-8",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".json": "application/json",
  ".png": "image/png",
  ".txt": "text/plain; charset=utf-8",
};

function sanitizeJsonText(raw) {
  let result = "";
  let inString = false;
  let escaped = false;

  for (let i = 0; i < raw.length; i += 1) {
    const ch = raw[i];
    if (inString) {
      if (escaped) {
        result += ch;
        escaped = false;
      } else if (ch === "\\") {
        result += ch;
        escaped = true;
      } else if (ch === '"') {
        result += ch;
        inString = false;
      } else if (ch === "\n") {
        result += "\\n";
      } else if (ch === "\r") {
        result += "\\r";
      } else if (ch === "\t") {
        result += "\\t";
      } else {
        result += ch;
      }
    } else {
      if (ch === '"') {
        inString = true;
      }
      result += ch;
    }
  }

  return result;
}

function readJsonFile(filePath) {
  if (!fs.existsSync(filePath)) {
    return null;
  }
  const raw = fs.readFileSync(filePath, "utf8");
  return JSON.parse(sanitizeJsonText(raw));
}

function getMimeType(filename) {
  const ext = path.extname(filename).toLowerCase();
  return MIME_TYPES[ext] || "application/octet-stream";
}

function toPosixRelative(rootDir, targetPath) {
  return path.relative(rootDir, targetPath).split(path.sep).join("/");
}

async function seed() {
  const projectRoot = path.resolve(__dirname, "..", "..");
  const carRoot = path.join(projectRoot, "abarth500", "abarth500");
  const schemaPath = path.resolve(__dirname, "..", "sql", "schema.sql");

  if (!fs.existsSync(carRoot)) {
    throw new Error(`Car directory not found: ${carRoot}`);
  }

  const connection = await mysql.createConnection({
    host: dbConfig.host,
    port: dbConfig.port,
    user: dbConfig.user,
    password: dbConfig.password,
    multipleStatements: true,
  });

  try {
    await connection.query(
      `CREATE DATABASE IF NOT EXISTS \`${dbConfig.database}\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci`
    );
    await connection.query(`USE \`${dbConfig.database}\``);

    const schemaSql = fs.readFileSync(schemaPath, "utf8");
    await connection.query(schemaSql);

    const uiCar = readJsonFile(path.join(carRoot, "ui", "ui_car.json")) || {};
    const slug = "abarth500";
    const carName = uiCar.name || "Abarth 500";
    const brand = uiCar.brand || null;
    const carClass = uiCar.class || null;
    const description = uiCar.description || null;
    const modelPath = toPosixRelative(projectRoot, carRoot);
    const specsJson = uiCar.specs ? JSON.stringify(uiCar.specs) : null;

    await connection.execute(
      `INSERT INTO cars (slug, name, brand, car_class, description, model_path, specs_json)
       VALUES (?, ?, ?, ?, ?, ?, ?)
       ON DUPLICATE KEY UPDATE
         name = VALUES(name),
         brand = VALUES(brand),
         car_class = VALUES(car_class),
         description = VALUES(description),
         model_path = VALUES(model_path),
         specs_json = VALUES(specs_json)`,
      [slug, carName, brand, carClass, description, modelPath, specsJson]
    );

    const [carRows] = await connection.execute(
      "SELECT id FROM cars WHERE slug = ? LIMIT 1",
      [slug]
    );
    const carId = carRows[0].id;

    const skinsDir = path.join(carRoot, "skins");
    let importedSkins = 0;
    let importedFiles = 0;

    if (fs.existsSync(skinsDir)) {
      const entries = fs.readdirSync(skinsDir, { withFileTypes: true });
      for (const entry of entries) {
        if (!entry.isDirectory()) {
          continue;
        }

        const folderName = entry.name;
        const skinPath = path.join(skinsDir, folderName);
        const uiSkin = readJsonFile(path.join(skinPath, "ui_skin.json")) || {};
        const skinIniPath = path.join(skinPath, "skin.ini");
        const skinIni = fs.existsSync(skinIniPath)
          ? fs.readFileSync(skinIniPath, "utf8")
          : null;

        const storagePath = toPosixRelative(projectRoot, skinPath);
        const previewExists = fs.existsSync(path.join(skinPath, "preview.jpg"));
        const liveryExists = fs.existsSync(path.join(skinPath, "livery.png"));

        const previewUrl = previewExists
          ? `/assets/cars/${slug}/skins/${folderName}/preview.jpg`
          : null;
        const liveryUrl = liveryExists
          ? `/assets/cars/${slug}/skins/${folderName}/livery.png`
          : null;

        await connection.execute(
          `INSERT INTO skins (
             car_id, folder_name, skin_name, driver_name, country, team,
             number, priority, skin_ini, storage_path, preview_url, livery_url
           )
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
           ON DUPLICATE KEY UPDATE
             skin_name = VALUES(skin_name),
             driver_name = VALUES(driver_name),
             country = VALUES(country),
             team = VALUES(team),
             number = VALUES(number),
             priority = VALUES(priority),
             skin_ini = VALUES(skin_ini),
             storage_path = VALUES(storage_path),
             preview_url = VALUES(preview_url),
             livery_url = VALUES(livery_url)`,
          [
            carId,
            folderName,
            uiSkin.skinname || folderName,
            uiSkin.drivername || null,
            uiSkin.country || null,
            uiSkin.team || null,
            uiSkin.number !== undefined ? String(uiSkin.number) : null,
            Number.isFinite(Number(uiSkin.priority)) ? Number(uiSkin.priority) : 0,
            skinIni,
            storagePath,
            previewUrl,
            liveryUrl,
          ]
        );

        const [skinRows] = await connection.execute(
          "SELECT id FROM skins WHERE car_id = ? AND folder_name = ? LIMIT 1",
          [carId, folderName]
        );
        const skinId = skinRows[0].id;
        importedSkins += 1;

        const skinFiles = fs.readdirSync(skinPath, { withFileTypes: true });
        for (const fileEntry of skinFiles) {
          if (!fileEntry.isFile()) {
            continue;
          }
          const fullFilePath = path.join(skinPath, fileEntry.name);
          const stats = fs.statSync(fullFilePath);
          const relFilePath = toPosixRelative(projectRoot, fullFilePath);

          await connection.execute(
            `INSERT INTO skin_files (skin_id, filename, file_path, mime_type, size_bytes)
             VALUES (?, ?, ?, ?, ?)
             ON DUPLICATE KEY UPDATE
               file_path = VALUES(file_path),
               mime_type = VALUES(mime_type),
               size_bytes = VALUES(size_bytes)`,
            [skinId, fileEntry.name, relFilePath, getMimeType(fileEntry.name), stats.size]
          );
          importedFiles += 1;
        }
      }
    }

    console.log(
      `Seed completed: car="${slug}" (id=${carId}), skins=${importedSkins}, files=${importedFiles}`
    );
  } finally {
    await connection.end();
  }
}

seed().catch((err) => {
  console.error("Seed failed:", err.message);
  process.exitCode = 1;
});
