import { NODE, STORAGE_CLASS } from '@shell/config/types';
import { CSI_NODE, HCI } from '../../types';
import { STORAGE_SETUP_API_GROUP, API_VERSION } from './constants';
import {
  ApiError,
  freshness,
  paths,
  StorageSetupApi,
  type Capabilities,
  type Check,
  type ConnectionSummary,
  type ConnectionSummaryNode,
  type CSINode,
  type HostTransport,
  type KubeNode,
  type NodeStorageReport,
  type Resource,
  type RunView,
  type StorageConnection,
} from './api';
import type { HostWatchAdapter, WatchEvent } from './useResourceWatch';

export interface StoreLike {
  getters: Record<string, any>;
  dispatch: (action: string, payload?: any) => Promise<any>;
  watch: (
    getter: (state: any, getters: Record<string, any>) => any,
    cb: (value: any) => void,
    options?: Record<string, any>
  ) => () => void;
}

export interface SchemaStatus {
  capabilities: Capabilities;
  missingCrds: string[];
  crdsInstalled: boolean;
}

const REQUIRED_CRDS: { type: string; kind: string }[] = [
  {
    type: HCI.STORAGE_CONNECTION,
    kind: 'StorageConnection',
  },
  {
    type: HCI.NODE_STORAGE_REPORT,
    kind: 'NodeStorageReport',
  },
  {
    type: HCI.STORAGE_VALIDATION_RUN,
    kind: 'StorageValidationRun',
  },
];

function schemaAllows(schema: any, method: string, collection = false): boolean {
  if (!schema) {
    return false;
  }

  const methods: string[] = collection ? (schema.collectionMethods || []) : (schema.resourceMethods || []);
  const target = method.toUpperCase();

  return methods.some((m) => String(m).toUpperCase() === target);
}

export function computeStorageSetupCapabilities(store: StoreLike, inStore = 'harvester'): SchemaStatus {
  const schemaFor = store.getters[`${ inStore }/schemaFor`];
  const getSchema = (type: string) => (typeof schemaFor === 'function' ? schemaFor(type) : undefined);

  const connSchema = getSchema(HCI.STORAGE_CONNECTION);
  const reportSchema = getSchema(HCI.NODE_STORAGE_REPORT);
  const runSchema = getSchema(HCI.STORAGE_VALIDATION_RUN);
  const scSchema = getSchema(STORAGE_CLASS);

  const missingCrds = REQUIRED_CRDS
    .filter((entry) => !getSchema(entry.type))
    .map((entry) => entry.kind);

  const canReadConnection = schemaAllows(connSchema, 'GET', true);
  const canWriteConnection = schemaAllows(connSchema, 'POST', true) || schemaAllows(connSchema, 'PUT', false) || schemaAllows(connSchema, 'PATCH', false);
  const canEditStorageClass = schemaAllows(scSchema, 'PUT', false) || schemaAllows(scSchema, 'PATCH', false);
  const canReadRawReports = schemaAllows(reportSchema, 'GET', true);
  const canReadRun = schemaAllows(runSchema, 'GET', true);
  const canCreateRun = schemaAllows(runSchema, 'POST', true);
  const canCancelRun = schemaAllows(runSchema, 'PATCH', false) || schemaAllows(runSchema, 'PUT', false);

  return {
    missingCrds,
    crdsInstalled: missingCrds.length === 0,
    capabilities:  {
      readConnection:   canReadConnection,
      writeConnection:  canWriteConnection,
      editStorageClass: canEditStorageClass,
      readRawReports:   canReadRawReports,
      readRun:          canReadRun,
      readRawRuns:      canReadRun,
      createRun:        canCreateRun,
      cancelRun:        canCancelRun,
      multiNodeBlock:   canCreateRun,
    },
  };
}

export function buildClusterApiUrl(store: StoreLike, relativePath: string): string {
  if (!relativePath.startsWith('/') || relativePath.startsWith('//') || /[\\\r\n]/.test(relativePath)) {
    throw new ApiError(400, 'INVALID_PATH', 'Same-origin relative path is required');
  }

  const trimmed = relativePath.replace(/^\/+/, '');
  const resolver = store.getters['harvester-common/getHarvesterClusterUrl'];

  if (typeof resolver === 'function') {
    const resolved = resolver(trimmed);

    return resolved.startsWith('/') ? resolved : `/${ resolved }`;
  }

  return relativePath;
}

export function normalizeSteveError(error: any): ApiError {
  if (error instanceof ApiError) {
    return error;
  }

  const status = Number(error?.status ?? error?._status ?? error?.response?.status ?? 503);
  const code = String(error?.code ?? error?.reason ?? error?.statusText ?? 'REQUEST_FAILED');
  const message = typeof error?.message === 'string' && error.message ? error.message : 'Kubernetes API request failed';

  return new ApiError(Number.isFinite(status) ? status : 503, code, message);
}

