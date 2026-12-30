import { sql } from "@payloadcms/db-postgres";

const EXPECTED_BASE_TABLES = [
  "payload_migrations",
  "payload_locked_documents_rels",
  "users",
  "media",
  "pages",
  "site_settings",
];

export type PayloadSchemaAdapter = {
  drizzle: {
    execute: (query: unknown) => Promise<{ rows: Array<{ tablename?: string; name?: string; batch?: number }> }>;
    insert: (table: unknown) => { values: (value: { name: string; batch: number }) => Promise<unknown> };
  };
  schema: Record<string, unknown>;
  schemaName?: string;
  tablesFilter?: string[];
  extensions?: { postgis?: boolean };
  tables: { payload_migrations: unknown };
  requireDrizzleKit: () => {
    pushSchema: (
      schema: Record<string, unknown>,
      drizzle: PayloadSchemaAdapter["drizzle"],
      schemaFilters?: string[],
      tablesFilter?: string[],
      extensionsFilters?: string[],
    ) => Promise<{
      hasDataLoss: boolean;
      warnings: string[];
      statementsToExecute: string[];
      apply: () => Promise<void>;
    }>;
  };
};

export type PayloadSchemaInitResult =
  | { status: "already-initialized"; tableCount: number }
  | { status: "initialized"; tables: string[]; statementCount: number };

/**
 * Initialize a fresh Payload DB without Drizzle's interactive table-rename prompt.
 * Only empty databases are eligible: existing schemas are never reconciled here.
 */
export async function initializeEmptyPayloadSchema(
  adapter: PayloadSchemaAdapter,
  expectedMigrationNames: string[],
): Promise<PayloadSchemaInitResult> {
  const introspection = await adapter.drizzle.execute(sql`
    SELECT tablename
    FROM pg_tables
    WHERE schemaname = 'public'
    ORDER BY tablename
  `);
  const existingTables = introspection.rows
    .map((row) => row.tablename)
    .filter((name): name is string => Boolean(name));

  if (existingTables.length > 0) {
    const isComplete = EXPECTED_BASE_TABLES.every((name) => existingTables.includes(name));
    if (isComplete) {
      const migrationRows = await adapter.drizzle.execute(sql`
        SELECT name, batch
        FROM payload_migrations
        ORDER BY id
      `);
      const migrations = migrationRows.rows;
      const hasDevPushMarker = migrations.some((row) => row.name === "dev" && Number(row.batch) === -1);
      const appliedNames = new Set(
        migrations.filter((row) => Number(row.batch) !== -1).map((row) => row.name).filter(Boolean),
      );
      const migrationsComplete =
        expectedMigrationNames.length > 0 && expectedMigrationNames.every((name) => appliedNames.has(name));
      if (hasDevPushMarker || migrationsComplete) {
        return { status: "already-initialized", tableCount: existingTables.length };
      }
    }
    throw new Error(
      `Refusing non-interactive Payload schema initialization: database is not empty ` +
        `or has incomplete migrations. Found tables: ${existingTables.join(", ")}`,
    );
  }

  const { pushSchema } = adapter.requireDrizzleKit();
  const plan = await pushSchema(
    adapter.schema,
    adapter.drizzle,
    adapter.schemaName ? [adapter.schemaName] : undefined,
    adapter.tablesFilter,
    adapter.extensions?.postgis ? ["postgis"] : undefined,
  );

  if (plan.hasDataLoss || plan.warnings.length > 0) {
    throw new Error(
      `Refusing non-interactive Payload schema initialization with warnings: ${plan.warnings.join("; ") || "data-loss warning"}`,
    );
  }

  await plan.apply();

  const afterPush = await adapter.drizzle.execute(sql`
    SELECT tablename
    FROM pg_tables
    WHERE schemaname = 'public'
    ORDER BY tablename
  `);
  const createdTables = afterPush.rows.map((row) => row.tablename);
  const missing = EXPECTED_BASE_TABLES.filter((name) => !createdTables.includes(name));
  if (missing.length > 0) {
    throw new Error(`Payload schema push completed without required tables: ${missing.join(", ")}`);
  }

  // Mirrors Payload's successful development schema-push marker. The standard
  // run-payload-migrate helper clears batch=-1 before applying checked-in SQL migrations.
  await adapter.drizzle.insert(adapter.tables.payload_migrations).values({ name: "dev", batch: -1 });

  return {
    status: "initialized",
    tables: createdTables.filter((name): name is string => Boolean(name)),
    statementCount: plan.statementsToExecute.length,
  };
}
