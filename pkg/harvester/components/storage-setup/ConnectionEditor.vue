<script setup lang="ts">
import {
  computed,
  onScopeDispose,
  ref,
  watch,
} from 'vue';
import { useStore } from 'vuex';
import { useI18n } from '@shell/composables/useI18n';
import SimpleBox from '@shell/components/SimpleBox';
import LabeledSelect from '@shell/components/form/LabeledSelect';
import { LabeledInput } from '@components/Form/LabeledInput';
import { Checkbox } from '@components/Form/Checkbox';
import { Banner } from '@components/Banner';
import { BadgeState } from '@components/BadgeState';
import {
  errorText,
  type Capabilities,
  type ConnectionSpec,
  type StorageClass,
  type StorageConnection,
  type StorageSetupApi,
} from '../../utils/storage-setup/api';
import {
  parseCDI,
  type AccessMode,
  type CDIWarningCode,
  type CloneStrategy,
} from '../../utils/storage-setup/cdi';

const props = defineProps<{
  api: StorageSetupApi;
  namespace: string;
  availableNamespaces?: string[];
  connection?: StorageConnection;
  capabilities: Capabilities;
  approvedStorageClassNames: string[];
}>();

const emit = defineEmits<{
  saved: [connection: StorageConnection];
  cdiLoaded: [storageClass: StorageClass];
}>();

const store = useStore();
const { t } = useI18n(store);

const targetNamespace = ref(props.connection?.metadata.namespace || props.namespace);
const name = ref('unity-fc');
const displayName = ref('Unity FC SAN');
const transport = ref<ConnectionSpec['transport']>('FC');
const provisioner = ref('');
const className = ref('');
const secretName = ref('');
const arrayId = ref('');
const vendor = ref<'Generic' | 'DellUnity'>('DellUnity');
const selectorJSON = ref('{}');
const maxAge = ref(120);
const paused = ref(false);
const accessMode = ref<AccessMode | ''>('');
const cloneStrategy = ref<CloneStrategy | ''>('');
const sc = ref<StorageClass>();
const busy = ref(false);
const classLoading = ref(false);
const message = ref('');
const messageIsError = ref(false);

const transportOptions = [
  {
    label: 'Fibre Channel (FC)',
    value: 'FC',
  },
  {
    label: 'iSCSI (TCP/IP)',
    value: 'iSCSI',
  },
];

const vendorOptions = [
  {
    label: 'DellUnity',
    value: 'DellUnity',
  },
  {
    label: 'Generic',
    value: 'Generic',
  },
];

const accessModeOptions = [
  {
    label: 'ReadWriteOnce',
    value: 'ReadWriteOnce',
  },
  {
    label: 'ReadWriteMany',
    value: 'ReadWriteMany',
  },
];

const cloneStrategyOptions = [
  {
    label: 'copy',
    value: 'copy',
  },
  {
    label: 'snapshot',
    value: 'snapshot',
  },
  {
    label: 'csi-clone',
    value: 'csi-clone',
  },
];

const storageClassOptions = computed(() => props.approvedStorageClassNames.map((item) => ({
  label: item,
  value: item,
})));

const namespaceOptions = computed(() => {
  const list = [...(props.availableNamespaces ?? [])];

  if (targetNamespace.value && !list.includes(targetNamespace.value)) {
    list.unshift(targetNamespace.value);
  }

  return Array.from(new Set(list)).map((ns) => ({
    label: ns,
    value: ns,
  }));
});

const currentCDI = computed(() => (sc.value ? parseCDI(sc.value) : undefined));

let base: StorageConnection | undefined;
let loadVersion = 0;
const abort = new AbortController();

onScopeDispose(() => abort.abort());

function warningLabel(code: CDIWarningCode): string {
  return t(`harvester.storageSetup.cdi.warnings.${ code }`);
}

function resetDraft() {
  base = props.connection ? JSON.parse(JSON.stringify(props.connection)) : undefined;
  const s = base?.spec;

  targetNamespace.value = base?.metadata.namespace ?? props.namespace;
  name.value = base?.metadata.name ?? 'unity-fc';
  displayName.value = s?.displayName ?? 'Unity FC SAN';
  transport.value = s?.transport ?? 'FC';
  provisioner.value = s?.driverRef.provisioner ?? '';
  className.value = s?.storageClassRefs[0]?.name ?? props.approvedStorageClassNames[0] ?? '';
  vendor.value = s?.backendRef?.vendor ?? 'DellUnity';
  arrayId.value = s?.backendRef?.arrayId ?? '';
  secretName.value = s?.backendRef?.credentialsSecretRef?.name ?? '';
  selectorJSON.value = JSON.stringify(s?.nodeSelector ?? {}, null, 2);
  maxAge.value = s?.expectations?.maxReportAgeSeconds ?? 120;
  paused.value = s?.paused ?? false;
  message.value = '';
  messageIsError.value = false;
}

