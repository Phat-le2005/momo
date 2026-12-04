import { IS_PRODUCTION_UI } from "@/lib/runtime-mode";
import PlatformConsoleGate from "./PlatformConsoleGate";
import { PortalOperations } from "./PortalOperations";

export default function OperationsPage() {
  return IS_PRODUCTION_UI ? <PortalOperations /> : <PlatformConsoleGate />;
}
