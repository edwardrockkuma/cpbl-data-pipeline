import { describe, expect, it } from "vitest";
import { loadConfig } from "../src/config.js";

const DB = "postgresql://cpbl:cpbl@localhost:5432/cpbl";

describe("loadConfig", () => {
  it("loadConfig defaults port to 8080 and rejects missing DATABASE_URL", () => {
    expect(loadConfig({ DATABASE_URL: DB })).toEqual({ port: 8080, databaseUrl: DB });
    expect(() => loadConfig({})).toThrow(/DATABASE_URL/);
  });

  it("accepts an explicit PORT and rejects one that is not a valid port", () => {
    expect(loadConfig({ DATABASE_URL: DB, PORT: "3000" }).port).toBe(3000);
    for (const bad of ["0", "65536", "80a", "8.5", "-1", ""]) {
      expect(() => loadConfig({ DATABASE_URL: DB, PORT: bad }), bad).toThrow(/PORT/);
    }
  });

  it("rejects a DATABASE_URL that is not a postgres URL", () => {
    expect(() => loadConfig({ DATABASE_URL: "mysql://x@y/z" })).toThrow(/DATABASE_URL/);
    expect(loadConfig({ DATABASE_URL: "postgres://a@b/c" }).databaseUrl).toBe("postgres://a@b/c");
  });
});
