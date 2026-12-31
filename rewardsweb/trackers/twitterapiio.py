"Module containing class for tracking mentions on X using a paid search service."

import json
import random
from datetime import datetime, timezone
from urllib.parse import urlencode

import requests

from trackers.base import BaseMentionTracker
from trackers.models import Mention

TWITTERAPIIO_BASE_URL = "https://api.twitterapi.io/twitter"
BLIPBIRD_BASE_URL = "https://api.blipbird.com/twitter"
EVERYINFRA_URL = "https://api.everyinfra.com/api/v1/social"
EVERYINFRA_PAGE_SIZE = 20

PROVIDERS = ("twitterapiio", "blipbird", "everyinfra")

# Search answers are often out of date, depending on the exact start time, so every
# poll asks from another one in this range before the newest saved mention. See
# docs/logbook.md before making it fixed.
LOOKBACK_SECONDS = (7 * 86400, 14 * 86400)


class TwitterapiioTracker(BaseMentionTracker):
    """Tracker for Twitter mentions of a specific account using a paid search service.

    This class handles fetching new mentions, retrieving the parent tweets of replies
    in efficient batches, and saving the timestamp of the last processed mention
    to avoid reprocessing.

    :var TwitterapiioTracker.provider: service in use, one of ``PROVIDERS``
    :type TwitterapiioTracker.provider: str
    :var TwitterapiioTracker.api_key: API key for the service in use
    :type TwitterapiioTracker.api_key: str
    :var TwitterapiioTracker.target_handle: Twitter screen name of the account to track
    :type TwitterapiioTracker.target_handle: str
    :var TwitterapiioTracker.batch_size: number of mentions to collect in a batch
    :type TwitterapiioTracker.batch_size: int
    :var TwitterapiioTracker.starting_timestamp: mentions up to this time are ignored
    :type TwitterapiioTracker.starting_timestamp: int
    """

    def __init__(self, parse_message_callback, config):
        """Initialize the TwitterapiioTracker instance.

        :param parse_message_callback: function to call when a mention is found
        :type parse_message_callback: callable
        :param config: configuration dictionary for X API
        :type config: dict
        """
        super().__init__("twitterapiio", parse_message_callback)
        blipbird_key = config.get("blipbird_api_key")
        self.provider = config.get("provider") or (
            "blipbird" if blipbird_key else "twitterapiio"
        )
        if self.provider not in PROVIDERS:
            raise ValueError(f"Unknown TRACKER_X_PROVIDER: {self.provider}")

        self.api_key = {
            "twitterapiio": config["api_key"],
            "blipbird": blipbird_key,
            "everyinfra": config.get("everyinfra_api_key"),
        }[self.provider]
        self.base_url = (
            BLIPBIRD_BASE_URL if self.provider == "blipbird" else TWITTERAPIIO_BASE_URL
        )
        self.target_handle = config["target_handle"]
        self.batch_size = config["batch_size"]
        self.starting_timestamp = config["starting_timestamp"]

        self.logger.info(f"X tracker initialized, provider: {self.provider}")
        self.log_action(
            "initialized", f"Tracking mentions for handle: {self.target_handle}"
        )

    @staticmethod
    def _twitter_created_at_to_unix(created_at):
        """Converts Twitter's 'createdAt' string to a Unix timestamp.

        :param created_at: The timestamp string from the Twitter API.
        :type created_at: str
        :return: The Unix timestamp.
        :rtype: int
        :var dt: The datetime object parsed from the string.
        :type dt: :class:`datetime.datetime`
        """
        dt = datetime.strptime(created_at, "%a %b %d %H:%M:%S %z %Y")
        return int(dt.timestamp())

    @staticmethod
    def _from_everyinfra(data):
        """Convert an EveryInfra answer to the shape the other two services use.

        :param data: decoded JSON answer
        :type data: dict
        :var tweets: converted tweets
        :type tweets: list
        :return: dict
        """
        rows = data.get("results") or []
        tweets = []
        for row in rows:
            tweet_id = str(row["id"])
            parent_id = row.get("reply_to_id")
            thread_id = row.get("conversation_id")
            tweets.append(
                {
                    "id": tweet_id,
                    "text": row.get("text") or "",
                    "author": {"userName": row["author_username"]},
                    "createdAt": datetime.fromisoformat(row["posted_at"])
                    .astimezone(timezone.utc)
                    .strftime("%a %b %d %H:%M:%S +0000 %Y"),
                    "isReply": bool(
                        row.get("is_reply")
                        or parent_id
                        or (thread_id and str(thread_id) != tweet_id)
                    ),
                    "inReplyToId": str(parent_id) if parent_id else None,
                }
            )
        token = data.get("next_page_token") or (
            rows[0].get("next_page_token") if rows else None
        )
        return {
            "tweets": tweets,
            "has_next_page": bool(token) and len(rows) >= EVERYINFRA_PAGE_SIZE,
            "next_cursor": token or "",
        }

    def _request_everyinfra(self, action, params):
        """Send a single request to EveryInfra.

        :param action: name of the EveryInfra action
        :type action: str
        :param params: parameters of the action
        :type params: dict
        :return: :class:`requests.Response`
        """
        return requests.post(
            EVERYINFRA_URL,
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={"platform": "twitter", "action": action, "params": params},
            timeout=60,
            allow_redirects=False,
        )

    def _request_search(self, query, cursor):
        """Request a page of search results from the service in use.

        :param query: X search query
        :type query: str
        :param cursor: pagination cursor, empty for the first page
        :type cursor: str
        :return: :class:`requests.Response`
        """
        if self.provider == "everyinfra":
            params = {"keyword": query, "sort": "latest"}
            if cursor:
                params["page_token"] = cursor
            return self._request_everyinfra("search", params)

        return requests.get(
            f"{self.base_url}/tweet/advanced_search",
            headers={"X-API-Key": self.api_key},
            params={"queryType": "Latest", "query": query, "cursor": cursor},
            timeout=30,
            allow_redirects=False,
        )

    def _request_tweets(self, tweet_ids):
        """Request tweets by their IDs from the service in use.

        :param tweet_ids: tweet ID strings
        :type tweet_ids: list
        :return: :class:`requests.Response`
        """
        if self.provider == "everyinfra":
            return self._request_everyinfra("posts_batch", {"urls": tweet_ids})

        encoded_params = urlencode({"tweet_ids": ",".join(tweet_ids)}, safe=",")
        return requests.get(
            f"{self.base_url}/tweets?{encoded_params}",
            headers={"X-API-Key": self.api_key},
            timeout=30,
            allow_redirects=False,
        )

    def _decode(self, response):
        """Return the JSON content of a response in the common shape.

        :param response: response of the service in use
        :type response: :class:`requests.Response`
        :return: dict
        """
        data = response.json()
        return self._from_everyinfra(data) if self.provider == "everyinfra" else data

    def _get_tweets_by_ids(self, tweet_ids):
        """Fetch details for multiple tweets by their IDs in a single API call.

        :param tweet_ids: A list of tweet ID strings to fetch.
        :type tweet_ids: list
        :var response: The HTTP response from the API.
        :type response: :class:`requests.Response`
        :var data: The JSON response data from the API.
        :type data: dict
        :return: A dictionary mapping tweet IDs to their corresponding tweet objects.
        :rtype: dict
        """
        if not tweet_ids:
            return {}

        try:
            response = self._request_tweets(tweet_ids)
            response.raise_for_status()
            if response.status_code in range(300, 400):
                return {}
            data = self._decode(response)

            if (
                data.get("status", "success") == "success"
                and not data.get("error")
                and data.get("tweets")
            ):
                return {tweet["id"]: tweet for tweet in data["tweets"]}

            else:
                self.logger.warning(
                    f"API Error fetching tweet IDs: {data.get('message')}"
                )
                return {}

        except requests.exceptions.RequestException as e:
            self.logger.error(f"Request error fetching tweet IDs: {e}")
            return {}

        except (
            requests.exceptions.RequestException,
            json.JSONDecodeError,
            ValueError,
        ) as e:
            self.logger.error(f"Failed to decode JSON from response: {e}")
            return {}

    def _get_tweets_in_chunks(self, tweet_ids):
        """Fetch any number of tweets by their IDs.

        :param tweet_ids: collection of tweet ID strings
        :type tweet_ids: iterable
        :var size: number of tweets in a single request
        :type size: int
        :return: dictionary mapping tweet IDs to their tweet objects
        :rtype: dict
        """
        tweet_ids = sorted(set(tweet_ids))
        size = self.batch_size
        if self.provider == "everyinfra":
            size = min(size, EVERYINFRA_PAGE_SIZE)
        tweets = {}
        for i in range(0, len(tweet_ids), size):
            tweets.update(self._get_tweets_by_ids(tweet_ids[i : i + size]))
        return tweets

    def _is_wanted(self, mention, since_time):
        """Check if a found tweet is a new mention, before paying for its parent.

        :param mention: tweet returned by the search
        :type mention: dict
        :param since_time: Unix timestamp the search was asked from
        :type since_time: int or None
        :return: bool
        """
        # The search can return tweets older than asked, and the lookback reaches
        # mentions that were already handled: never record either.
        earliest = max(since_time or 0, (self.starting_timestamp or 0) + 1)
        if self._twitter_created_at_to_unix(mention["createdAt"]) < earliest:
            return False

        return f"@{self.target_handle}" in (
            mention.get("text") or ""
        ) and not self.is_processed(mention["id"])

    def _with_parents(self, mentions):
        """Yield mentions, replies among them together with their parent tweet.

        :param mentions: new mentions
        :type mentions: list
        :var unresolved: replies whose parent's ID the search did not return
        :type unresolved: list
        :var parents: parent tweets by their IDs
        :type parents: dict
        :return: generator
        """
        if self.provider == "everyinfra":
            unresolved = [
                m["id"] for m in mentions if m["isReply"] and not m["inReplyToId"]
            ]
            for tweet_id, tweet in self._get_tweets_in_chunks(unresolved).items():
                for mention in mentions:
                    if mention["id"] == tweet_id:
                        mention["inReplyToId"] = tweet["inReplyToId"]

        parents = self._get_tweets_in_chunks(
            m["inReplyToId"]
            for m in mentions
            if m.get("isReply") and m.get("inReplyToId")
        )
        for mention in mentions:
            if mention.get("isReply"):
                parent_id = mention.get("inReplyToId")
                if self.provider == "everyinfra" and not parent_id:
                    # Saving it now would credit the wrong person; the next poll retries.
                    self.logger.warning(
                        f"Parent of reply {mention['id']} is unknown, left for later"
                    )
                    continue

                if parent_id in parents:
                    mention["parent_tweet"] = parents[parent_id]

            yield mention

    def _get_all_mentions(self, since_time=None, saved_time=None):
        """Yield new Twitter mentions, fetching in batches together with parent tweet.

        This generator fetches mentions from the service in use, handles pagination,
        leaves out the ones already saved, and enriches replies with their parent.

        :param since_time: A Unix timestamp to fetch mentions on or after this time.
        :type since_time: int, optional
        :param saved_time: Unix timestamp of the newest saved mention
        :type saved_time: int, optional
        :return: A generator that yields individual mention tweets, potentially with 'parent_tweet' key.
        :rtype: generator
        :var query: X search query
        :type query: str
        :var cursor: The pagination cursor from the API.
        :type cursor: str
        :var mentions_batch: A list to hold the current batch of mentions.
        :type mentions_batch: list
        :var is_current: whether the answer includes the newest saved mention
        :type is_current: bool
        """
        query = f"@{self.target_handle} -from:{self.target_handle}"
        if since_time:
            query += datetime.fromtimestamp(since_time, tz=timezone.utc).strftime(
                " since:%Y-%m-%d_%H:%M:%S_UTC"
            )

        cursor = ""
        seen_cursors = set()
        mentions_batch = []
        is_current = False

        while True:
            try:
                response = self._request_search(query, cursor)
                response.raise_for_status()
                if response.status_code in range(300, 400):
                    return
                data = self._decode(response)

            except (requests.exceptions.RequestException, json.JSONDecodeError) as e:
                self.logger.error(f"An error occurred while fetching mentions: {e}")
                return

            if data.get("error") or data.get("status") in ("error", "failed"):
                self.logger.error("X mention search returned an error")
                return

            tweets_page = data.get("tweets") or []
            if saved_time:
                is_current = is_current or any(
                    self._twitter_created_at_to_unix(tweet["createdAt"]) >= saved_time
                    for tweet in tweets_page
                )
            mentions_batch.extend(
                tweet for tweet in tweets_page if self._is_wanted(tweet, since_time)
            )

            if len(mentions_batch) >= self.batch_size or not data.get("has_next_page"):
                yield from self._with_parents(mentions_batch)
                mentions_batch = []

            cursor = data.get("next_cursor", "")
            if not data.get("has_next_page") or not cursor:
                break
            if cursor in seen_cursors:
                self.logger.warning("Stopping X mention search on a repeated cursor")
                break
            seen_cursors.add(cursor)

        if saved_time:
            self.logger.info(
                "X search answer is "
                + ("current" if is_current else "out of date")
                + f", asked from {datetime.fromtimestamp(since_time, tz=timezone.utc)}"
            )

    def extract_mention_data(self, mention):
        """Extract relevant data from a mention tweet.

        :param mention: The mention tweet object from the Twitter API.
        :type mention: dict
        :return: A dictionary containing standardized mention data.
        :rtype: dict
        :var tweet_id: The ID of the mention tweet.
        :type tweet_id: str
        :var parent_tweet_url: The URL of the parent tweet, if it exists.
        :type parent_tweet_url: str
        :var contributor_handle: The Twitter handle of the contributor.
        :type contributor_handle: str
        :var contribution: The text content of the parent tweet.
        :type contribution: str
        """
        tweet_id = mention["id"]
        parent_tweet_url = ""
        contributor_handle = mention["author"]["userName"]
        contribution = ""

        if "parent_tweet" in mention:
            parent = mention["parent_tweet"]
            parent_tweet_url = f"https://twitter.com/i/web/status/{parent['id']}"
            contributor_handle = parent["author"]["userName"]
            contribution = parent["text"]

        return {
            "suggester": mention["author"]["userName"],
            "suggestion_url": f"https://twitter.com/i/web/status/{tweet_id}",
            "contribution_url": parent_tweet_url
            or f"https://twitter.com/i/web/status/{tweet_id}",
            "contributor": contributor_handle,
            "type": "tweet",
            "content": mention["text"],
            "contribution": contribution,
            "timestamp": self._twitter_created_at_to_unix(mention["createdAt"]),
            "item_id": tweet_id,
        }

    def check_mentions(self):
        """Check for new Twitter mentions and process them.

        This method fetches new mentions, filters out any that have already been
        processed, extracts relevant data, and processes the new mentions.

        :return: The number of new mentions found and processed.
        :rtype: int
        :var saved_time: Unix timestamp of the newest saved mention
        :type saved_time: int or None
        :var reference_time: newest saved mention's or the configured starting time
        :type reference_time: int or None
        :var start_time: The Unix timestamp from which to start fetching new mentions.
        :type start_time: int or None
        :var mentions_found: A counter for the number of new mentions found and processed.
        :type mentions_found: int
        :var mention_generator: A generator yielding mention tweet objects.
        :type mention_generator: generator
        :var mention: An individual mention tweet object from the generator.
        :type mention: dict
        :var tweet_id: The ID of the current tweet being processed.
        :type tweet_id: str
        :var data: Standardized mention data prepared for processing.
        :type data: dict
        """
        saved_time = Mention.objects.last_processed_timestamp(self.platform_name)
        reference_time = saved_time or self.starting_timestamp
        if reference_time:
            start_time = max(reference_time - random.randint(*LOOKBACK_SECONDS), 1)
        else:
            start_time = None
            self.logger.info(
                "No previous timestamp found. Fetching all available mentions."
            )

        mentions_found = 0
        try:
            mention_generator = self._get_all_mentions(
                since_time=start_time, saved_time=saved_time
            )

            for mention in mention_generator:
                tweet_id = mention["id"]
                if not self.is_processed(tweet_id):
                    data = self.extract_mention_data(mention)
                    if self.process_mention(tweet_id, data, f"@{self.target_handle}"):
                        mentions_found += 1

        except Exception as e:
            self.logger.error(f"Error checking mentions: {e}")
            self.log_action("mentions_check_error", f"Error: {str(e)}")

        self.log_action("mentions_checked", f"Found {mentions_found} new mentions")
        return mentions_found

    def run(self, poll_interval_minutes=15, max_iterations=None):
        """Run Twitter mentions tracker.

        Uses the shared base tracker loop for polling and processing mentions.

        :param poll_interval_minutes: how often to check for mentions
        :type poll_interval_minutes: int or float
        :param max_iterations: maximum number of polls before stopping
                            (``None`` for infinite loop)
        :type max_iterations: int or None
        """
        super().run(
            poll_interval_minutes=poll_interval_minutes,
            max_iterations=max_iterations,
        )
