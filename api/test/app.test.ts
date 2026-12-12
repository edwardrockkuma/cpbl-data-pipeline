import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type { FastifyInstance } from "fastify";
import { buildApp } from "../src/app.js";
import { createDb } from "../src/db.js";
import pg from "pg";
import { TEST_DATABASE_URL } from "./helpers.js";

// Only the DATA_NOT_READY test queries the database (it drops the
// schemas first); the pool connects lazily.
const db = createDb(TEST_DATABASE_URL);
let app: FastifyInstance;

beforeAll(async () => {
  app = buildApp({ db });
  await app.ready();
});

afterAll(async () => {
  await app.close();
  await db.destroy();
});

describe("app", () => {
  it("GET /docs/json is valid OpenAPI with /seasons", async () => {
    const res = await app.inject({ method: "GET", url: "/docs/json" });
    expect(res.statusCode).toBe(200);
    const doc = res.json();
    expect(doc.openapi).toMatch(/^3\.\d+\.\d+$/);
    expect(doc.info).toMatchObject({ title: expect.any(String), version: expect.any(String) });
    const seasons = doc.paths["/seasons"].get;
    expect(seasons.responses["200"].content["application/json"].schema).toMatchObject({
      type: "object",
      required: ["data", "attribution"],
    });
    // The shared error schema is published once and referenced by name.
    expect(doc.components.schemas.ErrorResponse).toBeDefined();
    expect(seasons.responses["404"].content["application/json"].schema).toEqual({
      $ref: "#/components/schemas/ErrorResponse",
    });
    expect(seasons.responses["503"].content["application/json"].schema).toEqual({
      $ref: "#/components/schemas/ErrorResponse",
    });
  });

  it("GET /docs serves the interactive documentation page", async () => {
    const res = await app.inject({ method: "GET", url: "/docs" });
    expect([200, 302]).toContain(res.statusCode);
  });

  it("unknown route returns 404 error shape", async () => {
    const res = await app.inject({ method: "GET", url: "/no-such-route" });
    expect(res.statusCode).toBe(404);
    expect(res.json()).toEqual({
      error: { code: "NOT_FOUND", message: "Route GET /no-such-route not found" },
    });
  });

  it("unknown route names the path only, not the query string", async () => {
    const res = await app.inject({ method: "GET", url: "/no-such-route?token=abc" });
    expect(res.statusCode).toBe(404);
    expect(res.json()).toEqual({
      error: { code: "NOT_FOUND", message: "Route GET /no-such-route not found" },
    });
  });

  it("a database failure returns a 500 error shape without leaking details", async () => {
    // Nothing listens on port 1, so the first query fails to connect.
    const brokenDb = createDb("postgresql://cpbl:cpbl@127.0.0.1:1/cpbl");
    const brokenApp = buildApp({ db: brokenDb });
    try {
      const res = await brokenApp.inject({ method: "GET", url: "/seasons" });
      expect(res.statusCode).toBe(500);
      expect(res.json()).toEqual({
        error: { code: "INTERNAL_ERROR", message: "Internal server error" },
      });
    } finally {
      await brokenApp.close();
      await brokenDb.destroy();
    }
  });

  it("before the pipeline has created the schema, a route returns 503 DATA_NOT_READY", async () => {
    // A fresh database: the API does not run migrations, the Airflow DAG
    // does (diff_against_ingested). Later test files rebuild the schema.
    const pool = new pg.Pool({ connectionString: TEST_DATABASE_URL, max: 1 });
    try {
      await pool.query("DROP SCHEMA IF EXISTS stats, core, raw CASCADE");
    } finally {
      await pool.end();
    }
    for (const url of ["/seasons", "/data-quality", "/leaderboards/batting?season=2026"]) {
      const res = await app.inject({ method: "GET", url });
      expect(res.statusCode, url).toBe(503);
      expect(res.json().error.code, url).toBe("DATA_NOT_READY");
      expect(res.json().error.message, url).toMatch(/not been loaded/);
    }
  });

  it("an unknown query parameter returns a 400 error shape", async () => {
    const res = await app.inject({ method: "GET", url: "/seasons?bogus=1" });
    expect(res.statusCode).toBe(400);
    expect(res.json()).toMatchObject({ error: { code: "BAD_REQUEST" } });
  });
});

describe("error codes", () => {
  it("client errors get a code from their status, never Fastify's FST_ERR_*", async () => {
    // The API has no POST routes, so this test adds one to reach Fastify's
    // own body-parsing errors.
    const probeApp = buildApp({ db });
    probeApp.post("/probe", async () => ({}));
    probeApp.get("/conflict", async () => {
      throw Object.assign(new Error("conflict"), { statusCode: 409, code: "FST_ERR_SOMETHING" });
    });
    try {
      const post = (contentType: string, payload: string) =>
        probeApp.inject({ method: "POST", url: "/probe", headers: { "content-type": contentType }, payload });
      const cases = [
        { res: await post("application/json", "{bad"), status: 400, code: "BAD_REQUEST" },
        { res: await post("text/xml", "<a/>"), status: 415, code: "UNSUPPORTED_MEDIA_TYPE" },
        { res: await probeApp.inject({ method: "GET", url: "/conflict" }), status: 409, code: "CLIENT_ERROR" },
      ];
      for (const { res, ...c } of cases) {
        expect(res.statusCode, c.code).toBe(c.status);
        expect(res.json().error.code, c.code).toBe(c.code);
      }
    } finally {
      await probeApp.close();
    }
  });
});
