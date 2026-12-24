export type HarnessId = 'codex' | 'antigravity' | 'deepseek' | 't3code';

export type SkillGrade = 'S' | 'A' | 'B' | 'C' | 'D' | 'F';

export type SkillVerdict = 'keep' | 'optimize' | 'review' | 'prune';

export type SkillIssueCode =
  | 'broken_link'
  | 'missing_skill_md'
  | 'missing_frontmatter'
  | 'weak_trigger'
  | 'no_boundaries'
  | 'token_bloat'
  | 'missing_dependency'
  | 'duplicate_shadow'
  | 'overlap_conflict'
  | 'stub_content'
  | 'vague_instructions';

export interface SkillAuditIssue {
  code: SkillIssueCode;
  severity: 'critical' | 'warning' | 'info';
  title: string;
  detail: string;
  suggestion: string;
}

export interface SkillAuditDimensions {
  triggerClarity: number;
  actionability: number;
  tokenEconomy: number;
  assetHealth: number;
  uniqueness: number;
  specCompliance: number;
}

export interface SkillOverlapPeer {
  skillId: string;
  name: string;
  harness: HarnessId;
  similarity: number;
}

export interface SkillAuditResult {
  score: number;
  grade: SkillGrade;
  verdict: SkillVerdict;
  verdictLabel: string;
  dimensions: SkillAuditDimensions;
  issues: SkillAuditIssue[];
  strengths: string[];
  tokenEstimate: number;
  lineCount: number;
  charCount: number;
  hasScripts: boolean;
  hasReferences: boolean;
  scriptFiles: string[];
  referenceFiles: string[];
  requiredTools: Array<{ name: string; installed: boolean }>;
  triggerKeywords: string[];
  negativeBoundaryFound: boolean;
  duplicateGroupId: string | null;
  duplicateOf: string[];
  overlapPeers: SkillOverlapPeer[];
}

export interface SkillSectionMeta {
  level: number;
  title: string;
  lineStart: number;
  tokenEstimate: number;
}

export interface SkillItem {
  id: string;
  slug: string;
  name: string;
  description: string;
  harness: HarnessId;
  sourceType: 'user' | 'shared-agents' | 'builtin' | 'plugin' | 'system';
  sourceLabel: string;
  dirPath: string;
  skillMdPath: string;
  isSymlink: boolean;
  symlinkTarget: string | null;
  symlinkBroken: boolean;
  enabled: boolean;
  toggleable: boolean;
  contentHash: string;
  updatedAt: number;
  audit: SkillAuditResult;
  sections: SkillSectionMeta[];
}

export interface SkillDetail extends SkillItem {
  content: string;
  frontmatter: Record<string, string>;
  files: Array<{ name: string; relPath: string; size: number; isDir: boolean }>;
}

export interface McpProbeResult {
  status: 'online' | 'offline' | 'error' | 'ready';
  latencyMs: number;
  message: string;
  checkedAt: number;
  details?: string;
}

export interface McpServerItem {
  id: string;
  name: string;
  harness: HarnessId;
  sourceFile: string;
  transport: 'stdio' | 'http' | 'sse' | 'unknown';
  command?: string;
  args?: string[];
  url?: string;
  envKeys: string[];
  envMasked: Record<string, string>;
  enabled: boolean;
  toggleable: boolean;
  description?: string;
  timeoutSec?: number;
  dbId?: string;
  lastProbe?: McpProbeResult;
}

export interface PluginItem {
  id: string;
  name: string;
  displayName: string;
  harness: HarnessId;
  kind: 'plugin' | 'mini_app' | 'sidecar';
  source: string;
  version?: string;
  description?: string;
  enabled: boolean;
  toggleable: boolean;
  path?: string;
  url?: string;
  bundledSkills: string[];
  bundledMcps: string[];
  bundledSidecars: string[];
}

export interface HarnessSummary {
  id: HarnessId;
  name: string;
  detected: boolean;
  configPaths: string[];
  skillCount: number;
  enabledSkillCount: number;
  mcpCount: number;
  enabledMcpCount: number;
  pluginCount: number;
  enabledPluginCount: number;
  avgSkillScore: number;
  pruneCandidateCount: number;
  totalSkillTokens: number;
}

