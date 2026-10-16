import { useMutation, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query'
import {
  getDocument,
  listDocuments,
  uploadDocument,
  type MedicalDocumentListRow,
  type MedicalDocumentRow,
} from '@/lib/documents-api'
import { documentKeys } from './keys'
import { pollWhile } from './polling'

type DocumentList = { items: MedicalDocumentListRow[]; total: number }

export const isDocumentPending = (doc: { processing_status: string }) => doc.processing_status === 'pending'

export const documentListQueryOptions = (patientId: string) => ({
  queryKey: documentKeys.list(patientId),
  queryFn: (): Promise<DocumentList> => listDocuments(patientId),
  refetchInterval: pollWhile<DocumentList>((list) => list.items.some(isDocumentPending)),
})

export const documentQueryOptions = (id: string) => ({
  queryKey: documentKeys.detail(id),
  queryFn: () => getDocument(id),
  refetchInterval: pollWhile<MedicalDocumentRow>(isDocumentPending),
})

export const uploadDocumentOptions = (client: QueryClient, patientId: string) => ({
  mutationFn: (file: File) => uploadDocument(patientId, file),
  onSuccess: async (doc: MedicalDocumentRow) => {
    client.setQueryData(documentKeys.detail(doc.id), doc)
    // A list fetch started before the upload would otherwise land after it and drop the new row.
    await client.cancelQueries({ queryKey: documentKeys.list(patientId) })
    client.setQueryData<DocumentList>(documentKeys.list(patientId), (old) =>
      old && !old.items.some((d) => d.id === doc.id) ? { items: [doc, ...old.items], total: old.total + 1 } : old,
    )
  },
})

export function useDocuments(patientId: string) {
  return useQuery({ ...documentListQueryOptions(patientId), enabled: Boolean(patientId) })
}

export function useDocument(id: string | null) {
  return useQuery({ ...documentQueryOptions(id ?? ''), enabled: id !== null })
}

export function useUploadDocument(patientId: string) {
  return useMutation(uploadDocumentOptions(useQueryClient(), patientId))
}
