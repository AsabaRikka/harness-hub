export interface HubProject {
  id: string;
  path: string;
  path_key: string;
  folder_name: string;
  root_group: string;
  exists: boolean;
  display_name: string;
  codex_hint: string;
  category: string;
  collection?: string;
  tags: string[];
  summary: string;
  notes: string;
  status: 'active' | 'temp' | 'archived' | 'quarantined' | 'inactive';
  quarantine_path?: string;
  quarantine_op_id?: string;
  pinned: boolean;
  auto_named: boolean;
  has_memory: boolean;
  memory_enabled?: boolean;
  has_handoff: boolean;
  is_git?: boolean;
  top_items: string[];
  last_activity_ts: number;
  harnesses: string[];
  conversation_ids: string[];
  conversation_count: number;
  harness_counts: Record<string, number>;
}

export interface HubConversation {
  uid: string;
  harness: 'antigravity' | 'codex' | 'deepseek' | 't3code';
  harness_label: string;
  native_id: string;
  kind: string;
  title: string;
  preview: string;
  workspace_path: string;
  workspace_key: string;
  project_id: string;
  project_key: string;
  project_label: string;
  updated_ts: number;
  updated_at: string;
  status?: 'active' | 'archived' | 'quarantined';
  quarantine_op_id?: string;
  has_transcript: boolean;
}

export interface HubIndex {
  stats: {
    total_projects: number;
    active_projects?: number;
    named_projects: number;
    multi_harness_projects: number;
    total_conversations: number;
    active_conversations?: number;
    by_harness: Record<string, number>;
    unassigned_conversations: number;
    scanned_at: string;
  };
  categories: string[];
  projects: HubProject[];
  conversations: HubConversation[];
}

export interface HubMessage {
  role: 'user' | 'assistant';
  text: string;
  thinking?: string;
  timestamp?: string;
  model?: string;
}

export interface JournalOp {
  id: string;
  type: string;
  label: string;
  details: string;
  created_at: string;
  status: 'applied' | 'rolled_back';
  rolled_back_at: string;
  reversible: boolean;
  rollback_notes: string[];
}

export type GitProviderId = 'github' | 'gitee';

export interface GitProviderProfile {
  has_token: boolean;
  token_masked: string;
  username: string;
  email: string;
  default_private: boolean;
}

export type GitProvidersState = Record<GitProviderId, GitProviderProfile>;

export interface GitPublishResult {
  ok: boolean;
  provider: GitProviderId;
  owner: string;
  repo_slug: string;
  repo_url: string;
  web_url: string;
  branch: string;
  private: boolean;
  initialized: boolean;
  committed: boolean;
  repo_created: boolean;
  repo_existed: boolean;
  pushed: boolean;
  steps: string[];
}

export interface GitRepoSummary {
  id: string;
  display_name: string;
  folder_name: string;
  root_group: string;
  path: string;
  category: string;
  status: string;
  is_git: boolean;
  branch: string;
  dirty_count: number;
  staged_count: number;
  untracked_count: number;
  ahead: number;
  behind: number;
  remote_url: string;
  last_commit: { hash: string; short_hash: string; subject: string; rel_date: string; author: string } | null;
}

export interface GitDetails extends GitRepoSummary {
  changes: Array<{ code: string; label: string; path: string; staged: boolean; untracked: boolean }>;
  commits: Array<{ hash: string; short_hash: string; subject: string; rel_date: string; date: string; author: string }>;
  branches: Array<{ current: boolean; name: string }>;
  remotes: Array<{ name: string; url: string }>;
  has_gitignore: boolean;
}

export type NodeMode = 'local' | 'remote_agent' | 'mounted_dir' | 'harness_console';

