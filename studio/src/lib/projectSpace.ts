export type SpaceBucket = 'project' | 'working' | 'inactive';
export type SpaceFilter = 'active_all' | 'project' | 'working' | 'inactive';

export interface SpaceClassifiable {
  status?: string;
  root_group?: string;
  path?: string;
  category?: string;
  is_git?: boolean;
}

/**
 * Single source of truth for classifying any project/repo into the 3 unified Harness spaces:
 * - 'project'  -> E:\Harness\Project Directory (code & engineering)
 * - 'working'  -> E:\Harness\Working Directory (non-code themed workspaces)
 * - 'inactive' -> E:\Harness\Inactive Projects (cold storage / archived / quarantined)
 */
export function classifyProjectSpace(item?: SpaceClassifiable | null): SpaceBucket {
  if (!item) return 'working';
  const st = (item.status || '').toLowerCase();
  const rg = (item.root_group || '').toLowerCase();
  const pl = (item.path || '').replace(/\\/g, '/').toLowerCase();
  if (
    st === 'inactive' ||
    st === 'archived' ||
    st === 'quarantined' ||
    rg === 'inactive projects' ||
    pl.includes('/inactive projects/')
  ) {
    return 'inactive';
  }
  if (rg === 'project directory' || pl.includes('/project directory/')) {
    return 'project';
  }
  if (rg === 'working directory' || pl.includes('/working directory/')) {
    return 'working';
  }
  if (item.category === 'AI工具与开发' || item.category === '自动化与爬虫' || item.is_git) {
    return 'project';
  }
  return 'working';
}

export function matchesSpaceFilter(bucket: SpaceBucket, filter: SpaceFilter): boolean {
  if (filter === 'active_all') return bucket !== 'inactive';
  return bucket === filter;
}
