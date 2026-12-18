import { ViewTransition, useState } from "react";
import { Link, NavLink, Outlet, useLocation, useNavigate } from "react-router";
import { useAuth } from "../auth/AuthContext";

/** Compass mark: red north, blue south. The needle swings on hover. */
export function BrandMark() {
  return (
    <svg className="brand-mark" viewBox="0 0 32 32" aria-hidden="true">
      <circle cx="16" cy="16" r="14.5" fill="#0f1115" stroke="#2e3440" />
      <circle cx="16" cy="16" r="10.5" fill="none" stroke="#20242d" strokeDasharray="1.5 3" />
      <g className="needle">
        <path d="M16 4.5 19.2 16h-6.4z" fill="#ff5a5f" />
        <path d="M16 27.5 12.8 16h6.4z" fill="#3d7bff" />
        <circle cx="16" cy="16" r="1.8" fill="#eceef2" />
      </g>
    </svg>
  );
}

export function Layout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [open, setOpen] = useState(false);

  const nav = [
    { to: "/recommend", label: "Recommend" },
    { to: "/courses", label: "Courses" },
    { to: "/analytics", label: "Analytics" },
    ...(user ? [{ to: "/dashboard", label: "Dashboard" }] : []),
    ...(user?.role === "admin" ? [{ to: "/admin", label: "Admin" }] : []),
  ];
  const close = () => setOpen(false);

  return (
    <div className="app">
      <a className="skip-link" href="#main">Skip to content</a>
      <header className="topbar">
        <div className="topbar-inner">
          <Link to="/" className="brand" onClick={close}>
            <BrandMark />
            CourseCompass
          </Link>
          <button className="menu-toggle" aria-expanded={open} aria-controls="main-nav" onClick={() => setOpen(!open)}>
            {open ? "Close" : "Menu"}
          </button>
          <nav id="main-nav" className={open ? "nav open" : "nav"} aria-label="Main">
            {nav.map((n) => (
              <NavLink key={n.to} to={n.to} onClick={close}>
                {({ isActive }) => (
                  <>
                    {n.label}
                    {isActive && (
                      <ViewTransition name="nav-indicator" share="nav-pill">
                        <span className="nav-indicator" aria-hidden="true" />
                      </ViewTransition>
                    )}
                  </>
                )}
              </NavLink>
            ))}
            <span className="nav-spacer" />
            <div className="nav-auth">
              {user ? (
                <>
                  <span className="nav-user" title={user.email}>
                    <span className="avatar" aria-hidden="true">{user.display_name.slice(0, 1).toUpperCase()}</span>
                    <span className="name">{user.display_name}</span>
                  </span>
                  <button
                    className="btn ghost small"
                    onClick={async () => {
                      await logout();
                      close();
                      navigate("/");
                    }}
                  >
                    Sign out
                  </button>
                </>
              ) : (
                <>
                  <Link className="btn ghost small" to="/login" onClick={close}>Sign in</Link>
                  <Link className="btn primary small" to="/register" onClick={close}>Create account</Link>
                </>
              )}
            </div>
          </nav>
        </div>
      </header>
      <main id="main">
        {/* Keyed by route: each navigation cross-fades the old page out and lifts the new one in. */}
        <ViewTransition key={location.pathname} enter="page-enter" exit="page-exit" default="none">
          <div>
            <Outlet />
          </div>
        </ViewTransition>
      </main>
      <footer className="footer">
        <div className="footer-inner">
          <div>
            <p>
              Course data: Coursera Courses Dataset 2021 (Kaggle). Reviews: 100K Coursera Course Reviews (Kaggle, ODbL).
            </p>
            <p>Recommendations are computed from this data; AI explanations are generated locally and checked against it.</p>
          </div>
          <div className="stack-badges" aria-label="Built with">
            {["HDFS", "YARN", "Hive", "Spark", "PostgreSQL", "FastAPI", "React"].map((t) => (
              <span key={t} className="tag" translate="no">{t}</span>
            ))}
          </div>
        </div>
      </footer>
    </div>
  );
}
