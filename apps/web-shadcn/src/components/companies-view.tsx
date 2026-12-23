import { useEffect, useState } from "react"
import { ChevronLeft, ChevronRight, ExternalLink, Scale, Search } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@/components/ui/empty"
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/components/ui/input-group"
import { ScrollArea } from "@/components/ui/scroll-area"
import { Select, SelectContent, SelectGroup, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select"
import { Separator } from "@/components/ui/separator"
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from "@/components/ui/sheet"
import { Skeleton } from "@/components/ui/skeleton"
import { Switch } from "@/components/ui/switch"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { api, fmtUsd, type CompanyDetail, type CompanyRow } from "@/lib/api"

interface Props { source: string; onSourceChange: (source: string) => void; onRunCouncil: (source: string, slug: string) => void }
const SOURCES = [
  { id: "all", label: "All" }, { id: "thesaasnews", label: "thesaasnews" }, { id: "techcrunch", label: "TechCrunch" },
  { id: "startups_gallery", label: "startups.gallery" }, { id: "yc", label: "YC" }, { id: "producthunt", label: "Product Hunt" },
]

export function CompaniesView({ source, onSourceChange, onRunCouncil }: Props) {
  const [query, setQuery] = useState("")
  const [sort, setSort] = useState("date")
  const [hasFunding, setHasFunding] = useState(false)
  const [offset, setOffset] = useState(0)
  const [total, setTotal] = useState(0)
  const [items, setItems] = useState<CompanyRow[]>([])
  const [loading, setLoading] = useState(true)
  const [selected, setSelected] = useState<CompanyDetail | null>(null)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [detailLoading, setDetailLoading] = useState(false)
  const limit = 40

  useEffect(() => { setOffset(0) }, [source, query, sort, hasFunding])
  useEffect(() => {
    let active = true
    setLoading(true)
    const timer = setTimeout(() => {
      api.companies({ source, q: query, sort, has_funding: hasFunding, limit, offset })
        .then((res) => { if (active) { setItems(res.items); setTotal(res.total) } })
        .catch(() => { if (active) { setItems([]); setTotal(0) } })
        .finally(() => { if (active) setLoading(false) })
    }, 180)
    return () => { active = false; clearTimeout(timer) }
  }, [source, query, sort, hasFunding, offset])

  const openDetail = async (row: CompanyRow) => {
    setDrawerOpen(true); setDetailLoading(true); setSelected(null)
    try { setSelected(await api.company(row.source, row.slug)) } finally { setDetailLoading(false) }
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Tabs value={source} onValueChange={onSourceChange}>
          <TabsList>{SOURCES.map((s) => <TabsTrigger key={s.id} value={s.id}>{s.label}</TabsTrigger>)}</TabsList>
        </Tabs>
        <div className="flex flex-wrap items-center gap-3">
          <InputGroup className="w-64">
            <InputGroupAddon><Search /></InputGroupAddon>
            <InputGroupInput placeholder="Search..." value={query} onChange={(e) => setQuery(e.target.value)} />
          </InputGroup>
          <Select value={sort} onValueChange={(v) => { if (v) setSort(v) }}>
            <SelectTrigger className="w-36"><SelectValue /></SelectTrigger>
            <SelectContent><SelectGroup>
              <SelectItem value="date">Newest</SelectItem>
              <SelectItem value="raised">Raised</SelectItem>
              <SelectItem value="upvotes">Upvotes</SelectItem>
              <SelectItem value="name">Name</SelectItem>
            </SelectGroup></SelectContent>
          </Select>
          <div className="flex items-center gap-2">
            <Switch checked={hasFunding} onCheckedChange={setHasFunding} id="funded-only" />
            <label htmlFor="funded-only" className="text-sm text-muted-foreground">Funded</label>
          </div>
        </div>
      </div>

      <Card>
        <CardContent className="p-0">
          {loading ? (
            <div className="flex flex-col gap-2 p-4">{[0,1,2,3,4,5].map((i) => <Skeleton key={i} className="h-10 w-full" />)}</div>
          ) : items.length === 0 ? (
            <div className="p-8"><Empty><EmptyHeader><EmptyTitle>No companies</EmptyTitle><EmptyDescription>Try another source or query.</EmptyDescription></EmptyHeader></Empty></div>
          ) : (
            <Table>
              <TableHeader><TableRow><TableHead>Company</TableHead><TableHead>Source</TableHead><TableHead>Round / Batch</TableHead><TableHead className="text-right">Raised</TableHead><TableHead className="text-right">Votes</TableHead><TableHead>Date</TableHead></TableRow></TableHeader>
              <TableBody>
                {items.map((row) => (
                  <TableRow key={`${row.source}:${row.slug}`} className="cursor-pointer" onClick={() => void openDetail(row)}>
                    <TableCell>
                      <div className="flex flex-col">
                        <span className="font-medium">{row.company}</span>
                        <span className="truncate text-xs text-muted-foreground">{row.domain || row.description.slice(0, 60) || "—"}</span>
                      </div>
                    </TableCell>
                    <TableCell><Badge variant="outline">{row.source}</Badge></TableCell>
                    <TableCell className="text-muted-foreground">{row.batch || row.round_field || "—"}</TableCell>
                    <TableCell className="text-right tabular-nums">{fmtUsd(row.usd_equivalent, row.raised_raw)}</TableCell>
                    <TableCell className="text-right tabular-nums text-muted-foreground">{row.upvotes > 0 ? row.upvotes.toLocaleString() : "—"}</TableCell>
                    <TableCell className="tabular-nums text-muted-foreground">{row.date || "—"}</TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>

      <div className="flex items-center justify-between">
        <span className="text-xs text-muted-foreground tabular-nums">{total === 0 ? 0 : offset + 1}–{Math.min(offset + limit, total)} / {total.toLocaleString()}</span>
        <div className="flex gap-2">
          <Button variant="outline" size="sm" disabled={offset === 0} onClick={() => setOffset((p) => Math.max(0, p - limit))}><ChevronLeft data-icon="inline-start" />Prev</Button>
          <Button variant="outline" size="sm" disabled={offset + limit >= total} onClick={() => setOffset((p) => p + limit)}>Next<ChevronRight data-icon="inline-end" /></Button>
        </div>
      </div>

      <Sheet open={drawerOpen} onOpenChange={setDrawerOpen}>
        <SheetContent className="w-full sm:max-w-2xl">
          <SheetHeader>
            <SheetTitle>{detailLoading ? "Loading..." : String(selected?.company?.company ?? "Company")}</SheetTitle>
            <SheetDescription>{String(selected?.company?.source ?? "")} · {String(selected?.company?.domain ?? "")}</SheetDescription>
          </SheetHeader>
          {detailLoading || !selected ? (
            <div className="flex flex-col gap-3 p-4"><Skeleton className="h-8 w-full" /><Skeleton className="h-64 w-full" /></div>
          ) : (
            <div className="flex flex-col gap-4 px-4 pb-6">
              <div className="flex gap-2">
                {Boolean(selected.company.website) && (
                  <Button variant="outline" size="sm" nativeButton={false} render={<a href={String(selected.company.website)} target="_blank" rel="noreferrer" />}><ExternalLink data-icon="inline-start" />Site</Button>
                )}
                <Button size="sm" onClick={() => onRunCouncil(String(selected.company.source), String(selected.company.slug))}><Scale data-icon="inline-start" />Run Council</Button>
              </div>
              <Separator />
              <Tabs defaultValue="dossier">
                <TabsList><TabsTrigger value="dossier">Dossier MD</TabsTrigger><TabsTrigger value="council">Council ({selected.council_evals.length})</TabsTrigger></TabsList>
                <TabsContent value="dossier">
                  <ScrollArea className="h-[62vh] rounded-md border p-4">
                    <pre className="whitespace-pre-wrap font-mono text-xs leading-relaxed text-foreground">{selected.dossier_md}</pre>
                  </ScrollArea>
                </TabsContent>
                <TabsContent value="council">
                  <ScrollArea className="h-[62vh]">
                    {selected.council_evals.length === 0 ? (
                      <Empty><EmptyHeader><EmptyTitle>No verdicts</EmptyTitle><EmptyDescription>Click Run Council above.</EmptyDescription></EmptyHeader></Empty>
                    ) : (
                      <div className="flex flex-col gap-3 pr-2">
                        {selected.council_evals.map((ev) => (
                          <Card key={ev.session_id}>
                            <CardContent className="flex flex-col gap-2 pt-4">
                              <div className="flex items-center justify-between">
                                <span className="font-mono text-xs text-muted-foreground">{ev.session_id}</span>
                                <Badge>{ev.median_score ?? "—"} / 100</Badge>
                              </div>
                              <p className="text-sm">{ev.consensus_verdict || "—"}</p>
                              <div className="flex flex-wrap gap-1">{ev.judges.map((j) => <Badge key={j.model} variant="outline">{j.model.split("/").pop()}: {j.score ?? j.status}</Badge>)}</div>
                            </CardContent>
                          </Card>
                        ))}
                      </div>
                    )}
                  </ScrollArea>
                </TabsContent>
              </Tabs>
            </div>
          )}
        </SheetContent>
      </Sheet>
    </div>
  )
}
