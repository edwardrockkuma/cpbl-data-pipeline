import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    include: ["test/**/*.test.ts"],
    // All test files share one database (cpbl_test) and each file rebuilds
    // the schema from scratch, so files must not run at the same time.
    fileParallelism: false,
  },
});
