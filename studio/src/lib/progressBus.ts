import { useEffect, useState } from 'react';

export interface OperationTask {
  id: string;
  label: string;
  detail?: string;
  status: 'running' | 'done' | 'error';
  startedAt: number;
  finishedAt?: number;
  progress?: number; // 0..100 when determinate
  resultText?: string;
}

type Listener = (tasks: OperationTask[]) => void;

let tasks: OperationTask[] = [];
const listeners = new Set<Listener>();
let seq = 0;

function emit() {
  const snapshot = [...tasks];
  listeners.forEach((fn) => fn(snapshot));
}

export function startOperation(label: string, detail?: string, progress?: number): string {
  const id = `op_${Date.now()}_${++seq}`;
  tasks = [
    ...tasks.slice(-5),
    {
      id,
      label,
      detail,
      status: 'running',
      startedAt: Date.now(),
      progress,
    },
  ];
  emit();
  return id;
}

export function updateOperation(
  id: string,
  patch: Partial<Pick<OperationTask, 'label' | 'detail' | 'progress'>>
): void {
  let changed = false;
  tasks = tasks.map((t) => {
    if (t.id !== id) return t;
    changed = true;
    return { ...t, ...patch };
  });
  if (changed) emit();
}

export function finishOperation(id: string, resultText?: string): void {
  const now = Date.now();
  let found = false;
  tasks = tasks.map((t) => {
    if (t.id !== id) return t;
    found = true;
    return {
      ...t,
      status: 'done',
      finishedAt: now,
      progress: 100,
      resultText: resultText || '已完成',
    };
  });
  if (!found) return;
  emit();
  setTimeout(() => dismissOperation(id), 2200);
}

export function failOperation(id: string, errorText?: string): void {
  const now = Date.now();
  let found = false;
  tasks = tasks.map((t) => {
    if (t.id !== id) return t;
    found = true;
    return {
      ...t,
      status: 'error',
      finishedAt: now,
      resultText: errorText || '操作失败',
    };
  });
  if (!found) return;
  emit();
  setTimeout(() => dismissOperation(id), 4800);
}

export function dismissOperation(id: string): void {
  const next = tasks.filter((t) => t.id !== id);
  if (next.length !== tasks.length) {
    tasks = next;
    emit();
  }
}

export function subscribeOperations(listener: Listener): () => void {
  listeners.add(listener);
  listener([...tasks]);
  return () => {
    listeners.delete(listener);
  };
}

export function useOperations(): OperationTask[] {
  const [list, setList] = useState<OperationTask[]>(() => [...tasks]);
  useEffect(() => subscribeOperations(setList), []);
  return list;
}

function safeParseBody(body?: BodyInit | null): Record<string, any> {
  if (typeof body !== 'string' || !body.trim()) return {};
  try {
    const obj = JSON.parse(body);
    return obj && typeof obj === 'object' ? obj : {};
  } catch {
    return {};
  }
}

function harnessCn(h?: string): string {
  if (!h) return '目标端';
  const low = h.toLowerCase();
  if (low === 'antigravity') return 'Antigravity';
  if (low === 'codex') return 'Codex';
  if (low === 'deepseek') return 'DeepSeek';
  if (low === 't3code') return 'T3 Code';
  return h;
}

/**
 * Automatically maps any Harness Hub or Studio API call into a clear Chinese progress descriptor.
 * Returns null for quiet background reads so the progress dock only appears for user-initiated actions.
 */
