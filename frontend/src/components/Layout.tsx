import { useState } from "react";
import { Link, NavLink, Outlet, useNavigate } from "react-router";
import { useAuth } from "../auth/AuthContext";

export function Layout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [open, setOpen] = useState(false);

  const nav = [
    { to: "/recommend", label: "AI recommendations" },
    { to: "/courses", label: "Browse courses" },
    { to: "/analytics", label: "Review analytics" },
    ...(user ? [{ to: "/dashboard", label: "My dashboard" }] : []),
    ...(user?.role === "admin" ? [{ to: "/admin", label: "Admin" }] : []),
  ];

  return (
    <div className="app">
      <a className="skip-link" href="#main">Skip to content</a>
      <header className="topbar">
        <div className="topbar-inner">
          <Link to="/" className="brand" onClick={() => setOpen(false)}>
            <span className="brand-mark" aria-hidden="true" />
            CourseCompass
          </Link>
          <button className="menu-toggle" aria-expanded={open} aria-controls="main-nav" onClick={() => setOpen(!open)}>
            Menu
          </button>
          <nav id="main-nav" className={open ? "nav open" : "nav"} aria-label="Main">
            {nav.map((n) => (
              <NavLink key={n.to} to={n.to} onClick={() => setOpen(false)}>
                {n.label}
              </NavLink>
            ))}
            <span className="nav-spacer" />
            {user ? (
              <>
                <span className="nav-user" title={user.email}>{user.display_name}</span>
                <button
                  className="btn ghost small"
                  onClick={async () => {
                    await logout();
                    setOpen(false);
                    navigate("/");
                  }}
                >
                  Sign out
                </button>
              </>
            ) : (
              <>
                <NavLink to="/login" onClick={() => setOpen(false)}>Sign in</NavLink>
                <Link className="btn primary small" to="/register" onClick={() => setOpen(false)}>
                  Create account
                </Link>
              </>
            )}
          </nav>
        </div>
      </header>
      <main id="main">
        <Outlet />
      </main>
      <footer className="footer">
        <p>
          Course data: Coursera Courses Dataset 2021 (Kaggle). Reviews: 100K Coursera Course Reviews (Kaggle, ODbL).
          Recommendations are computed from this data; AI explanations are generated locally and checked against it.
        </p>
      </footer>
    </div>
  );
}
