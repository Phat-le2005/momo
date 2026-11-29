import Link from "next/link";
import { policyLabel, type PolicySource, type PolicySnapshot } from "@/lib/policy-center";

const INTERNAL_TYPES = new Set(["INTERNAL_POLICY", "INTERNAL_OBSERVATION", "SYNTHETIC_FIXTURE"]);

export function PolicySourceLabel({ source, snapshot }: {
  source: PolicySource;
  snapshot?: PolicySnapshot;
}) {
  const title = `${policyLabel(source.issuer)} · ${source.title}`;
  const url = source.url?.startsWith("https://") && !INTERNAL_TYPES.has(source.source_type ?? "")
    ? source.url : null;
  return (
    <span className="break-words">
      {url ? (
        <a href={url} target="_blank" rel="noopener noreferrer" className="font-semibold text-blue-800 underline decoration-blue-300 underline-offset-4"
          aria-label={`Mở tài liệu gốc: ${title}`}>
          {title} <span aria-hidden="true">↗</span>
        </a>
      ) : snapshot ? (
        <Link prefetch={false} className="font-semibold text-blue-800 underline underline-offset-4"
          href={`/policies/sources/${source.source_id}?snapshot=${snapshot}`}>{title}</Link>
      ) : <strong>{title}</strong>}
      {" · "}{source.locator}
    </span>
  );
}
