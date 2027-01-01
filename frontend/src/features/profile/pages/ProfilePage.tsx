import { useEffect, useState, type FormEvent } from 'react';
import {
  Button,
  Card,
  EmptyState,
  ErrorState,
  Input,
  LoadingState,
  PageHeader,
} from '../../../components/shared';
import { env } from '../../../config/env';
import { useAuth } from '../../../context/AuthContext';
import { ApiError } from '../../../services/apiClient';

export function ProfilePage() {
  const { user, reloadProfile, updateProfile } = useAuth();

  const [displayName, setDisplayName] = useState(user?.display_name ?? '');
  const [timezone, setTimezone] = useState(user?.timezone ?? 'UTC');
  const [isLoadingProfile, setIsLoadingProfile] = useState(false);
  const [loadError, setLoadError] = useState<ApiError | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  useEffect(() => {
    setDisplayName(user?.display_name ?? '');
    setTimezone(user?.timezone ?? 'UTC');
  }, [user?.display_name, user?.timezone]);

  if (!user) {
    return (
      <EmptyState
        title="No profile loaded"
        message="Sign in to view and update your ClassSathi profile settings."
      />
    );
  }

  const handleReload = async () => {
    setLoadError(null);
    setIsLoadingProfile(true);
    try {
      await reloadProfile();
    } catch (err) {
      if (err instanceof ApiError) {
        setLoadError(err);
      } else {
        setLoadError(
          new ApiError(0, {
            code: 'request_failed',
            message: 'Unable to reload profile right now.',
          }),
        );
      }
    } finally {
      setIsLoadingProfile(false);
    }
  };

  const handleSubmit = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setError(null);
    setFieldErrors({});
    setSuccessMessage(null);

    if (!displayName.trim()) {
      setFieldErrors({ display_name: 'Display name cannot be empty.' });
      setError('Display name cannot be empty.');
      return;
    }

    setIsSaving(true);
    try {
      await updateProfile({
        display_name: displayName.trim(),
        timezone: timezone.trim() || 'UTC',
      });
      setSuccessMessage(
        env.useMockData
          ? 'Profile updated in mock demo state (not saved to a backend).'
          : 'Profile updated successfully.',
      );
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
        setFieldErrors(err.getFieldErrors());
      } else {
        setError('Unable to update profile. Please try again.');
      }
    } finally {
      setIsSaving(false);
    }
  };

  return (
    <div>
      <PageHeader
        title={user.display_name}
        description="View your account details and edit your display name or timezone."
        actions={
          <Button
            variant="secondary"
            size="sm"
            onClick={handleReload}
            isLoading={isLoadingProfile}
          >
            Refresh profile
          </Button>
        }
      />

      {isLoadingProfile ? (
        <Card>
          <LoadingState message="Refreshing profile…" />
        </Card>
      ) : loadError ? (
        <Card>
          <ErrorState
            title="Could not refresh profile"
            message={loadError.message}
            requestId={loadError.requestId}
            onRetry={handleReload}
          />
        </Card>
      ) : (
        <div className="cs-grid cs-grid--cols-2">
          <Card
            title="Account information"
            subtitle="Matches GET /api/v1/users/me"
            action={env.useMockData ? <span className="demo-badge">Mock Data</span> : undefined}
          >
            <div className="cs-meta-row">
              <span className="cs-meta-row__label">User ID</span>
              <span className="cs-meta-row__value">
                <span className="cs-code">{user.id}</span>
              </span>
            </div>
            <div className="cs-meta-row">
              <span className="cs-meta-row__label">Email</span>
              <span className="cs-meta-row__value">{user.email}</span>
            </div>
            <div className="cs-meta-row">
              <span className="cs-meta-row__label">Display name</span>
              <span className="cs-meta-row__value">{user.display_name}</span>
            </div>
            <div className="cs-meta-row">
              <span className="cs-meta-row__label">Timezone</span>
              <span className="cs-meta-row__value">{user.timezone}</span>
            </div>
            {user.created_at && (
              <div className="cs-meta-row">
                <span className="cs-meta-row__label">Created</span>
                <span className="cs-meta-row__value">{user.created_at}</span>
              </div>
            )}
          </Card>

          <Card
            title="Edit preferences"
            subtitle="Matches PATCH /api/v1/users/me (email/password changes are separate future flows)."
          >
            <form className="cs-auth-form" onSubmit={handleSubmit} noValidate>
              {error && (
                <div className="cs-alert cs-alert--error" role="alert">
                  {error}
                </div>
              )}
              {successMessage && (
                <div className="cs-alert cs-alert--success" role="status">
                  {successMessage}
                </div>
              )}

              <Input
                label="Display name"
                type="text"
                name="display_name"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
                error={fieldErrors.display_name}
                required
              />

              <Input
                label="Timezone (IANA)"
                type="text"
                name="timezone"
                value={timezone}
                onChange={(e) => setTimezone(e.target.value)}
                hint="Example: Asia/Kolkata, UTC, America/New_York"
                error={fieldErrors.timezone}
                required
              />

              <Button type="submit" isLoading={isSaving}>
                Save changes
              </Button>
            </form>
          </Card>
        </div>
      )}
    </div>
  );
}
