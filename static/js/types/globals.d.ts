import type { Video } from "./videoTypes"

// Ambient globals the app reads off `window` or that the bundler injects.
// This file has a top-level import, so it is a module; the declarations have
// to be wrapped in `declare global` to stay ambient.
declare global {
  const SETTINGS: {
    public_path: string
    FEATURES: {
      [key: string]: boolean
    }
    cloudfront_base_url: string
    video: Video
    videoKey: string
    is_video_admin?: boolean
    is_app_admin: boolean
    is_edx_course_admin: boolean
    user: string | null
    email: string | null
    dropbox_key: string
    support_email_address: string
    // Sent by ui/views.py:83 and read by EditVideoFormDialog to cap the
    // thumbnail upload; absent from the old Flow declaration.
    thumbnail_upload_max_size: number
    // edX video image limits, sent by default_js_settings in ui/views.py.
    thumbnail_min_width: number
    thumbnail_min_height: number
    thumbnail_aspect_ratio: number
    thumbnail_aspect_ratio_error_margin: number
    status_code?: number
    sentry_dsn: string
    release_version: string
    environment: string
  }

  const videojs: (...args: any[]) => any

  interface Window {
    // Injected by the Redux DevTools browser extension; absent in production
    // and in tests, which is why store/configureStore falls back to `compose`.
    __REDUX_DEVTOOLS_EXTENSION_COMPOSE__?: typeof import("redux").compose
  }
}

export {}
