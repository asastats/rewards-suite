"""Testing module for :py:mod:`trackers.twitterapiio` module."""

import json
import logging

import pytest
import requests

from trackers.base import BaseMentionTracker
from trackers.twitterapiio import TwitterapiioTracker


@pytest.mark.django_db
class TestTrackersTwitterApiIOTracker:
    """Testing class for :class:`trackers.twitterapiio.TwitterapiioTracker`."""

    def test_trackers_twitterapiio_twitterapiiotracker_is_subclass_of_basementiontracker(
        self,
    ):
        assert issubclass(TwitterapiioTracker, BaseMentionTracker)

    # # __init__
    def test_trackers_twitterapiiotracker_init_success(
        self, mocker, twitterapiio_config
    ):
        """Test successful initialization of TwitterapiioTracker."""

        instance = TwitterapiioTracker(lambda x: None, twitterapiio_config)
        assert instance.api_key == twitterapiio_config["api_key"]
        assert instance.target_handle == twitterapiio_config["target_handle"]
        assert instance.batch_size == twitterapiio_config["batch_size"]

    # # _twitter_created_at_to_unix
    def test_trackers_twitterapiiotracker_twitter_created_at_to_unix(self):
        """Test the static method _twitter_created_at_to_unix."""
        created_at = "Sat Nov 22 04:28:58 +0000 2025"
        unix_timestamp = TwitterapiioTracker._twitter_created_at_to_unix(created_at)
        assert unix_timestamp == 1763785738

    # # _get_tweets_by_ids
    def test_trackers_twitterapiiotracker_get_tweets_by_ids_success(
        self, mocker, twitterapiio_config
    ):
        """Test _get_tweets_by_ids with a successful API response."""

        mock_requests_get = mocker.patch("requests.get")
        mock_response = mocker.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "status": "success",
            "tweets": [{"id": "123"}, {"id": "456"}],
        }
        mock_requests_get.return_value = mock_response
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        tweets = tracker._get_tweets_by_ids(["123", "456"])
        assert len(tweets) == 2
        assert "123" in tweets

    def test_trackers_twitterapiiotracker_get_tweets_by_ids_no_ids(
        self, mocker, twitterapiio_config
    ):
        """Test _get_tweets_by_ids with no tweet IDs."""

        mock_requests_get = mocker.patch("requests.get")
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        tweets = tracker._get_tweets_by_ids([])
        assert tweets == {}
        mock_requests_get.assert_not_called()

    def test_trackers_twitterapiiotracker_get_tweets_by_ids_api_error(
        self, mocker, twitterapiio_config
    ):
        """Test _get_tweets_by_ids with an API error."""

        mock_requests_get = mocker.patch("requests.get")
        mock_response = mocker.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"status": "error", "message": "API Error"}
        mock_requests_get.return_value = mock_response
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        tweets = tracker._get_tweets_by_ids(["123"])
        assert tweets == {}

    def test_trackers_twitterapiiotracker_get_tweets_by_ids_request_exception(
        self, mocker, twitterapiio_config
    ):
        """Test _get_tweets_by_ids with a request exception."""

        mocker.patch("requests.get", side_effect=requests.exceptions.RequestException)
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        tweets = tracker._get_tweets_by_ids(["123"])
        assert tweets == {}

    def test_trackers_twitterapiiotracker_get_tweets_by_ids_json_decode_error(
        self, mocker, twitterapiio_config
    ):
        """Test _get_tweets_by_ids with a JSON decode error."""

        mock_requests_get = mocker.patch("requests.get")
        mock_response = mocker.MagicMock()
        mock_response.status_code = 200
        mock_response.json.side_effect = ValueError
        mock_requests_get.return_value = mock_response
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        tweets = tracker._get_tweets_by_ids(["123"])
        assert tweets == {}

    # # _get_all_mentions
    def test_trackers_twitterapiiotracker_get_all_mentions_success(
        self, mocker, twitterapiio_config
    ):
        """Test _get_all_mentions with multiple pages."""

        mock_requests_get = mocker.patch("requests.get")
        mock_response_page1 = mocker.MagicMock()
        mock_response_page1.status_code = 200
        mock_response_page1.json.return_value = {
            "status": "success",
            "tweets": [
                {
                    "id": "123",
                    "text": "@test_target_handle",
                    "createdAt": "Tue Dec 16 17:21:55 +0000 2025",
                    "isReply": False,
                }
            ],
            "has_next_page": True,
            "next_cursor": "cursor123",
        }
        mock_response_page2 = mocker.MagicMock()
        mock_response_page2.status_code = 200
        mock_response_page2.json.return_value = {
            "status": "success",
            "tweets": [
                {
                    "id": "456",
                    "text": "@test_target_handle",
                    "createdAt": "Tue Dec 16 17:21:55 +0000 2025",
                    "isReply": False,
                }
            ],
            "has_next_page": False,
        }
        mock_requests_get.side_effect = [mock_response_page1, mock_response_page2]
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        tracker.batch_size = 1
        mentions = list(tracker._get_all_mentions())
        assert len(mentions) == 2
        assert mock_requests_get.call_count == 2

    def test_trackers_twitterapiiotracker_get_all_mentions_small_batch(
        self, mocker, twitterapiio_config
    ):
        """Test _get_all_mentions with multiple pages."""

        mock_requests_get = mocker.patch("requests.get")
        mock_response_page1 = mocker.MagicMock()
        mock_response_page1.status_code = 200
        mock_response_page1.json.return_value = {
            "status": "success",
            "tweets": [
                {
                    "id": "123",
                    "text": "@test_target_handle",
                    "createdAt": "Tue Dec 16 17:21:55 +0000 2025",
                    "isReply": False,
                }
            ],
            "has_next_page": True,
            "next_cursor": "cursor123",
        }
        mock_response_page2 = mocker.MagicMock()
        mock_response_page2.status_code = 200
        mock_response_page2.json.return_value = {
            "status": "success",
            "tweets": [
                {
                    "id": "456",
                    "text": "@test_target_handle",
                    "createdAt": "Tue Dec 16 17:21:55 +0000 2025",
                    "isReply": False,
                }
            ],
            "has_next_page": False,
        }
        mock_requests_get.side_effect = [mock_response_page1, mock_response_page2]
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        tracker.batch_size = 3
        mentions = list(tracker._get_all_mentions())
        assert len(mentions) == 2
        assert mock_requests_get.call_count == 2

    def test_trackers_twitterapiiotracker_get_all_mentions_provided_sincetime(
        self, mocker, twitterapiio_config
    ):
        """Test _get_all_mentions when there is no next cursor."""

        mock_requests_get = mocker.patch("requests.get")
        mock_response = mocker.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "status": "success",
            "tweets": [
                {
                    "id": "123",
                    "text": "@test_target_handle",
                    "createdAt": "Tue Dec 16 17:21:55 +0000 2025",
                    "isReply": False,
                }
            ],
            "has_next_page": False,
            "next_cursor": "",
        }
        mock_requests_get.return_value = mock_response
        since_time = 1765905715
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        mentions = list(tracker._get_all_mentions(since_time=since_time))
        assert len(mentions) == 1
        mock_requests_get.assert_called_once_with(
            "https://api.twitterapi.io/twitter/tweet/advanced_search",
            params={
                "queryType": "Latest",
                "query": (
                    "@test_target_handle -from:test_target_handle "
                    "since:2025-12-16_17:21:55_UTC"
                ),
                "cursor": "",
            },
            headers={"X-API-Key": tracker.api_key},
            timeout=30,
            allow_redirects=False,
        )

    def test_trackers_twitterapiiotracker_get_all_mentions_no_next_cursor(
        self, mocker, twitterapiio_config
    ):
        """Test _get_all_mentions when there is no next cursor."""

        mock_requests_get = mocker.patch("requests.get")
        mock_response = mocker.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "status": "success",
            "tweets": [
                {
                    "id": "123",
                    "text": "@test_target_handle",
                    "createdAt": "Tue Dec 16 17:21:55 +0000 2025",
                    "isReply": False,
                }
            ],
            "has_next_page": False,
            "next_cursor": "",
        }
        mock_requests_get.return_value = mock_response
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        mentions = list(tracker._get_all_mentions())
        assert len(mentions) == 1

    def test_trackers_twitterapiiotracker_get_all_mentions_reply_parent_found(
        self, mocker, twitterapiio_config
    ):
        """Test _get_all_mentions with a reply, but parent tweet is not found."""

        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        mocker.patch.object(tracker, "_get_tweets_by_ids", return_value={"456": "789"})
        mentions_data = [
            {
                "id": "123",
                "text": "@test_target_handle",
                "createdAt": "Tue Dec 16 17:21:55 +0000 2025",
                "isReply": True,
                "inReplyToId": "456",
            }
        ]
        mock_requests_get = mocker.patch("requests.get")
        mock_response = mocker.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "status": "success",
            "tweets": mentions_data,
            "has_next_page": False,
        }
        mock_requests_get.return_value = mock_response
        mentions = list(tracker._get_all_mentions())
        assert len(mentions) == 1
        assert "parent_tweet" in mentions[0]

    def test_trackers_twitterapiiotracker_get_all_mentions_reply_parent_not_found(
        self, mocker, twitterapiio_config
    ):
        """Test _get_all_mentions with a reply, but parent tweet is not found."""

        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        mocker.patch.object(tracker, "_get_tweets_by_ids", return_value={})
        mentions_data = [
            {
                "id": "123",
                "text": "@test_target_handle",
                "createdAt": "Tue Dec 16 17:21:55 +0000 2025",
                "isReply": True,
                "inReplyToId": "456",
            }
        ]
        mock_requests_get = mocker.patch("requests.get")
        mock_response = mocker.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "status": "success",
            "tweets": mentions_data,
            "has_next_page": False,
        }
        mock_requests_get.return_value = mock_response
        mentions = list(tracker._get_all_mentions())
        assert len(mentions) == 1
        assert "parent_tweet" not in mentions[0]

    def test_trackers_twitterapiiotracker_get_all_mentions_api_error(
        self, mocker, twitterapiio_config
    ):
        """Test _get_all_mentions with an API error."""

        mock_requests_get = mocker.patch("requests.get")
        mock_response = mocker.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"status": "error", "message": "API Error"}
        mock_requests_get.return_value = mock_response
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        mentions = list(tracker._get_all_mentions())
        assert len(mentions) == 0

    # # extract_mention_data
    def test_trackers_twitterapiiotracker_extract_mention_data_simple(
        self, mocker, twitterapiio_config
    ):
        """Test extract_mention_data with a simple mention."""

        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        mention = {
            "id": "123",
            "text": "Test mention",
            "author": {"userName": "testuser"},
            "createdAt": "Sat Nov 22 04:28:58 +0000 2025",
        }
        data = tracker.extract_mention_data(mention)
        assert data["suggester"] == "testuser"
        assert data["item_id"] == "123"
        assert data["contributor"] == "testuser"
        assert data["contribution_url"] == "https://twitter.com/i/web/status/123"
        assert data["contribution"] == ""

    def test_trackers_twitterapiiotracker_extract_mention_data_with_parent(
        self, mocker, twitterapiio_config
    ):
        """Test extract_mention_data with a mention that has a parent tweet."""

        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        mention = {
            "id": "123",
            "text": "Test mention",
            "author": {"userName": "testuser"},
            "createdAt": "Sat Nov 22 04:28:58 +0000 2025",
            "parent_tweet": {
                "id": "456",
                "author": {"userName": "parentuser"},
                "text": "This is the parent tweet.",
            },
        }
        data = tracker.extract_mention_data(mention)
        assert data["contributor"] == "parentuser"
        assert data["contribution_url"] == "https://twitter.com/i/web/status/456"
        assert data["contribution"] == "This is the parent tweet."

    # # check_mentions
    def test_trackers_twitterapiiotracker_check_mentions_no_new_mentions(
        self, mocker, twitterapiio_config
    ):
        """Test check_mentions when there are no new mentions."""

        mocker.patch(
            "trackers.models.Mention.objects.last_processed_timestamp",
            new=mocker.MagicMock(return_value=None),
        )
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        mocker.patch.object(tracker, "_get_all_mentions", return_value=[])
        mentions_found = tracker.check_mentions()
        assert mentions_found == 0

    def test_trackers_twitterapiiotracker_check_mentions_with_new_mentions(
        self, mocker, twitterapiio_config
    ):
        """Test check_mentions when there are new mentions."""

        mocker.patch(
            "trackers.models.Mention.objects.last_processed_timestamp",
            new=mocker.MagicMock(return_value=None),
        )
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        mentions_data = [{"id": "123"}]
        mocker.patch.object(tracker, "_get_all_mentions", return_value=mentions_data)
        mocker.patch.object(
            tracker, "is_processed", new=mocker.MagicMock(return_value=False)
        )
        mocker.patch.object(
            tracker, "extract_mention_data", return_value={"data": "data"}
        )
        mocker.patch.object(
            tracker, "process_mention", new=mocker.MagicMock(return_value=True)
        )
        mentions_found = tracker.check_mentions()
        assert mentions_found == 1
        tracker.is_processed.assert_called_once_with("123")
        tracker.extract_mention_data.assert_called_once_with(mentions_data[0])
        tracker.process_mention.assert_called_once_with(
            "123", {"data": "data"}, f"@{twitterapiio_config['target_handle']}"
        )

    def test_trackers_twitterapiiotracker_check_mentions_process_mention_false(
        self, mocker, twitterapiio_config
    ):
        """Test check_mentions when there are new mentions."""
        mocker.patch(
            "trackers.models.Mention.objects.last_processed_timestamp",
            new=mocker.MagicMock(return_value=None),
        )
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        mentions_data = [{"id": "123"}]
        mocker.patch.object(tracker, "_get_all_mentions", return_value=mentions_data)
        mocker.patch.object(
            tracker, "is_processed", new=mocker.MagicMock(return_value=False)
        )
        mocker.patch.object(
            tracker, "extract_mention_data", return_value={"data": "data"}
        )
        mocker.patch.object(
            tracker, "process_mention", new=mocker.MagicMock(return_value=False)
        )
        mentions_found = tracker.check_mentions()
        assert mentions_found == 0
        tracker.is_processed.assert_called_once_with("123")
        tracker.extract_mention_data.assert_called_once_with(mentions_data[0])
        tracker.process_mention.assert_called_once_with(
            "123", {"data": "data"}, f"@{twitterapiio_config['target_handle']}"
        )

    def test_trackers_twitterapiiotracker_check_mentions_already_processed(
        self, mocker, twitterapiio_config
    ):
        """Test check_mentions with mentions that have already been processed."""
        mocker.patch(
            "trackers.models.Mention.objects.last_processed_timestamp",
            new=mocker.MagicMock(return_value=None),
        )
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        mentions_data = [{"id": "123"}]
        mocker.patch.object(tracker, "_get_all_mentions", return_value=mentions_data)
        mocker.patch.object(
            tracker, "is_processed", new=mocker.MagicMock(return_value=True)
        )
        mock_extract = mocker.patch.object(tracker, "extract_mention_data")
        mock_process = mocker.patch.object(tracker, "process_mention")
        mentions_found = tracker.check_mentions()
        assert mentions_found == 0
        tracker.is_processed.assert_called_once_with("123")
        mock_extract.assert_not_called()
        mock_process.assert_not_called()

    def test_trackers_twitterapiiotracker_check_mentions_exception(
        self, mocker, twitterapiio_config
    ):
        """Test check_mentions with an exception during mention retrieval."""
        mocker.patch(
            "trackers.models.Mention.objects.last_processed_timestamp",
            new=mocker.MagicMock(return_value=None),
        )
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        mocker.patch.object(
            tracker, "_get_all_mentions", side_effect=Exception("API error")
        )
        mock_log_action = mocker.patch.object(
            tracker, "log_action", new=mocker.MagicMock()
        )
        mentions_found = tracker.check_mentions()
        assert mentions_found == 0
        mock_log_action.assert_has_calls(
            [
                mocker.call("mentions_check_error", "Error: API error"),
                mocker.call("mentions_checked", "Found 0 new mentions"),
            ]
        )

    def test_trackers_twitterapiiotracker_get_all_mentions_json_decode_error(
        self, mocker, twitterapiio_config
    ):
        """Test _get_all_mentions with a JSON decode error."""

        # Create a mock response object directly
        mock_response_obj = mocker.MagicMock(status_code=200)
        mock_response_obj.json.side_effect = json.JSONDecodeError(
            "Expecting value", "char 0", 0
        )
        # Patch requests.get to return this pre-configured mock object
        mocker.patch("requests.get", return_value=mock_response_obj)
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        mentions = list(tracker._get_all_mentions())
        assert len(mentions) == 0

    def test_trackers_twitterapiiotracker_get_all_mentions_api_error_status(
        self, mocker, twitterapiio_config
    ):
        """Test _get_all_mentions with an API error status."""

        mock_requests_get = mocker.patch("requests.get")
        mock_response = mocker.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"status": "error", "message": "API Error"}
        mock_requests_get.return_value = mock_response
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        mentions = list(tracker._get_all_mentions())
        assert len(mentions) == 0

    def test_trackers_twitterapiiotracker_get_all_mentions_chunking(
        self, mocker, twitterapiio_config
    ):
        """Test _get_all_mentions with chunking of parent tweet IDs."""

        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        tracker.batch_size = 2
        mock_get_tweets = mocker.patch.object(
            tracker, "_get_tweets_by_ids", return_value={}
        )
        mentions_data = [
            {
                "id": "1",
                "text": "@test_target_handle",
                "createdAt": "Tue Dec 16 17:21:55 +0000 2025",
                "isReply": True,
                "inReplyToId": "101",
            },
            {
                "id": "2",
                "text": "@test_target_handle",
                "createdAt": "Tue Dec 16 17:21:55 +0000 2025",
                "isReply": True,
                "inReplyToId": "102",
            },
            {
                "id": "3",
                "text": "@test_target_handle",
                "createdAt": "Tue Dec 16 17:21:55 +0000 2025",
                "isReply": True,
                "inReplyToId": "103",
            },
        ]
        mock_requests_get = mocker.patch("requests.get")
        mock_response = mocker.MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "status": "success",
            "tweets": mentions_data,
            "has_next_page": False,
        }
        mock_requests_get.return_value = mock_response
        list(tracker._get_all_mentions())
        assert mock_get_tweets.call_count == 2
        mock_get_tweets.assert_any_call(["101", "102"])
        mock_get_tweets.assert_any_call(["103"])

    def test_trackers_twitterapiiotracker_check_mentions_last_timestamp(
        self, mocker, twitterapiio_config
    ):
        last_timestamp = 1765905715
        mock_last_processed = mocker.patch(
            "trackers.models.Mention.objects.last_processed_timestamp",
            new=mocker.MagicMock(return_value=last_timestamp),
        )
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        mocker.patch.object(tracker, "_get_all_mentions", return_value=[])
        tracker.check_mentions()
        tracker._get_all_mentions.assert_called_once()
        called = tracker._get_all_mentions.call_args.kwargs
        assert called["saved_time"] == last_timestamp
        assert 7 * 86400 <= last_timestamp - called["since_time"] <= 14 * 86400
        mock_last_processed.assert_called_once_with(tracker.platform_name)

    def test_trackers_twitterapiiotracker_check_mentions_last_timestamp_0(
        self, mocker, twitterapiio_config
    ):
        mock_last_processed = mocker.patch(
            "trackers.models.Mention.objects.last_processed_timestamp",
            new=mocker.MagicMock(return_value=None),
        )
        tracker = TwitterapiioTracker(
            lambda x: True, {**twitterapiio_config, "starting_timestamp": 0}
        )
        mocker.patch.object(tracker, "_get_all_mentions", return_value=[])
        tracker.check_mentions()
        tracker._get_all_mentions.assert_called_with(since_time=None, saved_time=None)
        mock_last_processed.assert_called_once_with(tracker.platform_name)

    def test_trackers_twitterapiiotracker_check_mentions_no_last_timestamp(
        self, mocker, twitterapiio_config
    ):
        mock_last_processed = mocker.patch(
            "trackers.models.Mention.objects.last_processed_timestamp",
            new=mocker.MagicMock(return_value=None),
        )
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        mocker.patch.object(tracker, "_get_all_mentions", return_value=[])
        tracker.check_mentions()
        tracker._get_all_mentions.assert_called_with(since_time=1, saved_time=None)
        mock_last_processed.assert_called_once_with(tracker.platform_name)

    def test_trackers_twitterapiiotracker_run_mentions_found_logging(
        self, mocker, twitterapiio_config
    ):

        mock_logger_info = mocker.patch.object(logging.Logger, "info")
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        mocker.patch.object(
            tracker, "check_mentions", new=mocker.MagicMock(return_value=5)
        )
        mocker.patch.object(tracker, "_interruptible_sleep")
        tracker.run(max_iterations=1)
        assert any(
            "Found 5 new mentions" in c.args[0] for c in mock_logger_info.call_args_list
        )

    def test_trackers_twitterapiiotracker_run_keyboard_interrupt(
        self, mocker, twitterapiio_config
    ):
        """Test that run method handles KeyboardInterrupt gracefully."""

        mock_tracker_logger_info = mocker.patch.object(logging.Logger, "info")
        mock_tracker_log_action = mocker.patch.object(
            TwitterapiioTracker, "log_action", new=mocker.MagicMock()
        )
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        mocker.patch.object(
            tracker,
            "check_mentions",
            new=mocker.MagicMock(side_effect=KeyboardInterrupt),
        )
        tracker.run(max_iterations=1)
        mock_tracker_logger_info.assert_any_call(
            f"{tracker.platform_name} tracker stopped by user"
        )
        mock_tracker_log_action.assert_any_call("stopped", "User interrupt")

    def test_trackers_twitterapiiotracker_run_exception(
        self, mocker, twitterapiio_config
    ):
        """Test that run method handles a generic Exception."""

        mock_logger_error = mocker.patch.object(logging.Logger, "error")
        mock_log_action = mocker.patch.object(
            TwitterapiioTracker, "log_action", new=mocker.MagicMock()
        )
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        # Simulate an exception during check_mentions
        mocker.patch.object(
            tracker,
            "check_mentions",
            new=mocker.MagicMock(side_effect=ValueError("Simulated error")),
        )
        with pytest.raises(ValueError, match="Simulated error"):
            tracker.run(max_iterations=1)
        mock_logger_error.assert_any_call(
            f"{tracker.platform_name} tracker error: Simulated error"
        )
        mock_log_action.assert_any_call("error", "Tracker error: Simulated error")

    def test_trackers_twitterapiiotracker_get_tweets_by_ids_value_error(
        self, mocker, twitterapiio_config
    ):
        """Test _get_tweets_by_ids with a ValueError during JSON decoding."""

        mock_requests_get = mocker.patch("requests.get")
        mock_response = mocker.MagicMock()
        mock_response.status_code = 200
        mock_response.json.side_effect = ValueError("decoding failed")
        mock_requests_get.return_value = mock_response
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        mock_logger_error = mocker.patch.object(tracker.logger, "error")
        tweets = tracker._get_tweets_by_ids(["123"])
        assert tweets == {}
        mock_logger_error.assert_called_with(
            "Failed to decode JSON from response: decoding failed"
        )

    def test_trackers_twitterapiiotracker_run_no_new_mentions_logging(
        self, mocker, twitterapiio_config
    ):

        mock_logger_info = mocker.patch.object(logging.Logger, "info")
        tracker = TwitterapiioTracker(lambda x: True, twitterapiio_config)
        mocker.patch.object(
            tracker, "check_mentions", new=mocker.MagicMock(return_value=0)
        )
        mocker.patch.object(tracker, "_interruptible_sleep")
        tracker.run(max_iterations=1)
        assert not any(
            "Found 0 new mentions" in c.args[0] for c in mock_logger_info.call_args_list
        )


