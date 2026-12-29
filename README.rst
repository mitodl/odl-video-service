ODL Video Service
=================

|build-status| |coverage-status|

This is a video hosting platform, designed for MIT's
`Office of Digital Learning`_ (ODL). Authentication is handled through a
Keycloak realm that federates to MIT's Touchstone_ identity provider.

Installation
------------

You will need to obtain several different pieces of information
in order to get this project up and running. Secret and non-secret settings
will be stored in environment variables. In order to make it easier to get
started, you can copy ``.env.example`` to ``.env``.

Django
~~~~~~
Create a secret key for Django, and store it in the ``.env`` file as SECRET_KEY.
You can run this code to create a key:

.. code-block:: bash

    head -c 50 /dev/urandom | base64

AWS
~~~

You'll need an AWS access key ID and secret access key. Store them in the file
``.env``, like this:

.. code-block:: ini

    AWS_ACCESS_KEY_ID=foo
    AWS_SECRET_ACCESS_KEY=bar

You'll also need a CloudFront private key for generating signed URLs for
CloudFront. Store the private key file in ``.env`` in one single string
(careful with the newlines), like this:

.. code-block:: ini

    CLOUDFRONT_PRIVATE_KEY==----BEGIN RSA PRIVATE KEY-----\nMIICXAIBAAKBgQCQMjkVo9gogtb8DI2bZyFGvnnN81Q4d0crS4S9UDrxHJU/yrKg\n...

Set the key ID as the ``CLOUDFRONT_KEY_ID`` environment variable, using the
``.env`` file.

You'll also need to set three S3 bucket for storing video files, and a CloudFront
distribution that is hooked up to that S3 bucket. The files in the S3 bucket
should *not* be publicly accessible, and the CloudFront distribution should
be set up to serve private content. `(See the CloudFront documentation for
more information.)
<http://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/PrivateContent.html>`_
Set the S3 upload bucket name as the ``VIDEO_S3_BUCKET`` environment variable, the
transcode bucket name as the ``VIDEO_S3_TRANSCODE_BUCKET`` environment variable, the
thumbnail bucket name as the ``VIDEO_S3_THUMBNAIL_BUCKET`` environment variable, the
subtitle bucket name as the ``VIDEO_S3_SUBTITLE_BUCKET`` environment variable, and
set the CloudFront distribution ID as the ``VIDEO_CLOUDFRONT_DIST`` environment
variable and the CDN distribution ID as the ``VIDEO_CDN_DISTRIBUTION_ID`` environment
variable, using the ``.env`` file.

The Buckets should each have a CORS configuration that will allow for cross-origin requests,
for example:

.. code-block:: xml

    <?xml version="1.0" encoding="UTF-8"?>
    <CORSConfiguration xmlns="http://s3.amazonaws.com/doc/2006-03-01/">
    <CORSRule>
        <AllowedOrigin>video.odl.mit.edu</AllowedOrigin>
        <AllowedMethod>GET</AllowedMethod>
        <AllowedMethod>PUT</AllowedMethod>
        <AllowedMethod>POST</AllowedMethod>
        <AllowedMethod>DELETE</AllowedMethod>
        <AllowedMethod>HEAD</AllowedMethod>
        <MaxAgeSeconds>3000</MaxAgeSeconds>
        <AllowedHeader>*</AllowedHeader>
    </CORSRule>
    </CORSConfiguration>

Each of the Cloudfront origins should be configured as follows:
  - Restrict Bucket Access
  - Origin Access Identity: Use an Existing Identity
  - Your Identities: select an existing CloudFront user (create if necessary)

You also need to create cloudfront behaviors for each bucket:
  - Allowed HTTP methods: `GET, HEAD, OPTIONS`
  - Whitelist Headers: `Access-Control-Request-Headers`,`Access-Control-Request-Method`, `Origin`
  - Restrict Viewer Access: No

  - `VIDEO_S3_TRANSCODE_BUCKET` bucket:
      - Precedence: 0
      - Path pattern: `transcoded/*`
  - `VIDEO_S3_SUBTITLE_BUCKET` bucket:
      - Precedence: 1
      - Path pattern: `subtitles/*`
  - `VIDEO_S3_THUMBNAIL_BUCKET`
      - Precedence 2:
      - Path pattern: `thumbnails/*`
  - `VIDEO_S3_BUCKET`
      - Precedence 3:
      - Path pattern: `Default(*)`


