"""
Tests for views
"""

import io
import json
import re
from types import SimpleNamespace
from uuid import uuid4

import boto3
import factory
import pytest
from django.contrib.auth.models import AnonymousUser, Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db.models import signals
from django.http import HttpResponseRedirect
from django.shortcuts import resolve_url
from django.test import Client, RequestFactory, override_settings
from moto import mock_aws
from PIL import Image
from rest_framework import status
from rest_framework.reverse import reverse

from techtv2ovs.factories import TechTVVideoFactory
from ui import factories
from ui.constants import StreamSource, VideoStatus, YouTubeStatus
from ui.encodings import EncodingNames
from ui.factories import (
    CollectionFactory,
    KeycloakGroupFactory,
    UserFactory,
    VideoFactory,
    VideoFileFactory,
    VideoSubtitleFactory,
    VideoThumbnailFactory,
    YouTubeVideoFactory,
)
from ui.models import VideoSubtitle
from ui.pagination import CollectionSetPagination, VideoSetPagination
from ui.serializers import DropboxUploadSerializer, VideoSerializer
from ui.views import (
    CollectionReactView,
    HelpPageView,
    TechTVDetail,
    TechTVEmbed,
    TermsOfServicePageView,
)

pytestmark = pytest.mark.django_db


@pytest.fixture()
def logged_in_client(client):
    """
    Fixture for a Django client that is logged in for the test user
    """
    user = UserFactory()
    client.force_login(user)
    return client, user


@pytest.fixture
def logged_in_apiclient(apiclient):
    """
    Fixture for a Django client that is logged in for the test user
    """
    user = UserFactory()
    apiclient.force_login(user)
    return apiclient, user


@pytest.fixture
def superuser_logged_in_apiclient(apiclient):
    """
    Fixture for a Django client that is logged in for the test user
    """
    user = UserFactory()
    user.is_superuser = True
    user.save()
    apiclient.force_login(user)
    return apiclient, user


@pytest.fixture
def user_view_list_data():
    """
    Fixture for testing VideoDetail view permissions with a collection view_list
    """
    video = VideoFactory()
    collection = video.collection
    keycloak_group = factories.KeycloakGroupFactory()
    collection.view_lists.set([keycloak_group])
    return SimpleNamespace(
        video=video, keycloak_group=keycloak_group, collection=collection
    )


@pytest.fixture
def user_admin_list_data():
    """
    Fixture for testing VideoDetail view permissions with a collection admin_list
    """
    video = VideoFactory()
    collection = video.collection
    keycloak_group = factories.KeycloakGroupFactory()
    collection.admin_lists.set([keycloak_group])
    return SimpleNamespace(
        video=video, keycloak_group=keycloak_group, collection=collection
    )


@pytest.fixture
def post_data(logged_in_apiclient):
    """Fixture for testing collection creation using valid post data"""
    _, user = logged_in_apiclient

    input_data = {
        "owner": user.id,
        "title": "foo title",
        "view_lists": [],
        "admin_lists": [],
    }
    return input_data


def test_index(logged_in_client):
    """Test index anonymous"""
    client, _ = logged_in_client
    response = client.get(reverse("index"), follow=True)
    assert response.status_code == status.HTTP_200_OK
    assert isinstance(response.context_data["view"], CollectionReactView)


def test_video_detail(logged_in_client, settings):
    """Test video detail page"""
    client, user = logged_in_client
    settings.ENVIRONMENT = "test"
    settings.VERSION = "1.2.3"
    settings.ENABLE_VIDEO_PERMISSIONS = False
    settings.USE_WEBPACK_DEV_SERVER = False

    videofileHLS = VideoFileFactory(hls=True, video__collection__owner=user)
    videofileHLS.video.status = "Complete"
    url = reverse("video-detail", kwargs={"video_key": videofileHLS.video.hexkey})
    response = client.get(url)
    js_settings_json = json.loads(response.context_data["js_settings_json"])
    assert js_settings_json == {
        "is_app_admin": False,
        "environment": settings.ENVIRONMENT,
        "release_version": settings.VERSION,
        "sentry_dsn": "",
        "public_path": "/static/bundles/",
        "videoKey": videofileHLS.video.hexkey,
        "cloudfront_base_url": settings.VIDEO_CLOUDFRONT_BASE_URL,
        "user": user.username,
        "email": user.email,
        "support_email_address": settings.EMAIL_SUPPORT,
        "thumbnail_upload_max_size": settings.THUMBNAIL_UPLOAD_MAX_SIZE,
        "thumbnail_min_width": 640,
        "thumbnail_min_height": 360,
        "thumbnail_aspect_ratio": 16 / 9,
        "thumbnail_aspect_ratio_error_margin": 0.1,
        "dropbox_key": "foo_dropbox_key",
        "FEATURES": {
            "ENABLE_VIDEO_PERMISSIONS": False,
            "VIDEOJS_ANNOTATIONS": False,
        },
        "is_video_admin": True,
    }


def test_video_embed(logged_in_client, settings):
    """Test video embed page"""
    client, user = logged_in_client
    settings.ENVIRONMENT = "test"
    settings.VERSION = "1.2.3"
    settings.ENABLE_VIDEO_PERMISSIONS = False
    settings.USE_WEBPACK_DEV_SERVER = False

    videofileHLS = VideoFileFactory(
        hls=True,
        video__collection__owner=user,
        video__multiangle=True,
        video__status="Complete",
    )
    video = videofileHLS.video
    url = reverse("video-embed", kwargs={"video_key": video.hexkey})
    response = client.get(url)
    js_settings_json = json.loads(response.context_data["js_settings_json"])
    assert js_settings_json == {
        "video": VideoSerializer(video).data,
        "release_version": settings.VERSION,
        "environment": settings.ENVIRONMENT,
        "sentry_dsn": "",
        "public_path": "/static/bundles/",
        "cloudfront_base_url": settings.VIDEO_CLOUDFRONT_BASE_URL,
        "user": user.username,
        "email": user.email,
        "is_app_admin": False,
        "support_email_address": settings.EMAIL_SUPPORT,
        "thumbnail_upload_max_size": settings.THUMBNAIL_UPLOAD_MAX_SIZE,
        "thumbnail_min_width": 640,
        "thumbnail_min_height": 360,
        "thumbnail_aspect_ratio": 16 / 9,
        "thumbnail_aspect_ratio_error_margin": 0.1,
        "FEATURES": {
            "ENABLE_VIDEO_PERMISSIONS": False,
            "VIDEOJS_ANNOTATIONS": False,
        },
    }


@pytest.mark.parametrize(
    "video_flags", [{}, {"is_logged_in_only": True}, {"is_private": True}]
)
@pytest.mark.parametrize("techtv", [False, True])
def test_video_embed_anonymous_restricted(
    client, user_view_list_data, video_flags, techtv
):
    """
    An anonymous viewer of a restricted embed gets a link that opens login in the
    top window, instead of a redirect to the login page, which refuses to be framed
    """
    video = user_view_list_data.video
    for name, value in video_flags.items():
        setattr(video, name, value)
    video.save()
    if techtv:
        url = f"/embeds/{TechTVVideoFactory(video=video).ttv_id}"
    else:
        url = reverse("video-embed", kwargs={"video_key": video.hexkey})

    response = client.get(url)

    assert response.status_code == status.HTTP_200_OK
    assert "X-Frame-Options" not in response
    detail_url = reverse("video-detail", kwargs={"video_key": video.hexkey})
    assert (
        f'href="/login/?next={detail_url}" target="_top"' in response.content.decode()
    )


@pytest.mark.parametrize("techtv", [False, True])
def test_video_embed_anonymous_restricted_keeps_start(
    client, user_view_list_data, techtv
):
    """The login link returns to the video page at the embed's start time"""
    video = user_view_list_data.video
    if techtv:
        url = f"/embeds/{TechTVVideoFactory(video=video).ttv_id}?start=42"
    else:
        url = reverse("video-embed", kwargs={"video_key": video.hexkey}) + "?start=42"

    response = client.get(url)

    detail_url = reverse("video-detail", kwargs={"video_key": video.hexkey})
    assert (
        f'href="/login/?next={detail_url}%3Fstart%3D42" target="_top"'
        in response.content.decode()
    )


@pytest.mark.parametrize("techtv", [False, True])
def test_video_embed_login_prompt_fits_logged_in_viewer(
    client, user_view_list_data, techtv
):
    """
    A cross-site frame doesn't get the session cookie, so a logged-in viewer gets the
    prompt too. Its wording can't tell them to log in, since the link skips login.
    """
    video = user_view_list_data.video
    if techtv:
        url = f"/embeds/{TechTVVideoFactory(video=video).ttv_id}?start=7"
    else:
        url = reverse("video-embed", kwargs={"video_key": video.hexkey}) + "?start=7"

    content = client.get(url).content.decode()

    assert "log in to watch" not in content.lower()
    assert 'target="_top">Watch on ODL Video Services</a>' in content
    detail_url = reverse("video-detail", kwargs={"video_key": video.hexkey})
    client.force_login(UserFactory())
    response = client.get(f"/login/?next={detail_url}%3Fstart%3D7")
    assert response["Location"] == f"{detail_url}?start=7"


def test_video_embed_anonymous_public(client, user_view_list_data):
    """An anonymous viewer of a public embed gets the player"""
    video = user_view_list_data.video
    video.is_public = True
    video.save()
    response = client.get(reverse("video-embed", kwargs={"video_key": video.hexkey}))
    assert response.status_code == status.HTTP_200_OK
    assert response.template_name == ["ui/video_embed.html"]


def test_video_embed_no_permission(
    mock_user_groups, logged_in_client, user_view_list_data
):
    """A logged-in viewer without access to a restricted embed is still denied"""
    client, _ = logged_in_client
    url = reverse("video-embed", kwargs={"video_key": user_view_list_data.video.hexkey})
    assert client.get(url).status_code == status.HTTP_403_FORBIDDEN


def test_upload_dropbox_videos_authentication(mock_user_groups, logged_in_apiclient):
    """
    Tests that only authenticated users with collection admin permissions can call UploadVideosFromDropbox
    """
    client, user = logged_in_apiclient
    client.logout()
    url = reverse("upload-videos")
    collection = CollectionFactory(owner=user)
    keycloak_group = factories.KeycloakGroupFactory()
    collection.admin_lists.set([keycloak_group])
    collection.save()
    other_user = UserFactory()
    input_data = {
        "collection": collection.hexkey,
        "files": [
            {
                "isDir": False,
                "link": "http://foo.bar/hoo.mp4",
                "thumbnailLink": "http://foo.bar.link/hoo.mp4",
                "bytes": 80633422,
                "name": "foo file",
                "icon": "https://foo.bar/static/images/icons64/page_white_film.png",
            }
        ],
    }
    # call with anonymous user
    assert (
        client.post(url, input_data, format="json").status_code
        == status.HTTP_403_FORBIDDEN
    )
    # call with another user
    client.force_login(other_user)
    assert (
        client.post(url, input_data, format="json").status_code
        == status.HTTP_403_FORBIDDEN
    )


