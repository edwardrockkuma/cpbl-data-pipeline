import { describe, expect, it } from "vitest";
import { shutdown } from "../src/shutdown.js";

describe("shutdown", () => {
  it("logs a failed app close, still closes the pool, and exits 1", async () => {
    const events: string[] = [];
    const code = await shutdown(
      {
        close: async () => {
          throw new Error("close failed");
        },
      },
      { destroy: async () => void events.push("pool closed") },
      { error: (_obj, msg) => void events.push(`logged: ${msg}`) },
    );
    expect(code).toBe(1);
    expect(events).toEqual(["logged: shutdown failed", "pool closed"]);
  });

  it("logs a failed pool close and exits 1", async () => {
    const events: string[] = [];
    const code = await shutdown(
      { close: async () => void events.push("app closed") },
      {
        destroy: async () => {
          throw new Error("destroy failed");
        },
      },
      { error: (_obj, msg) => void events.push(`logged: ${msg}`) },
    );
    expect(code).toBe(1);
    expect(events).toEqual(["app closed", "logged: closing the database pool failed"]);
  });

  it("exits 0 after closing the app, then the pool", async () => {
    const events: string[] = [];
    const code = await shutdown(
      { close: async () => void events.push("app closed") },
      { destroy: async () => void events.push("pool closed") },
      { error: (_obj, msg) => void events.push(`logged: ${msg}`) },
    );
    expect(code).toBe(0);
    expect(events).toEqual(["app closed", "pool closed"]);
  });
});