You can also optionally create a public CloudFront distribution for
serving static files for the web application. If you want to do this, set the
CloudFront distribution ID as the ``STATIC_CLOUDFRONT_DIST`` environment
variable, using the ``.env`` file.

AWS MediaConvert (Video Transcoding)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

OVS uses `AWS MediaConvert`_ for video transcoding (HLS and MP4 outputs).
You will need:

1. **A MediaConvert endpoint URL** for your AWS region.  Retrieve it with the
   AWS CLI:

   .. code-block:: bash

       aws mediaconvert describe-endpoints --region <your-aws-region>

   If you do not have AWS access, ask a fellow developer for the correct value.

   Store the returned HTTPS URL as ``VIDEO_S3_TRANSCODE_ENDPOINT`` in
   ``.env``, for example::

       VIDEO_S3_TRANSCODE_ENDPOINT=https://<endpoint-id>.mediaconvert.<your-aws-region>.amazonaws.com

2. **An IAM role** that MediaConvert can assume with read access to
   ``VIDEO_S3_BUCKET`` and write access to ``VIDEO_S3_TRANSCODE_BUCKET`` and
   ``VIDEO_S3_THUMBNAIL_BUCKET``.  Set the following in ``.env``::

       AWS_ACCOUNT_ID=<your-12-digit-aws-account-id>
       AWS_ROLE_NAME=<iam-role-name-e.g.-MediaConvertRole>

   If you do not have AWS access, ask a fellow developer for the correct values.

   OVS constructs the full role ARN internally as
   ``arn:aws:iam::{AWS_ACCOUNT_ID}:role/{AWS_ROLE_NAME}``.

3. **Queue** (optional): set ``VIDEO_TRANSCODE_QUEUE`` to the name of a
   custom MediaConvert queue.  Defaults to ``Default``.

4. **Job template**: the transcoding job template is provided at
   ``config/mediaconvert.json`` in the repository.  Set::

       TRANSCODE_JOB_TEMPLATE=config/mediaconvert.json

.. _AWS MediaConvert: https://aws.amazon.com/mediaconvert/

Dropbox
~~~~~~~

Videos are added through the Dropbox Chooser (in the browser) and then downloaded
server-side into S3. Both halves use the same Dropbox app —
`create one <https://www.dropbox.com/developers/apps/create>`_ or open the existing
app.

From the app's **Settings** tab, note the **App key** and **App secret** (click
*Show*). On the app's **Permissions** tab, enable the ``sharing.read`` scope and
click **Submit**. The server uses an authenticated Dropbox API call to download
shared links, which avoids the throttling Dropbox applies to anonymous links.

Next, mint a long-lived **refresh token**. Do this while signed into Dropbox as the
account whose identity should carry the download traffic (your own account is fine;
the token keeps working until that account is removed or the token is revoked).

**1. Get an authorization code.** Open this URL (replace ``APP_KEY``), click
**Allow**, and copy the code shown on the page. ``token_access_type=offline`` is what
makes Dropbox return a refresh token; the code is single-use and expires within a
few minutes.

.. code-block:: text

    https://www.dropbox.com/oauth2/authorize?client_id=APP_KEY&response_type=code&token_access_type=offline

**2. Exchange it for a refresh token** (replace ``APP_KEY``, ``APP_SECRET``,
``AUTH_CODE``):

.. code-block:: bash

    curl https://api.dropbox.com/oauth2/token \
      -d code=AUTH_CODE \
      -d grant_type=authorization_code \
      -u APP_KEY:APP_SECRET

Copy the ``refresh_token`` field from the JSON response. Ignore the ``access_token``
it also returns — that one is short-lived and the app refreshes it automatically.

Store the values in ``.env``:

.. code-block:: ini

    DROPBOX_KEY=foo
    DROPBOX_SECRET=foo_secret
    DROPBOX_REFRESH_TOKEN=foo_refresh_token