def test_upload_dropbox_videos_bad_data(logged_in_apiclient):
    """
    Tests for UploadVideosFromDropbox with bad data
    """
    client, user = logged_in_apiclient
    collection = CollectionFactory(owner=user)
    url = reverse("upload-videos")
    input_data = {
        "collection": collection.hexkey,
        "files": [
            {
                "isDir": False,
                "link": "http://foo.bar/hoo.mp4",
                "thumbnailLink": "http://foo.bar.link/hoo.mp4",
            }
        ],
    }
    assert (
        client.post(url, input_data, format="json").status_code
        == status.HTTP_400_BAD_REQUEST
    )


def test_upload_dropbox_videos(logged_in_apiclient, mocker):
    """
    Tests for UploadVideosFromDropbox happy path
    """
    client, user = logged_in_apiclient
    collection = CollectionFactory(owner=user)
    url = reverse("upload-videos")
    mocked_api = mocker.patch(
        "ui.api.process_dropbox_data", return_value={"foo": "bar"}
    )
    input_data = {
        "collection": collection.hexkey,
        "files": [
            {
                "isDir": False,
                "link": "http://foo.bar/hoo.mp4",
                "thumbnailLink": "http://foo.bar.link/hoo.mp4",
                "bytes": 80633422,
                "name": "foo file",
                "icon": "https://foo.bar/static/images/icons64/page_white_film.png",
            }
        ],
    }
    response = client.post(url, input_data, format="json")
    assert response.status_code == status.HTTP_202_ACCEPTED
    assert response.data == {"foo": "bar"}
    serializer = DropboxUploadSerializer(data=input_data)
    serializer.is_valid()
    mocked_api.assert_called_once_with(serializer.validated_data)


DROPBOX_FILE = {
    "isDir": False,
    "link": "http://dropbox.example.com/video.mp4",
    "thumbnailLink": "http://dropbox.example.com/video.mp4",
    "bytes": 12345678,
    "name": "video.mp4",
    "icon": "https://dropbox.example.com/static/images/icons64/page_white_film.png",
}


def test_replace_video_authentication(mock_user_groups, logged_in_apiclient):
    """Anonymous users and non-admins cannot call ReplaceVideoFromDropbox"""
    client, user = logged_in_apiclient
    video = VideoFactory(collection=CollectionFactory(owner=user))
    url = reverse("replace-video")
    input_data = {"video": str(video.key), "file": DROPBOX_FILE}

    # Anonymous user
    client.logout()
    assert (
        client.post(url, input_data, format="json").status_code
        == status.HTTP_403_FORBIDDEN
    )

    # Authenticated user with no admin rights over the video's collection
    other_user = UserFactory()
    client.force_login(other_user)
    assert (
        client.post(url, input_data, format="json").status_code
        == status.HTTP_403_FORBIDDEN
    )


def test_replace_video_bad_data(logged_in_apiclient):
    """Missing required fields return 400"""
    client, user = logged_in_apiclient
    video = VideoFactory(collection=CollectionFactory(owner=user))
    url = reverse("replace-video")

    # Missing 'file' — video present so permission passes, serializer rejects
    assert (
        client.post(url, {"video": str(video.key)}, format="json").status_code
        == status.HTTP_400_BAD_REQUEST
    )

    # Missing 'video' — serializer rejects as required field
    assert (
        client.post(url, {"file": DROPBOX_FILE}, format="json").status_code
        == status.HTTP_400_BAD_REQUEST
    )

    # Invalid UUID for 'video'
    assert (
        client.post(
            url, {"video": "not-a-uuid", "file": DROPBOX_FILE}, format="json"
        ).status_code
        == status.HTTP_400_BAD_REQUEST
    )


def test_replace_video(logged_in_apiclient, mocker):
    """Owner can replace a video; api.replace_video_from_dropbox is called with correct args"""
    client, user = logged_in_apiclient
    video = VideoFactory(collection=CollectionFactory(owner=user))
    url = reverse("replace-video")
    mocked_api = mocker.patch(
        "ui.api.replace_video_from_dropbox",
        return_value={"key": video.hexkey, "title": video.title},
    )
    input_data = {"video": str(video.key), "file": DROPBOX_FILE}

    response = client.post(url, input_data, format="json")

    assert response.status_code == status.HTTP_202_ACCEPTED
    assert response.data == {"key": video.hexkey, "title": video.title}
    mocked_api.assert_called_once()
    call_kwargs = mocked_api.call_args
    # First positional arg is the UUID, second is the validated file dict
    assert str(call_kwargs[0][0]) == str(video.key)
    assert call_kwargs[0][1]["link"] == DROPBOX_FILE["link"]


def test_replace_video_superuser(logged_in_apiclient, mocker):
    """Superusers can replace any video regardless of collection ownership"""
    client, user = logged_in_apiclient
    user.is_superuser = True
    user.save()
    video = VideoFactory(collection=CollectionFactory())  # owned by someone else
    url = reverse("replace-video")
    mocker.patch(
        "ui.api.replace_video_from_dropbox",
        return_value={"key": video.hexkey, "title": video.title},
    )
    response = client.post(
        url, {"video": str(video.key), "file": DROPBOX_FILE}, format="json"
    )
    assert response.status_code == status.HTTP_202_ACCEPTED


def test_collection_viewset_permissions(logged_in_apiclient):
    """
    Tests the list of collections for an anonymous_user
    """
    client, _ = logged_in_apiclient
    client.logout()
    collection = CollectionFactory()
    urls = (
        reverse("models-api:collection-list"),
        reverse("models-api:collection-detail", kwargs={"key": collection.hexkey}),
    )
    for url in urls:
        assert client.get(url).status_code == status.HTTP_200_OK
        assert client.post(url, {"owner": 1}).status_code == status.HTTP_403_FORBIDDEN


def test_collection_viewset_list(mock_user_groups, logged_in_apiclient):
    """
    Tests the list of collections for a user
    """
    client, user = logged_in_apiclient
    url = reverse("models-api:collection-list")

    keycloak_group = KeycloakGroupFactory()
    expected_collection_keys = [
        CollectionFactory(owner=user).hexkey,
        CollectionFactory(view_lists=[keycloak_group]).hexkey,
    ]
    prohibited_collection_keys = [
        CollectionFactory().hexkey,
        CollectionFactory(view_lists=[KeycloakGroupFactory()]).hexkey,
    ]
    mock_user_groups.return_value = {keycloak_group.name}

    result = client.get(url)
    assert result.status_code == status.HTTP_200_OK
    assert len(result.data["results"]) == len(expected_collection_keys)
    assert result.data["count"] == len(expected_collection_keys)
    assert result.data["num_pages"] == 1
    assert result.data["start_index"] == 1
    assert result.data["end_index"] == len(expected_collection_keys)
    for coll_data in result.data["results"]:
        assert coll_data["key"] in expected_collection_keys
        assert coll_data["key"] not in prohibited_collection_keys
        assert "videos" not in coll_data


def test_collection_viewset_list_superuser(logged_in_apiclient, settings):
    """
    Tests the list of collections for a superuser
    """
    client, user = logged_in_apiclient
    user.is_superuser = True
    user.save()
    url = reverse("models-api:collection-list")
    collections = [CollectionFactory(owner=user).hexkey for _ in range(5)]
    other_user = UserFactory()
    collections += [CollectionFactory(owner=other_user).hexkey]

    result = client.get(url)
    assert result.status_code == status.HTTP_200_OK
    assert len(result.data["results"]) == 6
    for coll_data in result.data["results"]:
        assert coll_data["key"] in collections


def test_collection_viewset_create_as_normal_user(post_data, logged_in_apiclient):
    """
    Tests that a normal user is not allowed to create a collection
    """
    client, _ = logged_in_apiclient
    url = reverse("models-api:collection-list")
    result = client.post(url, post_data, format="json")
    assert result.status_code == status.HTTP_403_FORBIDDEN


def test_collection_viewset_create_as_staff(mocker, post_data, logged_in_apiclient):
    """
    Tests that a staff user can create a collection with self as owner but nobody else
    """
    mocker.patch("ui.serializers.get_keycloak_client")
    client, user = logged_in_apiclient
    user.is_staff = True
    user.save()
    url = reverse("models-api:collection-list")
    result = client.post(url, post_data, format="json")
    assert result.status_code == status.HTTP_201_CREATED
    assert "videos" not in result.data

    # the creation should work also without a JSON request
    result = client.post(url, post_data)
    assert result.status_code == status.HTTP_201_CREATED
    assert "videos" not in result.data


def test_collection_viewset_create_as_superuser(mocker, post_data, logged_in_apiclient):
    """
    Tests that a superuser can create a collection for anyone as owner (but owner can't be None).
    """
    mocker.patch("ui.serializers.get_keycloak_client")
    client, user = logged_in_apiclient
    user.is_superuser = True
    user.save()
    url = reverse("models-api:collection-list")
    result = client.post(url, post_data, format="json")
    assert result.status_code == status.HTTP_201_CREATED
    assert "videos" not in result.data


def test_collection_viewset_detail(mocker, logged_in_apiclient):
    """
    Tests to retrieve a collection details for a user
    """
    mocker.patch("ui.utils.get_keycloak_client")
    client, user = logged_in_apiclient
    collection = CollectionFactory(owner=user)
    videos = [VideoFactory(collection=collection).hexkey for _ in range(5)]
    url = reverse("models-api:collection-detail", kwargs={"key": collection.hexkey})
    result = client.get(url)
    assert result.status_code == status.HTTP_200_OK
    assert "videos" in result.data
    assert len(result.data["videos"]) == 5
    for video_data in result.data["videos"]:
        assert video_data["key"] in videos

    result = client.put(
        url, {"title": "foo title", "view_lists": [], "admin_lists": []}, format="json"
    )
    assert result.status_code == status.HTTP_200_OK
    assert result.data["title"] == "foo title"

    # user cannot delete the collection if is not owner
    other_user = UserFactory()
    collection.owner = other_user
    collection.save()
    result = client.delete(url)
    assert result.status_code == status.HTTP_403_FORBIDDEN

    collection.owner = user
    collection.save()
    result = client.delete(url)
    assert result.status_code == status.HTTP_204_NO_CONTENT


@pytest.mark.parametrize("logged_in", [True, False])
@pytest.mark.parametrize("collection_key", ["fake", "fa478a0f71204913bed17bcf4065a2ee"])
def test_collection_viewset_detail_404(logged_in_apiclient, collection_key, logged_in):
    """
    Tests that a non-existent collection key returns a 404 response even if not logged in.
    """
    client, _ = logged_in_apiclient
    if not logged_in:
        client.logout()
    response = client.get(f"/collections/{collection_key}")
    assert response.status_code == status.HTTP_404_NOT_FOUND


