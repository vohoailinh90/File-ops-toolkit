// Client for the local Python server (file_ops_toolkit/server.py). Every call carries the
// per-launch token the server put in the page; errors come back as catalog codes.

export type JobRow = { row: number; address: string; file_name: string; error: string | null }
export type UploadInfo = { file: string; rows: JobRow[]; invalid: number; folders: number }
export type FileResult = { source: string; dest: string; outcome: string; detail: string }
export type RowResult = {
  row: number
  address: string
  file_name: string
  status: string
  files: FileResult[]
  detail: string
  warning: string
}
export type FailedFolder = { path: string; code: string }
export type RunState = "idle" | "running" | "done" | "cancelled" | "failed"
export type Status = {
  state: RunState
  total: number
  done: number
  counts: Record<string, number>
  copied_files: number
  searching?: string
  failed_folders?: FailedFolder[]
  next: number
  results: RowResult[]
  error: string
  elapsed: number
}
export type FsListing = { path: string; parent: string | null; entries: { name: string; path: string }[] }

export class ApiError extends Error {
  code: string
  constructor(code: string) {
    super(code)
    this.code = code
  }
}

function token(): string {
  const meta = document.querySelector<HTMLMetaElement>('meta[name="fot-token"]')
  return meta?.content ?? import.meta.env.VITE_FOT_TOKEN ?? ""
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(path, {
    ...init,
    headers: { "X-Token": token(), ...(init.headers as Record<string, string> | undefined) },
  })
  if (!response.ok) {
    let code = "generic"
    try {
      code = ((await response.json()) as { error?: string }).error ?? code
    } catch {
      // not JSON: keep the generic code
    }
    throw new ApiError(code)
  }
  return (await response.json()) as T
}

async function download(path: string, name: string) {
  const response = await fetch(path, { headers: { "X-Token": token() } })
  if (!response.ok) throw new ApiError("no_results")
  const url = URL.createObjectURL(await response.blob())
  const link = document.createElement("a")
  link.href = url
  link.download = name
  link.click()
  URL.revokeObjectURL(url)
}

// Both tools offer the same calls: upload a list, run it, poll it, cancel it.
function toolApi<Options extends object>(base: string) {
  return {
    upload: (file: File) =>
      call<UploadInfo>(`${base}/upload`, {
        method: "POST",
        body: file,
        headers: { "X-File-Name": encodeURIComponent(file.name) },
      }),
    run: (options: Options) => call<{ ok: boolean }>(`${base}/run`, { method: "POST", body: JSON.stringify(options) }),
    cancel: () => call<{ ok: boolean }>(`${base}/cancel`, { method: "POST", body: "{}" }),
    status: (since: number) => call<Status>(`${base}/status?since=${since}`),
  }
}

export type FetchOptions = { dest: string; recursive: boolean; layout: string }
export type ReportOptions = { folders: string[]; dest: string; recursive: boolean }

export const fetchApi = {
  ...toolApi<FetchOptions>("/api"),
  downloadResult: (lang: string) => download(`/api/report.csv?lang=${lang}`, "fetch-report.csv"),
}

export const reportsApi = {
  ...toolApi<ReportOptions>("/api/reports"),
  downloadResult: (lang: string, listName: string) => {
    const dot = listName.lastIndexOf(".")
    const stem = dot > 0 ? listName.slice(0, dot) : listName || "list"
    return download(`/api/reports/list.xlsx?lang=${lang}`, `${stem}_result.xlsx`)
  },
}

export const api = {
  defaults: () => call<{ dest: string }>("/api/defaults"),
  fs: (path: string) => call<FsListing>(`/api/fs?path=${encodeURIComponent(path)}`),
}
