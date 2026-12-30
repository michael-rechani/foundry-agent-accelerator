import { caseName } from './report-model'

// A typed question reads by its number. Any other case keeps its id, set as code.
export function CaseId({ id, className }: { id: string; className?: string }) {
  const name = caseName(id)
  if (name === id) return <code className={className}>{id}</code>
  return className ? <span className={className}>{name}</span> : <>{name}</>
}