def test_collection_detail_anonymous(mocker, logged_in_apiclient, settings):
    """Test that anonymous users can see the collection detail page"""
    mocker.patch("ui.serializers.get_keycloak_client")
    mocker.patch("ui.keycloak_utils.get_keycloak_client")
    client, _ = logged_in_apiclient
    client.logout()
    collection = CollectionFactory()
    url = reverse("collection-react-view", kwargs={"collection_key": collection.hexkey})
    result = client.get(url, follow=True)
    assert result.status_code == status.HTTP_200_OK


def test_collection_viewset_detail_as_superuser(mocker, logged_in_apiclient):
    """
    Tests to retrieve a collection details for a superuser
    """
    mocker.patch("ui.serializers.get_keycloak_client")
    client, user = logged_in_apiclient
    user.is_superuser = True
    user.save()

    collection = CollectionFactory(owner=UserFactory())
    url = reverse("models-api:collection-detail", kwargs={"key": collection.hexkey})
    result = client.get(url)
    assert result.status_code == status.HTTP_200_OK
    assert "videos" in result.data

    result = client.put(
        url,
        {"title": "foo title", "owner": user.id, "view_lists": [], "admin_lists": []},
        format="json",
    )
    assert result.status_code == status.HTTP_200_OK
    assert result.data["title"] == "foo title"

    # user can delete the collection
    result = client.delete(url)
    assert result.status_code == status.HTTP_204_NO_CONTENT


def test_login_next(mock_user_groups, logged_in_apiclient, user_admin_list_data):
    """
    Tests that the login page redirects to the URL in the `next` parameter if present
    """
    client = logged_in_apiclient[0]
    mock_user_groups.return_value = {user_admin_list_data.keycloak_group.name}
    video_url = reverse(
        "video-detail", kwargs={"video_key": user_admin_list_data.video.hexkey}
    )
    response = client.get(f"/login/?next={video_url}/%3Fstart%3D20", follow=True)
    final_url, status_code = response.redirect_chain[-1]
    assert final_url == f"{video_url}/?start=20"
    assert status_code == 302


@pytest.mark.parametrize(
    "next_url",
    [
        "https://evil.example.com/x",
        "//evil.example.com/x",
        "/\\evil.example.com/x",
        "javascript:alert(1)",
    ],
)
def test_login_next_rejects_offsite_url(logged_in_client, next_url):
    """The login page never sends a logged-in user to another site via `next`"""
    client, _ = logged_in_client
    response = client.get("/login/", {"next": next_url})
    assert response.status_code == 302
    assert response["Location"] == "/"


def test_login_nonext(mock_user_groups, logged_in_apiclient):
    """
    Tests that the login page redirects to the collections page if authenticated
    """
    client = logged_in_apiclient[0]
    response = client.get("/login", follow=True)
    final_url, status_code = response.redirect_chain[-1]
    assert final_url == "/collections/"
    assert status_code == 302


def test_login_url_is_login_page():
    """login_required sends anonymous users to the login page, not to social:begin"""
    from odl_video import settings as project_settings

    assert resolve_url(project_settings.LOGIN_URL) == reverse("login")


def test_keycloak_login_page_posts_to_social_begin(settings):
    """
    With Keycloak on, the login page starts the login with a CSRF-protected POST,
    since social-auth's begin view only accepts POST
    """
    settings.USE_KEYCLOAK = True
    settings.SOCIAL_AUTH_KEYCLOAK_KEY = "odl-video-app"
    settings.SOCIAL_AUTH_KEYCLOAK_AUTHORIZATION_URL = (
        "https://kc.example.com/realms/ovs/protocol/openid-connect/auth"
    )
    client = Client(enforce_csrf_checks=True)
    begin_url = reverse("social:begin", args=["keycloak"])

    response = client.get("/login/?next=/collections/")
    assert response.status_code == 200
    html = response.content.decode()
    assert f'method="post" action="{begin_url}"' in html
    assert 'name="next" value="/collections/"' in html
    token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', html).group(1)

    response = client.post(
        begin_url, {"csrfmiddlewaretoken": token, "next": "/collections/"}
    )
    assert response.status_code == 302
    assert response["Location"].startswith(
        settings.SOCIAL_AUTH_KEYCLOAK_AUTHORIZATION_URL
    )
    assert client.session["next"] == "/collections/"


def test_video_detail_view_permission(
    mock_user_groups, logged_in_apiclient, user_view_list_data
):
    """
    Tests that a user can view a video if user is a member of collection's view_lists
    """
    client = logged_in_apiclient[0]
    mock_user_groups.return_value = {user_view_list_data.keycloak_group.name}
    url = reverse(
        "video-detail", kwargs={"video_key": user_view_list_data.video.hexkey}
    )
    result = client.get(url)
    assert result.status_code == status.HTTP_200_OK
    assert (
        json.loads(result.context_data["js_settings_json"])["is_video_admin"] is False
    )


def test_video_detail_admin_permission(
    logged_in_apiclient, mock_user_groups, user_admin_list_data
):
    """
    Tests that a user can view a video if user is a member of collection's admin_lists
    """
    client = logged_in_apiclient[0]
    mock_user_groups.return_value = {user_admin_list_data.keycloak_group.name}
    url = reverse(
        "video-detail", kwargs={"video_key": user_admin_list_data.video.hexkey}
    )
    result = client.get(url)
    assert result.status_code == status.HTTP_200_OK
    assert json.loads(result.context_data["js_settings_json"])["is_video_admin"] is True


def test_video_detail_no_permission(
    mock_user_groups, logged_in_apiclient, user_admin_list_data
):
    """
    Tests that a user cannot view a video if user is not a member of collection's lists
    """
    client, _ = logged_in_apiclient
    mock_user_groups.return_value = {"some_other_list"}
    url = reverse(
        "video-detail", kwargs={"video_key": user_admin_list_data.video.hexkey}
    )
    result = client.get(url)
    assert result.status_code == status.HTTP_403_FORBIDDEN


def test_video_detail_anonymous(settings, logged_in_apiclient, user_admin_list_data):
    """
    Tests that an anonymous user is redirected to the login page, with a next parameter
    """
    client, _ = logged_in_apiclient
    client.logout()
    url = reverse(
        "video-detail", kwargs={"video_key": user_admin_list_data.video.hexkey}
    )
    response = client.get(f"{url}?start=35", follow=True)
    last_url, status_code = response.redirect_chain[-1]
    assert settings.LOGIN_URL in last_url
    assert status_code == 302
    assert f"?next={url}%3Fstart%3D35" in last_url


def test_public_video_detail_anonymous(
    settings, logged_in_apiclient, user_admin_list_data
):
    """
    Tests that an anonymous user can access a public video
    """
    client, _ = logged_in_apiclient
    client.logout()
    user_admin_list_data.video.is_public = True
    user_admin_list_data.video.save()
    url = reverse(
        "video-detail", kwargs={"video_key": user_admin_list_data.video.hexkey}
    )
    response = client.get(url, follow=True)
    assert response.status_code == 200


@pytest.mark.parametrize("is_public", [True, False])
def test_video_download(logged_in_client, is_public, mocker):
    """Tests that a video can be downloaded if public, returns 404 otherwise"""
    mock_redirect = mocker.patch(
        "ui.views.redirect", return_value=HttpResponseRedirect(redirect_to="/")
    )
    client, _ = logged_in_client
    client.logout()
    video = VideoFactory(is_public=is_public)
    VideoFileFactory(video=video, encoding=EncodingNames.ORIGINAL)
    url = reverse("video-download", kwargs={"video_key": video.hexkey})
    result = client.get(url)
    if is_public:
        mock_redirect.assert_called_with(video.download.cloudfront_url)
    else:
        assert result.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.parametrize("is_public", [True, False])
def test_video_download_nofiles(logged_in_client, is_public, mocker):
    """Tests that a 404 is returned if no videofiles are available"""
    mocker.patch(
        "ui.views.redirect", return_value=HttpResponseRedirect(redirect_to="/")
    )
    client, _ = logged_in_client
    client.logout()
    video = VideoFactory(is_public=is_public)
    assert video.download is None
    url = reverse("video-download", kwargs={"video_key": video.hexkey})
    result = client.get(url)
    assert result.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.parametrize("is_public", [True, False])
def test_techtv_video_download(logged_in_client, is_public, mocker):
    """Tests that a TechTV video can be downloaded if public, returns 404 otherwise"""
    mock_redirect = mocker.patch(
        "ui.views.redirect", return_value=HttpResponseRedirect(redirect_to="/")
    )
    client, _ = logged_in_client
    client.logout()
    ttv_video = TechTVVideoFactory(video=VideoFactory(is_public=is_public))
    VideoFileFactory(video=ttv_video.video, encoding=EncodingNames.ORIGINAL)
    url = reverse("techtv-download", kwargs={"video_key": ttv_video.ttv_id})
    result = client.get(url)
    if is_public:
        mock_redirect.assert_called_with(ttv_video.video.download.cloudfront_url)
    else:
        assert result.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.parametrize("is_public", [True, False])
def test_techtv_video_download_nofiles(logged_in_client, is_public, mocker):
    """Tests that a 404 is returned if no videofiles are available for a TechTV video"""
    mocker.patch("ui.views.redirect")
    client, _ = logged_in_client
    client.logout()
    ttv_video = TechTVVideoFactory(video=VideoFactory(is_public=is_public))
    assert ttv_video.video.download is None
    url = reverse("techtv-download", kwargs={"video_key": ttv_video.ttv_id})
    result = client.get(url)
    assert result.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.parametrize(
    "url",
    [
        "/videos/{}",
        "/videos/{}-foo",
        "/collections/foo/videos/{}",
        "/collections/foo-bar:935/videos/{}-bar/",
    ],
)
def test_techtv_detail_standard_url(
    mock_user_groups, user_view_list_data, logged_in_apiclient, url
):
    """
    Tests that a URL based on a TechTV id returns the correct Video detail page
    """
    client = logged_in_apiclient[0]
    mock_user_groups.return_value = {user_view_list_data.keycloak_group.name}
    ttv_video = TechTVVideoFactory(video=user_view_list_data.video)
    result = client.get(url.format(ttv_video.ttv_id))
    assert result.status_code == status.HTTP_200_OK
    assert (
        json.loads(result.context_data["js_settings_json"])["videoKey"]
        == user_view_list_data.video.hexkey
    )
    assert isinstance(result.context_data["view"], TechTVDetail)