function matchesSelector(labels: Record<string, string> | undefined, selector: Record<string, string> | undefined): boolean {
  if (!selector || !Object.keys(selector).length) {
    return true;
  }

  const target = labels ?? {};

  return Object.entries(selector).every(([key, value]) => target[key] === value);
}

function evaluateTransportCheck(
  connection: StorageConnection,
  report: NodeStorageReport | undefined,
  nodeName: string,
  state: 'Fresh' | 'Stale' | 'Unknown'
): Check {
  if (state !== 'Fresh' || !report) {
    return {
      id:            'TRANSPORT_OBSERVATION',
      nodeName,
      result:        'Unknown',
      reason:        state === 'Stale' ? 'ReportStale' : 'ReportMissing',
      evidenceLevel: 'Observed',
    };
  }

  if (connection.spec.transport === 'iSCSI') {
    const observed = report.status?.iscsi?.initiatorState === 'Observed';

    return {
      id:            'TRANSPORT_OBSERVATION',
      nodeName,
      result:        observed ? 'Passed' : 'Unknown',
      reason:        observed ? 'InitiatorObserved' : 'InitiatorUnknown',
      observedAt:    report.status?.observedAt ?? report.status?.receivedAt,
      evidenceLevel: 'Observed',
    };
  }

  const minOnline = connection.spec.expectations?.minOnlineHBAPorts ?? 1;
  const onlineCount = (report.status?.fcPorts ?? []).filter((p) => p.portState === 'Online').length;

  return {
    id:            'TRANSPORT_OBSERVATION',
    nodeName,
    result:        onlineCount >= minOnline ? 'Passed' : 'Failed',
    reason:        onlineCount >= minOnline ? 'OnlineHBAPortsObserved' : 'InsufficientOnlineHBAPorts',
    observedAt:    report.status?.observedAt ?? report.status?.receivedAt,
    evidenceLevel: 'Observed',
  };
}

function evaluateCSICheck(
  connection: StorageConnection,
  csiNode: CSINode | undefined,
  report: NodeStorageReport | undefined,
  nodeName: string
): Check {
  const provisioner = connection.spec.driverRef?.provisioner;

  if (!provisioner) {
    return {
      id:            'CSI_REGISTRATION',
      nodeName,
      result:        'Unknown',
      reason:        'ProvisionerMissing',
      evidenceLevel: 'Observed',
    };
  }

  if (csiNode) {
    const registered = (csiNode.spec?.drivers ?? []).some((d) => d.name === provisioner);

    return {
      id:            'CSI_REGISTRATION',
      nodeName,
      result:        registered ? 'Passed' : 'Failed',
      reason:        registered ? 'CSINodeRegistered' : 'CSINodeNotRegistered',
      evidenceLevel: 'Observed',
    };
  }

  const reportCsi = report?.status?.csiRegistrations?.find((c) => c.provisioner === provisioner);

  if (reportCsi) {
    return {
      id:            'CSI_REGISTRATION',
      nodeName,
      result:        reportCsi.registered ? 'Passed' : 'Failed',
      reason:        reportCsi.registered ? 'ReportCSIRegistered' : 'ReportCSINotRegistered',
      evidenceLevel: 'Observed',
    };
  }

  return {
    id:            'CSI_REGISTRATION',
    nodeName,
    result:        'Unknown',
    reason:        'CSINodeNotFound',
    evidenceLevel: 'Observed',
  };
}

