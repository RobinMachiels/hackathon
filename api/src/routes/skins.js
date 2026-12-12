const fs = require("node:fs");
const path = require("node:path");
const express = require("express");
const multer = require("multer");
const { pool } = require("../db");
const { requireApiToken } = require("../middleware/auth");

const router = express.Router();
const projectRoot = path.resolve(__dirname, "..", "..", "..");

const ALLOWED_EXTENSIONS = new Set([
  ".dds",
  ".ini",
  ".jpg",
  ".jpeg",
  ".json",
  ".png",
  ".txt",
]);

const MIME_BY_EXT = {
  ".dds": "image/vnd.ms-dds",
  ".ini": "text/plain; charset=utf-8",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".json": "application/json",
  ".png": "image/png",
  ".txt": "text/plain; charset=utf-8",
};

const MAX_FILE_SIZE_BYTES = 20 * 1024 * 1024; // 20 MB per file
const MAX_FILES_PER_REQUEST = 20;

function sanitizeFilename(originalName) {
  const base = path.basename(String(originalName || "")).trim();
  if (!base || base === "." || base === "..") {
    return null;
  }
  const cleaned = base.replace(/[^a-zA-Z0-9._ -]/g, "_");
  return cleaned;
}

function getMimeType(filename, fallback) {
  const ext = path.extname(filename).toLowerCase();
  return MIME_BY_EXT[ext] || fallback || "application/octet-stream";
}

function toPosixRelative(targetPath) {
  return path.relative(projectRoot, targetPath).split(path.sep).join("/");
}

function isInsideRoot(targetPath, rootDir) {
  const relative = path.relative(rootDir, targetPath);
  return relative !== "" && !relative.startsWith("..") && !path.isAbsolute(relative);
}

function resolveSkinDirectory(skin) {
  const modelRel = skin.model_path || path.posix.join(skin.car_slug, skin.car_slug);
  const safeFolder = path.basename(skin.folder_name);
  const skinDir = path.resolve(projectRoot, modelRel, "skins", safeFolder);
  if (!isInsideRoot(skinDir, projectRoot)) {
    throw new Error("Resolved skin directory is outside project root");
  }
  return skinDir;
}

const storage = multer.diskStorage({
  destination(req, file, cb) {
    try {
      fs.mkdirSync(req.targetSkinDir, { recursive: true });
      cb(null, req.targetSkinDir);
    } catch (err) {
      cb(err);
    }
  },
  filename(req, file, cb) {
    const safeName = sanitizeFilename(file.originalname);
    if (!safeName) {
      const err = new Error("Invalid filename");
      err.status = 400;
      return cb(err);
    }
    return cb(null, safeName);
  },
});

const upload = multer({
  storage,
  limits: {
    fileSize: MAX_FILE_SIZE_BYTES,
    files: MAX_FILES_PER_REQUEST,
  },
  fileFilter(req, file, cb) {
    const ext = path.extname(file.originalname || "").toLowerCase();
    if (!ALLOWED_EXTENSIONS.has(ext)) {
      const err = new Error(
        `File type "${ext || "unknown"}" is not allowed. Allowed: ${Array.from(ALLOWED_EXTENSIONS).join(", ")}`
      );
      err.status = 400;
      return cb(err);
    }
    return cb(null, true);
  },
});

async function loadSkinWithCar(id) {
  const [rows] = await pool.execute(
    `SELECT s.*, c.slug AS car_slug, c.name AS car_name, c.model_path AS model_path
     FROM skins s
     INNER JOIN cars c ON c.id = s.car_id
     WHERE s.id = ?
     LIMIT 1`,
    [id]
  );
  return rows[0] || null;
}

async function attachSkinTarget(req, res, next) {
  try {
    const id = Number(req.params.id);
    if (!Number.isInteger(id) || id <= 0) {
      return res.status(400).json({ error: "Invalid skin id" });
    }

    const skin = await loadSkinWithCar(id);
    if (!skin) {
      return res.status(404).json({ error: "Skin not found" });
    }

    req.targetSkin = skin;
    req.targetSkinDir = resolveSkinDirectory(skin);
    return next();
  } catch (err) {
    return next(err);
  }
}

