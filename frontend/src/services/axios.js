import axios from 'axios';
import {
  clearSession,
  getAccessToken,
  getRefreshToken,
  setTokens,
} from './tokenStore';

const baseURL = import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000';

const axiosInstance = axios.create({
  baseURL,
  timeout: 10000,
  headers: {
    'Content-Type': 'application/json',
  },
});

axiosInstance.interceptors.request.use(
  (config) => {
    const token = getAccessToken();
    if (token) {
      config.headers.Authorization = `Bearer ${token}`;
    }
    return config;
  },
  (error) => Promise.reject(error)
);

const redirectToLogin = () => {
  clearSession();
  if (window.location.pathname !== '/login') {
    window.location.href = '/login';
  }
};

// Access tokens are short lived, so a 401 usually just means "refresh me".
// A single in-flight refresh is shared by every queued request; without this,
// a screen that fires several requests at once would spend its one-use
// rotating refresh token multiple times and log the user out.
let refreshPromise = null;

const refreshAccessToken = () => {
  if (refreshPromise) return refreshPromise;

  const refresh = getRefreshToken();
  if (!refresh) return Promise.reject(new Error('No refresh token'));

  // A bare axios call: the instance's interceptors would recurse on failure.
  refreshPromise = axios
    .post(`${baseURL}/api/auth/token/refresh/`, { refresh })
    .then((response) => {
      const { access, refresh: rotatedRefresh } = response.data;
      if (!access) throw new Error('No access token in refresh response');
      setTokens({ access, refresh: rotatedRefresh });
      return access;
    })
    .finally(() => {
      refreshPromise = null;
    });

  return refreshPromise;
};

axiosInstance.interceptors.response.use(
  (response) => response,
  async (error) => {
    const { response, config } = error;

    if (!response || response.status !== 401 || !config || config._retried) {
      return Promise.reject(error);
    }

    // Never try to refresh the auth endpoints themselves.
    const url = config.url || '';
    if (url.includes('/api/auth/login/') || url.includes('/api/auth/token/refresh/')) {
      redirectToLogin();
      return Promise.reject(error);
    }

    config._retried = true;
    try {
      const access = await refreshAccessToken();
      config.headers = { ...config.headers, Authorization: `Bearer ${access}` };
      return axiosInstance(config);
    } catch (refreshError) {
      redirectToLogin();
      return Promise.reject(refreshError);
    }
  }
);

export default axiosInstance;
