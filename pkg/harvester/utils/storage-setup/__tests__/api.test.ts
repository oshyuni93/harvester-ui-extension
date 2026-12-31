import {
  API_VERSION,
  cancelRunPatch,
  cdiPatch,
  freshness,
  StorageSetupApi,
  summaryNodeCheck,
  summaryReportState,
  validateRun,
  type HostTransport,
  type NodeStorageReport,
  type RunRequest,
  type StorageClass,
} from '../api';
import { parseCDI } from '../cdi';
import { CANCEL_REQUESTED_ANNOTATION, IDEMPOTENCY_KEY_ANNOTATION } from '../constants';

function makeRecordingTransport(calls: { channel: string; path: string; init?: RequestInit }[]): HostTransport {
  return {
    async request<T>(channel, path, init) {
      calls.push({
        channel,
        path,
        init,
      });

      return {
        metadata: {
          name:            'storage-validation-abc',
          namespace:       'storage-validation',
          uid:             'run-uid-1',
          resourceVersion: init?.method === 'POST' ? '201' : '202',
        },
      } as unknown as T;
    },
  };
}

describe('storage-setup api & cdi helpers', () => {
  it('parses valid CDI Block annotations and detects unknown/extra values', () => {
    const validSc: StorageClass = {
      metadata: {
        name:            'unity-fc',
        resourceVersion: '101',
        annotations:     {
          'cdi.harvesterhci.io/storageProfileVolumeModeAccessModes': '{"Block":["ReadWriteMany"]}',
          'cdi.harvesterhci.io/storageProfileCloneStrategy':         'copy',
        },
      },
      provisioner: 'csi-unity.dellemc.com',
    };

    expect(parseCDI(validSc)).toStrictEqual({
      accessModes:   ['ReadWriteMany'],
      cloneStrategy: 'copy',
      volumeMode:    'Block',
      warningCodes:  [],
    });

    const missingSc: StorageClass = {
      metadata:    { name: 'raw-sc' },
      provisioner: 'csi-unity.dellemc.com',
    };

    expect(parseCDI(missingSc)).toStrictEqual({
      accessModes:  [],
      volumeMode:   'Unknown',
      warningCodes: ['blockAccessUnknown', 'cloneStrategyUnknown'],
    });
  });

  it('builds CAS JSON Patch for CDI annotations without clobbering unrelated annotations', () => {
    const sc: StorageClass = {
      metadata: {
        name:            'unity-fc',
        resourceVersion: '55',
      },
      provisioner: 'csi-unity.dellemc.com',
    };

    const ops = cdiPatch(sc, 'ReadWriteMany', 'copy');

    expect(ops).toStrictEqual([
      {
        op:    'test',
        path:  '/metadata/resourceVersion',
        value: '55',
      },
      {
        op:    'add',
        path:  '/metadata/annotations',
        value: {},
      },
      {
        op:    'add',
        path:  '/metadata/annotations/cdi.harvesterhci.io~1storageProfileVolumeModeAccessModes',
        value: '{"Block":["ReadWriteMany"]}',
      },
      {
        op:    'add',
        path:  '/metadata/annotations/cdi.harvesterhci.io~1storageProfileCloneStrategy',
        value: 'copy',
      },
    ]);
  });

  it('builds CAS JSON Patch for StorageValidationRun cancellation', () => {
    const ops = cancelRunPatch('99', false);

    expect(ops).toStrictEqual([
      {
        op:    'test',
        path:  '/metadata/resourceVersion',
        value: '99',
      },
      {
        op:    'add',
        path:  '/metadata/annotations',
        value: {},
      },
      {
        op:    'add',
        path:  `/metadata/annotations/${ CANCEL_REQUESTED_ANNOTATION.replace('/', '~1') }`,
        value: 'true',
      },
    ]);
  });

  it('validates PreflightReadOnly and MultiNodeBlock run budgets strictly', () => {
    const preflight: RunRequest = {
      apiVersion: API_VERSION,
      kind:       'StorageValidationRun',
      metadata:   { generateName: 'storage-validation-' },
      spec:       {
        connectionRef:   { name: 'unity-fc', uid: 'uid-1' },
        storageClassRef: { name: 'unity-fc-test' },
        mode:            'PreflightReadOnly',
        nodeNames:       ['dr01'],
        effects:         {
          acknowledged:        false,
          maxProvisionedBytes: 0,
          maxWriteBytes:       0,
        },
        cleanupPolicy: 'DeleteTestResources',
      },
    };

    expect(() => validateRun(preflight)).not.toThrow();

    const invalidMulti: RunRequest = {
      ...preflight,
      spec: {
        ...preflight.spec,
        mode:      'MultiNodeBlock',
        nodeNames: ['dr01'],
        effects:   {
          acknowledged:        true,
          maxProvisionedBytes: 1073741824,
          maxWriteBytes:       4096,
        },
      },
    };

    expect(() => validateRun(invalidMulti)).toThrow('MultiNodeBlock requires at least 2 nodes');
  });

  it('computes freshness strictly against UID, collectionState, and maxAgeSeconds', () => {
    const now = Date.parse('2026-12-30T10:00:00Z');
    const report: NodeStorageReport = {
      metadata: { name: 'dr01' },
      spec:     { nodeRef: { name: 'dr01', uid: 'node-uid-1' } },
      status:   {
        receivedAt:      '2026-12-30T09:59:00Z',
        collectionState: 'Complete',
      },
    };

    expect(freshness(report, 'node-uid-1', 120, now)).toBe('Fresh');
    expect(freshness(report, 'node-uid-1', 30, now)).toBe('Stale');
    expect(freshness(report, 'wrong-uid', 120, now)).toBe('Unknown');
  });

  it('creates and cancels runs directly via Kubernetes channel on StorageSetupApi', async() => {
    const calls: { channel: string; path: string; init?: RequestInit }[] = [];
    const api = new StorageSetupApi(makeRecordingTransport(calls));
    const req: RunRequest = {
      apiVersion: API_VERSION,
      kind:       'StorageValidationRun',
      metadata:   { generateName: 'storage-validation-' },
      spec:       {
        connectionRef:   { name: 'unity-fc', uid: 'conn-uid-1' },
        storageClassRef: { name: 'unity-fc-test' },
        mode:            'PreflightReadOnly',
        nodeNames:       ['dr01'],
        effects:         {
          acknowledged:        false,
          maxProvisionedBytes: 0,
          maxWriteBytes:       0,
        },
        cleanupPolicy: 'DeleteTestResources',
      },
    };

    const accepted = await api.createRun('storage-validation', req, 'idem-key-123');

    expect(accepted.name).toBe('storage-validation-abc');
    expect(calls[0].channel).toBe('kubernetes');
    const sentBody = JSON.parse(String(calls[0].init?.body));

    expect(sentBody.metadata.annotations[IDEMPOTENCY_KEY_ANNOTATION]).toBe('idem-key-123');

    await api.cancelRun('storage-validation', 'storage-validation-abc', '201');
    expect(calls[1].init?.method).toBe('PATCH');
    expect(calls[1].init?.headers).toStrictEqual({ 'Content-Type': 'application/json-patch+json' });

    expect(summaryReportState({
      name:        'dr01',
      fresh:       true,
      reportState: 'Fresh',
    }, true)).toBe('Fresh');
    expect(summaryReportState({
      name:        'dr01',
      fresh:       true,
      reportState: 'Fresh',
    }, false)).toBe('Unknown');
    expect(
      summaryNodeCheck(
        {
          connection: {
            apiVersion: API_VERSION,
            kind:       'StorageConnection',
            name:       'unity-fc',
            uid:        'u1',
          },
          nodes: [{
            name:   'dr01',
            fresh:  true,
            checks: [{
              id:            'CSI_REGISTRATION',
              nodeName:      'dr01',
              result:        'Passed',
              reason:        'OK',
              evidenceLevel: 'Observed',
            }],
          }],
        },
        'dr01',
        'CSI_REGISTRATION'
      )?.result
    ).toBe('Passed');
  });
});