@pytest.mark.django_db
def test_blipbird_mentions_and_parent_share_credentials(mocker, twitterapiio_config):
    """Both calls use the selected provider, even with the legacy key present."""
    get = mocker.patch("requests.get")
    search = mocker.Mock()
    search.status_code = 200
    search.json.return_value = {
        "tweets": [
            {
                "id": "123",
                "text": "@test_target_handle",
                "createdAt": "Tue Dec 16 17:21:55 +0000 2025",
                "isReply": True,
                "inReplyToId": "122",
            }
        ],
        "has_next_page": False,
    }
    parent = mocker.Mock()
    parent.status_code = 200
    parent.json.return_value = {"tweets": [{"id": "122"}]}
    get.side_effect = [search, parent]
    config = dict(twitterapiio_config, blipbird_api_key="separate")
    tracker = TwitterapiioTracker(lambda x: None, config)
    mentions = list(tracker._get_all_mentions())
    assert mentions[0]["parent_tweet"]["id"] == "122"
    assert get.call_count == 2
    for call in get.call_args_list:
        assert call.args[0].startswith("https://api.blipbird.com/twitter/")
        assert call.kwargs["headers"]["X-API-Key"] == "separate"
        assert not call.kwargs["allow_redirects"]


@pytest.mark.django_db
def test_blipbird_stops_on_stuck_cursor(mocker, twitterapiio_config):
    """An unchanged cursor must not keep the paid polling loop running."""
    get = mocker.patch("requests.get")
    response = mocker.Mock()
    response.status_code = 200
    response.json.return_value = {
        "tweets": [],
        "has_next_page": True,
        "next_cursor": "abc",
    }
    get.side_effect = [response, response]
    config = dict(twitterapiio_config, blipbird_api_key="separate")
    assert list(TwitterapiioTracker(lambda x: None, config)._get_all_mentions()) == []
    assert get.call_count == 2


