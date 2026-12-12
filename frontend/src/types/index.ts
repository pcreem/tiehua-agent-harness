// API response types
export interface Attraction {
  id?: string;
  name: string;
  city: string;
  district?: string;
  category: string;
  tags: string[];
  description?: string;
  address?: string;
  latitude?: number;
  longitude?: number;
  family_suitability?: string;
  indoor_outdoor?: string;
  source?: string;
  source_url?: string;
  last_updated?: string;
  images?: any[];
  phones?: string[];
  traffic_info?: string;
  parking_info?: string;
  fee_info?: string;
  service_time_info?: string;
  visit_duration?: string;
  is_free?: boolean;
  website_url?: string;
  social_media?: any[];
  attraction_classes?: number[];
  distance_km?: number;
}

export interface Restaurant {
  id?: string;
  name: string;
  city: string;
  district?: string;
  address?: string;
  tel?: string;
  category?: string;
  price_range?: string;
  latitude?: number;
  longitude?: number;
  website_url?: string;
  description?: string;
  opentime?: string;
  parking_info?: string;
  source?: string;
}

export interface Hotel {
  id?: string;
  name: string;
  city: string;
  district?: string;
  address?: string;
  tel?: string;
  rating_star?: number;
  price_range?: string;
  latitude?: number;
  longitude?: number;
  website_url?: string;
  description?: string;
  facility?: string;
  room_type?: string;
  source?: string;
}

export function normalizeAttraction(backend: any): Attraction {
  return {
    id: backend.id,
    name: backend.name,
    city: backend.city,
    district: backend.district,
    category: backend.category,
    tags: backend.tags || [],
    description: backend.description,
    address: backend.address,
    latitude: backend.coordinates?.latitude ?? backend.latitude,
    longitude: backend.coordinates?.longitude ?? backend.longitude,
    images: backend.image_url ? [{ url: backend.image_url }] : backend.images,
    phones: backend.phones,
    website_url: backend.website,
    source: backend.source,
    visit_duration: backend.visit_duration,
  };
}

export interface WeatherData {
  city: string;
  weather_description: string;
  temperature: number;
  precipitation_probability: number;
  daily_precipitation_probability_max: number;
  data_time: string;
}

export interface TransportData {
  origin: string;
  destination: string;
  mode: string;
  distance_meters: number;
  distance_km: number;
  duration_seconds: number;
  duration_min: number;
  route_summary?: string;
  source: string;
  geometry?: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  createdAt: string;
  structuredData?: {
    attractionIds?: string[];
    weather?: WeatherData | null;
    transport?: TransportData | null;
    toolCalls?: Array<{ name: string; arguments?: any }>;
    error?: string;
  };
  status?: "sending" | "streaming" | "completed" | "failed";
  tool_results?: Array<{ name: string; result?: any }>;
}

export interface AgentRun {
  run_id: string;
  conversation_id: string;
  status: string;
  query: string;
  tool_calls: any[];
  tool_results: any[];
  evaluation: any;
  retry_count: number;
  duration_ms: number;
  created_at: string;
}

export interface AgentMetricsResponse {
  total_runs: number;
  success_rate: number;
  average_duration_ms: number;
  average_tool_calls: number;
  retry_rate: number;
  fallback_rate: number;
  error_rate: number;
  tool_usage: Record<string, number>;
  status_distribution: Record<string, number>;
  intent_distribution: Record<string, number>;
}

export interface FilterOptionsResponse {
  cities: string[];
  categories: string[];
  districts: string[];
}

export interface TestCase {
  id: string;
  name: string;
  query: string;
  desc: string;
}