``DROPBOX_SECRET`` and ``DROPBOX_REFRESH_TOKEN`` are secrets — never expose them to
the frontend.

Keycloak (local authentication)
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Local development uses Keycloak as the OIDC provider instead of Touchstone.
A ``keycloak`` service runs in ``docker-compose`` with a pre-configured
``ovs-local`` realm, seeded users, and an ``odl-video-app`` client. See
`README-keycloak.md`_ for the full setup walkthrough — adding the
``kc.odl.local`` entry to ``/etc/hosts``, pulling the realm public key, and
populating the ``SOCIAL_AUTH_KEYCLOAK_*`` and ``KEYCLOAK_*`` values in your
``.env``.


YouTube Integration
~~~~~~~~~~~~~~~~~~~

- Create a new project at https://console.cloud.google.com/apis/dashboard
  - Save the project ID in your ``.env`` file as ``YT_PROJECT_ID``
- Create an OAuth client ID for the project (type: ``Other``)
  - Save your client ID and client secret in your ``.env`` file (as ``YT_CLIENT_ID`` and ``YT_CLIENT_SECRET``)
- Enable the YouTube Data API v3 for your project
- Run the following Django command to generate values for ``YT_ACCESS_TOKEN`` and ``YT_REFRESH_TOKEN``:

.. code-block:: bash

    docker-compose run web python manage.py oauthtokens

- Click on the provided link, follow the prompts, and enter the verification code back in the shell.
- Save the ``YT_ACCESS_TOKEN`` and ``YT_REFRESH_TOKEN`` values to your ``.env`` file


Open edX Integration
--------------------

OVS can push video metadata to one or more `Open edX`_ instances using the
`edX Video Abstraction Layer (VAL)`_ API.  This powers the **Sync Videos
with edX** button that appears in each collection once it is configured.

Prerequisites on the edX side
~~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Each edX instance must have:

- The **edxval** (Video Abstraction Layer) Django app installed and enabled.
- An **OAuth2 application** configured for OVS with
  ``grant_type: client_credentials``, ``Client Type: Public``, and
  **Skip Authorization** checked.  Note the ``Client ID`` and
  ``Client Secret`` — you will need them below.

Encryption key
~~~~~~~~~~~~~~

EdxEndpoint credentials (``client_id`` and ``secret_key``) are stored
encrypted.  You **must** set a non-empty encryption key before creating any
records::

    FIELD_ENCRYPTION_KEY=<fernet-key>

Generate one with:

.. code-block:: bash

    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"

Creating EdxEndpoint records
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

Create one ``EdxEndpoint`` per edX instance in the Django admin at
``/admin/ui/edxendpoint/``:

- **Name** — a short label, e.g. ``mitxonline`` or ``xpro``.
- **Base URL** — root URL of the edX instance, e.g.
  ``https://courses.mitxonline.mit.edu``.
- **Client ID / Secret key** — from the OAuth2 application created above.
- **edx_video_api_path** — leave at the default ``/api/val/v0/videos/``
  unless the instance uses a custom path.
- **Studio base URL** — root URL of the instance's Studio (CMS), e.g.
  ``https://studio.example.edu``. Video thumbnails are pushed to
  ``<studio_base_url>/api/contentstore/v0/videos/images/<course_id>/<video>``
  only when this is set; if it is blank they are skipped without a log message.
  Studio must also have the ``videos.video_image_upload_enabled`` waffle switch
  on (in its Django admin). Without it Studio answers 404, OVS logs "Can not add
  video thumbnail to edX", and no thumbnail is sent.
  Only thumbnails uploaded in OVS are sent. A frame captured by transcoding
  never is, so it can't replace an image set in Studio. Thumbnails uploaded
  before OVS recorded this aren't sent until they are uploaded again.
  After setting it on an existing endpoint, press **Sync Videos with edX** on
  each linked collection to send the uploaded thumbnails of videos already in
  edX. Videos whose thumbnail was already sent are skipped.

Linking a collection to edX
~~~~~~~~~~~~~~~~~~~~~~~~~~~~

