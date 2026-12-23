import { useEffect, useState } from 'react';
import { api, getStoredToken, setStoredToken } from './api.js';
import AuthPage from './AuthPage.jsx';
import BookingPage from './BookingPage.jsx';
import './App.css';

export default function App() {
  const [user, setUser] = useState(null);
  const [checking, setChecking] = useState(true);

  useEffect(() => {
    const token = getStoredToken();
    if (!token) {
      setChecking(false);
      return;
    }
    api
      .me()
      .then((me) => setUser(me))
      .catch(() => {
        setStoredToken('');
        setUser(null);
      })
      .finally(() => setChecking(false));
  }, []);

  async function handleLogout() {
    try {
      await api.logout();
    } catch {
      // Clear client session even if token already expired
    }
    setStoredToken('');
    setUser(null);
  }

  if (checking) {
    return (
      <div className="auth-shell">
        <div className="panel-meta">Checking session...</div>
      </div>
    );
  }

  if (!user) {
    return <AuthPage onAuthenticated={setUser} />;
  }

  return <BookingPage user={user} onLogout={handleLogout} />;
}
