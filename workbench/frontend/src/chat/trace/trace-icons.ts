import {
  ArrowRightLeft,
  Bot,
  Cpu,
  Layers,
  MessageSquare,
  Route,
  Send,
  ShieldCheck,
  Workflow,
  Wrench,
  type LucideIcon,
} from 'lucide-react'
import type { TraceStepKind } from './trace-model'

export const kindIcons: Record<TraceStepKind, LucideIcon> = {
  turn: Layers,
  routing: Route,
  agent: Bot,
  specialist: Workflow,
  model: Cpu,
  tool: Wrench,
  handoff: ArrowRightLeft,
  answer: MessageSquare,
  check: ShieldCheck,
  question: Send,
}

export const kindLabels: Record<TraceStepKind, string> = {
  turn: 'Turn',
  routing: 'Routing',
  agent: 'Agent',
  specialist: 'Specialist',
  model: 'Model call',
  tool: 'Tool call',
  handoff: 'Handoff',
  answer: 'Answer',
  check: 'Check',
  question: 'Question',
}
