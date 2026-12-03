export const IS_PRODUCTION_UI =
  process.env.NEXT_PUBLIC_FINRESOLVE_PRODUCTION_UI === "true";

export function defaultEnvironmentName(isProductionUi = IS_PRODUCTION_UI): string {
  return isProductionUi ? "FinShop LIVE · Quan sát thanh toán" : "FinShop LIVE Sandbox (MOCK)";
}

