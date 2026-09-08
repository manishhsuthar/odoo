import { getAccessToken } from '../services/tokenStore';

// Builds an authenticated websocket URL for the backend.
//
// The browser WebSocket API cannot set an Authorization header on the
// handshake, so the access token is passed as a query parameter and validated
// by the server's JWTAuthMiddleware. Because query strings can end up in proxy
// and server access logs, access tokens are deliberately short-lived.
export const buildSocketUrl = (path) => {
  const token = getAccessToken();
  if (!token) return null; // No session yet: do not attempt to connect.

  const defaultBackendHost =
    window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1'
      ? 'http://localhost:8000'
      : window.location.origin;
  const baseUrl = import.meta.env.VITE_API_BASE_URL || defaultBackendHost;

  let host;
  let secure;
  try {
    const parsed = new URL(baseUrl);
    host = parsed.host;
    secure = parsed.protocol === 'https:';
  } catch {
    host = window.location.host;
    secure = window.location.protocol === 'https:';
  }

  const normalisedPath = path.startsWith('/') ? path : `/${path}`;
  return `${secure ? 'wss:' : 'ws:'}//${host}${normalisedPath}?token=${encodeURIComponent(token)}`;
};

export default buildSocketUrl;
