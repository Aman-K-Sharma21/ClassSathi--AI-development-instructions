import { useEffect, useState, type ReactNode } from 'react';
import { Outlet } from 'react-router-dom';
import { env } from '../../config/env';
import { Sidebar } from './Sidebar';
import { Topbar } from './Topbar';

export interface AppShellProps {
  children?: ReactNode;
}

export function AppShell({ children }: AppShellProps) {
  const [sidebarOpen, setSidebarOpen] = useState(false);

  const closeSidebar = () => setSidebarOpen(false);
  const toggleSidebar = () => setSidebarOpen((prev) => !prev);

  useEffect(() => {
    if (!sidebarOpen) {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        setSidebarOpen(false);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [sidebarOpen]);

  return (
    <div className="cs-shell">
      <div
        className={['cs-sidebar-backdrop', sidebarOpen ? 'cs-sidebar-backdrop--open' : '']
          .filter(Boolean)
          .join(' ')}
        onClick={closeSidebar}
        aria-hidden="true"
      />

      <Sidebar isOpen={sidebarOpen} onNavigate={closeSidebar} />

      <div className="cs-shell__main">
        <Topbar isSidebarOpen={sidebarOpen} onToggleSidebar={toggleSidebar} />

        <main className="cs-shell__content">
          {env.useMockData && (
            <div className="demo-banner" role="note">
              <span>
                <strong>Demo mode active:</strong> Displaying mock data for UI preview
                (<span className="cs-code">VITE_USE_MOCK_DATA=true</span>). Real backend
                responses are not connected yet.
              </span>
            </div>
          )}
          {children ?? <Outlet />}
        </main>
      </div>
    </div>
  );
}
