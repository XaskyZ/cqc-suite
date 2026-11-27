/* © 2026 XaskyZ · github.com/XaskyZ/cqc-suite · All rights reserved. */
import { defineConfig } from "drizzle-kit";

export default defineConfig({
  out: "./drizzle",
  schema: "./db/schema.ts",
  dialect: "sqlite",
});
