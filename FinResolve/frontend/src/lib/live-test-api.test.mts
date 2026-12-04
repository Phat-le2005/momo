import assert from "node:assert/strict";
import test from "node:test";
import { ApiError, readableError } from "./api.ts";

test("FinShop LIVE policy denials retain their business reason", () => {
  const error = new ApiError("FinShop chưa cho phép thử nghiệm.", 403, "LIVE_TEST_UNAVAILABLE");
  assert.equal(readableError(error), "FinShop chưa cho phép thử nghiệm. (LIVE_TEST_UNAVAILABLE)");
  assert.doesNotMatch(readableError(new ApiError("Cần quyền Operator", 403, "FORBIDDEN")), /hết hạn/);
  assert.match(readableError(new ApiError("Phiên không hợp lệ", 401, "UNAUTHORIZED")), /hết hạn/);
});
