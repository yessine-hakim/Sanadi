import { djangoApi, unwrap } from '@/lib/api/client'
import type { components } from '@/lib/api/django'

export type ConsentState = components['schemas']['ConsentState']

export const getConsent = () => unwrap(djangoApi.GET('/api/v1/consent'))

export const postConsent = (grants: Record<string, boolean>) =>
  unwrap(djangoApi.POST('/api/v1/consent', { body: { grants } }))
