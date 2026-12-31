import {
  API_VERSION,
  CANCEL_REQUESTED_ANNOTATION,
  IDEMPOTENCY_KEY_ANNOTATION,
} from './constants';

export { API_VERSION };

const ROOT = `/apis/${ API_VERSION }`;

const part = (value: string): string => {
  if (!value || value === '.' || value === '..') {
    throw new Error('Invalid resource path segment');
  }

  return encodeURIComponent(value);
};

const pointer = (key: string): string => key.replace(/~/g, '~0').replace(/\//g, '~1');

export interface Metadata {
  name: string;
  namespace?: string;
  uid?: string;
  resourceVersion?: string;
  generation?: number;
  creationTimestamp?: string;
  labels?: Record<string, string>;
  annotations?: Record<string, string>;
}

export interface Resource {
  metadata: Metadata;
}

export interface ResourceList<T> {
  items: T[];
  metadata: {
    resourceVersion: string;
    continue?: string;
  };
}

export interface Check {
  id: string;
  nodeName?: string;
  result: 'Passed' | 'Failed' | 'Unknown' | 'Unsupported' | 'NotTested' | 'Skipped';
  reason: string;
  message?: string;
  observedAt?: string;
  evidenceLevel: 'Declared' | 'Observed' | 'Tested';
}

export interface Condition {
  type: string;
  status: 'True' | 'False' | 'Unknown';
  reason: string;
  message: string;
  observedGeneration?: number;
  lastTransitionTime: string;
}

export interface ConnectionSpec {
  displayName?: string;
  transport: 'FC' | 'iSCSI';
  driverRef: {
    provisioner: string;
    nodeDaemonSetRef?: { name: string };
    controllerDeploymentRefs?: { name: string }[];
  };
  backendRef?: {
    vendor: 'DellUnity' | 'Generic';
    arrayId?: string;
    credentialsSecretRef?: { name: string };
  };
  storageClassRefs: { name: string }[];
  nodeSelector?: Record<string, string>;
  expectations?: {
    minOnlineHBAPorts?: number;
    minPathsPerValidatedVolume?: number;
    maxReportAgeSeconds?: number;
  };
  paused?: boolean;
}

export interface StorageConnection extends Resource {
  apiVersion: typeof API_VERSION;
  kind: 'StorageConnection';
  spec: ConnectionSpec;
  status?: {
    observedGeneration?: number;
    conditions?: Condition[];
    selectedNodes?: { name: string; uid: string }[];
  };
}

export interface NodeStorageReport extends Resource {
  spec: {
    nodeRef: { name: string; uid: string };
  };
  status?: {
    receivedAt?: string;
    observedAt?: string;
    collectionState?: string;
    checks?: Check[];
    fcPorts?: {
      host: string;
      portWWPN: string;
      nodeWWNN?: string;
      portState: 'Online' | 'Offline' | 'Unknown';
      speed?: string;
    }[];
    multipath?: {
      serviceState?: 'Running' | 'Stopped' | 'Unknown' | 'Unsupported';
      devices?: {
        wwid: string;
        pathCount: number;
        healthyPathCount: number;
        state: 'Healthy' | 'Degraded' | 'Unavailable' | 'Unknown';
      }[];
    };
    iscsi?: {
      initiatorState: 'Observed' | 'Unknown';
      initiatorName?: string;
      sessionsState: 'Unknown';
    };
    csiRegistrations?: {
      provisioner: string;
      nodeID?: string;
      registered: boolean;
      pluginPodReady?: 'True' | 'False' | 'Unknown';
    }[];
  };
}

export interface StorageClass extends Resource {
  provisioner: string;
  reclaimPolicy?: string;
  volumeBindingMode?: string;
  parameters?: Record<string, string>;
}

export interface CSINode extends Resource {
  spec?: {
    drivers?: {
      name: string;
      nodeID?: string;
    }[];
  };
}

export interface KubeNode extends Resource {
  spec?: Record<string, unknown>;
}

export type RunMode = 'PreflightReadOnly' | 'ProvisionAttach' | 'MultiNodeBlock';

export interface RunSpec {
  connectionRef: { name: string; uid: string };
  storageClassRef: { name: string };
  mode: RunMode;
  nodeNames: string[];
  timeoutSeconds?: number;
  effects: {
    acknowledged: boolean;
    maxProvisionedBytes: number;
    maxWriteBytes: number;
  };
  cleanupPolicy: 'DeleteTestResources';
  ttlSecondsAfterFinished?: number;
}

export interface RunRequest {
  apiVersion: typeof API_VERSION;
  kind: 'StorageValidationRun';
  metadata: {
    generateName: string;
    namespace?: string;
    annotations?: Record<string, string>;
  };
  spec: RunSpec;
}

export interface RunAccepted {
  name: string;
  namespace: string;
  uid: string;
  resourceVersion?: string;
  statusURL: string;
}

export interface RunView extends Resource {
  spec?: RunSpec;
  status?: {
    phase?: 'Pending' | 'Preflight' | 'Provisioning' | 'Attaching' | 'Verifying' | 'CleaningUp' | 'Succeeded' | 'Failed' | 'Cancelled';
    testOutcome?: 'Passed' | 'Failed' | 'Cancelled' | 'NotCompleted';
    checks?: Check[];
    conditions?: Condition[];
    cancellation?: {
      requested?: boolean;
      observedAt?: string;
    };
    cleanup?: {
      state?: 'Pending' | 'InProgress' | 'Complete' | 'Blocked' | 'Failed';
      backendDeletion?: 'NotApplicable' | 'Pending' | 'Confirmed' | 'Unverified' | 'Failed';
      reason?: string;
      message?: string;
    };
    cleanupDeadlineAt?: string;
    terminalReason?: string;
  };
}

export interface ConnectionSummaryNode {
  name: string;
  fresh: boolean;
  reportState?: 'Fresh' | 'Stale' | 'Unknown';
  checks?: Check[];
}

export interface ConnectionSummary {
  connection: {
    apiVersion: string;
    kind: string;
    namespace?: string;
    name: string;
    uid: string;
  };
  observedGeneration?: number;
  conditions?: Condition[];
  nodes?: ConnectionSummaryNode[];
  checks?: Check[];
  latestValidationRunRef?: { name: string };
}

export interface Capabilities {
  readConnection: boolean;
  writeConnection: boolean;
  editStorageClass: boolean;
  readRawReports: boolean;
  readRun: boolean;
  createRun: boolean;
  cancelRun: boolean;
  readRawRuns?: boolean;
  multiNodeBlock?: boolean;
}

export class ApiError extends Error {
  status: number;
  code: string;
  requestId?: string;

  constructor(status: number, code: string, message: string, requestId?: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

export type Channel = 'kubernetes' | 'summary';

export interface HostTransport {
  request<T>(channel: Channel, path: string, init?: RequestInit): Promise<T>;
  getSummary?(namespace: string, name: string, signal?: AbortSignal): Promise<ConnectionSummary>;
}

export const paths = {
  allConnections: `${ ROOT }/storageconnections`,
  connections:    (ns: string) => `${ ROOT }/namespaces/${ part(ns) }/storageconnections`,
  reports:        `${ ROOT }/nodestoragereports`,
  runs:           (ns: string) => `${ ROOT }/namespaces/${ part(ns) }/storagevalidationruns`,
  storageClass:   (name: string) => `/apis/storage.k8s.io/v1/storageclasses/${ part(name) }`,
};

export type PatchOperation = {
  op: 'test' | 'add' | 'replace';
  path: string;
  value: unknown;
};

export function summaryReportState(
  node: ConnectionSummaryNode | undefined,
  live: boolean
): 'Fresh' | 'Stale' | 'Unknown' {
  if (!live) {
    return 'Unknown';
  }

  if (node?.reportState) {
    return node.reportState;
  }

  return node?.fresh ? 'Fresh' : 'Unknown';
}

export function summaryNodeCheck(
  summary: ConnectionSummary | undefined,
  name: string,
  id: string
): Check | undefined {
  const nodeCheck = summary?.nodes
    ?.find((node) => node.name === name)
    ?.checks?.find((check) => check.id === id && (!check.nodeName || check.nodeName === name));

  if (nodeCheck) {
    return nodeCheck;
  }

  return summary?.checks?.find((check) => check.id === id && check.nodeName === name);
}

export function errorText(error: unknown): string {
  if (error instanceof ApiError) {
    const reqSuffix = error.requestId ? ` (${ error.requestId })` : '';

    return `${ error.status } ${ error.code }${ reqSuffix }`;
  }

  return 'Request failed: check cluster connectivity and input values.';
}

export function cdiPatch(
  sc: StorageClass,
  accessMode: 'ReadWriteOnce' | 'ReadWriteMany',
  cloneStrategy: 'copy' | 'snapshot' | 'csi-clone'
): PatchOperation[] {
  if (!sc.metadata.resourceVersion) {
    throw new Error('resourceVersion is required');
  }

  const ops: PatchOperation[] = [
    {
      op:    'test',
      path:  '/metadata/resourceVersion',
      value: sc.metadata.resourceVersion,
    },
  ];

  if (!sc.metadata.annotations) {
    ops.push({
      op:    'add',
      path:  '/metadata/annotations',
      value: {},
    });
  }

  const entries: Record<string, string> = {
    'cdi.harvesterhci.io/storageProfileVolumeModeAccessModes': JSON.stringify({ Block: [accessMode] }),
    'cdi.harvesterhci.io/storageProfileCloneStrategy':         cloneStrategy,
  };

  for (const [key, value] of Object.entries(entries)) {
    ops.push({
      op:   'add',
      path: `/metadata/annotations/${ pointer(key) }`,
      value,
    });
  }

  return ops;
}

export function cancelRunPatch(resourceVersion: string, hasAnnotations = true): PatchOperation[] {
  if (!resourceVersion) {
    throw new Error('resourceVersion is required for cancel');
  }

  const ops: PatchOperation[] = [
    {
      op:    'test',
      path:  '/metadata/resourceVersion',
      value: resourceVersion,
    },
  ];

  if (!hasAnnotations) {
    ops.push({
      op:    'add',
      path:  '/metadata/annotations',
      value: {},
    });
  }

  ops.push({
    op:    'add',
    path:  `/metadata/annotations/${ pointer(CANCEL_REQUESTED_ANNOTATION) }`,
    value: 'true',
  });

  return ops;
}

export function validateRun(request: RunRequest): void {
  const s = request.spec;
  const e = s.effects;

  if (
    request.apiVersion !== API_VERSION ||
    request.kind !== 'StorageValidationRun' ||
    !/^[a-z0-9]([-a-z0-9]*[a-z0-9])?-$/.test(request.metadata.generateName) ||
    request.metadata.generateName.length > 128
  ) {
    throw new Error('Invalid StorageValidationRun envelope');
  }

  if (!s.connectionRef.name || !s.connectionRef.uid || !s.storageClassRef.name) {
    throw new Error('connectionRef name/uid and storageClassRef name are required');
  }

  if (!['PreflightReadOnly', 'ProvisionAttach', 'MultiNodeBlock'].includes(s.mode)) {
    throw new Error('Unsupported validation mode');
  }

  if (
    s.nodeNames.length < 1 ||
    s.nodeNames.length > 8 ||
    s.nodeNames.some((n) => !n) ||
    new Set(s.nodeNames).size !== s.nodeNames.length
  ) {
    throw new Error('Select 1 to 8 unique nodes');
  }

  if (s.mode === 'ProvisionAttach' && s.nodeNames.length !== 1) {
    throw new Error('ProvisionAttach requires exactly 1 node');
  }

  if (s.mode === 'MultiNodeBlock' && s.nodeNames.length < 2) {
    throw new Error('MultiNodeBlock requires at least 2 nodes');
  }

  if (s.cleanupPolicy !== 'DeleteTestResources') {
    throw new Error('cleanupPolicy must be DeleteTestResources');
  }

  if (
    s.timeoutSeconds !== undefined &&
    (!Number.isInteger(s.timeoutSeconds) || s.timeoutSeconds < 30 || s.timeoutSeconds > 1800)
  ) {
    throw new Error('timeoutSeconds must be between 30 and 1800');
  }

  if (
    s.ttlSecondsAfterFinished !== undefined &&
    (!Number.isInteger(s.ttlSecondsAfterFinished) || s.ttlSecondsAfterFinished < 3600 || s.ttlSecondsAfterFinished > 604800)
  ) {
    throw new Error('ttlSecondsAfterFinished must be between 3600 and 604800');
  }

  if (
    ![e.maxProvisionedBytes, e.maxWriteBytes].every(Number.isSafeInteger) ||
    e.maxProvisionedBytes < 0 ||
    e.maxProvisionedBytes > 10737418240 ||
    e.maxWriteBytes < 0 ||
    e.maxWriteBytes > 1048576
  ) {
    throw new Error('Budget bytes out of bounds');
  }

  if (s.mode === 'PreflightReadOnly') {
    if (e.acknowledged || e.maxProvisionedBytes !== 0 || e.maxWriteBytes !== 0) {
      throw new Error('PreflightReadOnly must have acknowledged=false and zero budgets');
    }
  } else if (
    !e.acknowledged ||
    e.maxProvisionedBytes < 1073741824 ||
    e.maxWriteBytes < 4096 ||
    e.maxWriteBytes > e.maxProvisionedBytes
  ) {
    throw new Error('Write modes require acknowledgement and at least 1Gi / 4096 bytes budget');
  }
}

export function freshness(
  report: NodeStorageReport | undefined,
  nodeUID: string,
  maxAgeSeconds: number,
  now = Date.now()
): 'Fresh' | 'Stale' | 'Unknown' {
  const timestamp = Date.parse(report?.status?.receivedAt ?? '');

  if (
    !report ||
    report.spec.nodeRef.uid !== nodeUID ||
    report.status?.collectionState !== 'Complete' ||
    !Number.isFinite(timestamp) ||
    timestamp > now ||
    !Number.isFinite(maxAgeSeconds) ||
    maxAgeSeconds <= 0
  ) {
    return 'Unknown';
  }

  return now - timestamp > maxAgeSeconds * 1000 ? 'Stale' : 'Fresh';
}

export class StorageSetupApi {
  private host: HostTransport;

  constructor(host: HostTransport) {
    this.host = host;
  }

  async list<T>(path: string, signal?: AbortSignal): Promise<ResourceList<T>> {
    const items: T[] = [];
    let resourceVersion = '';
    let token = '';
    const seen = new Set<string>();

    do {
      const separator = path.includes('?') ? '&' : '?';
      const url = token ? `${ path }${ separator }continue=${ encodeURIComponent(token) }` : path;
      const page = await this.host.request<ResourceList<T>>('kubernetes', url, { signal });

      if (!page.metadata?.resourceVersion || (resourceVersion && page.metadata.resourceVersion !== resourceVersion)) {
        throw new ApiError(410, 'LIST_SNAPSHOT_CHANGED', 'List snapshot changed; relist required');
      }

      resourceVersion = page.metadata.resourceVersion;
      items.push(...(page.items ?? []));
      token = page.metadata.continue ?? '';

      if (token && seen.has(token)) {
        throw new ApiError(502, 'REPEATED_CONTINUE_TOKEN', 'Repeated continue token');
      }

      if (token) {
        seen.add(token);
      }
    } while (token);

    return {
      items,
      metadata: { resourceVersion },
    };
  }

  getStorageClass(name: string, signal?: AbortSignal): Promise<StorageClass> {
    return this.host.request<StorageClass>('kubernetes', paths.storageClass(name), { signal });
  }

  saveConnection(
    ns: string,
    name: string,
    spec: ConnectionSpec,
    existing?: StorageConnection,
    signal?: AbortSignal
  ): Promise<StorageConnection> {
    if (!existing) {
      return this.host.request<StorageConnection>('kubernetes', paths.connections(ns), {
        method:  'POST',
        headers: { 'Content-Type': 'application/json' },
        signal,
        body:    JSON.stringify({
          apiVersion: API_VERSION,
          kind:       'StorageConnection',
          metadata:   {
            name,
            namespace: ns,
          },
          spec,
        }),
      });
    }

    if (!existing.metadata.resourceVersion) {
      throw new Error('resourceVersion is required');
    }

    return this.host.request<StorageConnection>(
      'kubernetes',
      `${ paths.connections(ns) }/${ part(existing.metadata.name) }`,
      {
        method:  'PATCH',
        headers: { 'Content-Type': 'application/json-patch+json' },
        signal,
        body:    JSON.stringify([
          {
            op:    'test',
            path:  '/metadata/resourceVersion',
            value: existing.metadata.resourceVersion,
          },
          {
            op:    'replace',
            path:  '/spec',
            value: spec,
          },
        ]),
      }
    );
  }

  updateCDI(
    sc: StorageClass,
    accessMode: 'ReadWriteOnce' | 'ReadWriteMany',
    strategy: 'copy' | 'snapshot' | 'csi-clone',
    signal?: AbortSignal
  ): Promise<StorageClass> {
    return this.host.request<StorageClass>('kubernetes', paths.storageClass(sc.metadata.name), {
      method:  'PATCH',
      headers: { 'Content-Type': 'application/json-patch+json' },
      body:    JSON.stringify(cdiPatch(sc, accessMode, strategy)),
      signal,
    });
  }

  summary(ns: string, name: string, signal?: AbortSignal): Promise<ConnectionSummary> {
    if (this.host.getSummary) {
      return this.host.getSummary(ns, name, signal);
    }

    return this.host.request<ConnectionSummary>('summary', `${ paths.connections(ns) }/${ part(name) }`, { signal });
  }

  async createRun(
    ns: string,
    request: RunRequest,
    key: string,
    signal?: AbortSignal
  ): Promise<RunAccepted> {
    validateRun(request);

    if (!key || key.length > 128) {
      throw new Error('Idempotency-Key is required');
    }

    const body: RunRequest = {
      ...request,
      metadata: {
        ...request.metadata,
        namespace:   ns,
        annotations: {
          ...(request.metadata.annotations ?? {}),
          [IDEMPOTENCY_KEY_ANNOTATION]: key,
        },
      },
    };

    const created = await this.host.request<RunView>('kubernetes', paths.runs(ns), {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify(body),
      signal,
    });

    const createdName = created.metadata?.name ?? '';

    return {
      name:            createdName,
      namespace:       created.metadata?.namespace ?? ns,
      uid:             created.metadata?.uid ?? '',
      resourceVersion: created.metadata?.resourceVersion,
      statusURL:       `${ paths.runs(ns) }/${ part(createdName) }`,
    };
  }

  getRun(ns: string, name: string, signal?: AbortSignal): Promise<RunView> {
    return this.host.request<RunView>('kubernetes', `${ paths.runs(ns) }/${ part(name) }`, { signal });
  }

  async cancelRun(
    ns: string,
    name: string,
    resourceVersion: string,
    signal?: AbortSignal,
    hasAnnotations = true
  ): Promise<RunAccepted> {
    if (!resourceVersion) {
      throw new Error('resourceVersion is required to cancel a run');
    }

    const updated = await this.host.request<RunView>(
      'kubernetes',
      `${ paths.runs(ns) }/${ part(name) }`,
      {
        method:  'PATCH',
        headers: { 'Content-Type': 'application/json-patch+json' },
        body:    JSON.stringify(cancelRunPatch(resourceVersion, hasAnnotations)),
        signal,
      }
    );

    return {
      name:            updated.metadata?.name ?? name,
      namespace:       updated.metadata?.namespace ?? ns,
      uid:             updated.metadata?.uid ?? '',
      resourceVersion: updated.metadata?.resourceVersion,
      statusURL:       `${ paths.runs(ns) }/${ part(name) }`,
    };
  }
}
