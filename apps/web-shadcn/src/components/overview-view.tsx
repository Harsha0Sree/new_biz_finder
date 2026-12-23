import { ArrowRight, FileText, Play, RefreshCw, Scale } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/empty"
import { Skeleton } from "@/components/ui/skeleton"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { fmtNum, type OverviewData } from "@/lib/api"

interface Props { data: OverviewData | null; loading: boolean; onOpenSource: (source: string) => void; onOpenCouncil: () => void; onAction: (action: string, source?: string) => void }

export function OverviewView({ data, loading, onOpenSource, onOpenCouncil, onAction }: Props) {
  if (loading || !data) {
    return (
      <div className="flex flex-col gap-4">
        <div className="grid gap-4 md:grid-cols-4">{[0,1,2,3].map((i) => <Skeleton key={i} className="h-24 w-full" />)}</div>
        <Skeleton className="h-72 w-full" />
      </div>
    )
  }
  const stats = [
    { label: "Companies", value: fmtNum(data.totals.unique_companies) },
    { label: "Sites", value: fmtNum(data.totals.sites_scraped) },
    { label: "Dossiers", value: fmtNum(data.totals.prompts_exported) },
    { label: "Evaluated", value: fmtNum(data.totals.council_evaluated) },
  ]
  return (
    <div className="flex flex-col gap-6">
      <div className="grid gap-4 md:grid-cols-4">
        {stats.map((s) => (
          <Card key={s.label}>
            <CardHeader>
              <CardDescription>{s.label}</CardDescription>
              <CardTitle className="text-3xl font-semibold tabular-nums">{s.value}</CardTitle>
            </CardHeader>
          </Card>
        ))}
      </div>
      <Card>
        <CardHeader className="flex flex-row items-center justify-between gap-2">
          <div className="flex flex-col gap-1">
            <CardTitle>Sources</CardTitle>
            <CardDescription>Segregated per folder</CardDescription>
          </div>
          <div className="flex gap-2">
            <Button variant="outline" size="sm" onClick={() => onAction("corpus")}><RefreshCw data-icon="inline-start" />Rebuild</Button>
            <Button variant="outline" size="sm" onClick={() => onAction("export-prompts")}><FileText data-icon="inline-start" />Export MD</Button>
            <Button size="sm" onClick={onOpenCouncil}><Scale data-icon="inline-start" />Council</Button>
          </div>
        </CardHeader>
        <CardContent>
          <Table>
            <TableHeader><TableRow><TableHead>Source</TableHead><TableHead>Rule</TableHead><TableHead className="text-right">Companies</TableHead><TableHead className="text-right">MD</TableHead><TableHead className="text-right">Action</TableHead></TableRow></TableHeader>
            <TableBody>
              {data.sources.map((src) => (
                <TableRow key={src.source}>
                  <TableCell className="font-medium">{src.label}</TableCell>
                  <TableCell className="text-muted-foreground">{src.rule}</TableCell>
                  <TableCell className="text-right tabular-nums"><Badge variant="secondary">{fmtNum(src.company_count)}</Badge></TableCell>
                  <TableCell className="text-right tabular-nums text-muted-foreground">{fmtNum(src.prompt_count)}</TableCell>
                  <TableCell className="text-right">
                    <div className="flex justify-end gap-1">
                      <Button variant="ghost" size="sm" onClick={() => onAction("crawl", src.source)}><Play data-icon="inline-start" />Sync</Button>
                      <Button variant="ghost" size="sm" onClick={() => onOpenSource(src.source)}>Open<ArrowRight data-icon="inline-end" /></Button>
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </CardContent>
      </Card>
      <div className="grid gap-4 md:grid-cols-2">
        <Card>
          <CardHeader><CardTitle>Sessions</CardTitle></CardHeader>
          <CardContent>
            {data.recent_sessions.length === 0 ? (
              <Empty><EmptyHeader><EmptyTitle>No sessions</EmptyTitle><EmptyDescription>Run sync, export, or council.</EmptyDescription></EmptyHeader></Empty>
            ) : (
              <Table>
                <TableHeader><TableRow><TableHead>Session</TableHead><TableHead>Kind</TableHead><TableHead>Status</TableHead></TableRow></TableHeader>
                <TableBody>
                  {data.recent_sessions.slice(0, 6).map((s) => (
                    <TableRow key={s.session_id}>
                      <TableCell className="truncate font-mono text-xs">{s.session_id}</TableCell>
                      <TableCell><Badge variant="outline">{s.kind}</Badge></TableCell>
                      <TableCell><Badge variant={s.status === "completed" ? "secondary" : "default"}>{s.status}</Badge></TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>
        <Card>
          <CardHeader><CardTitle>Council Runs</CardTitle></CardHeader>
          <CardContent>
            {data.recent_council_runs.length === 0 ? (
              <Empty><EmptyHeader><EmptyTitle>No runs</EmptyTitle><EmptyDescription>Pick OpenCode judges to start.</EmptyDescription></EmptyHeader></Empty>
            ) : (
              <Table>
                <TableHeader><TableRow><TableHead>Session</TableHead><TableHead className="text-right">Models</TableHead><TableHead className="text-right">Count</TableHead></TableRow></TableHeader>
                <TableBody>
                  {data.recent_council_runs.slice(0, 6).map((r) => (
                    <TableRow key={r.session_id}>
                      <TableCell className="truncate font-mono text-xs">{r.session_id}</TableCell>
                      <TableCell className="text-right tabular-nums">{r.models.length}</TableCell>
                      <TableCell className="text-right tabular-nums">{r.count}</TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  )
}
