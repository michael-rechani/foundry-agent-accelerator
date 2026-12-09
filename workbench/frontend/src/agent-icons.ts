import {
  Bot,
  Landmark,
  LifeBuoy,
  ScanText,
  ShoppingCart,
  type LucideIcon,
} from 'lucide-react'

// One icon per library agent, shared by the library cards and the Create page.
// A test checks that every agent in the catalog has its own.
export const agentIcons: Record<string, LucideIcon> = {
  'customer-support-escalation': LifeBuoy,
  'finance-contract-control': Landmark,
  'purchasing-order-assistant': ShoppingCart,
  'document-intake': ScanText,
}

export const fallbackAgentIcon: LucideIcon = Bot
