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
export type RunState = "idle" | "running" | "done" | "cancelled" | "failed"
export type Status = {
  state: RunState
  total: number
  done: number
  counts: Record<string, number>
  copied_files: number
  next: number
  results: RowResult[]
  error: string
  elapsed: number
  history_failed: boolean
}
export type HistoryFilter = "failed" | "all"
export type HistoryEntry = {
  address: string
  file_name: string
  status: string
  warning: string
  detail: string
  files: string[]
  updated_at: number // epoch seconds
}
export type HistoryView = { path: string; counts: Record<HistoryFilter, number>; entries: HistoryEntry[] }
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

async function request(path: string, init: RequestInit = {}): Promise<Response> {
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
  return response
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  return (await (await request(path, init)).json()) as T
}

async function download(path: string, fileName: string): Promise<void> {
  const url = URL.createObjectURL(await (await request(path)).blob())
  const link = document.createElement("a")
  link.href = url
  link.download = fileName
  link.click()
  URL.revokeObjectURL(url)
}

export const api = {
  upload: (file: File) =>
    call<UploadInfo>("/api/upload", { method: "POST", body: file, headers: { "X-File-Name": encodeURIComponent(file.name) } }),
  defaults: () => call<{ dest: string }>("/api/defaults"),
  fs: (path: string) => call<FsListing>(`/api/fs?path=${encodeURIComponent(path)}`),
  run: (options: { dest: string; recursive: boolean; layout: string }) =>
    call<{ ok: boolean }>("/api/run", { method: "POST", body: JSON.stringify(options) }),
  cancel: () => call<{ ok: boolean }>("/api/cancel", { method: "POST", body: "{}" }),
  status: (since: number) => call<Status>(`/api/status?since=${since}`),
  downloadReport: (lang: string) => download(`/api/report.csv?lang=${lang}`, "fetch-report.csv"),
  history: (filter: HistoryFilter, limit: number) => call<HistoryView>(`/api/history?filter=${filter}&limit=${limit}`),
  downloadHistory: (filter: HistoryFilter, lang: string) =>
    download(`/api/history.xlsx?filter=${filter}&lang=${lang}`, "retry-list.xlsx"),
}
