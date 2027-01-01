import { useCallback, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../AuthContext';

export function useSignOut() {
  const { logout } = useAuth();
  const navigate = useNavigate();
  const [isPending, setIsPending] = useState(false);

  const signOut = useCallback(async () => {
    if (isPending) {
      return;
    }

    setIsPending(true);

    try {
      const { warning } = await logout();
      navigate('/login', {
        replace: true,
        state: warning ? { logoutWarning: warning } : undefined,
      });
    } finally {
      setIsPending(false);
    }
  }, [isPending, logout, navigate]);

  return { signOut, isPending };
}
