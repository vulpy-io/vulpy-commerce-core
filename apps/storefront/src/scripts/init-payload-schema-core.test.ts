import { describe, expect, it, vi } from "vitest";
import { initializeEmptyPayloadSchema, type PayloadSchemaAdapter } from "./init-payload-schema-core";

type PushPlan = {
  hasDataLoss: boolean;
  warnings: string[];
  statementsToExecute: string[];
  apply: ReturnType<typeof vi.fn>;
};
type Snapshot = Array<{ tablename?: string; name?: string; batch?: number }>;

function fakeAdapter(
  snapshots: Snapshot[],
  plan: PushPlan = { hasDataLoss: false, warnings: [], statementsToExecute: ["create table"], apply: vi.fn() },
) {
  let index = 0;
  const execute = vi.fn(async () => ({ rows: snapshots[index++] ?? [] }));
  const values = vi.fn(async () => undefined);
  const insert = vi.fn(() => ({ values }));
  const pushSchema = vi.fn(async () => plan);
  const adapter = {
    drizzle: { execute, insert },
    schema: {},
    tables: { payload_migrations: {} },
    requireDrizzleKit: () => ({ pushSchema }),
  } as unknown as PayloadSchemaAdapter;
  return { adapter, execute, insert, values, pushSchema, apply: plan.apply };
}

const requiredTables = [
  "payload_migrations", "payload_locked_documents_rels", "users", "media", "pages", "site_settings",
];
const expectedMigrations = ["initial", "contact-schema"];
const rows = (names: string[]) => names.map((tablename) => ({ tablename }));

describe("initializeEmptyPayloadSchema", () => {
  it("applies schema and writes the dev-push marker only for an empty DB", async () => {
    const f = fakeAdapter([[], rows(requiredTables)]);
    const result = await initializeEmptyPayloadSchema(f.adapter, expectedMigrations);
    expect(result.status).toBe("initialized");
    expect(f.pushSchema).toHaveBeenCalledOnce();
    expect(f.apply).toHaveBeenCalledOnce();
    expect(f.insert).toHaveBeenCalledOnce();
    expect(f.values).toHaveBeenCalledWith({ name: "dev", batch: -1 });
  });

  it("accepts a complete fresh-push marker without pushing again", async () => {
    const f = fakeAdapter([rows(requiredTables), [{ name: "dev", batch: -1 }]]);
    const result = await initializeEmptyPayloadSchema(f.adapter, expectedMigrations);
    expect(result).toEqual({ status: "already-initialized", tableCount: requiredTables.length });
    expect(f.pushSchema).not.toHaveBeenCalled();
    expect(f.insert).not.toHaveBeenCalled();
  });

  it("accepts an already-migrated schema only when every current migration is recorded", async () => {
    const f = fakeAdapter([
      rows(requiredTables),
      expectedMigrations.map((name) => ({ name, batch: 1 })),
    ]);
    const result = await initializeEmptyPayloadSchema(f.adapter, expectedMigrations);
    expect(result.status).toBe("already-initialized");
    expect(f.pushSchema).not.toHaveBeenCalled();
  });

  it("refuses a partial/non-empty schema instead of guessing renames", async () => {
    const f = fakeAdapter([rows(["payload_migrations", "pages"]), [{ name: "initial", batch: 1 }]]);
    await expect(initializeEmptyPayloadSchema(f.adapter, expectedMigrations)).rejects.toThrow(/incomplete migrations/);
    expect(f.pushSchema).not.toHaveBeenCalled();
  });

  it("refuses a populated baseline with missing migration records", async () => {
    const f = fakeAdapter([rows(requiredTables), [{ name: "initial", batch: 1 }]]);
    await expect(initializeEmptyPayloadSchema(f.adapter, expectedMigrations)).rejects.toThrow(/incomplete migrations/);
    expect(f.pushSchema).not.toHaveBeenCalled();
  });

  it("refuses push plans with warnings or data-loss flags", async () => {
    const f = fakeAdapter([[]], {
      hasDataLoss: true,
      warnings: ["drop column"],
      statementsToExecute: [],
      apply: vi.fn(),
    });
    await expect(initializeEmptyPayloadSchema(f.adapter, expectedMigrations)).rejects.toThrow(/with warnings/);
    expect(f.apply).not.toHaveBeenCalled();
    expect(f.insert).not.toHaveBeenCalled();
  });
});
