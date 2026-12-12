// Graceful shutdown on SIGTERM / SIGINT: stop accepting requests, let
// in-flight ones finish, then close the pool. Returns the exit code, so a
// failed close is logged and reported as 1 instead of disappearing behind
// exit(0). The pool is closed whether or not the app closed cleanly.

export type Closable = { close(): Promise<unknown> };
export type Destroyable = { destroy(): Promise<void> };
export type ErrorLogger = { error(obj: object, msg: string): void };

export async function shutdown(app: Closable, db: Destroyable, log: ErrorLogger): Promise<number> {
  let code = 0;
  try {
    await app.close();
  } catch (err) {
    log.error({ err }, "shutdown failed");
    code = 1;
  }
  try {
    await db.destroy();
  } catch (err) {
    log.error({ err }, "closing the database pool failed");
    code = 1;
  }
  return code;
}
