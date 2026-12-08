import { Link, useRouterState } from "@tanstack/react-router";
import { useEffect, useState } from "react";
import { ROLE_LABELS } from "../lib/api";
import { isAdmin, isGlobalAdmin, isPlayer, useAuth } from "../lib/auth";
import { InstallPrompt } from "./InstallPrompt";

type NavItem = {
  to: string;
  label: string;
  admin?: boolean;
  global?: boolean;
  icon: "live" | "lances" | "quadras" | "botao" | "users" | "ads" | "settings" | "more";
  primary?: boolean;
};

const links: NavItem[] = [
  { to: "/", label: "Ao vivo", icon: "live", primary: true },
  { to: "/botao-pc", label: "Botão", icon: "botao", primary: true },
  { to: "/lances", label: "Lances", icon: "lances", primary: true },
  { to: "/quadras", label: "Quadras", icon: "quadras", primary: true },
  { to: "/usuarios", label: "Usuários", icon: "users", admin: true },
  { to: "/propaganda", label: "Propaganda", icon: "ads", admin: true },
  { to: "/configuracoes", label: "Configurações", icon: "settings", admin: true, global: true },
];

function initials(name?: string) {
  const parts = (name || "?").trim().split(/\s+/);
  return ((parts[0]?.[0] || "") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}

function NavIcon({ name, active }: { name: NavItem["icon"]; active?: boolean }) {
  const stroke = active ? "var(--accent)" : "currentColor";
  const common = {
    width: 24,
    height: 24,
    viewBox: "0 0 24 24",
    fill: "none",
    stroke,
    strokeWidth: 1.8,
    strokeLinecap: "round" as const,
    strokeLinejoin: "round" as const,
    "aria-hidden": true as const,
  };
  switch (name) {
    case "live":
      return (
        <svg {...common}>
          <circle cx="12" cy="12" r="3" />
          <path d="M5.5 8.5a8 8 0 0 1 0 7" />
          <path d="M18.5 8.5a8 8 0 0 0 0 7" />
          <path d="M2.5 6a12 12 0 0 1 0 12" />
          <path d="M21.5 6a12 12 0 0 0 0 12" />
        </svg>
      );
    case "lances":
      return (
        <svg {...common}>
          <path d="M14 4 5 13l3 3 9-9-3-3Z" />
          <path d="M5 13v3h3" />
          <path d="M4 20h16" />
        </svg>
      );
    case "quadras":
      return (
        <svg {...common}>
          <rect x="3" y="4" width="18" height="14" rx="2" />
          <path d="M3 11h18" />
          <path d="M12 4v14" />
        </svg>
      );
    case "botao":
      return (
        <svg {...common}>
          <rect x="6" y="3" width="12" height="18" rx="3" />
          <circle cx="12" cy="10" r="2.2" />
          <path d="M9 16h6" />
        </svg>
      );
    case "users":
      return (
        <svg {...common}>
          <circle cx="9" cy="8" r="3" />
          <circle cx="17" cy="9" r="2.2" />
          <path d="M3.5 19a5.5 5.5 0 0 1 11 0" />
          <path d="M14 19a4 4 0 0 1 6.5-3.1" />
        </svg>
      );
    case "ads":
      return (
        <svg {...common}>
          <rect x="3" y="6" width="18" height="12" rx="2" />
          <path d="M7 10h4" />
          <path d="M7 14h10" />
        </svg>
      );
    case "settings":
      return (
        <svg {...common}>
          <circle cx="12" cy="12" r="3" />
          <path d="M12 3v2.2M12 18.8V21M4.9 6.3l1.6 1.6M17.5 16.1l1.6 1.6M3 12h2.2M18.8 12H21M4.9 17.7l1.6-1.6M17.5 7.9l1.6-1.6" />
        </svg>
      );
    case "more":
      return (
        <svg {...common}>
          <circle cx="6" cy="12" r="1.4" fill={stroke} stroke="none" />
          <circle cx="12" cy="12" r="1.4" fill={stroke} stroke="none" />
          <circle cx="18" cy="12" r="1.4" fill={stroke} stroke="none" />
        </svg>
      );
  }
}

export function Shell({ children }: { children: React.ReactNode }) {
  const { user, logout } = useAuth();
  const pathname = useRouterState({ select: (s) => s.location.pathname });
  const [menuOpen, setMenuOpen] = useState(false);
  const [moreOpen, setMoreOpen] = useState(false);

  useEffect(() => {
    setMenuOpen(false);
    setMoreOpen(false);
  }, [pathname]);

  const visibleLinks = links.filter((l) => {
    if (isPlayer(user)) return l.to === "/lances";
    if (l.global) return isGlobalAdmin(user);
    return !l.admin || isAdmin(user);
  });

  const primaryLinks = visibleLinks.filter((l) => l.primary);
  const moreLinks = visibleLinks.filter((l) => !l.primary);

  const current =
    links.find((l) => l.to !== "/" && (pathname === l.to || pathname.startsWith(`${l.to}/`))) ||
    (pathname === "/" ? links[0] : undefined);

  const isActive = (to: string) =>
    pathname === to ||
    (to !== "/" && pathname.startsWith(`${to}/`)) ||
    (isPlayer(user) && to === "/lances");

  return (
    <div className="app-shell">
      <header className="app-header">
        <Link to="/" style={{ display: "flex", alignItems: "center", gap: 10, flexShrink: 0 }}>
          <img
            src="/logo-icon.png"
            alt="ONL Sports"
            style={{ width: 44, height: 44, borderRadius: 10, display: "block" }}
          />
          <span style={{ display: "grid", gap: 2, lineHeight: 1 }}>
            <span className="brand" style={{ fontSize: 26 }}>
              <span style={{ color: "var(--text)" }}>ONL</span>{" "}
              <span style={{ color: "var(--accent)" }}>SPORTS</span>
            </span>
            <span
              style={{
                fontSize: 11,
                fontWeight: 600,
                letterSpacing: "0.04em",
                color: "var(--muted)",
              }}
            >
              De olho no Lance
            </span>
          </span>
        </Link>

        <button
          type="button"
          className="menu-toggle"
          aria-label={menuOpen ? "Fechar menu" : "Abrir menu"}
          aria-expanded={menuOpen}
          onClick={() => setMenuOpen((o) => !o)}
        >
          {menuOpen ? "✕" : "☰"}
        </button>

        <div className={`app-nav-wrap${menuOpen ? " open" : ""}`}>
          <nav className="app-nav">
            {visibleLinks.map((l) => {
              const active = isActive(l.to);
              return (
                <Link key={l.to} to={l.to} className={`app-nav-link${active ? " active" : ""}`}>
                  {l.label}
                </Link>
              );
            })}
          </nav>
          <div className="app-user">
            <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0 }}>
              <span className="avatar">{initials(user?.name)}</span>
              <span style={{ display: "grid", lineHeight: 1.25, minWidth: 0 }}>
                <span style={{ color: "var(--text)", fontSize: 14, fontWeight: 500 }}>{user?.name}</span>
                <span style={{ fontSize: 12 }}>{user ? ROLE_LABELS[user.role] : ""}</span>
              </span>
            </div>
            <button
              type="button"
              onClick={logout}
              style={{
                background: "var(--card-2)",
                border: "1px solid var(--line)",
                color: "var(--text)",
                padding: "8px 14px",
                cursor: "pointer",
              }}
            >
              Sair
            </button>
          </div>
        </div>
      </header>

      <main className="app-main">
        {current && (
          <div className="crumbs">
            Páginas / <b>{current.label}</b>
          </div>
        )}
        {children}
      </main>

      <InstallPrompt />

      <nav className="mobile-tabbar" aria-label="Menu principal">
        <div className="mobile-tabbar-inner">
          {primaryLinks.map((l) => {
            const active = isActive(l.to);
            return (
              <Link
                key={l.to}
                to={l.to}
                className={`mobile-tab${active ? " active" : ""}`}
                aria-current={active ? "page" : undefined}
              >
                <span className="mobile-tab-icon">
                  <NavIcon name={l.icon} active={active} />
                </span>
                <span className="mobile-tab-label">{l.label}</span>
              </Link>
            );
          })}
          <button
            type="button"
            className={`mobile-tab${moreOpen ? " active" : ""}`}
            aria-expanded={moreOpen}
            onClick={() => setMoreOpen((o) => !o)}
          >
            <span className="mobile-tab-icon">
              <NavIcon name="more" active={moreOpen} />
            </span>
            <span className="mobile-tab-label">Mais</span>
          </button>
        </div>
      </nav>

      {moreOpen && (
        <>
          <button
            type="button"
            className="mobile-sheet-backdrop"
            aria-label="Fechar menu"
            onClick={() => setMoreOpen(false)}
          />
          <div className="mobile-sheet" role="dialog" aria-label="Mais opções">
            <div className="mobile-sheet-handle" />
            <div className="mobile-sheet-user">
              <span className="avatar">{initials(user?.name)}</span>
              <span style={{ display: "grid", lineHeight: 1.25, minWidth: 0, flex: 1 }}>
                <span style={{ color: "var(--text)", fontSize: 15, fontWeight: 600 }}>{user?.name}</span>
                <span style={{ fontSize: 12, color: "var(--muted)" }}>
                  {user ? ROLE_LABELS[user.role] : ""}
                </span>
              </span>
            </div>
            <div className="mobile-sheet-links">
              {moreLinks.map((l) => (
                <Link
                  key={l.to}
                  to={l.to}
                  className={`mobile-sheet-link${isActive(l.to) ? " active" : ""}`}
                  onClick={() => setMoreOpen(false)}
                >
                  <NavIcon name={l.icon} active={isActive(l.to)} />
                  <span>{l.label}</span>
                </Link>
              ))}
            </div>
            <button
              type="button"
              className="mobile-sheet-logout"
              onClick={() => {
                setMoreOpen(false);
                logout();
              }}
            >
              Sair
            </button>
          </div>
        </>
      )}
    </div>
  );
}
