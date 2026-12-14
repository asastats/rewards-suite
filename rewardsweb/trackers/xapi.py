"""Module containing minimal X/Twitter API v2 client."""

from datetime import datetime
from types import SimpleNamespace

import requests
from requests_oauthlib import OAuth1

X_API_BASE_URL = "https://api.twitter.com/2"
X_API_TIMEOUT = 30


def _parse_tweet(data):
    """Return tweet object from X API tweet data.

    :param data: tweet data from X API response
    :type data: dict
    :var author_id: tweet author's ID
    :type author_id: str
    :var created_at: tweet creation time in ISO 8601 format
    :type created_at: str
    :var referenced_tweets: tweets this tweet refers to
    :type referenced_tweets: list
    :return: tweet with int ids and parsed ``created_at``
    :rtype: :class:`types.SimpleNamespace`
    """
    author_id = data.get("author_id")
    created_at = data.get("created_at")
    referenced_tweets = data.get("referenced_tweets")
    return SimpleNamespace(
        id=int(data["id"]),
        text=data.get("text"),
        author_id=int(author_id) if author_id is not None else None,
        created_at=datetime.fromisoformat(created_at) if created_at else None,
        referenced_tweets=(
            [
                SimpleNamespace(id=int(ref["id"]), type=ref["type"])
                for ref in referenced_tweets
            ]
            if referenced_tweets is not None
            else None
        ),
    )


class XApiClient:
    """Minimal X API v2 client.

    Reads use the app-only bearer token, posting uses OAuth 1.0a user keys.

    :var XApiClient.bearer_token: X API app-only bearer token
    :type XApiClient.bearer_token: str
    :var XApiClient.oauth1: OAuth 1.0a signer, None without user keys
    :type XApiClient.oauth1: :class:`requests_oauthlib.OAuth1`
    :var XApiClient.session: HTTP session
    :type XApiClient.session: :class:`requests.Session`
    """

    def __init__(
        self,
        bearer_token,
        consumer_key=None,
        consumer_secret=None,
        access_token=None,
        access_token_secret=None,
    ):
        """Set credentials and create HTTP session.

        :param bearer_token: X API app-only bearer token
        :type bearer_token: str
        :param consumer_key: X API consumer (app) key
        :type consumer_key: str
        :param consumer_secret: X API consumer (app) secret
        :type consumer_secret: str
        :param access_token: X API user access token
        :type access_token: str
        :param access_token_secret: X API user access token secret
        :type access_token_secret: str
        """
        self.bearer_token = bearer_token
        self.oauth1 = (
            OAuth1(
                consumer_key,
                client_secret=consumer_secret,
                resource_owner_key=access_token,
                resource_owner_secret=access_token_secret,
            )
            if consumer_key
            else None
        )
        self.session = requests.Session()

    def _request(self, method, path, user_auth=False, **kwargs):
        """Return decoded JSON body of X API request.

        :param method: HTTP method
        :type method: str
        :param path: endpoint path below the API base URL
        :type path: str
        :param user_auth: sign with OAuth 1.0a user keys instead of bearer token
        :type user_auth: bool
        :var response: HTTP response
        :type response: :class:`requests.Response`
        :return: response body
        :rtype: dict
        :raises requests.HTTPError: for non-2xx status, with X's error text
        """
        if user_auth:
            kwargs["auth"] = self.oauth1
        else:
            kwargs["headers"] = {"Authorization": f"Bearer {self.bearer_token}"}

        response = self.session.request(
            method, f"{X_API_BASE_URL}/{path}", timeout=X_API_TIMEOUT, **kwargs
        )
        if not response.ok:
            raise requests.HTTPError(
                f"{response.status_code} {response.reason}: {response.text[:300]}",
                response=response,
            )

        return response.json()

    def _get_tweets(self, path, tweet_fields, expansions, **params):
        """Return response with tweets and includes for GET request to ``path``.

        :param path: endpoint path below the API base URL
        :type path: str
        :param tweet_fields: requested tweet fields
        :type tweet_fields: list
        :param expansions: requested expansions
        :type expansions: list
        :var body: response body
        :type body: dict
        :var data: tweet or list of tweets
        :type data: :class:`types.SimpleNamespace` or list
        :var includes: expanded objects
        :type includes: dict
        :return: object with ``data`` and ``includes``
        :rtype: :class:`types.SimpleNamespace`
        """
        params["tweet.fields"] = ",".join(tweet_fields)
        params["expansions"] = ",".join(expansions)
        body = self._request("GET", path, params=params)
        data = body.get("data")
        if isinstance(data, list):
            data = [_parse_tweet(tweet) for tweet in data]
        elif data is not None:
            data = _parse_tweet(data)

        includes = body.get("includes", {})
        if "users" in includes:
            includes["users"] = [
                SimpleNamespace(id=int(user["id"]), username=user["username"])
                for user in includes["users"]
            ]

        return SimpleNamespace(data=data, includes=includes)

    def create_tweet(self, text, in_reply_to_tweet_id):
        """Post ``text`` as reply to tweet ``in_reply_to_tweet_id``.

        :param text: reply text
        :type text: str
        :param in_reply_to_tweet_id: ID of the tweet to reply to
        :type in_reply_to_tweet_id: str
        :var body: response body
        :type body: dict
        :return: response with new tweet's ``id`` and ``text`` in ``data``
        :rtype: :class:`types.SimpleNamespace`
        """
        body = self._request(
            "POST",
            "tweets",
            user_auth=True,
            json={
                "text": text,
                "reply": {"in_reply_to_tweet_id": str(in_reply_to_tweet_id)},
            },
        )
        return SimpleNamespace(data=body.get("data"))

    def get_tweet(self, tweet_id, tweet_fields, expansions):
        """Return response with tweet ``tweet_id``.

        :param tweet_id: tweet ID
        :type tweet_id: int or str
        :param tweet_fields: requested tweet fields
        :type tweet_fields: list
        :param expansions: requested expansions
        :type expansions: list
        :return: response with tweet in ``data``
        :rtype: :class:`types.SimpleNamespace`
        """
        return self._get_tweets(f"tweets/{tweet_id}", tweet_fields, expansions)

    def get_users_mentions(self, user_id, tweet_fields, expansions, max_results):
        """Return response with latest tweets mentioning user ``user_id``.

        :param user_id: user ID
        :type user_id: str
        :param tweet_fields: requested tweet fields
        :type tweet_fields: list
        :param expansions: requested expansions
        :type expansions: list
        :param max_results: maximum number of tweets
        :type max_results: int
        :return: response with list of tweets in ``data``
        :rtype: :class:`types.SimpleNamespace`
        """
        return self._get_tweets(
            f"users/{user_id}/mentions",
            tweet_fields,
            expansions,
            max_results=max_results,
        )
