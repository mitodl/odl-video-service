import React from "react"
import { asInput } from "../../testUtils/asStub"
import sinon from "sinon"
import { assert } from "chai"
import { screen, fireEvent, waitFor } from "@testing-library/react"
import configureTestStore from "redux-asserts"
import _ from "lodash"

import EditVideoFormDialog from "./EditVideoFormDialog"

import rootReducer from "../../reducers"
import { actions } from "../../actions"
import * as videoUiActions from "../../actions/videoUi"
import * as toastActions from "../../actions/toast"
import { setSelectedVideoKey } from "../../actions/collectionUi"
import { INITIAL_UI_STATE } from "../../reducers/videoUi"
import * as api from "../../lib/api"
import * as thumbnailLib from "../../lib/thumbnail"
import { makeVideo } from "../../factories/video"
import { makeCollection } from "../../factories/collection"
import renderWithProviders from "../../testUtils/renderWithProviders"
import waitForRichTextEditor from "../../testUtils/waitForRichTextEditor"
import {
  PERM_CHOICE_LISTS,
  PERM_CHOICE_LOGGED_IN,
  PERM_CHOICE_NONE,
  PERM_CHOICE_OVERRIDE
} from "../../lib/dialog"

const {
  CLEAR_VIDEO_FORM,
  INIT_EDIT_VIDEO_FORM,
  SET_EDIT_VIDEO_TITLE,
  SET_EDIT_VIDEO_DESC,
  SET_EDIT_VIDEO_DESC_FORMAT,
  SET_VIEW_CHOICE,
  SET_VIEW_LISTS,
  SET_PERM_OVERRIDE_CHOICE,
  SET_VIDEO_FORM_ERRORS
} = videoUiActions.constants

const {
  initEditVideoForm,
  setEditVideoTitle,
  setEditVideoDesc,
  setViewLists,
  setViewChoice,
  setPermOverrideChoice
} = videoUiActions.actionCreators

