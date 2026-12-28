import type { RestState } from "./restTypes"
import type {
  Collection,
  CollectionListResponse,
  CollectionUiState,
  CollectionsPagination
} from "./collectionTypes"
import type { Video, VideoUiState } from "./videoTypes"
import type { ToastState } from "./toastTypes"
import type { User } from "./userTypes"
import type { DialogVisibilityState } from "../lib/dialog"

/*
 * Mirrors what reducers/index.js hands combineReducers: five hand-written
 * reducers plus one slice per entry in lib/redux_rest's `endpoints`, each
 * derived by redux-hammock's deriveReducers and therefore a RestState.
 *
 * The REST slices' type parameters describe what `data` holds once a request
 * succeeds. redux-hammock replaces `data` with the response unless the
 * endpoint declares a success handler, so `initialState` is not a guide:
 * `collections` starts as an empty Map but holds one Collection after a GET.
 * Only `videos` really accumulates a Map.
 */

export type CommonUiState = DialogVisibilityState & {
  drawerOpen: boolean
  menuVisibility: {
    [key: string]: boolean
  }
  FAQVisibility: Map<string, boolean>
}

export type RootState = {
  // hand-written reducers
  collectionsPagination: CollectionsPagination
  commonUi: CommonUiState
  collectionUi: CollectionUiState
  videoUi: VideoUiState
  toast: ToastState

  // derived from lib/redux_rest endpoints
  collectionsList: RestState<CollectionListResponse>
  // null after CLEAR_COLLECTION_DATA
  collections: RestState<Collection | null>
  uploadVideo: RestState<unknown>
  videos: RestState<Map<string, Video>>
  videoSubtitles: RestState<Map<string, unknown>>
  syncCollectionEdX: RestState<unknown>
  potentialCollectionOwners: RestState<{ users: Array<User> }>
}
