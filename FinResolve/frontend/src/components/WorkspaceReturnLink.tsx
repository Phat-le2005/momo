"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { workspaceReturnPath } from "@/lib/workspace-navigation";

export function WorkspaceReturnLink({ currentTool }: { currentTool?: string }) {
  const params = useSearchParams();
  return <ReturnToWorkspace href={workspaceReturnPath(params.get("returnTo"), currentTool)} />;
}

export function ReturnToWorkspace({ href = "/experience" }: { href?: string }) {
  return <Link className="fr-button" href={href}><span aria-hidden="true">←</span> Quay về vận hành</Link>;
}