export interface RemoteNode {
  id: string;
  name: string;
  mode: NodeMode;
  host?: string;
  port?: number;
  has_token?: boolean;
  token_masked?: string;
  mount_path?: string;
  remote_home?: string;
  hostname?: string;
  platform?: string;
  online: boolean;
  allow_terminal?: boolean;
  allow_write?: boolean;
  harnesses_detected?: string[];
  agent_version?: string;
  self_update_supported?: boolean;
  is_git_repo?: boolean;
  stats?: {
    total_projects?: number;
    active_projects?: number;
    total_conversations?: number;
    active_conversations?: number;
    by_harness?: Record<string, number>;
    scanned_at?: string;
  };
  last_synced_at?: string;
  last_error?: string;
}

export interface DiscoveredCandidate {
  name: string;
  host: string;
  port: number;
  mode: 'remote_agent' | 'mounted_dir' | 'harness_console';
  has_token: boolean;
  token_masked?: string;
  source: 'deskcraft' | 'tailscale';
  source_label: string;
  os?: string;
  tailscale_online: boolean;
  tailscale_active: boolean;
  already_added: boolean;
}

export interface NodesState {
  local: RemoteNode;
  nodes: RemoteNode[];
  discovered: DiscoveredCandidate[];
}

export type TaskStatus = 'backlog' | 'todo' | 'doing' | 'review' | 'done' | 'closed';
export type TaskPriority = 'P0' | 'P1' | 'P2' | 'P3';

export interface TaskHandoff {
  done: string;
  remaining: string;
  verified: string;
  next_step: string;
}

export interface TaskLinkedConv {
  uid: string;
  node_id: string;
  title: string;
  harness: string;
  linked_at: string;
}

export interface TaskComment {
  id: number;
  task_id: number;
  author: string;
  body: string;
  conv_uid?: string;
  node_id?: string;
  conv_title?: string;
  created_at: string;
}

export interface HubTask {
  id: number;
  project_key: string;
  project_id: string;
  title: string;
  description: string;
  status: TaskStatus;
  priority: TaskPriority;
  human_only: boolean;
  tags: string[];
  waits_on: number[];
  blocking_ids: number[];
  is_blocked: boolean;
  assignee: string;
  url: string;
  handoff: TaskHandoff | null;
  linked_convs?: TaskLinkedConv[];
  source_key?: string;
  target_node_id?: string;
  run_state?: '' | 'running' | 'quota_paused' | 'failed';
  last_run_error?: string;
  version: number;
  comment_count: number;
  created_at: string;
  updated_at: string;
  completed_at: string;
  comments?: TaskComment[];
}

export interface TaskRunnerConfig {
  enabled: boolean;
  poll_interval_sec: number;
  max_concurrent: number;
  sandbox_mode: 'read-only' | 'workspace-write' | 'danger-full-access';
  model: string;
  timeout_sec: number;
  default_node_id: string;
  paused_until: number;
  paused_remaining_sec?: number;
  pause_reason: string;
  last_tick_at: string;
  last_error: string;
}

export interface TaskRunnerNodeCap {
  id: string;
  name: string;
  host?: string;
  port?: number;
  online: boolean;
  has_codex: boolean;
  codex_version: string;
  busy: boolean;
  active_task_id?: number | null;
}

export interface TaskRunnerJob {
  task_id: number;
  title: string;
  project_key: string;
  node_id: string;
  node_name: string;
  triggered_by: string;
  started_at: string;
}

export interface TaskRunnerStatus {
  ok: boolean;
  config: TaskRunnerConfig;
  running_jobs: TaskRunnerJob[];
  nodes: TaskRunnerNodeCap[];
}

export interface TaskBoardCounts {
  backlog: number;
  todo: number;
  doing: number;
  review: number;
  done: number;
  closed: number;
  active: number;
}

export interface TaskMcpConfig {
  ok: boolean;
  mcp_url: string;
  auth_required_public: boolean;
  tools: Array<{ name: string; description: string }>;
  http_config_json: string;
  stdio_config_json: string;
  codex_toml: string;
}

export interface AgentWhoami {
  ok: boolean;
  is_cloud_console: boolean;
  is_desktop: boolean;
  client_ip?: string;
  client_name?: string;
  client_os?: string;
  agent_online: boolean;
  node_id?: string;
  cloud_url?: string;
  download_bat_url?: string;
  download_sh_url?: string;
  win_cmd?: string;
  unix_cmd?: string;
}

