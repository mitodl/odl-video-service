import { GET, PATCH, POST, INITIAL_STATE } from "redux-hammock/constants"
import * as R from "ramda"

import * as api from "../lib/api"
import type {
  Collection,
  CollectionListResponse
} from "../types/collectionTypes"
import {
  CLEAR_COLLECTION_ERRORS,
  CLEAR_COLLECTION_DATA
} from "../actions/collectionUi"

export const collectionsListEndpoint = {
  name:               "collectionsList",
  verbs:              [GET, POST],
  initialState:       { ...INITIAL_STATE, data: [] },
  getFunc:            (): Promise<CollectionListResponse> => api.getCollections(),
  postFunc:           (collection: Collection) => api.createCollection(collection),
  postSuccessHandler: (
    payload: Collection,
    data: CollectionListResponse | null
  ) => {
    return { results: [payload, ...(data ? data.results || [] : [])] }
  }
}

export const collectionsEndpoint = {
  name:         "collections",
  verbs:        [GET, PATCH],
  initialState: { ...INITIAL_STATE, data: new Map() },
  getFunc:      (collectionKey: string): Promise<Collection> =>
    api.getCollection(collectionKey),
  patchFunc: (
    collectionKey: string,
    payload: Record<string, unknown>
  ): Promise<Collection> => api.updateCollection(collectionKey, payload),
  extraActions: {
    [CLEAR_COLLECTION_ERRORS]: R.dissoc("error"),
    [CLEAR_COLLECTION_DATA]:   state => ({
      ...state,
      processing: false,
      loaded:     false,
      error:      null,
      data:       null
    })
  }
}

export const uploadVideoEndpoint = {
  name:         "uploadVideo",
  verbs:        [POST],
  initialState: { ...INITIAL_STATE },
  postFunc:     (
    collectionKey: string,
    files: Array<Record<string, unknown>>
  ): Promise<unknown> => api.uploadVideo(collectionKey, files)
}
