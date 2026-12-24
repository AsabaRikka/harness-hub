const STORAGE_KEY = 'harness_console_active_node';

let currentNodeId: string = (() => {
  try {
    return localStorage.getItem(STORAGE_KEY) || 'local';
  } catch {
    return 'local';
  }
})();

export function getActiveNodeId(): string {
  return currentNodeId || 'local';
}

export function setActiveNodeId(nodeId: string): void {
  currentNodeId = nodeId || 'local';
  try {
    localStorage.setItem(STORAGE_KEY, currentNodeId);
  } catch {
    // ignore storage quota errors
  }
}

export function getNodeHeaders(): Record<string, string> {
  const nid = getActiveNodeId();
  return nid && nid !== 'local' ? { 'X-Harness-Node': nid } : {};
}
