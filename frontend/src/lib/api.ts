/** Minimal API client. No dependencies: just `fetch`. */

export const API_URL = (
  import.meta.env.PUBLIC_API_URL ?? "http://127.0.0.1:8000"
).replace(/\/$/, "");

/** `BASE_URL` does not always end in "/": the slash is added here. */
export const BASE_PATH = import.meta.env.BASE_URL.replace(/\/?$/, "/");

export type Recommendation = {
  issue_id: number;
  title: string;
  url: string;
  repo_full_name: string;
  language: string;
  comments_count: number;
  labels: string[];
  why: string;
  /** English reason, only present in the nightly snapshot. */
  why_en?: string;
  from_cache: boolean;
  stargazers_count?: number;
  updated_at?: string | null;
};

export type FallbackReason =
  | "budget"
  | "no_llm"
  | "rate_limit"
  | "parse_error"
  | "llm_error";

export type ResponseMeta = {
  latency_ms: number;
  repos_checked: number;
  cache_hits: number;
  provider: string;
};

export type RecommendResponse = {
  recommendations: Recommendation[];
  source: string;
  stale: boolean;
  budget_left: number | null;
  ip_budget_left: number | null;
  fallback_reason?: FallbackReason | string | null;
  meta?: ResponseMeta | null;
};

export type Health = {
  status: string;
  budget_left: number | null;
  budget_limit?: number | null;
  budget_reset_at?: string | null;
  ai_enabled?: boolean;
  ip_budget_left: number | null;
  ip_budget_limit?: number | null;
  gemini_key_set?: boolean;
  ip_salt_set?: boolean;
};

export type Snapshot = RecommendResponse & { generated_at?: string };

export type Locale = "es" | "en";

export type SortOption = "relevance" | "recent" | "fewest_comments";
export type StarRange = "" | "small" | "medium" | "large";

export function starRangeBounds(range: StarRange): {
  min_stars?: number;
  max_stars?: number;
} {
  switch (range) {
    case "small":
      return { max_stars: 500 };
    case "medium":
      return { min_stars: 500, max_stars: 5000 };
    case "large":
      return { min_stars: 5000 };
    default:
      return {};
  }
}

export type RecommendPayload = {
  skills: string;
  language?: string | null;
  keywords?: string[] | null;
  limit?: number;
  locale?: Locale;
  min_stars?: number | null;
  max_stars?: number | null;
  sort?: SortOption;
};

export class ApiError extends Error {
  status: number;
  retryAfter: number | null;

  constructor(message: string, status: number, retryAfter: number | null = null) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

async function errorFor(response: Response): Promise<ApiError> {
  let detail = "";
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string") detail = body.detail;
  } catch {
    /* not a JSON body: keep the status code */
  }
  const retryAfter = Number(response.headers.get("Retry-After"));
  return new ApiError(
    detail || `HTTP ${response.status}`,
    response.status,
    Number.isFinite(retryAfter) && retryAfter > 0 ? retryAfter : null,
  );
}

/** Nightly snapshot: served as a static file, without the API. */
export async function fetchSnapshot(signal?: AbortSignal): Promise<Snapshot | null> {
  try {
    const response = await fetch(`${BASE_PATH}snapshot.json`, { signal });
    if (!response.ok) return null;
    return (await response.json()) as Snapshot;
  } catch {
    return null;
  }
}

export async function fetchHealth(signal?: AbortSignal): Promise<Health | null> {
  try {
    const response = await fetch(`${API_URL}/api/health`, { signal });
    if (!response.ok) return null;
    return (await response.json()) as Health;
  } catch {
    return null;
  }
}

export async function checkHealth(signal?: AbortSignal): Promise<boolean> {
  return (await fetchHealth(signal)) !== null;
}

export async function recommend(
  payload: RecommendPayload,
  signal?: AbortSignal,
): Promise<RecommendResponse> {
  const response = await fetch(`${API_URL}/api/recommend`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
    signal,
  });
  if (!response.ok) throw await errorFor(response);
  return (await response.json()) as RecommendResponse;
}