In the collection admin or settings UI, set:

- **edx_course_id** — the edX course run key, e.g.
  ``course-v1:MITxT+7.00x+3T2024``.

When ``edx_course_id`` is first saved on a collection that has no endpoint
already linked, OVS **auto-assigns** an endpoint:

- Course IDs containing ``:xpro+`` → endpoint whose ``base_url`` contains
  ``.xpro.``
- All other course IDs → endpoint whose ``base_url`` contains ``.learn.``

You can also link or unlink endpoints manually via
``/admin/ui/collectionedxendpoint/``.

Syncing videos with edX
~~~~~~~~~~~~~~~~~~~~~~~

Once a collection has an ``edx_course_id`` and at least one linked
``EdxEndpoint``, click the **Sync Videos with edX** button in the collection
view to push all ``COMPLETE`` videos.  The operation is handled
asynchronously by Celery; the UI reports the Celery task ID so you can
monitor progress.

OVS obtains a short-lived JWT token from ``<base_url>/oauth2/access_token/``
using the ``client_credentials`` grant, then POSTs each video's metadata to
``<base_url>/api/val/v0/videos/``.

Verify that the videos have been created at
``<edx-base>/admin/edxval/video/`` on the edX instance.

.. _Open edX: https://openedx.org/
.. _edX Video Abstraction Layer (VAL): https://github.com/openedx/edx-val


Thumbnail Upload Limits
-----------------------
Two environment variables control the maximum size of uploaded thumbnail images.
Both must be kept in sync so the limits are consistent across all layers:

``THUMBNAIL_UPLOAD_MAX_SIZE`` (default: ``1048576`` — 1 MB)
  Maximum allowed thumbnail file size **in bytes**. Enforced by Django before the
  image is processed. The value is also passed to the frontend as
  ``SETTINGS.thumbnail_upload_max_size`` for client-side validation.

``NGINX_CLIENT_MAX_BODY_SIZE`` (default: ``1m``)
  nginx ``client_max_body_size`` directive. Requests exceeding this limit are
  rejected by nginx with a 413 before reaching Django. Accepts standard nginx
  size strings (e.g. ``1m``, ``5m``, ``500k``).

Both variables default to **1 MB**. To raise the limit, set both together in
your ``.env`` file (or k8s/Heroku config vars):

.. code-block:: bash

    THUMBNAIL_UPLOAD_MAX_SIZE=5242880   # 5 MB in bytes
    NGINX_CLIENT_MAX_BODY_SIZE=5m       # 5 MB nginx string


Running
-------
To run the application, install Docker and `Docker Compose`_, then run:

.. code-block:: bash

    docker-compose up


Tests
-----
To run the tests, install the development dependencies and then run the test suite,
like this:

.. code-block:: bash

    ./scripts/test/test_suite.sh

.. _Office of Digital Learning: http://odl.mit.edu/
.. _Touchstone: https://ist.mit.edu/touchstone
.. _Docker Compose: https://docs.docker.com/compose/
.. _README-keycloak.md: ./README-keycloak.md

.. |build-status| image:: https://travis-ci.org/mitodl/odl-video-service.svg?branch=master&style=flat
   :target: https://travis-ci.org/mitodl/odl-video-service
   :alt: Build status
.. |coverage-status| image:: http://codecov.io/github/mitodl/odl-video-service/coverage.svg?branch=master
   :target: http://codecov.io/github/mitodl/odl-video-service?branch=master
   :alt: Test coverage


Commits
-------
Code checks run with `prek <https://prek.j178.dev/>`_, which reads
``.pre-commit-config.yaml``. The ``prek`` check runs these hooks on pull requests,
and `autofix.ci <https://autofix.ci/>`_ pushes a commit with any fixes they make.
To install the development dependencies and replace an existing pre-commit git hook:

.. code-block:: bash

    uv sync
    uv run prek install -f
    uv run prek run --all-files

To automatically install prek hooks when cloning a repo, you can run this:

.. code-block:: bash

    git config --global init.templateDir ~/.git-template
    uv run prek init-templatedir ~/.git-template