export interface CloudSyncConfig {
  host: string;
  port: number;
  username: string;
  auth_mode: 'key' | 'password';
  key_path: string;
  has_password?: boolean;
  remote_dir: string;
  last_connected_at: string;
  last_push_at: string;
  last_pull_at: string;
}

export interface SshHostPreset {
  alias: string;
  hostname: string;
  user: string;
  port: number;
  identity_file: string;
}

export interface CloudProjectEntry {
  slug: string;
  display_name: string;
  folder_name: string;
  root_group: string;
  category: string;
  summary: string;
  git_remote_url: string;
  git_branch: string;
  github_url?: string;
  gitee_url?: string;
  source_host: string;
  source_path: string;
  updated_at: string;
  has_memory: boolean;
  bundle_bytes?: number;
  counts: {
    total: number;
    antigravity: number;
    codex: number;
    deepseek: number;
    t3code?: number;
  };
  local_exists: boolean;
  local_path: string;
  local_has_git: boolean;
  local_conv_count: number;
  local_project_id: string;
}

export interface SlimTidyProjectPlan {
  id: string;
  display_name: string;
  folder_name: string;
  path: string;
  exists: boolean;
  cache_items: Array<{ rel: string; path: string; kind: 'dir' | 'file'; bytes: number; reason: string }>;
  heavy_items: Array<{ rel: string; path: string; kind: 'dir' | 'file'; bytes: number; reason: string }>;
  tidy_moves: Array<{ src: string; dst: string; rel_src: string; rel_dst: string; target_dir: string; reason: string; bytes: number }>;
  empty_dirs: string[];
  needs_gitignore: boolean;
  cache_bytes: number;
  heavy_bytes: number;
  reclaim_bytes: number;
  action_count: number;
}

export interface SlimTidyPreviewResult {
  ok: boolean;
  summary: {
    project_count: number;
    actionable_projects: number;
    total_reclaim_bytes: number;
    total_cache_bytes: number;
    total_heavy_bytes: number;
    total_cache_items: number;
    total_heavy_items: number;
    total_tidy_moves: number;
    total_empty_dirs: number;
    total_gitignore_adds: number;
  };
  projects: SlimTidyProjectPlan[];
}

export interface UsefulPromptItem {
  turn: number;
  title?: string;
  category: string;
  score: number;
  prompt: string;
  full_prompt: string;
  reason: string;
  timestamp?: string;
  session_title?: string;
  harness?: string;
}

export interface SessionExecutiveSummary {
  one_liner: string;
  key_themes: Array<{ title: string; desc: string; count?: number }>;
  highlights: string[];
  top_prompts: UsefulPromptItem[];
  next_steps: string[];
  ai_polished?: boolean;
  ai_model?: string;
}

export interface ProjectExecutiveBrief {
  one_liner: string;
  tech_stack: string[];
  core_features: Array<{ title: string; desc: string; count?: number }>;
  milestones: string[];
  directory_map: Array<{ name: string; role: string }>;
  status_note: string;
  ai_polished?: boolean;
  ai_model?: string;
}

export interface SessionTimelineStep {
  turn: number;
  request: string;
  outcome: string;
  files: string[];
  tool_steps: number;
  timestamp?: string;
}

export interface SessionReportResult {
  ok: boolean;
  op_id?: string;
  written_path?: string;
  conversation: HubConversation;
  executive_summary?: SessionExecutiveSummary;
  stats: {
    total_messages: number;
    user_turns: number;
    tool_steps: number;
    total_chars: number;
    useful_prompts_count: number;
    files_count: number;
    commands_count: number;
    achievements_count: number;
    models: string[];
  };
  tasks_timeline: SessionTimelineStep[];
  useful_prompts: UsefulPromptItem[];
  deliverables: {
    achievements: string[];
    file_groups: Record<string, string[]>;
    files_total: number;
    commands: string[];
  };
  git_commits: Array<{ hash: string; date: string; subject: string }>;
  markdown: string;
}

