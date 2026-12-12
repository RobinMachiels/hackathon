const express = require("express");
const { pool } = require("../db");
const { requireApiToken } = require("../middleware/auth");

const router = express.Router();

function isNumericId(value) {
  return /^\d+$/.test(value);
}

async function findCarByKey(carKey) {
  if (isNumericId(carKey)) {
    const [rows] = await pool.execute("SELECT * FROM cars WHERE id = ? LIMIT 1", [
      Number(carKey),
    ]);
    return rows[0] || null;
  }

  const [rows] = await pool.execute("SELECT * FROM cars WHERE slug = ? LIMIT 1", [
    carKey,
  ]);
  return rows[0] || null;
}

function normalizeSpecs(specs) {
  if (specs === undefined || specs === null) {
    return null;
  }
  if (typeof specs === "string") {
    return specs;
  }
  return JSON.stringify(specs);
}

// GET /api/cars - list all cars with skin counts
router.get("/", async (req, res, next) => {
  try {
    const [rows] = await pool.query(
      `SELECT c.*, COUNT(s.id) AS skin_count
       FROM cars c
       LEFT JOIN skins s ON s.car_id = c.id
       GROUP BY c.id
       ORDER BY c.name ASC`
    );
    res.json(rows);
  } catch (err) {
    next(err);
  }
});

// GET /api/cars/:carKey - get one car (by id or slug) with its skins
router.get("/:carKey", async (req, res, next) => {
  try {
    const car = await findCarByKey(req.params.carKey);
    if (!car) {
      return res.status(404).json({ error: "Car not found" });
    }

    const [skins] = await pool.execute(
      `SELECT s.*, COUNT(sf.id) AS file_count
       FROM skins s
       LEFT JOIN skin_files sf ON sf.skin_id = s.id
       WHERE s.car_id = ?
       GROUP BY s.id
       ORDER BY s.priority DESC, s.skin_name ASC`,
      [car.id]
    );

    res.json({ ...car, skins });
  } catch (err) {
    next(err);
  }
});

// POST /api/cars - create a car
router.post("/", requireApiToken, async (req, res, next) => {
  try {
    const { slug, name, brand, car_class, description, model_path, specs_json } =
      req.body || {};

    if (!slug || !name) {
      return res.status(400).json({ error: "slug and name are required" });
    }

    const [result] = await pool.execute(
      `INSERT INTO cars (slug, name, brand, car_class, description, model_path, specs_json)
       VALUES (?, ?, ?, ?, ?, ?, ?)`,
      [
        String(slug).trim(),
        String(name).trim(),
        brand || null,
        car_class || null,
        description || null,
        model_path || null,
        normalizeSpecs(specs_json),
      ]
    );

    const [rows] = await pool.execute("SELECT * FROM cars WHERE id = ? LIMIT 1", [
      result.insertId,
    ]);
    res.status(201).json(rows[0]);
  } catch (err) {
    next(err);
  }
});

// PUT /api/cars/:carKey - update a car
router.put("/:carKey", requireApiToken, async (req, res, next) => {
  try {
    const car = await findCarByKey(req.params.carKey);
    if (!car) {
      return res.status(404).json({ error: "Car not found" });
    }

    const { slug, name, brand, car_class, description, model_path, specs_json } =
      req.body || {};

    await pool.execute(
      `UPDATE cars
       SET slug = ?, name = ?, brand = ?, car_class = ?, description = ?, model_path = ?, specs_json = ?
       WHERE id = ?`,
      [
        slug !== undefined ? String(slug).trim() : car.slug,
        name !== undefined ? String(name).trim() : car.name,
        brand !== undefined ? brand : car.brand,
        car_class !== undefined ? car_class : car.car_class,
        description !== undefined ? description : car.description,
        model_path !== undefined ? model_path : car.model_path,
        specs_json !== undefined ? normalizeSpecs(specs_json) : normalizeSpecs(car.specs_json),
        car.id,
      ]
    );

    const [rows] = await pool.execute("SELECT * FROM cars WHERE id = ? LIMIT 1", [car.id]);
    res.json(rows[0]);
  } catch (err) {
    next(err);
  }
});

// DELETE /api/cars/:carKey - delete a car and its skins
router.delete("/:carKey", requireApiToken, async (req, res, next) => {
  try {
    const car = await findCarByKey(req.params.carKey);
    if (!car) {
      return res.status(404).json({ error: "Car not found" });
    }

    await pool.execute("DELETE FROM cars WHERE id = ?", [car.id]);
    res.status(204).send();
  } catch (err) {
    next(err);
  }
});

// GET /api/cars/:carKey/skins - list skins for a car
router.get("/:carKey/skins", async (req, res, next) => {
  try {
    const car = await findCarByKey(req.params.carKey);
    if (!car) {
      return res.status(404).json({ error: "Car not found" });
    }

    const [skins] = await pool.execute(
      `SELECT s.*, COUNT(sf.id) AS file_count
       FROM skins s
       LEFT JOIN skin_files sf ON sf.skin_id = s.id
       WHERE s.car_id = ?
       GROUP BY s.id
       ORDER BY s.priority DESC, s.skin_name ASC`,
      [car.id]
    );
    res.json(skins);
  } catch (err) {
    next(err);
  }
});

// POST /api/cars/:carKey/skins - create a skin for a car
router.post("/:carKey/skins", requireApiToken, async (req, res, next) => {
  try {
    const car = await findCarByKey(req.params.carKey);
    if (!car) {
      return res.status(404).json({ error: "Car not found" });
    }

    const {
      folder_name,
      skin_name,
      driver_name,
      country,
      team,
      number,
      priority,
      skin_ini,
      storage_path,
      preview_url,
      livery_url,
      files,
    } = req.body || {};

    if (!folder_name) {
      return res.status(400).json({ error: "folder_name is required" });
    }

    const [result] = await pool.execute(
      `INSERT INTO skins (
         car_id, folder_name, skin_name, driver_name, country, team,
         number, priority, skin_ini, storage_path, preview_url, livery_url
       )
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)`,
      [
        car.id,
        String(folder_name).trim(),
        skin_name || String(folder_name).trim(),
        driver_name || null,
        country || null,
        team || null,
        number !== undefined && number !== null ? String(number) : null,
        Number.isFinite(Number(priority)) ? Number(priority) : 0,
        skin_ini || null,
        storage_path || null,
        preview_url || null,
        livery_url || null,
      ]
    );

    const skinId = result.insertId;

    if (Array.isArray(files) && files.length > 0) {
      for (const file of files) {
        if (!file || !file.filename || !file.file_path) {
          continue;
        }
        await pool.execute(
          `INSERT INTO skin_files (skin_id, filename, file_path, mime_type, size_bytes)
           VALUES (?, ?, ?, ?, ?)`,
          [
            skinId,
            String(file.filename),
            String(file.file_path),
            file.mime_type || null,
            Number.isFinite(Number(file.size_bytes)) ? Number(file.size_bytes) : 0,
          ]
        );
      }
    }

    const [skinRows] = await pool.execute("SELECT * FROM skins WHERE id = ? LIMIT 1", [
      skinId,
    ]);
    const [fileRows] = await pool.execute("SELECT * FROM skin_files WHERE skin_id = ?", [
      skinId,
    ]);
    res.status(201).json({ ...skinRows[0], files: fileRows });
  } catch (err) {
    next(err);
  }
});

module.exports = router;
