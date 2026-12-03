import { ShieldAlert } from 'lucide-react'
import type { HITLConfirmation } from '../api'

interface HITLModalProps {
  confirmation: HITLConfirmation | null
  busy: boolean
  onDecision: (approved: boolean) => void
}

export function HITLModal({ confirmation, busy, onDecision }: HITLModalProps) {
  if (!confirmation) return null

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-xs p-4">
      <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-2xl border border-slate-200">
        <div className="flex items-center gap-3 text-rose-600 mb-3">
          <div className="p-2 rounded-xl bg-rose-50">
            <ShieldAlert className="w-6 h-6" />
          </div>
          <div>
            <p className="text-xs font-semibold uppercase tracking-wider text-rose-500">
              Human-in-the-Loop Gate
            </p>
            <h3 className="text-lg font-bold text-slate-900">고위험 작업 승인 필요</h3>
          </div>
        </div>

        <p className="text-sm text-slate-700 mb-3 leading-relaxed">{confirmation.description}</p>
        <p className="text-xs text-slate-500 bg-slate-50 rounded-lg p-3 mb-5 border border-slate-200">
          Confirmation ID: <code className="font-mono">{confirmation.confirmation_id}</code>
        </p>

        <div className="flex justify-end gap-2">
          <button
            type="button"
            disabled={busy}
            onClick={() => onDecision(false)}
            className="px-4 py-2 text-sm font-medium text-slate-700 bg-slate-100 hover:bg-slate-200 rounded-xl transition cursor-pointer"
          >
            취소 (거절)
          </button>
          <button
            type="button"
            disabled={busy}
            onClick={() => onDecision(true)}
            className="px-4 py-2 text-sm font-semibold text-white bg-rose-600 hover:bg-rose-700 rounded-xl transition cursor-pointer"
          >
            {busy ? '처리 중...' : '승인 및 실행'}
          </button>
        </div>
      </div>
    </div>
  )
}
