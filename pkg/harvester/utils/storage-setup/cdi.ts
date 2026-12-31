import type { StorageClass } from './api';

export const CDI_MODES = 'cdi.harvesterhci.io/storageProfileVolumeModeAccessModes';
export const CDI_STRATEGY = 'cdi.harvesterhci.io/storageProfileCloneStrategy';

export type AccessMode = 'ReadWriteOnce' | 'ReadWriteMany';
export type CloneStrategy = 'copy' | 'snapshot' | 'csi-clone';

export type CDIWarningCode =
  | 'blockAccessUnknown'
  | 'extraAccessModesOutOfScope'
  | 'cloneStrategyUnknown';

export interface CDISettings {
  accessModes: AccessMode[];
  cloneStrategy?: CloneStrategy;
  volumeMode: 'Block' | 'Unknown';
  warningCodes: CDIWarningCode[];
}

export function parseCDI(sc: StorageClass): CDISettings {
  const annotations = sc.metadata.annotations ?? {};
  const settings: CDISettings = {
    accessModes:  [],
    volumeMode:   'Unknown',
    warningCodes: [],
  };

  try {
    const parsed: unknown = JSON.parse(annotations[CDI_MODES] ?? 'null');

    if (
      !parsed ||
      typeof parsed !== 'object' ||
      Array.isArray(parsed) ||
      !('Block' in parsed) ||
      !Array.isArray((parsed as { Block: unknown }).Block)
    ) {
      throw new Error('Missing Block annotation');
    }

    const rawBlock = (parsed as { Block: unknown[] }).Block;

    settings.accessModes = rawBlock.filter(
      (value: unknown): value is AccessMode => value === 'ReadWriteOnce' || value === 'ReadWriteMany'
    );

    if (!settings.accessModes.length) {
      throw new Error('No editable Block access mode');
    }

    settings.volumeMode = 'Block';

    if (settings.accessModes.length !== rawBlock.length) {
      settings.warningCodes.push('extraAccessModesOutOfScope');
    }
  } catch {
    settings.warningCodes.push('blockAccessUnknown');
  }

  const strategy = annotations[CDI_STRATEGY];

  if (strategy === 'copy' || strategy === 'snapshot' || strategy === 'csi-clone') {
    settings.cloneStrategy = strategy;
  } else {
    settings.warningCodes.push('cloneStrategyUnknown');
  }

  return settings;
}
