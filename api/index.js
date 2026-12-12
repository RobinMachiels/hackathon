const path = require("node:path");
const express = require("express");
const { pool } = require("./src/db");
const carsRouter = require("./src/routes/cars");
const skinsRouter = require("./src/routes/skins");

const app = express();
const port = Number(process.env.PORT || 3000);
const projectRoot = path.resolve(__dirname, "..");

app.use(express.json({ limit: "2mb" }));

// Static assets for the abarth500 car model and its skins
app.use(
  "/assets/cars/abarth500",
  express.static(path.join(projectRoot, "abarth500", "abarth500"))
);

// Health check
app.get("/api/health", async (req, res) => {
  try {
    await pool.query("SELECT 1");
    res.json({ status: "ok", database: "connected" });
  } catch (err) {
    res.status(503).json({ status: "degraded", database: "disconnected", error: err.message });
  }
});

app.use("/api/cars", carsRouter);
app.use("/api/skins", skinsRouter);

// 404 handler
app.use((req, res) => {
  res.status(404).json({ error: "Route not found" });
});

// Error handler
app.use((err, req, res, next) => {
  if (err && err.name === "MulterError") {
    return res.status(400).json({ error: "File upload error", detail: err.message });
  }
  if (err && err.status === 400) {
    return res.status(400).json({ error: err.message });
  }
  if (err && err.code === "ER_DUP_ENTRY") {
    return res.status(409).json({ error: "Duplicate entry", detail: err.message });
  }
  console.error(err);
  return res.status(500).json({ error: "Internal server error" });
});

app.listen(port, () => {
  console.log(`Race skins API listening on http://localhost:${port}`);
});
