"""
Tests for youtube api
"""

import random
import string

import boto3
import pytest
from googleapiclient.errors import HttpError
from moto import mock_aws
from smart_open.s3 import open as s3_open

from cloudsync.conftest import MockHttpErrorResponse
from cloudsync.youtube import YouTubeApi, YouTubeUploadException, strip_bad_chars
from ui.constants import DescriptionFormat, VideoStatus
from ui.factories import VideoFactory, VideoFileFactory, VideoSubtitleFactory

pytestmark = pytest.mark.django_db


def test_youtube_settings(mocker, settings):
    """
    Test that Youtube object creation uses YT_* settings for credentials
    """
    settings.YT_ACCESS_TOKEN = "yt_access_token"
    settings.YT_CLIENT_ID = "yt_client_id"
    settings.YT_CLIENT_SECRET = "yt_secret"
    settings.YT_REFRESH_TOKEN = "yt_refresh"
    mock_oauth = mocker.patch("cloudsync.youtube.Credentials")
    YouTubeApi()
    mock_oauth.assert_called_with(
        settings.YT_ACCESS_TOKEN,
        refresh_token=settings.YT_REFRESH_TOKEN,
        client_id=settings.YT_CLIENT_ID,
        client_secret=settings.YT_CLIENT_SECRET,
        token_uri="https://accounts.google.com/o/oauth2/token",
    )


def test_upload_video(mocker):
    """
    Test that the upload_video task calls the YouTube API execute method
    """
    videofile = VideoFileFactory()
    youtube_id = "M6LymW_8qVk"
    video_upload_response = {
        "id": youtube_id,
        "kind": "youtube#video",
        "snippet": {"description": "Testing description", "title": "Testing123"},
        "status": {"uploadStatus": "uploaded"},
    }
    youtube_mocker = mocker.patch("cloudsync.youtube.build")
    youtube_mocker().videos.return_value.insert.return_value.next_chunk.side_effect = [
        (None, None),
        (None, video_upload_response),
    ]
    response = YouTubeApi().upload_video(videofile.video)
    assert response == video_upload_response


@mock_aws
def test_upload_video_streams_from_s3(mocker):
    """
    Test that upload_video hands YouTube the contents of the video's S3 object
    """
    content = bytes(range(256)) * 1024
    videofile = VideoFileFactory()
    s3 = boto3.client("s3", region_name="us-east-1")
    s3.create_bucket(Bucket=videofile.bucket_name)
    s3.put_object(
        Bucket=videofile.bucket_name, Key=videofile.s3_object_key, Body=content
    )
    # Undo the autouse youtube_mock patches that replace the S3 stream
    mocker.patch("cloudsync.youtube.boto3.client", return_value=s3)
    s3_open_spy = mocker.patch("cloudsync.youtube.s3_open", wraps=s3_open)
    insert = mocker.patch("cloudsync.youtube.build")().videos.return_value.insert
    uploaded = []

    def next_chunk():
        media_body = insert.call_args.kwargs["media_body"]
        uploaded.append(media_body.getbytes(0, media_body.size()))
        return None, {"id": "M6LymW_8qVk"}

    insert.return_value.next_chunk.side_effect = next_chunk
    YouTubeApi().upload_video(videofile.video)
    assert uploaded == [content]
    assert s3_open_spy.call_args.kwargs["client"] is s3


def test_upload_video_no_id(mocker):
    """
    Test that the upload_video task fails if the response contains no id
    """
    videofile = VideoFileFactory()
    youtube_mocker = mocker.patch("cloudsync.youtube.build")
    youtube_mocker().videos.return_value.insert.return_value.next_chunk.return_value = (
        None,
        {},
    )
    with pytest.raises(YouTubeUploadException):
        YouTubeApi().upload_video(videofile.video)


