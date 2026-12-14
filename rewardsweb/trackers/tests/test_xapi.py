"""Testing module for :py:mod:`trackers.xapi` module."""

from datetime import datetime, timezone

import pytest
import requests
from requests_oauthlib import OAuth1

from trackers.xapi import X_API_BASE_URL, X_API_TIMEOUT, XApiClient, _parse_tweet

USER_KEYS = {
    "consumer_key": "ck",
    "consumer_secret": "cs",
    "access_token": "at",
    "access_token_secret": "ats",
}


def _client_returning(mocker, body, ok=True, **keys):
    client = XApiClient("the_token", **keys)
    response = mocker.MagicMock()
    response.ok = ok
    response.json.return_value = body
    mocker.patch.object(client.session, "request", return_value=response)
    return client, response


class TestTrackersXapiParseTweet:
    """Testing class for :func:`trackers.xapi._parse_tweet`."""

    def test_trackers_xapi_parse_tweet_all_fields(self):
        tweet = _parse_tweet(
            {
                "id": "1001",
                "text": "Hello",
                "author_id": "2002",
                "created_at": "2026-12-14T10:20:30.000Z",
                "referenced_tweets": [{"type": "replied_to", "id": "3003"}],
            }
        )
        assert tweet.id == 1001
        assert tweet.text == "Hello"
        assert tweet.author_id == 2002
        assert tweet.created_at == datetime(
            2026, 12, 14, 10, 20, 30, tzinfo=timezone.utc
        )
        assert tweet.referenced_tweets[0].id == 3003
        assert tweet.referenced_tweets[0].type == "replied_to"

    def test_trackers_xapi_parse_tweet_only_id(self):
        tweet = _parse_tweet({"id": "1001"})
        assert tweet.id == 1001
        assert tweet.text is None
        assert tweet.author_id is None
        assert tweet.created_at is None
        assert tweet.referenced_tweets is None


class TestTrackersXapiXApiClient:
    """Testing class for :class:`trackers.xapi.XApiClient`."""

    # __init__
    def test_trackers_xapi_xapiclient_init_bearer_only(self):
        client = XApiClient("the_token")
        assert client.bearer_token == "the_token"
        assert client.oauth1 is None
        assert isinstance(client.session, requests.Session)

    def test_trackers_xapi_xapiclient_init_with_user_keys(self):
        client = XApiClient("the_token", **USER_KEYS)
        assert isinstance(client.oauth1, OAuth1)
        assert client.oauth1.client.client_key == "ck"
        assert client.oauth1.client.client_secret == "cs"
        assert client.oauth1.client.resource_owner_key == "at"
        assert client.oauth1.client.resource_owner_secret == "ats"

    def test_trackers_xapi_xapiclient_oauth1_signs_request(self):
        client = XApiClient("the_token", **USER_KEYS)
        request = requests.Request(
            "POST", f"{X_API_BASE_URL}/tweets", json={"text": "x"}, auth=client.oauth1
        ).prepare()
        header = request.headers["Authorization"].decode()
        assert header.startswith("OAuth ")
        assert 'oauth_consumer_key="ck"' in header
        assert 'oauth_token="at"' in header
        assert 'oauth_signature_method="HMAC-SHA1"' in header
        assert "oauth_signature=" in header

    # _request
    def test_trackers_xapi_xapiclient_request_uses_bearer_token(self, mocker):
        client, _ = _client_returning(mocker, {"a": 1}, **USER_KEYS)
        assert client._request("GET", "some/path", params={"x": 1}) == {"a": 1}
        client.session.request.assert_called_once_with(
            "GET",
            f"{X_API_BASE_URL}/some/path",
            timeout=X_API_TIMEOUT,
            params={"x": 1},
            headers={"Authorization": "Bearer the_token"},
        )

    def test_trackers_xapi_xapiclient_request_uses_user_auth(self, mocker):
        client, _ = _client_returning(mocker, {"a": 1}, **USER_KEYS)
        client._request("POST", "tweets", user_auth=True, json={"text": "x"})
        client.session.request.assert_called_once_with(
            "POST",
            f"{X_API_BASE_URL}/tweets",
            timeout=X_API_TIMEOUT,
            json={"text": "x"},
            auth=client.oauth1,
        )

    def test_trackers_xapi_xapiclient_request_raises_with_error_text(self, mocker):
        client, response = _client_returning(mocker, {}, ok=False)
        response.status_code = 403
        response.reason = "Forbidden"
        response.text = "x" * 400
        with pytest.raises(requests.HTTPError) as exc:
            client._request("GET", "tweets/1")
        assert str(exc.value) == "403 Forbidden: " + "x" * 300
        assert exc.value.response is response
        response.json.assert_not_called()

    # create_tweet
    def test_trackers_xapi_xapiclient_create_tweet(self, mocker):
        client, _ = _client_returning(
            mocker, {"data": {"id": "77", "text": "hi"}}, **USER_KEYS
        )
        result = client.create_tweet(text="hi", in_reply_to_tweet_id=55)
        client.session.request.assert_called_once_with(
            "POST",
            f"{X_API_BASE_URL}/tweets",
            timeout=X_API_TIMEOUT,
            json={"text": "hi", "reply": {"in_reply_to_tweet_id": "55"}},
            auth=client.oauth1,
        )
        assert result.data == {"id": "77", "text": "hi"}

    def test_trackers_xapi_xapiclient_create_tweet_no_data(self, mocker):
        client, _ = _client_returning(mocker, {}, **USER_KEYS)
        assert client.create_tweet(text="hi", in_reply_to_tweet_id="55").data is None

    # get_tweet
    def test_trackers_xapi_xapiclient_get_tweet(self, mocker):
        client, _ = _client_returning(
            mocker,
            {
                "data": {"id": "1001", "text": "Hi", "author_id": "2002"},
                "includes": {"users": [{"id": "2002", "username": "alice"}]},
            },
        )
        result = client.get_tweet(
            "1001", tweet_fields=["created_at", "text"], expansions=["author_id"]
        )
        client.session.request.assert_called_once_with(
            "GET",
            f"{X_API_BASE_URL}/tweets/1001",
            timeout=X_API_TIMEOUT,
            params={"tweet.fields": "created_at,text", "expansions": "author_id"},
            headers={"Authorization": "Bearer the_token"},
        )
        assert result.data.id == 1001
        assert result.data.author_id == 2002
        assert result.includes["users"][0].id == 2002
        assert result.includes["users"][0].username == "alice"

    def test_trackers_xapi_xapiclient_get_tweet_no_data(self, mocker):
        client, _ = _client_returning(mocker, {"errors": [{"title": "Not Found"}]})
        result = client.get_tweet("1001", tweet_fields=["text"], expansions=[])
        assert result.data is None
        assert result.includes == {}

    # get_users_mentions
    def test_trackers_xapi_xapiclient_get_users_mentions(self, mocker):
        client, _ = _client_returning(
            mocker,
            {
                "data": [{"id": "1"}, {"id": "2", "text": "x"}],
                "includes": {"tweets": [{"id": "9"}]},
            },
        )
        result = client.get_users_mentions(
            "555", tweet_fields=["text"], expansions=["author_id"], max_results=20
        )
        client.session.request.assert_called_once_with(
            "GET",
            f"{X_API_BASE_URL}/users/555/mentions",
            timeout=X_API_TIMEOUT,
            params={
                "max_results": 20,
                "tweet.fields": "text",
                "expansions": "author_id",
            },
            headers={"Authorization": "Bearer the_token"},
        )
        assert [tweet.id for tweet in result.data] == [1, 2]
        assert result.includes == {"tweets": [{"id": "9"}]}
