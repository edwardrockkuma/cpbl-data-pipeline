// Hand-rolled validation for the two environment variables the API reads.
// A schema library (zod) was considered and declined: two variables do not
// justify an extra runtime dependency.

export type Config = { port: number; databaseUrl: string };

// Cloud Run convention: the platform injects PORT, and 8080 is its default.
const DEFAULT_PORT = 8080;

export function loadConfig(env: NodeJS.ProcessEnv): Config {
  return { port: parsePort(env.PORT), databaseUrl: parseDatabaseUrl(env.DATABASE_URL) };
}

function parsePort(raw: string | undefined): number {
  if (raw === undefined) return DEFAULT_PORT;
  // Number("") is 0 and Number("8.5") is 8.5, so check the digits first.
  const port = /^\d+$/.test(raw) ? Number(raw) : NaN;
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new Error(`PORT must be an integer between 1 and 65535, got "${raw}"`);
  }
  return port;
}

function parseDatabaseUrl(raw: string | undefined): string {
  if (raw === undefined || raw === "") {
    throw new Error("DATABASE_URL is required (e.g. postgresql://user:pass@host:5432/db)");
  }
  if (!/^postgres(ql)?:\/\//.test(raw)) {
    // Do not echo the value: it may contain a password.
    throw new Error("DATABASE_URL must start with postgres:// or postgresql://");
  }
  return raw;
}
