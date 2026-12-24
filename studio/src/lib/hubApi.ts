import { getNodeHeaders } from './nodeContext';
import { describeApiOperation, failOperation, finishOperation, startOperation } from './progressBus';
import type {
  HubProject,
  HubConversation,
  HubIndex,
  HubMessage,
  JournalOp,
  GitProviderId,
  GitProviderProfile,
  GitProvidersState,
  GitPublishResult,
  GitRepoSummary,
  GitDetails,
  NodeMode,
  RemoteNode,
  DiscoveredCandidate,
  NodesState,
  TaskStatus,
  TaskPriority,
  TaskHandoff,
  TaskLinkedConv,
  TaskComment,
  HubTask,
  TaskRunnerConfig,
  TaskRunnerNodeCap,
  TaskRunnerJob,
  TaskRunnerStatus,
  TaskBoardCounts,
  TaskMcpConfig,
  AgentWhoami,
  CloudSyncConfig,
  SshHostPreset,
  CloudProjectEntry,
  SlimTidyProjectPlan,
  SlimTidyPreviewResult,
  UsefulPromptItem,
  SessionExecutiveSummary,
  ProjectExecutiveBrief,
  SessionTimelineStep,
  SessionReportResult,
  ProjectSummaryBundle,
  ModelPriceRule,
  PricingConfig,
  ContextBreakdownItem,
  TrajectoryPoint,
  ConversationTelemetry,
  TokenOverviewItem,
  TokenOverview,
  TokenSavingFinding,
  TakeoverEstimate,
  TakeoverResponse,
  ConversationOptimization,
  HotConversationOptimization,
  ProjectOptimizationReport,
  TokenSavingsReport,
} from './hubTypes';

export * from './hubTypes';
export * from './hubFormat';

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const desc = describeApiOperation(url, init?.method || 'GET', init?.body);
  const opId = desc ? startOperation(desc.label, desc.detail) : null;
  try {
    const res = await fetch(url, {
      headers: { 'Content-Type': 'application/json', ...getNodeHeaders(), ...(init?.headers || {}) },
      ...init,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok || (data?.error && !data?.needs_bootstrap && !data?.is_git_repo)) {
      const errMsg = data?.error || `请求失败 (${res.status})`;
      if (opId) failOperation(opId, errMsg);
      throw new Error(errMsg);
    }
    if (opId) finishOperation(opId);
    return data as T;
  } catch (err: any) {
    if (opId) failOperation(opId, err?.message || '网络请求异常');
    throw err;
  }
}

