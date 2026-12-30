import { FolderOpen, Plus, X } from "lucide-react"
import * as React from "react"

import { FolderPicker } from "@/components/folder-picker"
import { useI18n } from "@/components/i18n-provider"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Switch } from "@/components/ui/switch"

const MAX_FOLDERS = 50 // reports.py refuses more

export function SearchFoldersCard({
  folders,
  recursive,
  disabled,
  onFolders,
  onRecursive,
}: {
  folders: string[]
  recursive: boolean
  disabled: boolean
  onFolders: (folders: string[]) => void
  onRecursive: (recursive: boolean) => void
}) {
  const { t } = useI18n()
  const [picking, setPicking] = React.useState<number | null>(null)
  const id = React.useId()
  const replace = (index: number, path: string) => onFolders(folders.map((old, i) => (i === index ? path : old)))

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("reports.step_folders")}</CardTitle>
        <CardDescription>{t("reports.folders_hint")}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        <div className="space-y-2">
          {folders.map((folder, index) => (
            <div key={index} className="flex gap-2">
              <Input
                aria-label={t("reports.folder_label", { number: index + 1 })}
                value={folder}
                disabled={disabled}
                placeholder={t("reports.folder_placeholder")}
                spellCheck={false}
                onChange={(event) => replace(index, event.target.value)}
              />
              <Button variant="outline" disabled={disabled} onClick={() => setPicking(index)}>
                <FolderOpen />
                {t("dest.browse")}
              </Button>
              <Button
                variant="ghost"
                size="icon"
                aria-label={t("reports.remove_folder", { number: index + 1 })}
                disabled={disabled || folders.length === 1}
                onClick={() => onFolders(folders.filter((_, i) => i !== index))}
              >
                <X />
              </Button>
            </div>
          ))}
          <Button
            variant="outline"
            size="sm"
            disabled={disabled || folders.length >= MAX_FOLDERS}
            onClick={() => onFolders([...folders, ""])}
          >
            <Plus />
            {t("reports.add_folder")}
          </Button>
        </div>
        <div className="flex items-start gap-3">
          <Switch id={`${id}-recursive`} checked={recursive} disabled={disabled} onCheckedChange={onRecursive} />
          <div className="space-y-1">
            <Label htmlFor={`${id}-recursive`}>{t("dest.recursive")}</Label>
            <p className="text-xs text-muted-foreground">{t("dest.recursive_hint")}</p>
          </div>
        </div>
      </CardContent>
      <FolderPicker
        open={picking !== null}
        start={picking === null ? "" : (folders[picking] ?? "")}
        onOpenChange={(open) => !open && setPicking(null)}
        onPick={(path) => picking !== null && replace(picking, path)}
      />
    </Card>
  )
}