// GET /api/skins/:id - get a single skin with its car and files
router.get("/:id", async (req, res, next) => {
  try {
    const id = Number(req.params.id);
    if (!Number.isInteger(id) || id <= 0) {
      return res.status(400).json({ error: "Invalid skin id" });
    }

    const skin = await loadSkinWithCar(id);
    if (!skin) {
      return res.status(404).json({ error: "Skin not found" });
    }

    const [files] = await pool.execute(
      "SELECT * FROM skin_files WHERE skin_id = ? ORDER BY filename ASC",
      [id]
    );

    res.json({ ...skin, files });
  } catch (err) {
    next(err);
  }
});

// PUT /api/skins/:id - update a skin
router.put("/:id", requireApiToken, async (req, res, next) => {
  try {
    const id = Number(req.params.id);
    if (!Number.isInteger(id) || id <= 0) {
      return res.status(400).json({ error: "Invalid skin id" });
    }

    const [existingRows] = await pool.execute(
      "SELECT * FROM skins WHERE id = ? LIMIT 1",
      [id]
    );
    if (existingRows.length === 0) {
      return res.status(404).json({ error: "Skin not found" });
    }
    const existing = existingRows[0];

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
    } = req.body || {};

    await pool.execute(
      `UPDATE skins
       SET folder_name = ?, skin_name = ?, driver_name = ?, country = ?, team = ?,
           number = ?, priority = ?, skin_ini = ?, storage_path = ?, preview_url = ?, livery_url = ?
       WHERE id = ?`,
      [
        folder_name !== undefined ? String(folder_name).trim() : existing.folder_name,
        skin_name !== undefined ? skin_name : existing.skin_name,
        driver_name !== undefined ? driver_name : existing.driver_name,
        country !== undefined ? country : existing.country,
        team !== undefined ? team : existing.team,
        number !== undefined ? (number === null ? null : String(number)) : existing.number,
        priority !== undefined && Number.isFinite(Number(priority))
          ? Number(priority)
          : existing.priority,
        skin_ini !== undefined ? skin_ini : existing.skin_ini,
        storage_path !== undefined ? storage_path : existing.storage_path,
        preview_url !== undefined ? preview_url : existing.preview_url,
        livery_url !== undefined ? livery_url : existing.livery_url,
        id,
      ]
    );

    const [rows] = await pool.execute("SELECT * FROM skins WHERE id = ? LIMIT 1", [id]);
    res.json(rows[0]);
  } catch (err) {
    next(err);
  }
});

// DELETE /api/skins/:id - delete a skin and its file records
router.delete("/:id", requireApiToken, async (req, res, next) => {
  try {
    const id = Number(req.params.id);
    if (!Number.isInteger(id) || id <= 0) {
      return res.status(400).json({ error: "Invalid skin id" });
    }

    const [result] = await pool.execute("DELETE FROM skins WHERE id = ?", [id]);
    if (result.affectedRows === 0) {
      return res.status(404).json({ error: "Skin not found" });
    }

    res.status(204).send();
  } catch (err) {
    next(err);
  }
});