export interface ProjectSummaryBundle {
  ok: boolean;
  op_id?: string;
  index?: HubIndex;
  project: HubProject;
  project_brief?: ProjectExecutiveBrief;
  project_summary_md?: string;
  stats: {
    total_conversations: number;
    unique_conversations: number;
    skipped_mirrors: number;
    total_messages: number;
    total_turns: number;
    total_tools: number;
    files_count: number;
    prompts_count: number;
    git_commits_count: number;
  };
  sessions_overview: Array<{
    uid: string;
    title: string;
    harness: string;
    harness_label: string;
    updated_at: string;
    messages: number;
    turns: number;
    tool_steps: number;
    goals: string[];
    outcomes: string[];
  }>;
  useful_prompts: UsefulPromptItem[];
  git_commits: Array<{ hash: string; date: string; subject: string }>;
  handoff_doc: string;
  handoff_prompt: string;
  memory_md: string;
  include_memory: boolean;
  memory_enabled: boolean;
  written_files?: {
    project_summary?: string;
    handoff?: string;
    prompt?: string;
    memory?: string;
    bridges?: string[];
  };
}

export interface ModelPriceRule {
  id: string;
  label: string;
  match: string[];
  input_per_m: number;
  cache_read_per_m: number;
  output_per_m: number;
  context_window: number;
}

export interface PricingConfig {
  usd_to_cny: number;
  default_currency: 'CNY' | 'USD';
  models: ModelPriceRule[];
}

export interface ContextBreakdownItem {
  key: string;
  label: string;
  color: string;
  tokens: number;
  pct: number;
  is_reserve?: boolean;
}

export interface TrajectoryPoint {
  step: number;
  context: number;
  new_input: number;
  cache_read: number;
  output: number;
  ts: string;
}

export interface ConversationTelemetry {
  model: string;
  pricing_label: string;
  pricing_id: string;
  usd_to_cny: number;
  api_calls: number;
  turns: number;
  tool_calls: number;
  new_input_tokens: number;
  cache_read_tokens: number;
  total_prompt_tokens: number;
  output_tokens: number;
  reasoning_tokens: number;
  total_tokens: number;
  cache_hit_pct: number;
  current_context: number;
  peak_context: number;
  start_context: number;
  context_window: number;
  context_used_pct: number;
  context_remaining: number;
  cost_usd: number;
  cost_cny: number;
  recorded_cost_usd: number;
  new_input_cost_usd: number;
  new_input_cost_cny: number;
  cache_read_cost_usd: number;
  cache_read_cost_cny: number;
  output_cost_usd: number;
  output_cost_cny: number;
  cache_saved_usd: number;
  cache_saved_cny: number;
  avg_step_cost_usd: number;
  avg_step_cost_cny: number;
  est_next_turn_usd: number;
  est_next_turn_cny: number;
  context_breakdown: ContextBreakdownItem[];
  trajectory: TrajectoryPoint[];
  meta_counts: { skills: number; mcp_servers: number; rules: number };
}

export interface TokenOverviewItem {
  uid: string;
  harness: string;
  harness_label: string;
  title: string;
  project_id: string;
  project_label: string;
  updated_ts: number;
  updated_at: string;
  model: string;
  pricing_label: string;
  api_calls: number;
  turns: number;
  tool_calls: number;
  new_input_tokens: number;
  cache_read_tokens: number;
  output_tokens: number;
  total_tokens: number;
  cache_hit_pct: number;
  current_context: number;
  peak_context: number;
  context_window: number;
  context_used_pct: number;
  cost_usd: number;
  cost_cny: number;
  cache_saved_usd: number;
  cache_saved_cny: number;
  is_mirror?: boolean;
  mirror_source_uid?: string;
  mirror_source_label?: string;
  ref_total_tokens?: number;
  ref_cache_read_tokens?: number;
  ref_cache_hit_pct?: number;
  ref_context_used_pct?: number;
  ref_cost_cny?: number;
  ref_cost_usd?: number;
}

