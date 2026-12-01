export type ManagedSourceKind = 'subscriptions' | 'rules'
export type RuleTarget = 'DIRECT' | '出口'
export type RuleBehavior = 'domain' | 'ipcidr'
export type RuleFormat = 'yaml' | 'text' | 'mrs'

export type ManagedSource = {
  id: string
  name: string
  host: string
  enabled: boolean
  position: number
  cached: boolean
  lastError?: string | null
  behavior?: RuleBehavior
  format?: RuleFormat
}

export type ManagedSourceGroup = {
  id: string
  name: string
  enabled: boolean
  position: number
  target?: RuleTarget
  sources: ManagedSource[]
}

export type ManagedRevision = {
  revision: number
  activeRevision: number
  pending: boolean
}

export type ManagedSourceState = ManagedRevision & {
  groups: ManagedSourceGroup[]
}

export type ManagedRulesState = ManagedSourceState & {
  source?: string | null
  officialRevision?: string | null
  localRules: string[]
  unappliedLocalRules?: string[]
}

export type ManagedSourceChange =
  | { action: 'save-group'; id?: string; name: string; enabled: boolean; target?: RuleTarget }
  | { action: 'delete-group'; id: string }
  | { action: 'move-group'; id: string; position: number }
  | {
      action: 'save-source'
      groupId: string
      id?: string
      name: string
      enabled: boolean
      url?: string
      behavior?: RuleBehavior
      format?: RuleFormat
    }
  | { action: 'delete-source'; groupId: string; id: string }
  | { action: 'move-source'; groupId: string; id: string; toGroupId?: string; position: number }

export type ManagedPreview = {
  action: 'preview'
  groupId: string
  id?: string
  name: string
  url?: string
}

export type ManagedNode = {
  id: string
  name: string
  groupId: string | null
  sourceId: string
  health: 'unknown' | 'healthy' | 'degraded' | 'unhealthy'
  latencyMs: number | null
  score: number | null
  lastChecked: string | null
  eligible: boolean
}

export type ManagedNodesState = ManagedRevision & {
  activeId: string | null
  preferredId: string | null
  autoFallback: boolean
  fallbackIntervalSeconds?: number
  nodes: ManagedNode[]
}

export type ManagedNodeChange =
  | { action: 'select'; id: string; disconnect: boolean }
  | { action: 'probe'; id?: string }
  | { action: 'mode'; enabled: boolean }
  | { action: 'interval'; seconds: number }