def test_techtv_detail_private_url(
    mock_user_groups, user_view_list_data, logged_in_apiclient
):
    """
    Tests that a URL based on a TechTV private token returns the correct Video detail page
    """
    client = logged_in_apiclient[0]
    ttv_video = TechTVVideoFactory(
        video=user_view_list_data.video, private=True, private_token=uuid4().hex
    )
    mock_user_groups.return_value = {user_view_list_data.keycloak_group.name}
    url = reverse("techtv-private", kwargs={"video_key": ttv_video.private_token})
    result = client.get(url)
    assert result.status_code == status.HTTP_200_OK
    assert (
        json.loads(result.context_data["js_settings_json"])["videoKey"]
        == user_view_list_data.video.hexkey
    )


@pytest.mark.parametrize("url", ["/embeds/{}", "/embeds/{}-foo"])
def test_techtv_detail_embed_url(
    mock_user_groups, user_view_list_data, logged_in_apiclient, url
):
    """
    Tests that an embed URL based on a TechTV id returns the correct Video embed page
    """
    client = logged_in_apiclient[0]
    ttv_video = TechTVVideoFactory(video=user_view_list_data.video)
    mock_user_groups.return_value = {user_view_list_data.keycloak_group.name}
    result = client.get(url.format(ttv_video.ttv_id))
    assert result.status_code == status.HTTP_200_OK
    assert (
        json.loads(result.context_data["js_settings_json"])["video"]["key"]
        == user_view_list_data.video.hexkey
    )
    assert isinstance(result.context_data["view"], TechTVEmbed)


def test_upload_subtitles(logged_in_apiclient, mocker):
    """
    Tests for UploadVideoSubtitle
    """
    mocker.patch("ui.views.cloudapi.boto3")
    expected_subtitle_key = "subtitles/test/20261227121212_en.vtt"
    mocker.patch("ui.models.Video.subtitle_key", return_value=expected_subtitle_key)
    client, user = logged_in_apiclient
    video = VideoFactory(collection=CollectionFactory(owner=user))
    yt_video = YouTubeVideoFactory(video=video, status=YouTubeStatus.PROCESSED)
    filename = "subtitles.vtt"
    youtube_task = mocker.patch("ui.views.upload_youtube_caption.delay")
    input_data = {
        "collection": video.collection.hexkey,
        "video": video.hexkey,
        "language": "en",
        "filename": filename,
        "file": SimpleUploadedFile(filename, bytes(1024)),
    }
    response = client.post(reverse("upload-subtitles"), input_data, format="multipart")
    assert response.status_code == status.HTTP_202_ACCEPTED
    expected_data = {
        "language": "en",
        "filename": filename,
        "s3_object_key": expected_subtitle_key,
        "language_name": "English",
    }
    for key, value in expected_data.items():
        assert value == response.data[key]
    assert (
        VideoSubtitle.objects.get(id=response.data["id"]).video.youtube_id
        == yt_video.id
    )
    youtube_task.assert_called_once_with(response.data["id"])


def test_upload_subtitles_srt(logged_in_apiclient, mocker):
    """
    Tests for UploadVideoSubtitle with .srt file
    """
    mocker.patch("ui.views.cloudapi.boto3")
    expected_subtitle_key = "subtitles/test/20261227121212_en.srt"
    mocker.patch("ui.models.Video.subtitle_key", return_value=expected_subtitle_key)
    client, user = logged_in_apiclient
    video = VideoFactory(collection=CollectionFactory(owner=user))
    yt_video = YouTubeVideoFactory(video=video, status=YouTubeStatus.PROCESSED)
    filename = "subtitles.srt"
    youtube_task = mocker.patch("ui.views.upload_youtube_caption.delay")
    input_data = {
        "collection": video.collection.hexkey,
        "video": video.hexkey,
        "language": "en",
        "filename": filename,
        "file": SimpleUploadedFile(filename, bytes(1024)),
    }
    response = client.post(reverse("upload-subtitles"), input_data, format="multipart")
    assert response.status_code == status.HTTP_202_ACCEPTED
    expected_data = {
        "language": "en",
        "filename": filename,
        "s3_object_key": expected_subtitle_key,
        "language_name": "English",
    }
    for key, value in expected_data.items():
        assert value == response.data[key]
    assert (
        VideoSubtitle.objects.get(id=response.data["id"]).video.youtube_id
        == yt_video.id
    )
    youtube_task.assert_called_once_with(response.data["id"])


def test_upload_subtitles_authentication(mock_user_groups, logged_in_apiclient, mocker):
    """
    Tests that only authenticated users with collection admin permissions can call UploadVideoSubtitle
    """
    client, user = logged_in_apiclient
    client.logout()
    url = reverse("upload-subtitles")
    keycloak_group = factories.KeycloakGroupFactory()
    video = VideoFactory(collection=CollectionFactory(admin_lists=[keycloak_group]))
    filename = "file.vtt"
    input_data = {
        "collection": video.collection.hexkey,
        "video": video.hexkey,
        "language": "en",
        "filename": filename,
        "file": SimpleUploadedFile(filename, bytes(1024)),
    }
    mocker.patch(
        "ui.views.cloudapi.upload_subtitle_to_s3",
        return_value=VideoSubtitle(video=video, filename=filename),
    )
    # call with anonymous user
    assert (
        client.post(url, input_data, format="multipart").status_code
        == status.HTTP_403_FORBIDDEN
    )
    # call with another user not on admin list
    client.force_login(user)
    assert (
        client.post(url, input_data, format="multipart").status_code
        == status.HTTP_403_FORBIDDEN
    )
    # call with user on admin list
    mock_user_groups.return_value = {keycloak_group.name}
    assert (
        client.post(url, input_data, format="multipart").status_code
        == status.HTTP_202_ACCEPTED
    )


def test_delete_subtitles_authentication(mock_user_groups, logged_in_apiclient, mocker):
    """
    Tests that only authenticated users with collection admin permissions can delete VideoSubtitles
    """
    mocker.patch("ui.views.VideoSubtitle.delete_from_s3")
    client, user = logged_in_apiclient
    client.logout()
    keycloak_group = factories.KeycloakGroupFactory()
    video = VideoFactory(collection=CollectionFactory(admin_lists=[keycloak_group]))
    subtitle = VideoSubtitleFactory(video=video)
    url = reverse("models-api:subtitle-detail", kwargs={"id": subtitle.id})

    # call with anonymous user
    assert client.delete(url).status_code == status.HTTP_403_FORBIDDEN
    # call with another user not on admin list
    client.force_login(user)
    assert client.delete(url).status_code == status.HTTP_403_FORBIDDEN
    # call with user on admin list
    mock_user_groups.return_value = {keycloak_group.name}
    assert client.delete(url).status_code == status.HTTP_204_NO_CONTENT


@pytest.mark.parametrize(
    "url",
    [
        "/fake_page/",
        "/collections/baduuid/",
        "/collections/41ee85f9dbe141f5b8fa59dcf8c3063e/",
        "/collections/01234567890123456789012345678901/",
        "/collections/012345678901234567890123456789012/",
        "/videos/baduuid/",
        "/videos/01234567890123456789012345678902/",
        "/videos/012345678901234567890123456789012/",
        "/videos/baduuid/embed/",
        "/videos/01234567890123456789012345678901/embed/",
        "/videos/012345678901234567890123456789012/embed/",
    ],
)
def test_page_not_found(url, logged_in_apiclient, settings):
    """
    We should show the React container for our 404 page
    """
    settings.VIDEO_CLOUDFRONT_BASE_URL = "cloudfront_base_url"
    settings.ENVIRONMENT = "test"
    settings.VERSION = "1.2.3"
    settings.EMAIL_SUPPORT = "support"
    settings.ENABLE_VIDEO_PERMISSIONS = False
    settings.USE_WEBPACK_DEV_SERVER = False

    client, user = logged_in_apiclient
    resp = client.get(url)
    assert resp.status_code == status.HTTP_404_NOT_FOUND
    assert json.loads(resp.context[0]["js_settings_json"]) == {
        "cloudfront_base_url": settings.VIDEO_CLOUDFRONT_BASE_URL,
        "environment": settings.ENVIRONMENT,
        "release_version": settings.VERSION,
        "sentry_dsn": "",
        "public_path": "/static/bundles/",
        "status_code": status.HTTP_404_NOT_FOUND,
        "support_email_address": settings.EMAIL_SUPPORT,
        "thumbnail_upload_max_size": settings.THUMBNAIL_UPLOAD_MAX_SIZE,
        "thumbnail_min_width": 640,
        "thumbnail_min_height": 360,
        "thumbnail_aspect_ratio": 16 / 9,
        "thumbnail_aspect_ratio_error_margin": 0.1,
        "email": user.email,
        "user": user.username,
        "is_app_admin": False,
        "FEATURES": {
            "ENABLE_VIDEO_PERMISSIONS": False,
            "VIDEOJS_ANNOTATIONS": False,
        },
    }


def test_terms_page(mocker, logged_in_client):
    """Test terms page"""
    mocker.patch("ui.keycloak_utils.get_keycloak_client")
    client, _ = logged_in_client
    response = client.get(reverse("terms-react-view"))
    assert response.status_code == status.HTTP_200_OK
    assert b"Terms of Service" in response.content


def test_terms_page_is_noindex(mocker, logged_in_client):
    """Pages should tell search engines not to index them (see mitodl/hq#12798)"""
    mocker.patch("ui.keycloak_utils.get_keycloak_client")
    client, _ = logged_in_client
    response = client.get(reverse("terms-react-view"))
    assert b'<meta name="robots" content="noindex, nofollow">' in response.content


