import axiosInstance from './axios';
import { getRefreshToken } from './tokenStore';

const authService = {
  login: async (email, password) => {
    const response = await axiosInstance.post('/api/auth/login/', { email, password });
    return response.data;
  },

  register: async (name, email, password, role = 'cashier') => {
    const response = await axiosInstance.post('/api/auth/register/', {
      full_name: name,
      email,
      password,
      role: role.toLowerCase(),
    });
    return response.data;
  },

  getCurrentUser: async () => {
    const response = await axiosInstance.get('/api/auth/me/');
    return response.data;
  },

  changePassword: async (currentPassword, newPassword) => {
    const response = await axiosInstance.post('/api/auth/password/', {
      current_password: currentPassword,
      new_password: newPassword,
    });
    return response.data;
  },

  // The server blacklists the refresh token, so it must be sent along.
  // Without it the "logged out" session stays mintable for days.
  logout: async () => {
    const response = await axiosInstance.post('/api/auth/logout/', {
      refresh: getRefreshToken(),
    });
    return response.data;
  },
};

export default authService;
