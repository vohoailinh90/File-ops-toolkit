import { FileSpreadsheet } from "lucide-react"
import * as React from "react"

import { StatusBadge } from "@/components/dashboard/status-badge"
import { useI18n } from "@/components/i18n-provider"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs"
import { api, ApiError, type HistoryFilter, type HistoryView } from "@/lib/api"
import { formatDate } from "@/lib/i18n"
import { toneOf } from "@/lib/status"

const PAGE = 200
const MAX_SHOWN = 50_000 // the server's limit for one request and for one exported list

// The latest result of every file ever asked for. `running` turning false means a run has just added to it.
export function HistoryCard({ running }: { running: boolean }) {
  const { t, locale } = useI18n()
  const [filter, setFilter] = React.useState<HistoryFilter>("failed")
  const [shown, setShown] = React.useState(PAGE)
  const [view, setView] = React.useState<HistoryView | null>(null)
  const [error, setError] = React.useState("")

  React.useEffect(() => {
    let current = true
    void api.history(filter, shown).then(
      (next) => {
        if (!current) return
        setView(next)
        setError("")
      },
      (failure) => {
        if (current) setError(failure instanceof ApiError ? failure.code : "generic")
      },
    )
    return () => {
      current = false
    }
  }, [filter, shown, running])

  async function download() {
    try {
      await api.downloadHistory(filter, locale)
      setError("")
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.code : "generic")
    }
  }

  const total = view?.counts[filter] ?? 0
  const entries = view?.entries ?? []

  function when(seconds: number) {
    const date = new Date(seconds * 1000)
    const pad = (n: number) => String(n).padStart(2, "0")
    return `${formatDate(date, locale, "short")} ${pad(date.getHours())}:${pad(date.getMinutes())}`
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("history.title")}</CardTitle>
        <CardDescription>{t("history.hint")}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Tabs
            value={filter}
            onValueChange={(next) => {
              setFilter(next as HistoryFilter)
              setShown(PAGE)
              setView((old) => old && { ...old, entries: [] })
            }}
          >
            <TabsList>
              <TabsTrigger value="failed">{t("history.failed", { number: view?.counts.failed ?? 0 })}</TabsTrigger>
              <TabsTrigger value="all">{t("history.all", { number: view?.counts.all ?? 0 })}</TabsTrigger>
            </TabsList>
          </Tabs>
          <Button variant="outline" size="sm" disabled={running || total === 0} onClick={() => void download()}>
            <FileSpreadsheet />
            {t("history.export")}
          </Button>
        </div>
        <p className="text-xs text-muted-foreground">{t("history.export_hint")}{total > MAX_SHOWN && ` ${t("history.export_limit")}`}</p>
        {error && (
          <p role="alert" className="text-sm text-destructive">
            {t(`errors.${error}`)}
          </p>
        )}

        {view && total === 0 && (
          <p className="text-sm text-muted-foreground">
            {t(filter === "failed" && view.counts.all > 0 ? "history.empty_failed" : "history.empty_all")}
          </p>
        )}
        {entries.length > 0 && (
          <Table className="table-fixed">
            <TableHeader>
              <TableRow>
                <TableHead className="w-36">{t("report.date")}</TableHead>
                <TableHead className="w-[38%]">{t("table.file")}</TableHead>
                <TableHead className="w-44">{t("table.status")}</TableHead>
                <TableHead>{t("table.files")}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {entries.map((entry) => (
                <TableRow key={JSON.stringify([entry.address, entry.file_name])}>
                  <TableCell className="tabular-nums">{when(entry.updated_at)}</TableCell>
                  <TableCell className="whitespace-normal break-all">
                    {entry.file_name}
                    <div className="text-xs text-muted-foreground break-all">{entry.address}</div>
                  </TableCell>
                  <TableCell className="whitespace-normal">
                    <StatusBadge tone={toneOf(entry.status)}>{t(`status.${entry.status}`)}</StatusBadge>
                    {entry.detail && <div className="mt-1 text-xs text-muted-foreground">{entry.detail}</div>}
                    {entry.warning && (
                      <div className="mt-1 text-xs text-muted-foreground">{t(`warnings.${entry.warning}`)}</div>
                    )}
                  </TableCell>
                  <TableCell className="whitespace-normal text-xs break-all">
                    {entry.files.map((file, index) => (
                      <div key={index}>{file}</div>
                    ))}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        )}
        {total > entries.length && entries.length > 0 && (
          <div className="flex items-center gap-3">
            <p className="text-xs text-muted-foreground">{t("table.showing", { shown: entries.length, total })}</p>
            <Button
              variant="outline"
              size="sm"
              disabled={shown >= MAX_SHOWN}
              onClick={() => setShown(Math.min(shown + PAGE, MAX_SHOWN))}
            >
              {t("table.show_more")}
            </Button>
          </div>
        )}
        {view && <p className="text-xs text-muted-foreground break-all">{t("history.saved_in", { path: view.path })}</p>}
      </CardContent>
    </Card>
  )
}
