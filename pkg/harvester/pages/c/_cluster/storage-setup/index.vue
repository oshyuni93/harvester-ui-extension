<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { useStore } from 'vuex';
import { useRoute } from 'vue-router';
import Loading from '@shell/components/Loading';
import SimpleBox from '@shell/components/SimpleBox';
import { Banner } from '@components/Banner';
import { NAMESPACE, NODE, STORAGE_CLASS } from '@shell/config/types';
import { allHash } from '@shell/utils/promise';
import { useI18n } from '@shell/composables/useI18n';
import StorageSetupPage from '../../../../components/storage-setup/StorageSetupPage.vue';
import { CSI_NODE, HCI } from '../../../../types';
import {
  computeStorageSetupCapabilities,
  createStorageSetupBindings,
  type CSINode,
  type StorageClass,
} from '../../../../utils/storage-setup';

const store = useStore();
const route = useRoute();
const { t } = useI18n(store);

const loading = ref(true);
const selectedProfile = ref('');

const inStore = computed(() => store.getters['currentProduct']?.inStore || 'harvester');
const clusterId = computed(() => String(route.params?.cluster || store.getters['clusterId'] || 'local'));

const principalId = computed(() => {
  const user = store.getters['auth/v3User'];

  return user?.id || user?.username || 'current-user';
});

const isAllNamespaces = computed<boolean>(() => {
  const flag = store.getters['isAllNamespaces'];

  return flag === undefined ? true : !!flag;
});

const availableNamespaces = computed<string[]>(() => {
  const list = store.getters[`${ inStore.value }/all`](NAMESPACE) || [];

  return list
    .filter((ns: any) => !ns.isSystem)
    .map((ns: any) => ns.metadata?.name || ns.name)
    .filter(Boolean)
    .sort();
});

const activeNamespaces = computed<string[]>(() => {
  if (isAllNamespaces.value) {
    return [];
  }

  const cache = store.getters['activeNamespaceCache'] || {};

  return Object.keys(cache).filter((ns) => cache[ns]).sort();
});

const defaultNamespace = computed<string>(() => {
  if (!isAllNamespaces.value && activeNamespaces.value.length === 1) {
    return activeNamespaces.value[0];
  }

  const storeDefault = store.getters['defaultNamespace'];

  if (typeof storeDefault === 'string' && storeDefault) {
    return storeDefault;
  }

  if (availableNamespaces.value.includes('default')) {
    return 'default';
  }

  return availableNamespaces.value[0] || 'default';
});

const schemaStatus = computed(() => computeStorageSetupCapabilities(store as any, inStore.value));
const bindings = computed(() => createStorageSetupBindings(store as any, inStore.value));

const allStorageClasses = computed<StorageClass[]>(() => {
  const list = store.getters[`${ inStore.value }/all`](STORAGE_CLASS) || [];

  return list.map((item: any) => ({
    metadata:          item.metadata || { name: item.name || '' },
    provisioner:       item.provisioner || '',
    reclaimPolicy:     item.reclaimPolicy,
    volumeBindingMode: item.volumeBindingMode,
    parameters:        item.parameters,
  }));
});

const approvedStorageClassNames = computed(() => allStorageClasses.value
  .map((sc) => sc.metadata.name)
  .filter(Boolean)
  .sort());

const allowedNodeNames = computed<string[]>(() => {
  const list = store.getters[`${ inStore.value }/all`](NODE) || [];

  return list
    .map((n: any) => n.metadata?.name || n.name)
    .filter(Boolean)
    .sort();
});

const csiNodes = computed<CSINode[]>(() => {
  const schemaFor = store.getters[`${ inStore.value }/schemaFor`];

  if (typeof schemaFor === 'function' && !schemaFor(CSI_NODE)) {
    return [];
  }

  const list = store.getters[`${ inStore.value }/all`](CSI_NODE) || [];

  return list.map((item: any) => ({
    metadata: item.metadata || { name: item.name || '' },
    spec:     item.spec,
  }));
});

const namespaceScopeKey = computed(() => (isAllNamespaces.value ? 'all' : activeNamespaces.value.join(',')));

const pageKey = computed(() => [
  clusterId.value,
  namespaceScopeKey.value,
  principalId.value,
  schemaStatus.value.crdsInstalled ? 'ready' : 'no-crd',
].join('/'));

