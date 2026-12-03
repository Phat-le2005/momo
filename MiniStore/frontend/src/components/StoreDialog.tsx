"use client";

import { useEffect, useRef, type ReactNode } from "react";

export function StoreDialog({ label, onClose, children }: {
  label: string; onClose: () => void; children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    dialog?.showModal();
    return () => { if (dialog?.open) dialog.close(); };
  }, []);
  return <dialog ref={ref} aria-label={label} className="fs-dialog" onClose={onClose}>{children}</dialog>;
}
