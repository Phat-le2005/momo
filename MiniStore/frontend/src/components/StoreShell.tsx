"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { VNPAY_SANDBOX_STOREFRONT } from "@/lib/commerce-api";

type NavKey = "home" | "live" | "cart" | "orders" | "profile";

const NAV_ITEMS: Array<{ href: string; label: string; key: NavKey }> = [
  { href: "/", label: "Trang chủ", key: "home" },
  { href: "/live", label: "LIVE", key: "live" },
  { href: "/cart", label: "Giỏ hàng", key: "cart" },
  { href: "/orders", label: "Đơn hàng", key: "orders" },
  { href: "/profile", label: "Tài khoản", key: "profile" },
];

function NavIcon({ kind, active }: { kind: NavKey; active: boolean }) {
  const stroke = active ? "var(--fs-action)" : "currentColor";
  switch (kind) {
    case "home":
      return (
        <svg aria-hidden="true" className="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke={stroke} strokeWidth={2}>
          <path strokeLinecap="round" strokeLinejoin="round" d="M3 10.5L12 3l9 7.5V20a1 1 0 01-1 1h-5v-6H9v6H4a1 1 0 01-1-1v-9.5z" />
        </svg>
      );
    case "live":
      return (
        <svg aria-hidden="true" className="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke={stroke} strokeWidth={2}>
          <rect x="3" y="6" width="14" height="12" rx="2.5" />
          <path strokeLinecap="round" strokeLinejoin="round" d="M17 10l4-2.5v9L17 14" />
          <circle cx="7.5" cy="10" r="1.5" fill={active ? "#fe2c55" : "#ef4444"} stroke="none" />
        </svg>
      );
    case "cart":
      return (
        <svg aria-hidden="true" className="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke={stroke} strokeWidth={2}>
          <path strokeLinecap="round" strokeLinejoin="round" d="M3 4h2l2.4 11.2a1 1 0 001 .8h9.7a1 1 0 001-.8L21 8H7" />
          <circle cx="9.5" cy="19.5" r="1.25" fill={stroke} stroke="none" />
          <circle cx="17.5" cy="19.5" r="1.25" fill={stroke} stroke="none" />
        </svg>
      );
    case "orders":
      return (
        <svg aria-hidden="true" className="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke={stroke} strokeWidth={2}>
          <path strokeLinecap="round" strokeLinejoin="round" d="M4 7.5L12 3l8 4.5v9L12 21l-8-4.5v-9z" />
          <path strokeLinecap="round" strokeLinejoin="round" d="M12 12l8-4.5M12 12v9M12 12L4 7.5" />
        </svg>
      );
    case "profile":
      return (
        <svg aria-hidden="true" className="h-5 w-5" viewBox="0 0 24 24" fill="none" stroke={stroke} strokeWidth={2}>
          <circle cx="12" cy="8" r="3.5" />
          <path strokeLinecap="round" strokeLinejoin="round" d="M5 20a7 7 0 0114 0" />
        </svg>
      );
  }
}

function activeDestination(pathname: string): NavKey {
  if (pathname.startsWith("/payment") || pathname.startsWith("/orders")) return "orders";
  if (pathname.startsWith("/cart") || pathname.startsWith("/checkout")) return "cart";
  if (pathname.startsWith("/profile")) return "profile";
  if (pathname.startsWith("/live")) return "live";
  return "home";
}

export function StoreShell({
  children,
  cartCount,
  customerName,
  hostedSandbox = false,
}: {
  children: ReactNode;
  cartCount?: number;
  customerName?: string;
  hostedSandbox?: boolean;
}) {
  const active = activeDestination(usePathname());
  const paymentMode = VNPAY_SANDBOX_STOREFRONT ? "VNPAY Sandbox" : hostedSandbox ? "Payment Sandbox" : "Mock Sandbox";
  const links = NAV_ITEMS.map(item => (
    <Link key={item.key} href={item.href} aria-current={active === item.key ? "page" : undefined}
      title={item.key === "profile" && customerName ? customerName : undefined}>
      <NavIcon kind={item.key} active={active === item.key} />
      <span>{item.label}</span>
      {item.key === "cart" && typeof cartCount === "number" && cartCount > 0 && (
        <span className="fs-nav-count" aria-label={String(cartCount) + " sản phẩm trong giỏ"}>{cartCount}</span>
      )}
    </Link>
  ));

  return <div className="fs-store">
    <a className="fs-skip" href="#store-content">Đến nội dung chính</a>
    <header className="fs-header">
      <div className="fs-header-inner">
        <Link href="/" className="fs-brand">
          <span aria-hidden="true" className="fs-brand-mark">FS</span>
          <span>FinShop<small>{paymentMode}</small></span>
        </Link>
        <nav aria-label="Điều hướng chính" className="fs-desktop-nav">{links}</nav>
        {!VNPAY_SANDBOX_STOREFRONT && <Link href="/merchant" className="fs-quiet-link">Kênh Người Bán</Link>}
      </div>
    </header>
    <main id="store-content" className="fs-main" tabIndex={-1}>{children}</main>
    <nav aria-label="Điều hướng chính" className="fs-bottom-nav">{links}</nav>
  </div>;
}
