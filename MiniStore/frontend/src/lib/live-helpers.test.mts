import assert from "node:assert/strict";
import test from "node:test";
import {
  DEFAULT_LIVE_VIDEO_URL,
  getDisplayLivePricing,
  hasQuickBuyOfferChanged,
  isFlashSaleActive,
  isLiveSessionEnded,
  nextPollDelayMs,
  resolveLiveVideoUrl,
} from "./live-helpers.ts";

test("resolveLiveVideoUrl falls back to default local MP4 path when env is empty", () => {
  assert.equal(resolveLiveVideoUrl(undefined), DEFAULT_LIVE_VIDEO_URL);
  assert.equal(resolveLiveVideoUrl("   "), DEFAULT_LIVE_VIDEO_URL);
  assert.equal(resolveLiveVideoUrl("/videos/custom.mp4"), "/videos/custom.mp4");
});

test("Flash Sale pricing reverts to original price once ends_at passes", () => {
  const item = {
    original_price_vnd: 500000,
    effective_price_vnd: 350000,
    flash_sale_price_vnd: 350000,
    flash_sale_ends_at: "2026-12-03T10:00:00Z",
  };
  const beforeEnd = Date.parse("2026-12-03T09:59:00Z");
  const afterEnd = Date.parse("2026-12-03T10:01:00Z");

  assert.equal(isFlashSaleActive(item, beforeEnd), true);
  const activePricing = getDisplayLivePricing(item, beforeEnd);
  assert.equal(activePricing.priceVnd, 350000);
  assert.equal(activePricing.originalPriceVnd, 500000);
  assert.equal(activePricing.discountBadge, "-30%");

  assert.equal(isFlashSaleActive(item, afterEnd), false);
  const expiredPricing = getDisplayLivePricing(item, afterEnd);
  assert.equal(expiredPricing.priceVnd, 500000);
  assert.equal(expiredPricing.originalPriceVnd, null);
  assert.equal(expiredPricing.discountBadge, null);
});

test("isLiveSessionEnded detects ended status and expired ends_at", () => {
  const now = Date.parse("2026-12-03T10:00:00Z");
  assert.equal(isLiveSessionEnded({ status: "LIVE", ends_at: "2026-12-03T12:00:00Z" }, now), false);
  assert.equal(isLiveSessionEnded({ status: "ENDED", ends_at: "2026-12-03T12:00:00Z" }, now), true);
  assert.equal(isLiveSessionEnded({ status: "LIVE", ends_at: "2026-12-03T09:59:59Z" }, now), true);
});

test("hasQuickBuyOfferChanged flags price or stock changes during checkout prep", () => {
  const base = {
    variant_id: "VAR-1",
    effective_price_vnd: 350000,
    available_qty: 5,
    flash_sale_ends_at: "2026-12-03T12:00:00Z",
  };
  assert.equal(hasQuickBuyOfferChanged(base, { ...base }).changed, false);
  assert.equal(hasQuickBuyOfferChanged(base, { ...base, effective_price_vnd: 500000 }).changed, true);
  assert.equal(hasQuickBuyOfferChanged(base, { ...base, available_qty: 2 }).changed, true);
  assert.equal(hasQuickBuyOfferChanged(base, undefined).changed, true);
});

test("nextPollDelayMs applies visibility slowdown and exponential error backoff", () => {
  assert.equal(nextPollDelayMs(0, false, 4000), 4000);
  assert.equal(nextPollDelayMs(0, true, 4000), 15000);
  assert.equal(nextPollDelayMs(1, false, 4000), 8000);
  assert.equal(nextPollDelayMs(2, false, 4000), 16000);
  assert.equal(nextPollDelayMs(4, false, 4000), 30000);
});
