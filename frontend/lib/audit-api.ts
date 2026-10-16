import { djangoApi, unwrap } from '@/lib/api/client'
import type { components } from '@/lib/api/django'

export type AccessEvent = components['schemas']['AccessEvent']
export type AccessEventList = components['schemas']['AccessEventList']

export const listAccessEvents = (page = 1, pageSize = 20) =>
  unwrap(djangoApi.GET('/api/v1/audit/access', { params: { query: { page, page_size: pageSize } } }))