export function describeApiOperation(
  url: string,
  method = 'GET',
  body?: BodyInit | null
): { label: string; detail?: string } | null {
  const m = (method || 'GET').toUpperCase();
  const path = url.split('?')[0];
  const qs = url.includes('?') ? url.split('?')[1] : '';
  const data = safeParseBody(body);

  // Explicit heavy/user-triggered GETs
  if (m === 'GET') {
    if (path === '/api/tokens/overview' && qs.includes('refresh=1')) {
      return { label: '正在重新统计三端 Token 与费用', detail: '解析对话遥测与缓存命中率' };
    }
    if (path === '/api/search') {
      return { label: '正在全库深搜三端对话正文', detail: '穿透 SQLite 检索历史记录' };
    }
    if (path === '/api/nodes/discover') {
      return { label: '正在扫描局域网 / Tailscale 节点' };
    }
    if (path === '/api/cloud-sync/remote-list') {
      return { label: '正在拉取服务器云端项目列表', detail: '通过 SSH/SFTP 读取 index.json' };
    }
    return null;
  }

  // Write & action endpoints (POST / PUT / PATCH / DELETE)
  if (path === '/api/scan') {
    return { label: '正在全量重新扫描全端目录与会话', detail: '刷新 Antigravity / Codex / DeepSeek / T3 Code 索引' };
  }
  if (path === '/api/config') {
    return { label: '正在保存控制台配置并重建索引' };
  }
  if (path === '/api/projects/update') {
    return { label: data.pinned !== undefined ? (data.pinned ? '正在置顶项目' : '正在取消置顶') : '正在保存项目元数据' };
  }
  if (path === '/api/projects/rename') {
    return {
      label: data.new_name ? `正在改名为「${String(data.new_name).slice(0, 24)}」` : '正在重命名项目',
      detail: data.rename_folder ? '同步修改本地文件夹与三端数据库路径' : '同步三端原生项目名称',
    };
  }
  if (path === '/api/projects/create') {
    return { label: data.name ? `正在新建项目「${String(data.name).slice(0, 24)}」` : '正在新建项目目录' };
  }
  if (path === '/api/projects/auto-name') {
    return { label: data.apply ? '正在批量应用智能命名' : '正在分析项目并生成命名建议' };
  }
  if (path === '/api/projects/open-folder') {
    return { label: '正在打开本地文件夹' };
  }
  if (path === '/api/projects/relocate/preview') {
    return { label: '正在预检路径迁移影响范围' };
  }
  if (path === '/api/projects/relocate/execute') {
    return { label: '正在迁移项目文件夹并重写三端路径', detail: '原子迁移文件并同步更新原生数据库' };
  }
  if (path === '/api/projects/merge/preview') {
    return { label: '正在预检项目合并方案' };
  }
  if (path === '/api/projects/merge/execute') {
    return { label: '正在合并项目文件与三端历史会话', detail: '合并目录、重绑对话并记录回滚快照' };
  }
  if (path === '/api/projects/lifecycle') {
    const map: Record<string, { label: string; detail?: string }> = {
      sleep: { label: '正在将项目转入休眠冷库', detail: '移动至 Inactive Projects 并从主侧边栏隐藏' },
      wake: { label: '正在从休眠冷库唤醒项目', detail: '调回工作目录并恢复三端会话' },
      archive: { label: '正在归档项目' },
      unarchive: { label: '正在取消归档并恢复活跃' },
      quarantine: { label: '正在安全隔离项目', detail: '已自动创建可逆快照' },
      restore: { label: '正在恢复已隔离项目' },
      delete: { label: '正在安全删除项目', detail: '已保留完整撤销记录' },
      purge: { label: '正在彻底删除项目', detail: '清除磁盘目录与三端会话记录' },
    };
    return map[String(data.action)] || { label: '正在更新项目状态' };
  }
  if (path === '/api/projects/batch-lifecycle') {
    const n = Array.isArray(data.ids) ? data.ids.length : 0;
    const map: Record<string, string> = {
      sleep: `正在批量休眠 ${n} 个项目`,
      wake: `正在批量唤醒 ${n} 个项目`,
      archive: `正在批量归档 ${n} 个项目`,
      unarchive: `正在批量取消归档 ${n} 个项目`,
      quarantine: `正在批量隔离 ${n} 个项目`,
      restore: `正在批量恢复 ${n} 个项目`,
      delete: `正在批量安全删除 ${n} 个项目`,
      purge: `正在批量彻底删除 ${n} 个项目`,
    };
    return { label: map[String(data.action)] || `正在批量处理 ${n} 个项目` };
  }
  if (path === '/api/projects/memory-bridge') {
    return { label: '正在写入三端共享记忆桥接文件' };
  }
  if (path === '/api/projects/memory-toggle') {
    return { label: data.enabled ? '正在开启项目共享记忆自动注入' : '正在关闭项目共享记忆自动注入' };
  }
  if (path === '/api/projects/storage') {
    return { label: '正在测算项目磁盘占用与瘦身体积' };
  }
  if (path === '/api/projects/slim-tidy/preview') {
    return {
      label: '正在扫描项目缓存与根目录散落文件',
      detail: '零改动预检，计算可释放空间与文件归类方案',
    };
  }
  if (path === '/api/projects/slim-tidy/execute') {
    return {
      label: '正在执行一键瘦身与项目文件整理',
      detail: data.delete_mode === 'permanent' ? '清理冗余缓存并归类散落文件' : '安全移入回收区并归类散落文件（支持一键回滚）',
    };
  }

  if (path === '/api/conversations/rename') {
    return { label: '正在无损修改会话标题', detail: '同步更新原生客户端标题' };
  }
  if (path === '/api/conversations/move' || path === '/api/conversations/link') {
    return { label: '正在移动会话到目标项目', detail: '更新三端路径映射与侧边栏归属' };
  }
  if (path === '/api/conversations/lifecycle') {
    const map: Record<string, string> = {
      archive: '正在归档会话',
      unarchive: '正在取消归档会话',
      quarantine: '正在安全隔离会话',
      restore: '正在恢复会话',
      delete: '正在安全删除会话',
    };
    return { label: map[String(data.action)] || '正在更新会话状态' };
  }
  if (path === '/api/conversations/batch') {
    const cnt = Array.isArray(data.uids) ? data.uids.length : 0;
    const actMap: Record<string, string> = {
      move: '批量移动',
      archive: '批量归档',
      unarchive: '批量取消归档',
      quarantine: '批量隔离',
      restore: '批量恢复',
      delete: '批量删除',
    };
    const actLabel = actMap[String(data.action)] || '批量处理';
    return {
      label: `正在${actLabel}${cnt > 0 ? ` ${cnt} 条` : ''}会话`,
      detail: '逐条写入原生存储并刷新索引',
    };
  }

  if (path === '/api/sync/ag-codex') {
    return {
      label: data.verify_only ? '正在核验 Antigravity ⇄ Codex 对齐状态' : '正在无损双向同步 Antigravity ⇄ Codex',
      detail: data.verify_only
        ? '检查双端项目目录、会话归属与 SQLite 完整性'
        : '自动备份 → 对齐项目目录 → 双向全量与原位增量同步会话',
    };
  }
  if (path === '/api/git/providers/test') {
    return { label: `正在验证 ${String(data.provider || 'Git').toUpperCase()} 个人令牌` };
  }
  if (path === '/api/git/publish') {
    return {
      label: `正在一键建仓并推送到 ${String(data.provider || '').toUpperCase() || 'GitHub / Gitee'}`,
      detail: '自动初始化仓库 → 提交改动 → 创建远程仓库 → 推送分支',
    };
  }
  if (path === '/api/git/batch-publish') {
    const cnt = Array.isArray(data.project_ids) ? data.project_ids.length : 0;
    return {
      label: `正在批量发布 ${cnt} 个项目到 ${String(data.provider || '').toUpperCase() || 'GitHub / Gitee'}`,
      detail: '逐个完成初始化、提交、建仓与推送',
    };
  }
  if (path === '/api/nodes/self-update') {
    return {
      label: '正在远程自更新节点服务',
      detail: '向对方电脑下发最新代码、重启 8788 服务并自动重扫',
    };
  }
  if (path === '/api/sync/native') {
    const target = harnessCn(data.target_harness);
    return {
      label: data.project_id ? `正在整项原生同步到 ${target}` : `正在原生同步对话到 ${target}`,
      detail: '零消耗写入完整消息、思考过程与工具轨迹',
    };
  }
  if (path === '/api/handoff/generate') {
    return { label: '正在生成跨端接力上下文包' };
  }
  if (path === '/api/summary/session') {
    return {
      label: data.write_to_project ? '正在生成并落盘会话复盘报告' : '正在一键总结会话复盘报告',
      detail: '扫描全对话轮次，提炼任务脉络、有用提示词与产出成果',
    };
  }
  if (path === '/api/cloud-sync/test') {
    return { label: '正在测试服务器 SSH / SFTP 连通性' };
  }
  if (path === '/api/cloud-sync/push') {
    const cnt = Array.isArray(data.project_ids) ? data.project_ids.length : 0;
    return {
      label: `正在打包并上传 ${cnt} 个项目会话到服务器`,
      detail: '含三端原生对话、思考过程、MEMORY.md 与 Gitee 地址',
    };
  }
  if (path === '/api/cloud-sync/pull') {
    const cnt = Array.isArray(data.slugs) ? data.slugs.length : 0;
    return {
      label: `正在从服务器拉取 ${cnt} 个项目会话`,
      detail: '自动创建空白项目目录并无损注入本地 Harness 原生库',
    };
  }
  if (path === '/api/cloud-sync/delete-remote') {
    return { label: '正在删除服务器云端会话包' };
  }
  if (path === '/api/cloud-sync/git-clone') {
    return { label: '正在从 Gitee 拉取项目代码到空白目录', detail: '保留 .harness/ 记忆与会话结构' };
  }
  if (path === '/api/summary/project') {
    return {
      label: data.write_files ? '正在写入全项目交接包与记忆文件' : '正在汇总项目全部三端对话',
      detail: '提炼交接文档、即贴即用交接提示词与共享记忆',
    };
  }
  if (path === '/api/consolidate/apply') {
    return { label: '正在执行智能整理方案', detail: '应用归类、合并与归档并生成回滚点' };
  }
  if (path === '/api/backup/run') {
    return { label: '正在打包瘦身备份压缩包', detail: '自动剔除 node_modules / 缓存与大媒体文件' };
  }
  if (path === '/api/journal/rollback') {
    return { label: '正在执行无损回滚撤销', detail: '还原数据库行记录与文件快照' };
  }

  // Git endpoints
  if (path === '/api/git/init') return { label: '正在初始化 Git 仓库与 .gitignore' };
  if (path === '/api/git/gitignore') return { label: '正在生成标准 .gitignore' };
  if (path === '/api/git/commit') return { label: '正在执行 Git 提交' };
  if (path === '/api/git/branch') return { label: data.create ? '正在创建并切换 Git 分支' : '正在切换 Git 分支' };
  if (path === '/api/git/remote') return { label: '正在保存 Git 远程仓库地址' };
  if (path === '/api/git/push') return { label: '正在推送代码到远程仓库 (git push)' };
  if (path === '/api/git/pull') return { label: '正在拉取远程仓库更新 (git pull)' };
  if (path === '/api/git/discard') return { label: '正在丢弃工作区未提交修改' };
  if (path === '/api/git/restore') return { label: '正在回退到指定 Git 提交版本' };
  if (path === '/api/git/batch') {
    const m2: Record<string, string> = {
      commit_all_dirty: '正在一键提交全部脏仓库',
      pull_all: '正在批量拉取全部仓库',
      push_all: '正在批量推送全部仓库',
    };
    return { label: m2[String(data.action)] || '正在批量执行 Git 操作' };
  }

  // Nodes & pricing
  if (path === '/api/tokens/pricing') return { label: '正在保存模型费率配置' };
  if (path === '/api/nodes/probe') return { label: '正在探测远程节点连通性' };
  if (path === '/api/nodes/scan') return { label: '正在一键检索远程电脑 Harness 环境', detail: '拉取远程项目、会话与资产索引' };
  if (path === '/api/nodes') return { label: m === 'DELETE' ? '正在移除远程节点' : '正在保存远程节点配置' };

  return { label: '正在处理操作请求…' };
}
