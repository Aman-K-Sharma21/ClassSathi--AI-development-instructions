import { useState, type FormEvent } from 'react';
import { Link, Navigate, useNavigate } from 'react-router-dom';
import { Button, Card, Input, LoadingState } from '../../../components/shared';
import { env } from '../../../config/env';
import { useAuth } from '../../../context/AuthContext';
import { ApiError } from '../../../services/apiClient';

function detectTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC';
  } catch {
    return 'UTC';
  }
}

export function RegisterPage() {
  const { isAuthenticated, isInitializing, register } = useAuth();
  const navigate = useNavigate();

  const [displayName, setDisplayName] = useState('');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [timezone, setTimezone] = useState(detectTimezone);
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
    return <Navigate to="/dashboard" replace />;
  }

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setFormError(null);
    setFieldErrors({});

    const nextFieldErrors: Record<string, string> = {};
    if (!displayName.trim()) {
      nextFieldErrors.display_name = 'Display name is required.';
    }
    if (!email.trim()) {
      nextFieldErrors.email = 'Email address is required.';
    }
    if (!password) {
      nextFieldErrors.password = 'Password is required.';
    }
    if (!confirmPassword) {
      nextFieldErrors.confirm_password = 'Confirm your password.';
    } else if (confirmPassword !== password) {
      nextFieldErrors.confirm_password = 'Passwords do not match.';
    }
    if (Object.keys(nextFieldErrors).length > 0) {
      setFieldErrors(nextFieldErrors);
      setFormError('Display name, email, and password are required.');
      return;
    }

    setIsSubmitting(true);
    try {
      await register({
        display_name: displayName.trim(),
        email: email.trim(),
        password,
        timezone: timezone.trim() || 'UTC',
      });
      navigate('/dashboard', { replace: true });
    } catch (err) {
      if (err instanceof ApiError) {
        setFormError(err.message);
        setFieldErrors(err.getFieldErrors());
      } else {
        setFormError('Unable to create your account right now. Please try again.');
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
          title="Create your account"
          subtitle="Set up your student workspace to organize lectures and revision."
          action={env.useMockData ? <span className="demo-badge">Demo Mode</span> : undefined}
        >
          {env.useMockData && (
            <div className="demo-banner" role="note">
              <span>
                Mock auth enabled. Account creation is simulated in memory for UI preview.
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
              id="register-name"
              label="Display name"
              type="text"
              name="display_name"
              autoComplete="name"
              placeholder="Sam K."
              value={displayName}
              onChange={(e) => setDisplayName(e.target.value)}
              error={fieldErrors.display_name}
              required
            />

            <Input
              id="register-email"
              label="Email"
              type="email"
              name="email"
              autoComplete="email"
              placeholder="sam@example.edu"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              error={fieldErrors.email}
              required
            />

            <Input
              id="register-password"
              label="Password"
              type="password"
              name="password"
              autoComplete="new-password"
              placeholder="Enter a strong passphrase"
              hint="Password policy is enforced by the backend."
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              error={fieldErrors.password}
              required
            />

            <Input
              id="register-confirm-password"
              label="Confirm password"
              type="password"
              name="confirm_password"
              autoComplete="new-password"
              placeholder="Re-enter your passphrase"
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              error={fieldErrors.confirm_password}
              required
            />

            <Input
              label="Timezone (IANA)"
              type="text"
              name="timezone"
              placeholder="Asia/Kolkata"
              hint="Used for date-only revision plans while timestamps remain UTC."
              value={timezone}
              onChange={(e) => setTimezone(e.target.value)}
              error={fieldErrors.timezone}
            />

            <Button type="submit" fullWidth isLoading={isSubmitting}>
              Create account
            </Button>
          </form>

          <p className="cs-auth-footer">
            Already have an account? <Link to="/login">Sign in</Link>
          </p>
        </Card>
      </div>
    </div>
  );
}
