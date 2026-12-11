import { DEFAULT_AUTH_SECRET } from "./accounts.js";
import { createBffServer } from "./app.js";
import { config } from "./config.js";

if (process.env["NODE_ENV"] === "production" && config.authSecret === DEFAULT_AUTH_SECRET) {
  throw new Error("AUTH_SECRET must be set in production");
}

createBffServer().listen(config.port, config.host, () => {
  process.stdout.write(`bff listening on ${config.host}:${config.port}\n`);
});
