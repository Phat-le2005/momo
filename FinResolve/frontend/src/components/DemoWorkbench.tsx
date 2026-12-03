"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { DemoDashboard } from "@/components/DemoDashboard";
import { AgentConsoleStudio } from "@/components/agent-console/AgentConsoleStudio";

export function DemoWorkbench() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const isAgentConsole = searchParams.get("tab") === "agent-console";

  const switchToMissionControl = () => {
    const params = new URLSearchParams(searchParams.toString());
    params.set("tab", "mission-control");
    router.replace(`/demo?${params.toString()}`, { scroll: false });
  };

  if (isAgentConsole) {
    return (
      <div className="w-full min-w-0">
        <AgentConsoleStudio embedded onOpenMissionControl={switchToMissionControl} />
      </div>
    );
  }

  return (
    <div className="mx-auto w-full max-w-7xl min-w-0 px-4 py-6 sm:px-6">
      <DemoDashboard />
      <footer className="mt-8 pb-4 text-xs text-slate-600">
        Dữ liệu mô phỏng thử nghiệm. Vui lòng không nhập thông tin tài khoản ngân hàng hay mật khẩu thật.
      </footer>
    </div>
  );
}
