import React, { createContext, useState, useEffect, useCallback, useMemo } from 'react';
import authAPI from '../services/authService';
import {
  clearSession,
  getAccessToken,
  setTokens,
  setUser as persistUser,
} from '../services/tokenStore';
import store from '../store/store';
import { loginSuccess, logoutSuccess } from '../features/auth/authSlice';

export const AuthContext = createContext(null);

const toUserInfo = (userData) => ({
  id: userData.id,
  email: userData.email,
  name: userData.full_name,
  role: userData.role,
});

// Local attendance ledger, shown on the Employees and POS screens. Kept in
// localStorage across sessions on purpose; capped so a long-lived terminal
// cannot grow it without bound.
const MAX_SHIFT_LOGS = 500;

const readShiftLogs = () => {
  try {
    const raw = localStorage.getItem('employee_logs');
    const parsed = raw ? JSON.parse(raw) : [];
    return Array.isArray(parsed) ? parsed : [];
  } catch {
    return [];
  }
};

const writeShiftLogs = (logs) => {
  try {
    localStorage.setItem('employee_logs', JSON.stringify(logs.slice(0, MAX_SHIFT_LOGS)));
  } catch (e) {
    console.error('Failed to persist shift logs:', e);
  }
};

const openShift = (userData) => {
  const logs = readShiftLogs();
  // Close any shift left open for this person by an earlier crash or tab close.
  logs.forEach((log) => {
    if (log.employeeEmail === userData.email && !log.logoutTime) {
      log.logoutTime = new Date().toISOString();
    }
  });
  logs.unshift({
    id: `log_${Date.now()}`,
    employeeEmail: userData.email,
    employeeName: userData.full_name,
    role: userData.role,
    loginTime: new Date().toISOString(),
    logoutTime: null,
  });
  writeShiftLogs(logs);
};

const closeShift = (email) => {
  const logs = readShiftLogs();
  const active = logs.findIndex((log) => log.employeeEmail === email && !log.logoutTime);
  if (active !== -1) {
    logs[active].logoutTime = new Date().toISOString();
    writeShiftLogs(logs);
  }
};

export const AuthProvider = ({ children }) => {
  const [user, setUser] = useState(null);
  const [token, setToken] = useState(null);
  const [loading, setLoading] = useState(true);

  const clearSessionState = useCallback(() => {
    setUser(null);
    setToken(null);
    clearSession();
    try {
      store.dispatch(logoutSuccess());
    } catch (e) {
      console.error('Failed to dispatch logout to store:', e);
    }
  }, []);

  const adoptSession = useCallback((userData, accessToken) => {
    const userInfo = toUserInfo(userData);
    setUser(userInfo);
    setToken(accessToken);
    persistUser(userInfo);
    try {
      store.dispatch(loginSuccess({ user: userInfo, token: accessToken }));
    } catch (e) {
      console.error('Failed to dispatch loginSuccess:', e);
    }
    return userInfo;
  }, []);

  useEffect(() => {
    let cancelled = false;

    const verifySession = async () => {
      const storedToken = getAccessToken();
      if (!storedToken) {
        clearSessionState();
        if (!cancelled) setLoading(false);
        return;
      }

      try {
        // Never trust the cached user blob: the role that gates every route
        // comes from the server on each boot. The axios interceptor
        // transparently refreshes an expired access token here.
        const userData = await authAPI.getCurrentUser();
        if (cancelled) return;
        if (userData?.id && userData?.role) {
          // Re-read: the interceptor may have rotated the token mid-flight.
          adoptSession(userData, getAccessToken());
        } else {
          clearSessionState();
        }
      } catch {
        if (!cancelled) clearSessionState();
      } finally {
        if (!cancelled) setLoading(false);
      }
    };

    verifySession();
    return () => {
      cancelled = true;
    };
  }, [clearSessionState, adoptSession]);

  const login = useCallback(
    async (email, password) => {
      // Purge anything left by a previous user on this terminal first.
      clearSessionState();

      try {
        const data = await authAPI.login(email, password);
        if (!data?.access) {
          throw new Error('No access token returned from server');
        }
        // Both tokens must be stored: without the refresh token the session
        // dies as soon as the short-lived access token expires.
        setTokens({ access: data.access, refresh: data.refresh });

        const userData = await authAPI.getCurrentUser();
        const userInfo = adoptSession(userData, data.access);
        if (userInfo.role !== 'admin') {
          openShift(userData);
        }
        return { success: true, role: userInfo.role };
      } catch (err) {
        clearSessionState();
        const message =
          err.response?.data?.detail ||
          err.response?.data?.message ||
          'Invalid email or password';
        return { success: false, error: message };
      }
    },
    [clearSessionState, adoptSession]
  );

  const registerEmployee = useCallback(async (name, email, password, role = 'cashier') => {
    try {
      const created = await authAPI.register(name, email, password, role);
      return { success: true, employee: created };
    } catch (err) {
      const data = err.response?.data;
      const message =
        data?.detail ||
        data?.message ||
        (data?.password && [].concat(data.password).join(' ')) ||
        (data?.email && [].concat(data.email).join(' ')) ||
        'Failed to register employee';
      return { success: false, error: message };
    }
  }, []);

  const logout = useCallback(async () => {
    if (user && user.role !== 'admin') {
      closeShift(user.email);
    }
    try {
      await authAPI.logout();
    } catch {
      // Server-side blacklisting is best effort; local state is cleared either way.
    }
    clearSessionState();
  }, [clearSessionState, user]);

  const value = useMemo(
    () => ({
      user,
      token,
      loading,
      login,
      registerEmployee,
      logout,
      isAuthenticated: !!(user && token),
    }),
    [user, token, loading, login, registerEmployee, logout]
  );

  return (
    <AuthContext.Provider value={value}>
      {!loading && children}
    </AuthContext.Provider>
  );
};