def test_video_viewset_list(mocker, mock_user_groups, logged_in_apiclient):
    """
    Tests the list of videos for a user.

    A quasi-integration test, because we're also testing models.VideoManager.all_vieweable here.
    """
    view_list = KeycloakGroupFactory()
    admin_list = KeycloakGroupFactory()
    mocker.patch("ui.serializers.ui_permissions")
    mock_user_groups.return_value = [view_list.name, admin_list.name]
    non_matching_list = KeycloakGroupFactory()
    client, user = logged_in_apiclient
    collections = {
        "owned": CollectionFactory(owner=user),
        "unowned": CollectionFactory(),
        "can_view": CollectionFactory(
            view_lists=[view_list], admin_lists=[non_matching_list]
        ),
        "can_admin": CollectionFactory(
            view_lists=[non_matching_list], admin_lists=[admin_list]
        ),
        "can_view_and_admin": CollectionFactory(
            view_lists=[view_list], admin_lists=[admin_list]
        ),
        "can_not_view_or_admin": CollectionFactory(
            view_lists=[non_matching_list], admin_lists=[non_matching_list]
        ),
    }
    viewable_collections = [
        collections[key]
        for key in ["owned", "can_view", "can_admin", "can_view_and_admin"]
    ]
    unowned_view_only_collections = [collections[key] for key in ["can_view"]]
    unowned_adminable_collections = [
        collections[key] for key in ["can_admin", "can_view_and_admin"]
    ]
    unviewable_collections = [
        collections[key] for key in ["unowned", "can_not_view_or_admin"]
    ]
    expected_viewable_videos = [
        *[
            VideoFactory(
                title="no view_lists, in viewable collections",
                view_lists=[],
                collection=collection,
            )
            for collection in viewable_collections
        ],
        *[
            VideoFactory(
                title="matching view_lists, in unviewable collections",
                view_lists=[view_list],
                collection=collection,
            )
            for collection in unviewable_collections
        ],
        *[
            VideoFactory(
                title=(
                    "matching view_lists, is_public=True, in unviewable collections"
                ),
                view_lists=[view_list],
                is_public=True,
                collection=collection,
            )
            for collection in unviewable_collections
        ],
        *[
            VideoFactory(
                title=(
                    "non-matching view_lists, is_public=True, in unviewable collections"
                ),
                view_lists=[non_matching_list],
                is_public=True,
                collection=collection,
            )
            for collection in unviewable_collections
        ],
        *[
            VideoFactory(
                title="no view_lists, is_public=True, in unviewable collections",
                view_lists=[],
                is_public=True,
                collection=collection,
            )
            for collection in unviewable_collections
        ],
        *[
            VideoFactory(
                title=(
                    "no view_lists, is_private=True, is_public=False,"
                    "in unowned adminable collections"
                ),
                view_lists=[],
                is_private=True,
                is_public=False,
                collection=collection,
            )
            for collection in unowned_adminable_collections
        ],
    ]
    expected_prohibited_videos = [
        *[
            VideoFactory(
                title=("no view_lists, is_public=False, in unviewable collections"),
                view_lists=[],
                is_public=False,
                collection=collection,
            )
            for collection in unviewable_collections
        ],
        *[
            VideoFactory(
                title=(
                    "no view_lists, is_private=True, is_public=False,"
                    "in unowned view-only collections"
                ),
                view_lists=[],
                is_private=True,
                is_public=True,
                collection=collection,
            )
            for collection in unowned_view_only_collections
        ],
        *[
            VideoFactory(
                title=(
                    "no view_lists, is_private=True, is_public=True,"
                    " in unowned view-only collections"
                ),
                view_lists=[],
                is_private=True,
                is_public=True,
                collection=collection,
            )
            for collection in unowned_view_only_collections
        ],
        *[
            VideoFactory(
                title=(
                    "non-matching view_lists, is_private=False,"
                    " is_public=False, in unviewable collections"
                ),
                view_lists=[non_matching_list],
                is_private=False,
                is_public=False,
                collection=collection,
            )
            for collection in unviewable_collections
        ],
    ]
    url = reverse("models-api:video-list")
    result = client.get(url)
    assert result.status_code == status.HTTP_200_OK
    expected_viewable_key_titles = {
        (video.hexkey, video.title) for video in expected_viewable_videos
    }
    expected_prohibited_key_titles = {
        (video.hexkey, video.title) for video in expected_prohibited_videos
    }
    actual_key_titles = {
        (result["key"], result["title"]) for result in result.data["results"]
    }
    assert actual_key_titles == expected_viewable_key_titles
    assert actual_key_titles.isdisjoint(expected_prohibited_key_titles)
    assert result.data["num_pages"] == 1
    assert result.data["start_index"] == 1
    assert result.data["end_index"] == len(expected_viewable_videos)
    assert result.data["count"] == len(expected_viewable_key_titles)


def test_video_viewset_list_anonymous(logged_in_apiclient):
    """
    Tests the list of collections for an anonymous user
    """
    client, _ = logged_in_apiclient
    client.logout()
    url = reverse("models-api:video-list")
    collection = CollectionFactory()
    public_video_keys = [
        VideoFactory(collection=collection, is_public=True).hexkey for _ in range(2)
    ]
    VideoFactory(collection=collection, is_public=False)
    result = client.get(url)
    assert result.status_code == status.HTTP_200_OK
    assert len(result.data["results"]) == len(public_video_keys)
    for coll_data in result.data["results"]:
        assert coll_data["key"] in public_video_keys


def test_video_viewset_list_superuser(logged_in_apiclient, settings):
    """
    Tests the list of collections for a superuser
    """
    client, user = logged_in_apiclient
    user.is_superuser = True
    user.save()
    url = reverse("models-api:video-list")
    owned_collection = CollectionFactory(owner=user)
    unowned_collection = CollectionFactory()
    owned_video_keys = [
        VideoFactory(collection=owned_collection).hexkey for _ in range(5)
    ]
    unowned_video_keys = [VideoFactory(collection=unowned_collection).hexkey]
    combined_video_keys = owned_video_keys + unowned_video_keys
    result = client.get(url)
    assert result.status_code == status.HTTP_200_OK
    assert len(result.data["results"]) == len(combined_video_keys)
    for coll_data in result.data["results"]:
        assert coll_data["key"] in combined_video_keys


def test_videos_pagination(mocker, logged_in_apiclient):
    """
    Verify that the correct number of videos is returned per page
    """
    mocker.patch("ui.utils.get_keycloak_client")
    page_size = 8
    VideoSetPagination.page_size = page_size
    client, user = logged_in_apiclient
    collection = CollectionFactory(owner=user)
    videos = VideoFactory.create_batch(20, collection=collection)
    url = reverse("models-api:video-list")
    result = client.get(url)
    assert len(result.data["results"]) == min(page_size, len(videos))
    for i in range(1, 3):
        paged_url = url + f"?page={i}"
        result = client.get(paged_url)
        assert len(result.data["results"]) == min(
            page_size, max(0, len(videos) - page_size * (i - 1))
        )


def test_videos_pagination_constrain_collection(mocker, logged_in_apiclient):
    """
    Verify that videos are only returned for the specified collection.
    """
    mocker.patch("ui.utils.get_keycloak_client")
    page_size = 8
    VideoSetPagination.page_size = page_size
    client, user = logged_in_apiclient
    collections = CollectionFactory.create_batch(3, owner=user)
    videos_by_collection_key = {
        collection.hexkey: VideoFactory.create_batch(20, collection=collection)
        for collection in collections
    }
    url = reverse("models-api:video-list")
    target_collection = collections[1]
    result = client.get(url, {"collection": target_collection.hexkey})
    expected_videos = videos_by_collection_key[target_collection.hexkey]
    assert len(result.data["results"]) == min(page_size, len(expected_videos))
    for i in range(1, 3):
        paged_url = url + f"?page={i}"
        result = client.get(paged_url)
        assert len(result.data["results"]) == min(
            page_size, max(0, len(expected_videos) - page_size * (i - 1))
        )


def test_videos_default_ordering(mocker, logged_in_apiclient):
    """Verify that by default results are returned in the created_at descending order"""
    mocker.patch("ui.utils.get_keycloak_client")
    VideoSetPagination.page_size = 5
    client, user = logged_in_apiclient
    collection = CollectionFactory(owner=user)
    VideoFactory.create_batch(10, collection=collection)
    url = reverse("models-api:video-list")
    p1_response = client.get(f"{url}?page=1")
    assert len(p1_response.data["results"]) == 5
    for i in range(4):
        current_video_date = p1_response.data["results"][i]["created_at"]
        next_video_date = p1_response.data["results"][i + 1]["created_at"]
        assert current_video_date >= next_video_date

    p2_response = client.get(f"{url}?page=2")
    last_entry_data = p1_response.data["results"][-1]["created_at"]
    first_entry_data = p2_response.data["results"][0]["created_at"]
    assert last_entry_data >= first_entry_data
    for i in range(4):
        current_video_date = p2_response.data["results"][i]["created_at"]
        next_video_date = p2_response.data["results"][i + 1]["created_at"]
        assert current_video_date >= next_video_date


@pytest.mark.parametrize("field", ["created_at", "title"])
def test_videos_ordering(mocker, logged_in_apiclient, field):
    """Verify that results are returned in the appropriate order"""
    mocker.patch("ui.utils.get_keycloak_client")
    VideoSetPagination.page_size = 5
    client, user = logged_in_apiclient
    collection = CollectionFactory(owner=user)
    VideoFactory.create_batch(10, collection=collection)
    url = reverse("models-api:video-list")
    p1_response = client.get(f"{url}?page=1&ordering={field}")
    assert len(p1_response.data["results"]) == 5
    for i in range(4):
        assert (
            p1_response.data["results"][i][field].lower()
            <= p1_response.data["results"][i + 1][field].lower()
        )
    p2_response = client.get(f"{url}?page=2&ordering={field}")
    assert (
        p1_response.data["results"][-1][field].lower()
        <= p2_response.data["results"][0][field].lower()
    )
    for i in range(4):
        assert (
            p2_response.data["results"][i][field].lower()
            <= p2_response.data["results"][i + 1][field].lower()
        )


def test_collection_pagination(mocker, logged_in_apiclient):
    """
    Verify that the correct number of collections is returned per page
    """
    mocker.patch("ui.utils.get_keycloak_client")
    page_size = 8
    CollectionSetPagination.page_size = page_size
    client, user = logged_in_apiclient
    collections = CollectionFactory.create_batch(20, owner=user)
    url = reverse("models-api:collection-list")
    result = client.get(url)
    assert len(result.data["results"]) == min(page_size, len(collections))
    for i in range(1, 3):
        paged_url = url + f"?page={i}"
        result = client.get(paged_url)
        assert len(result.data["results"]) == min(
            page_size, max(0, len(collections) - page_size * (i - 1))
        )


@pytest.mark.parametrize("field", ["created_at", "title"])
def test_collection_ordering(mocker, logged_in_apiclient, field):
    """Verify that results are returned in the appropriate order"""
    mocker.patch("ui.utils.get_keycloak_client")
    CollectionSetPagination.page_size = 5
    client, user = logged_in_apiclient
    CollectionFactory.create_batch(10, owner=user)
    url = reverse("models-api:collection-list")
    p1_response = client.get(f"{url}?page=1&ordering={field}")
    assert len(p1_response.data["results"]) == 5
    for i in range(4):
        assert (
            p1_response.data["results"][i][field].lower()
            <= p1_response.data["results"][i + 1][field].lower()
        )
    p2_response = client.get(f"{url}?page=2&ordering={field}")
    assert (
        p1_response.data["results"][-1][field].lower()
        <= p2_response.data["results"][0][field].lower()
    )
    for i in range(4):
        assert (
            p2_response.data["results"][i][field].lower()
            <= p2_response.data["results"][i + 1][field].lower()
        )


def test_help_for_anonymous_user(mock_user_groups):
    """Test help page for anonymous user"""
    request = RequestFactory()
    request.method = "GET"
    request.user = AnonymousUser()
    response = HelpPageView.as_view()(request)
    assert response.status_code == status.HTTP_200_OK


def test_terms_of_service_for_anonymous_user(mock_user_groups):
    """Test help page for anonymous user"""
    request = RequestFactory()
    request.method = "GET"
    request.user = AnonymousUser()
    response = TermsOfServicePageView.as_view()(request)
    assert response.status_code == status.HTTP_200_OK


