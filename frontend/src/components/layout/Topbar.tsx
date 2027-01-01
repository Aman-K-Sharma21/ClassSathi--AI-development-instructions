import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { env } from '../../config/env';
import { useAuth } from '../../context/AuthContext';
import { Button } from '../shared/Button';

export interface TopbarProps {
  isSidebarOpen?: boolean;
  onToggleSidebar: () => void;
}

function getInitials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return 'U';
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return `${parts[0][0]}${parts[parts.length - 1][0]}`.toUpperCase();
}

export function Topbar({ isSidebarOpen = false, onToggleSidebar }: TopbarProps) {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  const [isAccountMenuOpen, setIsAccountMenuOpen] = useState(false);
  const accountRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!isAccountMenuOpen) return;
    const handlePointerDown = (event: MouseEvent) => {
      if (
        accountRef.current &&
        !accountRef.current.contains(event.target as Node)
      ) {
        setIsAccountMenuOpen(false);
      }
    };
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setIsAccountMenuOpen(false);
    };
    document.addEventListener('mousedown', handlePointerDown);
    document.addEventListener('keydown', handleKeyDown);
    return () => {
      document.removeEventListener('mousedown', handlePointerDown);
      document.removeEventListener('keydown', handleKeyDown);
    };
  }, [isAccountMenuOpen]);

  const handleLogout = async () => {
    setIsAccountMenuOpen(false);
    await logout();
    navigate('/login', { replace: true });
  };

  return (
    <header className="cs-topbar">
      <div className="cs-topbar__left">
        <Button
          variant="ghost"
          size="sm"
          className="cs-topbar__menu-btn"
          onClick={onToggleSidebar}
          aria-label="Toggle navigation menu"
          aria-expanded={isSidebarOpen}
          aria-controls="cs-primary-sidebar"
        >
          Menu
        </Button>
        {env.useMockData && (
          <span className="demo-badge" title="VITE_USE_MOCK_DATA=true">
            Demo Mode
          </span>
        )}
      </div>

      <div className="cs-topbar__right">
        {user && (
          <Link to="/profile" className="cs-topbar__user" aria-label="View profile">
            <span className="cs-avatar" aria-hidden="true">
              {getInitials(user.display_name)}
            </span>
            <span>{user.display_name}</span>
          </Link>
        )}
        <div className="cs-topbar__account" ref={accountRef}>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => setIsAccountMenuOpen((open) => !open)}
            aria-label="Account menu"
            aria-haspopup="menu"
            aria-expanded={isAccountMenuOpen}
          >
            Account
          </Button>
          {isAccountMenuOpen && (
            <div role="menu" aria-label="Account menu" className="cs-account-menu">
              <Link
                to="/profile"
                role="menuitem"
                className="cs-account-menu__item"
                onClick={() => setIsAccountMenuOpen(false)}
              >
                Profile
              </Link>
              <button
                type="button"
                role="menuitem"
                className="cs-account-menu__item"
                onClick={handleLogout}
              >
                Sign out
              </button>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}
