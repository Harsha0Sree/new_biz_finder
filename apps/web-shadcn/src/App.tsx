import { useCallback, useEffect, useState } from "react"
import { AppSidebar, type ViewId } from "@/components/app-sidebar"
import { CompaniesView } from "@/components/companies-view"
import { CouncilView } from "@/components/council-view"
import { OverviewView } from "@/components/overview-view"
import { SourcesView } from "@/components/sources-view"
import { Badge } from "@/components/ui/badge"
import { Separator } from "@/components/ui/separator"
import { SidebarInset, SidebarProvider, SidebarTrigger } from "@/components/ui/sidebar"
import { TooltipProvider } from "@/components/ui/tooltip"
import { api, type JobRecord, type OverviewData, type SessionMeta } from "@/lib/api"

const TITLES: Record<ViewId, string> = { overview: "Overview", companies: "Companies", sources: "Sources", council: "Council" }

export function App() {
  const [view, setView] = useState<ViewId>("overview")
  const [source, setSource] = useState("all")
  const [overview, setOverview] = useState<OverviewData | null>(null)
  const [sessions, setSessions] = useState<SessionMeta[]>([])
  const [jobs, setJobs] = useState<JobRecord[]>([])
  const [loading, setLoading] = useState(true)

  const refresh = useCallback(async () => {
    try {
      const [ov, sess, j] = await Promise.all([api.overview(), api.sessions(), api.jobs()])
      setOverview(ov); setSessions(sess); setJobs(j)
    } finally { setLoading(false) }
  }, [])

  useEffect(() => { void refresh(); const id = setInterval(() => void refresh(), 5000); return () => clearInterval(id) }, [refresh])

  const triggerAction = async (action: string, src?: string) => { await api.runPipeline({ action, source: src }); await refresh() }
  const runCouncilSingle = async (src: string, slug: string) => { await api.runCouncil({ source: src, slugs: [slug], limit: 1 }); setView("sources"); await refresh() }
  const runningCount = jobs.filter((j) => j.status === "running").length

  return (
    <TooltipProvider>
      <SidebarProvider>
        <AppSidebar view={view} onViewChange={setView} onSelectSource={setSource} overview={overview} />
        <SidebarInset>
          <header className="flex h-14 shrink-0 items-center gap-2 border-b px-4">
            <SidebarTrigger />
            <Separator orientation="vertical" className="h-4" />
            <h1 className="text-sm font-medium">{TITLES[view]}</h1>
            {runningCount > 0 && <Badge className="ml-auto">{runningCount} running</Badge>}
          </header>
          <main className="flex flex-1 flex-col gap-4 p-4 md:p-6">
            {view === "overview" && <OverviewView data={overview} loading={loading} onOpenSource={(s) => { setSource(s); setView("companies") }} onOpenCouncil={() => setView("council")} onAction={(a, s) => void triggerAction(a, s)} />}
            {view === "companies" && <CompaniesView source={source} onSourceChange={setSource} onRunCouncil={(s, slug) => void runCouncilSingle(s, slug)} />}
            {view === "sources" && <SourcesView sources={overview?.sources ?? []} sessions={sessions} jobs={jobs} onAction={(a, s) => void triggerAction(a, s)} />}
            {view === "council" && <CouncilView onJobStarted={() => void refresh()} jobs={jobs} />}
          </main>
        </SidebarInset>
      </SidebarProvider>
    </TooltipProvider>
  )
}
export default App
