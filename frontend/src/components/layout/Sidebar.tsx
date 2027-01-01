import { NavLink } from 'react-router-dom';
import { navigationGroups, profileNavItem } from './navigation';

export interface SidebarProps {
  isOpen: boolean;
  onNavigate?: () => void;
}

export function Sidebar({ isOpen, onNavigate }: SidebarProps) {
  const linkClass = ({ isActive }: { isActive: boolean }) =>
    ['cs-nav__link', isActive ? 'cs-nav__link--active' : '']
      .filter(Boolean)
      .join(' ');

  return (
    <aside
      id="cs-primary-sidebar"
      className={['cs-sidebar', isOpen ? 'cs-sidebar--open' : ''].filter(Boolean).join(' ')}
      aria-label="Primary navigation"
    >
      <NavLink to="/dashboard" className="cs-sidebar__brand" onClick={onNavigate}>
        <span className="cs-brand-mark" aria-hidden="true">
          CS
        </span>
        <span>ClassSathi</span>
      </NavLink>

      <nav aria-label="Main menu">
        {navigationGroups.map((group) => (
          <div className="cs-nav__section" key={group.label}>
            <div className="cs-nav__label">{group.label}</div>
            <ul className="cs-nav__list">
              {group.items.map((item) => {
                const Icon = item.icon;
                return (
                  <li key={item.to}>
                    <NavLink
                      to={item.to}
                      end={item.end}
                      onClick={onNavigate}
                      className={linkClass}
                    >
                      <Icon className="cs-nav__icon" aria-hidden="true" />
                      <span>{item.label}</span>
                    </NavLink>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}

        <div className="cs-nav__section">
          <div className="cs-nav__label">Account</div>
          <ul className="cs-nav__list">
            <li>
              <NavLink
                to={profileNavItem.to}
                onClick={onNavigate}
                className={linkClass}
              >
                <profileNavItem.icon className="cs-nav__icon" aria-hidden="true" />
                <span>{profileNavItem.label}</span>
              </NavLink>
            </li>
          </ul>
        </div>
      </nav>

      <div className="cs-sidebar__footer">
        <div className="cs-field__hint">
          Your subjects, notes, and progress stay private to your account.
        </div>
      </div>
    </aside>
  );
}
