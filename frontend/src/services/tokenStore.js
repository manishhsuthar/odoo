// Single place that owns session token storage, so every module agrees on the
// key names and a purge cannot miss one.
const ACCESS_KEY = 'token';
const REFRESH_KEY = 'refreshToken';
const USER_KEY = 'user';

export const getAccessToken = () => localStorage.getItem(ACCESS_KEY);
export const getRefreshToken = () => localStorage.getItem(REFRESH_KEY);

export const setTokens = ({ access, refresh }) => {
  if (access) localStorage.setItem(ACCESS_KEY, access);
  if (refresh) localStorage.setItem(REFRESH_KEY, refresh);
};

export const setUser = (user) => localStorage.setItem(USER_KEY, JSON.stringify(user));

export const getUser = () => {
  try {
    const raw = localStorage.getItem(USER_KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
};

// Clears every trace of the previous session. Per-user working data (KDS
// ticket state, POS carts and session logs) is purged too so the next person
// to sign in on a shared terminal cannot read it. The attendance ledger
// (`employee_logs`) is deliberately kept: it is a record across shifts.
export const clearSession = () => {
  [
    ACCESS_KEY,
    REFRESH_KEY,
    USER_KEY,
    'pos_session_logs',
    'kds_ticket_states',
    'pos_table_carts',
  ].forEach((key) => localStorage.removeItem(key));
  try {
    sessionStorage.clear();
  } catch {
    /* storage may be unavailable in private mode */
  }
};
