import type { HubConversation, HubProject } from '@/lib/hubApi';

export type SortField = 'recent' | 'cost' | 'tokens' | 'cache' | 'ctx' | 'project_name' | 'conv_name' | 'convs';

export interface ProjectGroup {
  id: string;
  label: string;
  folderName: string;
  path: string;
  rootGroup: string;
  pinned: boolean;
  harnesses: string[];
  latestTs: number;
  conversations: HubConversation[];
  project?: HubProject;
  isUnassigned?: boolean;
  totalCostCny?: number;
  totalTokens?: number;
  totalCacheTokens?: number;
  maxCtxPct?: number;
}
