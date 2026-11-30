import assert from "node:assert/strict";
import test from "node:test";
import { selectConsoleSession } from "./agent-console-session.ts";

test("direct console navigation reuses the Mission Control session with the existing investigation", () => {
  assert.deepEqual(selectConsoleSession(null, "guardian-preview", "mission-with-case"),
    { source: "mission-control", token: "mission-with-case" });
});

test("Guardian navigation keeps its own authorized context even when Mission Control also exists", () => {
  assert.deepEqual(selectConsoleSession("guardian", "guardian-controller", "mission-guest"),
    { source: "guardian", token: "guardian-controller" });
});

test("a missing requested session never borrows the other context's capability", () => {
  assert.deepEqual(selectConsoleSession("mission-control", "guardian-controller", null),
    { source: "mission-control", token: null });
  assert.deepEqual(selectConsoleSession("guardian", null, "mission-guest"),
    { source: "guardian", token: null });
});

test("a source query cannot supply a token or a foreign session identifier", () => {
  assert.deepEqual(selectConsoleSession("foreign-session-id", "own-preview", null),
    { source: "guardian", token: "own-preview" });
});
