"use client";

import { useSyncExternalStore } from "react";
import { getStoredCustomerToken, subscribeCustomerSession } from "@/lib/commerce-api";
import { LiveRoom } from "@/components/live/LiveRoom";

export default function LiveShoppingPage() {
  const token = useSyncExternalStore(
    subscribeCustomerSession,
    getStoredCustomerToken,
    () => null,
  );
  return <LiveRoom key={token ?? "guest"} />;
}
