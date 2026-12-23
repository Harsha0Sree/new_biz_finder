import { useEffect, useMemo, useState } from "react"
import { Activity, Play, RefreshCw, Save, Search } from "lucide-react"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Checkbox } from "@/components/ui/checkbox"
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "@/components/ui/dialog"
import { Field, FieldGroup, FieldLabel } from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/components/ui/input-group"
import { ScrollArea } from "@/components/ui/scroll-area"
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Switch } from "@/components/ui/switch"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Textarea } from "@/components/ui/textarea"
import {
  api,
  type CouncilConfig,
  type CouncilEvalRecord,
  type CouncilRunSummary,
  type JobRecord,
  type ProbeResult,
  type UnifiedModel,
  type UnifiedModelCatalog,
} from "@/lib/api"

interface Props { onJobStarted: (jobId: string) => void; jobs?: JobRecord[] }

export function CouncilView({ onJobStarted, jobs = [] }: Props) {
  const [catalog, setCatalog] = useState<UnifiedModelCatalog | null>(null)
  const [models, setModels] = useState<UnifiedModel[]>([])
  const [backendFilter, setBackendFilter] = useState<"all" | "opencode" | "nvidia">("all")
  const [freeOnly, setFreeOnly] = useState(true)
  const [providerFilter, setProviderFilter] = useState("all")
  const [modelSearch, setModelSearch] = useState("")
  const [config, setConfig] = useState<CouncilConfig | null>(null)
  const [runs, setRuns] = useState<CouncilRunSummary[]>([])
  const [runSource, setRunSource] = useState("thesaasnews")
  const [runLimit, setRunLimit] = useState("1")
  const [saving, setSaving] = useState(false)
  const [refreshing, setRefreshing] = useState(false)
  const [probing, setProbing] = useState<Record<string, boolean>>({})
  const [probes, setProbes] = useState<Record<string, ProbeResult>>({})
  const [message, setMessage] = useState<{ title: string; desc: string; destructive?: boolean } | null>(null)
  const [activeEval, setActiveEval] = useState<CouncilEvalRecord | null>(null)

  const load = async (refresh = false) => {
    setRefreshing(refresh)
    try {
      const [m, c, r] = await Promise.all([api.models({ refresh }), api.councilConfig(), api.councilRuns()])
      setCatalog(m); setModels(m.models); setConfig(c); setRuns(r)
    } catch (err) {
      setMessage({ title: "Load failed", desc: err instanceof Error ? err.message : String(err), destructive: true })
    } finally {
      setRefreshing(false)
    }
  }
  useEffect(() => { void load(false) }, [])

  const providers = useMemo(() => {
    const filtered = models.filter((m) => (backendFilter === "all" || m.backend === backendFilter) && (!freeOnly || m.free))
    return Array.from(new Set(filtered.map((m) => m.provider))).sort()
  }, [models, backendFilter, freeOnly])

  const visibleModels = useMemo(() => {
    const q = modelSearch.trim().toLowerCase()
    return models.filter(
      (m) =>
        (backendFilter === "all" || m.backend === backendFilter) &&
        (!freeOnly || m.free) &&
        (providerFilter === "all" || m.provider === providerFilter) &&
        (!q || m.key.toLowerCase().includes(q) || m.label.toLowerCase().includes(q))
    )
  }, [models, backendFilter, freeOnly, providerFilter, modelSearch])

  const toggleModel = (key: string) => {
    if (!config) return
    const next = config.models.includes(key) ? config.models.filter((m) => m !== key) : [...config.models, key]
    setConfig({ ...config, models: next, chair_model: next.includes(config.chair_model) ? config.chair_model : (next[0] ?? "") })
  }

  const probe = async (key: string) => {
    setProbing((p) => ({ ...p, [key]: true }))
    try {
      const res = await api.probeModel(key, Math.min(config?.timeout_s ?? 25, 30))
      setProbes((p) => ({ ...p, [key]: res }))
    } catch (err) {
      setProbes((p) => ({ ...p, [key]: { model: key, backend: "", ok: false, latency_s: 0, sample: "", error: String(err) } }))
    } finally {
      setProbing((p) => ({ ...p, [key]: false }))
    }
  }

  const saveConfig = async () => {
    if (!config) return
    setSaving(true)
    try {
      const saved = await api.saveCouncilConfig({
        models: config.models,
        chair_model: config.chair_model,
        enable_critique_round: config.enable_critique_round,
        timeout_s: config.timeout_s,
        system_prompt: config.system_prompt,
      })
      setConfig(saved)
      setMessage({ title: "Saved", desc: `${saved.models.length} judge model(s) persisted.` })
      setTimeout(() => setMessage(null), 2500)
    } catch (err) {
      setMessage({ title: "Save failed", desc: err instanceof Error ? err.message : String(err), destructive: true })
    } finally { setSaving(false) }
  }

  const startRun = async () => {
    if (!config || config.models.length === 0) {
      setMessage({ title: "Pick at least one judge model", desc: "Select free OpenCode or NVIDIA NIM models on the left.", destructive: true })
      return
    }
    await saveConfig()
    try {
      const res = await api.runCouncil({
        source: runSource,
        limit: Math.max(1, Number(runLimit) || 1),
        models: config.models,
        chair_model: config.chair_model,
        system_prompt: config.system_prompt,
        enable_critique_round: config.enable_critique_round,
        timeout_s: config.timeout_s,
      })
      onJobStarted(res.job_id)
      setMessage({ title: `Started ${res.job_id}`, desc: `Evaluating ${res.company_count} company(ies) across ${config.models.length} model(s).` })
    } catch (err) {
      setMessage({ title: "Run failed", desc: err instanceof Error ? err.message : String(err), destructive: true })
    }
  }

  if (!config) return <p className="text-sm text-muted-foreground">Loading Council...</p>

  const councilJobs = jobs.filter((j) => j.kind === "council").slice(0, 3)

  return (
    <div className="flex flex-col gap-6">
      {message && (
        <Alert variant={message.destructive ? "destructive" : "default"}>
          <AlertTitle>{message.title}</AlertTitle>
          <AlertDescription>{message.desc}</AlertDescription>
        </Alert>
      )}
      <div className="grid gap-6 lg:grid-cols-2">
        <Card>
          <CardHeader className="flex flex-row items-center justify-between gap-2">
            <div className="flex flex-col gap-1">
              <CardTitle>Judges ({config.models.length})</CardTitle>
              <CardDescription>
                OpenCode free: {catalog?.counts.opencode_free ?? 0} · OpenCode all: {catalog?.counts.opencode ?? 0} · NVIDIA NIM: {catalog?.counts.nvidia ?? 0}
              </CardDescription>
            </div>
            <Button variant="outline" size="sm" disabled={refreshing} onClick={() => void load(true)}>
              <RefreshCw data-icon="inline-start" className={refreshing ? "animate-spin" : ""} />Refresh
            </Button>
          </CardHeader>
          <CardContent className="flex flex-col gap-4">
            {config.models.length > 0 && (
              <div className="flex flex-wrap gap-1.5">
                {config.models.map((m) => {
                  const p = probes[m]
                  return (
                    <Badge key={m} variant={p ? (p.ok ? "secondary" : "destructive") : "default"} className="cursor-pointer font-mono text-[11px]" onClick={() => toggleModel(m)}>
                      {m}{p ? (p.ok ? ` (${p.latency_s}s)` : " (fail)") : ""} ×
                    </Badge>
                  )
                })}
              </div>
            )}
            <div className="flex flex-wrap items-center gap-2">
              <Select value={backendFilter} onValueChange={(v) => { if (v) { setBackendFilter(v as "all" | "opencode" | "nvidia"); setProviderFilter("all") } }}>
                <SelectTrigger className="w-36"><SelectValue /></SelectTrigger>
                <SelectContent><SelectGroup>
                  <SelectItem value="all">All Backends</SelectItem>
                  <SelectItem value="opencode">OpenCode</SelectItem>
                  <SelectItem value="nvidia">NVIDIA NIM</SelectItem>
                </SelectGroup></SelectContent>
              </Select>
              <Select value={providerFilter} onValueChange={(v) => { if (v) setProviderFilter(v) }}>
                <SelectTrigger className="w-36"><SelectValue /></SelectTrigger>
                <SelectContent><SelectGroup>
                  <SelectItem value="all">All Providers</SelectItem>
                  {providers.map((p) => <SelectItem key={p} value={p}>{p}</SelectItem>)}
                </SelectGroup></SelectContent>
              </Select>
              <div className="flex items-center gap-2 pl-1">
                <Switch id="free-only" checked={freeOnly} onCheckedChange={setFreeOnly} />
                <label htmlFor="free-only" className="text-xs text-muted-foreground">Free only</label>
              </div>
            </div>
            <InputGroup><InputGroupAddon><Search /></InputGroupAddon><InputGroupInput placeholder="Filter models..." value={modelSearch} onChange={(e) => setModelSearch(e.target.value)} /></InputGroup>
            <ScrollArea className="h-72 rounded-md border p-2">
              <div className="flex flex-col gap-1">
                {visibleModels.length === 0 ? (
                  <p className="p-3 text-xs text-muted-foreground">No matching models. Try disabling "Free only" or refreshing.</p>
                ) : visibleModels.slice(0, 200).map((m) => {
                  const p = probes[m.key]
                  return (
                    <div key={m.key} className="flex items-center gap-2 rounded-md px-2 py-1.5 text-sm hover:bg-muted">
                      <Checkbox checked={config.models.includes(m.key)} onCheckedChange={() => toggleModel(m.key)} />
                      <div className="min-w-0 flex-1 cursor-pointer" onClick={() => toggleModel(m.key)}>
                        <span className="block truncate font-mono text-xs">{m.id}</span>
                      </div>
                      <Badge variant="outline" className="text-[10px]">{m.backend}</Badge>
                      {m.free && <Badge variant="secondary" className="text-[10px]">free</Badge>}
                      {p && <Badge variant={p.ok ? "default" : "destructive"} className="text-[10px]">{p.ok ? `${p.latency_s}s` : "err"}</Badge>}
                      <Button variant="ghost" size="sm" className="h-6 px-1.5 text-[10px]" disabled={Boolean(probing[m.key])} onClick={() => void probe(m.key)}>
                        <Activity className="size-3" />{probing[m.key] ? "..." : "Test"}
                      </Button>
                    </div>
                  )
                })}
              </div>
            </ScrollArea>
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle>System Prompt & Run</CardTitle><CardDescription>{config.prompt_file}</CardDescription></CardHeader>
          <CardContent className="flex flex-col gap-4">
            <FieldGroup>
              <Field><FieldLabel htmlFor="chair">Chair Model</FieldLabel>
                <Select value={config.chair_model} onValueChange={(v) => { if (v) setConfig({ ...config, chair_model: v }) }}>
                  <SelectTrigger id="chair"><SelectValue placeholder="Select chair from chosen judges" /></SelectTrigger>
                  <SelectContent><SelectGroup>{config.models.map((m) => <SelectItem key={m} value={m}>{m}</SelectItem>)}</SelectGroup></SelectContent>
                </Select>
              </Field>
              <Field><FieldLabel htmlFor="prompt">System Prompt</FieldLabel>
                <Textarea id="prompt" rows={8} value={config.system_prompt} onChange={(e) => setConfig({ ...config, system_prompt: e.target.value })} className="font-mono text-xs" />
              </Field>
              <div className="flex items-center justify-between gap-3">
                <div className="flex items-center gap-2">
                  <Switch id="critique" checked={config.enable_critique_round} onCheckedChange={(v) => setConfig({ ...config, enable_critique_round: v })} />
                  <label htmlFor="critique" className="text-sm">Chair synthesis</label>
                </div>
                <div className="flex items-center gap-2">
                  <label htmlFor="timeout" className="text-xs text-muted-foreground">Timeout (s)</label>
                  <Input id="timeout" type="number" min={20} max={600} className="w-20" value={config.timeout_s} onChange={(e) => setConfig({ ...config, timeout_s: Math.max(20, Math.min(600, Number(e.target.value) || 120)) })} />
                  <Button variant="outline" size="sm" disabled={saving} onClick={() => void saveConfig()}><Save data-icon="inline-start" />Save</Button>
                </div>
              </div>
              <div className="flex items-end gap-2">
                <Field className="flex-1"><FieldLabel>Source</FieldLabel>
                  <Select value={runSource} onValueChange={(v) => { if (v) setRunSource(v) }}>
                    <SelectTrigger><SelectValue /></SelectTrigger>
                    <SelectContent><SelectGroup>
                      <SelectItem value="thesaasnews">thesaasnews</SelectItem><SelectItem value="techcrunch">TechCrunch</SelectItem>
                      <SelectItem value="startups_gallery">startups.gallery</SelectItem><SelectItem value="yc">YC</SelectItem>
                      <SelectItem value="producthunt">Product Hunt</SelectItem><SelectItem value="all">All</SelectItem>
                    </SelectGroup></SelectContent>
                  </Select>
                </Field>
                <Field className="w-20"><FieldLabel>Limit</FieldLabel><Input type="number" min={1} max={50} value={runLimit} onChange={(e) => setRunLimit(e.target.value)} /></Field>
                <Button disabled={config.models.length === 0} onClick={() => void startRun()}><Play data-icon="inline-start" />Run</Button>
              </div>
            </FieldGroup>
          </CardContent>
        </Card>
      </div>
      {councilJobs.length > 0 && (
        <Card>
          <CardHeader><CardTitle>Live Council Jobs</CardTitle></CardHeader>
          <CardContent className="flex flex-col gap-3">
            {councilJobs.map((job) => (
              <Card key={job.job_id}>
                <CardHeader className="flex flex-row items-center justify-between py-2">
                  <CardTitle className="font-mono text-xs">{job.job_id}</CardTitle>
                  <Badge variant={job.status === "failed" ? "destructive" : job.status === "running" ? "default" : "secondary"}>{job.status}</Badge>
                </CardHeader>
                <CardContent className="pt-0">
                  <ScrollArea className="h-24 rounded-md border p-2">
                    <pre className="whitespace-pre-wrap font-mono text-xs text-muted-foreground">{job.logs.join("\n") || "Waiting..."}</pre>
                  </ScrollArea>
                </CardContent>
              </Card>
            ))}
          </CardContent>
        </Card>
      )}
      <Card>
        <CardHeader><CardTitle>Results (segregated by session)</CardTitle></CardHeader>
        <CardContent>
          <Table>
            <TableHeader><TableRow><TableHead>Session</TableHead><TableHead>Company</TableHead><TableHead>Source</TableHead><TableHead className="text-right">Score</TableHead><TableHead className="text-right">Judges</TableHead><TableHead>Verdict</TableHead></TableRow></TableHeader>
            <TableBody>
              {runs.flatMap((run) => run.results.map((res) => (
                <TableRow key={`${run.session_id}:${res.source}:${res.slug}`} className="cursor-pointer" onClick={async () => setActiveEval(await api.councilEval(run.session_id, res.source, res.slug))}>
                  <TableCell className="max-w-36 truncate font-mono text-xs text-muted-foreground">{run.session_id}</TableCell>
                  <TableCell className="font-medium">{res.company}</TableCell>
                  <TableCell><Badge variant="outline">{res.source}</Badge></TableCell>
                  <TableCell className="text-right tabular-nums"><Badge>{res.median_score ?? "—"}</Badge></TableCell>
                  <TableCell className="text-right tabular-nums text-muted-foreground">{res.verified_judges}/{res.total_judges}</TableCell>
                  <TableCell className="max-w-md truncate text-muted-foreground">{res.consensus_verdict || "—"}</TableCell>
                </TableRow>
              )))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
      <Dialog open={Boolean(activeEval)} onOpenChange={(o) => !o && setActiveEval(null)}>
        <DialogContent className="max-w-3xl">
          <DialogHeader>
            <DialogTitle>{activeEval?.company} — {activeEval?.median_score ?? "—"} / 100</DialogTitle>
            <DialogDescription>{activeEval?.consensus_verdict || activeEval?.chair_note || `Session ${activeEval?.session_id}`}</DialogDescription>
          </DialogHeader>
          <ScrollArea className="max-h-[65vh]">
            <div className="flex flex-col gap-3 pr-3">
              {activeEval?.chair_synthesis && (
                <Card>
                  <CardHeader className="flex flex-row items-center justify-between py-3">
                    <CardTitle className="font-mono text-xs">Chair Synthesis · {activeEval.chair_synthesis.model}</CardTitle>
                    <div className="flex gap-2">
                      <Badge variant="outline">{activeEval.chair_synthesis.latency_s}s</Badge>
                      <Badge>{activeEval.chair_synthesis.score ?? activeEval.chair_synthesis.status}</Badge>
                    </div>
                  </CardHeader>
                  <CardContent><pre className="whitespace-pre-wrap font-mono text-xs text-muted-foreground">{activeEval.chair_synthesis.raw_response || activeEval.chair_synthesis.error || "—"}</pre></CardContent>
                </Card>
              )}
              {(activeEval?.judges ?? []).map((j) => (
                <Card key={j.model}>
                  <CardHeader className="flex flex-row items-center justify-between py-3">
                    <CardTitle className="font-mono text-xs">{j.model}</CardTitle>
                    <div className="flex gap-2">
                      {j.backend && <Badge variant="outline">{j.backend}</Badge>}
                      <Badge variant="outline">{j.latency_s}s</Badge>
                      <Badge variant={j.score !== null ? "default" : "destructive"}>{j.score ?? j.status}</Badge>
                    </div>
                  </CardHeader>
                  <CardContent><pre className="whitespace-pre-wrap font-mono text-xs text-muted-foreground">{j.raw_response || j.error || "—"}</pre></CardContent>
                </Card>
              ))}
            </div>
          </ScrollArea>
        </DialogContent>
      </Dialog>
    </div>
  )
}
