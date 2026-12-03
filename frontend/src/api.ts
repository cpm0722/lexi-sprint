export interface DashboardStats {
  sources_count: number
  quiz_items_count: number
  active_wrong_notes_count: number
  graduated_wrong_notes_count: number
  total_attempts: number
  pass_rate: number
  weak_domains: Record<string, number>
  models: {
    fast: string
    reasoning: string
  }
}

export interface SourceRecord {
  id: string
  title: string
  source_type: 'url' | 'pdf' | 'markdown' | 'gdocs'
  origin_ref: string
  sentence_count: number
  quiz_count: number
  created_at: string
}

export interface QuizItem {
  id: string
  source_id: string
  quiz_type: 'vocab' | 'reading'
  target_text: string
  context_paragraph: string
  highlight_span: string
  word_count: number
  reading_seconds: number
  domain_tag: string
  is_wrong_note_review: boolean
}

export interface DailySessionResponse {
  session_id: string
  status: string
  total_count: number
  vocab_count: number
  reading_count: number
  items: QuizItem[]
}

export interface SubmitAnswerResponse {
  attempt_id: string
  quiz_item_id: string
  evaluation: {
    score: number
    verdict: 'PASS' | 'FAIL'
    feedback: string
    matched_concepts: string[]
    missing_concepts: string[]
    self_eval_verified: boolean
    grading_mode?: 'llm' | 'fallback'
  }
  reference_meaning: string
  wrong_note: {
    note_status: string
    fail_count: number
    pass_streak: number
  }
  session_status: string
}

export interface WrongNoteRecord {
  id: string
  quiz_item_id: string
  quiz_type: 'vocab' | 'reading'
  target_text: string
  context_paragraph: string
  highlight_span: string
  reference_meaning: string
  domain_tag: string
  fail_count: number
  pass_streak: number
  status: 'active' | 'graduated'
  next_review_at: string
  last_user_answer: string
  last_feedback: string
}

export interface HITLConfirmation {
  status: 'confirmation_required'
  confirmation_id: string
  action_type: string
  description: string
  instruction: string
}

export interface SemanticMemoryMatch {
  reference_id: string
  entry_type: string
  domain_tag: string
  content_text: string
  similarity: number
}

async function apiFetch<T>(url: string, options?: RequestInit): Promise<T> {
  const res = await fetch(url, options)
  const data = await res.json().catch(() => ({}))
  if (!res.ok) {
    const detail = data?.detail
    const message =
      typeof detail === 'string'
        ? detail
        : detail?.message
          ? `${detail.message}${detail.recovery_instruction ? ` (${detail.recovery_instruction})` : ''}`
          : `Request failed (${res.status})`
    throw new Error(message)
  }
  return data as T
}

export const api = {
  getDashboard: () => apiFetch<DashboardStats>('/api/dashboard'),
  listSources: () => apiFetch<{ sources: SourceRecord[] }>('/api/sources'),
  ingestSource: (payload: {
    source_type: 'url' | 'gdocs' | 'markdown'
    content_or_url: string
    title?: string
    max_vocab?: number
    max_reading?: number
  }) =>
    apiFetch<{ generated_quiz_count: number; vocab_count: number; reading_count: number }>(
      '/api/sources/ingest',
      {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload),
      },
    ),
  uploadFile: (file: File, title?: string) => {
    const form = new FormData()
    form.append('file', file)
    if (title) form.append('title', title)
    return apiFetch<{ generated_quiz_count: number }>('/api/sources/upload', {
      method: 'POST',
      body: form,
    })
  },
  requestDeleteSource: (sourceId: string) =>
    apiFetch<HITLConfirmation>(`/api/sources/${sourceId}`, { method: 'DELETE' }),
  createDailySession: (payload: {
    vocab_count: number
    reading_count: number
    reading_wpm: number
  }) =>
    apiFetch<DailySessionResponse>('/api/sessions/daily', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  submitAnswer: (
    sessionId: string,
    payload: { quiz_item_id: string; user_answer: string; elapsed_seconds: number },
  ) =>
    apiFetch<SubmitAnswerResponse>(`/api/sessions/${sessionId}/submit`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),
  listWrongNotes: (status: 'active' | 'graduated' | 'all' = 'active') =>
    apiFetch<{ notes: WrongNoteRecord[] }>(`/api/wrong-notes?status=${status}`),
  requestResetWrongNotes: () =>
    apiFetch<HITLConfirmation>('/api/wrong-notes/reset', { method: 'POST' }),
  resolveHITL: (confirmationId: string, approved: boolean) =>
    apiFetch<{ status: string; message: string }>(`/api/hitl/confirm/${confirmationId}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ approved }),
    }),
  searchMemory: (q: string) =>
    apiFetch<{ matches: SemanticMemoryMatch[] }>(`/api/memory/search?q=${encodeURIComponent(q)}`),
}
