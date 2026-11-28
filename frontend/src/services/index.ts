import { api } from "./apiClient";

export const attractionService = {
  search: (params: { city?: string; district?: string; category?: string; keyword?: string; language?: string; limit?: number }) =>
    api.get("/attractions", { params }),

  getDetail: (id: string, language?: string) =>
    api.get(`/attractions/${id}`, { params: { language } }),

  getFilters: () => api.get("/attractions/filters"),

  nearby: (body: { latitude: number; longitude: number; radius_km?: number; category?: string; limit?: number; language?: string }) =>
    api.post("/attractions/nearby", body),

  random: (body: { city?: string; category?: string; language?: string }) =>
    api.post("/attractions/random", body),

  compare: (body: { attraction_ids: string[]; language?: string }) =>
    api.post("/attractions/compare", body),
};

export const weatherService = {
  get: (params: { city: string; language?: string }) =>
    api.get("/weather", { params }),
};

export const transportService = {
  get: (body: { origin: string; destination: string; mode?: string; language?: string }) =>
    api.post("/transport/route", body),
};

export const chatService = {
  send: (body: { message: string; conversation_id?: string; language?: string }) =>
    api.post("/chat", body),

  sendStream: (body: { message: string; conversation_id?: string; language?: string }) =>
    api.post("/chat/stream", body),
};

export const agentService = {
  getRuns: (params?: { limit?: number }) =>
    api.get("/agent/runs", { params }),

  getRun: (runId: string) => api.get(`/agent/runs/${runId}`),

  getRunTraces: (runId: string) => api.get(`/agent/runs/${runId}/traces`),

  getRunTools: (runId: string) => api.get(`/agent/runs/${runId}/tools`),

  getRunEvaluation: (runId: string) => api.get(`/agent/runs/${runId}/evaluation`),

  retryRun: (runId: string) => api.post(`/agent/runs/${runId}/retries`),

  getMetrics: () => api.get("/agent/metrics"),

  runTestRun: (body: { query: string; language?: string }) =>
    api.post("/agent/test-runs", body),
};

export const itineraryService = {
  list: (params: { session_id: string }) =>
    api.get("/itineraries", { params }),

  create: (body: { session_id?: string; title?: string; travel_date?: string }) =>
    api.post("/itineraries", body),

  get: (itineraryId: string, session_id: string) =>
    api.get(`/itineraries/${itineraryId}`, { params: { session_id } }),

  remove: (itineraryId: string, session_id: string) =>
    api.delete(`/itineraries/${itineraryId}`, { params: { session_id } }),

  addItem: (itineraryId: string, body: { attraction_id: string; sort_order?: number }) =>
    api.post(`/itineraries/${itineraryId}/items`, body),

  removeItem: (itineraryId: string, itemId: string, session_id: string) =>
    api.delete(`/itineraries/${itineraryId}/items/${itemId}`, { params: { session_id } }),

  reorder: (itineraryId: string, items: { item_id: string; sort_order: number }[]) =>
    api.patch(`/itineraries/${itineraryId}/items/reorder`, items),
};

export const favoriteService = {
  list: (params: { session_id: string }) => api.get("/favorites", { params }),

  add: (body: { session_id?: string; attraction_id: string }) =>
    api.post("/favorites", body),

  remove: (attractionId: string, session_id: string) =>
    api.delete(`/favorites/${attractionId}`, { params: { session_id } }),
};

