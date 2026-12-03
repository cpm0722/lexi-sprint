import { useEffect, useState } from 'react'
import {
  BookOpen,
  Brain,
  CheckCircle2,
  Clock,
  EyeOff,
  FileText,
  Flame,
  PlusCircle,
  RotateCcw,
  Search,
  Sparkles,
  Trash2,
  Upload,
  XCircle,
} from 'lucide-react'
import {
  api,
  type DailySessionResponse,
  type DashboardStats,
  type HITLConfirmation,
  type SemanticMemoryMatch,
  type SourceRecord,
  type SubmitAnswerResponse,
  type WrongNoteRecord,
} from './api'
import { HighlightedText } from './components/HighlightedText'
import { HITLModal } from './components/HITLModal'

type Tab = 'quiz' | 'sources' | 'wrong-notes' | 'dashboard'

const SAMPLE_TECH_MARKDOWN = `# Distributed Systems Onboarding Notes

Idempotent API endpoints ensure that retrying a failed network request does not produce unintended duplicate side effects. When transient latency spikes occur, exponential backoff with jitter mitigates thundering herd congestion across downstream microservices.

Backpressure mechanisms allow overloaded consumers to signal upstream producers to throttle ingestion rates gracefully. In lieu of unbounded in-memory queues, teams should enforce strict dead-letter queues and circuit breakers to isolate cascading failures.

Observability pipelines correlate distributed traces with structured JSON logs so engineers can diagnose root causes rapidly. Amortizing connection setup overhead through persistent pooling dramatically reduces tail latency at the expense of slightly higher idle memory footprint.`