async function loadClass() {
  const version = ++loadVersion;

  if (!className.value || !props.approvedStorageClassNames.includes(className.value)) {
    return;
  }

  const selected = className.value;

  classLoading.value = true;

  try {
    const result = await props.api.getStorageClass(selected, abort.signal);

    if (!abort.signal.aborted && version === loadVersion && selected === className.value) {
      sc.value = result;

      if (!props.connection && !provisioner.value && result.provisioner) {
        provisioner.value = result.provisioner;
      }

      const parsed = parseCDI(result);

      accessMode.value = parsed.accessModes[0] ?? '';
      cloneStrategy.value = parsed.cloneStrategy ?? '';
      emit('cdiLoaded', result);
    }
  } catch (error) {
    if (!abort.signal.aborted && version === loadVersion) {
      sc.value = undefined;
      message.value = errorText(error);
      messageIsError.value = true;
    }
  } finally {
    if (version === loadVersion) {
      classLoading.value = false;
    }
  }
}

watch(() => props.connection?.metadata.uid, resetDraft, { immediate: true });

watch(
  () => props.namespace,
  (nextNs) => {
    if (!props.connection && nextNs) {
      targetNamespace.value = nextNs;
    }
  }
);

watch(
  () => props.approvedStorageClassNames,
  (list) => {
    if (!className.value && list.length > 0) {
      className.value = list[0];
    }
  },
  { immediate: true }
);

watch(
  className,
  () => {
    sc.value = undefined;
    accessMode.value = '';
    cloneStrategy.value = '';
    loadClass();
  },
  { immediate: true }
);

async function save() {
  if (!props.capabilities.writeConnection || busy.value) {
    return;
  }

  busy.value = true;
  message.value = '';
  messageIsError.value = false;

  try {
    const selector: unknown = JSON.parse(selectorJSON.value);

    if (
      !selector ||
      Array.isArray(selector) ||
      typeof selector !== 'object' ||
      Object.keys(selector).length > 32 ||
      Object.values(selector).some((v) => typeof v !== 'string' || v.length > 253)
    ) {
      throw new Error('Invalid nodeSelector label map');
    }

    const parsedMaxAge = Number(maxAge.value);

    if (
      !/^[a-z0-9]([-a-z0-9.]*[a-z0-9])?$/.test(name.value) ||
      name.value.length > 253 ||
      !provisioner.value ||
      !props.approvedStorageClassNames.includes(className.value) ||
      !Number.isInteger(parsedMaxAge) ||
      parsedMaxAge < 30 ||
      parsedMaxAge > 3600
    ) {
      throw new Error('Invalid connection inputs');
    }

    const spec: ConnectionSpec = {
      ...base?.spec,
      displayName: displayName.value,
      transport:   transport.value,
      driverRef:   {
        ...base?.spec.driverRef,
        provisioner: provisioner.value,
      },
      backendRef: {
        vendor: vendor.value,
        ...(arrayId.value ? { arrayId: arrayId.value } : {}),
        ...(secretName.value ? { credentialsSecretRef: { name: secretName.value } } : {}),
      },
      storageClassRefs: [
        { name: className.value },
        ...(base?.spec.storageClassRefs.slice(1) ?? []).filter((r) => r.name !== className.value),
      ],
      nodeSelector: selector as Record<string, string>,
      expectations: {
        ...base?.spec.expectations,
        maxReportAgeSeconds: parsedMaxAge,
      },
      paused: paused.value,
    };

    const saved = await props.api.saveConnection(
      targetNamespace.value,
      name.value,
      spec,
      base,
      abort.signal
    );

    if (abort.signal.aborted) {
      return;
    }

    base = saved;
    emit('saved', saved);
    message.value = t('harvester.storageSetup.connection.savedNotice');
    messageIsError.value = false;
  } catch (error) {
    if (!abort.signal.aborted) {
      message.value = `${ errorText(error) } — ${ t('harvester.storageSetup.connection.conflictHint') }`;
      messageIsError.value = true;
    }
  } finally {
    busy.value = false;
  }
}