// POST /api/skins/:id/files - upload one or more files directly into the car's skin folder
router.post(
  "/:id/files",
  requireApiToken,
  attachSkinTarget,
  upload.array("files", MAX_FILES_PER_REQUEST),
  async (req, res, next) => {
    try {
      const uploadedFiles = req.files || [];
      if (uploadedFiles.length === 0) {
        return res.status(400).json({
          error: 'No files uploaded. Use multipart/form-data with field name "files".',
        });
      }

      const skin = req.targetSkin;
      const skinDir = req.targetSkinDir;
      const relStoragePath = toPosixRelative(skinDir);
      let nextPreviewUrl = skin.preview_url;
      let nextLiveryUrl = skin.livery_url;
      let nextSkinIni = skin.skin_ini;
      const savedSummaries = [];

      for (const file of uploadedFiles) {
        const filename = file.filename;
        const fullPath = path.join(skinDir, filename);
        const relFilePath = toPosixRelative(fullPath);
        const mimeType = getMimeType(filename, file.mimetype);

        await pool.execute(
          `INSERT INTO skin_files (skin_id, filename, file_path, mime_type, size_bytes)
           VALUES (?, ?, ?, ?, ?)
           ON DUPLICATE KEY UPDATE
             file_path = VALUES(file_path),
             mime_type = VALUES(mime_type),
             size_bytes = VALUES(size_bytes)`,
          [skin.id, filename, relFilePath, mimeType, file.size]
        );

        const lower = filename.toLowerCase();
        if (lower === "preview.jpg" || lower === "preview.jpeg") {
          nextPreviewUrl = `/assets/cars/${skin.car_slug}/skins/${skin.folder_name}/${filename}`;
        } else if (lower === "livery.png") {
          nextLiveryUrl = `/assets/cars/${skin.car_slug}/skins/${skin.folder_name}/${filename}`;
        } else if (lower === "skin.ini") {
          nextSkinIni = fs.readFileSync(fullPath, "utf8");
        }

        savedSummaries.push({
          filename,
          file_path: relFilePath,
          mime_type: mimeType,
          size_bytes: file.size,
        });
      }

      await pool.execute(
        `UPDATE skins
         SET storage_path = ?, preview_url = ?, livery_url = ?, skin_ini = ?
         WHERE id = ?`,
        [
          skin.storage_path || relStoragePath,
          nextPreviewUrl,
          nextLiveryUrl,
          nextSkinIni,
          skin.id,
        ]
      );

      const [allFiles] = await pool.execute(
        "SELECT * FROM skin_files WHERE skin_id = ? ORDER BY filename ASC",
        [skin.id]
      );

      res.status(201).json({
        skin_id: skin.id,
        uploaded: savedSummaries,
        files: allFiles,
      });
    } catch (err) {
      next(err);
    }
  }
);

// DELETE /api/skins/:id/files/:fileId - delete a skin file record and remove it from disk
router.delete("/:id/files/:fileId", requireApiToken, async (req, res, next) => {
  try {
    const skinId = Number(req.params.id);
    const fileId = Number(req.params.fileId);
    if (!Number.isInteger(skinId) || skinId <= 0 || !Number.isInteger(fileId) || fileId <= 0) {
      return res.status(400).json({ error: "Invalid skin id or file id" });
    }

    const [rows] = await pool.execute(
      `SELECT sf.*
       FROM skin_files sf
       WHERE sf.id = ? AND sf.skin_id = ?
       LIMIT 1`,
      [fileId, skinId]
    );
    if (rows.length === 0) {
      return res.status(404).json({ error: "Skin file not found" });
    }
    const fileRow = rows[0];

    await pool.execute("DELETE FROM skin_files WHERE id = ? AND skin_id = ?", [
      fileId,
      skinId,
    ]);

    const fullPath = path.resolve(projectRoot, fileRow.file_path);
    if (isInsideRoot(fullPath, projectRoot) && fs.existsSync(fullPath)) {
      fs.unlinkSync(fullPath);
    }

    const lower = fileRow.filename.toLowerCase();
    if (lower === "preview.jpg" || lower === "preview.jpeg") {
      await pool.execute("UPDATE skins SET preview_url = NULL WHERE id = ?", [skinId]);
    } else if (lower === "livery.png") {
      await pool.execute("UPDATE skins SET livery_url = NULL WHERE id = ?", [skinId]);
    } else if (lower === "skin.ini") {
      await pool.execute("UPDATE skins SET skin_ini = NULL WHERE id = ?", [skinId]);
    }

    res.status(204).send();
  } catch (err) {
    next(err);
  }
});

module.exports = router;