describe("EditVideoFormDialog", () => {
  let sandbox,
    store,
    listenForActions,
    hideDialogStub,
    video,
    originalEnableVideoPermissions

  beforeEach(() => {
    sandbox = sinon.createSandbox()
    store = configureTestStore(rootReducer)
    listenForActions = store.createListenForActions()
    hideDialogStub = sandbox.stub()
    video = makeVideo()
    // Hygiene fix (test-file-only, not a production change): this file
    // mutates the global SETTINGS.FEATURES.ENABLE_VIDEO_PERMISSIONS flag
    // directly in most tests below with no reset, which is a latent
    // cross-test/cross-file leak (flagged in the conversion dossier). Save
    // and restore it so this file can't affect any other spec file's
    // assumed default.
    originalEnableVideoPermissions = SETTINGS.FEATURES.ENABLE_VIDEO_PERMISSIONS
  })

  afterEach(() => {
    sandbox.restore()
    SETTINGS.FEATURES.ENABLE_VIDEO_PERMISSIONS = originalEnableVideoPermissions
  })

  const renderComponent = (props = {}) => {
    return renderWithProviders(
      <EditVideoFormDialog
        open={true}
        hideDialog={hideDialogStub}
        video={video}
        videoUi={INITIAL_UI_STATE}
        {...props}
      />,
      { store }
    )
  }

  it("initializes the form when given a video that doesn't match the current form key", async () => {
    video.description_format = "html"
    store.dispatch(initEditVideoForm({ key: "mismatching-key" }))
    const previousFormState = store.getState().videoUi.editVideoForm
    await listenForActions([INIT_EDIT_VIDEO_FORM], () => {
      renderComponent()
    })

    assert.notEqual(
      previousFormState.key,
      store.getState().videoUi.editVideoForm.key
    )
    assert.equal(asInput(screen.getByLabelText("Title")).value, video.title)
    // The description is a rich-text editor: it holds its document in a
    // contenteditable element, so there is no `value` to read.
    await waitFor(() =>
      assert.include(
        document.querySelector("#video-description .ProseMirror").innerHTML,
        video.description
      )
    )
  })

  it("doesn't re-initialize the form when given a video that matches the current form key", () => {
    store.dispatch(initEditVideoForm({ key: video.key }))
    const previousFormState = store.getState().videoUi.editVideoForm
    renderComponent()
    assert.deepEqual(previousFormState, store.getState().videoUi.editVideoForm)
  })

  // eslint-disable-next-line no-unused-vars
  for (const [selector, prop, actionType, newValue, labelText, interaction] of [
    [
      "#video-title",
      "title",
      SET_EDIT_VIDEO_TITLE,
      "new title",
      "Title",
      "change"
    ],
    ["#view-moira-input", "viewLists", SET_VIEW_LISTS, "a,b,c", null, "change"],
    [
      "#video-view-perms-override-view-collection-override",
      "overrideChoice",
      SET_PERM_OVERRIDE_CHOICE,
      PERM_CHOICE_OVERRIDE,
      "Override collection permissions for this video",
      "click"
    ],
    [
      "#video-view-perms-view-only-me",
      "viewChoice",
      SET_VIEW_CHOICE,
      PERM_CHOICE_NONE,
      "Only you and other admins",
      "click"
    ],
    [
      "#video-view-perms-view-logged-in-only",
      "viewChoice",
      SET_VIEW_CHOICE,
      PERM_CHOICE_LOGGED_IN,
      "MIT Touchstone",
      "click"
    ]
  ]) {
    it(`sets ${prop}`, async () => {
      SETTINGS.FEATURES.ENABLE_VIDEO_PERMISSIONS = true
      renderComponent()
      // "view-only-me"/"view-logged-in-only" radios are rendered HTML
      // `disabled` on a fresh mount (defaultPerms is true until an override
      // choice is made -- see EditVideoFormDialog.js's renderPermissions).
      // `fireEvent.click` dispatches a MouseEvent via `dispatchEvent`, which
      // bypasses the browser's disabled-control activation gate -- unlike a
      // real user click (`element.click()`), which does NOT fire on a
      // disabled control. So these two rows must first drive the always-
      // enabled override radio to PERM_CHOICE_OVERRIDE (a real user
      // interaction), which is what actually removes the `disabled`
      // attribute, before touching the target radio -- matching what a real
      // user can do, and proven reachable below via an explicit
      // not-disabled assertion.
      if (
        selector === "#video-view-perms-view-only-me" ||
        selector === "#video-view-perms-view-logged-in-only"
      ) {
        fireEvent.click(
          screen.getByLabelText(
            "Override collection permissions for this video"
          )
        )
      }
      const target = labelText ?
        screen.getByLabelText(labelText) :
        document.querySelector(selector)
      if (interaction === "click") {
        assert.isFalse(
          target.disabled,
          `${selector} must not be disabled before a user can click it`
        )
      }
      const state = await listenForActions([actionType], () => {
        if (interaction === "click") {
          fireEvent.click(target)
        } else {
          fireEvent.change(target, { target: { value: newValue } })
        }
      })
      assert.equal(state.videoUi.editVideoForm[prop], newValue)
    })
  }

  /*
   * Description is not in the table above: it is a rich-text editor, not a
   * form field. It keeps its document in a contenteditable element and reports
   * serialized HTML through onChange, so there is no value for
   * fireEvent.change to set. Driving it the way an author does - through a
   * toolbar control - is what exercises the wiring.
   */
  describe("description", () => {
    const editor = () =>
      document.querySelector("#video-description .ProseMirror")

    // The rich-text editor only appears for a description that is already
    // rich text; a plain-text one gets a textarea until an author upgrades it.
    // The editor engine is a split chunk, so it arrives after mount.
    const renderWithEditor = async (props = {}) => {
      video.description_format = "html"
      const result = renderComponent(props)
      await waitForRichTextEditor("video-description")
      return result
    }

    it("stores what the editor reports, as HTML", async () => {
      await renderWithEditor()
      const state = await listenForActions([SET_EDIT_VIDEO_DESC], () => {
        fireEvent.click(screen.getByRole("button", { name: "Bulleted list" }))
      })
      assert.include(state.videoUi.editVideoForm.description, "<ul>")
    })

    it("upgrades through the server and swaps in the editor", async () => {
      /*
       * The conversion is the server's: it is the only place that knows how to
       * escape plain text and how to clean markup someone once pasted into the
       * old field. So this asserts the request and that the response is what
       * puts the rich-text editor on screen - not any client-side conversion.
       */
      video.description = "line one\nline two"
      video.description_format = "text"
      renderComponent()
      const upgraded = {
        ...video,
        description:        "<p>line one<br>line two</p>",
        description_format: "html"
      }
      const patchStub = sandbox
        .stub(api, "updateVideo")
        .returns(Promise.resolve(upgraded))

      fireEvent.click(document.querySelector(".description-upgrade__button"))

      await waitFor(() => sinon.assert.called(patchStub))
      sinon.assert.calledWith(patchStub, video.key, {
        description:        "line one\nline two",
        description_format: "html"
      })
      await waitForRichTextEditor("video-description")
      assert.include(editor().innerHTML, "line one")
      assert.isNull(document.querySelector("textarea"))
    })

    it("keeps the textarea and explains an upgrade that failed", async () => {
      video.description_format = "text"
      renderComponent()
      sandbox
        .stub(api, "updateVideo")
        .returns(Promise.reject(new Error("nope")))

      fireEvent.click(document.querySelector(".description-upgrade__button"))

      await waitFor(() =>
        assert.isNotNull(document.querySelector(".description-upgrade__error"))
      )
      assert.isNotNull(document.querySelector("textarea"))
    })

    it("shows the stored description as markup", async () => {
      video.description = "<p>stored <em>text</em></p>"
      await renderWithEditor()
      await waitFor(() => assert.include(editor().innerHTML, "<em>text</em>"))
    })
  })

  // eslint-disable-next-line no-unused-vars
  for (const selector of [
    "#view-moira-input",
    "#video-view-perms-override-view-collection-override",
    "#video-view-perms-view-public",
    "#video-view-perms-view-only-me",
    "#video-view-perms-view-logged-in-only"
  ]) {
    it(`permissions field ${selector} not present if feature is disabled`, () => {
      SETTINGS.FEATURES.ENABLE_VIDEO_PERMISSIONS = false
      // Note: "#video-view-perms-view-public" is absent from every render
      // in this file regardless of the feature flag, because
      // renderComponent() never passes a `collection` prop with
      // `is_public: true` (collectionIsPublic is always falsy here) -- this
      // assertion still validly proves absence, it just isn't proof that
      // the feature flag specifically controls *that* radio's visibility.
      const { container } = renderComponent()
      assert.isNull(container.querySelector(selector))
    })
  }

  it(`updates the video when form is submitted and video permissions are disabled`, async () => {
    SETTINGS.FEATURES.ENABLE_VIDEO_PERMISSIONS = false
    const updateVideoStub = sandbox
      .stub(api, "updateVideo")
      .returns(Promise.resolve(video))
    await listenForActions([INIT_EDIT_VIDEO_FORM], () => {
      renderComponent()
    })
    // set title and description, check the values that updateVideoStub is called with
    // No description_format: it is server-owned, and re-asserting the form's
    // copy on an ordinary save downgrades a row another tab just converted.
    const newValues = {
      title:       "New Title",
      description: "New Description"
    }
    store.dispatch(setEditVideoTitle(newValues.title))
    store.dispatch(setEditVideoDesc(newValues.description))
    // React 18 batches these two synchronous dispatches into one deferred
    // re-render rather than flushing immediately, so without this wait the
    // click below fires before the connected props update and updateVideo
    // observes the pre-dispatch (original) title/description instead of the
    // new ones just set.
    await waitFor(() =>
      assert.equal(
        asInput(screen.getByLabelText("Title")).value,
        newValues.title
      )
    )
    // Real click on the "Save Changes" button, replacing the old
    // `.find("Dialog").prop("onAccept")()` call. Spiked empirically (see
    // task-5-report.md, Spike A): EditVideoFormDialog renders its Dialog
    // with validateOnClick={true}, so Dialog.js omits the
    // "mdc-dialog__footer__button--accept" class from the button; MDCDialog's
    // foundation only emits "MDCDialog:accept" (and thus only re-invokes
    // onAccept a second time) for a click that lands on an element carrying
    // that exact class (see @material/dialog's ACCEPT_BTN/ACCEPT_SELECTOR
    // constants), so a real click here fires onAccept exactly once, through
    // the Button's plain onClick alone -- confirmed by counting
    // api.updateVideo's call count after a single click.
    //
    // The former `sandbox.stub(wrapper.find("EditVideoFormDialog").instance(),
    // "addToastMessage")` is dropped (see the file's own "adds toast message
    // on submit" test below, which already proves this pattern): instead of
    // stubbing out the trailing addToastMessage/onClose chain, this awaits
    // it in full so nothing keeps dispatching after RTL's automatic
    // unmount.
    await listenForActions(
      [
        actions.videos.patch.requestType,
        actions.videos.patch.successType,
        INIT_EDIT_VIDEO_FORM,
        toastActions.constants.ADD_MESSAGE,
        // No further INIT_EDIT_VIDEO_FORM after the clear. There used to be
        // one: closing re-rendered the still-mounted dialog and the form was
        // re-seeded from `props.video`. See "does not re-seed the form from
        // stale props while closing" below for why that was wrong.
        CLEAR_VIDEO_FORM
      ],
      () => {
        fireEvent.click(screen.getByRole("button", { name: "Save Changes" }))
      }
    )

    sinon.assert.calledWith(updateVideoStub, video.key, newValues)
  })

  it(`updates the video when form is submitted and video permissions are enabled`, async () => {
    SETTINGS.FEATURES.ENABLE_VIDEO_PERMISSIONS = true
    const updateVideoStub = sandbox
      .stub(api, "updateVideo")
      .returns(Promise.resolve(video))
    await listenForActions([INIT_EDIT_VIDEO_FORM], () => {
      renderComponent()
    })
    // set permission override & view choices, check the values that updateVideoStub is called with
    const newValues = {
      title:             "New Title",
      description:       "New Description",
      is_public:         false,
      is_private:        false,
      is_logged_in_only: false,
      view_lists:        ["my-moira-list1", "my-moira-list2"]
    }
    store.dispatch(setEditVideoTitle(newValues.title))
    store.dispatch(setEditVideoDesc(newValues.description))
    store.dispatch(setPermOverrideChoice(PERM_CHOICE_OVERRIDE))
    store.dispatch(setViewChoice(PERM_CHOICE_LISTS))
    store.dispatch(setViewLists(_.map(newValues.view_lists).join(",")))

    // Same batched-update wait as the previous test: five dispatches here,
    // one deferred re-render in React 18.
    await waitFor(() =>
      assert.equal(
        asInput(screen.getByLabelText("Title")).value,
        newValues.title
      )
    )

    // See the previous test for the click/onAccept and full-chain-await
    // rationale (both apply identically here).
    await listenForActions(
      [
        actions.videos.patch.requestType,
        actions.videos.patch.successType,
        INIT_EDIT_VIDEO_FORM,
        toastActions.constants.ADD_MESSAGE,
        // No further INIT_EDIT_VIDEO_FORM after the clear. There used to be
        // one: closing re-rendered the still-mounted dialog and the form was
        // re-seeded from `props.video`. See "does not re-seed the form from
        // stale props while closing" below for why that was wrong.
        CLEAR_VIDEO_FORM
      ],
      () => {
        fireEvent.click(screen.getByRole("button", { name: "Save Changes" }))
      }
    )

    sinon.assert.calledWith(updateVideoStub, video.key, newValues)
  })

  it(`adds toast message on submit`, async () => {
    sandbox.stub(api, "updateVideo").returns(Promise.resolve(video))
    await listenForActions([INIT_EDIT_VIDEO_FORM], () => {
      renderComponent()
    })
    await listenForActions(
      [
        actions.videos.patch.requestType,
        actions.videos.patch.successType,
        INIT_EDIT_VIDEO_FORM,
        toastActions.constants.ADD_MESSAGE,
        // No further INIT_EDIT_VIDEO_FORM after the clear. There used to be
        // one: closing re-rendered the still-mounted dialog and the form was
        // re-seeded from `props.video`. See "does not re-seed the form from
        // stale props while closing" below for why that was wrong.
        CLEAR_VIDEO_FORM
      ],
      () => {
        fireEvent.click(screen.getByRole("button", { name: "Save Changes" }))
      }
    )
    assert.deepEqual(store.getState().toast.messages, [
      {
        key:     "video-saved",
        content: "Changes saved",
        icon:    "check"
      }
    ])
  })

  it("stores form submission errors in state", async () => {
    renderComponent()
    const expectedErrorMessage = "Failed to parse URL from /api/v0/"
    const expectedActionTypes = [
      actions.videos.patch.requestType,
      "RECEIVE_PATCH_VIDEOS_FAILURE",
      SET_VIDEO_FORM_ERRORS
    ]
    // Note: this assertion's error text ("Failed to parse URL from
    // /api/v0/") is a jsdom/node `fetch` implementation detail (no
    // api.updateVideo stub here, so the real fetch runs against a relative
    // URL and rejects), not application logic -- pre-existing fragility
    // carried over unchanged from the Enzyme version, flagged in case it
    // needs updating if the fetch polyfill ever changes.
    await listenForActions(expectedActionTypes, () => {
      fireEvent.click(screen.getByRole("button", { name: "Save Changes" }))
    })
    const actualError = store.getState().videoUi.errors
    assert.include(actualError.message, expectedErrorMessage)
  })

  it("can get a video from the collection state when no video is provided to the component directly", async () => {
    const collection = makeCollection()
    const collectionVideo = collection.videos[0]
    store.dispatch(setSelectedVideoKey(collectionVideo.key))

    // `video`/`shouldUpdateCollection` are connect()-injected props on the
    // unconnected class, which isn't named-exported and can't be
    // introspected directly under RTL. Both facts are re-expressed as
    // observable behavior instead (see task-5-report.md / conversion
    // dossier): which video mapStateToProps picked is proven by the
    // rendered Title input; shouldUpdateCollection's only effect is
    // submitForm's `dispatch(actions.collections.get(video.collection_key))`,
    // observed here by stubbing that action creator directly (so no real
    // network call is made and no extra request/success actions need to be
    // awaited).
    await listenForActions([INIT_EDIT_VIDEO_FORM], () => {
      renderComponent({ video: null, collection })
    })
    assert.equal(
      asInput(screen.getByLabelText("Title")).value,
      collectionVideo.title
    )

    sandbox.stub(api, "updateVideo").returns(Promise.resolve(collectionVideo))
    const collectionsGetStub = sandbox
      .stub(actions.collections, "get")
      .returns({ type: "NOOP" })

    await listenForActions(
      [
        actions.videos.patch.requestType,
        actions.videos.patch.successType,
        INIT_EDIT_VIDEO_FORM,
        "NOOP",
        toastActions.constants.ADD_MESSAGE,
        // No further INIT_EDIT_VIDEO_FORM after the clear. There used to be
        // one: closing re-rendered the still-mounted dialog and the form was
        // re-seeded from `props.video`. See "does not re-seed the form from
        // stale props while closing" below for why that was wrong.
        CLEAR_VIDEO_FORM
      ],
      () => {
        fireEvent.click(screen.getByRole("button", { name: "Save Changes" }))
      }
    )
    sinon.assert.calledWith(collectionsGetStub, collectionVideo.collection_key)
  })

  it("prefers a video provided via props over a video in a collection", async () => {
    const collection = makeCollection()

    await listenForActions([INIT_EDIT_VIDEO_FORM], () => {
      renderComponent({ video, collection })
    })
    assert.equal(asInput(screen.getByLabelText("Title")).value, video.title)

    // shouldUpdateCollection === false here (an explicit `video` prop wins
    // over `collection` in mapStateToProps) -- proven by observing that
    // submitting never calls actions.collections.get.
    sandbox.stub(api, "updateVideo").returns(Promise.resolve(video))
    const collectionsGetStub = sandbox
      .stub(actions.collections, "get")
      .returns({ type: "NOOP" })

    await listenForActions(
      [
        actions.videos.patch.requestType,
        actions.videos.patch.successType,
        INIT_EDIT_VIDEO_FORM,
        toastActions.constants.ADD_MESSAGE,
        // No further INIT_EDIT_VIDEO_FORM after the clear. There used to be
        // one: closing re-rendered the still-mounted dialog and the form was
        // re-seeded from `props.video`. See "does not re-seed the form from
        // stale props while closing" below for why that was wrong.
        CLEAR_VIDEO_FORM
      ],
      () => {
        fireEvent.click(screen.getByRole("button", { name: "Save Changes" }))
      }
    )
    sinon.assert.notCalled(collectionsGetStub)
  })

  it("does not re-seed the form from stale props while closing", async () => {
    /*
     * A regression test for the close path. Clearing the form re-renders this
     * still-mounted dialog, and checkActiveVideo used to answer that render by
     * writing `props.video` straight back in. On the collection page that prop
     * is the collection's copy of the video, which right after a save has not
     * been refetched yet - so the form ended up holding the pre-save values,
     * and held on to them, since checkActiveVideo only re-initializes when the
     * video *key* changes. Reopening the dialog then showed the old values.
     */
    const collection = makeCollection()
    const collectionVideo = collection.videos[0]
    store.dispatch(setSelectedVideoKey(collectionVideo.key))
    renderComponent({ video: null, collection: collection })
    assert.equal(
      store.getState().videoUi.editVideoForm.key,
      collectionVideo.key,
      "form was not seeded, so this test cannot observe the close"
    )

    fireEvent.click(screen.getByRole("button", { name: "Cancel" }))

    await waitFor(() => sinon.assert.called(hideDialogStub))
    assert.isNull(
      store.getState().videoUi.editVideoForm.key,
      "the form was re-seeded while closing"
    )
  })

  it("does not send description_format on an ordinary save", async () => {
    /*
     * The format is server-owned: only the explicit upgrade changes it, and the
     * API accepts an html -> text downgrade without complaint. So a Save from a
     * page whose copy of the format has gone stale - a second tab, another
     * admin, Django admin - would revert a conversion and leave markup stored
     * as plain text, which renders escaped: viewers see raw `<p>` tags.
     */
    SETTINGS.FEATURES.ENABLE_VIDEO_PERMISSIONS = false
    video.description_format = "html"
    const updateVideoStub = sandbox
      .stub(api, "updateVideo")
      .returns(Promise.resolve(video))
    await listenForActions([INIT_EDIT_VIDEO_FORM], () => {
      renderComponent()
    })
    assert.equal(
      store.getState().videoUi.editVideoForm.description_format,
      "html",
      "the form does not hold a format, so this test cannot observe it being sent"
    )

    await listenForActions(
      [
        actions.videos.patch.requestType,
        actions.videos.patch.successType,
        INIT_EDIT_VIDEO_FORM,
        toastActions.constants.ADD_MESSAGE,
        CLEAR_VIDEO_FORM
      ],
      () => {
        fireEvent.click(screen.getByRole("button", { name: "Save Changes" }))
      }
    )

    sinon.assert.calledOnce(updateVideoStub)
    assert.notProperty(updateVideoStub.firstCall.args[1], "description_format")
  })

  describe("Use formatting", () => {
    const clickUseFormatting = () =>
      fireEvent.click(screen.getByRole("button", { name: "Use formatting" }))

    // The upgrade PATCHes the description on its own, so the response it gets
    // back still carries every *other* field as it was stored.
    const upgradedVideo = () => ({
      ...video,
      description:        "<p>converted</p>",
      description_format: "html"
    })

    it("locks the description and prevents a competing save during conversion", async () => {
      let resolvePatch
      const patchStub = sandbox.stub(api, "updateVideo").returns(
        new Promise(resolve => {
          resolvePatch = resolve
        })
      )
      renderComponent()
      clickUseFormatting()
      await waitFor(() => sinon.assert.calledOnce(patchStub))
      assert.isTrue(document.querySelector("textarea").disabled)
      fireEvent.click(screen.getByRole("button", { name: "Save Changes" }))
      sinon.assert.calledOnce(patchStub)
      sinon.assert.notCalled(hideDialogStub)

      resolvePatch(upgradedVideo())
      await waitFor(() =>
        assert.equal(
          store.getState().videoUi.editVideoForm.description_format,
          "html"
        )
      )
    })

    it("keeps an unsaved title that the response would have reverted", async () => {
      /*
       * The PATCH sends the description alone, so the server answers with the
       * stored title. Re-seeding the whole form from that response threw away
       * anything else the author had typed but not yet saved.
       */
      sandbox.stub(api, "updateVideo").returns(Promise.resolve(upgradedVideo()))
      await listenForActions([INIT_EDIT_VIDEO_FORM], () => {
        renderComponent()
      })
      store.dispatch(setEditVideoTitle("A title not saved yet"))

      await listenForActions(
        [
          actions.videos.patch.requestType,
          actions.videos.patch.successType,
          // The two the upgrade dispatches instead of re-seeding the whole
          // form. Listed so this waits for them rather than for the request.
          SET_EDIT_VIDEO_DESC,
          SET_EDIT_VIDEO_DESC_FORMAT
        ],
        clickUseFormatting
      )

      const form = store.getState().videoUi.editVideoForm
      assert.equal(form.title, "A title not saved yet")
      assert.equal(form.description, "<p>converted</p>")
      assert.equal(form.description_format, "html")
    })

    it("ignores a response that arrives after the dialog moved to another video", async () => {
      /*
       * Reported in review: open A, click Use formatting, Cancel, open B, and
       * B's form snapped back to A's data. `checkActiveVideo` is guarded by
       * `this.closing`, but reopening clears that flag, so an awaited response
       * has to check the form key it started with as well.
       */
      let resolvePatch, rerender
      sandbox.stub(api, "updateVideo").returns(
        new Promise(resolve => {
          resolvePatch = resolve
        })
      )
      await listenForActions([INIT_EDIT_VIDEO_FORM], () => {
        rerender = renderComponent().rerender
      })
      clickUseFormatting()

      // The dialog moves on to a different video while the PATCH is still in
      // flight. Driven through the `video` prop, which is what re-seeds the
      // form - dispatching a new form directly would just be undone by
      // checkActiveVideo answering the re-render with the old prop.
      const otherVideo = makeVideo()
      await listenForActions([INIT_EDIT_VIDEO_FORM], () => {
        rerender(
          <EditVideoFormDialog
            open={true}
            hideDialog={hideDialogStub}
            video={otherVideo}
            videoUi={INITIAL_UI_STATE}
          />
        )
      })
      assert.equal(
        store.getState().videoUi.editVideoForm.key,
        otherVideo.key,
        "the dialog did not move to the other video, so there is no race to observe"
      )

      resolvePatch(upgradedVideo())
      // The button clears either way, so this waits for the response to have
      // been handled rather than for a timeout.
      await waitFor(() =>
        assert.isNotNull(
          screen.queryByRole("button", { name: "Use formatting" }),
          "the upgrade response was never handled"
        )
      )

      const form = store.getState().videoUi.editVideoForm
      assert.equal(form.key, otherVideo.key)
      assert.equal(form.title, otherVideo.title)
      assert.equal(form.description, otherVideo.description)
      assert.notEqual(form.description, "<p>converted</p>")
    })

    it("refreshes the collection even when the response is stale", async () => {
      /*
       * The conversion has already happened server-side, so the cached
       * collection is wrong regardless of which form is on screen. On a
       * collection page `props.video` comes from that cache and checkActiveVideo
       * re-seeds the form from it, so skipping the refetch would reopen the
       * dialog on the pre-upgrade description with its format back to plain
       * text - and the next Save would write that stale format over the
       * conversion. The refetch is cache coherence, not a form write, so it has
       * to happen before the staleness check.
       */
      const collection = makeCollection()
      const collectionVideo = collection.videos[0]
      collectionVideo.description_format = "text"
      store.dispatch(setSelectedVideoKey(collectionVideo.key))

      let resolvePatch
      sandbox.stub(api, "updateVideo").returns(
        new Promise(resolve => {
          resolvePatch = resolve
        })
      )
      const collectionsGetStub = sandbox
        .stub(actions.collections, "get")
        .returns({ type: "NOOP" })

      renderComponent({ video: null, collection: collection })
      assert.equal(
        store.getState().videoUi.editVideoForm.key,
        collectionVideo.key,
        "the form was not seeded, so this test cannot observe the upgrade"
      )
      clickUseFormatting()

      // Close the dialog while the conversion is still in flight.
      fireEvent.click(screen.getByRole("button", { name: "Cancel" }))
      await waitFor(() => sinon.assert.called(hideDialogStub))

      resolvePatch({
        ...collectionVideo,
        description:        "<p>converted</p>",
        description_format: "html"
      })

      await waitFor(() => sinon.assert.called(collectionsGetStub))
      sinon.assert.calledWith(
        collectionsGetStub,
        collectionVideo.collection_key
      )
    })
  })

  describe("thumbnail", () => {
    const pickThumbnail = (file: File) =>
      fireEvent.change(
        document.querySelector("section.thumbnail-group input[type=file]"),
        { target: { files: [file] } }
      )

    const loadExistingThumbnail = (width: number, height: number) => {
      const img = document.querySelector("section.thumbnail-group img")
      Object.defineProperty(img, "naturalWidth", { value: width })
      Object.defineProperty(img, "naturalHeight", { value: height })
      fireEvent.load(img)
    }

    it("tells the user the thumbnail requirements", () => {
      renderComponent()
      const section = document.querySelector("section.thumbnail-group")
      assert.include(section.textContent, "16:9")
      assert.include(section.textContent, "640x360")
    })

    describe("for a shorts collection", () => {
      beforeEach(() => {
        video.collection_for_shorts = true
      })

      it("does not ask for 16:9", () => {
        renderComponent()
        const section = document.querySelector("section.thumbnail-group")
        assert.notInclude(section.textContent, "16:9")
        assert.include(section.textContent, "JPEG or PNG, max")
      })

      it("accepts a picked portrait image", async () => {
        sandbox
          .stub(thumbnailLib, "getImageDimensions")
          .returns(Promise.resolve({ width: 1080, height: 1920 }))
        renderComponent()

        pickThumbnail(new File(["x"], "tall.jpg", { type: "image/jpeg" }))

        await waitFor(() =>
          assert.isNotNull(
            document.querySelector("section.thumbnail-group img[src^='blob:']")
          )
        )
        assert.notInclude(
          document.querySelector("section.thumbnail-group").textContent,
          "Thumbnails must be 16:9"
        )
      })

      it("shows no black-bars note for a portrait existing thumbnail", async () => {
        renderComponent()
        loadExistingThumbnail(1080, 1920)
        await new Promise(resolve => setTimeout(resolve, 0))
        assert.notInclude(
          document.querySelector("section.thumbnail-group").textContent,
          "black bars"
        )
      })
    })

    it("rejects a picked image that is not 16:9 before it is uploaded", async () => {
      sandbox
        .stub(thumbnailLib, "getImageDimensions")
        .returns(Promise.resolve({ width: 1280, height: 615 }))
      const uploadStub = sandbox.stub(api, "uploadThumbnail")
      renderComponent()

      pickThumbnail(new File(["x"], "wide.jpg", { type: "image/jpeg" }))

      await waitFor(() =>
        assert.include(
          document.querySelector("section.thumbnail-group").textContent,
          "This image is 1280x615."
        )
      )
      assert.isNull(
        document.querySelector("section.thumbnail-group img[src^='blob:']")
      )
      sinon.assert.notCalled(uploadStub)
    })

    it("accepts a picked 16:9 image and shows its preview", async () => {
      sandbox
        .stub(thumbnailLib, "getImageDimensions")
        .returns(Promise.resolve({ width: 1920, height: 1080 }))
      renderComponent()

      pickThumbnail(new File(["x"], "wide.jpg", { type: "image/jpeg" }))

      await waitFor(() =>
        assert.isNotNull(
          document.querySelector("section.thumbnail-group img[src^='blob:']")
        )
      )
    })

    it("keeps the last picked image when an earlier pick finishes checking later", async () => {
      let resolveFirst, resolveSecond
      sandbox
        .stub(thumbnailLib, "getImageDimensions")
        .onFirstCall()
        .returns(new Promise(resolve => (resolveFirst = resolve)))
        .onSecondCall()
        .returns(new Promise(resolve => (resolveSecond = resolve)))
      sandbox
        .stub(URL, "createObjectURL")
        .callsFake(file => `blob:${file.name}`)
      renderComponent()

      pickThumbnail(new File(["a"], "first.jpg", { type: "image/jpeg" }))
      pickThumbnail(new File(["b"], "second.jpg", { type: "image/jpeg" }))
      resolveSecond({ width: 1920, height: 1080 })
      await waitFor(() =>
        assert.isNotNull(
          document.querySelector(
            "section.thumbnail-group img[src='blob:second.jpg']"
          )
        )
      )
      resolveFirst({ width: 1920, height: 1080 })
      await new Promise(resolve => setTimeout(resolve, 0))

      assert.isNotNull(
        document.querySelector(
          "section.thumbnail-group img[src='blob:second.jpg']"
        )
      )
      assert.isNull(
        document.querySelector(
          "section.thumbnail-group img[src='blob:first.jpg']"
        )
      )
    })

    it("waits for a pending dimension check before saving", async () => {
      let resolveCheck
      sandbox
        .stub(thumbnailLib, "getImageDimensions")
        .returns(new Promise(resolve => (resolveCheck = resolve)))
      const uploadStub = sandbox
        .stub(api, "uploadThumbnail")
        .returns(Promise.resolve({}))
      sandbox.stub(api, "updateVideo").returns(Promise.resolve(video))
      await listenForActions([INIT_EDIT_VIDEO_FORM], () => {
        renderComponent()
      })
      const picked = new File(["x"], "picked.jpg", { type: "image/jpeg" })

      pickThumbnail(picked)
      fireEvent.click(screen.getByRole("button", { name: "Save Changes" }))
      await new Promise(resolve => setTimeout(resolve, 0))
      sinon.assert.notCalled(uploadStub)

      resolveCheck({ width: 1920, height: 1080 })
      await waitFor(() => sinon.assert.calledOnce(uploadStub))
      assert.equal(
        uploadStub.firstCall.args[1].get("thumbnail").name,
        "picked.jpg"
      )
    })

    it("does not re-upload a thumbnail whose upload failed on the next save", async () => {
      sandbox
        .stub(thumbnailLib, "getImageDimensions")
        .returns(Promise.resolve({ width: 1920, height: 1080 }))
      const uploadStub = sandbox
        .stub(api, "uploadThumbnail")
        .rejects(new Error("Thumbnail upload failed (500)"))
      sandbox.stub(api, "updateVideo").returns(Promise.resolve(video))
      await listenForActions([INIT_EDIT_VIDEO_FORM], () => {
        renderComponent()
      })
      pickThumbnail(new File(["x"], "picked.jpg", { type: "image/jpeg" }))
      await waitFor(() =>
        assert.isNotNull(
          document.querySelector("section.thumbnail-group img[src^='blob:']")
        )
      )

      fireEvent.click(screen.getByRole("button", { name: "Save Changes" }))
      await waitFor(() =>
        assert.include(
          document.querySelector("section.thumbnail-group").textContent,
          "Thumbnail upload failed (500)"
        )
      )
      fireEvent.click(screen.getByRole("button", { name: "Save Changes" }))
      await new Promise(resolve => setTimeout(resolve, 0))

      sinon.assert.calledOnce(uploadStub)
    })

    it("explains that a non-16:9 existing thumbnail gets black bars in edX", async () => {
      renderComponent()
      loadExistingThumbnail(1280, 960)
      await waitFor(() => {
        const text = document.querySelector(
          "section.thumbnail-group"
        ).textContent
        assert.include(text, "1280x960")
        assert.include(text, "black bars")
      })
    })

    it("shows no note for a captured frame, which edX never gets", async () => {
      video.videothumbnail_set[0].uploaded_by_user = false
      renderComponent()
      loadExistingThumbnail(1280, 960)
      await new Promise(resolve => setTimeout(resolve, 0))
      assert.notInclude(
        document.querySelector("section.thumbnail-group").textContent,
        "black bars"
      )
    })

    it("shows no note for a 16:9 existing thumbnail", async () => {
      renderComponent()
      loadExistingThumbnail(1280, 720)
      await new Promise(resolve => setTimeout(resolve, 0))
      assert.notInclude(
        document.querySelector("section.thumbnail-group").textContent,
        "black bars"
      )
    })

    it("says a small 16:9 thumbnail is too small, not that it gets bars", async () => {
      renderComponent()
      loadExistingThumbnail(426, 240)
      await waitFor(() => {
        const text = document.querySelector(
          "section.thumbnail-group"
        ).textContent
        assert.include(text, "426x240")
        assert.include(text, "smaller than 640x360")
        assert.notInclude(text, "black bars")
      })
    })

    it("keeps the note when the same video's dialog is closed and reopened", async () => {
      const { rerender } = renderComponent()
      loadExistingThumbnail(640, 480)
      const noteShown = () =>
        document
          .querySelector("section.thumbnail-group")
          .textContent.includes("black bars")
      await waitFor(() => assert.isTrue(noteShown()))

      fireEvent.click(screen.getByRole("button", { name: "Cancel" }))
      // The Dialog stays mounted while hidden, so the <img> never fires load again on reopen
      for (const open of [false, true]) {
        rerender(
          <EditVideoFormDialog
            open={open}
            hideDialog={hideDialogStub}
            video={video}
            videoUi={INITIAL_UI_STATE}
          />
        )
      }
      await new Promise(resolve => setTimeout(resolve, 0))

      assert.isTrue(noteShown())
    })

    it("doesn't carry the note over to another video", async () => {
      const { rerender } = renderComponent()
      loadExistingThumbnail(640, 480)
      await waitFor(() =>
        assert.include(
          document.querySelector("section.thumbnail-group").textContent,
          "black bars"
        )
      )
      const otherVideo = makeVideo()
      otherVideo.videothumbnail_set = []
      rerender(
        <EditVideoFormDialog
          open={true}
          hideDialog={hideDialogStub}
          video={otherVideo}
          videoUi={INITIAL_UI_STATE}
        />
      )
      await new Promise(resolve => setTimeout(resolve, 0))
      assert.notInclude(
        document.querySelector("section.thumbnail-group").textContent,
        "black bars"
      )
    })

    it("stops the save and keeps the error when a pending check rejects the image", async () => {
      let resolveCheck
      sandbox
        .stub(thumbnailLib, "getImageDimensions")
        .returns(new Promise(resolve => (resolveCheck = resolve)))
      const uploadStub = sandbox.stub(api, "uploadThumbnail")
      const updateStub = sandbox
        .stub(api, "updateVideo")
        .returns(Promise.resolve(video))
      await listenForActions([INIT_EDIT_VIDEO_FORM], () => {
        renderComponent()
      })

      pickThumbnail(new File(["x"], "square.jpg", { type: "image/jpeg" }))
      fireEvent.click(screen.getByRole("button", { name: "Save Changes" }))
      resolveCheck({ width: 1600, height: 1200 })

      await waitFor(() =>
        assert.include(
          document.querySelector("section.thumbnail-group").textContent,
          "This image is 1600x1200."
        )
      )
      await new Promise(resolve => setTimeout(resolve, 0))
      sinon.assert.notCalled(uploadStub)
      sinon.assert.notCalled(updateStub)
      sinon.assert.notCalled(hideDialogStub)
    })

    it("shows the existing thumbnail when it is served over http", () => {
      video.videothumbnail_set[0].cloudfront_url =
        "http://ovs-minio.odl.local:9000/ovs-thumbnail/thumb.jpg"
      renderComponent()
      assert.equal(
        document
          .querySelector("section.thumbnail-group img")
          .getAttribute("src"),
        "http://ovs-minio.odl.local:9000/ovs-thumbnail/thumb.jpg"
      )
    })
  })
})
