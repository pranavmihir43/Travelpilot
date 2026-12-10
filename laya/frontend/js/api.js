/**
 * HTTP API client wrapper for Laya FastAPI Backend (with Bearer auth).
 */
window.LayaAPI = (function () {
  const BASE = "";
  const TOKEN_KEY = "tp_auth_token";

  function getToken() {
    return localStorage.getItem(TOKEN_KEY) || "";
  }

  function setToken(token) {
    if (token) {
      localStorage.setItem(TOKEN_KEY, token);
    } else {
      localStorage.removeItem(TOKEN_KEY);
    }
  }

  async function request(path, options = {}) {
    const token = getToken();
    const headers = {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
      ...(options.headers || {}),
    };
    const res = await fetch(`${BASE}${path}`, {
      ...options,
      headers,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const msg =
        data.message ||
        (Array.isArray(data.detail)
          ? data.detail.map((d) => d.msg || String(d)).join("; ")
          : data.detail) ||
        `Request failed (${res.status})`;
      const err = new Error(msg);
      err.status = res.status;
      throw err;
    }
    return data;
  }

  function qs(params) {
    const search = new URLSearchParams();
    Object.entries(params || {}).forEach(([k, v]) => {
      if (v !== undefined && v !== null && String(v).trim() !== "") {
        search.set(k, String(v).trim());
      }
    });
    return search.toString();
  }

  return {
    getToken,
    setToken,
    health: () => request("/api/health"),

    // Auth
    register: (payload) =>
      request("/api/auth/register", { method: "POST", body: JSON.stringify(payload) }),
    login: (payload) =>
      request("/api/auth/login", { method: "POST", body: JSON.stringify(payload) }),
    me: () => request("/api/auth/me"),
    updateProfile: (payload) =>
      request("/api/auth/profile", { method: "PATCH", body: JSON.stringify(payload) }),
    logout: () => request("/api/auth/logout", { method: "POST" }),

    // Discovery helpers
    suggestPlaces: (q, limit = 6) =>
      request(`/api/places/suggest?${qs({ q, limit })}`),
    discoverPlaces: (params) =>
      request(`/api/places/discover?${qs(params)}`),
    askPlaces: (payload) =>
      request("/api/places/ask", { method: "POST", body: JSON.stringify(payload) }),
    getCurrencyRates: (base = "USD") =>
      request(`/api/currency/rates?${qs({ base })}`),
    searchFares: (payload) => request("/api/fares/search", { method: "POST", body: JSON.stringify(payload) }),
    resolveAirports: (q) => request(`/api/fares/airports?${qs({ q })}`),
    resolveFareOrigin: (lat, lon) => request(`/api/fares/resolve-origin?${qs({ lat, lon })}`),
    searchHotels: (params) => request(`/api/search/hotels?${qs({ ...params, user_id: params?.user_id, persist: true })}`),
    searchPlaces: (params) => request(`/api/search/places?${qs({ ...params, user_id: params?.user_id })}`),
    searchRestaurants: (params) => request(`/api/search/restaurants?${qs({ ...params, user_id: params?.user_id })}`),
    getHiddenGems: (params) => request(`/api/discovery/hidden-gems?${qs(params)}`),
    getWeather: (params) => request(`/api/weather?${qs(params)}`),

    // AI Tourist Guide & Feasibility
    checkFeasibility: (payload) =>
      request("/api/budget/feasibility", { method: "POST", body: JSON.stringify(payload) }),
    planGuidedTrip: (payload) =>
      request("/api/agent/plan", { method: "POST", body: JSON.stringify(payload) }),
    getTripBookings: (tripId, userId) =>
      request(`/api/trips/${encodeURIComponent(tripId)}/bookings?${qs({ user_id: userId })}`),
    approveTripBookings: (tripId, payload) =>
      request(`/api/trips/${encodeURIComponent(tripId)}/bookings/approve`, {
        method: "POST",
        body: JSON.stringify(payload),
      }),
    confirmTripBooking: (tripId, bookingId, payload) =>
      request(`/api/trips/${encodeURIComponent(tripId)}/bookings/${encodeURIComponent(bookingId)}/confirm`, {
        method: "POST",
        body: JSON.stringify(payload),
      }),
    chatWithGuide: (payload) =>
      request("/api/agent/chat", { method: "POST", body: JSON.stringify(payload) }),
    interpretVoiceCommand: (message, context = {}) =>
      request("/api/agent/interpret", { method: "POST", body: JSON.stringify({ message, context }) }),
    executeVoiceCommand: (payload) =>
      request("/api/agent/voice-command", { method: "POST", body: JSON.stringify(payload) }),
    getVoiceLanguages: () => request("/api/agent/voice-languages"),
    synthesizeVoiceTTS: (payload) =>
      request("/api/agent/tts", { method: "POST", body: JSON.stringify(payload) }),
    voiceStatus: () => request("/api/agent/voice-status"),
    loadTripGuide: (tripId, userId) =>
      request(`/api/agent/trips/${encodeURIComponent(tripId)}/guide?${qs({ user_id: userId })}`),

    // Preferences, Trips & History
    getPreferences: (userId) => request(`/api/preferences/${encodeURIComponent(userId)}`),
    savePreferences: (payload) =>
      request("/api/preferences", { method: "PUT", body: JSON.stringify(payload) }),
    getSearchHistory: (params) => request(`/api/search/history?${qs(params)}`),
    listTrips: (params) => request(`/api/trips?${qs(params)}`),
    updateTrip: (tripId, payload) =>
      request(`/api/trips/${encodeURIComponent(tripId)}`, {
        method: "PATCH",
        body: JSON.stringify(payload),
      }),
    buildItinerary: (tripId, payload) =>
      request(`/api/trips/${encodeURIComponent(tripId)}/itinerary`, {
        method: "POST",
        body: JSON.stringify(payload || {}),
      }),
    regenerateDay: (tripId, dayNumber, payload) =>
      request(`/api/trips/${encodeURIComponent(tripId)}/itinerary/days/${dayNumber}/regenerate`, {
        method: "POST",
        body: JSON.stringify(payload || {}),
      }),
    getTripBudget: (tripId, userId) =>
      request(`/api/trips/${encodeURIComponent(tripId)}/budget?${qs({ user_id: userId })}`),
    addTripExpense: (tripId, payload, userId) =>
      request(`/api/trips/${encodeURIComponent(tripId)}/budget/expenses?${qs({ user_id: userId })}`, {
        method: "POST",
        body: JSON.stringify(payload),
      }),
    deleteTripExpense: (tripId, expenseId, userId) =>
      request(`/api/trips/${encodeURIComponent(tripId)}/budget/expenses/${encodeURIComponent(expenseId)}?${qs({ user_id: userId })}`, {
        method: "DELETE",
      }),

    // Live Travel Intelligence & Flight Status
    getIntelligence: (params) => request(`/api/intelligence?${qs(params)}`),
    checkFlightStatus: (params) => request(`/api/intelligence/flight-status?${qs(params)}`),

    // Smart Packing Assistant
    getPackingList: (tripId, userId) =>
      request(`/api/trips/${encodeURIComponent(tripId)}/packing?${qs({ user_id: userId })}`),
    addPackingItem: (tripId, payload, userId) =>
      request(`/api/trips/${encodeURIComponent(tripId)}/packing/items?${qs({ user_id: userId })}`, {
        method: "POST",
        body: JSON.stringify(payload),
      }),
    togglePackingItem: (tripId, itemId, packed, userId) =>
      request(`/api/trips/${encodeURIComponent(tripId)}/packing/items/${encodeURIComponent(itemId)}?${qs({ user_id: userId })}`, {
        method: "PATCH",
        body: JSON.stringify({ packed: Boolean(packed) }),
      }),

    // Dashboard, Favorites, Photo Discovery & Collaborative Group Travel
    getDashboard: (userId) => request(`/api/dashboard?${qs({ user_id: userId })}`),
    getFavorites: (userId) => request(`/api/favorites?${qs({ user_id: userId })}`),
    saveFavorite: (payload) => request("/api/favorites", { method: "POST", body: JSON.stringify(payload) }),
    removeFavorite: (destKey, userId) =>
      request(`/api/favorites/${encodeURIComponent(destKey)}?${qs({ user_id: userId })}`, { method: "DELETE" }),
    analyzePhoto: (payload) =>
      request("/api/discovery/photo-analyze", { method: "POST", body: JSON.stringify(payload) }),
    shareTripCollab: (tripId, userId) =>
      request(`/api/collab/trips/${encodeURIComponent(tripId)}/share?${qs({ user_id: userId })}`, { method: "POST" }),
    joinTripCollab: (payload) =>
      request("/api/collab/join", { method: "POST", body: JSON.stringify(payload) }),
    voteCollabDestination: (tripId, payload) =>
      request(`/api/collab/trips/${encodeURIComponent(tripId)}/vote-destination`, {
        method: "POST",
        body: JSON.stringify(payload),
      }),
    suggestCollabActivity: (tripId, payload) =>
      request(`/api/collab/trips/${encodeURIComponent(tripId)}/suggestions`, {
        method: "POST",
        body: JSON.stringify(payload),
      }),
    addCollabExpense: (tripId, payload) =>
      request(`/api/collab/trips/${encodeURIComponent(tripId)}/expenses`, {
        method: "POST",
        body: JSON.stringify(payload),
      }),
  };
})();