@pytest.mark.parametrize(
    ["error", "retryable"],
    [
        [HttpError(MockHttpErrorResponse(500), b""), True],
        [HttpError(MockHttpErrorResponse(403), b""), False],
        [OSError, True],
        [IndexError, False],
    ],
)
def test_upload_errors_retryable(mocker, error, retryable):
    """
    Test that uploads are retried 10x for retryable exceptions
    """
    youtube_mocker = mocker.patch("cloudsync.youtube.build")
    mocker.patch("cloudsync.youtube.time")
    videofile = VideoFileFactory()
    youtube_mocker().videos.return_value.insert.return_value.next_chunk.side_effect = (
        error
    )
    with pytest.raises(Exception) as exc:
        YouTubeApi().upload_video(videofile.video)
    assert str(exc.value).startswith("Retried YouTube upload 10x") == retryable


def test_upload_video_long_fields(mocker):
    """
    Test that the upload_youtube_video task truncates title and description if too long
    """
    title = "".join(random.choice(string.ascii_lowercase) for c in range(105))
    desc = "".join(random.choice(string.ascii_lowercase) for c in range(5005))
    video = VideoFactory.create(
        title=title, description=desc, is_public=True, status=VideoStatus.COMPLETE
    )
    VideoFileFactory(video=video)
    mocker.patch("cloudsync.youtube.resumable_upload")
    youtube_mocker = mocker.patch("cloudsync.youtube.build")
    mock_upload = youtube_mocker().videos.return_value.insert
    YouTubeApi().upload_video(video)
    _called_args, called_kwargs = mock_upload.call_args
    assert called_kwargs["body"]["snippet"]["title"] == title[:100]
    assert called_kwargs["body"]["snippet"]["description"] == desc[:5000]


def test_upload_caption_calls_insert(mocker):
    """
    Test that the upload_caption task calls insert_caption for a YouTube video if no caption for that language exists
    """
    subtitle = VideoSubtitleFactory()
    caption_id = "foo"
    caption_response = {"id": caption_id}
    mocker.patch("cloudsync.youtube.YouTubeApi.list_captions", return_value={})
    youtube_mocker = mocker.patch("cloudsync.youtube.build")
    youtube_mocker().captions.return_value.insert.return_value.next_chunk.return_value = (
        None,
        caption_response,
    )
    response = YouTubeApi().upload_caption(subtitle, caption_id)
    assert response == caption_response


def test_upload_caption_calls_update(mocker):
    """
    Test that the upload_caption task calls update_caption for a YouTube video if a caption for that language exists
    """
    subtitle = VideoSubtitleFactory()
    caption_id = "bar"
    caption_response = {"id": caption_id}
    mocker.patch(
        "cloudsync.youtube.YouTubeApi.list_captions", return_value={"en": caption_id}
    )
    youtube_mocker = mocker.patch("cloudsync.youtube.build")
    youtube_mocker().captions.return_value.update.return_value.next_chunk.return_value = (
        None,
        caption_response,
    )
    response = YouTubeApi().upload_caption(subtitle, caption_id)
    assert response == caption_response


def test_delete_video(mocker):
    """
    Test that the 'delete_video' method executes a YouTube API deletion request and returns the status code
    """
    youtube_mocker = mocker.patch("cloudsync.youtube.build")
    youtube_mocker().videos.return_value.delete.return_value.execute.return_value = 204
    assert YouTubeApi().delete_video("foo") == 204
    youtube_mocker().videos.return_value.delete.assert_called_with(id="foo")


def test_list_captions(mocker):
    """
    Test that the 'list_captions' method executes a YouTube API request and returns a dict with correct values
    """
    key = "en"
    value = "Srnr982VEC79QzEBGcBOL_UFmu9U2e-JgOw-EWIxJXEB5Bjltl3Yvg="
    youtube_mocker = mocker.patch("cloudsync.youtube.build")
    youtube_mocker().captions.return_value.list.return_value.execute.return_value = {
        "etag": "foo",
        "items": [
            {
                "id": value,
                "kind": "youtube#caption",
                "snippet": {
                    "audioTrackType": "unknown",
                    "language": key,
                    "lastUpdated": "2017-11-15T14:53:21.839Z",
                    "name": "English",
                    "videoId": "3h-0mkTVbRg",
                },
            }
        ],
        "kind": "youtube#captionListResponse",
    }
    assert YouTubeApi().list_captions("foo") == {key: value}
    youtube_mocker().captions.return_value.list.assert_called_once_with(
        videoId="foo", part="snippet"
    )


