export interface SourceSummary {
  source: string; label: string; rule: string; url: string
  company_count: number; prompt_count: number; deep_eval_count: number; llm_eval_count: number
  fetched_at: string | null; folder: string; prompts_folder: string
  extra: Record<string, unknown>
}
export interface OverviewData {
  totals: { corpus_records: number; unique_companies: number; sites_scraped: number; prompts_exported: number; sessions: number; council_runs: number; council_evaluated: number }
  sources: SourceSummary[]; recent_sessions: SessionMeta[]; recent_council_runs: CouncilRunSummary[]; opencode_available: boolean; nvidia_configured?: boolean
}
export interface CompanyRow {
  slug: string; source: string; company: string; domain: string | null; website: string | null
  description: string; raised_raw: string; usd_equivalent: number; round_field: string; date: string
  lead_investor: string; software_category: string; batch: string; upvotes: number; comments_count: number
  site_status: string; has_pricing: boolean; also_in_sources: string[]; has_prompt_md: boolean
}
export interface CompanyDetail {
  company: Record<string, unknown>; dossier_md: string; dossier_path: string | null
  council_evals: CouncilEvalRecord[]; llm_eval: Record<string, unknown> | null; deep_eval: Record<string, unknown> | null
}
export interface SessionMeta {
  session_id: string; kind: string; status: string; created_at: string; updated_at: string
  sources: string[]; counts: Record<string, number>; meta: Record<string, unknown>
}
export interface UnifiedModel {
  id: string; key: string; backend: "opencode" | "nvidia"; provider: string; label: string; free: boolean
}
export interface UnifiedModelCatalog {
  opencode_available: boolean; nvidia_configured: boolean
  counts: { total: number; opencode: number; opencode_free: number; nvidia: number }
  providers: string[]; models: UnifiedModel[]
}
export interface ProbeResult {
  model: string; backend: string; ok: boolean; latency_s: number; sample: string; error: string | null
}
export interface CouncilConfig {
  models: string[]; chair_model: string; enable_critique_round: boolean; timeout_s: number
  system_prompt: string; prompt_file: string; updated_at: string | null
}
export interface JudgeResult {
  model: string; backend?: string; status: string; error: string | null; raw_response: string
  parsed: Record<string, unknown> | null; score: number | null; verdict: string
  tokens: Record<string, number>; cost: number; latency_s: number
}
export interface CouncilEvalRecord {
  session_id: string; source: string; slug: string; company: string
  median_score: number | null; mean_score: number | null; spread: number
  verified_judges: number; total_judges: number; consensus_verdict: string; total_cost: number
  judges: JudgeResult[]; chair_synthesis: JudgeResult | null; chair_note?: string | null; evaluated_at: string
}
export interface CouncilRunSummary {
  session_id: string; models: string[]; chair_model: string; enable_critique_round: boolean
  count: number; per_source: Record<string, number>; completed_at: string
  results: Array<{ source: string; slug: string; company: string; median_score: number | null; mean_score: number | null; spread: number; verified_judges: number; total_judges: number; consensus_verdict: string; total_cost: number; evaluated_at: string }>
}
export interface JobRecord {
  job_id: string; kind: string; status: "running" | "completed" | "failed"
  created_at: string; updated_at: string; finished_at: string | null; logs: string[]
  result: Record<string, unknown> | null; error: string | null; meta: Record<string, unknown>
}
const API_BASE = (import.meta.env.VITE_API_BASE as string | undefined) || ""
async function req<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, { headers: { "Content-Type": "application/json", ...(init?.headers || {}) }, ...init })
  if (!res.ok) throw new Error(`${res.status} ${(await res.text().catch(() => "")) || res.statusText}`)
  return res.json() as Promise<T>
}
export const api = {
  overview: () => req<OverviewData>("/api/overview"),
  sources: () => req<SourceSummary[]>("/api/sources"),
  companies: (params: Record<string, string | number | boolean | undefined>) => {
    const qs = new URLSearchParams()
    Object.entries(params).forEach(([k, v]) => { if (v !== undefined && v !== "" && v !== false) qs.set(k, String(v)) })
    return req<{ total: number; offset: number; limit: number; items: CompanyRow[] }>(`/api/companies?${qs.toString()}`)
  },
  company: (source: string, slug: string) => req<CompanyDetail>(`/api/companies/${encodeURIComponent(source)}/${encodeURIComponent(slug)}`),
  sessions: () => req<SessionMeta[]>("/api/sessions"),
  models: (params?: { refresh?: boolean; free_only?: boolean; backend?: string }) => {
    const qs = new URLSearchParams()
    if (params?.refresh) qs.set("refresh", "true")
    if (params?.free_only) qs.set("free_only", "true")
    if (params?.backend && params.backend !== "all") qs.set("backend", params.backend)
    const suffix = qs.toString() ? `?${qs.toString()}` : ""
    return req<UnifiedModelCatalog>(`/api/models${suffix}`)
  },
  probeModel: (model: string, timeout_s = 25) =>
    req<ProbeResult>("/api/models/probe", { method: "POST", body: JSON.stringify({ model, timeout_s }) }),
  councilConfig: () => req<CouncilConfig>("/api/council/config"),
  saveCouncilConfig: (body: Partial<CouncilConfig>) => req<CouncilConfig>("/api/council/config", { method: "PUT", body: JSON.stringify(body) }),
  councilRuns: () => req<CouncilRunSummary[]>("/api/council/runs"),
  councilEval: (sid: string, source: string, slug: string) => req<CouncilEvalRecord>(`/api/council/evals/${encodeURIComponent(sid)}/${encodeURIComponent(source)}/${encodeURIComponent(slug)}`),
  runCouncil: (body: { source?: string; slugs?: string[]; limit?: number; models?: string[]; chair_model?: string; system_prompt?: string; enable_critique_round?: boolean; timeout_s?: number }) =>
    req<{ job_id: string; status: string; company_count: number }>("/api/council/run", { method: "POST", body: JSON.stringify(body) }),
  runPipeline: (body: { action: string; source?: string; force?: boolean; limit?: number; model?: string; max_subpages?: number }) =>
    req<{ job_id: string; status: string }>("/api/pipeline/run", { method: "POST", body: JSON.stringify(body) }),
  jobs: () => req<JobRecord[]>("/api/jobs"),
}
export function fmtUsd(v: number, raw?: string): string {
  if (raw && raw.trim()) return raw
  if (!v || v <= 0) return "—"
  if (v >= 1e9) return `$${(v / 1e9).toFixed(1)}B`
  if (v >= 1e6) return `$${(v / 1e6).toFixed(1)}M`
  if (v >= 1e3) return `$${(v / 1e3).toFixed(0)}K`
  return `$${v.toFixed(0)}`
}
export const fmtNum = (n?: number | null) => (n ?? 0).toLocaleString()