export function buildConnectionSummary(params: {
  connection: StorageConnection;
  reports: NodeStorageReport[];
  csiNodes: CSINode[];
  nodes: KubeNode[];
  runs: RunView[];
  now?: number;
}): ConnectionSummary {
  const {
    connection,
    reports,
    csiNodes,
    nodes,
    runs,
    now = Date.now(),
  } = params;

  const maxAge = connection.spec.expectations?.maxReportAgeSeconds ?? 120;
  const selectedNodes = connection.status?.selectedNodes?.length ? connection.status.selectedNodes : nodes
    .filter((node) => matchesSelector(node.metadata?.labels, connection.spec.nodeSelector))
    .map((node) => ({
      name: node.metadata.name,
      uid:  node.metadata.uid ?? '',
    }));

  const summaryNodes: ConnectionSummaryNode[] = [];
  const allChecks: Check[] = [];

  for (const selected of selectedNodes) {
    const report = reports.find(
      (r) => r.spec?.nodeRef?.name === selected.name && (!selected.uid || r.spec?.nodeRef?.uid === selected.uid)
    );
    const csiNode = csiNodes.find((c) => c.metadata?.name === selected.name);
    const reportState = selected.uid ? freshness(report, selected.uid, maxAge, now) : 'Unknown';

    const transportCheck = evaluateTransportCheck(connection, report, selected.name, reportState);
    const csiCheck = evaluateCSICheck(connection, csiNode, report, selected.name);
    const checks = [transportCheck, csiCheck];

    allChecks.push(...checks);
    summaryNodes.push({
      name:  selected.name,
      fresh: reportState === 'Fresh',
      reportState,
      checks,
    });
  }

  const matchingRuns = runs
    .filter((run) => run.spec?.connectionRef?.uid === connection.metadata.uid)
    .sort((a, b) => {
      const timeA = Date.parse(a.metadata?.creationTimestamp ?? '') || 0;
      const timeB = Date.parse(b.metadata?.creationTimestamp ?? '') || 0;

      return timeB - timeA;
    });

  return {
    connection: {
      apiVersion: API_VERSION,
      kind:       'StorageConnection',
      namespace:  connection.metadata.namespace,
      name:       connection.metadata.name,
      uid:        connection.metadata.uid ?? '',
    },
    observedGeneration:     connection.status?.observedGeneration,
    conditions:             connection.status?.conditions ?? [],
    nodes:                  summaryNodes,
    checks:                 allChecks,
    latestValidationRunRef: matchingRuns[0] ? { name: matchingRuns[0].metadata.name } : undefined,
  };
}

function resolveSteveTypeForPath(path: string): { type: string; namespace?: string } | null {
  if (path === paths.allConnections) {
    return { type: HCI.STORAGE_CONNECTION };
  }

  const connMatch = path.match(new RegExp(`^/apis/${ STORAGE_SETUP_API_GROUP }/v1alpha1/namespaces/([^/]+)/storageconnections$`));

  if (connMatch) {
    return {
      type:      HCI.STORAGE_CONNECTION,
      namespace: decodeURIComponent(connMatch[1]),
    };
  }

  if (path === paths.reports) {
    return { type: HCI.NODE_STORAGE_REPORT };
  }

  const runMatch = path.match(new RegExp(`^/apis/${ STORAGE_SETUP_API_GROUP }/v1alpha1/namespaces/([^/]+)/storagevalidationruns$`));

  if (runMatch) {
    return {
      type:      HCI.STORAGE_VALIDATION_RUN,
      namespace: decodeURIComponent(runMatch[1]),
    };
  }

  return null;
}

function toPlainResource<T extends Resource>(item: any): T {
  return {
    apiVersion: item.apiVersion,
    kind:       item.kind,
    metadata:   item.metadata ? { ...item.metadata } : { name: item.name ?? '' },
    spec:       item.spec,
    status:     item.status,
  } as unknown as T;
}

export function createSteveTransport(store: StoreLike, inStore = 'harvester'): HostTransport {
  const getAll = <T extends Resource>(type: string): T[] => {
    const getter = store.getters[`${ inStore }/all`];

    if (typeof getter !== 'function') {
      return [];
    }

    const schemaFor = store.getters[`${ inStore }/schemaFor`];

    if (typeof schemaFor === 'function' && !schemaFor(type)) {
      return [];
    }

    return (getter(type) || []).map((entry: any) => toPlainResource<T>(entry));
  };

  return {
    async request<T>(channel: 'kubernetes' | 'summary', path: string, init: RequestInit = {}): Promise<T> {
      if (init.signal?.aborted) {
        throw new DOMException('Aborted', 'AbortError');
      }

      const url = buildClusterApiUrl(store, path);
      const headers: Record<string, string> = {};

      if (init.headers) {
        const entries = init.headers instanceof Headers ? Array.from(init.headers.entries()) : Object.entries(init.headers as Record<string, string>);

        for (const [k, v] of entries) {
          headers[k] = v;
        }
      }

      let data: unknown;

      if (typeof init.body === 'string') {
        try {
          data = JSON.parse(init.body);
        } catch {
          data = init.body;
        }
      } else {
        data = init.body;
      }

      try {
        const response = await store.dispatch(`${ inStore }/request`, {
          url,
          method: (init.method || 'GET').toLowerCase(),
          headers,
          data,
        });

        return (response?.data !== undefined && response?.status !== undefined ? response.data : response) as T;
      } catch (error) {
        throw normalizeSteveError(error);
      }
    },

    async getSummary(namespace: string, name: string, signal?: AbortSignal): Promise<ConnectionSummary> {
      if (signal?.aborted) {
        throw new DOMException('Aborted', 'AbortError');
      }

      const connections = getAll<StorageConnection>(HCI.STORAGE_CONNECTION);
      const connection = connections.find(
        (c) => c.metadata.name === name && (!c.metadata.namespace || c.metadata.namespace === namespace)
      );

      if (!connection) {
        throw new ApiError(404, 'CONNECTION_NOT_FOUND', `StorageConnection ${ namespace }/${ name } not found`);
      }

      const reports = getAll<NodeStorageReport>(HCI.NODE_STORAGE_REPORT);
      const csiNodes = getAll<CSINode>(CSI_NODE);
      const nodes = getAll<KubeNode>(NODE);
      const runs = getAll<RunView>(HCI.STORAGE_VALIDATION_RUN).filter(
        (r) => !r.metadata.namespace || r.metadata.namespace === namespace
      );

      return buildConnectionSummary({
        connection,
        reports,
        csiNodes,
        nodes,
        runs,
      });
    },
  };
}

