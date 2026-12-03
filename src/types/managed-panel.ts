export type ManagedSourceKind = 'subscriptions' | 'rules'
export const ruleTargets = ['DIRECT', '出口'] as const
export type RuleTarget = (typeof ruleTargets)[number]
export type RuleBehavior = 'domain' | 'ipcidr'
export type RuleFormat = 'yaml' | 'text' | 'mrs'

export type MixedPortPublication = {
  address: string
  port: number
  loopback: boolean
  wildcard: boolean
}

export type ManagedSubscriptionUsage = {
  uploadBytes?: number
  downloadBytes?: number
  totalBytes?: number
  expiresAt?: string
}

export type ManagedSubscriptionPreviewSummary = {
  source: 'fresh' | 'cache'
  checkedAt: string
  reachable: number
  total: number
}

export type ManagedSubscriptionMetadata = {
  lastSuccessAt: string | null
  usage: ManagedSubscriptionUsage | null
  usageRecorded?: boolean
  lastPreview: ManagedSubscriptionPreviewSummary | null
  lastAttempt?: ManagedSubscriptionPreviewAttempt | null
}

export type ManagedSubscriptionPreviewIssue = {
  stage: 'request' | 'download' | 'parse' | 'startup' | 'probe'
  code:
    | 'invalid_request' | 'request_failed' | 'busy' | 'shutdown' | 'timeout' | 'http_error' | 'too_large'
    | 'download_failed' | 'invalid_source' | 'core_unavailable' | 'probe_unavailable'
  status?: number
}

export type ManagedSubscriptionPreviewAttempt = {
  status: 'ok' | 'error'
  checkedAt: string
  elapsedMs: number
  source?: 'fresh' | 'cache'
  issue?: ManagedSubscriptionPreviewIssue
}

export type ManagedSubscriptionPreview = {
  name: string
  source: 'fresh' | 'cache'
  nodes: { name: string; type: string; delayMs: number | null }[]
  checkedAt?: string
  elapsedMs?: number
  sourceCheckedAt?: string | null
  usage?: ManagedSubscriptionUsage | null
  usageRecorded?: boolean
  warning?: ManagedSubscriptionPreviewIssue
}

export type ManagedSubscriptionPreviewFailure = {
  issue: ManagedSubscriptionPreviewIssue
  checkedAt: string
  elapsedMs: number
  lastResult?: ManagedSubscriptionPreview
}

export type ManagedSource = {
  id: string
  name: string
  host: string
  enabled: boolean
  position: number
  cached: boolean
  lastError?: string | null
  subscriptionMetadata?: ManagedSubscriptionMetadata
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
  rulesPending?: boolean
}

export type ManagedSourceState = ManagedRevision & {
  groups: ManagedSourceGroup[]
}

export type ManagedRulesState = ManagedSourceState & {
  source?: string | null
  officialRevision?: string | null
  localRules: string[]
  localConflicts?: LocalRuleConflict[]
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

export type ExitVerification = {
  nodeId: string
  selectionId: string
  previousId: string | null
  status: 'pending' | 'verified' | 'failed'
  checkedAt: string | null
  reason: 'proxy' | 'tls' | 'timeout' | 'http' | 'route' | 'unconfirmed' | 'interrupted' | null
}

export type ManagedNodesState = ManagedRevision & {
  exitVerification?: ExitVerification | null
  activeId: string | null
  preferredId: string | null
  autoFallback: boolean
  fallbackIntervalSeconds?: number
  nodes: ManagedNode[]
}

export type ManagedNodeChange =
  | { action: 'select'; id: string; disconnect: boolean; rollbackOf?: string }
  | { action: 'probe'; id?: string }
  | { action: 'mode'; enabled: boolean }
  | { action: 'interval'; seconds: number }

export type LocalRuleConflict = {
  first: number
  second: number
  target: RuleTarget
  relation: 'duplicate' | 'same-condition' | 'covered' | 'partial'
}

export type LocalRuleValidation =
  | { valid: true; conflicts: LocalRuleConflict[] }
  | { valid: false; error: 'syntax' | 'target' | 'domain' | 'cidr' | 'type' }

export type RulePreviewRow = {
  position: number
  rule: string
  target: string
  kind: 'private' | 'local' | 'group' | 'builtin' | 'udp'
  groupName?: string
  localIndex?: number
  providerCount?: number
}

export type RuleMergePreview = {
  previewId: string
  revision: number
  activeRevision: number
  ttlSeconds: number
  subscriptionsPending: boolean
  warnings: { source: string; group: string | null }[]
  conflicts: LocalRuleConflict[]
  rows: RulePreviewRow[]
  diff: {
    before: RulePreviewRow | null
    after: RulePreviewRow | null
    changes: ('added' | 'removed' | 'target' | 'provider' | 'moved')[]
  }[]
}