async function saveCDI() {
  if (
    !props.capabilities.editStorageClass ||
    !sc.value ||
    busy.value ||
    !accessMode.value ||
    !cloneStrategy.value
  ) {
    return;
  }

  busy.value = true;
  messageIsError.value = false;

  try {
    const saved = await props.api.updateCDI(
      sc.value,
      accessMode.value,
      cloneStrategy.value,
      abort.signal
    );

    if (!abort.signal.aborted) {
      sc.value = saved;
      emit('cdiLoaded', saved);
      message.value = t('harvester.storageSetup.cdi.savedNotice');
    }
  } catch (error) {
    if (!abort.signal.aborted) {
      message.value = `${ errorText(error) } — ${ t('harvester.storageSetup.cdi.conflictHint') }`;
      messageIsError.value = true;
    }
  } finally {
    busy.value = false;
  }
}

function reloadDraft() {
  resetDraft();
  loadClass();
}
</script>

<template>
  <div>
    <Banner
      v-if="message"
      :color="messageIsError ? 'warning' : 'success'"
      class="mb-20"
    >
      {{ message }}
    </Banner>

    <div class="row">
      <div class="col span-7">
        <SimpleBox :title="t('harvester.storageSetup.connection.title')">
          <form @submit.prevent="save">
            <div class="row mb-15">
              <div class="col span-4">
                <LabeledSelect
                  v-model:value="targetNamespace"
                  :label="t('generic.namespace')"
                  :options="namespaceOptions"
                  :disabled="!capabilities.writeConnection || busy || !!connection"
                  required
                />
              </div>
              <div class="col span-4">
                <LabeledInput
                  v-model:value="name"
                  :label="t('harvester.storageSetup.connection.name')"
                  :disabled="!capabilities.writeConnection || busy || !!connection"
                  required
                />
              </div>
              <div class="col span-4">
                <LabeledInput
                  v-model:value="displayName"
                  :label="t('harvester.storageSetup.connection.displayName')"
                  :disabled="!capabilities.writeConnection || busy"
                />
              </div>
            </div>

            <div class="row mb-15">
              <div class="col span-6">
                <LabeledSelect
                  v-model:value="transport"
                  :label="t('harvester.storageSetup.connection.transport')"
                  :options="transportOptions"
                  :disabled="!capabilities.writeConnection || busy"
                />
              </div>
              <div class="col span-6">
                <LabeledSelect
                  v-model:value="className"
                  :label="t('harvester.storageSetup.connection.storageClass')"
                  :options="storageClassOptions"
                  :disabled="!capabilities.writeConnection || busy"
                  required
                />
              </div>
            </div>

            <div class="row mb-15">
              <div class="col span-12">
                <LabeledInput
                  v-model:value="provisioner"
                  :label="t('harvester.storageSetup.connection.provisioner')"
                  :disabled="!capabilities.writeConnection || busy"
                  required
                />
              </div>
            </div>

            <div class="row mb-15">
              <div class="col span-6">
                <LabeledSelect
                  v-model:value="vendor"
                  :label="t('harvester.storageSetup.connection.backend')"
                  :options="vendorOptions"
                  :disabled="!capabilities.writeConnection || busy"
                />
              </div>
              <div class="col span-6">
                <LabeledInput
                  v-model:value="arrayId"
                  :label="t('harvester.storageSetup.connection.arrayId')"
                  :disabled="!capabilities.writeConnection || busy"
                />
              </div>
            </div>

            <div class="row mb-15">
              <div class="col span-12">
                <LabeledInput
                  v-model:value="secretName"
                  :label="t('harvester.storageSetup.connection.secretName')"
                  :disabled="!capabilities.writeConnection || busy"
                />
                <p class="text-muted mt-5 field-hint">
                  {{ t('harvester.storageSetup.connection.secretHint') }}
                </p>
              </div>
            </div>

            <div class="row mb-15">
              <div class="col span-12">
                <LabeledInput
                  v-model:value="selectorJSON"
                  type="multiline"
                  :label="t('harvester.storageSetup.connection.nodeSelector')"
                  :disabled="!capabilities.writeConnection || busy"
                />
              </div>
            </div>

            <div class="row mb-20 align-center">
              <div class="col span-6">
                <LabeledInput
                  v-model:value="maxAge"
                  type="number"
                  min="30"
                  max="3600"
                  :label="t('harvester.storageSetup.connection.maxReportAge')"
                  :disabled="!capabilities.writeConnection || busy"
                  required
                />
              </div>
              <div class="col span-6">
                <Checkbox
                  v-model:value="paused"
                  :label="t('harvester.storageSetup.connection.paused')"
                  :disabled="!capabilities.writeConnection || busy"
                />
              </div>
            </div>

            <div class="action-bar">
              <button
                class="btn role-primary"
                type="submit"
                :disabled="!capabilities.writeConnection || busy"
              >
                {{ t('harvester.storageSetup.connection.saveButton') }}
              </button>
              <button
                type="button"
                class="btn role-secondary"
                :disabled="busy"
                @click="reloadDraft"
              >
                {{ t('harvester.storageSetup.connection.resetButton') }}
              </button>
              <span class="text-muted mono ml-auto">
                CAS RV: {{ connection?.metadata.resourceVersion ?? 'new' }}
              </span>
            </div>
          </form>
        </SimpleBox>
      </div>

      <div class="col span-5">
        <SimpleBox :title="t('harvester.storageSetup.cdi.title')">
          <div class="box-header-meta mb-15">
            <span class="text-muted">{{ t('harvester.storageSetup.cdi.description') }}</span>
            <BadgeState
              color="bg-info"
              label="Block"
            />
          </div>

          <div
            v-if="!capabilities.writeConnection && storageClassOptions.length"
            class="mb-15"
          >
            <LabeledSelect
              v-model:value="className"
              :label="t('harvester.storageSetup.connection.storageClass')"
              :options="storageClassOptions"
            />
          </div>

          <div class="mb-15">
            <button
              type="button"
              class="btn role-secondary btn-sm"
              :disabled="classLoading || busy || !className"
              @click="loadClass"
            >
              {{ classLoading ? t('harvester.storageSetup.cdi.loading') : t('harvester.storageSetup.cdi.loadButton') }}
            </button>
          </div>

          <dl
            v-if="sc"
            class="kv-list mb-15"
          >
            <div>
              <dt>StorageClass</dt>
              <dd class="mono">
                {{ sc.metadata.name }}
              </dd>
            </div>
            <div>
              <dt>Provisioner</dt>
              <dd class="mono">
                {{ sc.provisioner || 'Unknown' }}
              </dd>
            </div>
            <div>
              <dt>ReclaimPolicy</dt>
              <dd class="mono">
                {{ sc.reclaimPolicy ?? 'Unknown' }}
              </dd>
            </div>
            <div>
              <dt>resourceVersion</dt>
              <dd class="mono">
                {{ sc.metadata.resourceVersion }}
              </dd>
            </div>
            <div>
              <dt>{{ t('harvester.storageSetup.cdi.currentBlockAccess') }}</dt>
              <dd class="mono">
                {{ currentCDI?.accessModes.join(', ') || 'Unknown' }}
              </dd>
            </div>
            <div>
              <dt>{{ t('harvester.storageSetup.cdi.currentClone') }}</dt>
              <dd class="mono">
                {{ currentCDI?.cloneStrategy ?? 'Unknown' }}
              </dd>
            </div>
          </dl>

          <Banner
            v-if="sc && provisioner && sc.provisioner !== provisioner"
            color="warning"
            class="mb-10"
          >
            {{ t('harvester.storageSetup.cdi.provisionerMismatch') }}
          </Banner>
          <Banner
            v-for="code in currentCDI?.warningCodes ?? []"
            :key="code"
            color="warning"
            class="mb-10"
          >
            {{ warningLabel(code) }}
          </Banner>

          <div class="mb-15">
            <LabeledSelect
              v-model:value="accessMode"
              :label="t('harvester.storageSetup.cdi.blockAccessMode')"
              :placeholder="t('harvester.storageSetup.cdi.selectRequired')"
              :options="accessModeOptions"
              :disabled="!capabilities.editStorageClass || busy || classLoading || !sc"
            />
          </div>

          <div class="mb-15">
            <LabeledSelect
              v-model:value="cloneStrategy"
              :label="t('harvester.storageSetup.cdi.cloneStrategy')"
              :placeholder="t('harvester.storageSetup.cdi.selectRequired')"
              :options="cloneStrategyOptions"
              :disabled="!capabilities.editStorageClass || busy || classLoading || !sc"
            />
          </div>

          <button
            type="button"
            class="btn role-primary mb-15"
            :disabled="!capabilities.editStorageClass || busy || classLoading || !sc || (!!provisioner && sc.provisioner !== provisioner) || !accessMode || !cloneStrategy"
            @click="saveCDI"
          >
            {{ t('harvester.storageSetup.cdi.saveButton') }}
          </button>

          <p class="text-muted field-hint">
            {{ t('harvester.storageSetup.cdi.footnote') }}
          </p>
        </SimpleBox>
      </div>
    </div>
  </div>
</template>
