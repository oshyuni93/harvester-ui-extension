export const STORAGE_SETUP_API_GROUP = 'storage.example.com' as const;
export const STORAGE_SETUP_API_VERSION = 'v1alpha1' as const;
export const API_VERSION = `${ STORAGE_SETUP_API_GROUP }/${ STORAGE_SETUP_API_VERSION }` as const;

export const CANCEL_REQUESTED_ANNOTATION = `${ STORAGE_SETUP_API_GROUP }/cancel-requested` as const;
export const IDEMPOTENCY_KEY_ANNOTATION = `${ STORAGE_SETUP_API_GROUP }/idempotency-key` as const;

export const STORAGE_SETUP_DEFAULT_NAMESPACE = 'storage-validation';
