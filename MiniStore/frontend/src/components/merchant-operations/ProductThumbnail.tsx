import Image from "next/image";
import { useState } from "react";

export function ProductThumbnail({ src, className }: { src?: string; className: string }) {
  const [failedSrc, setFailedSrc] = useState<string>();
  const validSrc = src && (/^\/(?!\/)[^\\]/.test(src) || /^https?:\/\//i.test(src));

  return <div className={`relative shrink-0 overflow-hidden rounded-lg bg-slate-100 ${className}`}>
    {validSrc && src !== failedSrc ? <Image src={src} alt="" fill unoptimized className="object-cover"
      onError={() => setFailedSrc(src)} />
      : <span className="absolute inset-0 grid place-items-center p-1 text-center text-[10px] font-medium text-slate-500">Chưa có ảnh</span>}
  </div>;
}
