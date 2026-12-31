import * as React from "react"

import { DestinationCard, type DestinationValue } from "@/components/destination-card"
import { HistoryCard } from "@/components/history-card"
import { useI18n } from "@/components/i18n-provider"
import { RunCard } from "@/components/run-card"
import { UploadCard } from "@/components/upload-card"
import { useRun } from "@/hooks/use-run"
import { ApiError, fetchApi, type UploadInfo } from "@/lib/api"

// Copy the files an Excel list names (column A folder, column B file name).
export function FetchTool({ defaultDest }: { defaultDest: string }) {
  const { t } = useI18n()
  const { view, start, cancel, reset } = useRun(fetchApi)
  const [info, setInfo] = React.useState<UploadInfo | null>(null)
  const [edited, setTarget] = React.useState<DestinationValue | null>(null)
  const [message, setMessage] = React.useState("")
  const target = edited ?? { dest: defaultDest, recursive: true, layout: "flat" }
  const running = view.state === "running"

  async function begin() {
    if (!info) return setMessage(t("run.need_list"))
    if (!target.dest.trim()) return setMessage(t("run.need_dest"))
    setMessage("")
    try {
      await start({ ...target, dest: target.dest.trim() })
    } catch (failure) {
      reset()
      setMessage(t(`errors.${failure instanceof ApiError ? failure.code : "generic"}`))
    }
  }

  return (
    <div className="space-y-6">
      <UploadCard
        title={t("steps.upload")}
        hint={t("upload.hint")}
        nameLabel={t("table.file")}
        upload={fetchApi.upload}
        info={info}
        disabled={running}
        onLoaded={(loaded) => {
          setInfo(loaded)
          setMessage("")
          reset()
        }}
      />
      <DestinationCard title={t("steps.dest")} value={target} disabled={running} onChange={setTarget} />
      <RunCard
        title={t("steps.run")}
        nameLabel={t("table.file")}
        exportLabel={t("results.export")}
        onExport={fetchApi.downloadResult}
        view={view}
        canStart={!!info && !running}
        message={message}
        onStart={() => void begin()}
        onCancel={() => void cancel()}
      />
      <HistoryCard running={running} />
    </div>
  )
}
