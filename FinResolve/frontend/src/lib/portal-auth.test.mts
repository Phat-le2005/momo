import assert from "node:assert/strict";
import { test } from "node:test";
import { portalDestination } from "./portal-auth.ts";

test("portal return keeps the path, query and fragment on the admin host", () => {
  assert.equal(portalDestination("/demo?tab=mission-control&source=work#case"), "/demo?tab=mission-control&source=work#case");
  for (const path of [null, "//example.com", "/\\example.com", "/\n/example.com", "/login?next=/demo", "/api/v1/cases"]) {
    assert.equal(portalDestination(path), "/experience");
  }
});