SAVED_TIME = 1797097633  # 2026-12-12 17:47:13 UTC


def _everyinfra_row(tweet_id, **kwargs):
    """Return a search result as EveryInfra sends it, by default a new mention."""
    return {
        "id": tweet_id,
        "text": "@test_target_handle suggest",
        "author_username": "suggester",
        "posted_at": "2026-12-14T10:00:00+00:00",
        "is_reply": False,
        "conversation_id": tweet_id,
        **kwargs,
    }


def _response(mocker, data):
    """Return a successful response with provided JSON content."""
    response = mocker.Mock(status_code=200)
    response.json.return_value = data
    return response


@pytest.fixture
def everyinfra(twitterapiio_config):
    """Return a tracker that uses EveryInfra although a Blipbird key is set."""
    return TwitterapiioTracker(
        lambda x: None,
        dict(
            twitterapiio_config,
            provider="everyinfra",
            blipbird_api_key="other",
            everyinfra_api_key="everykey",
        ),
    )


@pytest.mark.django_db
class TestTrackersTwitterapiioProviders:
    """Testing class for the choice of the service and for what it returns."""

    # # provider
    @pytest.mark.parametrize(
        "extra,provider,api_key",
        [
            ({}, "twitterapiio", "test_api_key"),
            ({"provider": ""}, "twitterapiio", "test_api_key"),
            ({"blipbird_api_key": "bird"}, "blipbird", "bird"),
            (
                {"blipbird_api_key": "bird", "everyinfra_api_key": "every"},
                "blipbird",
                "bird",
            ),
            (
                {
                    "provider": "everyinfra",
                    "blipbird_api_key": "bird",
                    "everyinfra_api_key": "every",
                },
                "everyinfra",
                "every",
            ),
        ],
    )
    def test_trackers_twitterapiio_provider(
        self, twitterapiio_config, extra, provider, api_key
    ):
        tracker = TwitterapiioTracker(lambda x: None, {**twitterapiio_config, **extra})
        assert tracker.provider == provider
        assert tracker.api_key == api_key

    def test_trackers_twitterapiio_provider_unknown(self, twitterapiio_config):
        with pytest.raises(ValueError, match="TRACKER_X_PROVIDER: typo"):
            TwitterapiioTracker(
                lambda x: None, dict(twitterapiio_config, provider="typo")
            )

    # # everyinfra
    def test_trackers_twitterapiio_everyinfra_reply_gets_its_parent(
        self, mocker, everyinfra
    ):
        """The search has no parent's ID: the reply is looked up, then its parent."""
        post = mocker.patch(
            "requests.post",
            side_effect=[
                _response(
                    mocker,
                    {
                        "results": [
                            _everyinfra_row("9", is_reply=True, conversation_id="7")
                        ]
                    },
                ),
                _response(
                    mocker,
                    {"results": [_everyinfra_row("9", is_reply=True, reply_to_id="8")]},
                ),
                _response(
                    mocker,
                    {
                        "results": [
                            _everyinfra_row("8", author_username="author", text="post")
                        ]
                    },
                ),
            ],
        )
        mentions = list(everyinfra._get_all_mentions(since_time=SAVED_TIME))
        data = everyinfra.extract_mention_data(mentions[0])
        assert len(mentions) == 1
        assert data["suggester"] == "suggester"
        assert data["contributor"] == "author"
        assert data["contribution"] == "post"
        assert data["contribution_url"] == "https://twitter.com/i/web/status/8"
        assert data["timestamp"] == 1797242400
        assert [call.kwargs["json"] for call in post.call_args_list] == [
            {
                "platform": "twitter",
                "action": "search",
                "params": {
                    "keyword": (
                        "@test_target_handle -from:test_target_handle "
                        "since:2026-12-12_17:47:13_UTC"
                    ),
                    "sort": "latest",
                },
            },
            {"platform": "twitter", "action": "posts_batch", "params": {"urls": ["9"]}},
            {"platform": "twitter", "action": "posts_batch", "params": {"urls": ["8"]}},
        ]
        for call in post.call_args_list:
            assert call.args == ("https://api.everyinfra.com/api/v1/social",)
            assert call.kwargs["headers"] == {"Authorization": "Bearer everykey"}
            assert not call.kwargs["allow_redirects"]

    def test_trackers_twitterapiio_everyinfra_reply_without_parent_waits(
        self, mocker, everyinfra
    ):
        """Saved without its parent it would credit the suggester for good."""
        reply = _everyinfra_row("9", is_reply=True)
        mocker.patch(
            "requests.post",
            return_value=_response(mocker, {"results": [reply, _everyinfra_row("10")]}),
        )
        assert [m["id"] for m in everyinfra._get_all_mentions()] == ["10"]

    def test_trackers_twitterapiio_everyinfra_empty(self, mocker, everyinfra):
        post = mocker.patch(
            "requests.post",
            return_value=_response(
                mocker, {"results": [], "empty_reason": {"code": "no_results"}}
            ),
        )
        assert list(everyinfra._get_all_mentions()) == []
        post.assert_called_once()

    def test_trackers_twitterapiio_everyinfra_pages(self, mocker, everyinfra):
        """Only a full page is followed by another, asked with the token."""
        full = [_everyinfra_row(str(i), next_page_token="abc") for i in range(100, 120)]
        post = mocker.patch(
            "requests.post",
            side_effect=[
                _response(mocker, {"results": full}),
                _response(
                    mocker,
                    {"results": [_everyinfra_row("99", next_page_token="def")]},
                ),
            ],
        )
        assert len(list(everyinfra._get_all_mentions())) == 21
        assert post.call_count == 2
        assert post.call_args.kwargs["json"]["params"]["page_token"] == "abc"

    def test_trackers_twitterapiio_everyinfra_lookup_size(self, mocker, everyinfra):
        """EveryInfra takes at most 20 tweets in a lookup."""
        everyinfra.batch_size = 50
        lookup = mocker.patch.object(everyinfra, "_get_tweets_by_ids", return_value={})
        everyinfra._get_tweets_in_chunks(str(i) for i in range(45))
        assert [len(call.args[0]) for call in lookup.call_args_list] == [20, 20, 5]

    def test_trackers_twitterapiio_everyinfra_http_error(self, mocker, everyinfra):
        response = mocker.Mock(status_code=402)
        response.raise_for_status.side_effect = requests.exceptions.HTTPError("402")
        mocker.patch("requests.post", return_value=response)
        error = mocker.patch.object(everyinfra.logger, "error")
        assert list(everyinfra._get_all_mentions()) == []
        error.assert_called_once_with("An error occurred while fetching mentions: 402")

    def test_trackers_twitterapiio_redirect_is_not_followed(self, mocker, everyinfra):
        """A redirect could carry the key to another address."""
        post = mocker.patch("requests.post", return_value=mocker.Mock(status_code=302))
        assert list(everyinfra._get_all_mentions()) == []
        assert everyinfra._get_tweets_by_ids(["1"]) == {}
        assert post.call_count == 2

    # # what is left out
    def test_trackers_twitterapiio_leaves_out_what_is_not_new(self, mocker, everyinfra):
        """Older than asked, without the handle, or saved: no parent is paid for."""
        everyinfra.mark_processed("3", {"suggester": "suggester"})
        post = mocker.patch(
            "requests.post",
            return_value=_response(
                mocker,
                {
                    "results": [
                        _everyinfra_row(
                            "1", is_reply=True, posted_at="2026-08-09T17:25:35+00:00"
                        ),
                        _everyinfra_row("2", is_reply=True, text="@Test_Target_Handle"),
                        _everyinfra_row("3", is_reply=True),
                    ]
                },
            ),
        )
        assert list(everyinfra._get_all_mentions(since_time=SAVED_TIME)) == []
        post.assert_called_once()

    def test_trackers_twitterapiio_starting_timestamp_is_the_earliest(
        self, mocker, everyinfra
    ):
        """The lookback reaches a closed cycle, whose mentions must stay out."""
        everyinfra.starting_timestamp = SAVED_TIME
        results = [
            _everyinfra_row("1", posted_at="2026-12-04T13:55:00+00:00"),
            _everyinfra_row("2", posted_at="2026-12-12T17:47:13+00:00"),
            _everyinfra_row("3", posted_at="2026-12-12T17:47:14+00:00"),
        ]
        mocker.patch(
            "requests.post", return_value=_response(mocker, {"results": results})
        )
        mentions = everyinfra._get_all_mentions(since_time=SAVED_TIME - 10 * 86400)
        assert [m["id"] for m in mentions] == ["3"]

    def test_trackers_twitterapiio_empty_database_varies_the_start(
        self, mocker, everyinfra
    ):
        everyinfra.starting_timestamp = SAVED_TIME
        get = mocker.patch.object(everyinfra, "_get_all_mentions", return_value=[])
        everyinfra.check_mentions()
        since_time = get.call_args.kwargs["since_time"]
        assert 7 * 86400 <= SAVED_TIME - since_time <= 14 * 86400

    def test_trackers_twitterapiio_no_starting_point(self, mocker, everyinfra):
        """Without a saved mention and a starting time everything is asked for."""
        everyinfra.starting_timestamp = 0
        get = mocker.patch.object(everyinfra, "_get_all_mentions", return_value=[])
        everyinfra.check_mentions()
        get.assert_called_once_with(since_time=None, saved_time=None)

    # # current or out of date
    @pytest.mark.parametrize(
        "posted_at,expected",
        [
            ("2026-12-12T17:47:13+00:00", "current"),
            ("2026-12-08T02:25:21+00:00", "out of date"),
        ],
    )
    def test_trackers_twitterapiio_logs_if_answer_is_current(
        self, mocker, everyinfra, posted_at, expected
    ):
        mocker.patch(
            "requests.post",
            return_value=_response(
                mocker, {"results": [_everyinfra_row("1", posted_at=posted_at)]}
            ),
        )
        info = mocker.patch.object(everyinfra.logger, "info")
        list(
            everyinfra._get_all_mentions(
                since_time=SAVED_TIME - 10 * 86400, saved_time=SAVED_TIME
            )
        )
        info.assert_called_once_with(
            f"X search answer is {expected}, asked from 2026-12-02 17:47:13+00:00"
        )

    def test_trackers_twitterapiio_missed_mention_is_saved_later(
        self, mocker, twitterapiio_config
    ):
        """A mention older than the newest saved one is still found, and once."""
        config = dict(twitterapiio_config, blipbird_api_key="bird")
        tracker = TwitterapiioTracker(lambda *args: {}, config)
        tracker.mark_processed("20", {"suggester": "a", "timestamp": SAVED_TIME})
        mocker.patch.object(tracker, "post_new_contribution")
        tweets = [
            {
                "id": tweet_id,
                "text": "@test_target_handle",
                "author": {"userName": "a"},
                "createdAt": created_at,
                "isReply": False,
            }
            for tweet_id, created_at in (
                ("20", "Sat Dec 12 17:47:13 +0000 2026"),
                ("19", "Wed Dec 09 03:30:43 +0000 2026"),
            )
        ]
        mocker.patch("requests.get", return_value=_response(mocker, {"tweets": tweets}))
        assert tracker.check_mentions() == 1
        assert tracker.is_processed("19")
        assert tracker.check_mentions() == 0
