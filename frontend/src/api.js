const TOKEN_KEY = 'medislot_token';

export function getStoredToken() {
  return sessionStorage.getItem(TOKEN_KEY) || '';
}

export function setStoredToken(token) {
  if (token) {
    sessionStorage.setItem(TOKEN_KEY, token);
  } else {
    sessionStorage.removeItem(TOKEN_KEY);
  }
}

export function createIdempotencyKey() {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) {
    return crypto.randomUUID();
  }
  return `idem-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
}

async function request(path, { method = 'GET', body, token, headers = {} } = {}) {
  const activeToken = token !== undefined ? token : getStoredToken();
  const reqHeaders = {
    'Content-Type': 'application/json',
    ...headers,
  };
  if (activeToken) {
    reqHeaders.Authorization = `Bearer ${activeToken}`;
  }

  const response = await fetch(path, {
    method,
    headers: reqHeaders,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  let data = null;
  try {
    data = await response.json();
  } catch {
    data = null;
  }

  if (!response.ok) {
    const message =
      data?.error?.message ||
      (Array.isArray(data?.detail) ? data.detail[0]?.msg : data?.detail) ||
      `Request failed (${response.status})`;
    const error = new Error(message);
    error.status = response.status;
    error.code = data?.error?.code || 'HTTP_ERROR';
    throw error;
  }
  return data;
}

export const api = {
  register(payload) {
    return request('/api/auth/register', { method: 'POST', body: payload, token: '' });
  },
  login(payload) {
    return request('/api/auth/login', { method: 'POST', body: payload, token: '' });
  },
  logout() {
    return request('/api/auth/logout', { method: 'POST' });
  },
  me() {
    return request('/api/auth/me');
  },
  getFilters() {
    return request('/api/doctors/filters', { token: '' });
  },
  searchDoctors(params) {
    const qs = new URLSearchParams();
    Object.entries(params).forEach(([key, value]) => {
      if (value !== undefined && value !== null && value !== '' && value !== false) {
        qs.set(key, String(value));
      }
    });
    return request(`/api/doctors?${qs.toString()}`, { token: '' });
  },
  getDoctorSlots(doctorId, date) {
    return request(`/api/doctors/${doctorId}/slots?date=${encodeURIComponent(date)}`);
  },
  listBookings(status) {
    const qs = status ? `?status=${encodeURIComponent(status)}` : '';
    return request(`/api/bookings${qs}`);
  },
  bookSlot(payload, idempotencyKey) {
    return request('/api/bookings', {
      method: 'POST',
      body: payload,
      headers: idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : {},
    });
  },
  cancelBooking(bookingId, payload = {}) {
    return request(`/api/bookings/${bookingId}/cancel`, {
      method: 'POST',
      body: payload,
    });
  },
  rescheduleBooking(bookingId, payload) {
    return request(`/api/bookings/${bookingId}/reschedule`, {
      method: 'POST',
      body: payload,
    });
  },
  getBookingEvents(bookingId) {
    return request(`/api/bookings/${bookingId}/events`);
  },
};
