// Entry point for the container: read config, build the app, listen.
import { buildApp } from "./app.js";
import { loadConfig } from "./config.js";
import { createDb } from "./db.js";

const config = loadConfig(process.env);
const db = createDb(config.databaseUrl);
const app = buildApp({ db }, { logger: true });

// Cloud Run and `docker stop` send SIGTERM: stop accepting requests, let
// in-flight ones finish, then close the pool.
for (const signal of ["SIGTERM", "SIGINT"] as const) {
  process.once(signal, () => {
    void app
      .close()
      .then(() => db.destroy())
      .finally(() => process.exit(0));
  });
}

// 0.0.0.0, not localhost: inside a container the port must be reachable
// from outside the container's own loopback interface.
await app.listen({ host: "0.0.0.0", port: config.port });
