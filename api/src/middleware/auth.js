function requireApiToken(req, res, next) {
  const expectedToken = process.env.API_TOKEN;
  if (!expectedToken) {
    return next();
  }

  const authHeader = req.headers.authorization || "";
  const bearerToken = authHeader.startsWith("Bearer ")
    ? authHeader.slice(7).trim()
    : "";
  const apiKeyHeader = req.headers["x-api-key"] || "";
  const provided = bearerToken || String(apiKeyHeader).trim();

  if (provided !== expectedToken) {
    return res.status(401).json({ error: "Unauthorized: invalid or missing API token" });
  }

  return next();
}

module.exports = {
  requireApiToken,
};
