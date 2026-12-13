from prometheus_client import Counter, Gauge, Histogram, generate_latest, CONTENT_TYPE_LATEST

API_REQUESTS = Counter("axio_api_requests_total", "Total HTTP API requests", ["method", "endpoint", "status"])
RESEARCH_JOBS = Counter("axio_research_jobs_total", "Research jobs by final status", ["status"])
ACTIVE_RESEARCH_JOBS = Gauge("axio_active_research_jobs", "Currently running research jobs")

SEARCH_QUERIES = Counter("axio_search_queries_total", "Search queries executed", ["provider", "status"])
SEARCH_LATENCY = Histogram("axio_search_latency_seconds", "Search query execution latency", ["provider"])

ACQUISITION_LATENCY = Histogram("axio_acquisition_latency_seconds", "Source acquisition latency", ["method"])
BROWSER_FALLBACKS = Counter("axio_browser_fallbacks_total", "Browser fallback invocations", ["outcome"])

CACHE_HITS = Counter("axio_cache_hits_total", "Cache lookup results", ["layer", "result"])

LLM_REQUESTS = Counter("axio_llm_requests_total", "LLM requests", ["model", "status"])
LLM_DURATION = Histogram("axio_llm_duration_seconds", "LLM inference duration", ["model"])

SECURITY_EVENTS = Counter("axio_security_events_total", "Security enforcement events", ["event_type", "outcome"])


def render_prometheus_metrics() -> tuple[bytes, str]:
    return generate_latest(), CONTENT_TYPE_LATEST
