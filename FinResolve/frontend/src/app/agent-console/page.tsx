import type { Metadata } from "next";
import { AgentConsoleStudio } from "@/components/agent-console/AgentConsoleStudio";

export const metadata: Metadata = {title:"Agent Console — FinResolve Observability"};

export default function AgentConsolePage() {
  return <AgentConsoleStudio />;
}
