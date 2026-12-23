import _ from "lodash"
import casual from "casual-browserify"

import {
  DESCRIPTION_FORMAT_TEXT,
  ENCODING_HLS,
  ENCODING_ORIGINAL,
  VIDEO_STATUS_COMPLETE
} from "../constants"
import { makeCounter } from "../util/test_utils"

import type { Video } from "../types/videoTypes"

const videoFileId = makeCounter()

const videoThumbnailId = makeCounter()

const videoSubtitleId = makeCounter()

const makeObjectKey = (videoKey: string, encoding: string): string =>
  encoding === ENCODING_ORIGINAL ?
    `${videoKey}/video.mp4` :
    `transcoded/${videoKey}/video__index.m3u8`

const makeSubtitleObjectKey = (videoKey: string, lang: string): string =>
  `subtitles/${videoKey}/subtitle_${lang}.vtt`

export const makeVideoFile = (
  videoKey: string = casual.uuid,
  encoding: string = ENCODING_ORIGINAL
) => ({
  id:             videoFileId(),
  created_at:     casual.moment.format(),
  s3_object_key:  makeObjectKey(videoKey, encoding),
  encoding:       encoding,
  bucket_name:    casual.text,
  cloudfront_url: `https://fake.cloudfront.fake/${makeObjectKey(
    videoKey,
    encoding
  )}`
})

export const makeVideoThumbnail = (
  videoKey: string = casual.uuid,
  encoding: string = ENCODING_ORIGINAL
) => ({
  id:             videoThumbnailId(),
  created_at:     casual.moment.format(),
  s3_object_key:  makeObjectKey(videoKey, encoding),
  bucket_name:    casual.text,
  cloudfront_url: `https://fake.cloudfront.fake/${makeObjectKey(
    videoKey,
    encoding
  )}`,
  uploaded_by_user: true
})

export const makeVideoSubtitle = (
  videoKey: string = casual.uuid,
  lang: string = "en"
) => ({
  id:            videoSubtitleId(),
  filename:      casual.text,
  created_at:    casual.moment.format(),
  s3_object_key: makeSubtitleObjectKey(videoKey, lang),
  bucket_name:   casual.text,
  language:      lang,
  language_name: "English"
})

export const makeVideoSource = (
  videoKey: string = casual.uuid,
  encoding: string = ENCODING_HLS
) => ({
  src:   `https://fake.cloudfront.fake/${makeObjectKey(videoKey, encoding)}`,
  type:  "application/x-mpegURL",
  label: "HLS"
})

export const makeVideo = (
  videoKey: string = casual.uuid,
  collectionKey: string = casual.uuid
): Video => ({
  key:                   videoKey,
  created_at:            casual.moment.format(),
  title:                 casual.text,
  description:           casual.text,
  // Matches the model default: a description is plain text until an author
  // upgrades it (see ui.constants.DescriptionFormat).
  description_format:    DESCRIPTION_FORMAT_TEXT,
  collection_key:        collectionKey,
  collection_title:      casual.text,
  collection_for_shorts: false,
  collection_view_lists: [],
  multiangle:            Boolean(casual.coin_flip),
  videofile_set:         [
    makeVideoFile(videoKey, ENCODING_HLS),
    makeVideoFile(videoKey, ENCODING_ORIGINAL)
  ],
  videothumbnail_set: [makeVideoThumbnail(videoKey)],
  videosubtitle_set:  [makeVideoSubtitle(videoKey)],
  status:             VIDEO_STATUS_COMPLETE,
  is_private:         false,
  is_public:          false,
  is_logged_in_only:  false,
  view_lists:         [],
  sources:            [makeVideoSource(videoKey, ENCODING_HLS)],
  youtube_id:         null,
  // null, matching the model default: cta_link is URLField(null=True, blank=True)
  // (ui/models.py:372) and is unset on a video with no call-to-action link.
  cta_link:           null,
  cloudfront_url:     ""
})

export const makeVideos = (
  n: number,
  collectionKey: string = casual.uuid
): Array<Video> => _.times(n, () => makeVideo(casual.uuid, collectionKey))
