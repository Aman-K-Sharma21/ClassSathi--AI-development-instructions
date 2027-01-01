import { Loader2, RefreshCw, WifiOff } from 'lucide-react';
import { Navigate, Outlet, useLocation } from 'react-router-dom';
import { Button } from '@/components/ui/button';
import { useAuth } from '../AuthContext';
import { getRedirectTarget } from '../utils';

function SessionLoadingScreen() {
  return (
    <div
      role="status"
      aria-live="polite"
      className="flex min-h-dvh flex-col items-center justify-center gap-3 bg-background px-4 text-center text-foreground"
    >
      <Loader2 className="size-6 animate-spin text-primary" aria-hidden="true" />
      <p className="text-sm font-medium text-foreground">Checking your session…</p>
      <p className="text-xs text-muted-foreground">
        This takes a moment while we restore your workspace.
      </p>
    </div>
  );
}

function SessionUnavailableScreen() {
  const { authError, retrySessionRestore } = useAuth();

  return (
    <div
      role="alert"
      className="flex min-h-dvh items-center justify-center bg-background px-4 py-10 text-foreground"
    >
      <div className="w-full max-w-md rounded-2xl border border-border bg-card p-6 text-center shadow-card sm:p-8">
        <div className="mx-auto flex size-12 items-center justify-center rounded-2xl bg-secondary text-secondary-foreground">
          <WifiOff className="size-5" aria-hidden="true" />
        </div>
        <p className="mt-5 text-[11px] font-semibold uppercase tracking-[0.16em] text-primary">
          Connection issue
        </p>
        <h1 className="mt-2 text-balance text-xl font-semibold tracking-[-0.02em]">
          We can’t check your session right now
        </h1>
        <p className="mt-2 text-pretty text-sm leading-6 text-muted-foreground">
          The authentication service is temporarily unavailable. You have not
          been signed out. Try again in a moment.
        </p>
        {authError ? (
          <p className="mt-3 rounded-xl border border-border/70 bg-muted/35 px-3.5 py-2.5 text-xs leading-5 text-muted-foreground">
            {authError}
          </p>
        ) : null}
        <Button type="button" className="mt-6" onClick={retrySessionRestore}>
          <RefreshCw aria-hidden="true" />
          Try again
        </Button>
      </div>
    </div>
  );
}

export function ProtectedRoute() {
  const { status } = useAuth();
  const location = useLocation();

  if (status === 'loading') {
    return <SessionLoadingScreen />;
  }

  if (status === 'unavailable') {
    return <SessionUnavailableScreen />;
  }

  if (status === 'unauthenticated') {
    return <Navigate to="/login" replace state={{ from: location }} />;
  }

  return <Outlet />;
}

export function PublicOnlyRoute() {
  const { status } = useAuth();
  const location = useLocation();

  if (status === 'loading') {
    return <SessionLoadingScreen />;
  }

  if (status === 'unavailable') {
    return <SessionUnavailableScreen />;
  }

  if (status === 'authenticated') {
    return (
      <Navigate
        to={getRedirectTarget(location.state) ?? '/dashboard'}
        replace
      />
    );
  }

  return <Outlet />;
}
