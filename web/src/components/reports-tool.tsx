import * as React from "react"

import { DestinationCard, type DestinationValue } from "@/components/destination-card"
import { useI18n } from "@/components/i18n-provider"
import { RunCard } from "@/components/run-card"
import { SearchFoldersCard } from "@/components/search-folders-card"
import { UploadCard } from "@/components/upload-card"
import { useRun } from "@/hooks/use-run"
import { ApiError, reportsApi, type UploadInfo } from "@/lib/api"

const STORED_FOLDERS = "fot-report-folders"

// The same folders are searched time after time, so this browser remembers them.
function storedFolders(): string[] {
  try {
    const found: unknown = JSON.parse(localStorage.getItem(STORED_FOLDERS) ?? "null")
    if (Array.isArray(found) && found.length > 0 && found.every((f) => typeof f === "string")) return found
  } catch {
    // storage blocked or not ours: start empty
  }
  return [""]
}

// Find PDF reports by number (column A), copy the newest match of each, and hand back the updated list.
export function ReportsTool({ defaultDest }: { defaultDest: string }) {
  const { t } = useI18n()
  const { view, start, cancel, reset } = useRun(reportsApi)
  const [info, setInfo] = React.useState<UploadInfo | null>(null)
  const [folders, setFolders] = React.useState(storedFolders)
  const [recursive, setRecursive] = React.useState(true)
  const [edited, setTarget] = React.useState<DestinationValue | null>(null)
  const [message, setMessage] = React.useState("")
  const target = edited ?? { dest: defaultDest, recursive: true, layout: "flat" }
  const running = view.state === "running"

  function changeFolders(next: string[]) {
    setFolders(next)
    try {
      localStorage.setItem(STORED_FOLDERS, JSON.stringify(next))
    } catch {
      // not remembered; the run does not depend on it
    }
  }

  async function begin() {
    const wanted = folders.map((folder) => folder.trim()).filter(Boolean)
    if (!info) return setMessage(t("run.need_list"))
    if (wanted.length === 0) return setMessage(t("reports.need_folder"))
    if (!target.dest.trim()) return setMessage(t("run.need_dest"))
    setMessage("")
    try {
      await start({ folders: wanted, dest: target.dest.trim(), recursive })
    } catch (failure) {
      reset()
      setMessage(t(`errors.${failure instanceof ApiError ? failure.code : "generic"}`))
    }
  }

  return (
    <div className="space-y-6">
      <UploadCard
        title={t("reports.step_list")}
        hint={t("reports.list_hint")}
        nameLabel={t("reports.number")}
        showFolders={false}
        upload={reportsApi.upload}
        onTemplate={reportsApi.downloadTemplate}
        info={info}
        disabled={running}
        onLoaded={(loaded) => {
          setInfo(loaded)
          setMessage("")
          reset()
        }}
      />
      <SearchFoldersCard
        folders={folders}
        recursive={recursive}
        disabled={running}
        onFolders={changeFolders}
        onRecursive={setRecursive}
      />
      <DestinationCard
        title={t("reports.step_dest")}
        showOptions={false}
        value={target}
        disabled={running}
        onChange={setTarget}
      />
      <RunCard
        title={t("reports.step_run")}
        nameLabel={t("reports.number")}
        exportLabel={t("reports.export")}
        onExport={reportsApi.downloadResult}
        view={view}
        canStart={!!info && !running}
        message={message}
        onStart={() => void begin()}
        onCancel={() => void cancel()}
      />
    </div>
  )
}