export default function App() {
  const [tab, setTab] = useState<Tab>('quiz')
  const [dashboard, setDashboard] = useState<DashboardStats | null>(null)
  const [sources, setSources] = useState<SourceRecord[]>([])
  const [wrongNotes, setWrongNotes] = useState<WrongNoteRecord[]>([])
  const [wrongFilter, setWrongFilter] = useState<'active' | 'graduated' | 'all'>('active')
  const [errorBanner, setErrorBanner] = useState<string | null>(null)
  const [infoBanner, setInfoBanner] = useState<string | null>(null)

  // HITL state
  const [pendingHITL, setPendingHITL] = useState<HITLConfirmation | null>(null)
  const [hitlBusy, setHitlBusy] = useState(false)

  // Source ingestion form
  const [sourceType, setSourceType] = useState<'url' | 'gdocs' | 'markdown'>('markdown')
  const [sourceTitle, setSourceTitle] = useState('')
  const [sourceContent, setSourceContent] = useState('')
  const [ingesting, setIngesting] = useState(false)

  // Daily Quiz Session state
  const [vocabCount, setVocabCount] = useState(7)
  const [readingCount, setReadingCount] = useState(3)
  const [readingWpm, setReadingWpm] = useState(180)
  const [session, setSession] = useState<DailySessionResponse | null>(null)
  const [currentIdx, setCurrentIdx] = useState(0)
  const [userAnswer, setUserAnswer] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [result, setResult] = useState<SubmitAnswerResponse | null>(null)
  const [sessionScores, setSessionScores] = useState<number[]>([])

  // Reading comprehension timer state
  const [readingSecondsLeft, setReadingSecondsLeft] = useState<number | null>(null)
  const [passageHidden, setPassageHidden] = useState(false)
  const [questionStartedAt, setQuestionStartedAt] = useState<number>(Date.now())

  // Semantic Memory Search
  const [memoryQuery, setMemoryQuery] = useState('')
  const [memoryMatches, setMemoryMatches] = useState<SemanticMemoryMatch[]>([])

  const refreshAll = async () => {
    try {
      const [dash, srcRes, notesRes] = await Promise.all([
        api.getDashboard(),
        api.listSources(),
        api.listWrongNotes(wrongFilter),
      ])
      setDashboard(dash)
      setSources(srcRes.sources)
      setWrongNotes(notesRes.notes)
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : 'Failed to load data')
    }
  }

  useEffect(() => {
    refreshAll()
  }, [wrongFilter])

  // Manage Reading Mode countdown timer
  const currentItem = session?.items[currentIdx] ?? null
  useEffect(() => {
    if (!currentItem || result) return
    setQuestionStartedAt(Date.now())
    if (currentItem.quiz_type === 'reading') {
      setPassageHidden(false)
      setReadingSecondsLeft(currentItem.reading_seconds)
    } else {
      setPassageHidden(false)
      setReadingSecondsLeft(null)
    }
  }, [currentItem?.id])

  useEffect(() => {
    if (readingSecondsLeft === null || passageHidden || result) return
    if (readingSecondsLeft <= 0) {
      setPassageHidden(true)
      return
    }
    const timer = window.setTimeout(() => {
      setReadingSecondsLeft((prev) => (prev !== null ? prev - 1 : null))
    }, 1000)
    return () => window.clearTimeout(timer)
  }, [readingSecondsLeft, passageHidden, result])

  const handleIngest = async (overrideContent?: string, overrideTitle?: string) => {
    setErrorBanner(null)
    setInfoBanner(null)
    setIngesting(true)
    try {
      const res = await api.ingestSource({
        source_type: overrideContent ? 'markdown' : sourceType,
        content_or_url: overrideContent ?? sourceContent,
        title: overrideTitle ?? (sourceTitle || undefined),
      })
      setInfoBanner(
        `소스 등록 완료! 총 ${res.generated_quiz_count}개 퀴즈(단어 ${res.vocab_count}, 독해 ${res.reading_count})가 생성되었습니다.`,
      )
      setSourceTitle('')
      setSourceContent('')
      await refreshAll()
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : '소스 수집 실패')
    } finally {
      setIngesting(false)
    }
  }

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0]
    if (!file) return
    setErrorBanner(null)
    setInfoBanner(null)
    setIngesting(true)
    try {
      const res = await api.uploadFile(file)
      setInfoBanner(`파일 업로드 완료! ${res.generated_quiz_count}개 퀴즈가 생성되었습니다.`)
      await refreshAll()
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : '파일 업로드 실패')
    } finally {
      setIngesting(false)
      e.target.value = ''
    }
  }

  const handleStartSession = async () => {
    setErrorBanner(null)
    setInfoBanner(null)
    try {
      const created = await api.createDailySession({
        vocab_count: vocabCount,
        reading_count: readingCount,
        reading_wpm: readingWpm,
      })
      setSession(created)
      setCurrentIdx(0)
      setUserAnswer('')
      setResult(null)
      setSessionScores([])
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : '세션 생성 실패')
    }
  }

  const handleSubmitAnswer = async () => {
    if (!session || !currentItem) return
    setSubmitting(true)
    setErrorBanner(null)
    try {
      const elapsed = Math.max(1, Math.round((Date.now() - questionStartedAt) / 1000))
      const res = await api.submitAnswer(session.session_id, {
        quiz_item_id: currentItem.id,
        user_answer: userAnswer,
        elapsed_seconds: elapsed,
      })
      setResult(res)
      setSessionScores((prev) => [...prev, res.evaluation.score])
      await refreshAll()
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : '채점 요청 실패')
    } finally {
      setSubmitting(false)
    }
  }

  const handleNextQuestion = () => {
    if (!session) return
    if (currentIdx + 1 < session.items.length) {
      setCurrentIdx((idx) => idx + 1)
      setUserAnswer('')
      setResult(null)
    } else {
      setSession(null)
      setResult(null)
      setInfoBanner('오늘의 10분 학습 세션을 완료했습니다! 오답노트와 대시보드를 확인해보세요.')
    }
  }

  const handleHITLDecision = async (approved: boolean) => {
    if (!pendingHITL) return
    setHitlBusy(true)
    try {
      const res = await api.resolveHITL(pendingHITL.confirmation_id, approved)
      setInfoBanner(res.message)
      setPendingHITL(null)
      await refreshAll()
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : 'HITL 처리 실패')
    } finally {
      setHitlBusy(false)
    }
  }

  const handleMemorySearch = async () => {
    if (!memoryQuery.trim()) return
    try {
      const res = await api.searchMemory(memoryQuery)
      setMemoryMatches(res.matches)
    } catch (err) {
      setErrorBanner(err instanceof Error ? err.message : '메모리 검색 실패')
    }
  }

  return (
    <div className="min-h-screen flex flex-col">
      {/* Header */}
      <header className="bg-white border-b border-slate-200 sticky top-0 z-30">
        <div className="max-w-5xl mx-auto px-4 h-16 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-indigo-600 text-white flex items-center justify-center shadow-sm">
              <Sparkles className="w-5 h-5" />
            </div>
            <div>
              <h1 className="font-bold text-slate-900 leading-tight">LexiSprint</h1>
              <p className="text-xs text-slate-500">10-Min Domain English Agent (ADK 2.0)</p>
            </div>
          </div>

          <nav className="flex items-center gap-1">
            {(
              [
                ['quiz', '오늘의 10분 학습', Flame],
                ['sources', '학습 소스', FileText],
                ['wrong-notes', '오답노트', BookOpen],
                ['dashboard', '대시보드', Brain],
              ] as const
            ).map(([key, label, Icon]) => (
              <button
                key={key}
                type="button"
                onClick={() => setTab(key)}
                className={`flex items-center gap-1.5 px-3 py-2 rounded-xl text-sm font-medium transition cursor-pointer ${
                  tab === key
                    ? 'bg-indigo-50 text-indigo-700'
                    : 'text-slate-600 hover:bg-slate-100'
                }`}
              >
                <Icon className="w-4 h-4" />
                <span className="hidden sm:inline">{label}</span>
              </button>
            ))}
          </nav>
        </div>
      </header>

      {/* Alerts */}
      <main className="max-w-5xl w-full mx-auto px-4 py-6 flex-1">
        {errorBanner && (
          <div className="mb-4 rounded-xl bg-rose-50 border border-rose-200 px-4 py-3 text-sm text-rose-800 flex items-center justify-between">
            <span>{errorBanner}</span>
            <button onClick={() => setErrorBanner(null)} className="text-rose-500 text-xs font-semibold cursor-pointer">
              닫기
            </button>
          </div>
        )}
        {infoBanner && (
          <div className="mb-4 rounded-xl bg-emerald-50 border border-emerald-200 px-4 py-3 text-sm text-emerald-800 flex items-center justify-between">
            <span>{infoBanner}</span>
            <button onClick={() => setInfoBanner(null)} className="text-emerald-600 text-xs font-semibold cursor-pointer">
              닫기
            </button>
          </div>
        )}

        {/* TAB 1: DAILY 10-MINUTE QUIZ */}
        {tab === 'quiz' && (
          <div className="space-y-6">
            {!session ? (
              <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-xs">
                <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 mb-6">
                  <div>
                    <span className="inline-flex items-center gap-1 text-xs font-semibold text-indigo-600 bg-indigo-50 px-2.5 py-1 rounded-full mb-2">
                      <Clock className="w-3.5 h-3.5" /> 일과 시작 전 10분 루틴
                    </span>
                    <h2 className="text-2xl font-bold text-slate-900">오늘의 도메인 영어 스프린트</h2>
                    <p className="text-sm text-slate-500 mt-1">
                      오답노트 복습 문항이 최우선 배정되며, 한국어·영어 주관식 답변을 모두 채점합니다.
                    </p>
                  </div>
                  {sources.length === 0 && (
                    <button
                      type="button"
                      disabled={ingesting}
                      onClick={() =>
                        handleIngest(SAMPLE_TECH_MARKDOWN, 'Distributed Systems Sample Notes')
                      }
                      className="px-4 py-2.5 text-sm font-semibold rounded-xl bg-amber-50 text-amber-800 border border-amber-200 hover:bg-amber-100 transition cursor-pointer"
                    >
                      {ingesting ? '샘플 생성 중...' : '샘플 기술 문서 1클릭 등록'}
                    </button>
                  )}
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 mb-6">
                  <label className="block bg-slate-50 p-4 rounded-xl border border-slate-200">
                    <span className="text-xs font-semibold text-slate-500">단어/표현 문항 수</span>
                    <input
                      type="number"
                      min={0}
                      max={20}
                      value={vocabCount}
                      onChange={(e) => setVocabCount(Number(e.target.value))}
                      className="mt-1 w-full bg-white border border-slate-300 rounded-lg px-3 py-2 text-sm font-semibold"
                    />
                  </label>
                  <label className="block bg-slate-50 p-4 rounded-xl border border-slate-200">
                    <span className="text-xs font-semibold text-slate-500">문장 독해 문항 수</span>
                    <input
                      type="number"
                      min={0}
                      max={10}
                      value={readingCount}
                      onChange={(e) => setReadingCount(Number(e.target.value))}
                      className="mt-1 w-full bg-white border border-slate-300 rounded-lg px-3 py-2 text-sm font-semibold"
                    />
                  </label>
                  <label className="block bg-slate-50 p-4 rounded-xl border border-slate-200">
                    <span className="text-xs font-semibold text-slate-500">
                      독해 타이머 속도 ({readingWpm} WPM)
                    </span>
                    <input
                      type="range"
                      min={100}
                      max={300}
                      step={20}
                      value={readingWpm}
                      onChange={(e) => setReadingWpm(Number(e.target.value))}
                      className="mt-3 w-full accent-indigo-600"
                    />
                  </label>
                </div>

                <button
                  type="button"
                  onClick={handleStartSession}
                  className="w-full py-3.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white font-semibold text-base shadow-sm transition cursor-pointer"
                >
                  오늘의 학습 세션 시작 ({vocabCount + readingCount}문항)
                </button>
              </div>
            ) : currentItem ? (
              <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-xs space-y-5">
                {/* Progress bar */}
                <div className="flex items-center justify-between text-xs font-semibold text-slate-500">
                  <div className="flex items-center gap-2">
                    <span className="px-2.5 py-1 rounded-full bg-indigo-50 text-indigo-700">
                      {currentItem.quiz_type === 'vocab' ? '단어/표현 주관식' : '문장 독해 (시간제한)'}
                    </span>
                    {currentItem.is_wrong_note_review && (
                      <span className="px-2.5 py-1 rounded-full bg-rose-50 text-rose-700">
                        오답노트 복습
                      </span>
                    )}
                    <span className="text-slate-400">#{currentItem.domain_tag}</span>
                  </div>
                  <span>
                    {currentIdx + 1} / {session.items.length}
                  </span>
                </div>

                <div className="w-full h-2 bg-slate-100 rounded-full overflow-hidden">
                  <div
                    className="h-full bg-indigo-600 transition-all"
                    style={{ width: `${((currentIdx + 1) / session.items.length) * 100}%` }}
                  />
                </div>

                {/* Reading Timer Bar */}
                {currentItem.quiz_type === 'reading' && !result && (
                  <div className="flex items-center justify-between bg-indigo-50/70 border border-indigo-200 rounded-xl px-4 py-3">
                    <div className="flex items-center gap-2 text-indigo-900 text-sm font-semibold">
                      <Clock className="w-4 h-4 text-indigo-600" />
                      {passageHidden ? (
                        <span>지문이 숨겨졌습니다. 기억한 내용을 바탕으로 해석을 작성하세요!</span>
                      ) : (
                        <span>
                          독해 제한 시간 ({currentItem.word_count}단어):{' '}
                          <span className="text-indigo-700 font-bold">{readingSecondsLeft}초</span>
                        </span>
                      )}
                    </div>
                    {!passageHidden && (
                      <button
                        type="button"
                        onClick={() => setPassageHidden(true)}
                        className="text-xs font-semibold text-indigo-700 hover:underline cursor-pointer"
                      >
                        다 읽었어요 (지문 숨기기)
                      </button>
                    )}
                  </div>
                )}

                {/* Context Passage */}
                <div className="rounded-2xl bg-slate-50 border border-slate-200 p-5 text-base text-slate-800">
                  {currentItem.quiz_type === 'reading' && passageHidden && !result ? (
                    <div className="py-8 text-center text-slate-400 flex flex-col items-center gap-2">
                      <EyeOff className="w-8 h-8" />
                      <p className="text-sm font-medium">
                        독해 시간이 종료되어 지문이 사라졌습니다. 하이라이트되었던 문장의 의미를 적어주세요.
                      </p>
                    </div>
                  ) : (
                    <HighlightedText
                      text={currentItem.context_paragraph}
                      highlight={currentItem.highlight_span}
                      variant={currentItem.quiz_type}
                    />
                  )}
                </div>

                {/* Subjective Answer Form */}
                {!result ? (
                  <div className="space-y-3">
                    <label className="block text-sm font-semibold text-slate-700">
                      {currentItem.quiz_type === 'vocab'
                        ? `하이라이트된 표현 "${currentItem.highlight_span}"의 문맥상 의미를 한국어 또는 영어로 작성하세요:`
                        : '하이라이트된 문장의 의미를 본인만의 언어로 해석해 작성하세요 (한/영 모두 가능):'}
                    </label>
                    <textarea
                      rows={3}
                      value={userAnswer}
                      disabled={currentItem.quiz_type === 'reading' && !passageHidden}
                      onChange={(e) => setUserAnswer(e.target.value)}
                      placeholder={
                        currentItem.quiz_type === 'reading' && !passageHidden
                          ? '독해 시간이 끝나면 입력창이 활성화됩니다...'
                          : '예: 중복 요청이 들어와도 시스템 상태가 동일하게 유지되는 성질...'
                      }
                      className="w-full rounded-xl border border-slate-300 p-3.5 text-sm focus:outline-none focus:ring-2 focus:ring-indigo-500 disabled:bg-slate-100"
                    />
                    <div className="flex justify-end">
                      <button
                        type="button"
                        disabled={
                          submitting ||
                          !userAnswer.trim() ||
                          (currentItem.quiz_type === 'reading' && !passageHidden)
                        }
                        onClick={handleSubmitAnswer}
                        className="px-6 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:bg-slate-300 text-white text-sm font-semibold transition cursor-pointer"
                      >
                        {submitting ? 'LLM 채점 중...' : '답변 제출 및 채점'}
                      </button>
                    </div>
                  </div>
                ) : (
                  /* Grading Result Card */
                  <div
                    className={`rounded-2xl border p-5 space-y-3 ${
                      result.evaluation.verdict === 'PASS'
                        ? 'bg-emerald-50/70 border-emerald-200'
                        : 'bg-rose-50/70 border-rose-200'
                    }`}
                  >
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        {result.evaluation.verdict === 'PASS' ? (
                          <CheckCircle2 className="w-6 h-6 text-emerald-600" />
                        ) : (
                          <XCircle className="w-6 h-6 text-rose-600" />
                        )}
                        <span className="text-lg font-bold text-slate-900">
                          {result.evaluation.verdict} — {result.evaluation.score}점
                        </span>
                      </div>
                      <span className="text-xs font-medium text-slate-500">
                        {result.evaluation.grading_mode === 'fallback' && (
                          <span className="mr-2 px-2 py-0.5 rounded bg-amber-100 text-amber-800 font-semibold">
                            오프라인 폴백 채점 (LLM 설정 확인 필요)
                          </span>
                        )}
                        {result.evaluation.verdict === 'FAIL'
                          ? '오답노트에 자동 등록됨'
                          : `오답노트 상태: ${result.wrong_note.note_status}`}
                      </span>
                    </div>

                    <p className="text-sm text-slate-800 leading-relaxed">
                      {result.evaluation.feedback}
                    </p>

                    <div className="bg-white/80 rounded-xl p-3.5 border border-slate-200 text-xs text-slate-700">
                      <span className="font-semibold text-slate-900">기준 해석: </span>
                      {result.reference_meaning}
                    </div>

                    <div className="flex justify-end pt-2">
                      <button
                        type="button"
                        onClick={handleNextQuestion}
                        className="px-5 py-2.5 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-sm font-semibold cursor-pointer"
                      >
                        {currentIdx + 1 < session.items.length ? '다음 문제 →' : '세션 완료'}
                      </button>
                    </div>
                  </div>
                )}
              </div>
            ) : null}

            {sessionScores.length > 0 && (
              <div className="text-xs text-slate-500 text-right">
                현재 세션 평균 점수:{' '}
                <strong className="text-slate-800">
                  {Math.round(sessionScores.reduce((a, b) => a + b, 0) / sessionScores.length)}점
                </strong>
              </div>
            )}
          </div>
        )}

        {/* TAB 2: SOURCES */}
        {tab === 'sources' && (
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
            <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-xs space-y-4">
              <div className="flex items-center justify-between">
                <h2 className="text-lg font-bold text-slate-900 flex items-center gap-2">
                  <PlusCircle className="w-5 h-5 text-indigo-600" /> 새 학습 소스 추가
                </h2>
                <button
                  type="button"
                  onClick={() => {
                    setSourceType('markdown')
                    setSourceTitle('Distributed Systems Sample Notes')
                    setSourceContent(SAMPLE_TECH_MARKDOWN)
                  }}
                  className="text-xs font-semibold text-indigo-600 hover:underline cursor-pointer"
                >
                  샘플 채우기
                </button>
              </div>

              <div className="flex gap-2">
                {(
                  [
                    ['markdown', 'Markdown'],
                    ['url', 'Web URL'],
                    ['gdocs', 'Google Docs'],
                  ] as const
                ).map(([type, label]) => (
                  <button
                    key={type}
                    type="button"
                    onClick={() => setSourceType(type)}
                    className={`px-3 py-1.5 rounded-lg text-xs font-semibold border cursor-pointer ${
                      sourceType === type
                        ? 'bg-indigo-600 text-white border-indigo-600'
                        : 'bg-white text-slate-600 border-slate-200'
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>

              <input
                type="text"
                value={sourceTitle}
                onChange={(e) => setSourceTitle(e.target.value)}
                placeholder="제목 (선택 사항)"
                className="w-full rounded-xl border border-slate-300 px-3.5 py-2 text-sm"
              />

              {sourceType === 'markdown' ? (
                <textarea
                  rows={6}
                  value={sourceContent}
                  onChange={(e) => setSourceContent(e.target.value)}
                  placeholder="학습할 영어 기술 문서나 Markdown 노트를 붙여넣으세요..."
                  className="w-full rounded-xl border border-slate-300 p-3.5 text-sm"
                />
              ) : (
                <input
                  type="url"
                  value={sourceContent}
                  onChange={(e) => setSourceContent(e.target.value)}
                  placeholder={
                    sourceType === 'url'
                      ? 'https://example.com/engineering-article'
                      : 'https://docs.google.com/document/d/<DOC_ID>/edit'
                  }
                  className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm"
                />
              )}

              <button
                type="button"
                disabled={ingesting || !sourceContent.trim()}
                onClick={() => handleIngest()}
                className="w-full py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:bg-slate-300 text-white text-sm font-semibold cursor-pointer"
              >
                {ingesting ? '문장 추출 및 퀴즈 생성 중...' : '소스 분석 및 퀴즈 생성'}
              </button>

              <div className="pt-4 border-t border-slate-200">
                <label className="flex items-center justify-center gap-2 w-full py-3 rounded-xl border-2 border-dashed border-slate-300 hover:border-indigo-400 text-sm font-medium text-slate-600 cursor-pointer">
                  <Upload className="w-4 h-4" />
                  <span>PDF 또는 Markdown (.pdf, .md) 파일 업로드</span>
                  <input
                    type="file"
                    accept=".pdf,.md,.markdown,.txt"
                    onChange={handleFileUpload}
                    className="hidden"
                  />
                </label>
              </div>
            </div>

            <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-xs space-y-4">
              <h2 className="text-lg font-bold text-slate-900">등록된 소스 ({sources.length})</h2>
              {sources.length === 0 ? (
                <p className="text-sm text-slate-400 py-8 text-center">
                  아직 등록된 소스가 없습니다. 왼쪽에서 문서를 추가해보세요.
                </p>
              ) : (
                <div className="space-y-3">
                  {sources.map((src) => (
                    <div
                      key={src.id}
                      className="p-4 rounded-xl border border-slate-200 flex items-start justify-between gap-3"
                    >
                      <div className="min-w-0">
                        <div className="flex items-center gap-2 mb-1">
                          <span className="text-[11px] uppercase font-bold px-2 py-0.5 rounded bg-slate-100 text-slate-600">
                            {src.source_type}
                          </span>
                          <h3 className="font-semibold text-sm text-slate-900 truncate">
                            {src.title}
                          </h3>
                        </div>
                        <p className="text-xs text-slate-500">
                          문장 {src.sentence_count}개 · 생성된 퀴즈 {src.quiz_count}개
                        </p>
                      </div>
                      <button
                        type="button"
                        onClick={async () => {
                          const conf = await api.requestDeleteSource(src.id)
                          setPendingHITL(conf)
                        }}
                        className="p-2 text-slate-400 hover:text-rose-600 rounded-lg hover:bg-rose-50 cursor-pointer"
                        title="삭제 (HITL 승인 필요)"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}

        {/* TAB 3: WRONG NOTES */}
        {tab === 'wrong-notes' && (
          <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-xs space-y-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <h2 className="text-lg font-bold text-slate-900">오답노트 (Spaced Repetition)</h2>
                <p className="text-xs text-slate-500">
                  연속 2회 PASS 시 마스터(Graduated) 처리되며, FAIL 항목은 다음 세션에 최우선 출제됩니다.
                </p>
              </div>
              <div className="flex items-center gap-2">
                {(['active', 'graduated', 'all'] as const).map((f) => (
                  <button
                    key={f}
                    type="button"
                    onClick={() => setWrongFilter(f)}
                    className={`px-3 py-1.5 rounded-lg text-xs font-semibold cursor-pointer ${
                      wrongFilter === f
                        ? 'bg-indigo-600 text-white'
                        : 'bg-slate-100 text-slate-600'
                    }`}
                  >
                    {f === 'active' ? '복습 필요' : f === 'graduated' ? '마스터 완료' : '전체'}
                  </button>
                ))}
                <button
                  type="button"
                  onClick={async () => {
                    const conf = await api.requestResetWrongNotes()
                    setPendingHITL(conf)
                  }}
                  className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg text-xs font-semibold text-rose-600 bg-rose-50 hover:bg-rose-100 cursor-pointer"
                >
                  <RotateCcw className="w-3.5 h-3.5" /> 초기화
                </button>
              </div>
            </div>

            {wrongNotes.length === 0 ? (
              <p className="text-sm text-slate-400 py-10 text-center">
                해당 조건의 오답노트 항목이 없습니다.
              </p>
            ) : (
              <div className="space-y-3">
                {wrongNotes.map((note) => (
                  <div key={note.id} className="p-4 rounded-xl border border-slate-200 space-y-2">
                    <div className="flex items-center justify-between text-xs">
                      <div className="flex items-center gap-2">
                        <span className="px-2 py-0.5 rounded bg-indigo-50 text-indigo-700 font-semibold">
                          {note.quiz_type}
                        </span>
                        <span className="font-bold text-slate-900">{note.target_text}</span>
                      </div>
                      <span className="text-slate-500">
                        오답 {note.fail_count}회 · 연속 PASS {note.pass_streak}/2
                      </span>
                    </div>
                    <p className="text-sm text-slate-700">
                      <HighlightedText
                        text={note.context_paragraph}
                        highlight={note.highlight_span}
                        variant={note.quiz_type}
                      />
                    </p>
                    <p className="text-xs text-slate-500 bg-slate-50 p-2.5 rounded-lg">
                      <strong>기준 해석:</strong> {note.reference_meaning}
                    </p>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* TAB 4: DASHBOARD & SEMANTIC MEMORY */}
        {tab === 'dashboard' && dashboard && (
          <div className="space-y-6">
            <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
              {[
                ['등록 소스', `${dashboard.sources_count}개`],
                ['생성 퀴즈', `${dashboard.quiz_items_count}문항`],
                ['복습 오답노트', `${dashboard.active_wrong_notes_count}개`],
                ['누적 정답률', `${dashboard.pass_rate}%`],
              ].map(([label, value]) => (
                <div key={label} className="bg-white rounded-2xl border border-slate-200 p-5">
                  <p className="text-xs font-semibold text-slate-500">{label}</p>
                  <p className="text-2xl font-bold text-slate-900 mt-1">{value}</p>
                </div>
              ))}
            </div>

            <div className="bg-white rounded-2xl border border-slate-200 p-6 space-y-3">
              <h3 className="text-sm font-bold text-slate-900">Strategic Model Routing</h3>
              <div className="flex flex-wrap gap-3 text-xs">
                <span className="px-3 py-1.5 rounded-lg bg-sky-50 text-sky-800 font-mono">
                  FAST Tier: {dashboard.models.fast}
                </span>
                <span className="px-3 py-1.5 rounded-lg bg-violet-50 text-violet-800 font-mono">
                  REASONING Tier: {dashboard.models.reasoning}
                </span>
              </div>
            </div>

            <div className="bg-white rounded-2xl border border-slate-200 p-6 space-y-4">
              <h3 className="text-sm font-bold text-slate-900">
                Persistent Semantic Memory 검색 (Vector Retrieval)
              </h3>
              <div className="flex gap-2">
                <input
                  type="text"
                  value={memoryQuery}
                  onChange={(e) => setMemoryQuery(e.target.value)}
                  placeholder="예: idempotent, latency, backpressure..."
                  className="flex-1 rounded-xl border border-slate-300 px-3.5 py-2 text-sm"
                />
                <button
                  type="button"
                  onClick={handleMemorySearch}
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 text-white text-sm font-semibold cursor-pointer"
                >
                  <Search className="w-4 h-4" /> 검색
                </button>
              </div>
              {memoryMatches.length > 0 && (
                <div className="space-y-2">
                  {memoryMatches.map((m) => (
                    <div
                      key={`${m.entry_type}-${m.reference_id}`}
                      className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs flex justify-between gap-3"
                    >
                      <span className="text-slate-700">{m.content_text}</span>
                      <span className="font-mono text-indigo-600 shrink-0">
                        sim={m.similarity}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}
      </main>

      <HITLModal
        confirmation={pendingHITL}
        busy={hitlBusy}
        onDecision={handleHITLDecision}
      />
    </div>
  )
}
