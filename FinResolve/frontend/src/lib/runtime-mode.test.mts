import assert from "node:assert/strict";
import test from "node:test";
import { defaultEnvironmentName } from "./runtime-mode.ts";

test("defaultEnvironmentName avoids MOCK wording in production UI builds", () => {
  assert.equal(defaultEnvironmentName(true).includes("MOCK"), false);
  assert.equal(defaultEnvironmentName(false).includes("MOCK"), true);
});