export const hubApi = {
  getIndex: () => req<HubIndex>('/api/index'),
  rescan: () => req<{ ok: boolean; index: HubIndex }>('/api/scan', { method: 'POST', body: '{}' }),
  getConfig: () => req<any>('/api/config'),
  saveConfig: (payload: any) => req<{ ok: boolean; op_id?: string; config: any; index: HubIndex }>('/api/config', { method: 'POST', body: JSON.stringify(payload) }),

  updateProject: (payload: any) => req<{ ok: boolean; op_id?: string; index: HubIndex }>('/api/projects/update', { method: 'POST', body: JSON.stringify(payload) }),
  renameProject: (payload: { id: string; new_name: string; sync_native?: boolean; rename_folder?: boolean }) =>
    req<{ ok: boolean; op_id?: string; result: any; index: HubIndex }>('/api/projects/rename', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  createProject: (payload: any) => req<{ ok: boolean; op_id?: string; created: any; index: HubIndex }>('/api/projects/create', { method: 'POST', body: JSON.stringify(payload) }),
  autoName: (only_unnamed = true, apply = false) =>
    req<{ ok: boolean; op_id?: string; applied_count: number; suggestions: any[]; index?: HubIndex }>('/api/projects/auto-name', {
      method: 'POST',
      body: JSON.stringify({ only_unnamed, apply }),
    }),
  openFolder: (id: string) =>
    req<{ ok: boolean; opened?: string; headless_desktop?: boolean; hint?: string }>('/api/projects/open-folder', {
      method: 'POST',
      body: JSON.stringify({ id }),
    }),

  previewRelocate: (payload: { id?: string; old_path?: string; new_path: string }) =>
    req<{ ok: boolean; preview: any }>('/api/projects/relocate/preview', { method: 'POST', body: JSON.stringify(payload) }),
  executeRelocate: (payload: { id?: string; old_path?: string; new_path: string; move_files?: boolean }) =>
    req<{ ok: boolean; op_id?: string; result: any; index: HubIndex; config?: any }>('/api/projects/relocate/execute', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  previewMergeProjects: (source_id: string, target_id: string) =>
    req<{ ok: boolean; preview: any }>('/api/projects/merge/preview', {
      method: 'POST',
      body: JSON.stringify({ source_id, target_id }),
    }),
  executeMergeProjects: (payload: {
    source_id: string;
    target_id: string;
    conflict_strategy?: 'subdir_on_conflict' | 'all_into_subdir' | 'skip_existing';
    merge_folders?: boolean;
    remove_empty_source?: boolean;
    new_target_name?: string;
  }) =>
    req<{ ok: boolean; op_id?: string; result: any; index: HubIndex }>('/api/projects/merge/execute', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  getConversationMessages: (uid: string, overrideNodeId?: string) =>
    req<{ conversation: HubConversation; messages: HubMessage[]; thinking_count: number; markdown: string }>(
      `/api/conversations/messages?uid=${encodeURIComponent(uid)}`,
      overrideNodeId ? { headers: { 'X-Harness-Node': overrideNodeId } } : undefined
    ),
  renameConversation: (uid: string, new_title: string) =>
    req<{ ok: boolean; op_id?: string; result: any; index: HubIndex }>('/api/conversations/rename', {
      method: 'POST',
      body: JSON.stringify({ uid, new_title }),
    }),
  moveConversation: (uid: string, target_project_id: string) =>
    req<{ ok: boolean; op_id?: string; result: any; index: HubIndex }>('/api/conversations/move', {
      method: 'POST',
      body: JSON.stringify({ uid, target_project_id }),
    }),
  projectLifecycle: (
    id: string,
    action: 'archive' | 'unarchive' | 'sleep' | 'wake' | 'quarantine' | 'restore' | 'delete' | 'purge',
    move_disk = false
  ) =>
    req<{ ok: boolean; op_id?: string; result?: any; rollback?: any; index: HubIndex }>('/api/projects/lifecycle', {
      method: 'POST',
      body: JSON.stringify({ id, action, move_disk }),
    }),

  batchProjectLifecycle: (payload: {
    ids: string[];
    action: 'archive' | 'unarchive' | 'sleep' | 'wake' | 'quarantine' | 'restore' | 'delete' | 'purge';
    move_disk?: boolean;
  }) =>
    req<{
      ok: boolean;
      op_id?: string;
      action: string;
      succeeded: number;
      failed: number;
      errors: string[];
      index: HubIndex;
    }>('/api/projects/batch-lifecycle', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  conversationLifecycle: (
    uid: string,
    action: 'archive' | 'unarchive' | 'quarantine' | 'restore' | 'delete'
  ) =>
    req<{ ok: boolean; op_id?: string; result?: any; rollback?: any; index: HubIndex }>('/api/conversations/lifecycle', {
      method: 'POST',
      body: JSON.stringify({ uid, action }),
    }),

  batchConversations: (payload: {
    uids: string[];
    action: 'move' | 'archive' | 'unarchive' | 'quarantine' | 'restore' | 'delete';
    target_project_id?: string;
  }) =>
    req<{
      ok: boolean;
      op_id?: string;
      succeeded: number;
      skipped: number;
      errors: string[];
      target_name?: string;
      index: HubIndex;
    }>('/api/conversations/batch', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  linkConversation: (uid: string, project_id: string) =>
    req<{ ok: boolean; op_id?: string; index: HubIndex }>('/api/conversations/link', { method: 'POST', body: JSON.stringify({ uid, project_id }) }),
  deepSearch: (q: string) => req<{ query: string; hits: any[] }>(`/api/search?q=${encodeURIComponent(q)}`),

  syncAgCodex: (payload?: { dry_run?: boolean; include_stale?: boolean; verify_only?: boolean }) =>
    req<{
      ok: boolean;
      op_id?: string;
      summary?: {
        dry_run: boolean;
        backup_dir?: string;
        project_alignment?: any;
        plan?: {
          ag_to_codex_create: number;
          ag_to_codex_update: number;
          codex_to_ag_create: number;
          codex_to_ag_update: number;
        };
        applied?: {
          ag_to_codex_created: number;
          ag_to_codex_updated: number;
          codex_to_ag_created: number;
          codex_to_ag_updated: number;
        };
        deferred_locked?: string[];
        errors?: string[];
        note?: string;
      };
      verify?: {
        integrity?: Record<string, any>;
        projects?: {
          hub_active_count: number;
          ag_active_count: number;
          codex_local_projects_count: number;
          codex_config_trusted_count: number;
          missing_in_ag: string[];
          missing_in_codex: string[];
        };
        conversations?: {
          ag_active_in_projects: number;
          codex_active_in_projects: number;
          missing_in_codex: string[];
          stale_in_codex: string[];
          missing_in_ag: string[];
          stale_in_ag: string[];
          double_mirror_count: number;
          misassigned_in_codex: number;
        };
      };
      index?: HubIndex;
      node?: RemoteNode;
      remote_node?: { id: string; name: string; mode: string; bundle?: string };
    }>('/api/sync/ag-codex', {
      method: 'POST',
      body: JSON.stringify(payload || {}),
    }),
  nativeSync: (payload: { uid?: string; project_id?: string; target_harness: string }) =>
    req<{ ok: boolean; op_id?: string; result?: any; synced_count?: number; index?: HubIndex }>('/api/sync/native', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  generateHandoff: (payload: {
    uid: string;
    target_harness: string;
    mode?: 'distill' | 'full';
    recent_turns?: number;
    write_to_project?: boolean;
    extra_note?: string;
  }) =>
    req<{ ok: boolean; op_id?: string; mode?: string; markdown: string; written_path?: string }>('/api/handoff/generate', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  summarizeSession: (payload: {
    uid: string;
    write_to_project?: boolean;
    use_ai?: boolean;
    llm_config?: { base_url?: string; api_key?: string; model?: string };
  }) =>
    req<SessionReportResult>('/api/summary/session', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  summarizeProject: (payload: {
    project_id: string;
    include_memory?: boolean;
    enable_memory_bridge?: boolean;
    write_files?: boolean;
    target_harness?: string;
    use_ai?: boolean;
    llm_config?: { base_url?: string; api_key?: string; model?: string };
    project_summary_md?: string;
    handoff_doc?: string;
    handoff_prompt?: string;
    memory_md?: string;
  }) =>
    req<ProjectSummaryBundle>('/api/summary/project', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getProjectMemory: (id: string) =>
    req<{
      project: HubProject;
      memory_exists: boolean;
      memory_enabled: boolean;
      memory_content: string;
      handoff_exists: boolean;
      handoff_content: string;
      handoff_prompt_exists: boolean;
      handoff_prompt_content: string;
      reports: Array<{ name: string; path: string; updated_ts: number }>;
    }>(`/api/projects/memory?id=${encodeURIComponent(id)}`),
  saveProjectMemory: (id: string, memory_content: string, wire_agent_files = true) =>
    req<{ ok: boolean; op_id?: string; memory_enabled?: boolean; index: HubIndex }>('/api/projects/memory-bridge', {
      method: 'POST',
      body: JSON.stringify({ id, memory_content, wire_agent_files }),
    }),
  toggleProjectMemory: (id: string, enabled: boolean) =>
    req<{ ok: boolean; op_id?: string; memory_enabled: boolean; index: HubIndex }>('/api/projects/memory-toggle', {
      method: 'POST',
      body: JSON.stringify({ id, enabled }),
    }),

  getConsolidation: () => req<any>('/api/consolidate'),
  applyConsolidation: (payload: any) =>
    req<{ ok: boolean; op_id?: string; updated_count?: number; archived_count?: number; moved_count?: number; index: HubIndex }>('/api/consolidate/apply', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  analyzeStorage: (project_ids: string[]) =>
    req<{ ok: boolean; results: Record<string, any>; summary: any }>('/api/projects/storage', {
      method: 'POST',
      body: JSON.stringify({ project_ids }),
    }),
  previewSlimTidy: (payload: {
    project_ids: string[];
    clean_caches?: boolean;
    clean_heavy_deps?: boolean;
    tidy_root_files?: boolean;
    remove_empty_dirs?: boolean;
    ensure_gitignore?: boolean;
  }) =>
    req<SlimTidyPreviewResult>('/api/projects/slim-tidy/preview', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  executeSlimTidy: (payload: {
    project_ids: string[];
    clean_caches?: boolean;
    clean_heavy_deps?: boolean;
    tidy_root_files?: boolean;
    remove_empty_dirs?: boolean;
    ensure_gitignore?: boolean;
    delete_mode?: 'trash' | 'permanent';
  }) =>
    req<{
      ok: boolean;
      op_id?: string;
      summary: {
        projects_processed: number;
        reclaimed_bytes: number;
        cleaned_count: number;
        moved_count: number;
        empty_removed_count: number;
        gitignore_created_count: number;
        delete_mode: string;
        errors: string[];
      };
      index: HubIndex;
    }>('/api/projects/slim-tidy/execute', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  runBackup: (payload: any) =>
    req<{ ok: boolean; op_id?: string; result: any }>('/api/backup/run', { method: 'POST', body: JSON.stringify(payload) }),

  getJournal: () => req<{ operations: JournalOp[] }>('/api/journal'),
  rollback: (op_id: string) =>
    req<{ ok: boolean; rollback: any; index: HubIndex; operations: JournalOp[] }>('/api/journal/rollback', {
      method: 'POST',
      body: JSON.stringify({ op_id }),
    }),

  getGitOverview: () => req<{ summary: any; repos: GitRepoSummary[] }>('/api/git/overview'),
  getGitDetails: (id: string) => req<{ project: HubProject; git: GitDetails }>(`/api/git/details?id=${encodeURIComponent(id)}`),
  getGitDiff: (id: string, file = '', commit = '') =>
    req<{ diff: string }>(`/api/git/diff?id=${encodeURIComponent(id)}&file=${encodeURIComponent(file)}&commit=${encodeURIComponent(commit)}`),
  gitInit: (id: string, create_gitignore = true, initial_commit = true) =>
    req<{ ok: boolean; op_id?: string; git: GitDetails; index: HubIndex }>('/api/git/init', {
      method: 'POST',
      body: JSON.stringify({ id, create_gitignore, initial_commit }),
    }),
  gitGitignore: (id: string) =>
    req<{ ok: boolean; op_id?: string; git: GitDetails }>('/api/git/gitignore', { method: 'POST', body: JSON.stringify({ id, overwrite: false }) }),
  gitCommit: (id: string, message: string) =>
    req<{ ok: boolean; op_id?: string; result: any; git: GitDetails }>('/api/git/commit', { method: 'POST', body: JSON.stringify({ id, message }) }),
  gitBranch: (id: string, branch: string, create = false) =>
    req<{ ok: boolean; op_id?: string; git: GitDetails }>('/api/git/branch', { method: 'POST', body: JSON.stringify({ id, branch, create }) }),
  gitRemote: (id: string, url: string) =>
    req<{ ok: boolean; op_id?: string; git: GitDetails }>('/api/git/remote', { method: 'POST', body: JSON.stringify({ id, url }) }),
  gitPush: (id: string) =>
    req<{ ok: boolean; op_id?: string; result: any; git: GitDetails }>('/api/git/push', { method: 'POST', body: JSON.stringify({ id }) }),
  gitPull: (id: string) =>
    req<{ ok: boolean; op_id?: string; result: any; git: GitDetails }>('/api/git/pull', { method: 'POST', body: JSON.stringify({ id }) }),
  gitDiscard: (id: string) =>
    req<{ ok: boolean; op_id?: string; git: GitDetails }>('/api/git/discard', { method: 'POST', body: JSON.stringify({ id }) }),
  gitRestore: (id: string, commit: string) =>
    req<{ ok: boolean; op_id?: string; git: GitDetails }>('/api/git/restore', { method: 'POST', body: JSON.stringify({ id, commit }) }),
  gitBatch: (action: 'commit_all_dirty' | 'pull_all' | 'push_all') =>
    req<{ ok: boolean; op_id?: string; count: number; errors?: string[] }>('/api/git/batch', { method: 'POST', body: JSON.stringify({ action }) }),
  getGitProviders: () => req<{ ok: boolean; providers: GitProvidersState }>('/api/git/providers'),
  saveGitProviders: (payload: Record<string, any>) =>
    req<{ ok: boolean; providers: GitProvidersState }>('/api/git/providers', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  testGitProvider: (payload: { provider: GitProviderId; token?: string; default_private?: boolean }) =>
    req<{ ok: boolean; profile: { username: string; name: string; email: string; html_url: string }; providers: GitProvidersState }>(
      '/api/git/providers/test',
      { method: 'POST', body: JSON.stringify(payload) }
    ),
  gitPublish: (payload: {
    id: string;
    provider: GitProviderId;
    repo_slug?: string;
    description?: string;
    private?: boolean;
    commit_message?: string;
    commit_dirty?: boolean;
  }) =>
    req<{ ok: boolean; op_id?: string; result: GitPublishResult; git: GitDetails; index: HubIndex }>(
      '/api/git/publish',
      { method: 'POST', body: JSON.stringify(payload) }
    ),
  gitBatchPublish: (payload: {
    project_ids: string[];
    provider: GitProviderId;
    private?: boolean;
    commit_dirty?: boolean;
    commit_message?: string;
  }) =>
    req<{
      ok: boolean;
      op_id?: string;
      succeeded_count: number;
      failed_count: number;
      results: Array<{ id: string; name: string } & GitPublishResult>;
      errors: string[];
      index: HubIndex;
    }>('/api/git/batch-publish', { method: 'POST', body: JSON.stringify(payload) }),

  getTokensOverview: (refresh = false) =>
    req<TokenOverview>(`/api/tokens/overview${refresh ? '?refresh=1' : ''}`),
  getTokensOptimize: (refresh = false) =>
    req<TokenSavingsReport>(`/api/tokens/optimize${refresh ? '?refresh=1' : ''}`),
  createTakeoverConversation: (payload: {
    project_id?: string;
    conv_uid?: string;
    targets?: string[];
    write_files?: boolean;
    preview_only?: boolean;
    custom_prompt?: string;
    custom_title?: string;
  }) =>
    req<TakeoverResponse>('/api/tokens/create-takeover', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getTokenDetail: (uid: string, overrideNodeId?: string) =>
    req<{ conversation: HubConversation; telemetry: ConversationTelemetry; optimization?: ConversationOptimization }>(
      `/api/tokens/detail?uid=${encodeURIComponent(uid)}`,
      overrideNodeId ? { headers: { 'X-Harness-Node': overrideNodeId } } : undefined
    ),
  getPricing: () => req<PricingConfig>('/api/tokens/pricing'),
  savePricing: (payload: PricingConfig) =>
    req<{ ok: boolean; op_id?: string; pricing: PricingConfig }>('/api/tokens/pricing', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  // Multi-machine / Networked PC Node APIs
  listNodes: () => req<NodesState>('/api/nodes'),
  discoverNodes: () => req<{ local_hostname: string; local_tailscale_ip: string; candidates: DiscoveredCandidate[] }>('/api/nodes/discover'),
  parseConnString: (connection_string: string) =>
    req<{ ok: boolean; parsed: { name?: string; host?: string; port?: number; token?: string } }>('/api/nodes/parse', {
      method: 'POST',
      body: JSON.stringify({ connection_string }),
    }),
  saveNode: (payload: {
    id?: string;
    name?: string;
    mode: 'remote_agent' | 'mounted_dir' | 'harness_console';
    host?: string;
    port?: number;
    token?: string;
    connection_string?: string;
    mount_path?: string;
    remote_home?: string;
  }) =>
    req<{ ok: boolean; op_id?: string; node: RemoteNode; nodes: NodesState }>('/api/nodes', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  deleteNode: (id: string) =>
    req<{ ok: boolean; op_id?: string; removed: RemoteNode; nodes: NodesState }>(`/api/nodes?id=${encodeURIComponent(id)}`, {
      method: 'DELETE',
    }),
  probeNode: (payload: Record<string, any>) =>
    req<{
      ok: boolean;
      online: boolean;
      mode: string;
      node_name?: string;
      hostname?: string;
      platform?: string;
      remote_home?: string;
      allow_terminal?: boolean;
      allow_write?: boolean;
      harnesses_detected?: string[];
      drives?: string[];
      error?: string;
    }>('/api/nodes/probe', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  scanNode: (id: string) =>
    req<{ ok: boolean; node: RemoteNode; index: HubIndex; sync: any; nodes: NodesState }>('/api/nodes/scan', {
      method: 'POST',
      body: JSON.stringify({ id }),
    }),
  selfUpdateNode: (id: string, force = false) =>
    req<{
      ok: boolean;
      old_version?: string;
      new_version?: string;
      needs_bootstrap?: boolean;
      is_git_repo?: boolean;
      message?: string;
      error?: string;
      win_cmd?: string;
      unix_cmd?: string;
      node?: RemoteNode;
      index?: HubIndex;
      nodes?: NodesState;
    }>('/api/nodes/self-update', {
      method: 'POST',
      body: JSON.stringify({ id, force }),
    }),

  // Cloud SSH/SFTP Session Sync & Empty-Folder Gitee Bootstrap
  getAgentWhoami: () => req<AgentWhoami>('/api/agent/whoami'),
  getCloudSyncConfig: () =>
    req<{ ok: boolean; config: CloudSyncConfig; ssh_hosts: SshHostPreset[] }>('/api/cloud-sync/config'),
  saveCloudSyncConfig: (payload: Partial<CloudSyncConfig> & { password?: string; clear_password?: boolean }) =>
    req<{ ok: boolean; config: CloudSyncConfig; ssh_hosts: SshHostPreset[] }>('/api/cloud-sync/config', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  testCloudSync: (config?: Partial<CloudSyncConfig> & { password?: string }) =>
    req<{
      ok: boolean;
      resolved_host: string;
      resolved_port: number;
      resolved_user: string;
      remote_dir: string;
      server_hostname: string;
      disk_free_mb: number | null;
      remote_project_count: number;
    }>('/api/cloud-sync/test', {
      method: 'POST',
      body: JSON.stringify(config ? { config } : {}),
    }),
  listCloudProjects: () =>
    req<{
      ok: boolean;
      resolved_host: string;
      resolved_user: string;
      remote_dir: string;
      updated_at: string;
      projects: CloudProjectEntry[];
    }>('/api/cloud-sync/remote-list'),
  pushCloudProjects: (project_ids: string[]) =>
    req<{
      ok: boolean;
      pushed_count: number;
      failed_count: number;
      pushed: any[];
      errors: string[];
      remote_dir: string;
    }>('/api/cloud-sync/push', {
      method: 'POST',
      body: JSON.stringify({ project_ids }),
    }),
  pullCloudProjects: (payload: {
    slugs: string[];
    target_root?: string;
    target_harnesses?: string[];
    create_empty_dir?: boolean;
  }) =>
    req<{
      ok: boolean;
      pulled_count: number;
      failed_count: number;
      pulled: Array<{
        slug: string;
        display_name: string;
        target_path: string;
        created_empty_dir: boolean;
        git_remote_url: string;
        git_branch: string;
        restored: Record<string, number>;
        skipped: Record<string, number>;
        warnings: string[];
      }>;
      errors: string[];
      op_id?: string;
      index: HubIndex;
    }>('/api/cloud-sync/pull', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  deleteCloudProjects: (slugs: string[]) =>
    req<{ ok: boolean; deleted_count: number }>('/api/cloud-sync/delete-remote', {
      method: 'POST',
      body: JSON.stringify({ slugs }),
    }),
  cloudGitClone: (payload: {
    project_id?: string;
    path?: string;
    target_root?: string;
    root_group?: string;
    folder_name?: string;
    provider?: GitProviderId;
    git_remote_url: string;
    branch?: string;
  }) =>
    req<{ ok: boolean; path: string; git_remote_url: string; branch: string; provider?: string; index: HubIndex }>(
      '/api/cloud-sync/git-clone',
      {
        method: 'POST',
        body: JSON.stringify(payload),
      }
    ),

  // Cloud Kanban Taskboard & MCP APIs
  listTasks: (params?: {
    project?: string;
    status?: string;
    include_closed?: boolean;
    human_only?: boolean;
    q?: string;
    limit?: number;
  }) => {
    const sp = new URLSearchParams();
    if (params?.project) sp.set('project', params.project);
    if (params?.status) sp.set('status', params.status);
    if (params?.include_closed) sp.set('include_closed', '1');
    if (params?.human_only !== undefined) sp.set('human_only', params.human_only ? '1' : '0');
    if (params?.q) sp.set('q', params.q);
    if (params?.limit) sp.set('limit', String(params.limit));
    const qs = sp.toString();
    return req<{ ok: boolean; tasks: HubTask[]; counts: TaskBoardCounts; projects: string[] }>(
      `/api/tasks${qs ? `?${qs}` : ''}`
    );
  },
  getTaskDetail: (id: number) =>
    req<{ ok: boolean; task: HubTask }>(`/api/tasks/detail?id=${id}`),
  getTasksSummary: () =>
    req<{ ok: boolean; counts: TaskBoardCounts }>('/api/tasks/summary'),
  getTaskMcpConfig: () =>
    req<TaskMcpConfig>('/api/tasks/mcp-config'),
  createTask: (payload: {
    project_key: string;
    project_id?: string;
    title: string;
    description?: string;
    status?: TaskStatus;
    priority?: TaskPriority;
    human_only?: boolean;
    target_node_id?: string;
    tags?: string[];
    waits_on?: number[];
    assignee?: string;
    url?: string;
  }) =>
    req<{ ok: boolean; task: HubTask; counts: TaskBoardCounts }>('/api/tasks', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  updateTask: (payload: {
    id: number;
    expected_version?: number;
    project_key?: string;
    project_id?: string;
    title?: string;
    description?: string;
    status?: TaskStatus;
    priority?: TaskPriority;
    human_only?: boolean;
    target_node_id?: string;
    tags?: string[];
    waits_on?: number[];
    assignee?: string;
    url?: string;
  }) =>
    req<{ ok: boolean; task: HubTask; counts: TaskBoardCounts }>('/api/tasks/update', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  claimTask: (payload: { id?: number; project?: string; assignee?: string }) =>
    req<{ ok: boolean; task: HubTask; counts: TaskBoardCounts }>('/api/tasks/claim', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  submitTaskReview: (payload: {
    id: number;
    done: string;
    remaining?: string;
    verified?: string;
    next_step?: string;
    assignee?: string;
    expected_version?: number;
  }) =>
    req<{ ok: boolean; task: HubTask; counts: TaskBoardCounts }>('/api/tasks/review', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  addTaskComment: (
    id: number,
    body: string,
    author = 'human',
    extra?: { conv_uid?: string; node_id?: string; conv_title?: string }
  ) =>
    req<{ ok: boolean; task: HubTask }>('/api/tasks/comment', {
      method: 'POST',
      body: JSON.stringify({ id, body, author, ...(extra || {}) }),
    }),
  deleteTask: (id: number) =>
    req<{ ok: boolean; deleted: { deleted_id: number }; counts: TaskBoardCounts }>('/api/tasks/delete', {
      method: 'POST',
      body: JSON.stringify({ id }),
    }),
  getTaskRunnerStatus: (refresh = false) =>
    req<TaskRunnerStatus>(`/api/tasks/runner${refresh ? '?refresh=1' : ''}`),
  updateTaskRunnerConfig: (payload: Partial<TaskRunnerConfig> & { resume_pause?: boolean }) =>
    req<TaskRunnerStatus>('/api/tasks/runner', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  dispatchTask: (payload: { id?: number; node_id?: string }) =>
    req<{ ok: boolean; task: HubTask; job: TaskRunnerJob; node: TaskRunnerNodeCap; counts: TaskBoardCounts }>(
      '/api/tasks/dispatch',
      { method: 'POST', body: JSON.stringify(payload) }
    ),
  linkTaskConversation: (payload: {
    id: number;
    conv_uid: string;
    node_id?: string;
    title?: string;
    harness?: string;
    action?: 'link' | 'unlink';
  }) =>
    req<{ ok: boolean; task: HubTask }>('/api/tasks/link-conv', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  importRepoIssues: (payload: {
    repo_url?: string;
    provider?: GitProviderId;
    owner?: string;
    repo?: string;
    project_key?: string;
    project_id?: string;
    limit?: number;
  }) =>
    req<{
      ok: boolean;
      provider: string;
      owner: string;
      repo: string;
      total_open: number;
      imported_count: number;
      skipped_count: number;
      imported_tasks: HubTask[];
      counts: TaskBoardCounts;
    }>('/api/tasks/import-issues', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
};