export interface InventorySnapshot {
  generatedAt: number;
  harnesses: HarnessSummary[];
  skills: SkillItem[];
  mcps: McpServerItem[];
  plugins: PluginItem[];
  duplicateGroups: Array<{
    hash: string;
    name: string;
    members: Array<{ skillId: string; harness: HarnessId; dirPath: string; enabled: boolean }>;
  }>;
  stats: {
    totalSkills: number;
    uniqueSkills: number;
    enabledSkills: number;
    pruneCandidates: number;
    brokenLinks: number;
    tokenBloatCount: number;
    avgScore: number;
    totalTokensEnabled: number;
    gradeDistribution: Record<SkillGrade, number>;
  };
}

export interface TriggerSimulationMatch {
  skillId: string;
  name: string;
  slug: string;
  harness: HarnessId;
  score: number;
  confidence: 'high' | 'medium' | 'low';
  matchedTerms: string[];
  negativeHit: boolean;
  enabled: boolean;
  tokenEstimate: number;
  auditGrade: SkillGrade;
  auditScore: number;
  description: string;
}

export interface TriggerSimulationResult {
  prompt: string;
  harnessFilter: HarnessId | 'all';
  matches: TriggerSimulationMatch[];
  conflicts: Array<{
    skillAId: string;
    skillAName: string;
    skillBId: string;
    skillBName: string;
    reason: string;
    scoreGap: number;
  }>;
  summary: string;
}

export interface SkillTestCase {
  id: string;
  kind: 'positive' | 'boundary' | 'stress';
  label: string;
  prompt: string;
  expectedBehavior: string;
  rubricChecks: string[];
}

export interface SkillTestCaseResult {
  caseId: string;
  kind: 'positive' | 'boundary' | 'stress';
  label: string;
  prompt: string;
  triggerScore: number;
  wouldTrigger: boolean;
  withSkillOutput: string;
  baselineOutput: string;
  withSkillScore: number;
  baselineScore: number;
  gainDelta: number;
  latencyMs: number;
  injectedTokens: number;
  rubricResults: Array<{ label: string; passed: boolean; note: string }>;
  sectionHits: Array<{ title: string; hit: boolean; weight: number }>;
}

export interface SkillTestRunResult {
  skillId: string;
  skillName: string;
  harness: HarnessId;
  mode: 'live-llm' | 'dry-run';
  model?: string;
  timestamp: number;
  cases: SkillTestCaseResult[];
  overallWithSkill: number;
  overallBaseline: number;
  overallGain: number;
  tokenEfficiencyRatio: number;
  recommendation: 'keep' | 'optimize' | 'prune';
  recommendationText: string;
  scriptDryRun: Array<{ file: string; syntaxOk: boolean; message: string }>;
}

export interface LlmConfig {
  baseUrl: string;
  apiKey: string;
  model: string;
}

export interface QuarantineEntry {
  id: string;
  assetType?: 'skill' | 'mcp' | 'plugin';
  skillName: string;
  slug: string;
  harness: HarnessId;
  originalPath: string;
  quarantinePath: string;
  quarantinedAt: number;
  reason: string;
  auditScore: number;
}

export interface AuditLogEntry {
  id: string;
  timestamp: number;
  action: string;
  target: string;
  harness: HarnessId | 'all';
  detail: string;
  backupPath?: string;
}

export type PromptCategory =
  | 'dev'
  | 'writing'
  | 'visual'
  | 'research'
  | 'workflow'
  | 'general';

export interface MinedPromptVariant {
  text: string;
  harness: HarnessId;
  timestamp: number;
}

export interface MinedPromptCluster {
  id: string;
  representative: string;
  template: string;
  variables: string[];
  category: PromptCategory;
  categoryLabel: string;
  count: number;
  harnessCounts: Record<HarnessId, number>;
  lastUsedAt: number;
  reuseScore: number;
  variants: MinedPromptVariant[];
  savedPromptId?: string;
}

export interface NativeHarnessPrompt {
  id: string;
  title: string;
  content: string;
  harness: HarnessId;
  sourceLabel: string;
  kind: 'prompt' | 'assistant_system';
  updatedAt: number;
}

export interface PromptMiningSnapshot {
  scannedAt: number;
  totalMessagesScanned: number;
  filteredNoiseCount: number;
  harnessMessageCounts: Record<HarnessId, number>;
  clusters: MinedPromptCluster[];
  nativePrompts: NativeHarnessPrompt[];
}

export interface SavedPromptItem {
  id: string;
  title: string;
  content: string;
  category: PromptCategory;
  tags: string[];
  variables: string[];
  pinned: boolean;
  usageCount: number;
  sourceHarness: HarnessId | 'all';
  origin: 'manual' | 'mined' | 'imported';
  createdAt: number;
  updatedAt: number;
}

