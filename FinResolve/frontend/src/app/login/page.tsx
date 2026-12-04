import { portalDestination } from "@/lib/portal-auth";
import { PortalLoginForm } from "./PortalLoginForm";

export default async function PortalLoginPage({ searchParams }: {
  searchParams: Promise<{ next?: string | string[]; error?: string | string[] }>;
}) {
  const { next, error } = await searchParams;
  const destination = portalDestination(typeof next === "string" ? next : null);
  const initialError = error === "credentials"
    ? "Tên đăng nhập hoặc mật khẩu chưa đúng."
    : error === "unavailable"
      ? "Cổng đăng nhập đang gián đoạn. Vui lòng thử lại."
      : "";

  return (
    <div className="fr-auth-page">
      <div className="fr-auth-shell">
        <div className="fr-auth-intro">
          <span className="fr-auth-brand"><span aria-hidden="true">FR</span> FinResolve AI</span>
          <div>
            <p className="fr-auth-caption">Cổng vận hành</p>
            <p className="fr-auth-tagline">Giám sát và xử lý sự cố giao dịch</p>
          </div>
        </div>
        <section className="fr-auth-card" aria-labelledby="portal-sign-in">
          <h1 id="portal-sign-in">Đăng nhập FinResolve</h1>
          <p>Dùng tài khoản vận hành được cấp để mở không gian làm việc.</p>
          <PortalLoginForm destination={destination} initialError={initialError} />
          <a className="fr-auth-back" href="https://finresolve.online/">← Về trang chủ</a>
        </section>
      </div>
    </div>
  );
}