@pytest.mark.parametrize(
    "url",
    [
        reverse("member-lists", kwargs={"username_or_email": "test_user"}),
        reverse("list-members", kwargs={"list_name": "test_name"}),
    ],
)
def test_keycloak_group_views_permission(logged_in_apiclient, mocker, url):
    """
    Tests that only authenticated users with admin permissions can call KeycloakGroupsForUser and UsersForKeycloakGroup
    """
    mocker.patch("ui.views.list_members", return_value=[])

    client, user = logged_in_apiclient
    client.logout()

    # call with anonymous user
    assert client.get(url).status_code == status.HTTP_403_FORBIDDEN
    # call with another user not on admin list
    client.force_login(user)
    assert client.get(url).status_code == status.HTTP_403_FORBIDDEN
    # call with user on admin list
    user.is_staff = True
    user.save()
    client.force_login(user)
    assert client.get(url).status_code == status.HTTP_200_OK


def test_keycloak_group_users(logged_in_apiclient, mocker):
    """Test that UsersForKeycloakGroup returns list of users for a given group name"""
    client, user = logged_in_apiclient
    user.is_staff = True
    user.save()
    client.force_login(user)
    mocker.patch("ui.views.list_members", return_value=["fakeuser1", "fakeuser2"])
    url = reverse("list-members", kwargs={"list_name": "Test-list_name.1"})
    expected = {"users": ["fakeuser1", "fakeuser2"]}
    response = client.get(url)

    assert response.status_code == status.HTTP_200_OK
    assert expected == response.data


def test_users_keycloak_group(logged_in_apiclient, mocker):
    """Test that KeycloakGroupsForUser returns groups for a given username or email."""
    client, user = logged_in_apiclient
    user.is_staff = True
    user.save()
    client.force_login(user)
    group_names = ["test_keycloak_group01", "test_keycloak_group02"]
    mocker.patch("ui.views.query_lists", return_value=group_names)

    username_or_email = [
        user.username,
        user.email,
        UserFactory(email="user-name.1@mit.edu").email,
    ]

    for arg in username_or_email:
        url = reverse("member-lists", kwargs={"username_or_email": arg})
        expected = {"user_lists": group_names}

        response = client.get(url)

        assert response.status_code == status.HTTP_200_OK
        assert expected == response.data


@pytest.mark.parametrize(
    "test_case",
    [
        {
            "is_authenticated": False,
            "request_data": lambda: {"collection_id": 1},
            "description": "Test that the sync endpoint requires authentication",
        },
        {
            "is_authenticated": True,
            "request_data": lambda: {"collection_id": CollectionFactory.create().key},
            "description": "Test that the sync endpoint requires permission to manage the collection",
        },
    ],
)
def test_sync_collection_videos_with_edx_auth(logged_in_apiclient, test_case):
    """Test authentication and permission requirements for the sync endpoint"""
    client, _ = logged_in_apiclient
    if not test_case["is_authenticated"]:
        client.logout()

    url = reverse("sync-collection-videos-with-edx")
    response = client.post(url, test_case["request_data"](), format="json")
    assert response.status_code == status.HTTP_403_FORBIDDEN


def test_sync_collection_videos_with_edx_no_collection_id(
    superuser_logged_in_apiclient,
):
    """Test that the sync endpoint requires a collection_id"""
    client, _ = superuser_logged_in_apiclient
    url = reverse("sync-collection-videos-with-edx")
    response = client.post(url, {}, format="json")
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "collection_id is required" in response.data["error"]


def test_sync_collection_videos_with_edx_collection_not_found(
    superuser_logged_in_apiclient,
):
    """Test that the sync endpoint returns 404 for non-existent collection"""
    client, _ = superuser_logged_in_apiclient
    url = reverse("sync-collection-videos-with-edx")
    response = client.post(url, {"collection_id": 99999}, format="json")
    assert response.status_code == status.HTTP_404_NOT_FOUND


@pytest.mark.parametrize(
    "test_case",
    [
        {
            "edx_course_id": None,
            "error_message": "Collection does not have an edX course ID configured",
        },
        {
            "edx_course_id": "course-v1:test",
            "error_message": "Collection does not have any edX endpoints configured",
        },
    ],
)
def test_sync_collection_videos_with_edx_validation(
    superuser_logged_in_apiclient, test_case
):
    """Test that the collection needs proper configuration for edX sync"""
    client, user = superuser_logged_in_apiclient
    collection = CollectionFactory.create(
        owner=user, edx_course_id=test_case["edx_course_id"]
    )
    url = reverse("sync-collection-videos-with-edx")
    response = client.post(url, {"collection_id": collection.key}, format="json")
    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert test_case["error_message"] in response.data["error"]


def test_sync_collection_videos_with_edx_success(superuser_logged_in_apiclient, mocker):
    """Test that a successful request returns a 202 response and starts the celery task"""
    client, user = superuser_logged_in_apiclient
    collection = CollectionFactory.create(owner=user, edx_course_id="course-v1:test")

    # Create a mock for the RelatedManager
    mock_related_manager = mocker.MagicMock()
    mock_related_manager.exists.return_value = True

    # Patch the property to return our mock
    mocker.patch.object(
        collection.__class__,
        "edx_endpoints",
        new_callable=mocker.PropertyMock,
        return_value=mock_related_manager,
    )

    mock_task = mocker.patch("ui.views.post_collection_videos_to_edx")
    mock_task.delay.return_value = mocker.MagicMock(id="mock-task-id")

    # Mock to ensure we have some videos to sync
    mocker.patch(
        "ui.models.Video.objects.filter",
        return_value=mocker.MagicMock(
            values_list=mocker.MagicMock(return_value=["video1", "video2"])
        ),
    )

    url = reverse("sync-collection-videos-with-edx")
    response = client.post(url, {"collection_id": collection.key}, format="json")
    assert response.status_code == status.HTTP_202_ACCEPTED
    assert (
        response.data["message"]
        == f"Syncing videos from collection '{collection.title}' with edX"
    )
    assert response.data["task_id"] == "mock-task-id"
    assert response.data["collection_id"] == str(collection.key)
    mock_task.delay.assert_called_once_with(["video1", "video2"])


@pytest.mark.parametrize(
    "is_admin,collection_key_type,expected_status,expected_owner_included",
    [
        (True, None, status.HTTP_200_OK, False),
        (True, "valid", status.HTTP_200_OK, True),
        (True, "invalid", status.HTTP_400_BAD_REQUEST, False),
        (True, "non-existent", status.HTTP_400_BAD_REQUEST, False),
        (False, None, status.HTTP_403_FORBIDDEN, False),
    ],
)
def test_potential_owners_api(
    client, is_admin, collection_key_type, expected_status, expected_owner_included
):
    # Setup users and group
    can_be_owner_group, _ = Group.objects.get_or_create(name="can_be_collection_owner")
    owner = UserFactory(username="owner_user")
    can_be_owner = UserFactory(username="can_be_owner_user")
    can_be_owner.groups.add(can_be_owner_group)
    UserFactory(is_superuser=True, username="super_user")

    # Setup admin user
    if is_admin:
        admin_user = UserFactory(is_staff=True, is_superuser=True)
        client.force_login(admin_user)
    else:
        user = UserFactory()
        client.force_login(user)

    # Setup collection if needed
    params = {}
    if collection_key_type == "valid":
        collection = CollectionFactory(owner=owner)
        params["collection_key"] = collection.key
    elif collection_key_type == "invalid":
        params["collection_key"] = "invalid_key"
    elif collection_key_type == "non-existent":
        bad_key = "00000000000000000000000000000000"
        params["collection_key"] = bad_key

    url = reverse("potential-collection-owners")
    response = client.get(url, params)
    assert response.status_code == expected_status

    if expected_status == status.HTTP_200_OK:
        usernames = [u["username"] for u in response.data["users"]]
        assert "can_be_owner_user" in usernames
        assert "super_user" in usernames
        if expected_owner_included:
            assert "owner_user" in usernames
        else:
            assert "owner_user" not in usernames
    elif expected_status == status.HTTP_400_BAD_REQUEST:
        if collection_key_type == "invalid":
            assert "Invalid collection key format" in response.data["error"]
        elif collection_key_type == "missing":
            assert (
                f"Collection with this key {bad_key} does not exists"
                in response.data["error"]
            )


# ---------------------------------------------------------------------------
# VideoViewSet.upload_thumbnail tests
# ---------------------------------------------------------------------------
def _make_image_file(size=(1280, 720), fmt="JPEG", name="thumb.jpg", exif=None):
    """Return an in-memory image SimpleUploadedFile of the given (width, height)."""
    buf = io.BytesIO()
    save_kwargs = {"exif": exif} if exif is not None else {}
    Image.new("RGB", size, color=(255, 0, 0)).save(buf, format=fmt, **save_kwargs)
    content_type = "image/png" if fmt == "PNG" else "image/jpeg"
    return SimpleUploadedFile(name, buf.getvalue(), content_type=content_type)


def _make_jpeg_file(name="thumb.jpg"):
    """Return an in-memory 16:9 JPEG SimpleUploadedFile that meets the thumbnail requirements."""
    return _make_image_file(name=name)


def test_upload_thumbnail_replaces_existing(mocker, logged_in_apiclient):
    """
    When a VideoThumbnail already exists, upload_thumbnail should call
    replace_thumbnail_in_s3 and return HTTP 200 with the updated video data.
    """
    mocker.patch("ui.utils.get_keycloak_client")
    mock_replace = mocker.patch("ui.views.cloudapi.replace_thumbnail_in_s3")

    client, user = logged_in_apiclient
    video = VideoFactory(collection=CollectionFactory(owner=user))
    thumbnail = VideoThumbnailFactory(video=video)

    url = reverse("models-api:video-upload-thumbnail", kwargs={"key": video.hexkey})
    response = client.patch(
        url,
        {"thumbnail": _make_jpeg_file()},
        format="multipart",
    )

    assert response.status_code == status.HTTP_200_OK
    mock_replace.assert_called_once_with(thumbnail, mocker.ANY)


def test_upload_thumbnail_creates_new(mocker, logged_in_apiclient):
    """
    When no VideoThumbnail exists yet, upload_thumbnail should call
    create_thumbnail_in_s3 and return HTTP 201.
    """
    mocker.patch("ui.utils.get_keycloak_client")
    mock_create = mocker.patch("ui.views.cloudapi.create_thumbnail_in_s3")

    client, user = logged_in_apiclient
    video = VideoFactory(collection=CollectionFactory(owner=user))
    # No VideoThumbnail created — videothumbnail_set is empty

    url = reverse("models-api:video-upload-thumbnail", kwargs={"key": video.hexkey})
    response = client.patch(
        url,
        {"thumbnail": _make_jpeg_file()},
        format="multipart",
    )

    assert response.status_code == status.HTTP_201_CREATED
    mock_create.assert_called_once_with(video, mocker.ANY)


