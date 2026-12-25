import { NavLink } from 'react-router-dom';
import { env } from '../../config/env';

interface NavItem {
  label: string;
  to: string;
  ownerTag?: string;
}

const CORE_LINKS: NavItem[] = [
  { label: 'Dashboard', to: '/dashboard' },
  { label: 'Profile', to: '/profile' },
];

const CONTENT_LINKS: NavItem[] = [
  { label: 'Subjects', to: '/subjects', ownerTag: 'T2' },
];

const LEARNING_LINKS: NavItem[] = [
  { label: 'AI Tutor', to: '/tutor', ownerTag: 'T3' },
  { label: 'Quizzes', to: '/quizzes', ownerTag: 'T3' },
  { label: 'Flashcards', to: '/flashcards', ownerTag: 'T3' },
  { label: 'Revision Planner', to: '/revision', ownerTag: 'T3' },
  { label: 'Analytics', to: '/analytics', ownerTag: 'T3' },
];

export interface SidebarProps {
  isOpen: boolean;
  onNavigate?: () => void;
}

export function Sidebar({ isOpen, onNavigate }: SidebarProps) {
  const renderSection = (heading: string, items: NavItem[]) => (
    <div className="cs-nav__section">
      <div className="cs-nav__label">{heading}</div>
      <ul className="cs-nav__list">
        {items.map((item) => (
          <li key={item.to}>
            <NavLink
              to={item.to}
              onClick={onNavigate}
              className={({ isActive }) =>
                ['cs-nav__link', isActive ? 'cs-nav__link--active' : '']
                  .filter(Boolean)
                  .join(' ')
              }
            >
              <span>{item.label}</span>
              {item.ownerTag && (
                <span
                  className="cs-nav__owner-tag"
                  title={`Owned by Teammate ${item.ownerTag.slice(1)}`}
                >
                  {item.ownerTag}
                </span>
              )}
            </NavLink>
          </li>
        ))}
      </ul>
    </div>
  );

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
        {renderSection('Overview', CORE_LINKS)}
        {renderSection('Course Content', CONTENT_LINKS)}
        {renderSection('AI Practice & Progress', LEARNING_LINKS)}
      </nav>

      <div className="cs-sidebar__footer">
        <div className="cs-field__hint">
          {env.useMockData
            ? 'Mock mode enabled. Demo data is labelled.'
            : 'Connected to configured API base URL.'}
        </div>
      </div>
    </aside>
  );
}
