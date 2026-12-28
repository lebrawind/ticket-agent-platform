const BASE = '/api/v1'
const TOKEN_KEY = 'ticket-agent-token'

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

export function clearToken() {
  localStorage.removeItem(TOKEN_KEY)
}

async function parseError(response: Response): Promise<string> {
  try {
    const body = await response.json()
    return body?.error?.message ?? body?.detail ?? JSON.stringify(body)
  } catch {
    return `${response.status} ${response.statusText}`
  }
}

export async function apiGet<T>(path: string): Promise<T> {
  const token = localStorage.getItem(TOKEN_KEY)
  const response = await fetch(`${BASE}${path}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  })
  if (!response.ok) {
    if (response.status === 401) {
      clearToken()
      window.location.href = '/login'
    }
    throw new Error(await parseError(response))
  }
  return response.json() as Promise<T>
}

export async function apiPost<T>(path: string, body?: unknown): Promise<T> {
  const token = localStorage.getItem(TOKEN_KEY)
  const response = await fetch(`${BASE}${path}`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!response.ok) {
    if (response.status === 401) {
      clearToken()
      window.location.href = '/login'
    }
    throw new Error(await parseError(response))
  }
  return response.json() as Promise<T>
}

export interface SseEvent {
  event: string
  data: Record<string, unknown>
}

export function parseSseFrame(frame: string): SseEvent | null {
  const lines = frame.split('\n')
  let event = 'message'
  const dataLines: string[] = []
  for (const line of lines) {
    if (line.startsWith('event:')) event = line.slice(6).trim()
    if (line.startsWith('data:')) dataLines.push(line.slice(5).trim())
  }
  if (dataLines.length === 0) return null
  try {
    return { event, data: JSON.parse(dataLines.join('\n')) }
  } catch {
    return null
  }
}