export function createSteveWatchAdapter(store: StoreLike, inStore = 'harvester'): HostWatchAdapter {
  return {
    watch<T extends Resource>(options: {
      path: string;
      resourceVersion: string;
      signal: AbortSignal;
      onOpen: () => void;
      onEvent: (event: WatchEvent<T>) => void;
    }): Promise<void> {
      const target = resolveSteveTypeForPath(options.path);

      if (!target) {
        return Promise.reject(new ApiError(400, 'UNSUPPORTED_WATCH_PATH', `Unsupported watch path: ${ options.path }`));
      }

      return new Promise<void>((resolve, reject) => {
        if (options.signal.aborted) {
          resolve();

          return;
        }

        const schemaFor = store.getters[`${ inStore }/schemaFor`];

        if (typeof schemaFor === 'function' && !schemaFor(target.type)) {
          reject(new ApiError(403, 'CRD_NOT_INSTALLED', `CRD schema not installed: ${ target.type }`));

          return;
        }

        const previous = new Map<string, { rv: string; item: T }>();
        let unwatch: (() => void) | undefined;
        let syntheticRev = 0;

        const readItems = (): T[] => {
          const allFn = store.getters[`${ inStore }/all`];
          const raw = typeof allFn === 'function' ? (allFn(target.type) || []) : [];

          return raw
            .filter((item: any) => !target.namespace || item.metadata?.namespace === target.namespace)
            .map((item: any) => toPlainResource<T>(item));
        };

        const emitDiff = (nextItems: T[]) => {
          const nextKeys = new Set<string>();

          for (const item of nextItems) {
            const key = `${ item.metadata.namespace ?? '' }/${ item.metadata.name }`;
            const rv = item.metadata.resourceVersion || String(++syntheticRev);

            if (!item.metadata.resourceVersion) {
              item.metadata.resourceVersion = rv;
            }

            nextKeys.add(key);
            const prev = previous.get(key);

            if (!prev) {
              previous.set(key, { rv, item });
              options.onEvent({ type: 'ADDED', object: item });
            } else if (prev.rv !== rv || prev.item.metadata.uid !== item.metadata.uid) {
              previous.set(key, { rv, item });
              options.onEvent({ type: 'MODIFIED', object: item });
            }
          }

          for (const [key, prev] of previous.entries()) {
            if (!nextKeys.has(key)) {
              previous.delete(key);
              options.onEvent({ type: 'DELETED', object: prev.item });
            }
          }
        };

        const cleanup = () => {
          if (unwatch) {
            unwatch();
            unwatch = undefined;
          }

          options.signal.removeEventListener('abort', onAbort);
        };

        const onAbort = () => {
          cleanup();
          resolve();
        };

        options.signal.addEventListener('abort', onAbort, { once: true });

        store.dispatch(`${ inStore }/findAll`, { type: target.type })
          .then(() => {
            if (options.signal.aborted) {
              cleanup();
              resolve();

              return;
            }

            const initial = readItems();

            for (const item of initial) {
              const key = `${ item.metadata.namespace ?? '' }/${ item.metadata.name }`;
              const rv = item.metadata.resourceVersion || String(++syntheticRev);

              previous.set(key, { rv, item });
            }

            options.onOpen();

            unwatch = store.watch(
              () => {
                const allFn = store.getters[`${ inStore }/all`];
                const raw = typeof allFn === 'function' ? (allFn(target.type) || []) : [];

                return raw.map((item: any) => `${ item.metadata?.namespace ?? '' }/${ item.metadata?.name ?? '' }:${ item.metadata?.resourceVersion ?? '' }:${ item.metadata?.uid ?? '' }`).join('|');
              },
              () => {
                if (!options.signal.aborted) {
                  emitDiff(readItems());
                }
              }
            );
          })
          .catch((err) => {
            cleanup();
            reject(normalizeSteveError(err));
          });
      });
    },
  };
}

export function createStorageSetupBindings(store: StoreLike, inStore = 'harvester') {
  const transport = createSteveTransport(store, inStore);
  const hostWatch = createSteveWatchAdapter(store, inStore);
  const api = new StorageSetupApi(transport);

  return {
    api,
    hostWatch,
    transport,
  };
}
