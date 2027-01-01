import { useState, type FormEvent } from 'react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { Button, Card, Input, LoadingState } from '../../../components/shared';
import { env } from '../../../config/env';
import { useAuth } from '../../../context/AuthContext';
import { ApiError } from '../../../services/apiClient';

interface LocationState {
  from?: { pathname?: string };
}

export function LoginPage() {
  const { isAuthenticated, isInitializing, login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const redirectTo = (location.state as LocationState | null)?.from?.pathname ?? '/dashboard';

  const [email, setEmail] = useState(env.useMockData ? 'sam@example.edu' : '');
  const [password, setPassword] = useState(env.useMockData ? 'demo-passphrase' : '');
  const [formError, setFormError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [isSubmitting, setIsSubmitting] = useState(false);

  if (isInitializing) {
    return (
      <div className="cs-auth-layout">
        <LoadingState message="Checking session…" />
      </div>
    );
  }

  if (isAuthenticated) {
    return <Navigate to={redirectTo} replace />;
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setFormError(null);
    setFieldErrors({});

    const nextFieldErrors: Record<string, string> = {};
    if (!email.trim()) {
      nextFieldErrors.email = 'Email address is required.';
    }
    if (!password) {
      nextFieldErrors.password = 'Password is required.';
    }
    if (Object.keys(nextFieldErrors).length > 0) {
      setFieldErrors(nextFieldErrors);
      setFormError('Please enter both your email address and password.');
      return;
    }

    setIsSubmitting(true);
    try {
      await login({ email: email.trim(), password });
      navigate(redirectTo, { replace: true });
    } catch (err) {
      if (err instanceof ApiError) {
        setFormError(err.message);
        setFieldErrors(err.getFieldErrors());
      } else {
        setFormError('Unable to sign in right now. Please try again.');
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="cs-auth-layout">
      <div className="cs-auth-card">
        <div className="cs-auth-brand">
          <span className="cs-brand-mark" aria-hidden="true">
            CS
          </span>
          <span>ClassSathi</span>
        </div>

        <Card
          title="Sign in"
          subtitle="Access your subjects, lecture notes, AI tutor, and quizzes."
          action={env.useMockData ? <span className="demo-badge">Demo Mode</span> : undefined}
        >
          {env.useMockData && (
            <div className="demo-banner" role="note">
              <span>
                Mock auth enabled. Submit any email and password to preview the app shell.
              </span>
            </div>
          )}

          <form className="cs-auth-form" onSubmit={handleSubmit} noValidate>
            {formError && (
              <div className="cs-alert cs-alert--error" role="alert">
                {formError}
              </div>
            )}

            <Input
              id="login-email"
              label="Email"
              type="email"
              name="email"
              autoComplete="email"
              placeholder="you@example.edu"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              error={fieldErrors.email}
              required
            />

            <Input
              id="login-password"
              label="Password"
              type="password"
              name="password"
              autoComplete="current-password"
              placeholder="Enter your password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              error={fieldErrors.password}
              required
            />

            <Button type="submit" fullWidth isLoading={isSubmitting}>
              Sign in
            </Button>
          </form>

          <p className="cs-auth-footer">
            New to ClassSathi? <Link to="/register">Create an account</Link>
          </p>
        </Card>
      </div>
    </div>
  );
}
