interface HighlightedTextProps {
  text: string
  highlight: string
  variant?: 'vocab' | 'reading'
}

export function HighlightedText({ text, highlight, variant = 'vocab' }: HighlightedTextProps) {
  if (!highlight) {
    return <span>{text}</span>
  }
  const index = text.indexOf(highlight)
  if (index === -1) {
    return <span>{text}</span>
  }

  const before = text.slice(0, index)
  const matched = text.slice(index, index + highlight.length)
  const after = text.slice(index + highlight.length)

  const highlightClass =
    variant === 'vocab'
      ? 'bg-amber-200 text-amber-950 font-semibold px-1.5 py-0.5 rounded-md ring-1 ring-amber-400/60'
      : 'bg-indigo-100 text-indigo-950 font-medium px-1 py-0.5 rounded border-b-2 border-indigo-500'

  return (
    <span className="leading-relaxed">
      {before}
      <mark className={highlightClass}>{matched}</mark>
      {after}
    </span>
  )
}
