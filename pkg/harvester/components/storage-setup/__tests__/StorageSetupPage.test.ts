import { mount, flushPromises } from '@vue/test-utils';
import StorageSetupPage from '../StorageSetupPage.vue';
import {
  API_VERSION,
  StorageSetupApi,
  type HostTransport,
  type StorageConnection,
} from '../../../utils/storage-setup/api';
import type { HostWatchAdapter } from '../../../utils/storage-setup/useResourceWatch';

function makeStaticHostWatch(): HostWatchAdapter {
  return {
    watch: ({ signal, onOpen }) => new Promise((resolve) => {
      onOpen();
      signal.addEventListener('abort', () => resolve(), { once: true });
    }),
  };
}

function makeFixtureTransport(conn?: StorageConnection, withCdi = false): HostTransport {
  return {
    async request<T>(_channel, path) {
      if (conn && path.includes('/storageconnections')) {
        return {
          items:    [conn],
          metadata: { resourceVersion: '10' },
        } as unknown as T;
      }

      if (path.includes('/storageclasses/unity-fc')) {
        return {
          metadata: {
            name:            'unity-fc',
            resourceVersion: '42',
            ...(withCdi ? {
              annotations: {
                'cdi.harvesterhci.io/storageProfileVolumeModeAccessModes': '{"Block":["ReadWriteMany"]}',
                'cdi.harvesterhci.io/storageProfileCloneStrategy':         'copy',
              },
            } : {}),
          },
          provisioner:   'csi-unity.dellemc.com',
          reclaimPolicy: 'Delete',
        } as unknown as T;
      }

      return {
        items:    [],
        metadata: { resourceVersion: '1' },
      } as unknown as T;
    },
    async getSummary() {
      return {
        connection: {
          apiVersion: API_VERSION,
          kind:       'StorageConnection',
          namespace:  'storage-validation',
          name:       'unity-fc',
          uid:        'conn-1',
        },
        nodes: [{
          name:        'dr01',
          fresh:       true,
          reportState: 'Fresh',
          checks:      [
            {
              id:            'TRANSPORT_OBSERVATION',
              nodeName:      'dr01',
              result:        'Passed',
              reason:        'OK',
              evidenceLevel: 'Observed',
            },
            {
              id:            'CSI_REGISTRATION',
              nodeName:      'dr01',
              result:        'Passed',
              reason:        'OK',
              evidenceLevel: 'Observed',
            },
          ],
        }],
      };
    },
  };
}

const commonStubs = {
  Tabbed:        { template: '<div class="stub-tabbed"><slot /></div>' },
  Tab:           { props: ['name', 'label'], template: '<section :data-tab="name"><slot /></section>' },
  SimpleBox:     { props: ['title'], template: '<div class="stub-box"><slot /></div>' },
  LabeledSelect: { props: ['value', 'label', 'options'], template: '<div class="stub-select">{{ label }}</div>' },
  LabeledInput:  { props: ['value', 'label'], template: '<div class="stub-input">{{ label }}</div>' },
  Checkbox:      { props: ['value', 'label'], template: '<div class="stub-checkbox">{{ label }}</div>' },
  BadgeState:    { props: ['label', 'color'], template: '<span class="stub-badge">{{ label }}</span>' },
  Banner:        { props: ['color'], template: '<div class="stub-banner"><slot /></div>' },
};

describe('storageSetupPage.vue', () => {
  it('renders 4 Rancher Tab panels without development tab and loads StorageClass CDI when CRDs are missing', async() => {
    const wrapper = mount(StorageSetupPage, {
      global: { stubs: commonStubs },
      props:  {
        api:                       new StorageSetupApi(makeFixtureTransport(undefined, true)),
        hostWatch:                 makeStaticHostWatch(),
        namespace:                 'default',
        isAllNamespaces:           true,
        activeNamespaces:          [],
        availableNamespaces:       ['default'],
        connectionName:            '',
        crdsInstalled:             false,
        approvedStorageClassNames: ['unity-fc'],
        allowedNodeNames:          ['dr01'],
        capabilities:              {
          readConnection:   false,
          writeConnection:  false,
          editStorageClass: true,
          readRawReports:   false,
          readRun:          false,
          readRawRuns:      false,
          createRun:        false,
          cancelRun:        false,
          multiNodeBlock:   false,
        },
      },
    });

    await flushPromises();

    const tabSections = wrapper.findAll('section[data-tab]');

    expect(tabSections).toHaveLength(4);
    expect(wrapper.find('section[data-tab="development"]').exists()).toBe(false);
    expect(wrapper.text()).toContain('Block / RWX');
    expect(wrapper.text()).toContain('CRD Missing');
    expect(wrapper.text()).toContain('nav.ns.all');
    expect(wrapper.text()).not.toContain('storage-validation');

    wrapper.unmount();
  });

  it('displays live connection summary when CRDs are installed', async() => {
    const conn: StorageConnection = {
      apiVersion: API_VERSION,
      kind:       'StorageConnection',
      metadata:   {
        name:            'unity-fc',
        namespace:       'storage-validation',
        uid:             'conn-1',
        resourceVersion: '10',
        generation:      1,
      },
      spec: {
        transport:        'FC',
        driverRef:        { provisioner: 'csi-unity.dellemc.com' },
        storageClassRefs: [{ name: 'unity-fc' }],
      },
      status: {
        observedGeneration: 1,
        selectedNodes:      [{ name: 'dr01', uid: 'n1' }],
      },
    };

    const wrapper = mount(StorageSetupPage, {
      global: { stubs: commonStubs },
      props:  {
        api:                       new StorageSetupApi(makeFixtureTransport(conn, false)),
        hostWatch:                 makeStaticHostWatch(),
        namespace:                 'storage-validation',
        connectionName:            'unity-fc',
        crdsInstalled:             true,
        approvedStorageClassNames: ['unity-fc'],
        allowedNodeNames:          ['dr01'],
        capabilities:              {
          readConnection:   true,
          writeConnection:  true,
          editStorageClass: true,
          readRawReports:   true,
          readRun:          true,
          readRawRuns:      true,
          createRun:        true,
          cancelRun:        true,
          multiNodeBlock:   true,
        },
      },
    });

    await flushPromises();

    expect(wrapper.text()).toContain('Responding');
    expect(wrapper.text()).toContain('dr01');
    expect(wrapper.text()).toContain('Fresh');

    wrapper.unmount();
  });
});
