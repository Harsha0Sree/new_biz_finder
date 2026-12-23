import { Building2, Database, FolderGit2, LayoutDashboard, Scale, Sparkles } from "lucide-react"
import { Badge } from "@/components/ui/badge"
import { Sidebar, SidebarContent, SidebarFooter, SidebarGroup, SidebarGroupContent, SidebarGroupLabel, SidebarHeader, SidebarMenu, SidebarMenuButton, SidebarMenuItem, SidebarRail } from "@/components/ui/sidebar"
import type { OverviewData } from "@/lib/api"

export type ViewId = "overview" | "companies" | "sources" | "council"
interface Props { view: ViewId; onViewChange: (v: ViewId) => void; onSelectSource: (source: string) => void; overview: OverviewData | null }
const NAV: Array<{ id: ViewId; label: string; icon: typeof LayoutDashboard }> = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "companies", label: "Companies", icon: Building2 },
  { id: "sources", label: "Sources", icon: FolderGit2 },
  { id: "council", label: "Council", icon: Scale },
]
export function AppSidebar({ view, onViewChange, onSelectSource, overview }: Props) {
  return (
    <Sidebar variant="floating" collapsible="icon">
      <SidebarHeader>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton size="lg" tooltip="New Biz Finder">
              <Sparkles />
              <span className="truncate font-semibold">New Biz Finder</span>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarHeader>
      <SidebarContent>
        <SidebarGroup>
          <SidebarGroupLabel>Workspace</SidebarGroupLabel>
          <SidebarGroupContent>
            <SidebarMenu>
              {NAV.map((item) => (
                <SidebarMenuItem key={item.id}>
                  <SidebarMenuButton isActive={view === item.id} tooltip={item.label} onClick={() => onViewChange(item.id)}>
                    <item.icon />
                    <span>{item.label}</span>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              ))}
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>
        <SidebarGroup>
          <SidebarGroupLabel>Sources</SidebarGroupLabel>
          <SidebarGroupContent>
            <SidebarMenu>
              {(overview?.sources ?? []).map((src) => (
                <SidebarMenuItem key={src.source}>
                  <SidebarMenuButton tooltip={`${src.label} (${src.company_count})`} onClick={() => { onSelectSource(src.source); onViewChange("companies") }}>
                    <Database />
                    <span className="truncate">{src.label}</span>
                    <Badge variant="secondary" className="ml-auto tabular-nums">{src.company_count}</Badge>
                  </SidebarMenuButton>
                </SidebarMenuItem>
              ))}
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>
      </SidebarContent>
      <SidebarFooter>
        <SidebarMenu>
          <SidebarMenuItem>
            <SidebarMenuButton tooltip={overview?.opencode_available ? "OpenCode Ready" : "OpenCode Offline"}>
              <Badge variant={overview?.opencode_available ? "default" : "destructive"}>{overview?.opencode_available ? "WSL" : "OFF"}</Badge>
              <span className="truncate text-xs text-muted-foreground">{overview?.opencode_available ? "OpenCode Ready" : "OpenCode Offline"}</span>
            </SidebarMenuButton>
          </SidebarMenuItem>
        </SidebarMenu>
      </SidebarFooter>
      <SidebarRail />
    </Sidebar>
  )
}
