import { assert } from "chai"
import sinon from "sinon"
import type { SinonStub } from "sinon"
import _ from "lodash"
import { PATCH, POST } from "redux-hammock/constants"
import * as fetchFuncs from "redux-hammock/django_csrf_fetch"

import { makeCollection } from "../factories/collection"
import { makeVideo, makeVideoSubtitle } from "../factories/video"
import {
  createCollection,
  getCollections,
  getCollection,
  getVideo,
  updateVideo,
  uploadVideo,
  createSubtitle,
  deleteSubtitle,
  deleteVideo,
  uploadThumbnail
} from "../lib/api"
import type { HttpError } from "../lib/api"

import type { Sandbox } from "../types/sinonTypes"

describe("api", () => {
  let sandbox: Sandbox, fetchStub: SinonStub

  beforeEach(() => {
    sandbox = sinon.createSandbox()
    fetchStub = sandbox.stub(fetchFuncs, "fetchJSONWithCSRF")
  })

  afterEach(() => {
    sandbox.restore()
  })

  describe("getCollections", () => {
    it("gets collection list", async () => {
      const collections = _.times(2, () => makeCollection())
      fetchStub.returns(Promise.resolve({ results: collections }))

      const result = await getCollections()
      sinon.assert.calledWith(fetchStub, `/api/v0/collections/`)
      assert.deepEqual(result.results, collections)
    })

    it("sends pagination parameters", async () => {
      const paginationParams = { page: 2 }
      await getCollections({ pagination: paginationParams })
      sinon.assert.calledWith(fetchStub, `/api/v0/collections/?page=2`)
    })
  })

  it("creates a new collection", async () => {
    const newCollection = makeCollection()
    fetchStub.returns(Promise.resolve(newCollection))

    const result = await createCollection(newCollection)
    sinon.assert.calledWith(fetchStub, `/api/v0/collections/`, {
      method: "POST",
      body:   JSON.stringify(newCollection)
    })
    assert.deepEqual(result, newCollection)
  })

  it("gets collection detail", async () => {
    const collection = makeCollection()
    fetchStub.returns(Promise.resolve(collection))

    const result = await getCollection(collection.key)
    sinon.assert.calledWith(fetchStub, `/api/v0/collections/${collection.key}/`)
    assert.deepEqual(result, collection)
  })

  it("gets video details", async () => {
    const video = makeVideo()
    fetchStub.returns(Promise.resolve(video))

    const result = await getVideo(video.key)
    sinon.assert.calledWith(fetchStub, `/api/v0/videos/${video.key}/`)
    assert.deepEqual(result, video)
  })

  it("updates video details", async () => {
    const video = makeVideo()
    fetchStub.returns(Promise.resolve(video))

    const payload = {
      title:       "new title",
      description: "new description"
    }
    const result = await updateVideo(video.key, payload)
    sinon.assert.calledWith(fetchStub, `/api/v0/videos/${video.key}/`, {
      method: PATCH,
      body:   JSON.stringify(payload)
    })
    assert.deepEqual(result, video)
  })

  it("can upload videos to a collection", async () => {
    const collectionKey = "test-key",
      mockFiles = [{ name: "file1" }, { name: "file2" }]
    const payload = {
      collection: collectionKey,
      files:      mockFiles
    }
    fetchStub.returns(Promise.resolve({}))

    await uploadVideo(collectionKey, mockFiles)
    sinon.assert.calledWith(fetchStub, `/api/v0/upload_videos/`, {
      method: POST,
      body:   JSON.stringify(payload)
    })
  })

  it("can upload a video subtitle", async () => {
    const fetchFormStub = sandbox.stub(fetchFuncs, "fetchWithCSRF")
    const collectionKey = "test-key"
    const videoKey = "test-key"
    const payload = new FormData()
    // FormData.append accepts only a string or Blob; the array is deliberate,
    // to check that whatever is appended reaches fetchWithCSRF untouched.
    payload.append("file", [{ name: "file1", data: "" }] as unknown as string)
    payload.append("collection", collectionKey)
    payload.append("video", videoKey)
    payload.append("language", "en")
    fetchStub.returns(Promise.resolve({}))

    await createSubtitle(payload)
    sinon.assert.calledWith(fetchFormStub, `/api/v0/upload_subtitles/`, {
      method:  POST,
      body:    payload,
      headers: { Accept: "application/json" }
    })
  })

  it("resolves when a subtitle delete returns 204 with no body", async () => {
    fetchStub.callThrough()
    const subtitle = makeVideoSubtitle()
    const rawFetchStub = sandbox
      .stub(global, "fetch")
      .resolves(new Response(null, { status: 204 }))

    await deleteSubtitle(subtitle.id)
    sinon.assert.calledOnce(rawFetchStub)
    sinon.assert.calledWith(
      rawFetchStub,
      `/api/v0/subtitles/${subtitle.id}/`,
      sinon.match({ method: "DELETE" })
    )
  })

  it("resolves when a video delete returns 204 with no body", async () => {
    // Stubs fetch itself: fetchJSONWithCSRF is what used to reject this response.
    fetchStub.callThrough()
    const video = makeVideo()
    const rawFetchStub = sandbox
      .stub(global, "fetch")
      .resolves(new Response(null, { status: 204 }))

    await deleteVideo(video.key)
    sinon.assert.calledOnce(rawFetchStub)
    sinon.assert.calledWith(
      rawFetchStub,
      `/api/v0/videos/${video.key}/`,
      sinon.match({ method: "DELETE" })
    )
  })

  it("can upload a thumbnail for a video", async () => {
    const fetchFormStub = sandbox.stub(fetchFuncs, "fetchWithCSRF")
    const video = makeVideo()
    const formData = new FormData()
    formData.append(
      "thumbnail",
      new Blob(["fake-image"], { type: "image/jpeg" }),
      "thumb.jpg"
    )
    fetchFormStub.returns(Promise.resolve("{}"))

    await uploadThumbnail(video.key, formData)
    sinon.assert.calledWith(
      fetchFormStub,
      `/api/v0/videos/${video.key}/thumbnail/`,
      {
        method:  "PATCH",
        body:    formData,
        headers: { Accept: "application/json" }
      }
    )
  })

  it("throws with a 413 message when the thumbnail upload is too large", async () => {
    const fetchFormStub = sandbox.stub(fetchFuncs, "fetchWithCSRF")
    const video = makeVideo()
    const formData = new FormData()
    fetchFormStub.returns(Promise.reject(["", 413]))

    let thrown: HttpError
    try {
      await uploadThumbnail(video.key, formData)
    } catch (err) {
      thrown = err
    }
    assert.isDefined(thrown)
    assert.include(thrown.message, "too large")
    assert.equal(thrown.status, 413)
  })

  it("throws with a generic message for non-413 upload errors", async () => {
    const fetchFormStub = sandbox.stub(fetchFuncs, "fetchWithCSRF")
    const video = makeVideo()
    const formData = new FormData()
    fetchFormStub.returns(Promise.reject(["", 500]))

    let thrown: HttpError
    try {
      await uploadThumbnail(video.key, formData)
    } catch (err) {
      thrown = err
    }
    assert.isDefined(thrown)
    assert.include(thrown.message, "500")
  })
})