onMounted(async() => {
  const schemaFor = store.getters[`${ inStore.value }/schemaFor`];
  const hasSchema = (type: string) => (typeof schemaFor === 'function' ? !!schemaFor(type) : false);
  const hash: Record<string, Promise<any>> = {};

  if (hasSchema(STORAGE_CLASS)) {
    hash.storageClasses = store.dispatch(`${ inStore.value }/findAll`, { type: STORAGE_CLASS });
  }

  if (hasSchema(NODE)) {
    hash.nodes = store.dispatch(`${ inStore.value }/findAll`, { type: NODE });
  }

  if (hasSchema(CSI_NODE)) {
    hash.csiNodes = store.dispatch(`${ inStore.value }/findAll`, { type: CSI_NODE });
  }

  if (hasSchema(NAMESPACE)) {
    hash.namespaces = store.dispatch(`${ inStore.value }/findAll`, { type: NAMESPACE });
  }

  for (const crdType of [HCI.STORAGE_CONNECTION, HCI.NODE_STORAGE_REPORT, HCI.STORAGE_VALIDATION_RUN]) {
    if (hasSchema(crdType)) {
      hash[crdType] = store.dispatch(`${ inStore.value }/findAll`, { type: crdType });
    }
  }

  try {
    await allHash(hash);
  } catch {
    // Individual resource failures are handled gracefully by schemaStatus / watch state
  } finally {
    loading.value = false;
  }
});
</script>

<template>
  <Loading v-if="loading" />
  <div v-else>
    <StorageSetupPage
      :key="pageKey"
      :api="bindings.api"
      :host-watch="bindings.hostWatch"
      :namespace="defaultNamespace"
      :is-all-namespaces="isAllNamespaces"
      :active-namespaces="activeNamespaces"
      :available-namespaces="availableNamespaces"
      :connection-name="selectedProfile"
      :capabilities="schemaStatus.capabilities"
      :approved-storage-class-names="approvedStorageClassNames"
      :allowed-node-names="allowedNodeNames"
      :crds-installed="schemaStatus.crdsInstalled"
      @profile-changed="selectedProfile = $event"
    >
      <template #banner>
        <Banner
          v-if="!schemaStatus.crdsInstalled"
          color="info"
          class="mb-20"
        >
          {{ t('harvester.storageSetup.crdMissingBanner', { crds: schemaStatus.missingCrds.join(', ') }) }}
        </Banner>
      </template>

      <template #overview-extra>
        <SimpleBox
          v-if="!schemaStatus.crdsInstalled"
          :title="t('harvester.storageSetup.clusterSnapshot.title')"
          class="mb-20"
        >
          <p class="text-muted field-hint mb-15">
            {{ t('harvester.storageSetup.clusterSnapshot.subtitle') }}
          </p>

          <h4 class="sub-heading">
            {{ t('harvester.storageSetup.clusterSnapshot.storageClasses') }} ({{ allStorageClasses.length }})
          </h4>
          <table class="harvester-table mb-20">
            <thead>
              <tr>
                <th>Name</th>
                <th>Provisioner</th>
                <th>{{ t('harvester.storageSetup.clusterSnapshot.reclaimPolicy') }}</th>
                <th>{{ t('harvester.storageSetup.clusterSnapshot.bindingMode') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="sc in allStorageClasses"
                :key="sc.metadata.name"
              >
                <td class="mono">
                  {{ sc.metadata.name }}
                </td>
                <td class="mono">
                  {{ sc.provisioner }}
                </td>
                <td class="mono">
                  {{ sc.reclaimPolicy || '-' }}
                </td>
                <td class="mono">
                  {{ sc.volumeBindingMode || '-' }}
                </td>
              </tr>
              <tr v-if="!allStorageClasses.length">
                <td
                  colspan="4"
                  class="text-center text-muted"
                >
                  {{ t('harvester.storageSetup.clusterSnapshot.none') }}
                </td>
              </tr>
            </tbody>
          </table>

          <h4 class="sub-heading">
            {{ t('harvester.storageSetup.clusterSnapshot.csiNodes') }} ({{ csiNodes.length }})
          </h4>
          <table class="harvester-table">
            <thead>
              <tr>
                <th>Node</th>
                <th>{{ t('harvester.storageSetup.clusterSnapshot.drivers') }}</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="csiNode in csiNodes"
                :key="csiNode.metadata.name"
              >
                <td class="mono">
                  {{ csiNode.metadata.name }}
                </td>
                <td class="mono">
                  {{ (csiNode.spec?.drivers || []).map((d) => d.name).join(', ') || t('harvester.storageSetup.clusterSnapshot.none') }}
                </td>
              </tr>
              <tr v-if="!csiNodes.length">
                <td
                  colspan="2"
                  class="text-center text-muted"
                >
                  {{ t('harvester.storageSetup.clusterSnapshot.none') }}
                </td>
              </tr>
            </tbody>
          </table>
        </SimpleBox>
      </template>
    </StorageSetupPage>
  </div>
</template>
