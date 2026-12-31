import { STORAGE_CLASS } from '@shell/config/types';
import { HCI } from '../../../types';
import { API_VERSION } from '../constants';
import {
  buildClusterApiUrl,
  buildConnectionSummary,
  computeStorageSetupCapabilities,
  type StoreLike,
} from '../steve-adapter';
import type {
  CSINode,
  KubeNode,
  NodeStorageReport,
  RunView,
  StorageConnection,
} from '../api';

function makeMockStore(schemas: Record<string, any>, multiCluster = false): StoreLike {
  return {
    getters: {
      'harvester/schemaFor':                     (type: string) => schemas[type],
      'harvester-common/getHarvesterClusterUrl': (url: string) => (multiCluster ? `/k8s/clusters/c-m-123/${ url }` : url),
    },
    dispatch: jest.fn().mockResolvedValue({}),
    watch:    jest.fn().mockReturnValue(() => {}),
  };
}

describe('storage-setup steve-adapter', () => {
  it('computes missing CRDs and disables CRD actions when schemas are absent', () => {
    const store = makeMockStore({
      [STORAGE_CLASS]: {
        collectionMethods: ['GET'],
        resourceMethods:   ['GET', 'PUT'],
      },
    });

    const status = computeStorageSetupCapabilities(store);

    expect(status.crdsInstalled).toBe(false);
    expect(status.missingCrds).toStrictEqual([
      'StorageConnection',
      'NodeStorageReport',
      'StorageValidationRun',
    ]);
    expect(status.capabilities.readConnection).toBe(false);
    expect(status.capabilities.editStorageClass).toBe(true);
    expect(status.capabilities.createRun).toBe(false);
  });

  it('enables full capabilities when all CRD schemas allow operations', () => {
    const fullSchema = {
      collectionMethods: ['GET', 'POST'],
      resourceMethods:   ['GET', 'PUT', 'PATCH', 'DELETE'],
    };
    const store = makeMockStore({
      [STORAGE_CLASS]:              fullSchema,
      [HCI.STORAGE_CONNECTION]:     fullSchema,
      [HCI.NODE_STORAGE_REPORT]:    fullSchema,
      [HCI.STORAGE_VALIDATION_RUN]: fullSchema,
    });

    const status = computeStorageSetupCapabilities(store);

    expect(status.crdsInstalled).toBe(true);
    expect(status.missingCrds).toStrictEqual([]);
    expect(status.capabilities.readConnection).toBe(true);
    expect(status.capabilities.writeConnection).toBe(true);
    expect(status.capabilities.readRawReports).toBe(true);
    expect(status.capabilities.createRun).toBe(true);
    expect(status.capabilities.cancelRun).toBe(true);
  });

  it('resolves standalone and multi-cluster Kubernetes API URLs safely', () => {
    const singleStore = makeMockStore({}, false);
    const multiStore = makeMockStore({}, true);

    expect(buildClusterApiUrl(singleStore, '/apis/storage.k8s.io/v1/storageclasses/unity-fc')).toBe(
      '/apis/storage.k8s.io/v1/storageclasses/unity-fc'
    );
    expect(buildClusterApiUrl(multiStore, '/apis/storage.k8s.io/v1/storageclasses/unity-fc')).toBe(
      '/k8s/clusters/c-m-123/apis/storage.k8s.io/v1/storageclasses/unity-fc'
    );
    expect(() => buildClusterApiUrl(singleStore, '//evil.example/path')).toThrow('Same-origin relative path is required');
  });

  it('synthesizes ConnectionSummary from StorageConnection, NodeStorageReport, CSINode, and Runs', () => {
    const now = Date.parse('2026-12-30T10:00:00Z');
    const connection: StorageConnection = {
      apiVersion: API_VERSION,
      kind:       'StorageConnection',
      metadata:   {
        name:       'unity-fc',
        namespace:  'storage-validation',
        uid:        'conn-uid-1',
        generation: 1,
      },
      spec: {
        transport:        'FC',
        driverRef:        { provisioner: 'csi-unity.dellemc.com' },
        storageClassRefs: [{ name: 'unity-fc' }],
        expectations:     { minOnlineHBAPorts: 1, maxReportAgeSeconds: 120 },
      },
      status: {
        observedGeneration: 1,
        selectedNodes:      [{ name: 'dr01', uid: 'node-uid-1' }],
      },
    };
    const reports: NodeStorageReport[] = [
      {
        metadata: { name: 'dr01' },
        spec:     { nodeRef: { name: 'dr01', uid: 'node-uid-1' } },
        status:   {
          receivedAt:      '2026-12-30T09:59:30Z',
          collectionState: 'Complete',
          fcPorts:         [{
            host: 'host1', portWWPN: '0x5000', portState: 'Online', speed: '16 Gbit'
          }],
        },
      },
    ];
    const csiNodes: CSINode[] = [
      {
        metadata: { name: 'dr01' },
        spec:     { drivers: [{ name: 'csi-unity.dellemc.com', nodeID: 'dr01' }] },
      },
    ];
    const nodes: KubeNode[] = [{ metadata: { name: 'dr01', uid: 'node-uid-1' } }];
    const runs: RunView[] = [
      {
        metadata: {
          name:              'svr-latest',
          namespace:         'storage-validation',
          uid:               'run-2',
          creationTimestamp: '2026-12-30T09:55:00Z',
        },
        spec: {
          connectionRef:   { name: 'unity-fc', uid: 'conn-uid-1' },
          storageClassRef: { name: 'unity-fc' },
          mode:            'PreflightReadOnly',
          nodeNames:       ['dr01'],
          effects:         {
            acknowledged: false, maxProvisionedBytes: 0, maxWriteBytes: 0
          },
          cleanupPolicy: 'DeleteTestResources',
        },
      },
    ];

    const summary = buildConnectionSummary({
      connection,
      reports,
      csiNodes,
      nodes,
      runs,
      now,
    });

    expect(summary.latestValidationRunRef?.name).toBe('svr-latest');
    expect(summary.nodes).toHaveLength(1);
    expect(summary.nodes?.[0].reportState).toBe('Fresh');
    expect(summary.nodes?.[0].checks?.find((c) => c.id === 'TRANSPORT_OBSERVATION')?.result).toBe('Passed');
    expect(summary.nodes?.[0].checks?.find((c) => c.id === 'CSI_REGISTRATION')?.result).toBe('Passed');
  });
});
