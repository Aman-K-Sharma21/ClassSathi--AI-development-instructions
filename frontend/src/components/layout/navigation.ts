import {
  BarChart3,
  BookOpen,
  CalendarDays,
  Layers,
  LayoutDashboard,
  Library,
  ListChecks,
  MessageCircle,
  Target,
  UserRound,
} from 'lucide-react';
import type { LucideIcon } from 'lucide-react';

export interface NavItem {
  label: string;
  to: string;
  icon: LucideIcon;
  end?: boolean;
}

export interface NavGroup {
  label: string;
  items: NavItem[];
}

export const navigationGroups: NavGroup[] = [
  {
    label: 'Learn',
    items: [
      {
        label: 'Dashboard',
        to: '/dashboard',
        icon: LayoutDashboard,
        end: true,
      },
      { label: 'My Subjects', to: '/subjects', icon: Library },
      { label: 'Lecture Studio', to: '/lectures', icon: BookOpen },
    ],
  },
  {
    label: 'AI Learning',
    items: [
      { label: 'AI Tutor', to: '/tutor', icon: MessageCircle },
      { label: 'Quizzes', to: '/quizzes', icon: ListChecks },
      { label: 'Flashcards', to: '/flashcards', icon: Layers },
    ],
  },
  {
    label: 'Improve',
    items: [
      { label: 'Learning Gaps', to: '/learning-gaps', icon: Target },
      { label: 'Revision Planner', to: '/revision', icon: CalendarDays },
      { label: 'Analytics', to: '/analytics', icon: BarChart3 },
    ],
  },
];

export const profileNavItem: NavItem = {
  label: 'Account & profile',
  to: '/profile',
  icon: UserRound,
};

const pageTitleRules: Array<[RegExp, string]> = [
  [/^\/dashboard(?:\/|$)/, 'Dashboard'],
  [/^\/subjects\/[^/]+\/lectures(?:\/|$)/, 'Subject Lectures'],
  [/^\/subjects(?:\/|$)/, 'My Subjects'],
  [/^\/lectures\/[^/]+\/notes(?:\/|$)/, 'Lecture Notes'],
  [/^\/lectures\/[^/]+(?:\/|$)/, 'Lecture Workspace'],
  [/^\/lectures(?:\/|$)/, 'Lecture Studio'],
  [/^\/tutor(?:\/|$)/, 'AI Tutor'],
  [/^\/quizzes(?:\/|$)/, 'Quizzes'],
  [/^\/flashcards(?:\/|$)/, 'Flashcards'],
  [/^\/learning-gaps(?:\/|$)/, 'Learning Gaps'],
  [/^\/revision(?:\/|$)/, 'Revision Planner'],
  [/^\/analytics(?:\/|$)/, 'Analytics'],
  [/^\/profile(?:\/|$)/, 'Account & Profile'],
];

export function getPageTitle(pathname: string): string {
  const match = pageTitleRules.find(([pattern]) => pattern.test(pathname));
  return match ? match[1] : 'ClassSathi';
}
