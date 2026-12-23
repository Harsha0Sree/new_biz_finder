import { FileText, FolderOpen, Play, RefreshCw } from "lucide-react"
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card"
import { ScrollArea } from "@/components/ui/scroll-area"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { fmtNum, type JobRecord, type SessionMeta, type SourceSummary } from "@/lib/api"

interface Props { sources: SourceSummary[]; sessions: SessionMeta[]; jobs: JobRecord[]; onAction: (action: string, source?: string) => void }

export function SourcesView({ sources, sessions, jobs, onAction }: Props) {
  const ph = sources.find((s) => s.source === "producthunt")
  const phMissingToken = ph && !ph.extra.has_api_token
  return (
    <div className="flex flex-col gap-6">
      {phMissingToken && (
        <Alert>
          <AlertTitle>Product Hunt Snapshot Mode</AlertTitle>
          <AlertDescription>Parsed {ph.company_count} products &gt;500 upvotes from saved HTML. Set PRODUCTHUNT_TOKEN for full live API crawl.</AlertDescription>
        </Alert>
      )}
      <div className="grid gap-4 md:grid-cols-2 lg:grid-cols-3">
        {sources.map((src) => (
          <Card key={src.source}>
            <CardHeader>
              <div className="flex items-center justify-between gap-2"><CardTitle>{src.label}</CardTitle><Badge variant="secondary" className="tabular-nums">{fmtNum(src.company_count)}</Badge></div>
              <CardDescription>{src.rule}</CardDescription>
            </CardHeader>
            <CardContent className="flex flex-col gap-1 text-xs text-muted-foreground">
              <div className="flex items-center gap-2 font-mono"><FolderOpen className="size-3.5" /><span className="truncate">{src.folder}</span></div>
              <div className="flex items-center gap-2 font-mono"><FileText className="size-3.5" /><span className="truncate">{src.prompts_folder} ({fmtNum(src.prompt_count)})</span></div>
            </CardContent>
            <CardFooter className="flex gap-2">
              <Button variant="outline" size="sm" onClick={() => onAction("crawl", src.source)}><Play data-icon="inline-start" />Crawl</Button>
              <Button variant="outline" size="sm" onClick={() => onAction("extract", src.source)}><RefreshCw data-icon="inline-start" />Extract</Button>
            </CardFooter>
          </Card>
        ))}
      </div>
      <Card>
        <CardHeader><CardTitle>Jobs</CardTitle></CardHeader>
        <CardContent>
          {jobs.length === 0 ? <p className="text-sm text-muted-foreground">No jobs yet.</p> : (
            <div className="flex flex-col gap-3">
              {jobs.slice(0, 5).map((job) => (
                <Card key={job.job_id}>
                  <CardHeader className="flex flex-row items-center justify-between py-3">
                    <CardTitle className="font-mono text-xs">{job.job_id}</CardTitle>
                    <div className="flex gap-2"><Badge variant="outline">{job.kind}</Badge><Badge variant={job.status === "failed" ? "destructive" : job.status === "running" ? "default" : "secondary"}>{job.status}</Badge></div>
                  </CardHeader>
                  <CardContent className="pt-0">
                    <ScrollArea className="h-24 rounded-md border p-2"><pre className="whitespace-pre-wrap font-mono text-xs text-muted-foreground">{job.logs.join("\n") || "Waiting..."}</pre></ScrollArea>
                  </CardContent>
                </Card>
              ))}
            </div>
          )}
        </CardContent>
      </Card>
      <Card>
        <CardHeader><CardTitle>Sessions</CardTitle></CardHeader>
        <CardContent>
          <Table>
            <TableHeader><TableRow><TableHead>Session ID</TableHead><TableHead>Kind</TableHead><TableHead>Sources</TableHead><TableHead>Status</TableHead></TableRow></TableHeader>
            <TableBody>
              {sessions.map((s) => (
                <TableRow key={s.session_id}>
                  <TableCell className="font-mono text-xs">{s.session_id}</TableCell>
                  <TableCell><Badge variant="outline">{s.kind}</Badge></TableCell>
                  <TableCell className="text-xs text-muted-foreground">{s.sources.join(", ") || "—"}</TableCell>
                  <TableCell><Badge variant={s.status === "completed" ? "secondary" : "default"}>{s.status}</Badge></TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
    </div>
  )
}