def test_upload_thumbnail_no_file(mocker, logged_in_apiclient):
    """
    When no thumbnail file is included in the request, the view should
    return HTTP 400 with an appropriate error message.
    """
    mocker.patch("ui.utils.get_keycloak_client")
    client, user = logged_in_apiclient
    video = VideoFactory(collection=CollectionFactory(owner=user))

    url = reverse("models-api:video-upload-thumbnail", kwargs={"key": video.hexkey})
    response = client.patch(url, {}, format="multipart")

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "No thumbnail file provided" in response.data["error"]


def test_upload_thumbnail_wrong_content_type(mocker, logged_in_apiclient):
    """
    When the uploaded file is not a JPEG or PNG, the view should return HTTP 400.
    """
    mocker.patch("ui.utils.get_keycloak_client")
    client, user = logged_in_apiclient
    video = VideoFactory(collection=CollectionFactory(owner=user))

    gif_file = SimpleUploadedFile("thumb.gif", b"gifdata", content_type="image/gif")
    url = reverse("models-api:video-upload-thumbnail", kwargs={"key": video.hexkey})
    response = client.patch(
        url,
        {"thumbnail": gif_file},
        format="multipart",
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "Only JPEG and PNG" in response.data["error"]


@override_settings(THUMBNAIL_UPLOAD_MAX_SIZE=100)
def test_upload_thumbnail_too_large(mocker, logged_in_apiclient):
    """
    When the uploaded file exceeds THUMBNAIL_UPLOAD_MAX_SIZE the view should
    return HTTP 413.
    """
    mocker.patch("ui.utils.get_keycloak_client")
    client, user = logged_in_apiclient
    video = VideoFactory(collection=CollectionFactory(owner=user))

    big_file = SimpleUploadedFile("thumb.jpg", b"x" * 101, content_type="image/jpeg")
    url = reverse("models-api:video-upload-thumbnail", kwargs={"key": video.hexkey})
    response = client.patch(url, {"thumbnail": big_file}, format="multipart")

    assert response.status_code == status.HTTP_413_REQUEST_ENTITY_TOO_LARGE
    assert "too large" in response.data["error"]
    assert "100 bytes" in response.data["error"]


def test_upload_thumbnail_accepts_png(mocker, logged_in_apiclient):
    """
    PNG images should be accepted and forwarded to the cloud API.
    """
    mocker.patch("ui.utils.get_keycloak_client")
    mock_replace = mocker.patch("ui.views.cloudapi.replace_thumbnail_in_s3")

    client, user = logged_in_apiclient
    video = VideoFactory(collection=CollectionFactory(owner=user))
    VideoThumbnailFactory(video=video)

    png_file = _make_image_file(fmt="PNG", name="thumb.png")
    url = reverse("models-api:video-upload-thumbnail", kwargs={"key": video.hexkey})
    response = client.patch(
        url,
        {"thumbnail": png_file},
        format="multipart",
    )

    assert response.status_code == status.HTTP_200_OK
    mock_replace.assert_called_once()


def test_upload_thumbnail_unauthenticated():
    """
    Unauthenticated requests to upload_thumbnail should be rejected.
    The viewset filters out non-public videos for anonymous users via
    all_viewable(), so get_object() raises 404 before a 403 can be emitted.
    This intentionally avoids leaking whether a video key exists.
    """
    from rest_framework.test import APIClient

    video = VideoFactory()
    url = reverse("models-api:video-upload-thumbnail", kwargs={"key": video.hexkey})
    response = APIClient().patch(
        url,
        {"thumbnail": _make_jpeg_file()},
        format="multipart",
    )

    assert response.status_code == status.HTTP_404_NOT_FOUND


def test_upload_thumbnail_corrupt_file_returns_400(mocker, logged_in_apiclient):
    """
    When the cloud API raises ValueError (e.g. corrupt/undecodable image),
    the view should return HTTP 400 with the error message rather than a 500.
    """
    mocker.patch("ui.utils.get_keycloak_client")
    mocker.patch(
        "ui.views.cloudapi.replace_thumbnail_in_s3",
        side_effect=ValueError("Could not decode image: cannot identify image file"),
    )

    client, user = logged_in_apiclient
    video = VideoFactory(collection=CollectionFactory(owner=user))
    VideoThumbnailFactory(video=video)

    corrupt_file = SimpleUploadedFile(
        "thumb.jpg", b"not-an-image", content_type="image/jpeg"
    )
    url = reverse("models-api:video-upload-thumbnail", kwargs={"key": video.hexkey})
    response = client.patch(
        url,
        {"thumbnail": corrupt_file},
        format="multipart",
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "Invalid thumbnail data provided" in response.data["error"]


@pytest.mark.parametrize(
    "size,uploaded_size",
    [
        ((1600, 1200), "1600x1200"),  # 4:3, larger than the 1280x720 OVS stores
        ((1280, 615), "1280x615"),  # wider than 16:9
        ((480, 270), "480x270"),  # 16:9 but below the 640x360 minimum
    ],
)
def test_upload_thumbnail_rejects_wrong_dimensions(
    mocker, logged_in_apiclient, size, uploaded_size
):
    """
    Thumbnails must be 16:9 and at least 640x360 so they can be shown in edX. Anything else
    is rejected with a message that names the requirement and the size of the upload, as the
    upload dialog does, not the size OVS would scale it to.
    """
    mocker.patch("ui.utils.get_keycloak_client")
    mock_replace = mocker.patch("ui.views.cloudapi.replace_thumbnail_in_s3")

    client, user = logged_in_apiclient
    video = VideoFactory(collection=CollectionFactory(owner=user))
    VideoThumbnailFactory(video=video)

    url = reverse("models-api:video-upload-thumbnail", kwargs={"key": video.hexkey})
    response = client.patch(
        url, {"thumbnail": _make_image_file(size=size)}, format="multipart"
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "16:9" in response.data["error"]
    assert "640x360" in response.data["error"]
    assert f"This image is {uploaded_size}." in response.data["error"]
    mock_replace.assert_not_called()


def test_upload_thumbnail_rejects_file_below_edx_minimum_size(
    mocker, logged_in_apiclient
):
    """edX rejects video images under 2 KB, so OVS rejects them at upload with the reason"""
    mocker.patch("ui.utils.get_keycloak_client")
    mock_replace = mocker.patch("ui.views.cloudapi.replace_thumbnail_in_s3")

    client, user = logged_in_apiclient
    video = VideoFactory(collection=CollectionFactory(owner=user))
    VideoThumbnailFactory(video=video)

    buf = io.BytesIO()
    Image.new("RGB", (640, 360), color=(255, 0, 0)).save(
        buf, format="JPEG", optimize=True
    )
    tiny_file = SimpleUploadedFile(
        "tiny.jpg", buf.getvalue(), content_type="image/jpeg"
    )
    assert tiny_file.size < 2048
    url = reverse("models-api:video-upload-thumbnail", kwargs={"key": video.hexkey})
    response = client.patch(url, {"thumbnail": tiny_file}, format="multipart")

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    assert "2 KB" in response.data["error"]
    mock_replace.assert_not_called()


def test_upload_thumbnail_checks_dimensions_after_exif_rotation(
    mocker, logged_in_apiclient
):
    """A 16:9 photo whose EXIF orientation turns it portrait is checked as it will be displayed"""
    mocker.patch("ui.utils.get_keycloak_client")
    mock_replace = mocker.patch("ui.views.cloudapi.replace_thumbnail_in_s3")

    client, user = logged_in_apiclient
    video = VideoFactory(collection=CollectionFactory(owner=user))
    VideoThumbnailFactory(video=video)

    exif = Image.Exif()
    exif[0x0112] = 6  # Orientation: rotate 90 degrees for display
    url = reverse("models-api:video-upload-thumbnail", kwargs={"key": video.hexkey})
    response = client.patch(
        url,
        {"thumbnail": _make_image_file(size=(1280, 720), exif=exif)},
        format="multipart",
    )

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    # reported as displayed (720x1280), not as stored after scaling down to fit 1280x720
    assert "This image is 720x1280." in response.data["error"]
    mock_replace.assert_not_called()


def test_upload_thumbnail_checks_size_of_converted_image(mocker, logged_in_apiclient):
    """
    The 2 KB edX minimum applies to the JPEG OVS stores and pushes, not the upload: a small PNG
    that converts to a JPEG over 2 KB is accepted, and the converted image is what gets stored.
    """
    mocker.patch("ui.utils.get_keycloak_client")
    mock_replace = mocker.patch("ui.views.cloudapi.replace_thumbnail_in_s3")

    client, user = logged_in_apiclient
    video = VideoFactory(collection=CollectionFactory(owner=user))
    thumbnail = VideoThumbnailFactory(video=video)

    png_file = _make_image_file(size=(640, 360), fmt="PNG", name="thumb.png")
    assert png_file.size < 2048
    url = reverse("models-api:video-upload-thumbnail", kwargs={"key": video.hexkey})
    response = client.patch(url, {"thumbnail": png_file}, format="multipart")

    assert response.status_code == status.HTTP_200_OK
    stored = mock_replace.call_args[0][1].getvalue()
    assert stored.startswith(b"\xff\xd8")
    assert len(stored) >= 2048
    mock_replace.assert_called_once_with(thumbnail, mocker.ANY)


@pytest.mark.parametrize(
    "size,stored_size",
    [((1080, 1920), (720, 1280)), ((720, 1280), (720, 1280)), ((540, 960), (540, 960))],
)
def test_upload_thumbnail_accepts_portrait_for_shorts(
    mocker, logged_in_apiclient, size, stored_size
):
    """
    Shorts are portrait, so their thumbnails are not held to edX's 16:9 rule, and they are
    capped at 720x1280 rather than squeezed into the 1280x720 landscape limit.
    """
    mocker.patch("ui.utils.get_keycloak_client")
    mock_replace = mocker.patch("ui.views.cloudapi.replace_thumbnail_in_s3")

    client, user = logged_in_apiclient
    video = VideoFactory(collection=CollectionFactory(owner=user, for_shorts=True))
    VideoThumbnailFactory(video=video)

    url = reverse("models-api:video-upload-thumbnail", kwargs={"key": video.hexkey})
    response = client.patch(
        url, {"thumbnail": _make_image_file(size=size)}, format="multipart"
    )

    assert response.status_code == status.HTTP_200_OK
    mock_replace.assert_called_once()
    stored = mock_replace.call_args[0][1]
    stored.seek(0)
    with Image.open(stored) as image:
        assert image.size == stored_size


@pytest.mark.parametrize("has_thumbnail", [True, False])
@pytest.mark.parametrize(
    "for_shorts,size,stored_size",
    [(True, (1080, 1920), (720, 1280)), (False, (1920, 1080), (1280, 720))],
)
@mock_aws
def test_upload_thumbnail_size_stored_in_s3(
    mocker, settings, logged_in_apiclient, for_shorts, size, stored_size, has_thumbnail
):
    """
    The image that reaches S3 is capped once, at the limit for the video's collection, whether
    it replaces a thumbnail or is the video's first one.
    """
    mocker.patch("ui.utils.get_keycloak_client")
    s3 = boto3.client("s3", region_name="us-east-1")
    s3.create_bucket(Bucket=settings.VIDEO_S3_THUMBNAIL_BUCKET)

    client, user = logged_in_apiclient
    video = VideoFactory(
        collection=CollectionFactory(owner=user, for_shorts=for_shorts)
    )
    if has_thumbnail:
        VideoThumbnailFactory(
            video=video, bucket_name=settings.VIDEO_S3_THUMBNAIL_BUCKET
        )

    url = reverse("models-api:video-upload-thumbnail", kwargs={"key": video.hexkey})
    response = client.patch(
        url, {"thumbnail": _make_image_file(size=size)}, format="multipart"
    )

    assert response.status_code == (
        status.HTTP_200_OK if has_thumbnail else status.HTTP_201_CREATED
    )
    thumbnail = video.videothumbnail_set.get()
    stored = s3.get_object(Bucket=thumbnail.bucket_name, Key=thumbnail.s3_object_key)
    with Image.open(io.BytesIO(stored["Body"].read())) as image:
        assert image.size == stored_size
    assert (thumbnail.max_width, thumbnail.max_height) == stored_size


def test_upload_thumbnail_caps_landscape_at_1280x720(mocker, logged_in_apiclient):
    """Outside Shorts, an upload larger than 1280x720 is still scaled down to fit it"""
    mocker.patch("ui.utils.get_keycloak_client")
    mock_replace = mocker.patch("ui.views.cloudapi.replace_thumbnail_in_s3")

    client, user = logged_in_apiclient
    video = VideoFactory(collection=CollectionFactory(owner=user))
    VideoThumbnailFactory(video=video)

    url = reverse("models-api:video-upload-thumbnail", kwargs={"key": video.hexkey})
    response = client.patch(
        url, {"thumbnail": _make_image_file(size=(1920, 1080))}, format="multipart"
    )

    assert response.status_code == status.HTTP_200_OK
    stored = mock_replace.call_args[0][1]
    stored.seek(0)
    with Image.open(stored) as image:
        assert image.size == (1280, 720)


@pytest.mark.parametrize(
    "video_status,edx_course_id,should_queue",
    [
        (VideoStatus.COMPLETE, "course-v1:abc", True),
        (VideoStatus.COMPLETE, None, False),
        (VideoStatus.TRANSCODING, "course-v1:abc", False),
    ],
)
def test_upload_thumbnail_queues_edx_push(
    mocker, logged_in_apiclient, video_status, edx_course_id, should_queue
):
    """
    A successful thumbnail upload should push the new thumbnail to edX, but only for
    COMPLETE videos in a collection that has an edX course ID.
    """
    mocker.patch("ui.utils.get_keycloak_client")
    mocker.patch("ui.views.cloudapi.replace_thumbnail_in_s3")
    mock_task = mocker.patch("ui.views.post_video_thumbnail_to_edx")

    client, user = logged_in_apiclient
    with factory.django.mute_signals(signals.post_save):
        video = VideoFactory(
            status=video_status,
            collection=CollectionFactory(owner=user, edx_course_id=edx_course_id),
        )
    VideoThumbnailFactory(video=video)

    url = reverse("models-api:video-upload-thumbnail", kwargs={"key": video.hexkey})
    response = client.patch(url, {"thumbnail": _make_jpeg_file()}, format="multipart")

    assert response.status_code == status.HTTP_200_OK
    if should_queue:
        mock_task.delay.assert_called_once_with(video.id)
    else:
        mock_task.delay.assert_not_called()


def test_upload_thumbnail_failure_does_not_queue_edx_push(mocker, logged_in_apiclient):
    """A rejected thumbnail upload should not push anything to edX"""
    mocker.patch("ui.utils.get_keycloak_client")
    mocker.patch(
        "ui.views.cloudapi.replace_thumbnail_in_s3",
        side_effect=ValueError("Could not decode image"),
    )
    mock_task = mocker.patch("ui.views.post_video_thumbnail_to_edx")

    client, user = logged_in_apiclient
    with factory.django.mute_signals(signals.post_save):
        video = VideoFactory(
            status=VideoStatus.COMPLETE,
            collection=CollectionFactory(owner=user, edx_course_id="course-v1:abc"),
        )
    VideoThumbnailFactory(video=video)

    url = reverse("models-api:video-upload-thumbnail", kwargs={"key": video.hexkey})
    response = client.patch(url, {"thumbnail": _make_jpeg_file()}, format="multipart")

    assert response.status_code == status.HTTP_400_BAD_REQUEST
    mock_task.delay.assert_not_called()


# ---------------------------------------------------------------------------
# Public Video API tests  (GET /api/v0/public/videos/)
# ---------------------------------------------------------------------------

PUBLIC_VIDEO_URL = "public-video-list"


def test_public_video_list_returns_only_public_videos(apiclient):
    """
    Only videos with is_public=True should be returned by default.
    Non-public videos are excluded regardless of collection flags.
    """
    collection = CollectionFactory()
    public_video = VideoFactory(collection=collection, is_public=True)
    VideoFactory(collection=collection, is_public=False)  # excluded

    url = reverse(PUBLIC_VIDEO_URL)
    resp = apiclient.get(url)

    assert resp.status_code == status.HTTP_200_OK
    keys = {v["key"] for v in resp.data["results"]}
    assert keys == {public_video.hexkey}


def test_public_video_list_response_shape(apiclient):
    """
    Response items must contain video fields and an embedded collection object.
    """
    collection = CollectionFactory(
        is_public=True, stream_source=StreamSource.CLOUDFRONT
    )
    video = VideoFactory(
        collection=collection,
        is_public=True,
        cta_link="https://example.com",
        duration=120.5,
    )
    hls_file = VideoFileFactory(video=video, hls=True)
    VideoFileFactory(
        video=video, s3_object_key=f"{video.hexkey}/original.mp4"
    )  # original – should NOT appear in sources
    VideoThumbnailFactory(video=video)
    VideoSubtitleFactory(video=video)

    url = reverse(PUBLIC_VIDEO_URL)
    resp = apiclient.get(url)

    assert resp.status_code == status.HTTP_200_OK
    assert resp.data["count"] == 1
    item = resp.data["results"][0]

    # Top-level video fields
    for field in (
        "key",
        "title",
        "description",
        "status",
        "is_public",
        "youtube_id",
        "sources",
        "cta_link",
        "duration",
        "multiangle",
        "videothumbnail_set",
        "videosubtitle_set",
        "collection",
    ):
        assert field in item, f"Missing field: {field}"

    assert item["key"] == video.hexkey
    assert item["cta_link"] == "https://example.com"
    assert item["duration"] == 120.5

    # Embedded collection fields
    coll = item["collection"]
    for field in (
        "key",
        "title",
        "description",
        "is_public",
        "stream_source",
        "for_shorts",
    ):
        assert field in coll, f"Missing collection field: {field}"
    assert coll["key"] == collection.hexkey
    assert coll["stream_source"] == StreamSource.CLOUDFRONT

    # sources must contain only the HLS file
    assert len(item["sources"]) == 1
    assert item["sources"][0]["type"] == "application/x-mpegURL"
    assert item["sources"][0]["label"] == EncodingNames.HLS
    assert hls_file.cloudfront_url in item["sources"][0]["src"]


def test_public_video_list_filter_by_title(apiclient):
    """
    ?title= filters case-insensitively on video title.
    """
    collection = CollectionFactory(include_in_learn=True)
    match = VideoFactory(collection=collection, is_public=True, title="Alpha Video")
    VideoFactory(collection=collection, is_public=True, title="Beta Video")

    url = reverse(PUBLIC_VIDEO_URL)
    resp = apiclient.get(url, {"title": "alpha"})

    assert resp.status_code == status.HTTP_200_OK
    assert resp.data["count"] == 1
    assert resp.data["results"][0]["key"] == match.hexkey


def test_public_video_list_filter_by_collection(apiclient):
    """
    ?collection=<uuid> returns only videos from that collection.
    """
    target_collection = CollectionFactory(include_in_learn=True)
    other_collection = CollectionFactory(include_in_learn=True)
    v1 = VideoFactory(collection=target_collection, is_public=True)
    v2 = VideoFactory(collection=target_collection, is_public=True)
    VideoFactory(collection=other_collection, is_public=True)

    url = reverse(PUBLIC_VIDEO_URL)
    resp = apiclient.get(url, {"collection": str(target_collection.key)})

    assert resp.status_code == status.HTTP_200_OK
    assert resp.data["count"] == 2
    keys = {v["key"] for v in resp.data["results"]}
    assert keys == {v1.hexkey, v2.hexkey}


def test_public_video_list_filter_by_include_in_learn(apiclient):
    """
    ?include_in_learn=true narrows results to videos from collections with
    include_in_learn=True; ?include_in_learn=false returns videos from
    collections with include_in_learn=False.
    """
    learn_collection = CollectionFactory(include_in_learn=True)
    other_collection = CollectionFactory(include_in_learn=False)
    v_learn = VideoFactory(collection=learn_collection, is_public=True)
    v_other = VideoFactory(collection=other_collection, is_public=True)

    url = reverse(PUBLIC_VIDEO_URL)

    resp = apiclient.get(url, {"include_in_learn": "true"})
    assert resp.status_code == status.HTTP_200_OK
    assert resp.data["count"] == 1
    assert resp.data["results"][0]["key"] == v_learn.hexkey

    resp = apiclient.get(url, {"include_in_learn": "false"})
    assert resp.status_code == status.HTTP_200_OK
    assert resp.data["count"] == 1
    assert resp.data["results"][0]["key"] == v_other.hexkey


def test_public_video_list_filter_by_for_shorts(apiclient):
    """
    ?for_shorts=true narrows results to videos from collections with
    for_shorts=True; ?for_shorts=false returns videos from collections
    with for_shorts=False.
    """
    shorts_collection = CollectionFactory(for_shorts=True)
    other_collection = CollectionFactory(for_shorts=False)
    v_shorts = VideoFactory(collection=shorts_collection, is_public=True)
    v_other = VideoFactory(collection=other_collection, is_public=True)

    url = reverse(PUBLIC_VIDEO_URL)

    resp = apiclient.get(url, {"for_shorts": "true"})
    assert resp.status_code == status.HTTP_200_OK
    assert resp.data["count"] == 1
    assert resp.data["results"][0]["key"] == v_shorts.hexkey

    resp = apiclient.get(url, {"for_shorts": "false"})
    assert resp.status_code == status.HTTP_200_OK
    assert resp.data["count"] == 1
    assert resp.data["results"][0]["key"] == v_other.hexkey
