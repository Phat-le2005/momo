import assert from "node:assert/strict";
import { test } from "node:test";
import { demoTabHref, toolWithReturnPath, workspaceReturnPath } from "./workspace-navigation.ts";

test("tools retain their workspace return path and other query parameters", () => {
  const workspace = "/experience/business?view=orders#filters";
  const console = new URL(toolWithReturnPath("/demo?tab=agent-console&source=mission-control", workspace),
    "https://finresolve.online");
  assert.equal(console.searchParams.get("returnTo"), workspace);
  assert.equal(console.searchParams.get("source"), "mission-control");
  console.searchParams.set("run", "test-run");
  const mission = new URL(demoTabHref(console.searchParams.toString(), "mission-control"), console);
  assert.equal(mission.searchParams.get("returnTo"), workspace);
  assert.equal(mission.searchParams.has("run"), false);
  assert.equal(mission.searchParams.has("source"), false);
});

test("return links stay within the workspace and fall back on self links", () => {
  for (const value of [
    null, "https://other.example", "//other.example", "/\\other.example", "/experience/../demo",
    "/experience/sandbox?view=workflow",
  ]) {
    assert.equal(workspaceReturnPath(value, "/experience/sandbox"), "/experience");
  }
  assert.equal(workspaceReturnPath("/experience/operations#health"), "/experience/operations#health");
});
