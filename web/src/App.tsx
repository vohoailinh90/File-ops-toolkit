import { FolderInput } from "lucide-react"
import * as React from "react"

import { FetchTool } from "@/components/fetch-tool"
import { useI18n } from "@/components/i18n-provider"
import { LanguageToggle } from "@/components/language-toggle"
import { ReportsTool } from "@/components/reports-tool"
import { ThemeToggle } from "@/components/theme-toggle"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { api } from "@/lib/api"

// Both tools stay mounted, so switching tabs loses neither a loaded list nor a run's progress.
const PANEL = "data-[state=inactive]:hidden"

export default function App() {
  const { t } = useI18n()
  const [tool, setTool] = React.useState("fetch")
  const [defaultDest, setDefaultDest] = React.useState("")

  React.useEffect(() => {
    void api.defaults().then(
      ({ dest }) => setDefaultDest(dest),
      () => undefined,
    )
  }, [])

  return (
    <div className="min-h-svh bg-background text-foreground">
      <header className="border-b">
        <div className="mx-auto flex max-w-5xl items-center gap-3 px-4 py-3">
          <FolderInput className="size-6" aria-hidden />
          <div className="min-w-0 flex-1">
            <h1 className="text-lg font-semibold leading-tight">{t("app.title")}</h1>
            <p className="text-sm text-muted-foreground">{t(tool === "reports" ? "reports.subtitle" : "app.subtitle")}</p>
          </div>
          <LanguageToggle />
          <ThemeToggle />
        </div>
      </header>
      <main className="mx-auto max-w-5xl px-4 py-6">
        <Tabs value={tool} onValueChange={setTool} className="gap-6">
          <TabsList aria-label={t("tools.label")}>
            <TabsTrigger value="fetch">{t("tools.fetch")}</TabsTrigger>
            <TabsTrigger value="reports">{t("tools.reports")}</TabsTrigger>
          </TabsList>
          <TabsContent value="fetch" forceMount className={PANEL}>
            <FetchTool defaultDest={defaultDest} />
          </TabsContent>
          <TabsContent value="reports" forceMount className={PANEL}>
            <ReportsTool defaultDest={defaultDest} />
          </TabsContent>
        </Tabs>
      </main>
    </div>
  )
}
