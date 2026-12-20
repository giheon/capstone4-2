import { Link, NavLink, Outlet, useLocation } from "react-router";
import { Plus } from "lucide-react";
import { useBackendKind } from "../api/hooks";
import { BrandMark, MockBadge } from "../ui";

export function SkipToContent() {
  return <a className="skip-link" href="#main-content">본문으로 건너뛰기</a>;
}

export function CategoryNav() {
  const { pathname } = useLocation();
  const inLab = pathname.startsWith("/lab");
  return (
    <nav className="category-nav" aria-label="영역">
      <NavLink to="/" className={inLab ? "" : "active"} aria-current={inLab ? undefined : "page"}>
        서비스
      </NavLink>
      <NavLink to="/lab" className={inLab ? "active" : ""} aria-current={inLab ? "page" : undefined}>
        실험실
      </NavLink>
    </nav>
  );
}

export function ServiceLayout() {
  const { pathname } = useLocation();
  const mock = useBackendKind() === "mock";
  return (
    <div className="app-root theme-service">
      <SkipToContent />
      <header className="app-header">
        <Link to="/" className="brand" aria-label="PrivFrame 홈">
          <BrandMark />
          PrivFrame
        </Link>
        <CategoryNav />
        <div className="header-right">
          {mock ? <MockBadge /> : null}
          {pathname !== "/" ? (
            <Link to="/" className="btn btn-sm btn-secondary" aria-label="새 작업">
              <Plus size={15} aria-hidden="true" />
              <span>새 작업</span>
            </Link>
          ) : null}
        </div>
      </header>
      <Outlet />
    </div>
  );
}