export interface TokenOverview {
  pricing: PricingConfig;
  totals: {
    cost_usd: number;
    cost_cny: number;
    cache_saved_usd: number;
    cache_saved_cny: number;
    new_input_tokens: number;
    cache_read_tokens: number;
    output_tokens: number;
    total_tokens: number;
    api_calls: number;
    conversations_with_data: number;
    cache_hit_pct: number;
  };
  by_harness: Record<string, { count: number; cost_usd: number; cost_cny: number; cache_saved_cny: number; total_tokens: number }>;
  top_projects: Array<{ project_id: string; project_label: string; count: number; cost_cny: number; cost_usd: number; total_tokens: number }>;
  conversations: TokenOverviewItem[];
  computed_at: string;
}

export interface TokenSavingFinding {
  code: string;
  severity: 'high' | 'medium' | 'low' | 'info';
  title: string;
  detail: string;
  action: string;
  est_savings_cny: number;
}

export interface TakeoverEstimate {
  old_context_tokens: number;
  new_context_tokens: number;
  context_reduction_pct: number;
  saved_tokens_per_call: number;
  saved_tokens_10_turns: number;
  saved_tokens_20_turns: number;
  saved_usd_10_turns: number;
  saved_cny_10_turns: number;
  saved_usd_20_turns: number;
  saved_cny_20_turns: number;
  model: string;
  blended_usd_per_m: number;
}

export interface TakeoverResponse {
  ok: boolean;
  preview_only: boolean;
  title: string;
  project_id: string;
  project_label: string;
  project_path: string;
  source_conv_uid?: string;
  prompt_markdown: string;
  key_files?: string[];
  handoff_path?: string;
  memory_path?: string;
  estimate: TakeoverEstimate;
  client_locks?: { codex: boolean };
  created?: Array<{ harness: string; harness_label: string; native_id: string; uid: string; mode: string }>;
  skipped?: Array<{ harness: string; harness_label: string; reason: string }>;
  index?: HubIndex;
}

export interface ConversationOptimization {
  is_mirror?: boolean;
  health_score: number;
  severity: 'high' | 'medium' | 'low' | 'info';
  est_savings_cny: number;
  est_savings_usd: number;
  est_savings_pct: number;
  badges: string[];
  findings: TokenSavingFinding[];
  quick_prompt: string;
  takeover_estimate?: TakeoverEstimate;
}

export interface HotConversationOptimization extends ConversationOptimization {
  uid: string;
  title: string;
  harness: string;
  harness_label: string;
  project_id: string;
  project_label: string;
  model: string;
  cost_cny: number;
  cost_usd: number;
  total_tokens: number;
  context_used_pct: number;
  cache_hit_pct: number;
  api_calls: number;
}

export interface ProjectOptimizationReport {
  project_id: string;
  project_label: string;
  path: string;
  root_group: string;
  status: string;
  has_memory: boolean;
  conv_count: number;
  api_calls: number;
  total_tokens: number;
  cost_cny: number;
  cost_usd: number;
  max_context_pct: number;
  est_savings_cny: number;
  est_savings_usd: number;
  est_savings_pct: number;
  health_score: number;
  severity: 'high' | 'medium' | 'low';
  recommendations: TokenSavingFinding[];
  hot_conversations: HotConversationOptimization[];
  quick_prompt: string;
  takeover_estimate?: TakeoverEstimate;
}

export interface TokenSavingsReport {
  computed_at: string;
  summary: {
    total_cost_cny: number;
    total_cost_usd: number;
    total_tokens: number;
    est_savings_cny: number;
    est_savings_usd: number;
    est_savings_pct: number;
    health_score: number;
    analyzed_projects: number;
    analyzed_conversations: number;
    high_risk_projects: number;
    high_risk_conversations: number;
  };
  global_recommendations: TokenSavingFinding[];
  projects: ProjectOptimizationReport[];
  top_conversations: HotConversationOptimization[];
}