def test_delete_caption(mocker):
    """
    Test that the 'delete_caption' method executes a YouTube API deletion request and returns the status code
    """
    youtube_mocker = mocker.patch("cloudsync.youtube.build")
    youtube_mocker().captions.return_value.delete.return_value.execute.return_value = (
        204
    )
    assert YouTubeApi().delete_caption("foo") == 204
    youtube_mocker().captions.return_value.delete.assert_called_once_with(id="foo")


def test_video_status(mocker):
    """
    Test that the 'video_status' method returns the correct value from the API response
    """
    expected_status = "processed"
    youtube_mocker = mocker.patch("cloudsync.youtube.build")
    youtube_mocker().videos.return_value.list.return_value.execute.return_value = {
        "etag": '"ld9biNPKjAjgjV7EZ4EKeEGrhao/Lf7oS5V-Gjw0XHBBKFJRpn60z3w"',
        "items": [
            {
                "etag": '"ld9biNPKjAjgjV7EZ4EKeEGrhao/-UL82wRXbq3YJiMZuZpqCWKoq6Q"',
                "id": "wAjoqsZng_M",
                "kind": "youtube#video",
                "status": {
                    "embeddable": True,
                    "license": "youtube",
                    "privacyStatus": "unlisted",
                    "publicStatsViewable": True,
                    "uploadStatus": expected_status,
                },
            }
        ],
        "kind": "youtube#videoListResponse",
        "pageInfo": {"resultsPerPage": 1, "totalResults": 1},
    }
    assert YouTubeApi().video_status("foo") == expected_status
    youtube_mocker().videos.return_value.list.assert_called_once_with(
        id="foo", part="status"
    )


def test_strip_bad_chars():
    """
    Test that `<`,`>` characters are removed from text
    """
    assert strip_bad_chars("<OV>S>") == "OVS"


def test_upload_video_flattens_rich_text_description(mocker):
    """
    YouTube descriptions are plain text. An HTML description must be flattened
    before upload - strip_bad_chars only deletes the angle brackets, which would
    leave the tag names behind as words visible to viewers.
    """
    video = VideoFactory.create(
        title="Carbon Markets",
        description=(
            "<p>How <strong>compliance markets</strong> price emissions.</p>"
            '<p>Next steps:</p><ul><li><a href="https://learn.mit.edu/x">'
            "Continue the series</a></li></ul>"
        ),
        description_format=DescriptionFormat.HTML,
        is_public=True,
        status=VideoStatus.COMPLETE,
    )
    VideoFileFactory(video=video)
    mocker.patch("cloudsync.youtube.resumable_upload")
    youtube_mocker = mocker.patch("cloudsync.youtube.build")
    mock_upload = youtube_mocker().videos.return_value.insert
    YouTubeApi().upload_video(video)
    _called_args, called_kwargs = mock_upload.call_args
    description = called_kwargs["body"]["snippet"]["description"]

    assert "strong" not in description
    assert "href" not in description
    assert "<" not in description
    assert ">" not in description
    assert "How compliance markets price emissions." in description
    # the list still reads as a list
    assert "• Continue the series" in description


def test_upload_video_passes_a_plain_text_description_through(mocker):
    """
    A description still in plain text is uploaded as typed.

    Flattening it as HTML would read `a <b to c` as an unterminated tag and
    delete the rest of the description; strip_bad_chars removes the angle
    brackets, and that is all this value needs.
    """
    video = VideoFactory.create(
        title="Carbon Markets",
        description="Compare <b to a.\n\nSee the notes.",
        is_public=True,
        status=VideoStatus.COMPLETE,
    )
    VideoFileFactory(video=video)
    mocker.patch("cloudsync.youtube.resumable_upload")
    youtube_mocker = mocker.patch("cloudsync.youtube.build")
    mock_upload = youtube_mocker().videos.return_value.insert
    YouTubeApi().upload_video(video)
    _called_args, called_kwargs = mock_upload.call_args
    description = called_kwargs["body"]["snippet"]["description"]

    assert description == "Compare b to a.\n\nSee the notes."
