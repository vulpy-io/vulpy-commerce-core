#!/usr/bin/env node
/** Create the baseline Payload schema non-interactively before app migrations. */
import { readdir } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { config as loadDotEnv } from "dotenv";
import { initializeEmptyPayloadSchema, type PayloadSchemaAdapter } from "./init-payload-schema-core";

const here = path.dirname(fileURLToPath(import.meta.url));

async function main() {
  loadDotEnv({ path: path.resolve(here, "../../.env"), override: true });
  const [{ default: configPromise }, { getPayload }] = await Promise.all([
    import("../../payload.config"),
    import("payload"),
  ]);
  const config = await configPromise;
  // getPayload initializes the adapter. Disable automatic dev push so schema
  // changes are made only by the guarded, empty-database path below.
  if (config.db && typeof config.db === "object" && "push" in config.db) {
    config.db.push = false;
  }
  const payload = await getPayload({ config });
  const migrationDir = path.resolve(here, "../migrations");
  const expectedMigrations = (await readdir(migrationDir))
    .filter((name) => name.endsWith(".js") || name.endsWith(".mjs"))
    .map((name) => name.replace(/\.(?:mjs|js)$/, ""));
  const result = await initializeEmptyPayloadSchema(
    payload.db as unknown as PayloadSchemaAdapter,
    expectedMigrations,
  );
  if (result.status === "initialized") {
    console.log(
      `[payload-schema] initialized ${result.tables.length} tables using ${result.statementCount} statements`,
    );
  } else {
    console.log(`[payload-schema] already initialized (${result.tableCount} tables)`);
  }
  // Payload may retain background handles after db push; this one-shot bootstrap
  // process exits only after all awaited database writes/verification completed.
  process.exit(0);
}

main().catch((error) => {
  console.error(`[payload-schema] ${error instanceof Error ? error.message : String(error)}`);
  process.exit(1);
});
